from __future__ import annotations

import argparse
from pathlib import Path

from pdf_question_scraper import scrape_pdf


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run PDF question scraping with dynamic PDF path"
    )
    parser.add_argument(
        "--pdf",
        type=str,
        default=None,
        help="Path to the PDF file. If omitted, you will be prompted.",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="output",
        help="Output root directory (default: output)",
    )
    parser.add_argument(
        "--start-page",
        type=int,
        default=None,
        help="Optional 1-based question start page (auto-detect if omitted)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    pdf_input = args.pdf
    if not pdf_input:
        pdf_input = input("Enter PDF path: ").strip()

    if not pdf_input:
        raise SystemExit("No PDF path provided.")

    pdf_path = Path(pdf_input)
    output_dir = Path(args.output_dir)

    out_json = scrape_pdf(pdf_path, output_dir, args.start_page)
    print(f"Done. JSON saved at: {out_json}")


if __name__ == "__main__":
    main()
