import pymupdf as f, re
p = r"..\deliverables\PGRE_Audit_Report_2026-11-25.pdf"
d = f.open(p)
full = "".join(pg.get_text() for pg in d)
bad = sorted({c for c in full if ord(c) > 127})
print("pages:", d.page_count)
print("non_ascii_chars:", len(bad), [hex(ord(c)) for c in bad])
print("mojibake_hits:", sum(full.count(x) for x in ["\u00c2", "\u00e2\u0080", "\u00ef\u00bf\u00bd"]))
for k in ["L-01", "L-15", "F-01", "F-11", "X-01", "X-02", "OUT OF SCOPE", "BLOCKED",
          "Professional assessment", "36,797,623.13", "717 units", "Page 2 of 2"]:
    print("present" if k in full else "MISSING", ":", k)
print("replacement_char:", full.count("\ufffd"))
for i, pg in enumerate(d):
    blocks = [b for b in pg.get_text("blocks") if b[6] == 0]
    ov = 0
    for a in range(len(blocks)):
        for b in range(a + 1, len(blocks)):
            x0 = max(blocks[a][0], blocks[b][0]); x1 = min(blocks[a][2], blocks[b][2])
            y0 = max(blocks[a][1], blocks[b][1]); y1 = min(blocks[a][3], blocks[b][3])
            if x1 - x0 > 2 and y1 - y0 > 2:
                ov += 1
    last = max(b[3] for b in blocks)
    print(f"page {i+1}: blocks={len(blocks)} overlaps={ov} last_y={last:.1f} frame_bottom=808")
