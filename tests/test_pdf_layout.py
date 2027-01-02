import unittest

import pymupdf

from pdf_code import language_of, layout_code
from pdf_graphics import FIGURE_CAPTION, find_captions, find_figures, find_tables
from pdf_contents import contents_markdown
from pdf_index import IndexReader
from pdf_inline import ParagraphText, Vocabulary
from pdf_lines import HEADING_COLOR, NOTE_COLOR, WHITE, classify, merge_baselines
from pdf_markdown import MarkdownWriter, continues
from pdf_page import Element, page_margin
from tests.synthetic_pdf import BODY, BOOK, DEMI, FakePage, code_line, line, span, text_line


class ClassifyTests(unittest.TestCase):
    def setUp(self):
        from pdf_style import DEFAULT_STYLE, use_style
        use_style(DEFAULT_STYLE)

    def test_kinds_by_font_and_colour(self):
        cases = {
            "code": code_line("int x = 1;"),
            "listing_title": text_line("Listing 1.1 A greeter", DEMI, 9.0, WHITE),
            "table_header": text_line("Name", DEMI, 8.0, WHITE),
            "annotation": text_line("Returns hi", "Humanist521BT-BoldConden", 9.0, NOTE_COLOR),
            "heading2": text_line("Settings", "FranklinGothic-DemiItal", 12.5, HEADING_COLOR),
            "heading3": text_line("Ports", "FranklinGothic-DemiItal", 10.5, HEADING_COLOR),
            "caption": text_line("greet()", "Courier-Bold", 8.0, NOTE_COLOR),
            "sidebar": text_line("An aside.", BOOK, 9.5),
            "body": text_line("Plain prose."),
        }
        for kind, example in cases.items():
            with self.subTest(kind):
                self.assertEqual(classify(example), kind)

    def test_a_heading_uses_the_colour_learned_from_the_book(self):
        from dataclasses import replace
        from pdf_style import DEFAULT_STYLE, use_style

        use_style(replace(DEFAULT_STYLE, heading_color=0x456883))
        heading = text_line("Settings", "FranklinGothic-DemiItal", 12.5, 0x456883)

        self.assertEqual(classify(heading), "heading2")
        self.assertNotEqual(classify(text_line("Settings", "FranklinGothic-DemiItal", 12.5, HEADING_COLOR)), "heading2")

    def test_a_small_capitals_label_followed_by_prose_is_a_note(self):
        note = line(
            span("RUNNING A SERVER ", DEMI, 8.0, HEADING_COLOR, 93.2, 90),
            span("You need one running.", x=185),
        )

        self.assertEqual(classify(note), "note")

    def test_pieces_on_one_baseline_become_one_line(self):
        rows = merge_baselines([text_line("world", x=140), text_line("hello ", x=93.2)])

        self.assertEqual([row.text for row in rows], ["hello world"])


