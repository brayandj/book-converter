from bisect import bisect_right
from dataclasses import dataclass

from figure_replacer import figure_image_path
from text_normalization import normalize

FENCE = "```"
NEEDLE_LENGTHS = (40, 24, 16)
UNIQUE_NEEDLE_LENGTH = 40
SEARCH_WINDOW = 9000
PAGE_HEADING_PREFIX = "###### Página "


@dataclass(frozen=True)
class Insertion:
    line: int
    page_number: int


class PageMarkerInserter:
    def __init__(self, page_word="Página"):
        self._page_heading = f"###### {page_word} "

    def insert(self, lines, page_starts):
        stream, line_starts = self._normalized_stream(lines)
        fence_openings = self._fence_openings(lines)
        insertions = []
        missing = []
        cursor = 0
        consecutive_misses = 0
        for start in page_starts:
            window = SEARCH_WINDOW * (1 + consecutive_misses)
            located = self._locate(lines, stream, line_starts, fence_openings, start, cursor, window)
            if located is None:
                missing.append(start.printed_number)
                consecutive_misses += 1
                continue
            consecutive_misses = 0
            insertions.append(located[0])
            cursor = located[1] + 1
        insertions += self._approximate(lines, fence_openings, insertions, missing)
        for insertion in sorted(insertions, key=lambda item: (item.line, item.page_number), reverse=True):
            lines[insertion.line:insertion.line] = ["", f"{self._page_heading}{insertion.page_number}", ""]
        return lines, missing

    def _approximate(self, lines, fence_openings, located, missing):
        by_page = sorted(located, key=lambda item: item.page_number)
        approximated = []
        for page in missing:
            before = [item for item in by_page if item.page_number < page]
            after = [item for item in by_page if item.page_number > page]
            if not before or not after:
                continue
            middle = (before[-1].line + after[0].line) // 2
            line = self._next_paragraph_break(lines, fence_openings, middle, after[0].line)
            approximated.append(Insertion(line, page))
        return approximated

    def _next_paragraph_break(self, lines, fence_openings, start, limit):
        for index in range(start, limit):
            if not lines[index].strip() and index not in fence_openings:
                return min(index + 1, limit)
        return start

    def _normalized_stream(self, lines):
        pieces = []
        starts = []
        offset = 0
        for line in lines:
            normalized = normalize(line)
            starts.append(offset)
            pieces.append(normalized)
            offset += len(normalized)
        return "".join(pieces), starts

    def _fence_openings(self, lines):
        openings = {}
        opening = None
        for index, line in enumerate(lines):
            if line.startswith(FENCE):
                if opening is None:
                    opening = index
                    openings[index] = index
                else:
                    openings[index] = opening
                    opening = None
            elif opening is not None:
                openings[index] = opening
        return openings

    def _locate(self, lines, stream, line_starts, fence_openings, start, cursor, window):
        if start.figure_label:
            located = self._locate_figure(lines, line_starts, start, cursor, window)
            if located is not None:
                return located
        for full_needle in start.text_needles:
            needle = full_needle[:UNIQUE_NEEDLE_LENGTH]
            if len(needle) == UNIQUE_NEEDLE_LENGTH and stream.count(needle) == 1:
                offset = stream.find(needle)
                if offset >= cursor:
                    return self._insertion_at(line_starts, fence_openings, offset, start), offset
        for full_needle in start.text_needles:
            for length in NEEDLE_LENGTHS:
                needle = full_needle[:length]
                offset = stream.find(needle, cursor, cursor + window)
                if len(needle) == length and offset >= 0:
                    return self._insertion_at(line_starts, fence_openings, offset, start), offset
        return None

    def _locate_figure(self, lines, line_starts, start, cursor, window):
        marker = figure_image_path(start.figure_label)
        for index, line in enumerate(lines):
            if marker in line and cursor <= line_starts[index] < cursor + window:
                return Insertion(index, start.printed_number), line_starts[index]
        return None

    def _insertion_at(self, line_starts, fence_openings, offset, start):
        line = bisect_right(line_starts, offset) - 1
        return Insertion(fence_openings.get(line, line), start.printed_number)
