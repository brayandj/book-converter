"""Builds the notes of a book straight from its PDF, using the outline (bookmarks) for the structure."""

import re
from dataclasses import dataclass

import pymupdf

from book_language import detect_language, labels_for, restore_ligatures
from chapter_splitter import FORBIDDEN_FILE_CHARACTERS, Note
from figure_replacer import figure_image_path
from front_pages import COVER_IMAGE
from pdf_contents import contents_markdown
from pdf_figures import Figure, FigurePart, FigureRenderer
from pdf_index import IndexReader
from pdf_inline import ParagraphText, Vocabulary, clean
from pdf_lines import page_lines
from pdf_markdown import MarkdownWriter, join_pages
from pdf_page import Element, PageReader, page_margin
from pdf_pages import PageStartBuilder
from pdf_style import learn_style, use_style

CHAPTER_ENTRY = re.compile(r"^(\d+)\s+(.+)$")
PART_ENTRY = re.compile(r"^Part (\d+)\W+(.+)$")
READING_FRONT = ("foreword", "preface", "acknowledgments", "about this book", "about the author", "about the cover")
PRINTED_CONTENTS = ("brief contents", "contents")
INDEX_ENTRY_SIZE = 9.0


@dataclass(frozen=True)
class Section:
    title: str
    start: int
    end: int
    number: int = 0
    part: tuple = None


@dataclass(frozen=True)
class Outline:
    front: list
    chapters: list
    appendix: Section
    index: Section
    sections: list


def read_outline(document):
    toc = [(level, " ".join(title.split()), page - 1) for level, title, page in document.get_toc()]
    parts = [
        (int(match.group(1)), match.group(2), page)
        for level, title, page in toc if level == 1 for match in [PART_ENTRY.match(title)] if match
    ]
    numbered = [
        (int(match.group(1)), match.group(2), page)
        for level, title, page in toc if level <= 2 for match in [CHAPTER_ENTRY.match(title)] if match
    ]
    appendix_start = _first_page(toc, "appendix")
    index_start = _first_page(toc, "index")
    if not numbered or appendix_start is None or index_start is None:
        raise ValueError("el indice (marcadores) del PDF no trae capitulos, apendice e 'index'")

    starts, previous = [], 0
    for number, title, page in numbered:
        part = next((part for part in parts if previous < part[2] <= page), None)
        starts.append((number, title, part[2] if part else page, part, page))
        previous = page
    ends = [start[2] for start in starts[1:]] + [appendix_start]
    chapters = [
        Section(title, start, end, number, (part[0], part[1], page) if part else None)
        for (number, title, start, part, page), end in zip(starts, ends)
    ]

    # Page 0 is the cover image. Parts are chapter openers, not front matter.
    # Praise, title pages, copyright, brief contents and the printed contents sit in these entries.
    front_entries = [
        (title, page) for level, title, page in toc
        if level == 1 and 0 < page < chapters[0].start and not PART_ENTRY.match(title)
    ]
    front_ends = [page for _, page in front_entries[1:]] + [chapters[0].start]
    return Outline(
        [Section(title, page, end) for (title, page), end in zip(front_entries, front_ends)],
        chapters,
        Section("Apéndices", appendix_start, index_start),
        Section("Índice alfabético", index_start, _index_end(document, index_start)),
        [(level, title, page) for level, title, page in toc if level == 3 and page < index_start],
    )


def _first_page(toc, prefix):
    return next((page for level, title, page in toc if level == 1 and title.lower().startswith(prefix)), None)


def _index_end(document, start):
    end = start
    while end < len(document) and any(line.first.size == INDEX_ENTRY_SIZE for line in page_lines(document[end])):
        end += 1
    return end


def chapter_note_name(chapter, labels):
    safe_title = FORBIDDEN_FILE_CHARACTERS.sub("", chapter.title)
    return labels["chapter_file"].format(order=chapter.number + 1, number=chapter.number, title=safe_title)


