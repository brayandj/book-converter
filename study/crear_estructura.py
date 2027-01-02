import argparse
import re
from pathlib import Path

TEMPLATES_FOLDER = Path(__file__).with_name("plantillas")
STUDY_FOLDERS = ("Conceptos", "MOC", "_plantillas")
# In order of preference; the last one is created when the vault has neither.
SUMMARY_FOLDERS = ("Resumenes", "Resúmenes")
CHAPTER_NOTE = re.compile(r"^\d+ (?:Cap|Chapter) (\d+)")
SUMMARY_TEMPLATE = "Resumen.md"


class StudyScaffold:
    def __init__(self, vault, book, book_tag, templates_folder=TEMPLATES_FOLDER):
        self._vault = vault
        self._book = book
        self._book_tag = book_tag
        self._templates = templates_folder
        self._study = vault / "Estudio"

    def create(self):
        created = []
        for name in STUDY_FOLDERS:
            (self._study / name).mkdir(parents=True, exist_ok=True)
        existing = [self._study / name for name in SUMMARY_FOLDERS if (self._study / name).is_dir()]
        summaries = existing[0] if existing else self._study / SUMMARY_FOLDERS[-1]
        summaries.mkdir(exist_ok=True)
        for template in sorted(self._templates.iterdir()):
            created += self._write(self._study / "_plantillas" / template.name, template.read_text(encoding="utf8"))
        chapters = self._chapters()
        created += self._write(self._study / "MOC" / f"MOC - {self._book}.md", self._hub(chapters))
        summary = (self._templates / SUMMARY_TEMPLATE).read_text(encoding="utf8")
        for number, note in chapters:
            text = summary.replace("{{etiqueta}}", self._book_tag).replace("{{capitulo}}", f"Cap {number}").replace("{{nota}}", note)
            filename = f"Resumen - Cap {number}.md"
            # A second note with the same name would make [[Resumen - Cap NN]] ambiguous.
            if not any((folder / filename).exists() for folder in existing):
                created += self._write(summaries / filename, text)
        return created

    def _chapters(self):
        found = []
        for path in sorted(self._vault.glob("*.md")):
            match = CHAPTER_NOTE.match(path.name)
            if match:
                found.append((match.group(1), path.stem))
        return found

    def _hub(self, chapters):
        lines = [
            "---",
            "tipo: moc",
            f"tags: [moc, libro/{self._book_tag}]",
            "---",
            f"# MOC - {self._book}",
            "",
            "Mapa general del libro. Enlaza aquí los MOC por tema, los capítulos y tus resúmenes.",
            "",
            "## Capítulos",
            "",
        ]
        lines += [f"- [[{note}]] · [[Resumen - Cap {number}]]" for number, note in chapters]
        lines += ["", "## MOC por tema", "", "- ", ""]
        return "\n".join(lines)

    def _write(self, path, text):
        if path.exists():
            return []
        path.write_text(text, encoding="utf8")
        return [path]


def build_parser():
    parser = argparse.ArgumentParser(description="Crea la estructura de estudio (Estudio/) de un libro en su bóveda")
    parser.add_argument("bobeda", type=Path)
    parser.add_argument("--libro", default="Spring Start Here")
    parser.add_argument("--etiqueta", default="spring-start-here")
    return parser


def main(argv=None):
    options = build_parser().parse_args(argv)
    created = StudyScaffold(options.bobeda, options.libro, options.etiqueta).create()
    print(f"Archivos creados: {len(created)} (los existentes no se tocan)")


if __name__ == "__main__":
    main()
