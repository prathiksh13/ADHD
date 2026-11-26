"""Attune blue-and-white PDF rendering for EEG analysis and research reports.

Renders multi-page A4 PDF documents with Attune branding, headers/footers,
page numbers, structured summary boxes, wrapped text, and embedded JPEG charts
generated from real analysis measurements (no fabricated data).
"""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

from PIL import Image

PAGE_WIDTH, PAGE_HEIGHT = 595, 842
MARGIN = 48
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN
LINE_HEIGHT = 14
MAX_CHARS = 94

# Attune blue-and-white palette (RGB 0..1)
BLUE_PRIMARY = "0.145 0.388 0.922"   # #2563EB
BLUE_DARK = "0.118 0.227 0.541"      # #1E3A8A
BLUE_TINT = "0.937 0.965 1.000"      # #EFF6FF
SLATE_BORDER = "0.800 0.847 0.910"   # #CBD5E1
SLATE_TEXT = "0.059 0.090 0.165"     # #0F172A
SLATE_MUTED = "0.392 0.455 0.545"    # #64748B


def _escape(text: str) -> str:
    safe = text.encode("latin-1", "replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text: str, width: int = MAX_CHARS) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        words = paragraph.split(" ")
        current = ""
        for word in words:
            if len(word) > width:
                if current:
                    lines.append(current)
                    current = ""
                for idx in range(0, len(word), width):
                    lines.append(word[idx : idx + width])
                continue
            candidate = f"{current} {word}".strip()
            if len(candidate) > width and current:
                lines.append(current)
                current = word
            else:
                current = candidate
        lines.append(current)
    return lines


def _fmt(value: Any, suffix: str = "") -> str:
    return "not available" if value is None else f"{value}{suffix}"


def _to_jpeg_xobject(raw_image_bytes: bytes) -> tuple[bytes, int, int] | None:
    try:
        with Image.open(io.BytesIO(raw_image_bytes)) as img:
            rgb = img.convert("RGB")
            width, height = rgb.size
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=88, optimize=True)
            return buf.getvalue(), width, height
    except Exception:
        return None


def report_lines(report: dict[str, Any]) -> list[tuple[str, str]]:
    """(style, text) pairs for legacy CPT reports."""
    content = report.get("content") or {}
    metrics = content.get("metrics") or {}
    created = report.get("created_at")
    created_text = created.strftime("%Y-%m-%d %H:%M UTC") if isinstance(created, datetime) else str(created)

    lines: list[tuple[str, str]] = [
        ("title", "Attune research report"),
        ("body", f"Report ID: {report.get('id')}"),
        ("body", f"Created: {created_text}"),
        ("body", f"Template: {report.get('template_version')}"),
        ("body", ""),
        ("heading", "Summary of saved runs"),
        ("body", f"Saved runs included: {_fmt(content.get('summary_count'))}"),
        ("body", f"Trials: {_fmt(metrics.get('trial_count'))}"),
        ("body", f"Accuracy: {_fmt(metrics.get('accuracy_percent'), '%')}"),
        ("body", f"Mean hit reaction time: {_fmt(metrics.get('mean_hit_reaction_time_ms'), ' ms')}"),
        ("body", ""),
        ("heading", "Response counts"),
        ("body", f"Hits: {_fmt(metrics.get('hit_count'))}    Misses: {_fmt(metrics.get('miss_count'))}"),
        (
            "body",
            f"False alarms: {_fmt(metrics.get('false_alarm_count'))}    "
            f"Correct rejections: {_fmt(metrics.get('correct_rejection_count'))}",
        ),
        ("body", ""),
        ("heading", "Limitations"),
    ]
    for item in content.get("limitations") or []:
        lines.extend(("body", f"- {part}") for part in _wrap(str(item), MAX_CHARS - 2))
    lines += [
        ("body", ""),
        (
            "body",
            "This report describes performance on a short computer task. It is not a diagnosis, "
            "a prediction or clinical advice.",
        ),
    ]
    return lines


