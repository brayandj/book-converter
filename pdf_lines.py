import re
from dataclasses import dataclass

HEADER_BOTTOM = 42.0
FOOTER_TOP_MARGIN = 72.0
BASELINE_TOLERANCE = 2.0
PAGE_NUMBER = re.compile(r"^(\d{1,3}|[ivxl]+)$")
FIGURE_TEXT_COLORS = {0x242427, 0x030405, 0x221F20}
HEADING_COLOR = 0x476B85
NOTE_COLOR = 0x656565
WHITE = 0xFFFFFF
MAXIMUM_CODE_SIZE = 8.4
NOTE_LABELS = ("NOTE", "TIP", "WARNING", "CAUTION")
CAPTION_LABEL = re.compile(r"^(Figure|Table|Listing|Example)\s+[\w.-]+(?:[.:]|$)")


@dataclass(frozen=True)
class Span:
    text: str
    font: str
    size: float
    color: int
    x0: float
    x1: float


@dataclass(frozen=True)
class Line:
    x0: float
    x1: float
    y0: float
    y1: float
    baseline: float
    spans: tuple

    @property
    def text(self):
        return "".join(span.text for span in self.spans)

    @property
    def visible_spans(self):
        return tuple(span for span in self.spans if span.text.strip())

    @property
    def first(self):
        return self.visible_spans[0]


def page_lines(page):
    lines = []
    for block in page.get_text("dict")["blocks"]:
        if block["type"] != 0:
            continue
        for raw in block["lines"]:
            spans = tuple(
                Span(
                    span["text"], span["font"].split("+")[-1], round(span["size"], 1), span["color"],
                    span["bbox"][0], span["bbox"][2],
                )
                for span in raw["spans"]
            )
            if any(span.text.strip() for span in spans):
                x0, y0, x1, y1 = raw["bbox"]
                lines.append(Line(x0, x1, y0, y1, raw["spans"][0]["origin"][1], spans))
    return lines


def is_running_header(line):
    return line.y1 <= HEADER_BOTTOM


def is_footer_number(line, page_height):
    return line.y0 > page_height - FOOTER_TOP_MARGIN and bool(PAGE_NUMBER.match(line.text.strip()))


def is_running_footer(line, page_height, lines):
    """A page number, or the section title printed on the same baseline as that number."""
    if line.y0 <= page_height - FOOTER_TOP_MARGIN:
        return False
    if is_footer_number(line, page_height):
        return True
    return any(
        is_footer_number(other, page_height) and abs(other.baseline - line.baseline) <= BASELINE_TOLERANCE
        for other in lines
    )


def is_figure_text(line):
    return all(
        span.font.startswith("Arial") or span.color in FIGURE_TEXT_COLORS
        for span in line.visible_spans
    )


def is_code(line):
    from pdf_style import current_style

    caption = current_style().caption_color
    return all(
        span.font in ("Courier", "Courier-Oblique") and span.size <= MAXIMUM_CODE_SIZE and span.color != caption
        or span.font == "ZapfDingbats"
        for span in line.visible_spans
    ) and any(span.font.startswith("Courier") for span in line.visible_spans)


def label_span_count(line):
    """Leading label spans of a line such as `NOTE In Cassandra...`."""
    count = 0
    for span in line.spans:
        if span.text.strip() and not span.font.startswith("FranklinGothic"):
            break
        count += 1
    return count


def is_run_in_label(line):
    from pdf_style import current_style

    rest = [span for span in line.spans[label_span_count(line):] if span.text.strip()]
    return line.first.color == current_style().heading_color and bool(rest) and rest[0].font.startswith("NewBaskerville")


