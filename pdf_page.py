"""Reads one PDF page into an ordered list of elements: headings, paragraphs, listings, figures and tables."""

import re
from dataclasses import dataclass, field

import pymupdf

from pdf_graphics import FIGURE_CAPTION, TABLE_CAPTION, find_captions, find_figures, find_tables
from pdf_lines import (
    classify, is_running_footer, is_running_header, merge_baselines, page_lines,
)

EVEN_PAGE_MARGIN = 93.2
SIDEBAR_INDENT = 12.0
ODD_PAGE_MARGIN = 102.2
FIRST_LINE_INDENT = (8.0, 16.0)
PARAGRAPH_GAP = 17.0
SIDEBAR_PARAGRAPH_GAP = 14.5
HEADING_LINE_GAP = 18.0
TABLE_ROW_GAP = 13.0
SAME_COLUMN = 3.5
BULLET_FONTS = ("Wingdings2", "ZapfDingbats")
BULLET_GLYPHS = ("•", "·", "●", "▪", "■")
NUMBERED_ITEM = re.compile(r"^\d+[.)]\s")
FIRST_BULLET_OFFSET = 15.6
BULLET_LEVEL_WIDTH = 12.0
FOOTNOTE_ZONE_RATIO = 0.7
FOOTNOTE_SIZE = 8.5
FOOTNOTE_MARK_SIZE = 6.0
ANNOTATION_LINE_GAP = 5.0
# A `covers_item` line that does not continue a bullet is a heading of the front matter.
HEADING_LEVELS = {"heading2": 2, "heading3": 3, "heading4": 4, "covers_item": 3}
FLOATING = ("figure", "table", "footnote")


@dataclass
class Element:
    kind: str
    page: int
    y: float = 0.0
    lines: list = field(default_factory=list)
    margins: list = field(default_factory=list)
    line_pages: list = field(default_factory=list)
    level: int = 0
    style: str = "body"
    bullet: int = None
    list_level: int = None
    indented: bool = False
    continuation_x: float = 0.0
    extra: object = None

    def add(self, line, margin, page):
        self.lines.append(line)
        self.margins.append(margin)
        self.line_pages.append(page)


def page_margin(page_index, lines):
    from pdf_style import current_style

    style = current_style()
    body = [
        line.x0 for line in lines
        if line.first.font == style.body_font and abs(line.first.size - style.body_size) < 0.2
    ]
    if body:
        return min(body)
    return EVEN_PAGE_MARGIN if page_index % 2 == 0 else ODD_PAGE_MARGIN


def _center(line):
    return pymupdf.Point((line.x0 + line.x1) / 2, (line.y0 + line.y1) / 2)


def _is_bullet(line):
    first = line.first
    glyph = first.text.strip()
    if glyph in BULLET_GLYPHS and len(line.visible_spans) > 1:
        return True
    return first.font in BULLET_FONTS and len(glyph) == 1 and glyph != "➥" \
        and len(line.visible_spans) > 1


