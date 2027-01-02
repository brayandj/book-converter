import re
from dataclasses import dataclass

from book_language import labels_for
from chapter_titles import ChapterTitleParser
from page_marker_inserter import PAGE_HEADING_PREFIX

PAGE_HEADING = re.compile(r"^" + re.escape(PAGE_HEADING_PREFIX) + r"(\d+)$")
HTML_TAG = re.compile(r"<[^>]+>")
FORBIDDEN_FILE_CHARACTERS = re.compile(r'[\\/:*?"<>|]')
MAXIMUM_PAGE_LOOKAHEAD = 4
HOME_NAME = "00 Inicio"


@dataclass(frozen=True)
class Note:
    name: str
    title: str
    lines: list


class ChapterSplitter:
    def __init__(self, title_parser=None, language="es"):
        self._title_parser = title_parser or ChapterTitleParser()
        self._labels = labels_for(language)

    def split(self, lines, opener_pages):
        titles = self._title_parser.parse(lines)
        page_lines = self._page_heading_lines(lines)
        starts = self._chapter_start_lines(lines, page_lines, opener_pages)
        appendix_start = self._first_heading_line(lines, "appendix a")
        index_start = self._first_heading_line(lines, "index")
        boundaries = starts + [appendix_start, index_start, len(lines)]
        labels = self._labels
        notes = [Note(labels["front_file"], labels["front_title"], lines[:boundaries[0]])]
        for number, (begin, end) in enumerate(zip(starts, boundaries[1:]), start=1):
            title = titles.get(number, labels["chapter_title"].format(number=number, title="").rstrip(". "))
            notes.append(Note(
                self._chapter_file_name(number, title),
                labels["chapter_title"].format(number=number, title=title),
                lines[begin:end],
            ))
        count = len(notes) + 1
        notes.append(Note(f"{count:02d} {labels['appendix_title']}", labels["appendix_title"], lines[appendix_start:index_start]))
        notes.append(Note(f"{count + 1:02d} {labels['index_title']}", labels["index_title"], lines[index_start:]))
        return notes

    def _chapter_file_name(self, number, title):
        safe_title = FORBIDDEN_FILE_CHARACTERS.sub("", title)
        return self._labels["chapter_file"].format(order=number + 1, number=number, title=safe_title)

    def _page_heading_lines(self, lines):
        pages = {}
        for index, line in enumerate(lines):
            match = re.match(r"^###### " + re.escape(self._labels["page"]) + r" (\d+)$", line)
            if match:
                pages.setdefault(int(match.group(1)), index)
        return pages

    def _chapter_start_lines(self, lines, page_lines, opener_pages):
        starts = []
        previous_start = 0
        for page in opener_pages:
            line = self._first_marker_from(page_lines, page)
            part_line = self._part_heading_between(lines, previous_start, line)
            start = part_line if part_line is not None else line
            starts.append(start)
            previous_start = line
        return starts

    def _first_marker_from(self, page_lines, page):
        for candidate in range(page, page + MAXIMUM_PAGE_LOOKAHEAD):
            if candidate in page_lines:
                return page_lines[candidate]
        raise ValueError(f"no se encontro marcador cerca de la pagina {page}")

    def _part_heading_between(self, lines, after, before):
        for index in range(after + 1, before):
            if lines[index].startswith("# ") and self._plain(lines[index]).lower().startswith("part "):
                return index
        return None

    def _first_heading_line(self, lines, text):
        for index, line in enumerate(lines):
            if line.startswith("# ") and self._plain(line).lower().startswith(text):
                return index
        raise ValueError(f"no se encontro el encabezado '{text}'")

    def _plain(self, line):
        return HTML_TAG.sub("", line).lstrip("# ").strip()


class HomeNoteBuilder:
    def __init__(self, title, author="", language="es"):
        self._title = title
        self._author = author
        self._labels = labels_for(language)

    def build(self, notes):
        labels = self._labels
        byline = [self._author, ""] if self._author else []
        lines = [f"# {self._title}", ""] + byline + [f"## {labels['chapters']}", ""]
        lines += [f"- [[{note.name}|{note.title}]]" for note in notes]
        lines += ["", f"## {labels['how_title']}", ""] + labels["how"] + ["", f"## {labels['reading_place']}", ""]
        return lines


class NavigationAdder:
    def __init__(self, language="es"):
        self._labels = labels_for(language)

    def add(self, notes):
        labels = self._labels
        result = []
        for position, note in enumerate(notes):
            links = [f"[[{labels['home_file']}|{labels['home_title']}]]"]
            if position > 0:
                links.insert(0, f"[[{notes[position - 1].name}|{labels['previous']}]]")
            if position < len(notes) - 1:
                links.append(f"[[{notes[position + 1].name}|{labels['next']}]]")
            bar = " · ".join(links)
            result.append(Note(note.name, note.title, [bar, ""] + note.lines + ["", "---", "", bar]))
        return result
