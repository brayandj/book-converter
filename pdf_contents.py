"""Writes the printed brief contents and contents pages, keeping their colours and sizes."""

from html import escape

from pdf_lines import is_footer_number, is_running_header, page_lines

CHAPTER_NUMBER_SIZE = 28.0
DISPLAY_SIZE = 24.0
GOLD = 0xCCA659
BLUE = 0x476B85
PART = 0x999A99


def contents_markdown(page, body_size=10.0):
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
        written.append(" ".join(_styled(line, body_size) for line in sorted(row, key=lambda item: item.x0)))
        written.append("")
    return written


def _styled(line, body_size):
    text = escape(" ".join(line.text.split()), quote=False)
    first = line.first
    ratio = round(first.size / body_size, 2) if body_size else 1
    styled = first.color not in (0x000000, 0x262626) or first.size >= body_size + 1
    if styled:
        span = (
            f'<span style="color:#{first.color:06X};font-family:\'{first.font}\';'
            f'font-size:{ratio}em">{text}</span>'
        )
        return f"<em>{span}</em>" if "Italic" in first.font else span
    if "Italic" in first.font:
        return f"<em>{text}</em>"
    return text
