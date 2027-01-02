import argparse
import re
import subprocess
from pathlib import Path

import pymupdf

from accent_spans import render_accent_spans
from dehyphenator import Dehyphenator
from docx_preparer import build_preparer
from figure_replacer import FigureReplacer, figure_image_path
from front_pages import COVER_IMAGE, FrontMatterReplacer, TITLE_PAGE_IMAGE
from page_marker_inserter import PageMarkerInserter
from pdf_figures import FigureLocator, FigureRenderer
from book_language import detect_language, labels_for
from chapter_splitter import ChapterSplitter, HomeNoteBuilder, NavigationAdder, Note
from pdf_book import PdfBook
from pdf_pages import ChapterOpenerLocator, PageStartBuilder

SCRIPT_DIRECTORY = Path(__file__).parent
PANDOC_TIMEOUT_SECONDS = 280
ANCHOR_SPAN = re.compile(r'<span id="_bookmark\d+" class="anchor"></span>')
ORPHAN_PAGE_NUMBER = re.compile(r"^\*\*\d{1,3}\*\*$")
SMALLCAPS_SPAN = re.compile(r'<span class="smallcaps">(.*?)</span>')
FRONT_PAGE_IMAGES = {0: COVER_IMAGE, 2: TITLE_PAGE_IMAGE}


def convert(source_docx, source_pdf, output_directory, title=None, author=None):
    output_directory.mkdir(parents=True, exist_ok=True)
    prepared_docx = output_directory / "libro_preparado.docx"
    build_preparer().prepare(source_docx, prepared_docx)
    run_pandoc(prepared_docx, output_directory)
    prepared_docx.unlink()
    markdown_path = output_directory / "libro.md"
    markdown = SMALLCAPS_SPAN.sub(r"\1", ANCHOR_SPAN.sub("", markdown_path.read_text(encoding="utf8")))
    language = _pdf_language(source_pdf)
    enriched, opener_pages = enrich_with_pdf(markdown, source_pdf, output_directory, language)
    colored = render_accent_spans(enriched)
    lines = Dehyphenator().apply([line for line in colored.split("\n") if not ORPHAN_PAGE_NUMBER.match(line)])
    notes = ChapterSplitter(language=language).split(lines, opener_pages)
    with pymupdf.open(source_pdf) as document:
        home_builder = build_home(document.metadata, source_pdf, title, author, language)
    write_notes(notes, home_builder, output_directory, language)
    markdown_path.unlink()


def convert_from_pdf(source_pdf, output_directory, title=None, author=None):
    """For a book with no Word file: the text, the code and the structure come from the PDF."""
    with pymupdf.open(source_pdf) as document:
        book = PdfBook(document)
        notes = book.notes()
        output_directory.mkdir(parents=True, exist_ok=True)
        book.render_images(output_directory)
        (output_directory / "book-style.css").write_text(book.style.css(), encoding="utf8")
        language = book.language
        write_notes(notes, build_home(document.metadata, source_pdf, title, author, language), output_directory, language)
    print(f"notas: {len(notes) + 1} | figuras: {len(book.figures)}")


def build_home(metadata, source_pdf, title=None, author=None, language="es"):
    return HomeNoteBuilder(
        title or metadata.get("title") or source_pdf.stem,
        author if author is not None else metadata.get("author", ""),
        language,
    )


def write_notes(notes, home_builder, output_directory, language="es"):
    labels = labels_for(language)
    home = Note(labels["home_file"], labels["home_title"], home_builder.build(notes))
    for note in [home] + NavigationAdder(language).add(notes):
        (output_directory / f"{note.name}.md").write_text("\n".join(note.lines), encoding="utf8")


def _pdf_language(source_pdf):
    with pymupdf.open(source_pdf) as document:
        texts = [page.get_text() for page in document]
    return detect_language(texts)


def run_pandoc(prepared_docx, output_directory):
    subprocess.run(
        [
            "pandoc", str(prepared_docx),
            "-f", "docx", "-t", "gfm", "--wrap=none",
            "--extract-media=imagenes",
            "--lua-filter", str(SCRIPT_DIRECTORY / "code_blocks.lua"),
            "-o", "libro.md",
        ],
        cwd=output_directory,
        check=True,
        timeout=PANDOC_TIMEOUT_SECONDS,
    )


def enrich_with_pdf(markdown, source_pdf, output_directory, language="es"):
    document = pymupdf.open(source_pdf)
    figures = FigureLocator(document).locate_all()
    replacement = FigureReplacer().replace(markdown.split("\n"), figures)
    front_lines, front_pages = FrontMatterReplacer().replace(replacement.lines)
    render_figures(document, replacement.placed, output_directory)
    render_front_pages(document, front_pages, output_directory)
    placed_labels = {figure.file_label for figure in replacement.placed}
    start_builder = PageStartBuilder(document)
    page_starts = start_builder.build(figures, placed_labels)
    opener_pages = ChapterOpenerLocator(document, start_builder.printed_numbers()).locate()
    lines, approximated_pages = PageMarkerInserter(labels_for(language)["page"]).insert(front_lines, page_starts)
    print(f"figuras en el PDF: {len(figures)} | reemplazadas en el libro: {len(replacement.placed)}")
    print(f"paginas con marcador: {len(page_starts)} (ubicadas por aproximacion: {approximated_pages})")
    print(f"figuras sin reemplazar: {sorted(set(f.file_label for f in figures) - placed_labels)}")
    return "\n".join(lines), opener_pages


def render_front_pages(document, page_indexes, output_directory):
    renderer = FigureRenderer(document)
    for page_index in page_indexes:
        renderer.render_page(page_index, output_directory / FRONT_PAGE_IMAGES[page_index])


def render_figures(document, figures, output_directory):
    (output_directory / "imagenes" / "figuras").mkdir(parents=True, exist_ok=True)
    renderer = FigureRenderer(document)
    for figure in figures:
        renderer.render(figure, output_directory / figure_image_path(figure.file_label))


def build_parser():
    parser = argparse.ArgumentParser(
        description="Convierte un libro en una boveda de Obsidian",
        usage="convert_book.py [libro.docx] libro.pdf carpeta_salida [--title T] [--author A]",
    )
    parser.add_argument("paths", nargs="+", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--title", help="titulo del libro (por defecto, el de los metadatos del PDF)")
    parser.add_argument("--author", help="autor (por defecto, el de los metadatos del PDF)")
    return parser


def main(argv=None):
    parser = build_parser()
    options = parser.parse_args(argv)
    suffixes = [path.suffix.lower() for path in options.paths[:-1]]
    if suffixes == [".docx", ".pdf"]:
        convert(*options.paths, title=options.title, author=options.author)
    elif suffixes == [".pdf"]:
        convert_from_pdf(*options.paths, title=options.title, author=options.author)
    else:
        parser.error("se esperan libro.docx libro.pdf carpeta_salida, o libro.pdf carpeta_salida")


if __name__ == "__main__":
    main()
