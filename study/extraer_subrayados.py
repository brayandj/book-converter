import argparse
import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

HIGHLIGHT = re.compile(r"==(?=\S)(.+?)(?<=\S)==")
HTML_TAG = re.compile(r"<[^>]+>")
PAGE_HEADING = re.compile(r"^###### (?:Página|Page) (\d+)$")
SECTION_HEADING = re.compile(r"^#{1,5}\s+(.*)$")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
SPACES = re.compile(r"\s+")
FENCE = "```"
BLOCK_ID = re.compile(r" \^([A-Za-z0-9-]+)\s*$")
MAXIMUM_CONTEXT_LENGTH = 500
IDENTIFIER_LENGTH = 12
JSON_VERSION = 1
DEFAULT_REPORT = "Subrayados.md"
HIGHLIGHTS_JSON = "Subrayados.json"
HIGHLIGHTS_FOLDER = "Subrayados"


def clean(text):
    return SPACES.sub(" ", HTML_TAG.sub("", text)).strip()


def normalize(text):
    return SPACES.sub(" ", text.lower()).strip()


def identify(note, normalized_text, occurrence):
    key = f"{note}\u001f{normalized_text}\u001f{occurrence}"
    return hashlib.sha1(key.encode("utf8")).hexdigest()[:IDENTIFIER_LENGTH]


@dataclass(frozen=True)
class Highlight:
    text: str
    page: int
    section: str
    context: str
    note: str = ""
    line: int = 0
    id: str = ""
    block: str = ""
    page_word: str = "Página"

    @property
    def link(self):
        if self.note and self.block:
            return f"[[{self.note}#^{self.block}]]"
        target = f"{self.note}#{self.page_word} {self.page}" if self.page else self.note
        return f"[[{target}]]"


@dataclass(frozen=True)
class Paragraph:
    text: str
    line: int
    page: int
    section: str
    page_word: str = "Página"


class ParagraphReader:
    def read(self, lines):
        paragraphs = []
        page = 0
        page_word = "Página"
        section = ""
        inside_code = False
        buffer = []
        start = 0
        for number, line in enumerate(lines, start=1):
            if line.startswith(FENCE):
                self._flush(paragraphs, buffer, start, page, section, page_word)
                buffer = []
                inside_code = not inside_code
                continue
            if inside_code:
                continue
            page_match = PAGE_HEADING.match(line)
            heading = SECTION_HEADING.match(line)
            if page_match or heading or not line.strip():
                self._flush(paragraphs, buffer, start, page, section, page_word)
                buffer = []
                if page_match:
                    page = int(page_match.group(1))
                    page_word = "Page" if line.startswith("###### Page ") else "Página"
                elif heading:
                    section = clean(heading.group(1))
                continue
            if LIST_ITEM.match(line) or line.lstrip().startswith("|"):
                self._flush(paragraphs, buffer, start, page, section, page_word)
                buffer = []
            if not buffer:
                start = number
            buffer.append(line.strip())
        self._flush(paragraphs, buffer, start, page, section, page_word)
        return paragraphs

    def _flush(self, paragraphs, buffer, start, page, section, page_word="Página"):
        if buffer:
            paragraphs.append(Paragraph(" ".join(buffer), start, page, section, page_word))


class HighlightExtractor:
    def extract(self, lines, note=""):
        highlights = []
        occurrences = {}
        for paragraph in ParagraphReader().read(lines):
            context = clean(HIGHLIGHT.sub(r"\1", paragraph.text))[:MAXIMUM_CONTEXT_LENGTH]
            for match in HIGHLIGHT.finditer(paragraph.text):
                text = clean(match.group(1))
                key = normalize(text)
                occurrence = occurrences.get(key, 0)
                occurrences[key] = occurrence + 1
                highlights.append(
                    Highlight(
                        text, paragraph.page, paragraph.section, context, note, paragraph.line,
                        identify(note, key, occurrence), page_word=paragraph.page_word,
                    )
                )
        return highlights


