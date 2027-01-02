"""The two-column alphabetical index, with each page number linked to its page marker."""

import re

from pdf_lines import is_footer_number, is_running_header, merge_baselines, page_lines

COLUMN_WIDTH = 210.0
INDEX_OUTDENT = 36.0
LEVEL_WIDTH = 9.0
CONTINUATION_LEVELS = 1.5
ENTRY_SIZE = 9.0
LETTER_SIZE = 10.0
PAGE_LIST = re.compile(r"(?:^|(?<=\s))\d{1,3}(?:[–-]\d{1,3})?(?:\s*,\s*\d{1,3}(?:[–-]\d{1,3})?)*$")
NUMBER = re.compile(r"\d{1,3}")


class IndexReader:
    def __init__(self, text, note_of_page, page_word="Página"):
        self._text = text
        self._note_of_page = note_of_page
        self._page_word = page_word

    def read(self, pages_with_margins):
        entries = []
        resumed = False
        for page, margin in pages_with_margins:
            lines = [
                line for line in page_lines(page)
                if not is_running_header(line) and not is_footer_number(line, page.rect.height)
                and line.first.size in (ENTRY_SIZE, LETTER_SIZE)
            ]
            left = margin - INDEX_OUTDENT
            for column_left in (left, left + COLUMN_WIDTH):
                column = [line for line in lines if 0 <= line.x0 - column_left + 4 < COLUMN_WIDTH]
                for line in merge_baselines(column):
                    # A column may open by repeating the entry it goes on with.
                    if line.text.rstrip().endswith("(continued)"):
                        resumed = True
                        continue
                    self._add(entries, line, column_left, resumed)
                    resumed = False
        return self._write(entries)

    def _add(self, entries, line, column_left, resumed):
        if line.first.size == LETTER_SIZE:
            entries.append((None, [line]))
            return
        level = (line.x0 - column_left) / LEVEL_WIDTH
        previous = entries[-1][0] if entries and not resumed else None
        if previous is not None and level - previous >= CONTINUATION_LEVELS:
            entries[-1][1].append(line)
        else:
            entries.append((round(level), [line]))

    def _write(self, entries):
        lines = []
        for level, entry_lines in entries:
            text = self._text.markdown(entry_lines)
            if level is None:
                lines += ["", f"## {text}", ""]
            else:
                lines.append(f"{'  ' * level}- {self.link_pages(text)}")
        return lines

    def link_pages(self, entry):
        pages = PAGE_LIST.search(entry)
        if not pages:
            return entry
        return entry[:pages.start()] + NUMBER.sub(self._link, pages.group(0))

    def _link(self, match):
        note = self._note_of_page.get(int(match.group(0)))
        return f"[[{note}#{self._page_word} {match.group(0)}|{match.group(0)}]]" if note else match.group(0)
