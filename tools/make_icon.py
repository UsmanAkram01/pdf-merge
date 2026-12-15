"""Draw the app icon (two page sheets, the front one blue with text lines) into assets/app.ico.
Run: py -3.15 tools/make_icon.py   (uses PyMuPDF only; the ICO holds PNG images, Windows Vista+)."""
import os, struct
import pymupdf

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(PROJ, "assets", "app.ico")
SIZES = (16, 24, 32, 48, 64, 128, 256)


def draw() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=256, height=256)
    sh = page.new_shape()
    # back sheet: white with a grey outline, tilted look by offset
    sh.draw_rect(pymupdf.Rect(30, 16, 170, 196), radius=0.08); sh.finish(color=(0.62, 0.66, 0.72), fill=(1, 1, 1), width=8)
    # front sheet: blue, folded corner
    pts = [pymupdf.Point(86, 60), pymupdf.Point(196, 60), pymupdf.Point(230, 94), pymupdf.Point(230, 240), pymupdf.Point(86, 240)]
    sh.draw_polyline(pts + [pts[0]]); sh.finish(color=(0.11, 0.33, 0.75), fill=(0.18, 0.44, 0.87), width=6, closePath=True)
    sh.draw_polyline([pymupdf.Point(196, 60), pymupdf.Point(196, 94), pymupdf.Point(230, 94)])
    sh.finish(color=(0.11, 0.33, 0.75), fill=(0.55, 0.72, 0.96), width=6, closePath=True)
    for y in (122, 152, 182, 212):  # text lines
        sh.draw_line(pymupdf.Point(108, y), pymupdf.Point(208 if y != 212 else 170, y))
    sh.finish(color=(1, 1, 1), width=12, lineCap=1)
    sh.commit()
    return doc.tobytes()


def main():
    src = pymupdf.open("pdf", draw())
    pngs = []
    for s in SIZES:
        pix = src[0].get_pixmap(matrix=pymupdf.Matrix(s / 256, s / 256), alpha=True)
        pngs.append((s, pix.tobytes("png")))
    head = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for s, data in pngs:
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), offset + len(blobs))
        blobs += data
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "wb") as f:
        f.write(head + entries + blobs)
    with open(os.path.join(os.path.dirname(OUT), "app-256.png"), "wb") as f:
        f.write(pngs[-1][1])
    print(OUT, os.path.getsize(OUT), "bytes")


if __name__ == "__main__":
    main()
