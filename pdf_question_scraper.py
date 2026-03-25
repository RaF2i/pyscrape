from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF

try:
    import pdfplumber
except ImportError:  # pragma: no cover - optional dependency at runtime
    pdfplumber = None


PAGE_MARKER_FMT = "[[[PAGE_{page}]]]"
QUESTION_START_Q_RE = re.compile(r"(?m)^\s*Q\s*(\d{1,4})[\.)]\s+")
QUESTION_START_NUM_RE = re.compile(r"(?m)^\s*(\d{1,4})[\.)]\s+")
OPTION_START_RE = re.compile(r"(?m)^\s*([A-Ha-h])[\.)]\s+")


@dataclass
class QuestionSpan:
    number: int
    start: int
    end: int


@dataclass
class PageSegment:
    question_number: int
    page: int
    y0: float
    y1: float


@dataclass
class VisualAsset:
    asset_type: str
    page: int
    question_number: int | None
    path: str
    bbox: list[float]
    meta: dict[str, Any]


def normalize_text(text: str) -> str:
    text = text.replace("\xa0", " ")
    text = re.sub(r"(?m)^\s*[–-]\s*\d+\s*[–-]\s*$", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def get_question_start_matches(text: str) -> list[re.Match[str]]:
    q_matches = list(QUESTION_START_Q_RE.finditer(text))
    if q_matches:
        return q_matches
    return list(QUESTION_START_NUM_RE.finditer(text))


def detect_first_question_page(doc: fitz.Document) -> int:
    first_with_q: int | None = None
    for page_index in range(doc.page_count):
        text = doc.load_page(page_index).get_text("text")
        q_nums = [int(m.group(1)) for m in QUESTION_START_Q_RE.finditer(text)]
        if q_nums and first_with_q is None:
            first_with_q = page_index
        if (1 in q_nums and 2 in q_nums) or len(q_nums) >= 2:
            return page_index
    if first_with_q is not None:
        return first_with_q

    for page_index in range(doc.page_count):
        text = doc.load_page(page_index).get_text("text")
        if QUESTION_START_NUM_RE.search(text):
            return page_index
    return 0


def build_combined_text(doc: fitz.Document, start_page: int) -> tuple[str, list[tuple[int, int]]]:
    chunks: list[str] = []
    marker_positions: list[tuple[int, int]] = []
    cursor = 0

    for page_index in range(start_page, doc.page_count):
        marker = PAGE_MARKER_FMT.format(page=page_index + 1)
        marker_block = f"\n{marker}\n"
        marker_positions.append((cursor, page_index + 1))
        chunks.append(marker_block)
        cursor += len(marker_block)

        page_text = doc.load_page(page_index).get_text("text")
        chunks.append(page_text)
        cursor += len(page_text)

    return "".join(chunks), marker_positions


def find_question_spans(combined_text: str) -> list[QuestionSpan]:
    starts = get_question_start_matches(combined_text)
    spans: list[QuestionSpan] = []

    for i, match in enumerate(starts):
        number = int(match.group(1))
        start = match.start()
        end = starts[i + 1].start() if i + 1 < len(starts) else len(combined_text)
        spans.append(QuestionSpan(number=number, start=start, end=end))

    return spans


def pages_for_span(span: QuestionSpan, marker_positions: list[tuple[int, int]], combined_len: int) -> list[int]:
    pages: list[int] = []

    for i, (marker_start, page_number) in enumerate(marker_positions):
        marker_end = marker_positions[i + 1][0] if i + 1 < len(marker_positions) else combined_len
        if span.start < marker_end and span.end > marker_start:
            pages.append(page_number)

    return pages


def strip_page_markers(text: str) -> str:
    return re.sub(r"\n?\[\[\[PAGE_\d+\]\]\]\n?", "\n", text)


def parse_question_block(raw_block: str) -> tuple[str, list[dict[str, str]]]:
    block = normalize_text(strip_page_markers(raw_block))

    # Remove the leading numeric prefix so question text starts naturally.
    block = re.sub(r"^\s*(?:Q\s*)?\d{1,4}[\.)]\s+", "", block)

    line_matches = list(OPTION_START_RE.finditer(block))

    # Prefer line-start option markers; inline markers often produce false positives in formulas.
    option_matches = line_matches
    labels = [m.group(1).upper() for m in option_matches]
    if "A" in labels:
        first_a = labels.index("A")
        option_matches = option_matches[first_a:]

    if not option_matches:
        return block, []

    stem = block[: option_matches[0].start()].strip()
    options: list[dict[str, str]] = []

    for i, match in enumerate(option_matches):
        label = match.group(1).upper()
        opt_start = match.end()
        opt_end = option_matches[i + 1].start() if i + 1 < len(option_matches) else len(block)
        opt_text = normalize_text(block[opt_start:opt_end])
        options.append({"label": label, "text": opt_text})

    return stem, options


def question_y_positions(page: fitz.Page) -> list[tuple[int, float]]:
    found: list[tuple[int, float]] = []
    page_dict = page.get_text("dict")

    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines = block.get("lines", [])
        for line in lines:
            spans = line.get("spans", [])
            if not spans:
                continue
            line_text = "".join(span.get("text", "") for span in spans).strip()
            match = re.match(r"^\s*(?:Q\s*)?(\d{1,4})[\.)]\s+", line_text)
            if match:
                q_no = int(match.group(1))
                y0 = float(line.get("bbox", [0, 0, 0, 0])[1])
                found.append((q_no, y0))

    found.sort(key=lambda item: item[1])
    return found


def assign_image_to_question(image_y: float, page_questions: list[tuple[int, float]]) -> int | None:
    if not page_questions:
        return None

    # Attach image to the nearest question that starts above the image; fallback to the first.
    best_q = page_questions[0][0]
    for q_no, q_y in page_questions:
        if q_y <= image_y:
            best_q = q_no
        else:
            break

    return best_q


def sanitize_bbox(rect: fitz.Rect, page: fitz.Page) -> fitz.Rect:
    page_rect = page.rect
    x0 = max(page_rect.x0, rect.x0)
    y0 = max(page_rect.y0, rect.y0)
    x1 = min(page_rect.x1, rect.x1)
    y1 = min(page_rect.y1, rect.y1)
    return fitz.Rect(x0, y0, x1, y1)


def rect_overlaps_segment(rect: fitz.Rect, seg: PageSegment) -> bool:
    if seg.page <= 0:
        return False
    return rect.y0 < seg.y1 and rect.y1 > seg.y0


def segment_for_rect_center(page: int, rect: fitz.Rect, segments_by_page: dict[int, list[PageSegment]]) -> int | None:
    segs = segments_by_page.get(page, [])
    if not segs:
        return None

    center_y = (rect.y0 + rect.y1) / 2.0
    for seg in segs:
        if seg.y0 <= center_y <= seg.y1:
            return seg.question_number

    # Fallback: nearest by vertical distance.
    nearest = min(segs, key=lambda s: min(abs(center_y - s.y0), abs(center_y - s.y1)))
    return nearest.question_number


def merge_rects(rects: list[fitz.Rect], gap: float = 8.0) -> list[fitz.Rect]:
    if not rects:
        return []

    merged: list[fitz.Rect] = []
    for rect in sorted(rects, key=lambda r: (r.y0, r.x0)):
        current = fitz.Rect(rect)
        did_merge = False
        for idx, existing in enumerate(merged):
            padded = fitz.Rect(existing.x0 - gap, existing.y0 - gap, existing.x1 + gap, existing.y1 + gap)
            if padded.intersects(current):
                merged[idx] = fitz.Rect(
                    min(existing.x0, current.x0),
                    min(existing.y0, current.y0),
                    max(existing.x1, current.x1),
                    max(existing.y1, current.y1),
                )
                did_merge = True
                break
        if not did_merge:
            merged.append(current)

    return merged


def compute_question_segments(
    doc: fitz.Document,
    start_page: int,
    valid_questions: set[int],
) -> dict[int, list[PageSegment]]:
    segments_by_page: dict[int, list[PageSegment]] = {}
    active_question: int | None = None

    for page_index in range(start_page, doc.page_count):
        page = doc.load_page(page_index)
        page_number = page_index + 1
        page_height = page.rect.height
        q_positions = [(q, y) for q, y in question_y_positions(page) if q in valid_questions]

        page_segments: list[PageSegment] = []
        if q_positions:
            first_q, first_y = q_positions[0]
            if active_question is not None and first_y > 0:
                page_segments.append(
                    PageSegment(question_number=active_question, page=page_number, y0=0.0, y1=first_y)
                )

            for i, (q_no, q_y) in enumerate(q_positions):
                next_y = q_positions[i + 1][1] if i + 1 < len(q_positions) else page_height
                if next_y > q_y:
                    page_segments.append(
                        PageSegment(question_number=q_no, page=page_number, y0=max(0.0, q_y), y1=min(page_height, next_y))
                    )

            active_question = q_positions[-1][0]
        elif active_question is not None:
            page_segments.append(PageSegment(question_number=active_question, page=page_number, y0=0.0, y1=page_height))

        if page_segments:
            segments_by_page[page_number] = page_segments

    return segments_by_page


def save_clip(page: fitz.Page, rect: fitz.Rect, out_path: Path, dpi: int = 200) -> None:
    clipped = sanitize_bbox(rect, page)
    if clipped.width < 2 or clipped.height < 2:
        return
    pix = page.get_pixmap(clip=clipped, dpi=dpi, alpha=False)
    pix.save(out_path)


def intersection_ratio(a: fitz.Rect, b: fitz.Rect) -> float:
    inter = a & b
    if inter.is_empty:
        return 0.0
    denom = max(1.0, a.width * a.height)
    return (inter.width * inter.height) / denom


def extract_table_assets(
    doc: fitz.Document,
    pdf_path: Path,
    start_page: int,
    image_dir: Path,
    segments_by_page: dict[int, list[PageSegment]],
) -> list[VisualAsset]:
    if pdfplumber is None:
        return []

    assets: list[VisualAsset] = []
    with pdfplumber.open(str(pdf_path)) as pl_doc:
        for page_index in range(start_page, min(doc.page_count, len(pl_doc.pages))):
            pl_page = pl_doc.pages[page_index]
            fitz_page = doc.load_page(page_index)
            page_number = page_index + 1
            table_idx = 0

            # Explicit settings improve stability on ruled and lightly ruled tables.
            tables = pl_page.find_tables(
                table_settings={
                    "vertical_strategy": "lines",
                    "horizontal_strategy": "lines",
                    "intersection_tolerance": 5,
                    "snap_tolerance": 3,
                }
            )

            for table in tables:
                table_idx += 1
                x0, y0, x1, y1 = table.bbox
                rect = fitz.Rect(float(x0), float(y0), float(x1), float(y1))
                assigned_q = segment_for_rect_center(page_number, rect, segments_by_page)
                prefix = f"q{assigned_q}" if assigned_q is not None else "unassigned"
                filename = f"{prefix}_p{page_number}_table{table_idx}.png"
                file_path = image_dir / filename
                save_clip(fitz_page, rect, file_path, dpi=220)

                data = table.extract() or []
                rows = len(data)
                cols = max((len(row) for row in data), default=0)

                assets.append(
                    VisualAsset(
                        asset_type="table",
                        page=page_number,
                        question_number=assigned_q,
                        path=str(file_path.as_posix()),
                        bbox=[rect.x0, rect.y0, rect.x1, rect.y1],
                        meta={"rows": rows, "cols": cols, "data": data},
                    )
                )

    return assets


def extract_figure_assets(
    doc: fitz.Document,
    start_page: int,
    image_dir: Path,
    segments_by_page: dict[int, list[PageSegment]],
    table_assets: list[VisualAsset],
) -> list[VisualAsset]:
    assets: list[VisualAsset] = []
    table_rects_by_page: dict[int, list[fitz.Rect]] = {}
    for asset in table_assets:
        table_rects_by_page.setdefault(asset.page, []).append(fitz.Rect(*asset.bbox))

    for page_index in range(start_page, doc.page_count):
        page = doc.load_page(page_index)
        page_number = page_index + 1

        drawing_rects: list[fitz.Rect] = []
        for draw in page.get_drawings():
            rect = draw.get("rect")
            if rect is None:
                continue
            r = fitz.Rect(rect)
            if r.width >= 3 and r.height >= 3:
                drawing_rects.append(r)

        embedded_image_rects: list[fitz.Rect] = []
        for img_tuple in page.get_images(full=True):
            xref = img_tuple[0]
            for img_rect in page.get_image_rects(xref):
                r = fitz.Rect(img_rect)
                if r.width >= 10 and r.height >= 10:
                    embedded_image_rects.append(r)

        text_blocks = [
            fitz.Rect(*blk[0:4])
            for blk in page.get_text("blocks")
            if len(blk) >= 5 and isinstance(blk[4], str) and blk[4].strip()
        ]

        for seg_idx, seg in enumerate(segments_by_page.get(page_number, []), start=1):
            seg_box = fitz.Rect(0, seg.y0, page.rect.width, seg.y1)
            candidates: list[fitz.Rect] = []

            for rect in drawing_rects + embedded_image_rects:
                if not rect_overlaps_segment(rect, seg):
                    continue
                is_table_piece = False
                for t_rect in table_rects_by_page.get(page_number, []):
                    if intersection_ratio(rect, t_rect) > 0.5:
                        is_table_piece = True
                        break
                if not is_table_piece:
                    candidates.append(rect)

            if len(candidates) < 4:
                continue

            merged = merge_rects(candidates, gap=12.0)
            meaningful = [r for r in merged if r.width * r.height >= 2500 and r.width >= 30 and r.height >= 25]
            if not meaningful:
                continue

            union = fitz.Rect(meaningful[0])
            for r in meaningful[1:]:
                union |= r

            union = fitz.Rect(union.x0 - 10, union.y0 - 10, union.x1 + 10, union.y1 + 10)
            union = sanitize_bbox(union, page)
            if not rect_overlaps_segment(union, seg):
                continue

            # Include nearby text labels used inside diagrams (state labels, node names, etc.).
            expanded = fitz.Rect(union.x0 - 8, union.y0 - 8, union.x1 + 8, union.y1 + 8)
            for t_rect in text_blocks:
                if t_rect.intersects(expanded) and rect_overlaps_segment(t_rect, seg):
                    union |= t_rect

            union = sanitize_bbox(union, page)
            if union.width < 40 or union.height < 30:
                continue

            filename = f"q{seg.question_number}_p{page_number}_fig{seg_idx}.png"
            file_path = image_dir / filename
            save_clip(page, union, file_path, dpi=220)

            if not file_path.exists() or file_path.stat().st_size == 0:
                continue

            assets.append(
                VisualAsset(
                    asset_type="image",
                    page=page_number,
                    question_number=seg.question_number,
                    path=str(file_path.as_posix()),
                    bbox=[union.x0, union.y0, union.x1, union.y1],
                    meta={},
                )
            )

    return assets


def scrape_pdf(pdf_path: Path, output_dir: Path, start_page: int | None = None) -> Path:
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    doc = fitz.open(pdf_path)
    try:
        detected_start = detect_first_question_page(doc)
        use_start = detected_start if start_page is None else max(0, start_page - 1)

        combined_text, marker_positions = build_combined_text(doc, use_start)
        spans = find_question_spans(combined_text)

        questions: list[dict[str, Any]] = []
        for span in spans:
            raw_block = combined_text[span.start : span.end]
            stem, options = parse_question_block(raw_block)
            pages = pages_for_span(span, marker_positions, len(combined_text))
            questions.append(
                {
                    "number": span.number,
                    "question": stem,
                    "options": options,
                    "pages": pages,
                    "images": [],
                    "tables": [],
                }
            )

        questions.sort(key=lambda item: item["number"])

        pdf_folder = output_dir / pdf_path.stem
        image_dir = pdf_folder / "images"
        image_dir.mkdir(parents=True, exist_ok=True)

        question_numbers = {item["number"] for item in questions}
        segments_by_page = compute_question_segments(doc, use_start, question_numbers)

        table_assets = extract_table_assets(doc, pdf_path, use_start, image_dir, segments_by_page)
        figure_assets = extract_figure_assets(doc, use_start, image_dir, segments_by_page, table_assets)
        all_assets = table_assets + figure_assets

        page_to_questions: dict[int, list[int]] = {}
        for item in questions:
            for page_no in item["pages"]:
                page_to_questions.setdefault(page_no, []).append(item["number"])

        images_by_question: dict[int, list[str]] = {}
        tables_by_question: dict[int, list[dict[str, Any]]] = {}

        image_inventory: list[dict[str, Any]] = []
        for asset in all_assets:
            row: dict[str, Any] = {
                "type": asset.asset_type,
                "page": asset.page,
                "question_number": asset.question_number,
                "path": asset.path,
                "bbox": asset.bbox,
            }
            row.update(asset.meta)
            image_inventory.append(row)

            assigned_q = asset.question_number
            if assigned_q is None:
                candidates = page_to_questions.get(asset.page, [])
                if candidates:
                    assigned_q = max(candidates)
                    row["question_number"] = assigned_q

            if assigned_q is not None:
                if asset.asset_type == "image":
                    images_by_question.setdefault(assigned_q, []).append(asset.path)
                if asset.asset_type == "table":
                    tables_by_question.setdefault(assigned_q, []).append(
                        {
                            "path": asset.path,
                            "page": asset.page,
                            "bbox": asset.bbox,
                            "rows": asset.meta.get("rows", 0),
                            "cols": asset.meta.get("cols", 0),
                            "data": asset.meta.get("data", []),
                        }
                    )

        for item in questions:
            item["images"] = images_by_question.get(item["number"], [])
            item["tables"] = tables_by_question.get(item["number"], [])

        payload = {
            "source_pdf": str(pdf_path.as_posix()),
            "total_pages": doc.page_count,
            "question_pages_start": use_start + 1,
            "questions_count": len(questions),
            "questions": questions,
            "images": image_inventory,
        }

        pdf_folder.mkdir(parents=True, exist_ok=True)
        out_json = pdf_folder / "questions.json"
        out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return out_json
    finally:
        doc.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scrape question PDF into JSON and image assets")
    parser.add_argument("pdf", type=Path, help="Path to input PDF")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output"),
        help="Root output directory (default: ./output)",
    )
    parser.add_argument(
        "--start-page",
        type=int,
        default=None,
        help="Optional 1-based page number to start parsing questions (auto-detected if omitted)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    out_json = scrape_pdf(args.pdf, args.output_dir, args.start_page)
    print(f"Saved JSON: {out_json}")


if __name__ == "__main__":
    main()
