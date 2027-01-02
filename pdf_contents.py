"""Writes the printed brief contents and contents pages, keeping their colours and sizes."""

from html import escape

from pdf_lines import is_running_footer, is_running_header, page_lines

CHAPTER_NUMBER_SIZE = 28.0
DISPLAY_SIZE = 24.0
GOLD = 0xCCA659
BLUE = 0x476B85
PART = 0x999A99


def contents_markdown(page, body_size=10.0):
    """One Markdown line per printed baseline. Pieces that share a baseline stay on that line."""
    raw = page_lines(page)
    lines = [
        line for line in raw
        if line.text.strip() and not is_running_header(line) and not is_running_footer(line, page.rect.height, raw)
    ]
    # A 36 pt chapter number starts a little above its title. The next entry starts farther down.
    rows = []
    for line in sorted(lines, key=lambda item: (item.y0, item.x0)):
        if rows and line.y0 - rows[-1][1] <= 8:
            rows[-1][0].append(line)
        else:
            rows.append([[line], line.y0])
    written = []
    for row, _top in rows:
        written.append(" ".join(_styled(line, body_size) for line in sorted(row, key=lambda item: item.x0)))
        written.append("")
    return written


def _styled(line, body_size):
    # A dingbat and the words beside it can share a baseline. Each span keeps its own size.
    pieces = [_styled_span(span, body_size) for span in line.visible_spans]
    return " ".join(piece for piece in pieces if piece)


def _styled_span(span, body_size):
    text = escape(" ".join(span.text.split()), quote=False)
    if not text:
        return ""
    ratio = round(span.size / body_size, 2) if body_size else 1
    # A bullet glyph is drawn small. The words next to it stay at reading size.
    if span.size < body_size - 1 and not any(char.isalnum() for char in text):
        ratio = max(ratio, 0.8)
    styled = span.color not in (0x000000, 0x262626) or span.size >= body_size + 1
    if styled:
        rendered = (
            f'<span style="color:#{span.color:06X};font-family:\'{span.font}\';'
            f'font-size:{ratio}em">{text}</span>'
        )
        return f"<em>{rendered}</em>" if "Italic" in span.font else rendered
    if "Italic" in span.font:
        return f"<em>{text}</em>"
    return text
