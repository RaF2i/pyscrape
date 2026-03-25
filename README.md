# PDF Question Scraper

Extracts MCQ-style questions from PDFs into structured JSON and exports visual assets.

Visual extraction includes:
- Diagram/figure crops (vector drawings and embedded images)
- Table detection + cropped table images
- Structured table data per question (`tables[].data`)

## Run with uv

```bash
uv sync
uv run pdf-scrape q/2025A_FE-A_Questions.pdf --output-dir output
```

Output JSON per question now includes:
- `images`: figure/diagram image paths
- `tables`: structured table objects with `path`, `rows`, `cols`, and `data`

Optional:

```bash
uv run pdf-scrape q/2025A_FE-A_Questions.pdf --output-dir output --start-page 3
```
