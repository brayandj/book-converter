import re
from dataclasses import dataclass

import pymupdf

from pdf_lines import HEADER_BOTTOM, WHITE, classify, is_footer_number, is_running_header

FIGURE_CAPTION = re.compile(r"^Figure ((?:\d+|[A-Z])(?:[.\-]\d+)?)\b")
TABLE_CAPTION = re.compile(r"^Table ((?:\d+|[A-Z])(?:[.\-]\d+)?)\b")
CAPTION_LINE_GAP = 4.0
PADDING = 5.0
SIDE_CAPTION_OFFSET = 110.0
RULE_HEIGHT = 1.6
SAME_EDGE = 2.5
FLOW_KINDS = {
    "body", "code", "heading2", "heading3", "heading4", "listing_title", "sidebar", "sidebar_title",
    "note", "covers_title", "covers_item", "table_header", "table_cell",
}


@dataclass(frozen=True)
class Caption:
    label: str
    lines: tuple

    @property
    def rect(self):
        return _union(pymupdf.Rect(line.x0, line.y0, line.x1, line.y1) for line in self.lines)


@dataclass(frozen=True)
class Figure:
    caption: Caption
    region: pymupdf.Rect
    page_index: int


@dataclass(frozen=True)
class Table:
    region: pymupdf.Rect
    header_bottom: float
    column_edges: tuple


def _union(rects):
    rects = list(rects)
    union = pymupdf.Rect(rects[0])
    for rect in rects[1:]:
        union |= rect
    return union


def find_captions(lines, pattern):
    # Fonts of different heights share a row, so order by baseline rather than by the top of the box.
    ordered = sorted(
        (line for line in lines if classify(line) == "caption"), key=lambda line: (round(line.baseline), line.x0)
    )
    captions = []
    used = set()
    for index, line in enumerate(ordered):
        match = pattern.match(line.text.strip())
        if not match:
            continue
        group = [line]
        for follower in ordered[index + 1:]:
            previous = group[-1]
            same_row = abs(follower.baseline - previous.baseline) <= 2
            next_row = -2 <= follower.y0 - previous.y1 <= CAPTION_LINE_GAP
            aligned = follower.x0 >= line.x0 - 3 and follower.x0 <= line.x0 + 70
            if (same_row or next_row) and aligned and not pattern.match(follower.text.strip()):
                if id(follower) not in used:
                    group.append(follower)
                    used.add(id(follower))
        captions.append(Caption(match.group(1), tuple(group)))
    return captions


def _is_text_background(rect, lines):
    inside = [
        line for line in lines
        if rect.contains(pymupdf.Point((line.x0 + line.x1) / 2, (line.y0 + line.y1) / 2))
    ]
    return any(
        line.first.color == WHITE or classify(line) in ("sidebar", "sidebar_title", "covers_item", "covers_title")
        for line in inside
    )


def graphic_items(page, lines):
    items = [pymupdf.Rect(info["bbox"]) for info in page.get_image_info()]
    for drawing in page.get_drawings():
        rect = pymupdf.Rect(drawing["rect"])
        if rect.y1 > HEADER_BOTTOM and not _is_text_background(rect, lines):
            items.append(rect)
    for line in lines:
        if classify(line) in ("figure_text", "annotation"):
            items.append(pymupdf.Rect(line.x0, line.y0, line.x1, line.y1))
    return [item for item in items if item.y1 > HEADER_BOTTOM]


def flow_lines(page, lines):
    return [
        line for line in lines
        if classify(line) in FLOW_KINDS
        and not is_running_header(line)
        and not is_footer_number(line, page.rect.height)
    ]