class HighlightReport:
    def render(self, highlights_by_note, links=False):
        total = sum(len(items) for items in highlights_by_note.values())
        lines = [
            "# Book highlights",
            "",
            f"Total: {total} highlights in {len(highlights_by_note)} notes",
            "",
        ]
        for note, highlights in highlights_by_note.items():
            lines += [f"## {note} ({len(highlights)})", ""]
            lines += self.render_highlights(highlights, links)
        return "\n".join(lines).rstrip() + "\n"

    def render_highlights(self, highlights, links=False):
        lines = []
        current_section = None
        for highlight in highlights:
            if highlight.section != current_section:
                current_section = highlight.section
                lines += [f"### {current_section or 'No section'}", ""]
            page = f"p. {highlight.page}" if highlight.page else "no page"
            suffix = f" · {highlight.link}" if links and highlight.note else ""
            lines.append(f"- **{page}** — {highlight.text}{suffix}")
            if highlight.context and highlight.context != highlight.text:
                lines.append(f"  - Context: {highlight.context}")
        lines.append("")
        return lines


class HighlightJson:
    def render(self, highlights_by_note):
        items = [
            {
                "id": highlight.id,
                "note": note,
                "page": highlight.page,
                "section": highlight.section,
                "line": highlight.line,
                "text": highlight.text,
                "context": highlight.context,
                "link": highlight.link,
                "block": highlight.block,
            }
            for note, highlights in highlights_by_note.items()
            for highlight in highlights
        ]
        return json.dumps({"version": JSON_VERSION, "highlights": items}, ensure_ascii=False, indent=2) + "\n"


class NoteReportWriter:
    def __init__(self, folder, book_tag):
        self._folder = folder
        self._book_tag = book_tag
        self._report = HighlightReport()

    def write(self, highlights_by_note):
        self._folder.mkdir(parents=True, exist_ok=True)
        for note, highlights in highlights_by_note.items():
            lines = [
                "---",
                f"tags: [subrayados, libro/{self._book_tag}]",
                f'fuente: "[[{note}]]"',
                f"subrayados: {len(highlights)}",
                "---",
                f"# Highlights — {note}",
                "",
            ]
            lines += self._report.render_highlights(highlights, links=True)
            (self._folder / f"{note}.md").write_text("\n".join(lines), encoding="utf8")


def note_paths(vault_folder, recursive, excluded):
    candidates = vault_folder.rglob("*.md") if recursive else vault_folder.glob("*.md")
    for path in sorted(candidates):
        relative = path.relative_to(vault_folder)
        if any(part.startswith(".") for part in relative.parts):
            continue
        if any(path == item or item in path.parents for item in excluded):
            continue
        yield path


def inside_table(lines, index):
    if lines[index].lstrip().startswith("|"):
        return True
    before = "\n".join(lines[: index + 1]).lower()
    return before.rfind("<table") > before.rfind("</table>")


def block_end(lines, start):
    if LIST_ITEM.match(lines[start]) or lines[start].lstrip().startswith("|"):
        return start
    end = start
    while end + 1 < len(lines):
        nxt = lines[end + 1]
        if not nxt.strip() or nxt.startswith("#") or nxt.startswith(FENCE) or LIST_ITEM.match(nxt):
            break
        end += 1
    return end


def stamp_block(lines, start, block_id):
    if start < 0 or start >= len(lines) or inside_table(lines, start):
        return ""
    end = block_end(lines, start)
    if inside_table(lines, end):
        return ""
    existing = BLOCK_ID.search(lines[end])
    if existing:
        return existing.group(1)
    lines[end] = lines[end].rstrip() + f" ^{block_id}"
    return block_id


def anchor_highlights(vault_folder, highlights_by_note):
    anchored = {}
    for note, highlights in highlights_by_note.items():
        path = vault_folder / f"{note}.md"
        if not path.exists():
            anchored[note] = highlights
            continue
        lines = path.read_text(encoding="utf8").split("\n")
        blocks = {}
        for highlight in highlights:
            start = highlight.line - 1
            block = stamp_block(lines, start, highlight.id)
            if block:
                blocks[highlight.id] = block
        path.write_text("\n".join(lines), encoding="utf8")
        anchored[note] = [replace(highlight, block=blocks.get(highlight.id, "")) for highlight in highlights]
    return anchored


PUNCT = re.compile(r"[^\w]+", re.UNICODE)


def plain(text):
    text = HTML_TAG.sub("", text)
    text = text.replace("`", "").replace("*", "").replace("_", "")
    return normalize(text)


def loose(text):
    return re.sub(r"\s+", " ", PUNCT.sub(" ", plain(text))).strip()


