import re
import subprocess
import sys
from pathlib import Path

import pymupdf

from accent_spans import render_accent_spans
from dehyphenator import Dehyphenator
from docx_preparer import build_preparer
from figure_replacer import FigureReplacer, figure_image_path
from front_pages import COVER_IMAGE, FrontMatterReplacer, TITLE_PAGE_IMAGE
from page_marker_inserter import PageMarkerInserter
from pdf_figures import FigureLocator, FigureRenderer
from chapter_splitter import ChapterSplitter, HomeNoteBuilder, NavigationAdder, Note
from pdf_pages import ChapterOpenerLocator, PageStartBuilder

SCRIPT_DIRECTORY = Path(__file__).parent
PANDOC_TIMEOUT_SECONDS = 280
ANCHOR_SPAN = re.compile(r'<span id="_bookmark\d+" class="anchor"></span>')
ORPHAN_PAGE_NUMBER = re.compile(r"^\*\*\d{1,3}\*\*$")
SMALLCAPS_SPAN = re.compile(r'<span class="smallcaps">(.*?)</span>')
FRONT_PAGE_IMAGES = {0: COVER_IMAGE, 2: TITLE_PAGE_IMAGE}


def convert(source_docx, source_pdf, output_directory):
    output_directory.mkdir(parents=True, exist_ok=True)
    prepared_docx = output_directory / "libro_preparado.docx"
    build_preparer().prepare(source_docx, prepared_docx)
    run_pandoc(prepared_docx, output_directory)
    prepared_docx.unlink()
    markdown_path = output_directory / "libro.md"
    markdown = SMALLCAPS_SPAN.sub(r"\1", ANCHOR_SPAN.sub("", markdown_path.read_text(encoding="utf8")))
    enriched, opener_pages = enrich_with_pdf(markdown, source_pdf, output_directory)
    colored = render_accent_spans(enriched)
    lines = Dehyphenator().apply([line for line in colored.split("\n") if not ORPHAN_PAGE_NUMBER.match(line)])
    write_notes(lines, opener_pages, output_directory)
    markdown_path.unlink()


def write_notes(lines, opener_pages, output_directory):
    notes = ChapterSplitter().split(lines, opener_pages)
    home = Note("00 Inicio", "Inicio", HomeNoteBuilder().build(notes))
    for note in [home] + NavigationAdder().add(notes):
        (output_directory / f"{note.name}.md").write_text("\n".join(note.lines), encoding="utf8")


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


def enrich_with_pdf(markdown, source_pdf, output_directory):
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
    lines, approximated_pages = PageMarkerInserter().insert(front_lines, page_starts)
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


if __name__ == "__main__":
    convert(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
