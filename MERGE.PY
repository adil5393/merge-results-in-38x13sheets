#!/usr/bin/env python3

import re
import sys
import argparse
import math
from pathlib import Path
import pypdfium2 as pdfium

# ── Paths ──────────────────────────────────────────────────
BASE         = Path(__file__).parent
COVERS_DIR   = BASE / "covers"
REPORTS_DIR  = BASE / "reports"
OUTPUT_DIR   = BASE / "output"

# ── Constants ─────────────────────────────────────────────
MM_TO_PT = 72 / 25.4
IN_TO_PT = 72.0

A4_W = 210 * MM_TO_PT
A4_H = 297 * MM_TO_PT

# 13x38 inches — two 13x19 halves joined (covers left, reports right)
HALF_W  = 19 * IN_TO_PT
SHEET_W = 38 * IN_TO_PT
SHEET_H = 13 * IN_TO_PT


# ── File-key extraction ───────────────────────────────────
def file_key(filename: str) -> str | None:
    """
    Returns a normalised key used to pair covers with reports.

    Priority 1 — leading number  : '1fp.pdf'  → '1'
                                    '10r.pdf'  → '10'
    Priority 2 — number+letter   : 'FPOR CARD - CLASS 6 A …' → '6A'
                                    'Class Report Cards 6A'   → '6A'
    """
    stem = Path(filename).stem

    # leading digits (e.g. "1fp", "10r")
    m = re.match(r'^(\d+)', stem)
    if m:
        return m.group(1)

    # number followed by a letter anywhere in the name (e.g. "CLASS 6 A")
    m = re.search(r'(\d+)\s*([A-Za-z])\b', stem)
    if m:
        return m.group(1) + m.group(2).upper()

    return None


# ── CLI Arguments ─────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(description="Report Card Imposition Tool — batch mode")
    parser.add_argument("--gap",   type=float, default=30,      help="Gap between pages in mm (default: 20)")
    parser.add_argument("--marks", action="store_true",          help="Add cut marks")
    parser.add_argument("--flip",  choices=["long", "short"],   default="long")
    return parser.parse_args()


# ── Place Page ────────────────────────────────────────────
def place_page(sheet, src_doc, index, out_doc, x, y, rotation=0):
    """
    rotation:  0   = no rotation
               90  = clockwise 90°
              -90  = anticlockwise 90°
    """
    xobj = src_doc.page_as_xobject(index, out_doc)
    obj = xobj.as_pageobject()

    if rotation == 90:
        # CW 90°: x'=y, y'=-x  →  translate so bottom-left lands at (x, y)
        matrix = pdfium.PdfMatrix(0, -1, 1, 0, x, y + A4_H)
    elif rotation == -90:
        # CCW 90°: x'=-y, y'=x  →  translate so bottom-left lands at (x, y)
        matrix = pdfium.PdfMatrix(0, 1, -1, 0, x + A4_W, y)
    else:
        matrix = pdfium.PdfMatrix(1, 0, 0, 1, x, y)

    obj.set_matrix(matrix)
    sheet.insert_obj(obj)


# ── Cut Mark ──────────────────────────────────────────────
def add_cut_mark(out_doc, page_index, cx):
    page = out_doc[page_index]

    path = pdfium.PdfPathObject.new()
    path.set_stroke_color((128, 128, 128, 255))
    path.set_line_width(0.5)
    path.move_to(cx, 0)
    path.line_to(cx, SHEET_H)
    path.set_stroke(True)

    page.insert_obj(path)
    page.gen_content()
    page.close()


# ── Impose one class ───────────────────────────────────────
def impose(covers, reports, output, gap_mm, marks, flip):

    gap = gap_mm * MM_TO_PT

    covers_doc  = pdfium.PdfDocument(covers)
    reports_doc = pdfium.PdfDocument(reports)
    out_doc     = pdfium.PdfDocument.new()

    n      = min(len(covers_doc), len(reports_doc))
    sheets = math.ceil(n / 2)

    # positions within each 13×19 half
    margin_x = (HALF_W - (2 * A4_W + gap)) / 2
    margin_y = (SHEET_H - A4_H) / 2

    left_x  = margin_x
    right_x = margin_x + A4_W + gap

    print(f"  {n} students → {sheets} sheets")

    for i in range(sheets):
        a     = i * 2
        b     = i * 2 + 1
        has_b = b < n

        sheet = out_doc.new_page(SHEET_W, SHEET_H)

        # LEFT HALF — covers
        place_page(sheet, covers_doc, a, out_doc, left_x, margin_y, rotation=90)
        if has_b:
            place_page(sheet, covers_doc, b, out_doc, right_x, margin_y, rotation=90)

        # RIGHT HALF — reports (offset by HALF_W)
        if flip == "long":
            if has_b:
                place_page(sheet, reports_doc, b, out_doc, HALF_W + left_x,  margin_y, rotation=-90)
            place_page(sheet, reports_doc, a, out_doc, HALF_W + right_x, margin_y, rotation=-90)
        else:
            place_page(sheet, reports_doc, a, out_doc, HALF_W + left_x, margin_y, rotation=-90)
            if has_b:
                place_page(sheet, reports_doc, b, out_doc, HALF_W + right_x, margin_y, rotation=-90)

        sheet.gen_content()
        sheet.close()

    if marks:
        for i in range(len(out_doc)):
            add_cut_mark(out_doc, i, HALF_W)                      # fold line
            add_cut_mark(out_doc, i, left_x + A4_W + gap / 2)     # gap in left half
            add_cut_mark(out_doc, i, HALF_W + left_x + A4_W + gap / 2)  # gap in right half

    out_doc.save(output)
    print(f"  ✅ Saved → {output}\n")


# ── Build cover/report pairs ───────────────────────────────
def build_pairs():
    covers  = {file_key(f.name): f for f in COVERS_DIR.glob("*.pdf")  if file_key(f.name)}
    reports = {file_key(f.name): f for f in REPORTS_DIR.glob("*.pdf") if file_key(f.name)}

    common = sorted(set(covers) & set(reports))

    if not common:
        print("❌ No matching class pairs found.")
        sys.exit(1)

    only_covers  = sorted(set(covers)  - set(reports))
    only_reports = sorted(set(reports) - set(covers))

    if only_covers:
        print(f"⚠️  Covers with no matching report:  {', '.join(only_covers)}")
    if only_reports:
        print(f"⚠️  Reports with no matching cover:  {', '.join(only_reports)}")

    return [(code, covers[code], reports[code]) for code in common]


# ── Entry ──────────────────────────────────────────────────
def main():
    args = parse_args()

    OUTPUT_DIR.mkdir(exist_ok=True)

    pairs = build_pairs()
    print(f"\nFound {len(pairs)} class(es): {', '.join(c for c, *_ in pairs)}\n")

    for code, cover_path, report_path in pairs:
        output = OUTPUT_DIR / f"{code}_imposed.pdf"
        print(f"[{code}]  {cover_path.name}")
        print(f"      {report_path.name}")
        impose(str(cover_path), str(report_path), str(output), args.gap, args.marks, args.flip)

    print(f"All done. Output in: {OUTPUT_DIR}\n")


if __name__ == "__main__":
    main()
