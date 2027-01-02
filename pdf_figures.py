import re
from collections import Counter
from dataclasses import dataclass, replace

import pymupdf
from PIL import Image, ImageChops, ImageDraw

from pdf_blocks import block_text, dominant_font, is_body_block

CAPTION_START = re.compile(r"^Figure ((?:\d+|[A-Z])(?:[.\-]\d+)?)\b")
CAPTION_FONT_PREFIX = "FranklinGothic"
PAGE_NUMBER = re.compile(r"^\d{1,3}$")
HEADER_BOTTOM = 42.0
FOOTER_HEIGHT = 45.0
MAXIMUM_GAP = 40.0
PADDING = 6.0
MINIMUM_TAIL_HEIGHT = 25.0
TOP_TOUCH_TOLERANCE = 10.0
TRIM_MARGIN = 12
RENDER_DPI = 150
SIDE_CAPTION_MINIMUM_X_RATIO = 0.45
SIDE_CLUSTER_GAP = 6.0
CAPTION_ALIGNMENT_TOLERANCE = 3.0
CAPTION_CONTINUATION_GAP = 8.0
CAPTION_SIZE_TOLERANCE = 0.3


@dataclass(frozen=True)
class FigurePart:
    page_index: int
    region: pymupdf.Rect
    blanks: tuple = ()


@dataclass(frozen=True)
class Figure:
    label: str
    caption: str
    parts: tuple
    text: str
    anchor: str = ""
    file_label: str = ""


