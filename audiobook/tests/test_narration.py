import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from narration import Boundary, ChapterNarrator, SpeechResult, SrtFormatter, TimingFormatter
from speech_text import Chunk, SpeechTextBuilder, SpokenParagraph


class FakeSpeechClient:
    def __init__(self, results):
        self._results = list(results)

    async def synthesize(self, text):
        return self._results.pop(0)


class FakeDurationMeter:
    def __init__(self, durations):
        self._durations = list(durations)

    def measure(self, audio):
        return self._durations.pop(0)


def chunk_of(*paragraphs):
    return Chunk(tuple(SpokenParagraph(text, line) for text, line in paragraphs))


def spoken(lines):
    return [paragraph.text for paragraph in SpeechTextBuilder().paragraphs(lines)]


class NarratorTests(unittest.TestCase):
    def test_time_of_second_chunk_is_shifted_by_first_chunk_duration(self):
        first = chunk_of(("Hello world. Second sentence.", 4))
        second = chunk_of(("Another chapter part.", 9))
        client = FakeSpeechClient([
            SpeechResult(b"a", (Boundary(0.0, 1.5, "Hello world."), Boundary(1.5, 2.0, "Second sentence."))),
            SpeechResult(b"b", (Boundary(0.0, 2.0, "Another chapter part."),)),
        ])
        narrator = ChapterNarrator(client, FakeDurationMeter([10.0, 7.0]))
        narration = asyncio.run(narrator.narrate([first, second]))
        self.assertEqual(narration.audio, b"ab")
        starts = [round(cue.start, 3) for cue in narration.cues]
        self.assertEqual(starts, [0.0, 1.5, 10.0])
        self.assertEqual([cue.line for cue in narration.cues], [4, 4, 9])

    def test_lines_follow_the_paragraph_each_sentence_belongs_to(self):
        chunk = chunk_of(("First paragraph here.", 2), ("Second paragraph. It has two sentences.", 7))
        client = FakeSpeechClient([SpeechResult(b"x", (
            Boundary(0.0, 1.0, "First paragraph here."),
            Boundary(1.0, 1.0, "Second paragraph."),
            Boundary(2.0, 1.0, "It has two sentences."),
        ))])
        narration = asyncio.run(ChapterNarrator(client, FakeDurationMeter([3.0])).narrate([chunk]))
        self.assertEqual([cue.line for cue in narration.cues], [2, 7, 7])

    def test_missing_boundaries_are_estimated_from_text_length(self):
        chunk = chunk_of(("Short one. A much longer second sentence here.", 3))
        client = FakeSpeechClient([SpeechResult(b"x", ())])
        narration = asyncio.run(ChapterNarrator(client, FakeDurationMeter([10.0])).narrate([chunk]))
        self.assertEqual(len(narration.cues), 2)
        self.assertAlmostEqual(narration.cues[0].start, 0.0)
        self.assertAlmostEqual(narration.cues[-1].end, 10.0, places=3)
        self.assertLess(narration.cues[0].end - narration.cues[0].start, narration.cues[1].end - narration.cues[1].start)

    def test_unmatched_sentence_keeps_previous_line(self):
        chunk = chunk_of(("Alpha beta gamma.", 5))
        client = FakeSpeechClient([SpeechResult(b"x", (Boundary(0.0, 1.0, "Alpha beta gamma."), Boundary(1.0, 1.0, "Totally different words.")))])
        narration = asyncio.run(ChapterNarrator(client, FakeDurationMeter([2.0])).narrate([chunk]))
        self.assertEqual([cue.line for cue in narration.cues], [5, 5])


class FormatterTests(unittest.TestCase):
    def setUp(self):
        client = FakeSpeechClient([SpeechResult(b"x", (Boundary(3661.25, 2.5, "Hi there."),))])
        self.cues = asyncio.run(ChapterNarrator(client, FakeDurationMeter([5.0])).narrate([chunk_of(("Hi there.", 0))])).cues

    def test_srt_uses_comma_milliseconds_and_numbering(self):
        self.assertEqual(SrtFormatter().format(self.cues), "1\n01:01:01,250 --> 01:01:03,750\nHi there.\n")

    def test_timing_file_is_versioned_json(self):
        data = json.loads(TimingFormatter("en-US-AriaNeural").format(self.cues))
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["cues"][0], {"start": 3661.25, "end": 3663.75, "text": "Hi there.", "line": 0})


