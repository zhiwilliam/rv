"""Minimal multi-page PDF writer (Helvetica) — no extra dependencies."""

from __future__ import annotations

from pathlib import Path


def _escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", "")
    )


def _wrap(text: str, width: int = 90) -> list[str]:
    # ASCII-ish wrap; CJK kept as-is (may overrun slightly — ok for acceptance pack)
    lines: list[str] = []
    for raw in text.split("\n"):
        if not raw:
            lines.append("")
            continue
        # Prefer wrapping on spaces when present
        if " " in raw and len(raw) > width:
            buf = ""
            for word in raw.split(" "):
                trial = f"{buf} {word}".strip()
                if len(trial) <= width:
                    buf = trial
                else:
                    if buf:
                        lines.append(buf)
                    buf = word
            if buf:
                lines.append(buf)
        elif len(raw) > width:
            for i in range(0, len(raw), width):
                lines.append(raw[i : i + width])
        else:
            lines.append(raw)
    return lines


def write_text_pdf(path: Path | str, title: str, body: str, *, lines_per_page: int = 48) -> str:
    """Write a simple text PDF. Non-Latin glyphs may show as missing in some viewers;
    Markdown companion remains the canonical detailed report.
    """
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # Prefer Latin transliteration-friendly header; keep body but strip chars outside Latin-1
    # for the built-in Helvetica encoding so PDF stays valid.
    def to_pdf_safe(s: str) -> str:
        return "".join(ch if ord(ch) < 256 else "?" for ch in s)

    all_lines = _wrap(to_pdf_safe(f"{title}\n\n{body}"))
    pages: list[list[str]] = []
    for i in range(0, max(len(all_lines), 1), lines_per_page):
        pages.append(all_lines[i : i + lines_per_page])

    objects: list[bytes] = []

    def add_obj(data: bytes) -> int:
        objects.append(data)
        return len(objects)

    # 1: catalog, 2: pages node — filled later
    add_obj(b"<< /Type /Catalog /Pages 2 0 R >>")
    add_obj(b"<< /Type /Pages /Kids [] /Count 0 >>")  # placeholder

    page_ids: list[int] = []
    for page_lines in pages:
        content_parts = ["BT /F1 10 Tf 50 780 Td 12 TL"]
        first = True
        for line in page_lines:
            esc = _escape(line)
            if first:
                content_parts.append(f"({esc}) Tj")
                first = False
            else:
                content_parts.append(f"T* ({esc}) Tj")
        content_parts.append("ET")
        stream = "\n".join(content_parts).encode("latin-1", errors="replace")
        content_id = add_obj(
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
        )
        page_id = add_obj(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Contents {content_id} 0 R "
                f"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>"
            ).encode("ascii")
        )
        page_ids.append(page_id)

    # Fix pages object (index 1)
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")

    # Assemble
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{i} 0 obj\n".encode("ascii"))
        buf.extend(obj)
        buf.extend(b"\nendobj\n")
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    out.write_bytes(bytes(buf))
    return str(out.resolve())