class FigureLocator:
    def __init__(self, document):
        self._document = document

    def locate_all(self):
        figures = []
        for page in self._document:
            for label, caption_rect, caption_text, caption_lines in self._captions(page):
                figure = self._figure_above(page, label, caption_rect, caption_text, caption_lines)
                if figure:
                    figures.append(figure)
        return self._with_file_labels(figures)

    def _with_file_labels(self, figures):
        occurrences = Counter(figure.label for figure in figures)
        labeled = []
        for figure in figures:
            is_repeated = occurrences[figure.label] > 1
            file_label = f"{figure.label}-p{figure.parts[0].page_index}" if is_repeated else figure.label
            labeled.append(replace(figure, file_label=file_label))
        return labeled

    def _captions(self, page):
        for block in page.get_text("dict")["blocks"]:
            if block["type"] != 0:
                continue
            text = block_text(block)
            match = CAPTION_START.match(text)
            if match:
                full_text, continuation_rects = self._with_continuations(page, block, text)
                yield match.group(1), self._text_rect(block), full_text, self._line_rects(block) + continuation_rects

    def _with_continuations(self, page, caption_block, text):
        size = self._largest_size(caption_block)
        left = caption_block["bbox"][0]
        bottom = self._text_rect(caption_block).y1
        rects = ()
        followers = sorted(
            (block for block in page.get_text("dict")["blocks"] if block["type"] == 0 and block is not caption_block),
            key=lambda block: block["bbox"][1],
        )
        for block in followers:
            continues = (
                abs(self._text_rect(block).x0 - self._text_rect(caption_block).x0) <= CAPTION_ALIGNMENT_TOLERANCE
                and abs(self._largest_size(block) - size) <= CAPTION_SIZE_TOLERANCE
                and -2 <= self._text_rect(block).y0 - bottom <= CAPTION_CONTINUATION_GAP
                and block_text(block)
            )
            if continues:
                text += " " + block_text(block)
                rects += self._line_rects(block)
                bottom = self._text_rect(block).y1
        return text, rects

    def _largest_size(self, block):
        return max(span["size"] for line in block["lines"] for span in line["spans"])

    def _line_rects(self, block):
        return tuple(
            pymupdf.Rect(line["bbox"]) for line in block["lines"]
            if any(span["text"].strip() for span in line["spans"])
        )

    def _text_rect(self, block):
        rects = [
            pymupdf.Rect(line["bbox"]) for line in block["lines"]
            if any(span["text"].strip() for span in line["spans"])
        ]
        if not rects:
            return pymupdf.Rect(block["bbox"])
        union = rects[0]
        for rect in rects[1:]:
            union |= rect
        return union

    def _figure_above(self, page, label, caption_rect, caption_text, caption_lines):
        items = self._items(page)
        head = self._walk_up_from(items, caption_rect.y0 + 4, caption_rect.y0, False)
        is_right_side = caption_rect.x0 > page.rect.width * SIDE_CAPTION_MINIMUM_X_RATIO
        if head is None and is_right_side:
            return self._figure_beside(page, items, label, caption_rect, caption_text)
        extension = None
        blanks = ()
        if head is not None and is_right_side:
            extension = self._extension_below_caption(items, head, caption_rect)
        elif head is not None:
            head, blanks = self._merge_items_beside_caption(items, head, caption_rect, caption_lines)
            if blanks:
                blanks += self._caption_style_lines(page, head, caption_rect)
        parts = []
        text = ""
        touches_top = head is None or head.y0 <= HEADER_BOTTOM + PADDING + TOP_TOUCH_TOLERANCE
        if touches_top and page.number > 0:
            previous_page = self._document[page.number - 1]
            previous_items = self._items(previous_page)
            limit = previous_page.rect.height - FOOTER_HEIGHT
            tail = self._walk_up_from(previous_items, limit, limit, True)
            if tail is not None and tail.height >= MINIMUM_TAIL_HEIGHT:
                parts.append(FigurePart(previous_page.number, tail))
                text += self._text_inside(previous_items, tail)
        if head is not None:
            parts.append(FigurePart(page.number, head, blanks))
            text += " " + self._text_inside(items, head)
        if extension is not None:
            parts.append(FigurePart(page.number, extension))
            text += " " + self._text_inside(items, extension)
        if not parts:
            return None
        return Figure(label, caption_text, tuple(parts), text.strip(), self._preceding_body_text(items, head))

    def _caption_style_lines(self, page, region, caption_rect):
        rects = []
        for block in page.get_text("dict")["blocks"]:
            if block["type"] != 0:
                continue
            text = block_text(block)
            if not (text.startswith("Figure ") or text.startswith("Table ") or dominant_font(block).startswith(CAPTION_FONT_PREFIX)):
                continue
            for rect in self._line_rects(block):
                if rect.y0 >= caption_rect.y0 - 2 and rect.intersects(region):
                    rects.append(rect)
        return tuple(rects)

    def _merge_items_beside_caption(self, items, head, caption_rect, caption_lines):
        below = [
            rect for rect, is_body, text in items
            if not is_body and rect.width > 3 and rect.height > 3
            and caption_rect.y0 - 1 <= rect.y0 <= caption_rect.y1
            and rect.x1 > head.x0 and rect.x0 < head.x1
            and not any(rect.intersects(line) for line in caption_lines)
            and (text or rect.height > 8)
        ]
        if not below:
            return head, ()
        merged = pymupdf.Rect(head)
        for rect in below:
            merged |= rect
        merged = pymupdf.Rect(merged.x0, merged.y0, merged.x1, merged.y1 + PADDING)
        return merged, tuple(caption_lines)

    def _extension_below_caption(self, items, head, caption_rect):
        bottom = head.y1
        grown = True
        while grown:
            grown = False
            for rect, is_body, _ in items:
                touches = rect.y0 <= bottom + MAXIMUM_GAP and rect.y1 > bottom + 1
                if not is_body and touches and rect.x1 <= caption_rect.x0 + 4 and rect.y0 >= head.y0:
                    bottom = max(bottom, rect.y1 + PADDING)
                    grown = True
        if bottom == head.y1:
            return None
        return pymupdf.Rect(head.x0, head.y1, caption_rect.x0 - 2, bottom)

    def _figure_beside(self, page, items, label, caption_rect, caption_text):
        left_items = [
            (rect, text) for rect, is_body, text in items
            if not is_body and rect.x1 <= caption_rect.x0 + 4 and rect.y1 > HEADER_BOTTOM
        ]
        seeds = [rect for rect, _ in left_items if rect.y0 <= caption_rect.y1 + 4 and rect.y1 >= caption_rect.y0 - 4]
        if not seeds:
            return None
        cluster = pymupdf.Rect(seeds[0])
        for rect in seeds[1:]:
            cluster |= rect
        grown = True
        while grown:
            grown = False
            for rect, _ in left_items:
                gap = max(rect.y0 - cluster.y1, cluster.y0 - rect.y1, 0)
                if gap <= SIDE_CLUSTER_GAP and not cluster.contains(rect):
                    cluster |= rect
                    grown = True
        region = pymupdf.Rect(
            cluster.x0 - PADDING, max(cluster.y0, HEADER_BOTTOM) - PADDING,
            min(cluster.x1 + PADDING, caption_rect.x0 - 2), cluster.y1 + PADDING,
        ) & page.rect
        text = " ".join(text for rect, text in left_items if text and rect.intersects(region))
        return Figure(label, caption_text, (FigurePart(page.number, region),), text)

    def _walk_up_from(self, items, lower_limit, start_cursor, is_page_tail):
        candidates = sorted(
            (item for item in items if item[0].y1 <= lower_limit and item[0].y1 > HEADER_BOTTOM),
            key=lambda item: item[0].y1,
            reverse=True,
        )
        cursor = start_cursor
        included = []
        for rect, is_body, _ in candidates:
            if is_body and rect.y1 > cursor + 2:
                continue
            if is_body or cursor - rect.y1 > MAXIMUM_GAP:
                break
            included.append(rect)
            cursor = min(cursor, rect.y0)
        if not included:
            return None
        region = pymupdf.Rect(included[0])
        for rect in included[1:]:
            region |= rect
        bottom = lower_limit if is_page_tail else start_cursor - 2
        return pymupdf.Rect(
            region.x0 - PADDING, max(region.y0, HEADER_BOTTOM) - PADDING, region.x1 + PADDING, bottom
        )

    def _items(self, page):
        items = []
        for block in page.get_text("dict")["blocks"]:
            rect = pymupdf.Rect(block["bbox"])
            if block["type"] == 1:
                items.append((rect, False, ""))
                continue
            text = block_text(block)
            if text and not PAGE_NUMBER.match(text):
                items.append((rect, is_body_block(block), text))
        for image in page.get_image_info():
            items.append((pymupdf.Rect(image["bbox"]), False, ""))
        for drawing in page.get_drawings():
            if drawing["rect"].width > 0 or drawing["rect"].height > 0:
                items.append((pymupdf.Rect(drawing["rect"]), False, ""))
        return items

    def _preceding_body_text(self, items, head):
        if head is None:
            return ""
        above = [(rect, text) for rect, is_body, text in items if is_body and rect.y0 < head.y0 and rect.y0 > HEADER_BOTTOM]
        if not above:
            return ""
        return max(above, key=lambda item: item[0].y0)[1]

    def _text_inside(self, items, region):
        return " ".join(text for rect, _, text in items if text and rect.intersects(region))


