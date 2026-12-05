#!/usr/bin/env python3
"""Strict 1-page layout, spill/overflow, sign-wrap, and CRO-narrative QA gate for one-pager."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

from weasyprint import HTML


def _iter_boxes(box: Any):
    yield box
    for child in getattr(box, "children", ()) or ():
        yield from _iter_boxes(child)


def check_one_pager(slug: str, out_dir: Path, repo_root: Path) -> list[str]:
    errors: list[str] = []
    html_path = out_dir / f"{slug}.html"
    md_path = out_dir / f"{slug}.md"
    pdf_path = out_dir / f"{slug}.pdf"

    for p in (html_path, md_path, pdf_path):
        if not p.exists() or p.stat().st_size == 0:
            errors.append(f"Missing or empty file: {p}")
    if errors:
        return errors

    html_text = html_path.read_text(encoding="utf-8")
    md_text = md_path.read_text(encoding="utf-8")

    # 1. HTML containment check
    n_tables = len(re.findall(r"<table\b", html_text))
    n_wraps = len(re.findall(r'class="table-wrap"', html_text))
    if n_wraps < n_tables:
        errors.append(f"HTML spill risk: {n_tables} tables vs {n_wraps} .table-wrap containers.")

    # 2. Strict 1-Page WeasyPrint Layout Check
    doc = HTML(string=html_text, base_url=str(repo_root)).render()
    n_pages = len(doc.pages)
    if n_pages != 1:
        errors.append(f"STRICT 1-PAGE VIOLATION: rendered {n_pages} pages (must be exactly 1).")

    for idx, page in enumerate(doc.pages, start=1):
        pw = float(page.width)
        ph = float(page.height)
        content_right_limit = pw - 0.34 * 96.0 + 6.0
        min_y, max_y = ph, 0.0
        overflows = []
        split_signs = []

        for box in _iter_boxes(page._page_box):
            btype = type(box).__name__
            bx = float(getattr(box, "position_x", 0.0))
            by = float(getattr(box, "position_y", 0.0))
            bw = float(getattr(box, "width", 0.0))
            bh = float(getattr(box, "height", 0.0))
            if btype == "MarginBox" or by > ph - 32:
                continue
            if btype in ("TableBox", "TableRowBox", "TableCellBox", "ReplacedBox"):
                if bx + bw > content_right_limit:
                    overflows.append(f"{btype} right={bx+bw:.1f}px > {content_right_limit:.1f}px")
            if btype in ("TextBox", "TableRowBox", "ReplacedBox") and bh > 0 and bw > 0:
                if by >= 0 and by + bh <= ph - 32:
                    min_y = min(min_y, by)
                    max_y = max(max_y, by + bh)
            if btype == "TextBox" and str(getattr(box, "text", "")).strip() in ("+", "-"):
                split_signs.append(f"Orphaned sign at y={by:.1f}")

        usable_h = ph - (0.28 + 0.36) * 96.0
        fill_pct = 100.0 * max(0.0, max_y - min_y) / max(1.0, usable_h)
        print(f"  One-Pager Page {idx}/{n_pages}: vertical_fill={fill_pct:5.1f}% | overflows={len(overflows)} | split_signs={len(split_signs)}")
        if overflows:
            errors.append(f"Page {idx} overflow: {'; '.join(overflows[:3])}")
        if split_signs:
            errors.append(f"Page {idx} split +/- sign: {split_signs[:3]}")
        if n_pages == 1 and fill_pct < 62.0:
            errors.append(f"Sparse one-pager: vertical_fill={fill_pct:.1f}% < 62%.")

    # 3. Narrative check
    for marker in ("So What?:", "Close-the-Loop"):
        if marker not in html_text:
            errors.append(f"HTML missing required narrative block: {marker}")
    if "So What?" not in md_text:
        errors.append("Markdown missing required 'So What?' block")

    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify strict 1-page layout and narrative QA for one-pager.")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--out-dir", default=str(Path(__file__).resolve().parents[4] / "reports" / "one-pagers"))
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[4]
    errs = check_one_pager(args.slug, Path(args.out_dir), repo_root)
    if errs:
        print("\nONE-PAGER QA FAILED:")
        for e in errs:
            print(f"  [FAIL] {e}")
        sys.exit(1)
    print("\nONE-PAGER QA PASSED: strictly 1 page, zero spills, zero sign-wraps, balanced density, 'So What?' verified.")


if __name__ == "__main__":
    main()
