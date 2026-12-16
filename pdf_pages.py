from collections import Counter
from dataclasses import dataclass

import pymupdf

from pdf_blocks import block_text, is_body_block
from pdf_figures import CAPTION_START, FOOTER_HEIGHT, HEADER_BOTTOM, PAGE_NUMBER
from text_normalization import normalize

NEEDLE_LENGTH = 40
MINIMUM_BODY_TEXT_LENGTH = 24
FOOTER_NUMBER_ZONE = 80
RUNNING_HEADER_ZONE = 60.0
RUNNING_HEADER_MAXIMUM_SIZE = 9.6
MAXIMUM_NEEDLES = 6


@dataclass(frozen=True)
class PageStart:
    printed_number: int
    text_needles: tuple
    figure_label: str


class PageStartBuilder:
    def __init__(self, document):
        self._document = document

    def build(self, figures, placed_labels):
        numbers = self.printed_numbers()
        figure_tops = self._figure_tops(figures, placed_labels)
        starts = []
        for page in self._document:
            number = numbers[page.number]
            if number is None or number <= 0:
                continue
            candidates = self._body_candidates(page)
            text_top = candidates[0][1] if candidates else None
            figure_top, label = figure_tops.get(page.number, (None, None))
            starts_with_figure = figure_top is not None and (text_top is None or figure_top < text_top)
            needles = tuple(needle for needle, _ in candidates)
            starts.append(PageStart(number, needles, label if starts_with_figure else None))
        return starts

    def _figure_tops(self, figures, placed_labels):
        tops = {}
        for figure in figures:
            if figure.file_label not in placed_labels:
                continue
            for part in figure.parts:
                known = tops.get(part.page_index)
                if known is None or part.region.y0 < known[0]:
                    tops[part.page_index] = (part.region.y0, figure.file_label)
        return tops

    def _body_candidates(self, page):
        blocks = sorted(
            (block for block in page.get_text("dict")["blocks"] if block["type"] == 0),
            key=lambda block: block["bbox"][1],
        )
        candidates = []
        for block in blocks:
            text = block_text(block)
            if self._is_prose(page, block, text):
                candidates.append((normalize(text)[:NEEDLE_LENGTH], block["bbox"][1]))
        return candidates[:MAXIMUM_NEEDLES]

    def _is_prose(self, page, block, text):
        top = block["bbox"][1]
        largest = max(span["size"] for line in block["lines"] for span in line["spans"])
        in_page_area = HEADER_BOTTOM < top < page.rect.height - FOOTER_HEIGHT
        is_running_header = top < RUNNING_HEADER_ZONE and largest < RUNNING_HEADER_MAXIMUM_SIZE
        return (
            in_page_area
            and not is_running_header
            and is_body_block(block)
            and not CAPTION_START.match(text)
            and len(normalize(text)) >= MINIMUM_BODY_TEXT_LENGTH
        )

    def printed_numbers(self):
        numbers = [self._printed_number(page) for page in self._document]
        for index in range(1, len(numbers)):
            if numbers[index] is None and numbers[index - 1] is not None:
                numbers[index] = numbers[index - 1] + 1
        for index in range(len(numbers) - 2, -1, -1):
            if numbers[index] is None and numbers[index + 1] is not None:
                numbers[index] = numbers[index + 1] - 1
        return self._keep_main_sequence(numbers)

    def _keep_main_sequence(self, numbers):
        offsets = Counter(index - number for index, number in enumerate(numbers) if number is not None)
        main_offset = offsets.most_common(1)[0][0]
        return [
            number if number is not None and index - number == main_offset else None
            for index, number in enumerate(numbers)
        ]

    def _printed_number(self, page):
        for x0, y0, x1, y1, text, *_ in page.get_text("words"):
            in_header = y1 < HEADER_BOTTOM + 10
            in_footer = y0 > page.rect.height - FOOTER_NUMBER_ZONE
            if (in_header or in_footer) and PAGE_NUMBER.match(text):
                return int(text)
        return None


class ChapterOpenerLocator:
    OPENER_TEXT = "This chapter covers"

    def __init__(self, document, printed_numbers):
        self._document = document
        self._printed_numbers = printed_numbers

    def locate(self):
        return [
            self._printed_numbers[page.number]
            for page in self._document
            if self.OPENER_TEXT in page.get_text() and self._printed_numbers[page.number] is not None
        ]
