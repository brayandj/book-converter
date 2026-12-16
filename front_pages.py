import re

from text_normalization import normalize

HTML_TAG = re.compile(r"<[^>]+>")
COVER_IMAGE = "imagenes/figuras/portada.png"
TITLE_PAGE_IMAGE = "imagenes/figuras/portada-interior.png"
COVER_PAGE_INDEX = 0
TITLE_PAGE_INDEX = 2
FIRST_FIGURE_MARKER = "![Figure 1]("
TITLE_LINE = "springstarthere"
FOLLOWING_LINE_START = "foronlineinformation"


class FrontMatterReplacer:
    def replace(self, lines):
        replaced = []
        cover_end = self._first_index(lines, lambda line: FIRST_FIGURE_MARKER in line)
        if cover_end is not None:
            lines[0:cover_end] = ["", f"![Portada]({COVER_IMAGE})", ""]
            replaced.append(COVER_PAGE_INDEX)
        title_start = self._first_index(lines, lambda line: self._plain(line) == TITLE_LINE)
        title_end = self._first_index(lines, lambda line: self._plain(line).startswith(FOLLOWING_LINE_START))
        if title_start is not None and title_end is not None and title_start < title_end:
            lines[title_start:title_end] = ["", f"![Portada interior]({TITLE_PAGE_IMAGE})", ""]
            replaced.append(TITLE_PAGE_INDEX)
        return lines, replaced

    def _plain(self, line):
        return normalize(HTML_TAG.sub("", line))

    def _first_index(self, lines, predicate):
        for index, line in enumerate(lines):
            if predicate(line):
                return index
        return None
