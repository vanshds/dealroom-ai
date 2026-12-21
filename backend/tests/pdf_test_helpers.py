"""Hand-built minimal PDFs for extraction tests.

pypdf can read these without any PDF-authoring dependency in
requirements.txt - each page is a minimal set of PDF objects with a single
text-drawing content stream.
"""

from __future__ import annotations

import io


def _escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def build_pdf(page_texts: list[str]) -> bytes:
    """Builds a PDF with one page per entry in `page_texts` (use "" for a
    page with no extractable text)."""
    objs: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>"]

    num_pages = len(page_texts)
    page_obj_start = 3
    kids = " ".join(f"{page_obj_start + i} 0 R" for i in range(num_pages))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {num_pages} >>".encode())

    font_obj_num = page_obj_start + num_pages
    content_obj_start = font_obj_num + 1

    for i in range(num_pages):
        content_obj_num = content_obj_start + i
        objs.append(
            (
                f"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 {font_obj_num} 0 R >> >> "
                f"/MediaBox [0 0 200 200] /Contents {content_obj_num} 0 R >>"
            ).encode()
        )

    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for text in page_texts:
        if text:
            content = f"BT /F1 12 Tf 10 100 Td ({_escape(text)}) Tj ET".encode("latin-1")
        else:
            content = b""
        stream_obj = f"<< /Length {len(content)} >>\nstream\n".encode("latin-1") + content + b"\nendstream"
        objs.append(stream_obj)

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, start=1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode())
        out.write(obj)
        out.write(b"\nendobj\n")

    xref_offset = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(b"trailer\n")
    out.write(f"<< /Size {len(objs) + 1} /Root 1 0 R >>\n".encode())
    out.write(b"startxref\n")
    out.write(f"{xref_offset}\n".encode())
    out.write(b"%%EOF")
    return out.getvalue()


def build_corrupt_pdf() -> bytes:
    return b"%PDF-1.4\nthis is not a valid pdf body at all"
