import re

MARKDOWN_LINK_TARGET = re.compile(r"\]\([^)]*\)")
HTML_TAG = re.compile(r"<[^>]+>")
NUMBERED_ENTRY = re.compile(r"^(\d+)\.\s+■\s*(.+)$")
TRAILING_PAGE_NUMBER = re.compile(r"\s+\d+$")
BRIEF_CONTENTS = "brief contents"
CONTENTS = "contents"
PART_ENTRY = "Part "
HEADING_PREFIX = "# "


class ChapterTitleParser:
    def parse(self, lines):
        titles = {}
        current = None
        for line in self._brief_contents_lines(lines):
            text = self._clean(line)
            entry = NUMBERED_ENTRY.match(text)
            if entry:
                current = int(entry.group(1))
                titles[current] = entry.group(2)
            elif current and text and not text.startswith(PART_ENTRY) and not text.isalpha():
                titles[current] += " " + text
        return {number: TRAILING_PAGE_NUMBER.sub("", title).strip() for number, title in titles.items()}

    def _brief_contents_lines(self, lines):
        collected = []
        inside = False
        for line in lines:
            heading = self._clean(line) if line.startswith(HEADING_PREFIX) else None
            if heading == BRIEF_CONTENTS:
                inside = True
            elif heading == CONTENTS:
                break
            elif inside:
                collected.append(line)
        return collected

    def _clean(self, line):
        text = MARKDOWN_LINK_TARGET.sub("", HTML_TAG.sub("", line))
        return text.replace("[", "").replace("**", "").lstrip("# ").strip()
