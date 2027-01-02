"""The alphabetical index, with each page number linked to its page marker."""

import re
from collections import Counter

from pdf_lines import is_running_footer, is_running_header, merge_baselines, page_lines

LEVEL_WIDTH = 9.0
CONTINUATION_LEVELS = 1.5
PAGE_LIST = re.compile(r"(?:^|(?<=\s))\d{1,3}(?:[–-]\d{1,3})?(?:\s*,\s*\d{1,3}(?:[–-]\d{1,3})?)*$")
NUMBER = re.compile(r"\d{1,3}")
LETTER = re.compile(r"^[A-Z]$|^Symbols$", re.IGNORECASE)


class IndexReader:
    def __init__(self, text, note_of_page, page_word="Página"):
        self._text = text
        self._note_of_page = note_of_page
        self._page_word = page_word

    def read(self, pages_with_margins):
        entries = []
        resumed = False
        for page, _margin in pages_with_margins:
            raw = page_lines(page)
            visible = [
                line for line in raw
                if line.text.strip() and not is_running_header(line)
                and not is_running_footer(line, page.rect.height, raw)
            ]
            entry_size = _entry_size(visible)
            lines = [
                line for line in visible
                if abs(line.first.size - entry_size) <= 0.6 or _letter_heading(line, entry_size)
            ]
            middle = page.rect.width / 2
            columns = []
            for group in (
                [line for line in lines if line.x0 < middle],
                [line for line in lines if line.x0 >= middle],
            ):
                if group:
                    columns.append((min(line.x0 for line in group), group))
            for column_left, column in columns:
                for line in merge_baselines(sorted(column, key=lambda item: (item.baseline, item.x0))):
                    # A column may open by repeating the entry it goes on with.
                    if line.text.rstrip().endswith("(continued)"):
                        resumed = True
                        continue
                    self._add(entries, line, column_left, resumed, entry_size)
                    resumed = False
        return self._write(entries)

    def _add(self, entries, line, column_left, resumed, entry_size):
        if _letter_heading(line, entry_size):
            entries.append((None, [line]))
            return
        level = (line.x0 - column_left) / LEVEL_WIDTH
        previous = entries[-1][0] if entries and not resumed else None
        previous_text = self._text.plain(entries[-1][1]) if entries and not resumed else ""
        continuation = line.text.strip()[:1]
        wrapped = (
            previous is not None
            and line.x0 > column_left + 4
            and not PAGE_LIST.search(previous_text)
            and previous_text.rstrip()[-1:] not in ".?!"
            and continuation.isupper()
        )
        if previous is not None and (wrapped or level - previous >= CONTINUATION_LEVELS):
            entries[-1][1].append(line)
        else:
            entries.append((max(0, round(level)), [line]))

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


def _entry_size(lines):
    sizes = Counter(round(line.first.size, 1) for line in lines if 7.0 <= line.first.size <= 11.0)
    return sizes.most_common(1)[0][0] if sizes else 9.0


def _letter_heading(line, entry_size):
    return line.first.size > entry_size + 0.5 and bool(LETTER.match(line.text.strip()))