class PdfBook:
    def __init__(self, document):
        self._document = document
        self._numbers = PageStartBuilder(document).printed_numbers()
        texts = [clean(line.text) for page in document for line in page_lines(page)]
        vocabulary = Vocabulary(texts)
        self._language = detect_language(texts)
        self._labels = labels_for(self._language)
        self._words = {word.lower() for text in texts for word in re.findall(r"[A-Za-z]+", text)}
        self._text = ParagraphText(vocabulary)
        self._style = learn_style(document)
        use_style(self._style)
        self._writer = MarkdownWriter(vocabulary, self._labels["page"], self._style)
        self.figures = []
        self._back_cover_pages = []

    @property
    def language(self):
        return self._language

    @property
    def style(self):
        return self._style

    def notes(self):
        outline = read_outline(self._document)
        chapter_names = [chapter_note_name(chapter, self._labels) for chapter in outline.chapters]
        appendix_name = f"{len(chapter_names) + 2:02d} {self._labels['appendix_title']}"
        index_name = f"{len(chapter_names) + 3:02d} {self._labels['index_title']}"
        note_of_page = {}
        for name, section in zip(chapter_names + [appendix_name], outline.chapters + [outline.appendix]):
            for page in range(section.start, section.end):
                if self._numbers[page] is not None:
                    note_of_page[self._numbers[page]] = name

        notes = [self._front_note(outline, chapter_names, appendix_name, index_name, note_of_page)]
        for name, chapter in zip(chapter_names, outline.chapters):
            title = self._labels["chapter_title"].format(number=chapter.number, title=chapter.title)
            notes.append(Note(name, title, self._chapter_lines(chapter)))
        appendix_title = self._appendix_title(outline.appendix)
        notes.append(Note(appendix_name, self._labels["appendix_title"], self._section_lines(outline.appendix, appendix_title)))
        notes.append(Note(index_name, self._labels["index_title"], self._index_lines(outline.index, note_of_page)))
        return notes

    def render_images(self, output_directory):
        (output_directory / "imagenes" / "figuras").mkdir(parents=True, exist_ok=True)
        renderer = FigureRenderer(self._document)
        renderer.render_page(0, output_directory / COVER_IMAGE)
        for page_index in self._back_cover_pages:
            renderer.render_page(page_index, output_directory / f"imagenes/figuras/back-cover-{page_index + 1}.png")
        for figure in self.figures:
            caption_lines = [pymupdf.Rect(line.x0, line.y0, line.x1, line.y1) for line in figure.caption.lines]
            blanks = tuple(rect for rect in caption_lines if rect.intersects(figure.region))
            part = FigurePart(figure.page_index, figure.region, blanks)
            drawable = Figure(figure.caption.label, "", (part,), "")
            renderer.render(drawable, output_directory / figure_image_path(figure.caption.label))

    def _read(self, page_index, keep_display_titles=False):
        elements = PageReader(
            self._document[page_index], self._numbers[page_index], keep_display_titles
        ).read()
        self.figures += [element.extra for element in elements if element.kind == "figure"]
        return elements

    def _title(self, text, page_index):
        number = self._numbers[page_index]
        return Element("title", None if number is None else number - 1, extra=text)

    def _chapter_lines(self, chapter):
        pages = []
        chapter_page = chapter.part[2] if chapter.part else chapter.start
        for index in range(chapter.start, chapter.end):
            elements = self._read(index)
            if chapter.part and index == chapter.start:
                elements.insert(0, self._title(f"Part {chapter.part[0]}. {chapter.part[1]}", index))
            if index == chapter_page:
                elements.insert(0, self._title(f"Chapter {chapter.number}. {chapter.title}", index))
            pages.append((self._numbers[index], elements))
        return self._writer.write(join_pages(pages))

    def _appendix_title(self, appendix):
        title = next(
            title for level, title, page in self._document.get_toc() if page - 1 == appendix.start and level == 1
        )
        return " ".join(title.replace("—", ". ").split())

    def _section_lines(self, section, title):
        pages = [(self._numbers[index], self._read(index)) for index in range(section.start, section.end)]
        pages[0][1].insert(0, self._title(title, section.start))
        return self._writer.write(join_pages(pages))

    def _front_note(self, outline, chapter_names, appendix_name, index_name, note_of_page):
        lines = ["", f"![{self._labels['cover_alt']}]({COVER_IMAGE})", ""]
        printed = [section for section in outline.front if not section.title.lower().startswith(READING_FRONT)]
        reading = [section for section in outline.front if section.title.lower().startswith(READING_FRONT)]
        for section in printed:
            lines += self._front_section(section)
        lines += [f"## {self._labels['chapter_links']}", ""]
        part_number = 0
        for name, chapter in zip(chapter_names, outline.chapters):
            if chapter.part and chapter.part[0] != part_number:
                part_number = chapter.part[0]
                lines += ["", f"**Part {part_number}. {chapter.part[1]}**", ""]
            lines.append(f"- [[{name}|{chapter.number}. {chapter.title}]]")
            first = chapter.part[2] if chapter.part else chapter.start
            lines += self._section_links(outline.sections, first, chapter.end, note_of_page)
        lines += ["", f"- [[{appendix_name}|Appendix]]"]
        lines += self._section_links(outline.sections, outline.appendix.start, outline.appendix.end, note_of_page)
        lines += [f"- [[{index_name}|Index]]", ""]
        for section in reading:
            lines += self._front_section(section)
        lines += self._back_cover_lines(outline)
        return Note(self._labels["front_file"], self._labels["front_title"], lines)

    def _back_cover_lines(self, outline):
        start = outline.index.end
        pages = [
            index for index in range(start, len(self._document))
            if any(line.text.strip() for line in page_lines(self._document[index]))
        ]
        self._back_cover_pages = pages
        if not pages:
            return []
        lines = [f"## {self._labels['back_cover']}", ""]
        for index in pages:
            lines += [f"![Back cover](imagenes/figuras/back-cover-{index + 1}.png)", ""]
            lines += self._back_cover_text(index)
        return lines

    def _back_cover_text(self, page_index):
        page = self._document[page_index]
        raw = [line for line in page_lines(page) if line.text.strip()]
        middle = page.rect.width / 2
        columns = [
            sorted((line for line in raw if line.x0 < middle), key=lambda line: line.y0),
            sorted((line for line in raw if line.x0 >= middle), key=lambda line: line.y0),
        ]
        written = []
        for column in columns:
            pending_drop = ""
            for line in column:
                text = restore_ligatures(" ".join(line.text.split()), self._words)
                if len(text) == 1 and text.isalpha():
                    pending_drop = text
                    continue
                if pending_drop:
                    joined = pending_drop + text
                    text = joined if joined.split()[0].lower() in self._words else pending_drop + " " + text
                    pending_drop = ""
                written += [text, ""]
        return written

    def _front_section(self, section):
        if section.title.lower() in PRINTED_CONTENTS:
            body = []
            for index in range(section.start, section.end):
                body += contents_markdown(self._document[index], self._style.body_size)
        else:
            pages = [(None, self._read(index, keep_display_titles=True)) for index in range(section.start, section.end)]
            body = self._writer.write(join_pages(pages))
        # The page already prints this title. A second heading would repeat it.
        first = next((line for line in body if line.strip()), "")
        plain = re.sub(r"<[^>]+>", "", first).lstrip("#").strip().lower()
        if plain == section.title.lower():
            return body
        return [f"## {section.title[:1].upper()}{section.title[1:]}", ""] + body

    def _section_links(self, sections, start, end, note_of_page):
        links = []
        for _, title, page in sections:
            number = self._numbers[page]
            if start <= page < end and number in note_of_page:
                links.append(f"  - [[{note_of_page[number]}#{self._labels['page']} {number}|{title}]]")
        return links

    def _index_lines(self, index, note_of_page):
        pages = [(self._document[i], page_margin(i, page_lines(self._document[i]))) for i in range(index.start, index.end)]
        reader = IndexReader(self._text, note_of_page, self._labels["page"])
        number = self._numbers[index.start]
        title = self._writer.block(Element("title", number, extra="Index"))
        return title + [""] + reader.read(pages)