class FigureRenderer:
    def __init__(self, document):
        self._document = document

    def render(self, figure, target_path):
        images = [self._render_part(part) for part in figure.parts]
        width = max(image.width for image in images)
        sheet = Image.new("RGB", (width, sum(image.height for image in images)), "white")
        offset = 0
        for image in images:
            sheet.paste(image, (0, offset))
            offset += image.height
        sheet.save(target_path, optimize=True)

    def render_page(self, page_index, target_path, dpi=RENDER_DPI):
        page = self._document[page_index]
        pixmap = page.get_pixmap(dpi=dpi)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        self._trim_white_margins(image).save(target_path, optimize=True)

    def _trim_white_margins(self, image):
        difference = ImageChops.difference(image, Image.new("RGB", image.size, "white"))
        box = difference.getbbox()
        if box is None:
            return image
        left, top, right, bottom = box
        return image.crop((
            max(0, left - TRIM_MARGIN), max(0, top - TRIM_MARGIN),
            min(image.width, right + TRIM_MARGIN), min(image.height, bottom + TRIM_MARGIN),
        ))

    def _render_part(self, part):
        page = self._document[part.page_index]
        clip = part.region & page.rect
        pixmap = page.get_pixmap(dpi=RENDER_DPI, clip=clip)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        scale = RENDER_DPI / 72
        painter = ImageDraw.Draw(image)
        for blank in part.blanks:
            box = (blank.x0 - clip.x0 - 1, blank.y0 - clip.y0 - 1, blank.x1 - clip.x0 + 1, blank.y1 - clip.y0 + 1)
            painter.rectangle([coordinate * scale for coordinate in box], fill="white")
        return image