def render_structured_pdf(document: dict[str, Any]) -> bytes:
    """Render a branded Attune blue-and-white multi-page PDF with charts & pagination."""
    pages: list[list[str]] = []
    commands: list[str] = []
    images: list[tuple[str, bytes, int, int]] = []
    top_y = PAGE_HEIGHT - 76
    bottom_y = 54
    y = top_y

    def start_page_chrome(is_first: bool) -> None:
        nonlocal y
        if is_first:
            # Blue header banner
            commands.append(f"{BLUE_DARK} rg 0 {PAGE_HEIGHT - 64} {PAGE_WIDTH} 64 re f")
            commands.append(f"{BLUE_PRIMARY} rg 0 {PAGE_HEIGHT - 67} {PAGE_WIDTH} 3 re f")
            commands.append(
                f"BT /F2 16 Tf 1 1 1 rg 1 0 0 1 {MARGIN} {PAGE_HEIGHT - 30} Tm "
                f"({_escape(str(document.get('title') or 'Attune EEG Analysis Report'))}) Tj ET"
            )
            commands.append(
                f"BT /F1 9 Tf 0.85 0.91 1 rg 1 0 0 1 {MARGIN} {PAGE_HEIGHT - 48} Tm "
                "(Attune Research Platform · Resting-State EEG & RG-AGTL Analysis) Tj ET"
            )
            y = PAGE_HEIGHT - 86
        else:
            commands.append(
                f"BT /F2 8 Tf {BLUE_PRIMARY} rg 1 0 0 1 {MARGIN} {PAGE_HEIGHT - 34} Tm "
                "(ATTUNE EEG ANALYSIS REPORT) Tj ET"
            )
            commands.append(
                f"{SLATE_BORDER} RG 0.6 w {MARGIN} {PAGE_HEIGHT - 42} m {PAGE_WIDTH - MARGIN} {PAGE_HEIGHT - 42} l S"
            )
            y = PAGE_HEIGHT - 60

    def flush() -> None:
        nonlocal commands
        if commands:
            pages.append(commands)
            commands = []

    def new_page() -> None:
        flush()
        start_page_chrome(is_first=False)

    def ensure(height: float) -> None:
        if y - height < bottom_y:
            new_page()

    def text(font: str, size: float, value: str, x: float = MARGIN, color: str = SLATE_TEXT) -> None:
        commands.append(
            f"BT /{font} {size:.1f} Tf {color} rg 1 0 0 1 {x:.1f} {y:.1f} Tm ({_escape(value)}) Tj ET"
        )

    def line(value: str, style: str = "body") -> None:
        nonlocal y
        if style == "heading":
            font, size, color, step = "F2", 11.5, BLUE_DARK, 16
        elif style == "caption":
            font, size, color, step = "F1", 8.5, SLATE_MUTED, 12
        else:
            font, size, color, step = "F1", 9.5, SLATE_TEXT, LINE_HEIGHT
        width = 84 if style == "heading" else (105 if style == "caption" else MAX_CHARS)
        wrapped = _wrap(value, width=width) if value else [""]
        for part in wrapped:
            ensure(step)
            text(font, size, part, color=color)
            y -= step

    def section_header(heading: str) -> None:
        nonlocal y
        ensure(30)
        y -= 4
        text("F2", 11.5, heading, color=BLUE_DARK)
        y -= 5
        commands.append(
            f"{BLUE_PRIMARY} RG 1.0 w {MARGIN} {y:.1f} m {PAGE_WIDTH - MARGIN} {y:.1f} l S"
        )
        y -= 13

    def summary_card(card: dict[str, Any]) -> None:
        nonlocal y
        rows = [str(item) for item in card.get("lines") or []]
        card_height = 24 + len(rows) * 14
        ensure(card_height + 8)
        box_bottom = y - card_height + 10
        commands.append(f"{BLUE_TINT} rg {MARGIN} {box_bottom:.1f} {CONTENT_WIDTH} {card_height:.1f} re f")
        commands.append(f"{BLUE_PRIMARY} RG 1.0 w {MARGIN} {box_bottom:.1f} {CONTENT_WIDTH} {card_height:.1f} re S")
        y -= 6
        title = str(card.get("title") or "Prediction Summary")
        text("F2", 11.0, title, x=MARGIN + 10, color=BLUE_DARK)
        y -= 16
        for row in rows:
            for part in _wrap(row, width=88):
                text("F1", 9.5, part, x=MARGIN + 10, color=SLATE_TEXT)
                y -= 14
        y = box_bottom - 10

    def key_value_grid(pairs: list[tuple[str, str]]) -> None:
        nonlocal y
        if not pairs:
            return
        for key, val in pairs:
            wrapped = _wrap(f"{key}: {val}", width=MAX_CHARS)
            for part in wrapped:
                ensure(LINE_HEIGHT)
                text("F1", 9.5, part, color=SLATE_TEXT)
                y -= LINE_HEIGHT

    def bar_chart(chart: dict[str, Any]) -> None:
        nonlocal y
        labels = [str(item)[:18] for item in chart.get("labels") or []]
        values = [
            float(item) if isinstance(item, int | float) and item >= 0 else 0.0
            for item in chart.get("values") or []
        ]
        if not labels or len(labels) != len(values):
            return
        title = str(chart.get("title") or "")
        unit = str(chart.get("unit") or "")
        ensure(175)
        if title:
            text("F2", 9.5, title, color=BLUE_DARK)
            y -= 14
        chart_left = MARGIN
        chart_width = CONTENT_WIDTH
        base = y - 105
        commands.append(
            f"{SLATE_BORDER} RG 0.8 w {chart_left:.1f} {base:.1f} m "
            f"{chart_left + chart_width:.1f} {base:.1f} l S"
        )
        maximum = max(values) or 1.0
        slot = chart_width / len(values)
        bar_width = min(44.0, slot * 0.58)
        for index, (label, value) in enumerate(zip(labels, values, strict=False)):
            left = chart_left + slot * index + (slot - bar_width) / 2
            height = max(2.0, 86 * (value / maximum)) if value > 0 else 0.0
            commands.append(
                f"{BLUE_PRIMARY} rg {left:.1f} {base:.1f} {bar_width:.1f} {height:.1f} re f"
            )
            commands.append(
                f"BT /F1 8 Tf {SLATE_TEXT} rg 1 0 0 1 {left + bar_width / 2 - len(label) * 2.1:.1f} "
                f"{base - 11:.1f} Tm ({_escape(label)}) Tj ET"
            )
            value_text = f"{value:.1f}{unit}" if unit else f"{value:.2f}"
            commands.append(
                f"BT /F1 7.5 Tf {BLUE_DARK} rg 1 0 0 1 {left + bar_width / 2 - len(value_text) * 2.0:.1f} "
                f"{base + height + 4:.1f} Tm ({_escape(value_text)}) Tj ET"
            )
        y = base - 24

    def embed_image(raw_bytes: bytes, caption: str | None = None, max_height: float = 210.0) -> None:
        nonlocal y
        encoded = _to_jpeg_xobject(raw_bytes)
        if encoded is None:
            return
        jpeg_bytes, px_w, px_h = encoded
        draw_w = CONTENT_WIDTH
        draw_h = draw_w * (px_h / max(px_w, 1))
        if draw_h > max_height:
            scale = max_height / draw_h
            draw_h = max_height
            draw_w = draw_w * scale
        needed = draw_h + (22 if caption else 10)
        ensure(needed)
        img_name = f"Im{len(images) + 1}"
        images.append((img_name, jpeg_bytes, px_w, px_h))
        x = MARGIN + (CONTENT_WIDTH - draw_w) / 2
        img_bottom = y - draw_h
        commands.append(
            f"q {draw_w:.1f} 0 0 {draw_h:.1f} {x:.1f} {img_bottom:.1f} cm /{img_name} Do Q"
        )
        y = img_bottom - 12
        if caption:
            line(caption, "caption")
        y -= 4

    start_page_chrome(is_first=True)

    # Metadata subtitle box
    subtitle = [str(s) for s in document.get("subtitle") or [] if str(s).strip()]
    if subtitle:
        summary_card({"title": "Report & Session Metadata", "lines": subtitle})

    if isinstance(document.get("summary_card"), dict):
        summary_card(document["summary_card"])

    for section in document.get("sections") or []:
        heading = str(section.get("heading") or "").strip()
        if heading:
            section_header(heading)
        if isinstance(section.get("pairs"), list):
            key_value_grid(section["pairs"])
        for paragraph in section.get("paragraphs") or []:
            line(str(paragraph))
            y -= 2
        for bullet in section.get("bullets") or []:
            line(f"- {bullet}")
        for chart in section.get("bars") or []:
            bar_chart(chart)
        for img_item in section.get("images") or []:
            if isinstance(img_item, dict) and isinstance(img_item.get("bytes"), bytes | bytearray):
                embed_image(
                    bytes(img_item["bytes"]),
                    caption=img_item.get("caption"),
                    max_height=float(img_item.get("max_height", 210.0)),
                )
        y -= 4
    flush()

    if not pages:
        start_page_chrome(is_first=True)
        flush()

    total_pages = len(pages)
    for page_num, page_cmds in enumerate(pages, start=1):
        footer_y = 26
        page_cmds.append(
            f"{SLATE_BORDER} RG 0.5 w {MARGIN} {footer_y + 12} m {PAGE_WIDTH - MARGIN} {footer_y + 12} l S"
        )
        page_cmds.append(
            f"BT /F1 8 Tf {SLATE_MUTED} rg 1 0 0 1 {MARGIN} {footer_y} Tm "
            "(Attune Research Report · Not a medical diagnosis) Tj ET"
        )
        page_label = f"Page {page_num} of {total_pages}"
        page_cmds.append(
            f"BT /F1 8 Tf {SLATE_MUTED} rg 1 0 0 1 {PAGE_WIDTH - MARGIN - len(page_label) * 4.2:.1f} {footer_y} Tm "
            f"({_escape(page_label)}) Tj ET"
        )

    objects: list[bytes] = []

    def add(body: str | bytes) -> int:
        objects.append(body.encode("latin-1") if isinstance(body, str) else body)
        return len(objects)

    catalog_id = add("")
    pages_id = add("")
    regular_id = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    bold_id = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    xobject_entries: list[str] = []
    for img_name, jpeg_bytes, px_w, px_h in images:
        img_id = add(
            f"<< /Type /XObject /Subtype /Image /Width {px_w} /Height {px_h} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg_bytes)} >>\n"
            .encode("latin-1")
            + b"stream\n"
            + jpeg_bytes
            + b"\nendstream"
        )
        xobject_entries.append(f"/{img_name} {img_id} 0 R")

    xobject_dict = f"/XObject << {' '.join(xobject_entries)} >> " if xobject_entries else ""

    page_ids: list[int] = []
    for page in pages:
        stream = "\n".join(page).encode("latin-1", "replace")
        content_id = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page_ids.append(
            add(
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                f"/Resources << /Font << /F1 {regular_id} 0 R /F2 {bold_id} 0 R >> {xobject_dict}>> "
                f"/Contents {content_id} 0 R >>"
            )
        )

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("latin-1")
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("latin-1")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def render_report_pdf(report: dict[str, Any]) -> bytes:
    """Render a legacy CPT report PDF."""
    styled: list[tuple[str, str]] = []
    for style, text in report_lines(report):
        for part in _wrap(text) if text else [""]:
            styled.append((style, part))

    per_page = (PAGE_HEIGHT - 2 * MARGIN) // LINE_HEIGHT
    pages = [styled[i : i + per_page] for i in range(0, len(styled), per_page)] or [[]]

    objects: list[bytes] = []

    def add(body: str | bytes) -> int:
        objects.append(body.encode("latin-1") if isinstance(body, str) else body)
        return len(objects)

    catalog_id = add("")
    pages_id = add("")
    regular_id = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    bold_id = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    page_ids: list[int] = []
    for page in pages:
        commands = ["BT"]
        y = PAGE_HEIGHT - MARGIN
        for style, text in page:
            font, size = {"title": ("F2", 18), "heading": ("F2", 12)}.get(style, ("F1", 10))
            commands.append(f"/{font} {size} Tf 1 0 0 1 {MARGIN} {y} Tm ({_escape(text)}) Tj")
            y -= LINE_HEIGHT + (6 if style == "title" else 0)
        commands.append("ET")
        stream = "\n".join(commands).encode("latin-1")
        content_id = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page_ids.append(
            add(
                f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                f"/Resources << /Font << /F1 {regular_id} 0 R /F2 {bold_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            )
        )

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("latin-1")
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("latin-1")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)
