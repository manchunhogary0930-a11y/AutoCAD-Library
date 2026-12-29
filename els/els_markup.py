"""Add review comments to a PDF as real annotations (they appear in the comment list of Acrobat or Bluebeam).

Use on any ELS drawing:  python3 els_markup.py drawing.pdf comments.json marked.pdf
comments.json: [{"page": 1, "find": "TOE LEVEL", "severity": "Major", "text": "..."},
                {"page": 2, "rect_mm": [x, y, w, h], "severity": "Query", "text": "..."}]
rect_mm is measured from the lower-left corner of the sheet. "find" clouds the first match of that text.
"""
import json
import sys

import pymupdf

COL = {"Major": (.85, .1, .1), "Minor": (.9, .5, 0), "Query": (.1, .3, .85)}
MM = 72 / 25.4


def mark(src, comments, dst, author="ELS review"):
    doc = pymupdf.open(src)
    missed, used = [], {}
    for i, c in enumerate(comments, 1):
        if not 1 <= int(c["page"]) <= len(doc):
            missed.append(f"R{i}: page {c['page']} does not exist")
            continue
        page = doc[int(c["page"]) - 1]
        if c.get("rect_mm"):
            x, y, w, h = [v * MM for v in c["rect_mm"]]
            r = pymupdf.Rect(x, page.rect.height - y - h, x + w, page.rect.height - y) * page.derotation_matrix
        else:
            hit = page.search_for(c.get("find", "")) if c.get("find") else []
            if hit:
                r = hit[0] + (-6, -6, 6, 6)
            else:
                missed.append(f"R{i}: text '{c.get('find')}' not found, comment placed at the top left")
                r = pymupdf.Rect(70, 40, 330, 80)
        col = COL.get(c.get("severity"), COL["Query"])
        key = (c["page"], tuple(round(v) for v in r))
        n = used[key] = used.get(key, 0) + 1
        if n == 1:
            a = page.add_rect_annot(r)
            a.set_colors(stroke=col)
            a.set_border(width=1.5, clouds=2)
        else:                                       # same place: tag only, no second cloud
            a = page.add_text_annot((r.x0 - 56, r.y0 + 18 * (n - 1)), "")
            a.set_colors(stroke=col)
        a.set_info(title=author, subject=c.get("severity", "Query"), content=f"R{i} [{c.get('severity', 'Query')}] {c['text']}")
        a.update()
        t = pymupdf.Rect(r.x0 - 36, r.y0 + 18 * (n - 1), r.x0 - 5, r.y0 + 18 * (n - 1) + 17)
        f = page.add_freetext_annot(t, f"R{i}", fontsize=10, text_color=(1, 1, 1), fill_color=col, align=1, rotate=page.rotation)
        f.set_info(title=author, content=f"R{i}")
        f.update()
    doc.save(dst, deflate=True, garbage=3)
    return missed


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    for m in mark(sys.argv[1], json.load(open(sys.argv[2])), sys.argv[3]):
        print("WARNING", m)
