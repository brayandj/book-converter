import argparse
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

HEADING = re.compile(
    r"Highlight\s*\(\s*(?P<color>\w+)\s*\)\s*-\s*(?P<section>.+?)\s*>\s*"
    r"Page\s*(?P<page>\d+)\s*·\s*Location\s*(?P<location>\d+)"
)
CHAPTER_NAMED = re.compile(r"^Chapter\s+(\d+)")
SECTION_NUMBER = re.compile(r"^(\d+)(?:\.\d+)*")
COLORS_ES = {
    "orange": "naranja", "yellow": "amarillo", "aqua": "aqua",
    "green": "verde", "blue": "azul", "pink": "rosa",
    "red": "rojo", "purple": "morado",
}


@dataclass(frozen=True)
class Highlight:
    part: str
    section: str
    chapter: int
    page: int
    location: int
    color: str
    text: str


class NotebookParser(HTMLParser):
    SECTIONS = ("sectionHeading", "noteHeading", "noteText")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.highlights = []
        self._part = ""
        self._class = None
        self._buffer = []
        self._pending = None

    def handle_starttag(self, tag, attrs):
        if tag == "div":
            cls = dict(attrs).get("class", "")
            if cls in self.SECTIONS:
                self._class = cls
                self._buffer = []

    def handle_endtag(self, tag):
        if tag != "div" or not self._class:
            return
        text = re.sub(r"\s+", " ", "".join(self._buffer)).strip()
        if self._class == "sectionHeading":
            self._part = text
        elif self._class == "noteHeading":
            self._pending = text
        elif self._class == "noteText" and self._pending:
            self._record(self._pending, text)
            self._pending = None
        self._class = None
        self._buffer = []

    def handle_data(self, data):
        if self._class:
            self._buffer.append(data)

    def _record(self, heading, text):
        match = HEADING.search(heading)
        if not match:
            return
        section = match.group("section").strip()
        self.highlights.append(Highlight(
            part=self._part,
            section=section,
            chapter=self._chapter(section),
            page=int(match.group("page")),
            location=int(match.group("location")),
            color=match.group("color").lower(),
            text=text,
        ))

    @staticmethod
    def _chapter(section):
        named = CHAPTER_NAMED.match(section)
        if named:
            return int(named.group(1))
        numbered = SECTION_NUMBER.match(section)
        return int(numbered.group(1)) if numbered else 0


def chapter_note(vault, chapter):
    if not vault or not chapter:
        return None
    prefix = f"{chapter + 1:02d} Cap {chapter:02d}"
    for candidate in sorted(vault.glob(f"{prefix}*.md")):
        return candidate.stem
    return None


def render(highlights, vault):
    by_chapter = {}
    for h in highlights:
        by_chapter.setdefault(h.chapter, []).append(h)
    lines = [
        "---",
        "tipo: subrayados",
        "fuente: Kindle Notebook Export",
        "libro: Spring Start Here",
        "autor: Laurențiu Spilcă",
        "tags: [kindle, libro/spring-start-here]",
        "---",
        "",
        "# Subrayados Kindle — Spring Start Here",
        "",
        "Recuperados del export de Kindle. Cada entrada indica color, sección, página impresa y ubicación Kindle.",
        "",
        f"Total: {len(highlights)} subrayados.",
        "",
    ]
    for chapter in sorted(by_chapter):
        group = by_chapter[chapter]
        label = f"Capítulo {chapter}" if chapter else "Sin capítulo"
        note = chapter_note(vault, chapter)
        lines += [f"## {label}", ""]
        if note:
            lines += [f"Nota del libro: [[{note}]]", ""]
        current_section = None
        for h in group:
            if h.section != current_section:
                current_section = h.section
                lines += [f"### {h.section or 'Sin sección'}", ""]
            color = COLORS_ES.get(h.color, h.color)
            lines.append(
                f"- **p. {h.page}** ({color}, Location {h.location}) — {h.text}"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Convierte un Kindle Notebook Export (.html) a Markdown"
    )
    parser.add_argument("html", type=Path, help="Archivo HTML exportado por Kindle")
    parser.add_argument("-o", "--salida", type=Path, required=True,
                        help="Archivo .md de salida (p. ej. spring-notes/Estudio/Kindle - Spring Start Here.md)")
    parser.add_argument("--boveda", type=Path, default=None,
                        help="Carpeta de la bóveda, para enlazar los capítulos (opcional)")
    options = parser.parse_args(argv)
    parser_nb = NotebookParser()
    parser_nb.feed(options.html.read_text(encoding="utf8"))
    if not parser_nb.highlights:
        raise SystemExit("No se encontraron subrayados en el HTML")
    options.salida.parent.mkdir(parents=True, exist_ok=True)
    options.salida.write_text(
        render(parser_nb.highlights, options.boveda), encoding="utf8"
    )
    print(f"{len(parser_nb.highlights)} subrayados -> {options.salida}")

if __name__ == "__main__":
    main()
