"""Joins the elements of consecutive pages and writes them as Markdown with page markers."""

import re
from dataclasses import replace

from figure_replacer import figure_image_path
from page_marker_inserter import PAGE_HEADING_PREFIX
from pdf_code import language_of, layout_code
from pdf_inline import ParagraphText, render
from pdf_lines import label_span_count
from pdf_page import FLOATING, SAME_COLUMN, Element
from pdf_style import DEFAULT_STYLE

# Spring in Action prints headings and labels in this blue; captions are gray.
ACCENT = '<span style="color:#476B85">{}</span>'
CAPTION = '<span style="color:#656565">{}</span>'
# Listing titles sit on a blue bar in the printed book.
LISTING = '<div class="sia-listing">{}</div>'
BLOCK_START = re.compile(r"^(#{1,6}\s|[-+>]\s|\d+[.)]\s)")
ENDS_SENTENCE = re.compile(r"[.!?:][\"”’)\]]*$")
FULL_LINE_WIDTH = 345.0


def continues(previous, current):
    """Whether `current`, the first block of a page, is the rest of `previous`, the last one before it."""
    if previous.style != current.style or previous.kind != current.kind:
        return False
    if previous.kind == "code":
        return True
    if previous.kind != "para" or current.bullet is not None or current.indented or current.extra == "note":
        return False
    # A paragraph that goes on keeps its column; one back at the margin after a list item does not.
    column = previous.continuation_x - previous.margins[0]
    if abs((current.lines[0].x0 - current.margins[0]) - column) > SAME_COLUMN:
        return False
    text = previous.lines[-1].text.rstrip()
    full = previous.lines[-1].x1 - previous.margins[-1] >= FULL_LINE_WIDTH
    return full or not ENDS_SENTENCE.search(text)


def join_pages(pages):
    """pages: (printed number, elements) in book order. Returns the elements and floats, merged."""
    stream = []
    for number, elements in pages:
        flow = next((element for element in elements if element.kind not in FLOATING), None)
        previous = next((element for element in reversed(stream) if element.kind not in FLOATING + ("page",)), None)
        stream.append(Element("page", number))
        if flow is not None and previous is not None and continues(previous, flow):
            previous.lines += flow.lines
            previous.margins += flow.margins
            previous.line_pages += flow.line_pages
            if previous.kind == "code":
                previous.extra += flow.extra
            elements = [element for element in elements if element is not flow]
        stream.extend(elements)
    return stream


def majority_page(element):
    """The page that holds most of the element: its marker must come before it."""
    pages = element.line_pages or [element.page]
    first, last = pages[0], pages[-1]
    if first == last:
        return first
    return last if sum(page == last for page in pages) > len(pages) / 2 else first