def find_figures(page, lines, margin):
    items = graphic_items(page, lines)
    flow = flow_lines(page, lines)
    figures = []
    for caption in sorted(find_captions(lines, FIGURE_CAPTION), key=lambda item: item.rect.y0):
        region = None
        if caption.rect.x0 > margin + SIDE_CAPTION_OFFSET:
            region = _region_beside(items, flow, caption)
        if region is None:
            region = _region_above(items, flow, caption, figures)
        if region is not None:
            clipped = pymupdf.Rect(
                region.x0 - PADDING, max(region.y0 - PADDING, HEADER_BOTTOM), region.x1 + PADDING, region.y1 + PADDING
            ) & page.rect
            figures.append(Figure(caption, clipped, page.number))
    return figures


def _region_above(items, flow, caption, earlier):
    top = caption.rect.y0
    ceiling = max(
        [line.y1 for line in flow if line.y1 <= top - 2 and not _inside_graphic(line, items)]
        + [figure.caption.rect.y1 for figure in earlier if figure.caption.rect.y1 <= top - 2]
        + [HEADER_BOTTOM]
    )
    # A screenshot can start a little above the header band and still belong under the caption.
    inside = [
        item for item in items
        if item.y1 > ceiling and item.y0 >= ceiling - 16 and item.y1 <= top + 4 and not item.is_empty
    ]
    inside += [item for item in items if item.is_empty and ceiling - 2 <= item.y0 <= top + 4]
    return _union(inside) if inside else None


def _region_beside(items, flow, caption):
    left_edge = caption.rect.x0
    blocking = [line for line in flow if line.x0 < left_edge - 20 and not _inside_graphic(line, items)]
    ceiling = max([line.y1 for line in blocking if line.y1 <= caption.rect.y0 - 2] + [HEADER_BOTTOM])
    floor = min([line.y0 for line in blocking if line.y0 >= caption.rect.y0] + [10_000])
    inside = [
        item for item in items
        if item.x1 <= left_edge + 6 and item.y0 >= ceiling - 2 and item.y1 <= floor + 2
    ]
    if not inside:
        return None
    region = _union(inside)
    return region if region.height > 30 else None


def _inside_graphic(line, items):
    # Text drawn on top of a screenshot or a shape belongs to the figure, whatever its font.
    rect = pymupdf.Rect(line.x0, line.y0, line.x1, line.y1)
    return any(item.width > 20 and item.height > 20 and item.contains(rect) for item in items)


def find_tables(page, lines):
    """A table sits between the thick rule under its caption and the last rule of the same width."""
    drawings = [pymupdf.Rect(drawing["rect"]) for drawing in page.get_drawings()]
    rules = [rect for rect in drawings if rect.height <= RULE_HEIGHT and rect.width > 100]
    captions = sorted(find_captions(lines, TABLE_CAPTION), key=lambda item: item.rect.y0)
    tables = []
    for position, caption in enumerate(captions):
        next_caption = captions[position + 1].rect.y0 if position + 1 < len(captions) else page.rect.height
        below = sorted(
            (rect for rect in rules if caption.rect.y1 - 2 <= rect.y0 < next_caption), key=lambda rect: rect.y0
        )
        if not below:
            continue
        top = below[0]
        own = [rect for rect in below if abs(rect.x0 - top.x0) <= SAME_EDGE and abs(rect.x1 - top.x1) <= SAME_EDGE]
        region = pymupdf.Rect(top.x0, top.y0, top.x1, max(rect.y1 for rect in own))
        fills = [
            rect for rect in drawings
            if rect.height > 8 and rect.width > RULE_HEIGHT and abs(rect.y0 - top.y0) <= SAME_EDGE
        ]
        if fills:
            header_bottom = max(rect.y1 for rect in fills)
        else:
            header_bottom = min(
                (line.y1 for line in lines if region.contains(pymupdf.Point(line.x0 + 1, line.baseline))),
                default=top.y1,
            )
        separators = [
            rect.x0 for rect in drawings
            if rect.width <= RULE_HEIGHT and rect.height > 8 and region.x0 < rect.x0 < region.x1
            and region.y0 - SAME_EDGE <= rect.y0 < region.y1
        ]
        edges = tuple(sorted({round(edge, 1) for edge in [region.x0, *separators]}))
        tables.append(Table(region, header_bottom, edges))
    return tables