class PageReader:
    def __init__(self, page, number, keep_display_titles=False):
        self._page = page
        self._number = number
        self._keep_display_titles = keep_display_titles

    def read(self):
        page = self._page
        raw = page_lines(page)
        lines = [
            line for line in raw
            if not is_running_header(line) and not is_running_footer(line, page.rect.height, raw)
        ]
        margin = page_margin(page.number, lines)
        figures = find_figures(page, raw, margin)
        tables = find_tables(page, raw)
        captions = find_captions(raw, FIGURE_CAPTION)
        table_captions = find_captions(raw, TABLE_CAPTION)
        used = {id(line) for caption in captions + table_captions for line in caption.lines}
        lines = [line for line in lines if id(line) not in used]
        lines = [line for line in lines if not any(figure.region.contains(_center(line)) for figure in figures)]
        table_lines = {
            position: [line for line in lines if table.region.contains(_center(line))]
            for position, table in enumerate(tables)
        }
        lines = [line for line in lines if not any(table.region.contains(_center(line)) for table in tables)]
        lines, footnotes = self._take_footnotes(lines)
        sidebars = self._sidebar_regions(lines)
        annotations = [line for line in lines if classify(line) == "annotation"]
        rows = merge_baselines([line for line in lines if classify(line) != "annotation"])

        elements = self._flow(rows, margin, sidebars)
        self._attach_annotations(elements, annotations, margin)
        floats = [self._figure_element(figure) for figure in figures]
        floats += [
            self._table_element(table, table_lines[position], table_captions)
            for position, table in enumerate(tables)
        ]
        for element in sorted(floats, key=lambda item: item.y):
            position = next((i for i, other in enumerate(elements) if other.y > element.y), len(elements))
            elements.insert(position, element)
        return elements + footnotes

    def _sidebar_regions(self, lines):
        marked = [line for line in lines if classify(line) in ("sidebar", "sidebar_title")]
        regions = []
        for drawing in self._page.get_drawings():
            rect = pymupdf.Rect(drawing["rect"])
            if rect.height > 20 and rect.width > 200 and any(rect.contains(_center(line)) for line in marked):
                regions.append(rect)
        return regions

    def _take_footnotes(self, lines):
        limit = self._page.rect.height * FOOTNOTE_ZONE_RATIO
        starts = [
            line for line in lines
            if line.y0 > limit and line.first.size < FOOTNOTE_MARK_SIZE and line.first.text.strip().isdigit()
        ]
        if not starts:
            return lines, []
        top = min(line.y0 for line in starts) - 1
        zone = [line for line in lines if line.y0 >= top and line.first.size <= FOOTNOTE_SIZE]
        rest = [line for line in lines if line not in zone]
        footnotes = []
        for line in sorted(zone, key=lambda item: (item.baseline, item.x0)):
            if line.first.size < FOOTNOTE_MARK_SIZE:
                footnotes.append(Element("footnote", self._number, line.y0))
            if footnotes:
                footnotes[-1].add(line, 0, self._number)
        for footnote in footnotes:
            footnote.lines = merge_baselines(footnote.lines)
            footnote.line_pages = [self._number] * len(footnote.lines)
        return rest, footnotes

    def _flow(self, rows, margin, sidebars):
        elements = []
        current = None
        previous = None
        for row in rows:
            in_sidebar = any(region.contains(_center(row)) for region in sidebars)
            kind = classify(row)
            style = "sidebar" if in_sidebar else "body"
            gap = row.baseline - previous.baseline if previous is not None else 0
            previous = row
            if kind == "display_title":
                if not self._keep_display_titles:
                    current = None
                    continue
                kind = "heading2"
            element = self._continue(current, row, kind, style, gap, margin)
            if element is None:
                element = self._open(current, row, kind, style, margin)
                elements.append(element)
            element.add(row, margin, self._number)
            current = element
        return elements

    def _continue(self, current, row, kind, style, gap, margin):
        if current is None or current.style != style:
            return None
        if _is_bullet(row):
            return None
        if current.kind == "code":
            return current if kind == "code" else None
        if current.kind == "listing":
            return current if kind == "listing_title" and gap < HEADING_LINE_GAP else None
        if current.kind == "para" and current.bullet is not None and kind in ("covers_item", "body"):
            return current if abs(row.x0 - current.continuation_x) <= SAME_COLUMN and gap <= PARAGRAPH_GAP else None
        if NUMBERED_ITEM.match(row.text.strip()):
            return None
        if (
            current.kind == "para" and current.lines
            and NUMBERED_ITEM.match(current.lines[0].text.strip())
            and kind == "body"
            and 4 <= row.x0 - current.lines[0].x0 <= 20
            and 0 <= gap <= PARAGRAPH_GAP
        ):
            return current
        if current.kind == "heading":
            same = HEADING_LEVELS.get(kind) == current.level and gap < HEADING_LINE_GAP
            return current if same and not row.first.text.strip()[0].isdigit() else None
        if current.kind != "para":
            return None
        if kind not in ("body", "sidebar", "table_cell", "figure_text"):
            return None
        limit = SIDEBAR_PARAGRAPH_GAP if style == "sidebar" else PARAGRAPH_GAP
        aligned = abs(row.x0 - current.continuation_x) <= SAME_COLUMN
        return current if aligned and 0 <= gap <= limit else None

    def _open(self, current, row, kind, style, margin):
        number = self._number
        block_left = margin + SIDEBAR_INDENT if style == "sidebar" else margin
        if _is_bullet(row):
            text_x = row.visible_spans[1].x0
            level = max(0, round((row.x0 - block_left - FIRST_BULLET_OFFSET) / BULLET_LEVEL_WIDTH))
            if row.visible_spans[1].font.startswith("FranklinGothic-Book") and style == "body":
                level = 0
            return Element("para", number, row.y0, style=style, bullet=level, continuation_x=text_x)
        if kind == "code":
            return Element("code", number, row.y0, style=style, extra=[])
        if kind == "listing_title":
            return Element("listing", number, row.y0, style=style)
        if kind in HEADING_LEVELS:
            return Element("heading", number, row.y0, style=style, level=HEADING_LEVELS[kind])
        if kind == "sidebar_title":
            return Element("sidebar_title", number, row.y0, style=style)
        if kind == "covers_title":
            return Element("covers", number, row.y0)
        if kind == "note":
            label_x = row.x0
            return Element("para", number, row.y0, style=style, extra="note", continuation_x=label_x)
        return self._paragraph(current, row, style, margin, block_left)

    def _paragraph(self, current, row, style, margin, block_left):
        element = Element("para", self._number, row.y0, style=style, continuation_x=row.x0)
        in_list = current is not None and current.kind == "para" and current.style == style and (
            current.bullet is not None or current.list_level is not None
        )
        if in_list and row.x0 - block_left > SAME_COLUMN:
            list_text_x = current.continuation_x
            indent = row.x0 - list_text_x
            if -SAME_COLUMN <= indent <= FIRST_LINE_INDENT[1]:
                element.list_level = current.bullet if current.bullet is not None else current.list_level
                element.continuation_x = list_text_x
                element.indented = indent >= FIRST_LINE_INDENT[0]
                return element
        if FIRST_LINE_INDENT[0] <= row.x0 - block_left <= FIRST_LINE_INDENT[1]:
            element.indented = True
            element.continuation_x = block_left
        return element

    def _attach_annotations(self, elements, annotations, margin):
        listings = [element for element in elements if element.kind == "code"]
        groups = []
        for line in sorted(annotations, key=lambda item: item.y0):
            group = next(
                (
                    group for group in groups
                    if -3 <= line.y0 - group[-1].y1 <= ANNOTATION_LINE_GAP
                    and abs((line.x0 + line.x1) - (group[-1].x0 + group[-1].x1)) < 80
                ),
                None,
            )
            if group:
                group.append(line)
            else:
                groups.append([line])
        for group in groups:
            if listings:
                target = min(listings, key=lambda element: self._distance(element, group[0]))
                target.extra.append(group)
            else:
                element = Element("para", self._number, group[0].y0, continuation_x=group[0].x0)
                for line in group:
                    element.add(line, margin, self._number)
                elements.append(element)

    def _distance(self, element, annotation):
        top = min(line.y0 for line in element.lines)
        bottom = max(line.y1 for line in element.lines)
        return max(top - annotation.y0, annotation.y0 - bottom, 0)

    def _figure_element(self, figure):
        element = Element("figure", self._number, figure.region.y0, extra=figure)
        for line in figure.caption.lines:
            element.add(line, 0, self._number)
        return element

    def _table_element(self, table, lines, captions):
        above = [caption for caption in captions if caption.rect.y0 < table.region.y0]
        caption = max(above, key=lambda item: item.rect.y0) if above else None
        header = [line for line in lines if line.y1 <= table.header_bottom + 2]
        body = [line for line in lines if line.y1 > table.header_bottom + 2]
        rows = [self._cells(header, table.column_edges)] + self._rows(body, table.column_edges)
        element = Element("table", self._number, table.region.y0, extra=(caption, rows))
        element.line_pages = [self._number]
        return element

    def _column(self, line, edges):
        return max([position for position, edge in enumerate(edges) if edge <= line.x0 + 8] or [0])

    def _cells(self, lines, edges):
        cells = [[] for _ in edges]
        for line in sorted(lines, key=lambda item: (item.baseline, item.x0)):
            cells[self._column(line, edges)].append(line)
        return [merge_baselines(cell) for cell in cells]

    def _rows(self, lines, edges):
        groups = []
        for line in sorted(lines, key=lambda item: item.baseline):
            if groups and line.baseline - groups[-1][-1].baseline <= TABLE_ROW_GAP:
                groups[-1].append(line)
            else:
                groups.append([line])
        return [self._cells(group, edges) for group in groups]
