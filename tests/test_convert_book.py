import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import convert_book
from chapter_splitter import HomeNoteBuilder, Note
from tests.synthetic_pdf import write_book


class HomeNoteTests(unittest.TestCase):
    def test_title_and_author_come_from_the_caller(self):
        lines = HomeNoteBuilder("Imaginary Book", "Nobody Real").build([Note("02 Cap 01 - A", "Capítulo 1. A", [])])

        self.assertEqual(lines[:4], ["# Imaginary Book", "", "Nobody Real", ""])
        self.assertIn("- [[02 Cap 01 - A|Capítulo 1. A]]", lines)

    def test_a_book_without_author_has_no_empty_byline(self):
        self.assertEqual(HomeNoteBuilder("Imaginary Book").build([])[:3], ["# Imaginary Book", "", "## Capítulos"])

    def test_options_win_over_the_pdf_metadata_and_the_file_name_is_the_last_resort(self):
        metadata = {"title": "From metadata", "author": "Someone"}

        chosen = convert_book.build_home(metadata, Path("file.pdf"), "Chosen", "Other").build([])
        derived = convert_book.build_home(metadata, Path("file.pdf")).build([])
        bare = convert_book.build_home({}, Path("file.pdf")).build([])

        self.assertEqual(chosen[:3], ["# Chosen", "", "Other"])
        self.assertEqual(derived[:3], ["# From metadata", "", "Someone"])
        self.assertEqual(bare[0], "# file")


class CommandLineTests(unittest.TestCase):
    def test_word_and_pdf_take_the_word_route(self):
        with mock.patch.object(convert_book, "convert") as word_route:
            convert_book.main(["book.docx", "book.pdf", "out"])

        word_route.assert_called_once_with(
            Path("book.docx"), Path("book.pdf"), Path("out"), title=None, author=None
        )

    def test_a_single_pdf_takes_the_pdf_route(self):
        with mock.patch.object(convert_book, "convert_from_pdf") as pdf_route:
            convert_book.main(["book.pdf", "out", "--title", "T", "--author", "A"])

        pdf_route.assert_called_once_with(Path("book.pdf"), Path("out"), title="T", author="A")

    def test_other_arguments_are_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            convert_book.main(["book.epub", "out"])


class PdfRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._folder = tempfile.TemporaryDirectory()
        folder = Path(cls._folder.name)
        write_book(folder / "book.pdf")
        with contextlib.redirect_stdout(io.StringIO()):
            convert_book.main([str(folder / "book.pdf"), str(folder / "vault")])
        cls.notes = {path.stem: path.read_text(encoding="utf8") for path in (folder / "vault").glob("*.md")}
        cls.cover_exists = (folder / "vault" / "imagenes" / "figuras" / "portada.png").is_file()

    @classmethod
    def tearDownClass(cls):
        cls._folder.cleanup()

    def test_one_note_per_chapter_plus_front_matter_appendix_and_index(self):
        self.assertEqual(
            sorted(self.notes),
            [
                "00 Home", "01 Cover and contents", "02 Chapter 01 - First steps",
                "03 Appendix", "04 Index",
            ],
        )
        self.assertTrue(self.cover_exists)
        self.assertTrue(self.notes["00 Home"].startswith("# Imaginary Book\n\nNobody Real\n"))

    def test_chapter_keeps_code_indentation_and_printed_page_numbers(self):
        chapter = self.notes["02 Chapter 01 - First steps"]

        self.assertIn("```java\npublic class Greeter {\n  String greet() {\n    return \"hi\";\n  }\n}\n```", chapter)
        self.assertIn("```yaml\nserver:\n  port: 8080\n```", chapter)
        self.assertLess(chapter.index("###### Page 2"), chapter.index("public class Greeter"))
        self.assertLess(chapter.index("###### Page 3"), chapter.index("server:"))
        self.assertIn("Part 1. Basics", chapter)
        self.assertIn("Chapter 1. First steps", chapter)

    def test_front_matter_links_chapters_and_sections(self):
        front = self.notes["01 Cover and contents"]

        self.assertIn("## Chapter links", front)
        self.assertIn("- [[02 Chapter 01 - First steps|1. First steps]]", front)
        self.assertIn("[[02 Chapter 01 - First steps#Page 3|1.1 Settings]]", front)
        self.assertIn("This preface was written for a test.", front)
        self.assertEqual(front.lower().count("this preface was written for a test."), 1)

    def test_index_page_numbers_link_to_their_markers(self):
        index = self.notes["04 Index"]

        self.assertIn(
            "- greeter [[02 Chapter 01 - First steps#Page 2|2]], [[02 Chapter 01 - First steps#Page 3|3]]", index
        )

    def test_chapter_bookmarks_written_as_chapter_number_are_accepted(self):
        import pymupdf
        from pdf_book import read_outline

        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "book.pdf"
            write_book(path)
            document = pymupdf.open(path)
            document.set_toc([
                [1, "preface", 2],
                [1, "Part 1: Basics", 3],
                [2, "Chapter 1: First steps", 3],
                [3, "1.1 Settings", 4],
                [1, "appendix A: Installing", 5],
                [1, "index", 6],
            ])
            outline = read_outline(document)
            document.close()

        self.assertEqual(outline.chapters[0].title, "First steps")
        self.assertEqual(outline.chapters[0].part[1], "Basics")
        self.assertIsNotNone(outline.appendix)
        self.assertIsNotNone(outline.index)

    def test_a_pdf_without_outline_is_reported(self):
        with tempfile.TemporaryDirectory() as name:
            write_book(Path(name) / "book.pdf", with_outline=False)

            with self.assertRaises(ValueError):
                convert_book.main([str(Path(name) / "book.pdf"), str(Path(name) / "vault")])


if __name__ == "__main__":
    unittest.main()
