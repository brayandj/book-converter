import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import crear_estructura as scaffold
import diagnostico_grafo as graph


def write(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf8")


class DiagnosisTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.vault = Path(self.directory.name)
        study = self.vault / "Study"
        write(study / "Concepts" / "@RequestParam.md", "Ver [[@PathVariable]] y [[09 Cap 08#Página 186]].")
        write(study / "Concepts" / "@PathVariable.md", "Sin enlaces.")
        write(study / "Concepts" / "Huérfana.md", "Apunta a [[@RequestParam]].")
        write(study / "MOC" / "MOC - Web.md", "[[@RequestParam]] y [[@PathVariable]]")
        write(study / "Highlights" / "09 Cap 08.md", "[[Huérfana]] [[@RequestParam]]")
        write(self.vault / "09 Cap 08.md", "Texto del capítulo")
        highlights = [
            {"id": "1", "page": 186, "text": "@Autowired inyecta"},
            {"id": "2", "page": 190, "text": "usa @Autowired y @RequestParam"},
            {"id": "3", "page": 191, "text": "el DispatcherServlet recibe"},
            {"id": "4", "page": 0, "text": "@RequestParam obligatorio"},
        ]
        write(study / "Highlights.json", json.dumps({"version": 1, "highlights": highlights}))
        excluded = [study / name for name in graph.GENERATED_FOLDERS]
        self.diagnosis = graph.GraphAnalyzer().analyze(self.vault, study / "Concepts", study / "MOC", study / "Highlights.json", 2, excluded)

    def test_orphans_ignore_links_from_generated_reports(self):
        self.assertEqual(self.diagnosis.orphans, ["Huérfana"])

    def test_dead_ends_and_concepts_outside_any_moc(self):
        self.assertEqual(self.diagnosis.dead_ends, ["@PathVariable"])
        self.assertEqual(self.diagnosis.outside_mocs, ["Huérfana"])

    def test_thin_moc_is_reported_with_its_concept_count(self):
        self.assertEqual(self.diagnosis.thin_mocs, [("MOC - Web", 2)])

    def test_gaps_are_highlighted_terms_without_a_concept_note(self):
        self.assertEqual(self.diagnosis.gaps, [("@Autowired", 2, [186, 190])])

    def test_report_lists_every_section_and_a_gap_table(self):
        text = graph.DiagnosisReport().render(self.diagnosis)
        self.assertIn("- [[Huérfana]]", text)
        self.assertIn("| `@Autowired` | 2 | 186, 190 |", text)
        self.assertIn("Conceptos: 3 | MOC: 1", text)

    def test_main_writes_the_report_into_the_study_folder(self):
        graph.main([str(self.vault)])
        self.assertTrue((self.vault / "Study" / "Diagnosis.md").exists())

    def run_main_twice(self, *options):
        report = self.vault / "Study" / "Diagnosis.md"
        texts = []
        for _ in range(2):
            graph.main([str(self.vault), *options])
            texts.append(report.read_text(encoding="utf8"))
        return texts

    def test_a_second_run_ignores_the_report_of_the_first(self):
        first, second = self.run_main_twice()
        self.assertIn("(huérfanos)\n\n- [[Huérfana]]", first)
        self.assertEqual(second, first)

    def test_the_report_is_skipped_when_the_study_folder_is_relative(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.vault)
        first, second = self.run_main_twice("--estudio", "Study")
        self.assertIn("(huérfanos)\n\n- [[Huérfana]]", first)
        self.assertEqual(second, first)

    def test_a_note_named_like_the_report_elsewhere_still_counts(self):
        write(self.vault / "Archivo" / "Diagnosis.md", "[[Huérfana]]")
        _, second = self.run_main_twice()
        self.assertIn("(huérfanos)\n\nNinguno.", second)

    def test_missing_folders_and_highlights_give_an_empty_diagnosis(self):
        with tempfile.TemporaryDirectory() as folder:
            empty = Path(folder)
            result = graph.GraphAnalyzer().analyze(empty, empty / "C", empty / "M", empty / "x.json", 2, [])
            self.assertEqual((result.concepts, result.gaps), ([], []))


class ScaffoldTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.vault = Path(self.directory.name)
        for name in ("00 Home", "02 Chapter 01 - Intro", "09 Chapter 08 - Web apps", "17 Appendix"):
            write(self.vault / f"{name}.md", "x")

    def test_creates_folders_templates_hub_and_one_summary_per_chapter(self):
        created = scaffold.StudyScaffold(self.vault, "Spring Start Here", "spring-start-here").create()
        study = self.vault / "Study"
        self.assertTrue(all((study / name).is_dir() for name in scaffold.STUDY_FOLDERS))
        self.assertTrue((study / "_templates" / "Concept.md").exists())
        hub = (study / "MOC" / "MOC - Spring Start Here.md").read_text(encoding="utf8")
        self.assertIn("- [[09 Chapter 08 - Web apps]] · [[Summary - Chapter 08]]", hub)
        self.assertNotIn("Appendix", hub)
        summary = (study / "Summaries" / "Summary - Chapter 08.md").read_text(encoding="utf8")
        self.assertIn('source: "[[09 Chapter 08 - Web apps]]"', summary)
        self.assertIn("tags: [summary, book/spring-start-here]", summary)
        self.assertNotIn("{{", summary)
        self.assertGreater(len(created), 6)

    def test_never_overwrites_existing_files(self):
        tool = scaffold.StudyScaffold(self.vault, "Book", "book")
        tool.create()
        target = self.vault / "Study" / "Summaries" / "Summary - Chapter 01.md"
        target.write_text("my summary", encoding="utf8")
        self.assertEqual(tool.create(), [])
        self.assertEqual(target.read_text(encoding="utf8"), "my summary")

    def test_a_new_vault_gets_the_summaries_folder(self):
        scaffold.StudyScaffold(self.vault, "Book", "book").create()
        summaries = self.vault / "Study" / "Summaries"
        self.assertEqual(sorted(note.stem[-2:] for note in summaries.glob("*.md")), ["01", "08"])

    def test_keeps_an_existing_summary(self):
        summaries = self.vault / "Study" / "Summaries"
        summaries.mkdir(parents=True)
        write(summaries / "Summary - Chapter 01.md", "my summary")
        scaffold.StudyScaffold(self.vault, "Book", "book").create()
        self.assertEqual((summaries / "Summary - Chapter 01.md").read_text(encoding="utf8"), "my summary")
        self.assertTrue((summaries / "Summary - Chapter 08.md").exists())

    def test_works_for_another_book_without_code_changes(self):
        other = self.vault / "other"
        write(other / "03 Chapter 02 - Wiring.md", "x")
        scaffold.main([str(other), "--libro", "Spring in Action", "--etiqueta", "spring-in-action"])
        self.assertTrue((other / "Study" / "MOC" / "MOC - Spring in Action.md").exists())
        self.assertTrue((other / "Study" / "Summaries" / "Summary - Chapter 02.md").exists())


if __name__ == "__main__":
    unittest.main()
