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
        study = self.vault / "Estudio"
        write(study / "Conceptos" / "@RequestParam.md", "Ver [[@PathVariable]] y [[09 Cap 08#Página 186]].")
        write(study / "Conceptos" / "@PathVariable.md", "Sin enlaces.")
        write(study / "Conceptos" / "Huérfana.md", "Apunta a [[@RequestParam]].")
        write(study / "MOC" / "MOC - Web.md", "[[@RequestParam]] y [[@PathVariable]]")
        write(study / "Subrayados" / "09 Cap 08.md", "[[Huérfana]] [[@RequestParam]]")
        write(self.vault / "09 Cap 08.md", "Texto del capítulo")
        highlights = [
            {"id": "1", "page": 186, "text": "@Autowired inyecta"},
            {"id": "2", "page": 190, "text": "usa @Autowired y @RequestParam"},
            {"id": "3", "page": 191, "text": "el DispatcherServlet recibe"},
            {"id": "4", "page": 0, "text": "@RequestParam obligatorio"},
        ]
        write(study / "Subrayados.json", json.dumps({"version": 1, "highlights": highlights}))
        excluded = [study / name for name in graph.GENERATED_FOLDERS]
        self.diagnosis = graph.GraphAnalyzer().analyze(self.vault, study / "Conceptos", study / "MOC", study / "Subrayados.json", 2, excluded)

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
        self.assertTrue((self.vault / "Estudio" / "Diagnostico.md").exists())

    def run_main_twice(self, *options):
        report = self.vault / "Estudio" / "Diagnostico.md"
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
        first, second = self.run_main_twice("--estudio", "Estudio")
        self.assertIn("(huérfanos)\n\n- [[Huérfana]]", first)
        self.assertEqual(second, first)

    def test_a_note_named_like_the_report_elsewhere_still_counts(self):
        write(self.vault / "Archivo" / "Diagnostico.md", "[[Huérfana]]")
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
        for name in ("00 Inicio", "02 Cap 01 - Intro", "09 Cap 08 - Web apps", "17 Apéndices"):
            write(self.vault / f"{name}.md", "x")

    def test_creates_folders_templates_hub_and_one_summary_per_chapter(self):
        created = scaffold.StudyScaffold(self.vault, "Spring Start Here", "spring-start-here").create()
        study = self.vault / "Estudio"
        self.assertTrue(all((study / name).is_dir() for name in scaffold.STUDY_FOLDERS))
        self.assertTrue((study / "_plantillas" / "Concepto.md").exists())
        hub = (study / "MOC" / "MOC - Spring Start Here.md").read_text(encoding="utf8")
        self.assertIn("- [[09 Cap 08 - Web apps]] · [[Resumen - Cap 08]]", hub)
        self.assertNotIn("Apéndices", hub)
        summary = (study / "Resúmenes" / "Resumen - Cap 08.md").read_text(encoding="utf8")
        self.assertIn('fuente: "[[09 Cap 08 - Web apps]]"', summary)
        self.assertIn("tags: [resumen, libro/spring-start-here]", summary)
        self.assertNotIn("{{", summary)
        self.assertGreater(len(created), 6)

    def test_never_overwrites_existing_files(self):
        tool = scaffold.StudyScaffold(self.vault, "Libro", "libro")
        tool.create()
        target = self.vault / "Estudio" / "Resúmenes" / "Resumen - Cap 01.md"
        target.write_text("mi resumen", encoding="utf8")
        self.assertEqual(tool.create(), [])
        self.assertEqual(target.read_text(encoding="utf8"), "mi resumen")

    def scaffold_over(self, **folders):
        study = self.vault / "Estudio"
        for folder, chapters in folders.items():
            (study / folder).mkdir(parents=True)
            for chapter in chapters:
                write(study / folder / f"Resumen - Cap {chapter}.md", "mi resumen")
        scaffold.StudyScaffold(self.vault, "Libro", "libro").create()
        return {
            path.name: sorted(note.stem[-2:] for note in path.glob("*.md"))
            for path in study.iterdir() if path.name.startswith("Res")
        }

    def test_a_new_vault_gets_the_accented_summaries_folder(self):
        self.assertEqual(self.scaffold_over(), {"Resúmenes": ["01", "08"]})

    def test_uses_an_existing_unaccented_summaries_folder(self):
        self.assertEqual(self.scaffold_over(Resumenes=["01"]), {"Resumenes": ["01", "08"]})
        self.assertEqual((self.vault / "Estudio" / "Resumenes" / "Resumen - Cap 01.md").read_text(encoding="utf8"), "mi resumen")

    def test_keeps_using_an_existing_accented_summaries_folder(self):
        self.assertEqual(self.scaffold_over(**{"Resúmenes": ["01"]}), {"Resúmenes": ["01", "08"]})

    def test_with_both_folders_writes_to_the_unaccented_one_without_repeating_a_name(self):
        folders = self.scaffold_over(**{"Resumenes": [], "Resúmenes": ["01"]})
        self.assertEqual(folders, {"Resumenes": ["08"], "Resúmenes": ["01"]})

    def test_works_for_another_book_without_code_changes(self):
        other = self.vault / "otro"
        write(other / "03 Cap 02 - Wiring.md", "x")
        scaffold.main([str(other), "--libro", "Spring in Action", "--etiqueta", "spring-in-action"])
        self.assertTrue((other / "Estudio" / "MOC" / "MOC - Spring in Action.md").exists())
        self.assertTrue((other / "Estudio" / "Resúmenes" / "Resumen - Cap 02.md").exists())


if __name__ == "__main__":
    unittest.main()