class ParagraphTests(unittest.TestCase):
    def setUp(self):
        self.text = ParagraphText(Vocabulary(["the configuration and configuration of a well-known thing"]))

    def test_a_word_split_at_the_end_of_a_line_is_joined(self):
        self.assertEqual(self.text.markdown([text_line("the configu-"), text_line("ration")]), "the configuration")

    def test_a_unicode_line_end_hyphen_is_joined(self):
        text = ParagraphText(Vocabulary(["history", "the history of databases"]))
        self.assertEqual(text.markdown([text_line("the his\u2010"), text_line("tory")]), "the history")

    def test_a_word_split_without_a_hyphen_is_rejoined(self):
        text = ParagraphText(Vocabulary(["both cus", "tomer records", "customer records", "the customer"]))
        self.assertEqual(text.markdown([text_line("both cus"), text_line("tomer records")]), "both customer records")

    def test_a_compound_keeps_its_hyphen(self):
        cases = {
            ("a well-", "known fact"): "a well-known fact",
            ("an easy-to-", "read page"): "an easy-to-read page",
            ("a chicken-", "and-egg case"): "a chicken-and-egg case",
            ("stay logged-", "in all day"): "stay logged-in all day",
        }
        for (first, second), expected in cases.items():
            with self.subTest(expected):
                self.assertEqual(self.text.markdown([text_line(first), text_line(second)]), expected)

    def test_a_rare_compound_keeps_its_hyphen_and_a_split_word_does_not(self):
        vocabulary = Vocabulary([
            "the human readable form",
            "least human-",
            "readable of all",
            "the boot class",
            "that boot-",
            "straps the project",
        ])
        text = ParagraphText(vocabulary)

        self.assertEqual(text.markdown([text_line("least human-"), text_line("readable of all")]), "least human-readable of all")
        self.assertEqual(text.markdown([text_line("that boot-"), text_line("straps the project")]), "that bootstraps the project")

    def test_a_url_wrapped_onto_the_next_line_keeps_no_extra_space(self):
        text = ParagraphText(Vocabulary())
        first = text_line("see http:/ /localhost:9000/authorize?client_id=demo&")
        second = text_line("redirect_uri=http://localhost/cb")

        self.assertEqual(
            text.markdown([first, second]),
            "see http://localhost:9000/authorize?client_id=demo&redirect_uri=http://localhost/cb",
        )

    def test_a_space_before_a_dot_inside_a_url_is_removed(self):
        text = ParagraphText(Vocabulary())

        self.assertEqual(
            text.markdown([text_line("Visit https://projectlombok .org/ today.")]),
            "Visit https://projectlombok.org/ today.",
        )

    def test_a_dotted_code_name_wrapped_before_a_dot_has_no_space(self):
        first = line(span("set "), span("spring", "Courier", 9.0, x=115))
        second = line(span(".port", "Courier", 9.0), span(" first", x=125))

        self.assertEqual(self.text.markdown([first, second]), "set `spring.port` first")

    def test_small_capitals_are_written_in_lower_case(self):
        label = line(span("S", DEMI, 9.5, x=93.2, width=5), span("ETUP", DEMI, 7.6, x=98.2, width=20))

        self.assertEqual(self.text.plain([label]), "Setup")


class CodeTests(unittest.TestCase):
    def test_indentation_blank_lines_and_wrapped_lines_follow_the_page(self):
        rows = layout_code([
            (code_line("class A {", y=100), 93.2),
            (code_line("int a = 1 +", x=102.8, y=110), 93.2),
            (code_line("\u27a5 2;", x=112.4, y=120), 93.2),
            (code_line("}", y=140), 93.2),
        ])

        self.assertEqual(rows, ["class A {", "  int a = 1 + 2;", "", "}"])

    def test_language(self):
        cases = {
            "yaml": ["server:", "  port: 8080"],
            "bash": ["$ mvn package"],
            "html": ['<p th:text="${name}">x</p>'],
            "xml": ["<dependency>", "  <groupId>a</groupId>", "</dependency>"],
            "java": ["public class A {", "}"],
            "sql": ["mysql< SELECT name", "    -> FROM corporation"],
        }
        for language, rows in cases.items():
            with self.subTest(language):
                self.assertEqual(language_of(rows), language)
        self.assertEqual(language_of(["mysql -u root -p;"]), "bash")


class GraphicsTests(unittest.TestCase):
    def test_caption_parts_of_different_height_on_one_row_are_all_kept(self):
        taller = line(span("Merging ", DEMI, 8.0, NOTE_COLOR, 330), y=150)
        taller = type(taller)(taller.x0, taller.x1, taller.y0 - 2, taller.y1, taller.baseline, taller.spans)
        lines = [text_line("Figure 2.1", DEMI, 8.0, NOTE_COLOR, 280, 150), taller]

        (caption,) = find_captions(lines, FIGURE_CAPTION)

        self.assertEqual([item.text for item in caption.lines], ["Figure 2.1", "Merging "])

    def test_a_caption_beside_its_figure_takes_the_whole_drawing(self):
        caption = text_line("Figure 2.1 A box", DEMI, 8.0, NOTE_COLOR, 233, 153)
        page = FakePage(drawings=[(128, 131, 186, 166), (94, 149, 124, 150)])

        (figure,) = find_figures(page, [caption], margin=93.2)

        self.assertTrue(figure.region.contains(pymupdf.Rect(94, 131, 186, 166)))

    def test_stacked_tables_end_at_their_own_rule_and_a_header_needs_no_colour(self):
        lines = [
            text_line("Table 2.1 Colours", DEMI, 8.0, NOTE_COLOR, 102, 59),
            text_line("Name", BOOK, 8.0, 0, 108, 80),
            text_line("Table 2.2 Shapes", DEMI, 8.0, NOTE_COLOR, 102, 200),
            text_line("Name", BOOK, 8.0, 0, 108, 222),
        ]
        page = FakePage(drawings=[
            (102, 68, 474, 68.5), (102, 156, 474, 156.2), (248, 68, 248.2, 156),
            (102, 208, 474, 208.5), (102, 300, 474, 300.2), (248, 208, 248.2, 300),
        ])

        first, second = find_tables(page, lines)

        self.assertAlmostEqual(first.region.y1, 156.2, places=1)
        self.assertAlmostEqual(second.region.y1, 300.2, places=1)
        self.assertEqual(first.column_edges, (102.0, 248.0))


