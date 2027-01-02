import argparse
import re
from pathlib import Path

TEMPLATES_FOLDER = Path(__file__).with_name("templates")
STUDY_FOLDERS = ("Concepts", "MOC", "_templates")
SUMMARY_FOLDER = "Summaries"
CHAPTER_NOTE = re.compile(r"^\d+ (?:Cap|Chapter) (\d+)")
SUMMARY_TEMPLATE = "Summary.md"


class StudyScaffold:
    def __init__(self, vault, book, book_tag, templates_folder=TEMPLATES_FOLDER):
        self._vault = vault
        self._book = book
        self._book_tag = book_tag
        self._templates = templates_folder
        self._study = vault / "Study"

    def create(self):
        created = []
        for name in STUDY_FOLDERS:
            (self._study / name).mkdir(parents=True, exist_ok=True)
        summaries = self._study / SUMMARY_FOLDER
        summaries.mkdir(exist_ok=True)
        for template in sorted(self._templates.iterdir()):
            created += self._write(self._study / "_templates" / template.name, template.read_text(encoding="utf8"))
        chapters = self._chapters()
        created += self._write(self._study / "MOC" / f"MOC - {self._book}.md", self._hub(chapters))
        summary = (self._templates / SUMMARY_TEMPLATE).read_text(encoding="utf8")
        for number, note in chapters:
            text = summary.replace("{{tag}}", self._book_tag).replace("{{chapter}}", f"Chapter {number}").replace("{{note}}", note)
            filename = f"Summary - Chapter {number}.md"
            # A second note with the same name would make [[Summary - Chapter NN]] ambiguous.
            if not (summaries / filename).exists():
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
            "type: moc",
            f"tags: [moc, book/{self._book_tag}]",
            "---",
            f"# MOC - {self._book}",
            "",
            "General map of the book. Link the topic maps, the chapters, and your summaries here.",
            "",
            "## Chapters",
            "",
        ]
        lines += [f"- [[{note}]] · [[Summary - Chapter {number}]]" for number, note in chapters]
        lines += ["", "## Topic maps", "", "- ", ""]
        return "\n".join(lines)

    def _write(self, path, text):
        if path.exists():
            return []
        path.write_text(text, encoding="utf8")
        return [path]


def build_parser():
    parser = argparse.ArgumentParser(description="Create the study structure (Study/) for a book vault")
    parser.add_argument("bobeda", type=Path)
    parser.add_argument("--libro", default="Spring Start Here")
    parser.add_argument("--etiqueta", default="spring-start-here")
    return parser


def main(argv=None):
    options = build_parser().parse_args(argv)
    created = StudyScaffold(options.bobeda, options.libro, options.etiqueta).create()
    print(f"Files created: {len(created)} (existing files are left unchanged)")


if __name__ == "__main__":
    main()
