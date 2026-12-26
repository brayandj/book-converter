import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from extraer_subrayados import (
    HighlightExtractor,
    HighlightJson,
    HighlightReport,
    NoteReportWriter,
    ParagraphReader,
    anchor_kindle,
    build_parser,
    collect,
    find_passage,
    main,
    resolve_outputs,
)

NOTE = [
    "[[00 Inicio|Inicio]]",
    "",
    "### <span style=\"color:#456882\">Using path variables</span>",
    "",
    "###### Página 186",
    "",
    "A request parameter is ==mandatory by default==. If the client omits it, the server answers 400.",
    "",
    "```java",
    "int a = 1; // ==no es un subrayado==",
    "```",
    "",
    "###### Página 187",
    "",
    "Both ==@RequestParam== and ==@PathVariable== read values from the request.",
    "",
    "Una igualdad a == b no es subrayado.",
]


class ExtractorTests(unittest.TestCase):
    def setUp(self):
        self.highlights = HighlightExtractor().extract(NOTE, "09 Cap 08")

    def test_finds_every_highlight_in_order_and_ignores_code(self):
        self.assertEqual([h.text for h in self.highlights], ["mandatory by default", "@RequestParam", "@PathVariable"])

    def test_keeps_page_and_section_without_markup(self):
        first, second, third = self.highlights
        self.assertEqual((first.page, first.section), (186, "Using path variables"))
        self.assertEqual((second.page, third.page), (187, 187))

    def test_context_is_the_paragraph_without_highlight_marks(self):
        self.assertEqual(self.highlights[0].context, "A request parameter is mandatory by default. If the client omits it, the server answers 400.")

    def test_context_keeps_equality_operators_that_are_not_highlights(self):
        text = ["Se usa ==@Bean== cuando a == b es verdadero."]
        self.assertEqual(HighlightExtractor().extract(text)[0].context, "Se usa @Bean cuando a == b es verdadero.")

    def test_report_lists_page_text_and_context(self):
        report = HighlightReport().render({"09 Cap 08": self.highlights})
        self.assertIn("Total: 3 highlights in 1 notes", report)
        self.assertIn("- **p. 186** — mandatory by default", report)
        self.assertIn("  - Context: A request parameter is mandatory by default.", report)
        self.assertIn("### Using path variables", report)
        self.assertNotIn("[[", report)

    def test_report_can_link_back_to_the_printed_page(self):
        report = HighlightReport().render({"09 Cap 08": self.highlights}, links=True)
        self.assertIn("- **p. 186** — mandatory by default · [[09 Cap 08#Página 186]]", report)

    def test_collect_skips_notes_without_highlights_and_the_output_file(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = Path(folder)
            (vault / "09 Cap 08.md").write_text("\n".join(NOTE), encoding="utf8")
            (vault / "10 Cap 09.md").write_text("sin subrayados", encoding="utf8")
            (vault / "Subrayados.md").write_text("==ignorado==", encoding="utf8")
            result = collect(vault, "Subrayados.md")
            self.assertEqual(list(result), ["09 Cap 08"])


class ParagraphTests(unittest.TestCase):
    def test_wrapped_lines_form_one_paragraph_and_highlight_can_span_lines(self):
        lines = ["###### Página 12", "", "Spring creates ==a bean", "for each declaration== in the context", "and keeps it.", "", "Next paragraph."]
        highlights = HighlightExtractor().extract(lines, "n")
        self.assertEqual(highlights[0].text, "a bean for each declaration")
        self.assertEqual(highlights[0].context, "Spring creates a bean for each declaration in the context and keeps it.")
        self.assertEqual((highlights[0].page, highlights[0].line), (12, 3))

    def test_list_items_are_separate_paragraphs(self):
        lines = ["- primero ==uno==", "- segundo ==dos==", "texto suelto"]
        paragraphs = ParagraphReader().read(lines)
        self.assertEqual([p.text for p in paragraphs], ["- primero ==uno==", "- segundo ==dos== texto suelto"])

    def test_page_heading_closes_the_previous_paragraph_with_the_previous_page(self):
        lines = ["###### Página 1", "Texto con ==uno==", "###### Página 2", "Texto con ==dos=="]
        pages = [h.page for h in HighlightExtractor().extract(lines)]
        self.assertEqual(pages, [1, 2])


class IdentifierTests(unittest.TestCase):
    def test_ids_are_stable_and_distinguish_notes_and_repeated_text(self):
        lines = ["==mismo texto== y otra vez ==mismo texto=="]
        first = HighlightExtractor().extract(lines, "A")
        again = HighlightExtractor().extract(lines, "A")
        other = HighlightExtractor().extract(lines, "B")
        self.assertEqual([h.id for h in first], [h.id for h in again])
        self.assertNotEqual(first[0].id, first[1].id)
        self.assertNotEqual(first[0].id, other[0].id)
        self.assertEqual(len(first[0].id), 12)

    def test_ids_ignore_case_and_spacing_changes(self):
        a = HighlightExtractor().extract(["==Hola  Mundo=="], "N")[0].id
        b = HighlightExtractor().extract(["==hola mundo=="], "N")[0].id
        self.assertEqual(a, b)


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.by_note = {"09 Cap 08": HighlightExtractor().extract(NOTE, "09 Cap 08")}

    def test_json_contains_versioned_records_with_links(self):
        data = json.loads(HighlightJson().render(self.by_note))
        self.assertEqual(data["version"], 1)
        first = data["highlights"][0]
        self.assertEqual((first["note"], first["page"], first["link"]), ("09 Cap 08", 186, "[[09 Cap 08#Página 186]]"))
        self.assertTrue(first["id"])

    def test_per_note_files_have_frontmatter_and_links(self):
        with tempfile.TemporaryDirectory() as folder:
            NoteReportWriter(Path(folder), "spring-start-here").write(self.by_note)
            content = (Path(folder) / "09 Cap 08.md").read_text(encoding="utf8")
            self.assertTrue(content.startswith("---\ntags: [subrayados, libro/spring-start-here]\n"))
            self.assertIn('fuente: "[[09 Cap 08]]"', content)
            self.assertIn("subrayados: 3", content)
            self.assertIn("[[09 Cap 08#Página 187]]", content)


class PassageAnchorTests(unittest.TestCase):
    def test_a_later_paragraph_is_not_anchored_on_the_line_before_it(self):
        lines = [
            "The steps we need to follow in the process are as follows:",
            "",
            "Using the @Component annotation, mark the classes for which you want Spring to add an instance.",
            "",
            "Using @ComponentScan annotation over the configuration class, instruct Spring where to look.",
        ]
        self.assertEqual(
            find_passage(lines, "Using the @Component annotation, mark the classes for which you want Spring to add an instance."),
            2,
        )

    def test_kindle_punctuation_can_match_the_converted_list_item(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = Path(folder)
            note = vault / "06 Cap 05.md"
            note.write_text(
                "  - With prototype, Spring considers only the object type. Each type has a unique name.\n",
                encoding="utf8",
            )
            highlights = [{
                "id": "abc123def456",
                "note": "06 Cap 05",
                "text": "–With prototype, Spring considers only the object type. Each type has a unique name.",
            }]
            anchor_kindle(vault, highlights)
            self.assertEqual(highlights[0]["block"], "abc123def456")
            self.assertIn("^abc123def456", note.read_text(encoding="utf8"))


class CollectionTests(unittest.TestCase):
    def test_recursive_collection_skips_hidden_and_excluded_folders(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = Path(folder)
            (vault / "Libros").mkdir()
            (vault / "Estudio").mkdir()
            (vault / ".obsidian").mkdir()
            (vault / "Libros" / "Cap 01.md").write_text("==a==", encoding="utf8")
            (vault / "Estudio" / "Salida.md").write_text("==b==", encoding="utf8")
            (vault / ".obsidian" / "x.md").write_text("==c==", encoding="utf8")
            self.assertEqual(collect(vault, "", recursive=False), {})
            self.assertEqual(list(collect(vault, "", recursive=True, excluded=[vault / "Estudio"])), ["Cap 01"])

    def test_same_note_name_in_two_folders_keeps_both_sets(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = Path(folder)
            for name in ("A", "B"):
                (vault / name).mkdir()
                (vault / name / "Cap 01.md").write_text(f"==de {name}==", encoding="utf8")
            self.assertEqual(len(collect(vault, "", recursive=True)["Cap 01"]), 2)


class CliTests(unittest.TestCase):
    def test_default_behaviour_still_writes_the_single_report(self):
        options = build_parser().parse_args(["bóveda"])
        self.assertEqual(resolve_outputs(options), (Path("Subrayados.md"), None, None))

    def test_estudio_writes_json_and_per_note_folder_without_the_single_report(self):
        options = build_parser().parse_args(["bóveda", "--estudio", "Estudio"])
        report, json_path, notes_folder = resolve_outputs(options)
        self.assertEqual((report, json_path, notes_folder), (None, Path("Estudio/Subrayados.json"), Path("Estudio/Subrayados")))

    def test_main_end_to_end(self):
        with tempfile.TemporaryDirectory() as folder:
            vault = Path(folder)
            (vault / "09 Cap 08.md").write_text("\n".join(NOTE), encoding="utf8")
            main([str(vault), "--estudio", str(vault / "Estudio"), "--etiqueta", "spring-start-here"])
            data = json.loads((vault / "Estudio" / "Subrayados.json").read_text(encoding="utf8"))
            self.assertEqual(len(data["highlights"]), 3)
            self.assertTrue(data["highlights"][0]["block"])
            self.assertIn("#^", data["highlights"][0]["link"])
            self.assertIn("^" + data["highlights"][0]["block"], (vault / "09 Cap 08.md").read_text(encoding="utf8"))
            self.assertTrue((vault / "Estudio" / "Subrayados" / "09 Cap 08.md").exists())
            self.assertFalse((vault / "Subrayados.md").exists())


if __name__ == "__main__":
    unittest.main()