class MarkdownWriter:
    def __init__(self, vocabulary, page_word="Página", style=None):
        self._text = ParagraphText(vocabulary)
        self._page_heading = f"###### {page_word} "
        self._style = style or DEFAULT_STYLE

    def write(self, stream):
        lines = []
        pending = [element.page for element in stream if element.kind == "page" and element.page is not None]
        in_sidebar = False
        for element in stream:
            if element.kind == "page":
                continue
            # A page with no block of its own (blank, or all of it merged backwards) still gets its marker.
            page = majority_page(element)
            if in_sidebar and element.style != "sidebar" and element.kind not in FLOATING:
                lines.append("")
                in_sidebar = False
            while page is not None and pending and pending[0] <= page:
                lines += [f"{self._page_heading}{pending.pop(0)}", ""]
            if element.style == "sidebar" and not in_sidebar and element.kind != "sidebar_title":
                lines.append("> [!sia-sidebar]")
                in_sidebar = True
            if element.kind == "sidebar_title":
                title = self._text.plain(element.lines)
                lines.append(f"> [!sia-sidebar] {title}")
                in_sidebar = True
                continue
            block = self.block(element)
            if block and in_sidebar:
                # A blank line would end the callout, so quoted lines stay together.
                block = [f"> {line}" if line else ">" for line in block]
                lines += block
                continue
            if block:
                lines += block + [""]
        if in_sidebar:
            lines.append("")
        for number in pending:
            lines += [f"{self._page_heading}{number}", ""]
        return lines

    def block(self, element):
        return getattr(self, f"_{element.kind}")(element)

    def _title(self, element):
        style = self._style
        ratio = round(style.title_size / style.body_size, 2) if style.body_size else 1
        text = (
            f'<span style="color:#{style.heading_color:06X};font-family:\'{style.title_font}\';'
            f'font-size:{ratio}em">{element.extra}</span>'
        )
        return [f"# {text}"]

    def _heading(self, element):
        text = render([
            ("plain" if style != "code" else style, value) for style, value in self._text.segments(element.lines)
        ])
        return [f"{'#' * element.level} {self._accent(text, element)}"]

    def _accent(self, text, element=None):
        style = self._style
        color, font, size = style.heading_color, style.heading_font, style.heading_size
        if element is not None and element.lines:
            first = element.lines[0].first
            color, font, size = first.color, first.font, first.size
        ratio = round(size / style.body_size, 2) if style.body_size else 1
        return (
            f'<span style="color:#{color:06X};font-family:\'{font}\';font-size:{ratio}em">{text}</span>'
        )

    def _note(self, element):
        first = element.lines[0]
        count = label_span_count(first)
        label = " ".join("".join(span.text for span in first.spans[:count]).split())
        body = [replace(first, spans=first.spans[count:])] if first.spans[count:] else []
        rest = self._text.markdown(body + element.lines[1:])
        return [f"{self._accent(label, element)} {rest}"]

    def _para(self, element):
        if element.extra == "note":
            return self._note(element)
        segments = self._text.segments(element.lines)
        text = render(segments)
        if element.bullet is not None:
            text = render(self._without_glyph(segments))
            return [f"{'  ' * element.bullet}- {text}"]
        if element.list_level is not None:
            return [f"{'  ' * (element.list_level + 1)}{text}"]
        if BLOCK_START.match(text) and not re.match(r"\d+[.)]\s", text):
            text = "\\" + text
        return [text] if text else []

    def _without_glyph(self, segments):
        position = next(index for index, (_, text) in enumerate(segments) if text.strip())
        return segments[position + 1:]

    def _covers(self, element):
        return ["**This chapter covers**"]

    def _sidebar_title(self, element):
        return [f"**{self._accent(self._text.plain(element.lines), element)}**"]

    def _listing(self, element):
        return [LISTING.format(self._text.markdown(element.lines))]

    def _annotation(self, lines):
        segments = self._text.segments(lines)
        return render([(style if style == "code" else "plain", text) for style, text in segments])

    def _code(self, element):
        rows = layout_code(list(zip(element.lines, element.margins)))
        block = []
        for annotation in element.extra:
            block += [f"**{self._annotation(annotation)}**", ""]
        fence = "````" if any(row.lstrip().startswith("```") for row in rows) else "```"
        return block + [f"{fence}{language_of(rows)}"] + rows + [fence]

    def _figure(self, element):
        label = element.extra.caption.label
        caption = self._text.markdown(element.lines)
        return [f"![Figure {label}]({figure_image_path(label)})", "", self._caption(caption, element)]

    def _table(self, element):
        caption, rows = element.extra
        block = [self._caption(f"**{self._text.markdown(list(caption.lines))}**", caption), ""] if caption else []

    def _caption(self, text, element):
        style = self._style
        color, font, size = style.caption_color, style.caption_font, style.caption_size
        if element is not None and getattr(element, "lines", None):
            first = element.lines[0].first
            color, font, size = first.color, first.font, first.size
        ratio = round(size / style.body_size, 2) if style.body_size else 1
        return (
            f'<span class="book-caption" style="color:#{color:06X};font-family:\'{font}\';font-size:{ratio}em">{text}</span>'
        )
        for position, row in enumerate(rows):
            cells = [self._text.markdown(cell).replace("|", "\\|") if cell else "" for cell in row]
            block.append("| " + " | ".join(cells) + " |")
            if position == 0:
                block.append("|" + " --- |" * len(cells))
        return block

    def _footnote(self, element):
        return [self._text.markdown(element.lines)]