class SpeechTextTests(unittest.TestCase):
    def test_paragraphs_keep_source_line_and_skip_code_and_page_headings(self):
        lines = ["[[00 Inicio|Inicio]] · [[x|Siguiente →]]", "", "###### Página 12", "", "# A title", "", "Some **bold** text.", "```java", "int x;", "```", "Last line."]
        paragraphs = SpeechTextBuilder().paragraphs(lines)
        self.assertEqual([(p.text, p.line) for p in paragraphs], [
            ("A title.", 4), ("Some bold text.", 6), ("Code example.", 7), ("Last line.", 10),
        ])

    def test_table_rows_are_spoken_as_cells_and_separators_are_skipped(self):
        lines = ["| Name | Value |", "|------|-------|", "| port | 8080 |"]
        paragraphs = SpeechTextBuilder().paragraphs(lines)
        self.assertEqual([p.text for p in paragraphs], ["Name, Value", "port, 8080"])

    def test_block_id_lines_are_not_spoken(self):
        self.assertEqual(spoken(["^Listing-9-6", "  ^listing-8-10  ", "- ^abc123"]), [])

    def test_block_id_at_the_end_of_a_line_is_not_spoken(self):
        lines = [
            "Using `@ComponentScan` we scan. ^22f174514b31",
            "- ==A list highlight.== ^62f8bc4e097b",
            "## A title ^abc123",
        ]
        self.assertEqual(spoken(lines), ["Using @ComponentScan we scan.", "A list highlight.", "A title."])

    def test_caret_that_is_not_a_block_id_is_spoken(self):
        self.assertEqual(spoken(["2 ^ 3 is not a block id, neither is a^b"]), ["2 ^ 3 is not a block id, neither is a^b"])

    def test_block_link_is_read_as_its_alias(self):
        lines = [
            "[[#^Listing-9-6|Show previous code snippet]]",
            "[[#^Listing-9-6| Show the previous code snippet]]",
            "See [[Chapter#^Listing-9-6|the listing]] again.",
        ]
        self.assertEqual(spoken(lines), ["Show previous code snippet", "Show the previous code snippet", "See the listing again."])

    def test_block_link_without_alias_is_not_spoken(self):
        self.assertEqual(spoken(["[[#^Listing-9-6]]", "[[Chapter#^Listing-9-6]]", "- [[#^Listing-9-6]]"]), [])

    def test_highlight_marks_are_removed_and_their_text_is_kept(self):
        lines = [
            "==🟠**We annotate...**==",
            "==🟢*Request scope* —Spring...==",
            "- ==🟠*Request scope* —Spring...==",
            "Texto normal ==resaltado== y más.",
        ]
        self.assertEqual(spoken(lines), [
            "We annotate...", "Request scope —Spring...", "Request scope —Spring...", "Texto normal resaltado y más.",
        ])

    def test_emoji_that_opens_a_highlight_is_not_spoken(self):
        lines = [
            "First sentence. ==🟠You use request-scoped beans.==",
            "| ==🟢GET== | ==**🔵Only retrieves data.**== |",
        ]
        self.assertEqual(spoken(lines), ["First sentence. You use request-scoped beans.", "GET, Only retrieves data."])

    def test_any_leading_emoji_is_not_spoken(self):
        self.assertEqual(spoken(["🟡 One.", "⭐ Two.", "🇲🇽 Three.", "## 🔵 Four"]), ["One.", "Two.", "Three.", "Four."])

    def test_emoji_inside_a_sentence_is_kept(self):
        self.assertEqual(spoken(["It works 🎉 today.", "| Yes | ✅ |"]), ["It works 🎉 today.", "Yes, ✅"])

    def test_inline_code_keeps_its_tags_operators_and_underscores(self):
        lines = [
            "The `<beans> `tag is the root.",
            "Call `a==b||c==d` on `_id`, `__init__` and `spring_quickly`.",
            "==🟢Use `List<String>` here==",
        ]
        self.assertEqual(spoken(lines), [
            "The <beans> tag is the root.",
            "Call a==b||c==d on _id, __init__ and spring_quickly.",
            "Use List<String> here",
        ])

    def test_address_in_inline_code_is_still_announced_as_a_link(self):
        self.assertEqual(spoken(["Open `http://localhost:8080/home` now."]), ["Open link now."])

    def test_multiplication_sign_and_comparisons_in_prose_are_kept(self):
        lines = ["The area is 2 * 3 and a*b, *not* a == b or c == d."]
        self.assertEqual(spoken(lines), ["The area is 2 * 3 and a*b, not a == b or c == d."])

    def test_indented_fence_is_skipped_as_code_and_source_lines_are_left_as_they_were(self):
        lines = ["- item", "", "  ```java", "      int x = a * b; // ==keep== ^not-an-id", "  ```", "After."]
        original = list(lines)
        paragraphs = SpeechTextBuilder().paragraphs(lines)
        self.assertEqual([(p.text, p.line) for p in paragraphs], [("item", 0), ("Code example.", 2), ("After.", 5)])
        self.assertEqual(lines, original)

    def test_frontmatter_properties_are_not_spoken_and_lines_are_still_counted(self):
        lines = ["---", "read: 2026-12-24", "tags:", "  - spring", "---", "Body.", "", "---", "After the rule."]
        paragraphs = SpeechTextBuilder().paragraphs(lines)
        self.assertEqual([(p.text, p.line) for p in paragraphs], [("Body.", 5), ("After the rule.", 8)])

    def test_frontmatter_after_a_byte_order_mark_is_not_spoken(self):
        self.assertEqual(spoken(["\ufeff---", "read: 2026-12-24", "---", "Body."]), ["Body."])

    def test_rule_that_does_not_open_the_note_does_not_start_frontmatter(self):
        self.assertEqual(spoken(["Before.", "---", "key: value", "---"]), ["Before.", "key: value"])

    def test_unclosed_rule_on_the_first_line_hides_nothing(self):
        self.assertEqual(spoken(["---", "Body."]), ["Body."])

    def test_chunks_respect_maximum_length_and_keep_all_text(self):
        builder = SpeechTextBuilder()
        paragraphs = [SpokenParagraph("word " * 200, line) for line in range(10)]
        chunks = builder.chunks(paragraphs)
        self.assertTrue(all(len(chunk.text) <= 2600 for chunk in chunks))
        self.assertEqual(sum(len(chunk.paragraphs) for chunk in chunks), 10)


if __name__ == "__main__":
    unittest.main()
