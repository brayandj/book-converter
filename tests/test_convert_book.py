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

    def test_other_arguments_are_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            convert_book.main(["book.epub", "out"])


if __name__ == "__main__":
    unittest.main()