def paragraph_starts(lines):
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip() or line.startswith("#") or line.startswith(FENCE):
            index += 1
            continue
        end = block_end(lines, index)
        yield index, end
        index = end + 1


def find_passage(lines, passage):
    needle = plain(passage)
    if len(needle) < 24:
        return -1
    needle = needle[:80]
    for index, end in paragraph_starts(lines):
        if needle in plain(" ".join(lines[index : end + 1])):
            return index
    loose_needle = loose(passage)
    if len(loose_needle) < 24:
        return -1
    loose_needle = loose_needle[:80]
    hits = [
        index
        for index, end in paragraph_starts(lines)
        if loose_needle in loose(" ".join(lines[index : end + 1]))
    ]
    return hits[0] if len(hits) == 1 else -1


def anchor_kindle(vault_folder, highlights):
    by_note = {}
    for item in highlights:
        by_note.setdefault(item.get("note", ""), []).append(item)
    for note, items in by_note.items():
        path = vault_folder / f"{note}.md"
        if not note or not path.exists():
            continue
        lines = path.read_text(encoding="utf8").split("\n")
        for item in items:
            start = find_passage(lines, item.get("text", ""))
            block = stamp_block(lines, start, item["id"]) if start >= 0 else ""
            item["block"] = block
            if block:
                item["link"] = f"[[{note}#^{block}]]"
                item["line"] = start + 1
        path.write_text("\n".join(lines), encoding="utf8")
    return highlights


def collect(vault_folder, output_name, recursive=False, excluded=()):
    extractor = HighlightExtractor()
    highlights_by_note = {}
    for note in note_paths(vault_folder, recursive, excluded):
        if note.name == output_name:
            continue
        highlights = extractor.extract(note.read_text(encoding="utf8").split("\n"), note.stem)
        if highlights:
            highlights_by_note.setdefault(note.stem, []).extend(highlights)
    return highlights_by_note


def resolve_outputs(options):
    report = options.salida
    json_path = options.json
    notes_folder = options.por_nota
    if options.estudio:
        json_path = json_path or options.estudio / HIGHLIGHTS_JSON
        notes_folder = notes_folder or options.estudio / HIGHLIGHTS_FOLDER
    if report is None and json_path is None and notes_folder is None:
        report = Path(DEFAULT_REPORT)
    return report, json_path, notes_folder


def build_parser():
    parser = argparse.ArgumentParser(description="Extrae los subrayados ==texto== de las notas del libro")
    parser.add_argument("carpeta", type=Path, help="Carpeta de la bóveda con las notas")
    parser.add_argument("-o", "--salida", type=Path, help=f"Reporte único en Markdown (por defecto {DEFAULT_REPORT} si no hay otra salida)")
    parser.add_argument("--json", type=Path, help="Archivo JSON con todos los subrayados")
    parser.add_argument("--por-nota", type=Path, help="Carpeta donde escribir un Markdown por nota")
    parser.add_argument("--estudio", type=Path, help=f"Carpeta de estudio: escribe {HIGHLIGHTS_JSON} y {HIGHLIGHTS_FOLDER}/")
    parser.add_argument("--recursivo", action="store_true", help="Busca notas también en subcarpetas")
    parser.add_argument("--enlaces", action="store_true", help="Añade enlaces [[nota#Página N]] al reporte único")
    parser.add_argument("--etiqueta", default="libro", help="Etiqueta del libro para las notas por capítulo")
    return parser


def main(argv=None):
    options = build_parser().parse_args(argv)
    report, json_path, notes_folder = resolve_outputs(options)
    excluded = [path for path in (options.estudio, report, json_path, notes_folder) if path]
    highlights_by_note = collect(options.carpeta, report.name if report else "", options.recursivo, excluded)
    highlights_by_note = anchor_highlights(options.carpeta, highlights_by_note)
    if report:
        report.write_text(HighlightReport().render(highlights_by_note, options.enlaces), encoding="utf8")
    if json_path:
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(HighlightJson().render(highlights_by_note), encoding="utf8")
    if notes_folder:
        NoteReportWriter(notes_folder, options.etiqueta).write(highlights_by_note)
    total = sum(len(items) for items in highlights_by_note.values())
    print(f"{total} subrayados en {len(highlights_by_note)} notas")


if __name__ == "__main__":
    main()
