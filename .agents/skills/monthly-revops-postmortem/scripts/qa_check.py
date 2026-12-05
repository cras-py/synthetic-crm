#!/usr/bin/env python3
"""Automated formatting, spill/overflow, whitespace density, and CRO-narrative QA gate."""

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


def check_report(html_path: Path, md_path: Path, pdf_path: Path, repo_root: Path) -> list[str]:
    """Run automated QA checks on rendered HTML, Markdown, and PDF reports.

    Returns a list of error strings (empty list == PASS).
    """
    errors: list[str] = []
    warnings: list[str] = []

    for p in (html_path, md_path, pdf_path):
        if not p.exists() or p.stat().st_size == 0:
            errors.append(f"Missing or empty report file: {p}")
    if errors:
        return errors

    html_text = html_path.read_text(encoding="utf-8")
    md_text = md_path.read_text(encoding="utf-8")

    # 1. HTML Structural Containment Check (every <table> inside .table-wrap, overflow-x: auto present)
    n_tables = len(re.findall(r"<table\b", html_text))
    n_wraps = len(re.findall(r'class="table-wrap"', html_text))
    if n_wraps < n_tables:
        errors.append(f"HTML spill risk: found {n_tables} <table> elements but only {n_wraps} .table-wrap containers.")
    if "overflow-x: auto" not in html_text:
        errors.append("HTML spill risk: missing 'overflow-x: auto' rule for wide matrices.")

    # 2. Render WeasyPrint layout tree to inspect EXACT page geometry, overflow, & whitespace density
    doc = HTML(string=html_text, base_url=str(repo_root)).render()
    n_pages = len(doc.pages)
    if n_pages > 6:
        errors.append(f"PDF page bloat: {n_pages} pages (target <= 6 dense landscape pages).")

    print(f"QA Layout Inspection ({n_pages} pages):")
    for idx, page in enumerate(doc.pages, start=1):
        pw = float(page.width)
        ph = float(page.height)
        right_margin = 0.36 * 96.0  # CSS px (96 dpi)
        # Page 1 banner intentionally spans full bleed; body content starts inside container
        max_allowed_right = pw + 2.0
        content_right_limit = pw - right_margin + 6.0

        min_y = ph
        max_y = 0.0
        overflow_boxes: list[str] = []
        broken_sign_hits: list[str] = []

        for box in _iter_boxes(page._page_box):
            btype = type(box).__name__
            bx = float(getattr(box, "position_x", 0.0))
            by = float(getattr(box, "position_y", 0.0))
            bw = float(getattr(box, "width", 0.0))
            bh = float(getattr(box, "height", 0.0))

            # Skip MarginBox (running page footer) when measuring main content density
            if btype == "MarginBox" or by > ph - 38:
                continue

            if btype in ("TableBox", "TableRowBox", "TableCellBox", "ReplacedBox"):
                right_edge = bx + bw
                if right_edge > content_right_limit:
                    overflow_boxes.append(f"{btype} right={right_edge:.1f}px > limit={content_right_limit:.1f}px")

            # Measure true leaf content height (not full-page wrapper BlockBoxes)
            if btype in ("TextBox", "TableRowBox", "ReplacedBox") and bh > 0 and bw > 0:
                if by >= 0 and by + bh <= ph - 38:
                    min_y = min(min_y, by)
                    max_y = max(max_y, by + bh)

            if btype == "TextBox":
                txt = str(getattr(box, "text", "")).strip()
                if txt in ("+", "-"):
                    broken_sign_hits.append(f"Orphaned sign '{txt}' at y={by:.1f}")

        usable_h = ph - (0.34 + 0.44) * 96.0
        fill_pct = 100.0 * max(0.0, max_y - min_y) / max(1.0, usable_h)
        status = "OK"
        if overflow_boxes:
            status = "OVERFLOW"
            errors.append(f"Page {idx} horizontal spill: {'; '.join(overflow_boxes[:3])}")
        if broken_sign_hits:
            status = "WRAP_ERR"
            errors.append(f"Page {idx} split +/- sign from currency: {broken_sign_hits[:3]}")
        if fill_pct < 55.0:
            status = "SPARSE"
            errors.append(f"Page {idx} has excessive whitespace (vertical fill {fill_pct:.1f}% < 55% threshold).")

        print(f"  Page {idx}/{n_pages}: vertical_fill={fill_pct:5.1f}% | overflows={len(overflow_boxes)} | split_signs={len(broken_sign_hits)} [{status}]")

    # 3. Proactive CRO Narrative & "So What?" Completeness Check
    required_html_markers = [
        ("How to Read This Table", "Missing 'How to Read' guide in Metric Decomposition"),
        ("CRO Bottom Line", "Missing Executive Summary CRO Bottom Line / So What"),
        ("Blended ASP Mix vs. Rate", "Missing Blended ASP Mix vs. Rate readout"),
        ("So What? (Account vs. Pillar Retention)", "Missing Retention 'So What?' callout"),
        ("So What? (Slippage &amp; Coverage)", "Missing Pipeline 'So What?' callout"),
        ("So What? (Funnel &amp; Hygiene Risk)", "Missing Funnel & Hygiene 'So What?' callout"),
        ("Close-the-Loop", "Missing Close-the-Loop leadership action items"),
        ("TIE-OUT PASS ($0.00)", "Missing $0.00 reconciliation pass badge"),
    ]
    for marker, msg in required_html_markers:
        if marker not in html_text:
            errors.append(f"HTML narrative QA: {msg}")

    for marker in ("How to Read This Table", "So What", "Close-the-Loop", "PASS ($0.00)"):
        if marker not in md_text:
            errors.append(f"Markdown narrative QA: missing required section/callout '{marker}'")

    for w in warnings:
        print(f"  WARN: {w}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Run formatting, overflow, density, and narrative QA on TableStack reports.")
    parser.add_argument("--month", required=True, help="Target month YYYY-MM")
    parser.add_argument("--reports-dir", default=str(Path(__file__).resolve().parents[4] / "reports"))
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[4]
    rdir = Path(args.reports_dir)
    errs = check_report(
        html_path=rdir / f"{args.month}-postmortem.html",
        md_path=rdir / f"{args.month}-postmortem.md",
        pdf_path=rdir / f"{args.month}-postmortem.pdf",
        repo_root=repo_root,
    )
    if errs:
        print("\nQA CHECK FAILED:")
        for e in errs:
            print(f"  [FAIL] {e}")
        sys.exit(1)
    print("\nQA CHECK PASSED: zero spills, zero sign-wraps, balanced page density, all CRO 'So What?' blocks verified.")


if __name__ == "__main__":
    main()