def classify(line):
    from pdf_style import current_style, is_monospace

    style = current_style()
    if not style.manning:
        return _classify_generic(line, style, is_monospace)
    first = line.first
    text = line.text.strip()
    if first.color == WHITE:
        if first.font.startswith("FranklinGothic") and first.size < 8.5:
            return "table_header"
        return "listing_title"
    if first.font.startswith("Humanist"):
        return "annotation"
    if is_figure_text(line):
        return "figure_text"
    if is_code(line):
        return "code"
    if first.font == "Courier-Bold" and first.color == style.caption_color:
        return "caption"
    if first.font == "FranklinGothic-DemiItal" and first.color == style.heading_color:
        if text == "This chapter covers":
            return "covers_title"
        return "heading2" if first.size >= 11.5 else "heading3"
    if first.font.startswith("FranklinGothic") and (
        first.text.strip().split()[0] in NOTE_LABELS or is_run_in_label(line)
    ):
        return "note"
    if first.font.startswith("FranklinGothic"):
        return _classify_franklin(line, style)
    if first.font == "NewBaskerville-Italic" and first.size >= 20:
        return "display_title"
    return "body"


def _classify_franklin(line, style):
    first = line.first
    if first.color == style.caption_color:
        return "caption"
    if first.color == style.heading_color:
        if first.size == 10.5:
            return "sidebar_title"
        if first.size == 10.0:
            return "covers_item"
        return "heading4"
    return "sidebar" if first.size >= 9.0 else "table_cell"


def _classify_generic(line, style, is_monospace):
    first = line.first
    text = line.text.strip()
    if first.color == WHITE:
        return "table_header" if first.size < style.body_size - 1 else "listing_title"
    if is_figure_text(line):
        return "figure_text"
    # A whole line of monospace is a listing when it is clearly smaller or larger than the prose.
    # Inline identifiers that wrap onto their own line stay near body size and remain prose.
    whole_mono = all(is_monospace(span.font) for span in line.visible_spans)
    if whole_mono and (first.size <= style.body_size - 1.2 or first.size >= style.body_size):
        return "code"
    if _caption_line(text, first, style):
        return "caption"
    if first.size >= 20 and ("Italic" in first.font or first.font.endswith("It")):
        return "display_title"
    heading_font = (
        first.font != style.body_font
        and style.heading_font
        and first.font == style.heading_font
        and style.heading_font != style.body_font
    )
    larger = first.size >= style.body_size + 1.5
    accent = (
        first.color == style.heading_color
        and style.heading_color not in (0x000000, 0x262626, 0x333333)
        and first.size >= style.body_size + 0.5
    )
    if (larger or heading_font or accent) and first.size >= style.body_size and not is_monospace(first.font):
        if text.split() and text.split()[0] in NOTE_LABELS:
            return "note"
        if first.size >= style.body_size + 6 or first.size >= 16:
            return "heading2"
        if first.size >= style.body_size + 2:
            return "heading3"
        return "heading4"
    if first.color == style.caption_color and style.caption_color not in (0x000000, 0x262626, 0x333333):
        return "caption"
    return "body"


def _caption_line(text, first, style):
    if not text.startswith(("Figure ", "Table ", "Listing ", "Example ")) or first.size > style.body_size + 1:
        return False
    italic = "Ital" in first.font or first.font.endswith("It")
    # A sentence that starts with "Figure 1-2 shows" is prose, not a caption.
    return italic or first.size <= style.body_size - 0.5 or bool(CAPTION_LABEL.match(text))


def merge_baselines(lines):
    rows = []
    for line in sorted(lines, key=lambda item: item.baseline):
        if rows and abs(rows[-1][-1].baseline - line.baseline) <= BASELINE_TOLERANCE:
            rows[-1].append(line)
        else:
            rows.append([line])
    return [_merge(sorted(row, key=lambda item: item.x0)) for row in rows]


def _merge(row):
    if len(row) == 1:
        return row[0]
    return Line(
        min(line.x0 for line in row), max(line.x1 for line in row),
        min(line.y0 for line in row), max(line.y1 for line in row),
        row[0].baseline, tuple(span for line in row for span in line.spans),
    )
