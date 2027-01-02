"""Writes the printed brief contents and contents pages, keeping their colours and sizes."""

from html import escape

from pdf_lines import is_footer_number, is_running_header, page_lines

CHAPTER_NUMBER_SIZE = 28.0
DISPLAY_SIZE = 24.0
GOLD = 0xCCA659
BLUE = 0x476B85
PART = 0x999A99


def contents_markdown(page):
    """One Markdown line per printed baseline. Pieces that share a baseline stay on that line."""
    lines = [
        line for line in page_lines(page)
        if line.text.strip() and not is_running_header(line) and not is_footer_number(line, page.rect.height)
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
        written.append(" ".join(_styled(line) for line in sorted(row, key=lambda item: item.x0)))
        written.append("")
    return written


def _styled(line):
    text = escape(" ".join(line.text.split()), quote=False)
    first = line.first
    if first.size >= CHAPTER_NUMBER_SIZE and first.color == GOLD:
        return f'<span style="color:#CCA659;font-size:2.2em">{text}</span>'
    if first.size >= DISPLAY_SIZE:
        return f'<span style="color:#476B85;font-size:1.6em">{text}</span>'
    if first.color == PART:
        return f'<span style="color:#999A99">{text}</span>'
    if first.color == GOLD:
        return f'<span style="color:#CCA659">{text}</span>'
    if first.color == BLUE:
        return f'<span style="color:#476B85">{text}</span>'
    if "Italic" in first.font:
        return f"<em>{text}</em>"
    return text