class JoinAndWriteTests(unittest.TestCase):
    def paragraph(self, text, x=93.2, **fields):
        element = Element("para", 1, continuation_x=x, **fields)
        element.add(text_line(text, x=x), 93.2, 1)
        return element

    def test_a_paragraph_goes_on_over_the_page_only_in_the_same_column(self):
        unfinished = self.paragraph("the rest of it is on")

        self.assertTrue(continues(unfinished, self.paragraph("the next page.")))
        self.assertFalse(continues(self.paragraph("a list item", x=120, bullet=0), self.paragraph("New text.")))
        self.assertFalse(continues(self.paragraph("It ends here."), self.paragraph("New text.")))

    def test_a_note_keeps_its_label_apart_from_its_text(self):
        element = Element("para", 1, extra="note")
        element.add(line(span("NOTE ", DEMI, 8.0, HEADING_COLOR, 93.2, 25), span("Mind the port.", x=120)), 93.2, 1)

        self.assertEqual(
            MarkdownWriter(Vocabulary()).block(element),
            ['<span style="color:#476B85;font-family:\'FranklinGothic-Demi\';font-size:0.8em">NOTE</span> Mind the port.'],
        )

    def test_a_listing_title_keeps_the_blue_bar(self):
        element = Element("listing", 1)
        element.add(text_line("Listing 1.1 A greeter", DEMI, 9.0, WHITE), 93.2, 1)

        self.assertEqual(
            MarkdownWriter(Vocabulary()).block(element),
            ['<div class="sia-listing">Listing 1.1 A greeter</div>'],
        )

    def test_a_sidebar_is_a_shaded_callout(self):
        title = Element("sidebar_title", 1, style="sidebar")
        title.add(text_line("Why a greeter?", DEMI, 10.5, HEADING_COLOR), 93.2, 1)
        body = Element("para", 1, style="sidebar")
        body.add(text_line("It says hello.", BOOK, 9.5), 93.2, 1)

        written = MarkdownWriter(Vocabulary()).write([title, body])

        self.assertEqual(written[0], "> [!sia-sidebar] Why a greeter?")
        self.assertIn("> It says hello.", written)


class ContentsTests(unittest.TestCase):
    def test_a_chapter_number_keeps_its_gold_and_its_size(self):
        page = FakePage(lines=[
            text_line("1", "NewBaskerville-Italic", 36.0, 0xCCA659, x=110, y=80),
            text_line("First steps", "NewBaskerville-BoldItalic", 13.0, HEADING_COLOR, x=140, y=62),
            text_line("3", "NewBaskerville-BoldItalic", 13.0, HEADING_COLOR, x=290, y=62),
            text_line("1.1 What is a greeter?", "NewBaskerville-Roman", 11.0, x=148, y=82),
        ])

        written = contents_markdown(page)

        self.assertIn("color:#CCA659", written[0])
        self.assertIn("font-size:3.6em", written[0])
        self.assertIn(">1</span>", written[0])
        self.assertIn("color:#476B85", written[0])
        self.assertIn("First steps", written[0])
        self.assertIn(">3</span>", written[0])
        self.assertNotIn("1.1", written[0])
        self.assertIn("1.1 What is a greeter?", written[2])

    def test_words_beside_a_small_bullet_keep_a_readable_size(self):
        page = FakePage(lines=[
            line(
                span("■", "ZapfDingbats", 4.0, 0xCCA659, x=180, width=6),
                span("Defining the view", BODY, 10.0, 0xCCA659, x=188),
                y=80,
            ),
        ])

        written = contents_markdown(page)[0]

        self.assertIn("Defining the view", written)
        self.assertNotIn("■Defining", written)
        self.assertRegex(written, r"Defining the view</span>")
        self.assertNotRegex(written, r"font-size:0\.\d+em\">■?Defining")


class IndexTests(unittest.TestCase):
    def test_a_repeated_column_heading_is_dropped_and_pages_are_linked(self):
        left = 93.2 - 36
        page = FakePage(lines=[
            text_line("ports (continued)", BODY, 9.0, x=left, y=60),
            text_line("choosing 7", BODY, 9.0, x=left + 18, y=72),
        ])
        reader = IndexReader(ParagraphText(Vocabulary()), {7: "02 Cap 01 - A"})

        self.assertEqual(reader.read([(page, 93.2)]), ["    - choosing [[02 Cap 01 - A#Página 7|7]]"])


class LanguageTests(unittest.TestCase):
    def test_english_and_spanish_are_told_apart(self):
        from book_language import detect_language, restore_ligatures

        self.assertEqual(detect_language(["The bean is created in the context."]), "en")
        self.assertEqual(detect_language(["El bean se crea en el contexto de la aplicación."]), "es")
        self.assertEqual(restore_ligatures("Th is confi guration", {"this", "configuration"}), "This configuration")

    def test_page_margin_follows_the_body_lines_of_that_page(self):
        from pdf_style import DEFAULT_STYLE, use_style

        use_style(DEFAULT_STYLE)
        lines = [
            text_line("Continued prose.", x=93.1, y=80),
            text_line("Indented start.", x=105.1, y=96),
        ]

        self.assertEqual(page_margin(1, lines), 93.1)

    def test_a_heading_keeps_the_colour_font_and_size_of_its_line(self):
        from pdf_style import DEFAULT_STYLE

        element = Element("heading", 1, level=2)
        element.add(text_line("Settings", "FranklinGothic-DemiItal", 12.5, HEADING_COLOR), 93.2, 1)

        written = MarkdownWriter(Vocabulary(), style=DEFAULT_STYLE).block(element)

        self.assertIn("color:#476B85", written[0])
        self.assertIn("FranklinGothic-DemiItal", written[0])
        self.assertIn("font-size:1.25em", written[0])

    def test_generic_prose_is_not_promoted_to_a_heading_or_a_listing(self):
        from dataclasses import replace
        from pdf_style import DEFAULT_STYLE, use_style

        use_style(replace(
            DEFAULT_STYLE, manning=False, body_font="MinionPro-Regular", body_size=10.5,
            heading_font="MinionPro-Regular", heading_size=10.5, heading_color=0x990000,
            caption_color=0x000000,
        ))

        self.assertEqual(classify(text_line("parent hierarchy.", "MinionPro-It", 10.5)), "body")
        self.assertEqual(classify(text_line("Introduction to Databases", "MyriadPro-SemiboldCond", 18.9)), "heading2")
        self.assertEqual(classify(text_line("product records on the right", "UbuntuMono-Regular", 10.0)), "body")
        self.assertEqual(classify(text_line("CREATE TABLE corporation", "UbuntuMono-Regular", 8.5)), "code")
        self.assertEqual(classify(text_line("public interface Publisher<T> {", "mplus1mn-regular", 11.0)), "code")
        self.assertEqual(
            classify(text_line("Figure 1-2 shows how the accounts look in this system.", "MinionPro-Regular", 10.5, 0x990000)),
            "body",
        )
        self.assertEqual(classify(text_line("Figure 1-2. Network view of account data", "MinionPro-It", 10.5)), "caption")

    def test_a_numbered_step_stays_a_numbered_line(self):
        element = Element("para", 1)
        element.add(text_line("1. Find the customer record."), 93.2, 1)

        self.assertEqual(MarkdownWriter(Vocabulary()).block(element), ["1. Find the customer record."])


if __name__ == "__main__":
    unittest.main()
