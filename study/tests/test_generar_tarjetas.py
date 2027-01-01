import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import generar_tarjetas as gt

NOTE = "09 Cap 08 - Implementing web apps with Spring Boot and Spring MVC"


def highlight(identifier, text="mandatory by default", note=NOTE, page=186, section="Using path variables"):
    return gt.SourceHighlight(identifier, note, page, section, text, f"Context for {text}.")


def raw_basic(highlight_id, front="What happens when a mandatory request parameter is missing?", back="Spring answers 400 Bad Request.", tags=("request-params",)):
    return {"highlight_id": highlight_id, "type": "basic", "front": front, "back": back, "tags": list(tags)}


def raw_cloze(highlight_id, front="A parameter is {{c1::mandatory}} by default in `@RequestParam`.", back="", tags=()):
    return {"highlight_id": highlight_id, "type": "cloze", "front": front, "back": back, "tags": list(tags)}


class FakeLlm:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system, user))
        return self.responses.pop(0)


class FakeTransport:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def post_json(self, url, payload, headers=None, timeout=120):
        self.calls.append((url, payload, headers))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeAnki:
    def __init__(self, add_results=None, models=None, version=6, notes=None, found=None):
        self.calls = []
        self.add_results = list(add_results or [])
        self.models = models or {"Basic": ["Front", "Back"], "Cloze": ["Text", "Back Extra"]}
        self.version = version
        self.notes = notes or {}
        self.found = found

    def invoke(self, action, **params):
        self.calls.append((action, params))
        if action == "addNote":
            result = self.add_results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result
        if action == "version":
            return self.version
        if action == "modelNames":
            return list(self.models)
        if action == "modelFieldNames":
            return self.models[params["modelName"]]
        if action == "findNotes":
            return list(self.notes) if self.found is None else list(self.found)
        if action == "notesInfo":
            return [self.notes[nid] for nid in params["notes"] if nid in self.notes]
        if action == "updateNoteFields":
            note = params["note"]
            stored = self.notes[note["id"]]
            for name, value in note["fields"].items():
                stored["fields"][name] = {"value": value, "order": 0}
            return None
        return None


class FakeSnippetLlm:
    def __init__(self, snippet):
        self.snippet = snippet
        self.calls = []

    def complete_snippet(self, system, user):
        self.calls.append((system, user))
        return {"snippet": self.snippet}


def make_generator(folder, llm, **options):
    state = gt.StateStore(folder / "estado.json")
    staging = gt.CardStaging(folder)
    generator = gt.CardGenerator(llm, gt.PromptTemplate.from_file(), state, staging, gt.GenerationOptions(**options))
    return generator, state, staging


class PromptTests(unittest.TestCase):
    def test_real_prompt_file_fills_every_placeholder(self):
        template = gt.PromptTemplate.from_file()
        system = template.system("English")
        user = template.user("Spring Start Here", NOTE, "English", [highlight("a1")])
        for placeholder in ("{{idioma}}", "{{libro}}", "{{capitulo}}", "{{subrayados}}"):
            self.assertNotIn(placeholder, system)
            self.assertNotIn(placeholder, user)
        self.assertIn("English", system)
        self.assertIn('"id": "a1"', user)
        self.assertIn(NOTE, user)

    def test_prompt_requires_both_sections(self):
        with self.assertRaises(ValueError):
            gt.PromptTemplate("## SYSTEM\nsolo sistema")

    def test_prompt_requires_verbatim_listing_code_without_comments_or_ellipses(self):
        system = gt.PromptTemplate.from_file().system("English")
        self.assertIn("verbatim", system)
        self.assertIn("Do not add comments, ellipses, or invented lines", system)
        self.assertIn("cut whole lines", system)
        self.assertIn("// omitted ...", system)

    def test_schema_is_strict_and_lists_every_property_as_required(self):
        item = gt.CARD_SCHEMA["properties"]["cards"]["items"]
        self.assertFalse(gt.CARD_SCHEMA["additionalProperties"])
        self.assertEqual(sorted(item["required"]), sorted(item["properties"]))


class NoteStyleTests(unittest.TestCase):
    folder = Path(__file__).resolve().parents[1] / "anki"
    templates = (
        "spring-reading-basic-front.html",
        "spring-reading-basic-back.html",
        "spring-reading-cloze-front.html",
        "spring-reading-cloze-back.html",
    )

    def read(self, name):
        return (self.folder / name).read_text(encoding="utf-8")

    def test_light_inline_code_has_no_border_on_either_note_type(self):
        for name in ("spring-reading-basic.css", "spring-reading-cloze.css"):
            css = self.read(name)
            light = css.split(".sentence code, .extra code {")[-1].split("}")[0]
            self.assertNotIn("border:", light)

    def test_saved_templates_keep_hear_and_skip_java_blocks(self):
        for name in self.templates:
            self.assertIn("querySelectorAll('pre')", self.read(name))
        self.assertEqual(self.read("spring-reading-basic-back.html").count("Hear</button>"), 2)
        self.assertEqual(self.read("spring-reading-cloze-back.html").count("Hear</button>"), 1)
        for name in self.templates:
            template = self.read(name)
            self.assertNotIn("APPLE_VOICE", template)
            self.assertNotIn("blockedAppleVoice", template)
            self.assertIn("sr_jenny_", template)

    def test_each_side_has_one_hidden_voice_switch_after_hear(self):
        for name in self.templates:
            template = self.read(name)
            self.assertEqual(template.count('class="voice-switch"'), 1)
            self.assertRegex(
                template,
                r'Hear</button>\s*<button type="button" class="voice-switch" onclick="srSwitchVoice\(\)" hidden>',
            )
        for name in ("spring-reading-basic.css", "spring-reading-cloze.css"):
            css = self.read(name)
            self.assertIn(".voice-switch[hidden] { display: none; }", css)
            block = css.split(".voice-switch {")[1].split("}")[0]
            self.assertIn("border: 0;", block)
            self.assertIn("background: none;", block)
            self.assertIn("font: 500 10px/1.2", block)
            self.assertIn("position: absolute;", block)
            self.assertNotIn("border: 1px solid", block)
            self.assertNotIn("padding: 6px 10px;", block)
            self.assertIn("min-width: 44px;", css)
            self.assertIn("height: 44px;", css)
            self.assertIn(".speak {\n  display: inline-flex;", css)

    @unittest.skipUnless(shutil.which("node"), "Node no está instalado")
    def test_hear_plays_the_chosen_voice_in_the_real_template_script(self):
        check = Path(__file__).with_name("hear_voice_check.js")
        for name in self.templates:
            with self.subTest(name):
                result = subprocess.run(
                    ["node", str(check), str(self.folder / name)],
                    capture_output=True, text=True, encoding="utf-8", timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cloze_answer_uses_the_basic_annotation_colors(self):
        css = self.read("spring-reading-cloze.css")
        self.assertNotIn("#238636", css)
        self.assertIn("#BBB529", css)
        self.assertIn("white-space: pre-wrap", css)


class TagTests(unittest.TestCase):
    def test_base_tags_from_note_page_and_section(self):
        tags = gt.TagBuilder("spring-start-here").base_tags(highlight("a"))
        self.assertEqual(tags, ["spring-start-here", "cap-08", "pagina-186", "sec-using-path-variables"])

    def test_appendix_and_missing_page_and_section(self):
        item = gt.SourceHighlight("a", "17 Apéndices", 0, "", "t", "c")
        self.assertEqual(gt.TagBuilder("libro").base_tags(item), ["libro", "apendices"])

    def test_topic_tags_are_slugged_deduplicated_by_limit(self):
        self.assertEqual(gt.TagBuilder("x").topic_tags(["Request Params", "DI", "AOP", "extra", ""]), ["request-params", "di", "aop"])


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.validator = gt.CardValidator()
        self.tags = gt.TagBuilder("x")
        self.known = {"a1": highlight("a1")}

    def check(self, raw):
        return self.validator.validate(raw, self.known, self.tags)

    def test_accepts_good_basic_and_cloze(self):
        self.assertEqual(self.check(raw_basic("a1")).type, "basic")
        self.assertEqual(self.check(raw_cloze("a1")).type, "cloze")

    def test_rejections(self):
        cases = {
            "id desconocido": raw_basic("zzz"),
            "tipo": {**raw_basic("a1"), "type": "otro"},
            "front corto": raw_basic("a1", front="Why?"),
            "back vacío": raw_basic("a1", back=""),
            "iguales": raw_basic("a1", front="Same sentence here", back="Same sentence here"),
            "fuga": raw_basic("a1", front="Does Spring answer with 400 Bad Request when it is missing?", back="400 Bad Request when it is missing"),
            "cloze sin hueco": raw_cloze("a1", front="No cloze marker in this sentence at all."),
            "demasiados huecos": raw_cloze("a1", front="{{c1::a}} {{c2::b}} {{c3::c}} {{c4::d}} words here"),
            "texto ausente": {**raw_basic("a1"), "front": None},
        }
        for name, raw in cases.items():
            with self.subTest(name), self.assertRaises(gt.CardRejected):
                self.check(raw)

    def test_topic_tags_are_sanitized(self):
        self.assertEqual(self.check(raw_basic("a1", tags=("Request Params", "DI"))).tags, ("request-params", "di"))

    def test_java_block_keeps_indentation_and_does_not_count_toward_the_answer_limit(self):
        block = "```java\n@Component\n@RequestScope\npublic class LoginProcessor {\n    private String user;\n}\n```"
        draft = self.check(raw_basic("a1", front="What does `@RequestScope` change for a Spring bean?", back="Use request scope.\n\n" + block))
        self.assertIn("    private String user;", draft.back)
        self.assertIn("```java", draft.back)

    def test_immutable_card_rejects_a_mutable_counter_example(self):
        block = "```java\n@Service\n@ApplicationScope\npublic class LoginCountService {\n  private int count;\n  public void increment() { count++; }\n}\n```"
        raw = raw_cloze("a1", front="Using a singleton bean is possible if you make the attributes {{c1::immutable}}.", back="This avoids concurrency issues.\n" + block)
        with self.assertRaises(gt.CardRejected):
            self.check(raw)
        self.assertFalse(gt.semantic_guard(raw["front"] + "\n" + raw["back"], block))

    def test_race_card_accepts_a_snippet_that_shows_the_mutable_setter(self):
        code = "public class CommentProcessor {\n  private Comment comment;\n  public void setComment(Comment comment) {\n    this.comment = comment;\n  }\n}"
        block = "```java\n" + code + "\n```"
        raw = raw_basic(
            "a1",
            front="What issue can arise when multiple threads try to change a singleton bean simultaneously?",
            back="A race condition can occur.\n" + block,
        )
        self.assertTrue(gt.semantic_guard(raw["front"] + "\n" + raw["back"], code))
        self.assertIn("setComment", self.check(raw).back)

    def test_race_card_rejects_a_snippet_that_does_not_show_the_mechanism(self):
        code = "@Service\npublic class CommentService {\n  public void send() {\n  }\n}"
        block = "```java\n" + code + "\n```"
        raw = raw_basic(
            "a1",
            front="What issue can arise when multiple threads try to change a singleton bean simultaneously?",
            back="A race condition can occur.\n" + block,
        )
        self.assertFalse(gt.semantic_guard(raw["front"] + "\n" + raw["back"], code))
        with self.assertRaises(gt.CardRejected):
            self.check(raw)

    def test_annotation_card_accepts_the_minimal_annotation_snippet(self):
        code = "@Component\n@Primary\npublic class CommentPushNotificationProxy implements CommentNotificationProxy {\n}"
        block = "```java\n" + code + "\n```"
        raw = raw_basic(
            "a1",
            front="What annotation marks a default bean when multiple implementations exist?",
            back="Use `@Primary`.\n" + block,
        )
        self.assertTrue(gt.semantic_guard(raw["front"] + "\n" + raw["back"], code))
        self.assertIn("@Primary", self.check(raw).back)

    def test_pure_concept_card_rejects_a_code_block(self):
        code = "@Service\npublic class CommentService {\n}"
        block = "```java\n" + code + "\n```"
        raw = raw_basic(
            "a1",
            front="What does singleton scope mean for a Spring bean?",
            back="One shared instance is used for that bean name.\n" + block,
        )
        self.assertFalse(gt.semantic_guard(raw["front"] + "\n" + raw["back"], code))
        with self.assertRaises(gt.CardRejected):
            self.check(raw)

    def test_request_scope_card_keeps_the_scope_annotation(self):
        code = "@Component\n@RequestScope\npublic class LoginProcessor {\n}"
        self.assertTrue(gt.semantic_guard(
            "Which annotation creates a new bean for every HTTP request?\nUse request scope.",
            code,
        ))

    def test_controller_card_rejects_a_snippet_that_hides_the_attributes(self):
        code = "@Controller\npublic class LoginController {\n  @GetMapping(\"/\")\n  public String loginGet() {\n    return \"login.html\";\n  }\n}"
        card = "Under what condition might it be acceptable to keep LoginController as a singleton?\nIt is acceptable if it does not store any details in its attributes."
        self.assertFalse(gt.semantic_guard(card, code))

    def test_correct_immutable_singleton_example_is_accepted(self):
        block = "```java\n@Service\npublic class CommentService {\n  private final CommentRepository commentRepository;\n  public CommentService(CommentRepository commentRepository) {\n    this.commentRepository = commentRepository;\n  }\n}\n```"
        raw = raw_basic("a1", front="Why can an immutable singleton use constructor injection?", back="Final fields keep the shared instance unchanged.\n" + block)
        draft = self.check(raw)
        self.assertIn("private final CommentRepository", draft.back)
        self.assertTrue(gt.semantic_guard(raw["front"] + "\n" + raw["back"], block))


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.folder = Path(self.directory.name)
        self.addCleanup(self.directory.cleanup)
        self.highlights = [highlight("h1"), highlight("h2", "@PathVariable"), highlight("h3", "In this chapter")]
        self.response = {
            "cards": [
                raw_basic("h1"),
                raw_cloze("h2"),
                raw_basic("h2", front="Does a request parameter fail with 400 Bad Request when missing?", back="fail with 400 Bad Request when missing"),
            ],
            "skipped": [{"highlight_id": "h3", "reason": "structure only"}],
        }

    def test_creates_cards_with_metadata_and_records_state(self):
        llm = FakeLlm(self.response)
        generator, state, staging = make_generator(self.folder, llm)
        report = generator.run(self.highlights)
        cards = staging.load(NOTE)
        self.assertEqual((report.cards, report.skipped, report.unanswered), (2, 1, 0))
        self.assertEqual(len(cards), 2)
        first = cards[0]
        self.assertEqual((first.note, first.page, first.section, first.source_highlight), (NOTE, 186, "Using path variables", "mandatory by default"))
        self.assertIn("cap-08", first.tags)
        self.assertIn("request-params", first.tags)
        self.assertEqual([state.highlight_status(h) for h in ("h1", "h2", "h3")], ["generated", "generated", "skipped"])
        self.assertEqual(state.card_counts(), {"pending": 2})
        self.assertEqual(report.rejected, ["la respuesta está dentro de la pregunta"])

    def test_second_run_does_not_call_the_model_again(self):
        llm = FakeLlm(self.response)
        make_generator(self.folder, llm)[0].run(self.highlights)
        generator, _, _ = make_generator(self.folder, llm)
        report = generator.run(self.highlights)
        self.assertEqual((len(llm.calls), report.selected), (1, 0))

    def test_regenerate_replaces_pending_cards_without_duplicates(self):
        llm = FakeLlm(self.response, self.response)
        make_generator(self.folder, llm)[0].run(self.highlights)
        generator, _, staging = make_generator(self.folder, llm, regenerate=True)
        generator.run(self.highlights)
        self.assertEqual((len(llm.calls), len(staging.load(NOTE))), (2, 2))

    def test_unanswered_highlights_are_retried_next_time(self):
        partial = {"cards": [raw_basic("h1")], "skipped": []}
        llm = FakeLlm(partial, {"cards": [raw_cloze("h2")], "skipped": [{"highlight_id": "h3", "reason": "x"}]})
        generator, state, _ = make_generator(self.folder, llm)
        self.assertEqual(generator.run(self.highlights).unanswered, 2)
        self.assertIsNone(state.highlight_status("h2"))
        generator, state, _ = make_generator(self.folder, llm)
        generator.run(self.highlights)
        self.assertEqual(state.highlight_status("h2"), "generated")
        self.assertEqual(len(llm.calls[1][1].split('"id"')), 3)

    def test_batches_limit_and_chapter_filter(self):
        many = [highlight(f"h{number}", f"text {number}") for number in range(5)]
        other = highlight("x", note="10 Cap 09 - Other")
        empty = {"cards": [], "skipped": []}
        llm = FakeLlm(empty, empty, empty)
        report = make_generator(self.folder, llm, batch_size=2, chapter="09")[0].run(many + [other])
        self.assertEqual((report.batches, len(llm.calls), report.selected), (3, 3, 5))
        llm = FakeLlm(empty)
        report = make_generator(self.folder / "otra", llm, limit=2)[0].run(many)
        self.assertEqual(report.selected, 2)

    def test_dry_run_estimates_without_calling_or_writing(self):
        llm = FakeLlm()
        generator, _, staging = make_generator(self.folder, llm, dry_run=True)
        report = generator.run(self.highlights)
        self.assertEqual(len(llm.calls), 0)
        self.assertGreater(report.estimated_tokens, 100)
        self.assertEqual(staging.notes(), [])
        self.assertFalse((self.folder / "estado.json").exists())

    def test_repeated_front_and_cap_per_highlight(self):
        crowded = {"cards": [raw_basic("h1", front=f"Question number {n} about the parameter?", back=f"Answer {n}.") for n in range(5)] + [raw_basic("h1")], "skipped": []}
        report = make_generator(self.folder, FakeLlm(crowded))[0].run(self.highlights[:1])
        self.assertEqual(report.cards, 3)
        self.assertIn("demasiadas tarjetas para un subrayado", report.rejected)


class OpenAiClientTests(unittest.TestCase):
    def reply(self, content, finish="stop", refusal=None):
        message = {"content": content, "refusal": refusal}
        return {"choices": [{"message": message, "finish_reason": finish}]}

    def test_request_uses_strict_json_schema_and_bearer_key(self):
        transport = FakeTransport(self.reply('{"cards": [], "skipped": []}'))
        result = gt.OpenAiClient(transport, "sk-test", "modelo-x").complete("sys", "usr")
        url, payload, headers = transport.calls[0]
        self.assertEqual(url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer sk-test")
        self.assertEqual(payload["model"], "modelo-x")
        self.assertTrue(payload["response_format"]["json_schema"]["strict"])
        self.assertEqual(payload["messages"][1], {"role": "user", "content": "usr"})
        self.assertEqual(result, {"cards": [], "skipped": []})

    def test_refusal_truncation_and_invalid_json_raise(self):
        for reply in (self.reply(None, refusal="no"), self.reply("{", finish="length"), self.reply("no es json")):
            with self.subTest(reply), self.assertRaises(gt.LlmError):
                gt.OpenAiClient(FakeTransport(reply), "k", "m").complete("s", "u")

    def test_retries_rate_limits_with_backoff_then_succeeds(self):
        sleeps = []
        transport = FakeTransport(gt.TransportError(429, "slow"), gt.TransportError(503, "busy"), self.reply('{"cards": [], "skipped": []}'))
        gt.OpenAiClient(transport, "k", "m", sleep=sleeps.append).complete("s", "u")
        self.assertEqual((len(transport.calls), sleeps), (3, [2, 4]))

    def test_client_errors_are_not_retried(self):
        transport = FakeTransport(gt.TransportError(400, "bad request"))
        with self.assertRaises(gt.LlmError):
            gt.OpenAiClient(transport, "k", "m", sleep=lambda _: None).complete("s", "u")
        self.assertEqual(len(transport.calls), 1)

    def test_gives_up_after_the_maximum_retries(self):
        transport = FakeTransport(*[gt.TransportError(500, "down")] * gt.RETRIES)
        with self.assertRaises(gt.LlmError):
            gt.OpenAiClient(transport, "k", "m", sleep=lambda _: None).complete("s", "u")
        self.assertEqual(len(transport.calls), gt.RETRIES)


def make_card(identifier="c1", card_type="basic", front="What does `@Bean` do?", back="It registers a bean <now>.", tags=("cap-08",)):
    return gt.Card(identifier, card_type, front, back, tuple(tags), "h1", NOTE, 186, "Sec", "src")


class FormatterTests(unittest.TestCase):
    def setUp(self):
        self.formatter = gt.CardFormatter("Spring Start Here")
        self.models = gt.AnkiModels()

    def test_basic_fields_escape_html_and_mark_code(self):
        fields = self.formatter.fields(make_card(), self.models)
        self.assertEqual(fields["Front"], "What does <code>@Bean</code> do?")
        self.assertEqual(fields["Back"], "It registers a bean &lt;now&gt;.<br><br><small>Spring Start Here · Cap 08 · p. 186</small>")

    def test_cloze_fields_keep_the_cloze_markers_and_optional_extra(self):
        card = make_card(card_type="cloze", front="Use `{{c1::required = false}}`.", back="")
        fields = self.formatter.fields(card, self.models)
        self.assertEqual(fields["Text"], "Use <code>{{c1::required = false}}</code>.")
        self.assertEqual(fields["Back Extra"], "<small>Spring Start Here · Cap 08 · p. 186</small>")

    def test_source_links_to_the_book_page_when_the_vault_is_known(self):
        formatter = gt.CardFormatter("Spring Start Here", "spring-notes")
        fields = formatter.fields(make_card(), self.models)
        self.assertIn("obsidian://open?vault=spring-notes&amp;file=", fields["Back"])
        self.assertIn("P%C3%A1gina%20186", fields["Back"])
        self.assertIn(">Spring Start Here · Cap 08 · p. 186</a>", fields["Back"])

    def test_source_links_to_the_highlight_block_when_the_anchor_exists(self):
        formatter = gt.CardFormatter("Spring Start Here", "spring-notes")
        card = gt.Card("c1", "basic", "What does `@Bean` do?", "It registers a bean.", ("cap-08",), "h1", NOTE, 186, "Sec", "src", "h1")
        fields = formatter.fields(card, self.models)
        self.assertIn("%23%5Eh1", fields["Back"])
        self.assertNotIn("P%C3%A1gina%20186", fields["Back"])

    def test_custom_field_names_are_used(self):
        models = gt.AnkiModels("Básico", ("Anverso", "Reverso"), "Cloze", ("Texto", "Extra"))
        self.assertEqual(sorted(self.formatter.fields(make_card(), models)), ["Anverso", "Reverso"])

    def test_basic_back_renders_a_java_block(self):
        back = "Use `@RequestScope`.\n\n```java\n@Component\n@RequestScope\npublic class LoginProcessor {\n}\n```"
        fields = self.formatter.fields(make_card(back=back), self.models)
        self.assertIn('<pre><code class="language-java">', fields["Back"])
        self.assertIn('style="color:#bbb529"', fields["Back"])
        self.assertIn("@Component", fields["Back"])
        self.assertIn("@RequestScope", fields["Back"])
        self.assertNotIn("```", fields["Back"])

    def test_cloze_extra_renders_a_java_block_and_leaves_the_gap_alone(self):
        back = "A new instance is created for each request.\n\n```java\n@Component\n@RequestScope\npublic class LoginProcessor {\n}\n```"
        card = make_card(card_type="cloze", front="Use `{{c1::@RequestScope}}`.", back=back)
        fields = self.formatter.fields(card, self.models)
        self.assertEqual(fields["Text"], "Use <code>{{c1::@RequestScope}}</code>.")
        self.assertIn('<pre><code class="language-java">', fields["Back Extra"])
        self.assertIn('style="color:#cc7832"', fields["Back Extra"])
        self.assertNotIn("```", fields["Text"])

    def test_card_without_a_block_keeps_the_plain_back(self):
        fields = self.formatter.fields(make_card(back="It registers a bean."), self.models)
        self.assertEqual(fields["Back"], "It registers a bean.<br><br><small>Spring Start Here · Cap 08 · p. 186</small>")
        self.assertNotIn("<pre>", fields["Back"])

    def test_java_block_escapes_angle_brackets_and_ampersands(self):
        back = "Compare the types.\n\n```java\nList<String> names = List.of(\"a\");\nif (a < b && b > c) {\n}\n```"
        fields = self.formatter.fields(make_card(back=back), self.models)
        self.assertIn("List", fields["Back"])
        self.assertIn("&lt;", fields["Back"])
        self.assertIn("&gt;", fields["Back"])
        self.assertIn("&amp;", fields["Back"])
        self.assertNotIn("List<String>", fields["Back"])
        self.assertNotIn("a < b && b > c", fields["Back"])

    def test_java_block_drops_a_trailing_period_after_the_closing_fence(self):
        back = "A new instance is created for each request.\n```java\n@Component\n@RequestScope\npublic class LoginProcessor {\n}\n```."
        fields = self.formatter.fields(make_card(back=back), self.models)
        self.assertIn('<pre><code class="language-java">', fields["Back"])
        self.assertIn('style="color:#bbb529"', fields["Back"])
        self.assertNotIn("</pre>.", fields["Back"])
        self.assertIn("</pre><br><br><small>", fields["Back"])


class SenderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.state = gt.StateStore(Path(self.directory.name) / "estado.json")
        self.cards = [make_card(f"c{n}", front=f"Question number {n} here?") for n in range(1, 4)]
        for card in self.cards:
            self.state.register_card(card.id)

    def sender(self, anki):
        return gt.AnkiSender(anki, gt.CardFormatter("Spring Start Here"), self.state)

    def test_sends_pending_cards_records_note_ids_and_creates_the_deck_once(self):
        anki = FakeAnki(add_results=[101, 102, 103])
        report = self.sender(anki).send(self.cards, "Spring Start Here", gt.AnkiModels())
        actions = [name for name, _ in anki.calls]
        self.assertEqual((report.sent, actions.count("createDeck"), actions.count("addNote")), (3, 1, 3))
        note = anki.calls[1][1]["note"]
        self.assertEqual((note["deckName"], note["modelName"], note["tags"]), ("Spring Start Here", "Basic", ["cap-08"]))
        self.assertEqual(note["options"], {"allowDuplicate": False, "duplicateScope": "deck"})
        self.assertEqual(self.state.card_counts(), {"sent": 3})

    def test_sent_cards_are_not_sent_again(self):
        self.sender(FakeAnki(add_results=[1, 2, 3])).send(self.cards, "d", gt.AnkiModels())
        anki = FakeAnki()
        report = self.sender(anki).send(self.cards, "d", gt.AnkiModels())
        self.assertEqual((report.sent, anki.calls), (0, []))

    def test_duplicates_are_recorded_and_other_errors_are_retried_next_time(self):
        anki = FakeAnki(add_results=[gt.AnkiError("cannot create note because it is a duplicate"), gt.AnkiError("model not found"), 7])
        report = self.sender(anki).send(self.cards, "d", gt.AnkiModels())
        self.assertEqual((report.sent, report.duplicates, len(report.failed)), (1, 1, 1))
        self.assertEqual(self.state.card_counts(), {"duplicate": 1, "failed": 1, "sent": 1})
        retry = FakeAnki(add_results=[8])
        self.assertEqual(self.sender(retry).send(self.cards, "d", gt.AnkiModels()).sent, 1)

    def test_cloze_cards_use_the_cloze_model(self):
        card = make_card("z1", "cloze", "Use {{c1::required = false}} here")
        self.state.register_card(card.id)
        anki = FakeAnki(add_results=[5])
        self.sender(anki).send([card], "d", gt.AnkiModels())
        self.assertEqual(anki.calls[1][1]["note"]["modelName"], "Cloze")

    def test_connection_failure_aborts_and_keeps_the_rest_pending(self):
        anki = FakeAnki(add_results=[1, gt.AnkiConnectionError("sin Anki")])
        with self.assertRaises(gt.AnkiConnectionError):
            self.sender(anki).send(self.cards, "d", gt.AnkiModels())
        self.assertEqual(self.state.card_counts(), {"pending": 2, "sent": 1})


class AnkiClientTests(unittest.TestCase):
    def test_payload_uses_legacy_api_version_and_optional_key(self):
        transport = FakeTransport({"result": 6, "error": None})
        self.assertEqual(gt.AnkiClient(transport, key="secreto").invoke("version"), 6)
        payload = transport.calls[0][1]
        self.assertEqual((payload["action"], payload["version"], payload["key"], payload["params"]), ("version", 6, "secreto", {}))

    def test_error_field_and_unreachable_anki_raise_distinct_errors(self):
        with self.assertRaises(gt.AnkiError):
            gt.AnkiClient(FakeTransport({"result": None, "error": "boom"})).invoke("x")
        with self.assertRaises(gt.AnkiConnectionError):
            gt.AnkiClient(FakeTransport(gt.TransportError(None, "refused"))).invoke("x")


class VerifierTests(unittest.TestCase):
    def test_ok_when_models_and_fields_exist(self):
        self.assertEqual(gt.AnkiVerifier(FakeAnki()).problems(gt.AnkiModels()), [])

    def test_reports_missing_model_missing_fields_and_old_api(self):
        anki = FakeAnki(models={"Cloze": ["Text"]}, version=5)
        problems = gt.AnkiVerifier(anki).problems(gt.AnkiModels())
        self.assertEqual(len(problems), 3)
        self.assertTrue(any("Basic" in text for text in problems))
        self.assertTrue(any("Back Extra" in text for text in problems))


def write_sent_card(folder, card, nid):
    cards = folder / "tarjetas"
    cards.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "note": card.note, "cards": [card.to_json()]}
    (cards / f"{card.note}.json").write_text(json.dumps(payload), encoding="utf8")
    state = {"version": 1, "highlights": {}, "cards": {card.id: {"status": "sent", "nid": nid, "error": ""}}}
    (folder / "estado.json").write_text(json.dumps(state), encoding="utf8")
    highlight = {"id": card.highlight_id, "note": card.note, "page": card.page, "section": card.section, "text": card.source_highlight, "context": card.source_highlight}
    (folder / "Subrayados.json").write_text(json.dumps({"version": 1, "highlights": [highlight]}), encoding="utf8")


def anki_note(nid, model, front_name, front, back_name, back):
    return {"noteId": nid, "modelName": model, "fields": {front_name: {"value": front, "order": 0}, back_name: {"value": back, "order": 1}}}


class CodeUpdateTests(unittest.TestCase):
    snippet = "```java\n@Component\n@RequestScope\npublic class LoginProcessor {\n}\n```"

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        (self.folder / f"{NOTE}.md").write_text("```java\n@Component\n@RequestScope\npublic class LoginProcessor {\n}\n```\n", encoding="utf8")
        self.models = gt.AnkiModels("Spring Reading Basic", ("Front", "Back"), "Spring Reading Cloze", ("Text", "Back Extra"))
        self.formatter = gt.CardFormatter("Spring Start Here", "spring-notes")

    def updater(self, anki, llm, dry_run=False):
        return gt.CodeCardUpdater(llm, anki, self.formatter, self.models, dry_run=dry_run, deck="Spring Start Here", vault=self.folder)

    def test_request_scope_card_updates_the_basic_back_in_place(self):
        card = make_card("scope1", front="What does `@RequestScope` change?", back="It creates one bean per HTTP request.")
        write_sent_card(self.folder, card, 11)
        before = "It creates one bean per HTTP request.<br><br><small>Spring Start Here · Cap 08 · p. 186</small>"
        anki = FakeAnki(notes={11: anki_note(11, "Spring Reading Basic", "Front", card.front, "Back", before)})
        report = self.updater(anki, FakeSnippetLlm(self.snippet)).run([self.folder])
        updates = [params for action, params in anki.calls if action == "updateNoteFields"]
        self.assertEqual(report["updated"], 1)
        self.assertEqual(updates[0]["note"]["id"], 11)
        self.assertEqual(list(updates[0]["note"]["fields"]), ["Back"])
        self.assertIn('<pre><code class="language-java">', updates[0]["note"]["fields"]["Back"])
        self.assertIn('style="color:#bbb529"', updates[0]["note"]["fields"]["Back"])
        self.assertNotIn("deleteNotes", [action for action, _ in anki.calls])
        self.assertNotIn("addNote", [action for action, _ in anki.calls])

    def test_cloze_update_writes_back_extra(self):
        card = make_card("scope2", "cloze", "Use `{{c1::@RequestScope}}` for one bean per request.", "A new instance is created for each request.")
        write_sent_card(self.folder, card, 22)
        anki = FakeAnki(notes={22: anki_note(22, "Spring Reading Cloze", "Text", card.front, "Back Extra", "A new instance is created for each request.")})
        self.updater(anki, FakeSnippetLlm(self.snippet)).run([self.folder])
        update = [params for action, params in anki.calls if action == "updateNoteFields"][0]
        self.assertEqual(update["note"]["id"], 22)
        self.assertEqual(list(update["note"]["fields"]), ["Back Extra"])
        self.assertIn('<pre><code class="language-java">', update["note"]["fields"]["Back Extra"])
        self.assertIn('style="color:#bbb529"', update["note"]["fields"]["Back Extra"])

    def test_card_that_already_has_highlighted_code_is_skipped(self):
        card = make_card("scope3", front="What does `@RequestScope` change?", back="It creates one bean per HTTP request.")
        write_sent_card(self.folder, card, 33)
        existing = 'Answer.<pre><code class="language-java"><span style="color:#bbb529">@RequestScope</span></code></pre>'
        anki = FakeAnki(notes={33: anki_note(33, "Spring Reading Basic", "Front", card.front, "Back", existing)})
        llm = FakeSnippetLlm(self.snippet)
        report = self.updater(anki, llm).run([self.folder])
        self.assertEqual((report["found"], report["updated"], llm.calls), (0, 0, []))
        self.assertFalse(any(action == "updateNoteFields" for action, _ in anki.calls))

    def test_existing_plain_java_block_is_recolored_in_place(self):
        card = make_card("scope6", front="What does `@RequestScope` change?", back="It creates one bean per HTTP request.")
        write_sent_card(self.folder, card, 77)
        existing = 'Answer.<pre><code class="language-java">@Component\n@RequestScope\npublic class LoginProcessor {\n}</code></pre>'
        anki = FakeAnki(notes={77: anki_note(77, "Spring Reading Basic", "Front", card.front, "Back", existing)})
        llm = FakeSnippetLlm(self.snippet)
        report = self.updater(anki, llm).run([self.folder])
        update = [params for action, params in anki.calls if action == "updateNoteFields"][0]
        self.assertEqual((report["updated"], llm.calls), (1, []))
        self.assertEqual(update["note"]["id"], 77)
        self.assertIn('style="color:#bbb529"', update["note"]["fields"]["Back"])
        self.assertNotIn("addNote", [action for action, _ in anki.calls])

    def test_card_without_a_code_keyword_is_skipped(self):
        card = make_card("plain1", front="What status does a missing parameter return?", back="Spring answers 400 Bad Request.")
        write_sent_card(self.folder, card, 44)
        anki = FakeAnki(notes={44: anki_note(44, "Spring Reading Basic", "Front", card.front, "Back", card.back)})
        llm = FakeSnippetLlm(self.snippet)
        report = self.updater(anki, llm).run([self.folder])
        self.assertEqual((report["found"], report["updated"], llm.calls), (0, 0, []))
        self.assertFalse(any(action == "updateNoteFields" for action, _ in anki.calls))

    def test_card_without_a_matching_listing_gets_no_code_block(self):
        card = make_card("scope7", front="What does `@RequestScope` change?", back="It creates one bean per HTTP request.")
        write_sent_card(self.folder, card, 88)
        (self.folder / f"{NOTE}.md").write_text("No listing supports this card.\n", encoding="utf8")
        anki = FakeAnki(notes={88: anki_note(88, "Spring Reading Basic", "Front", card.front, "Back", card.back)})
        llm = FakeSnippetLlm(self.snippet)
        report = self.updater(anki, llm).run([self.folder])
        self.assertEqual((report["updated"], llm.calls), (0, []))
        self.assertFalse(any(action == "updateNoteFields" for action, _ in anki.calls))

    def test_snippet_with_an_omitted_comment_is_not_written(self):
        card = make_card("scope5", front="What does `@RequestScope` change?", back="It creates one bean per HTTP request.")
        write_sent_card(self.folder, card, 66)
        anki = FakeAnki(notes={66: anki_note(66, "Spring Reading Basic", "Front", card.front, "Back", card.back)})
        bad = "```java\n@Component\n@RequestScope\npublic class LoginProcessor {\n  // omitted\n}\n```"
        report = self.updater(anki, FakeSnippetLlm(bad)).run([self.folder])
        self.assertEqual(report["updated"], 0)
        self.assertFalse(any(action == "updateNoteFields" for action, _ in anki.calls))

    def test_dry_run_prints_the_diff_and_does_not_update_anki(self):
        card = make_card("scope4", front="What does `@RequestScope` change?", back="It creates one bean per HTTP request.")
        write_sent_card(self.folder, card, 55)
        anki = FakeAnki(notes={55: anki_note(55, "Spring Reading Basic", "Front", card.front, "Back", card.back)})
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            report = self.updater(anki, FakeSnippetLlm(self.snippet), dry_run=True).run([self.folder])
        self.assertEqual(report["updated"], 0)
        self.assertIn("BEFORE:", output.getvalue())
        self.assertIn("AFTER:", output.getvalue())
        self.assertFalse(any(action == "updateNoteFields" for action, _ in anki.calls))


class StateTests(unittest.TestCase):
    def test_state_round_trips_through_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sub" / "estado.json"
            state = gt.StateStore(path)
            state.mark_highlight("h", "skipped", "why")
            state.register_card("c")
            state.mark_card("c", "sent", nid=9)
            state.save()
            again = gt.StateStore(path)
            self.assertEqual((again.highlight_status("h"), again.card_status("c")), ("skipped", "sent"))
            again.forget_card("c")
            self.assertIsNone(again.card_status("c"))
            self.assertFalse(path.with_suffix(".tmp").exists())


def failing_replace(*errors):
    pending = list(errors)
    replace = Path.replace

    def fake(source, target):
        error = pending.pop(0) if pending else None
        if error:
            raise error
        return replace(source, target)

    return mock.patch.object(Path, "replace", autospec=True, side_effect=fake)


def denied():
    return PermissionError(13, "Acceso denegado")


class StateSaveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "estado.json"
        self.temporary = self.path.with_suffix(".tmp")
        self.sleeps = []
        state = gt.StateStore(self.path)
        state.register_card("c")
        state.save()

    def changed_state(self):
        state = gt.StateStore(self.path, sleep=self.sleeps.append)
        state.mark_card("c", "sent", nid=9)
        return state

    def load(self):
        with contextlib.redirect_stderr(io.StringIO()):
            return gt.StateStore(self.path)

    def test_a_denied_replace_is_retried(self):
        state = self.changed_state()
        with failing_replace(denied()) as replace:
            state.save()
        self.assertEqual((replace.call_count, self.sleeps), (2, [gt.SAVE_RETRY_DELAYS[0]]))
        self.assertEqual(self.load().card_status("c"), "sent")
        self.assertFalse(self.temporary.exists())

    def test_a_persistent_denial_explains_itself_and_the_next_run_recovers(self):
        before = self.path.read_bytes()
        state = self.changed_state()
        attempts = len(gt.SAVE_RETRY_DELAYS) + 1
        with failing_replace(*[denied() for _ in range(attempts)]), self.assertRaises(gt.StateError) as caught:
            state.save()
        self.assertIn("no lo borres", str(caught.exception))
        self.assertEqual(self.sleeps, list(gt.SAVE_RETRY_DELAYS))
        self.assertEqual(self.path.read_bytes(), before)
        again = self.load()
        self.assertEqual((again.recovered, again.card_status("c")), (True, "sent"))

    def test_other_os_errors_are_not_retried(self):
        state = self.changed_state()
        with failing_replace(OSError(28, "No space left on device")), self.assertRaises(OSError):
            state.save()
        self.assertEqual(self.sleeps, [])

    def test_a_stale_or_truncated_temporary_file_is_ignored(self):
        newer = self.path.stat().st_mtime + 10
        older = self.path.stat().st_mtime - 10
        complete = json.dumps({"version": 1, "highlights": {}, "cards": {}})
        for content, moment in ((complete, older), ('{"version": 1, "cards": {', newer)):
            with self.subTest(content=content):
                self.temporary.write_text(content, encoding="utf8")
                os.utime(self.temporary, (moment, moment))
                state = self.load()
                self.assertEqual((state.recovered, state.card_status("c")), (False, "pending"))
                self.assertTrue(self.temporary.exists())

    def test_send_keeps_the_note_id_when_the_state_cannot_be_replaced(self):
        folder = self.path.parent
        gt.CardStaging(folder).save(NOTE, [make_card("c")])
        anki = FakeTransport({"result": None, "error": None}, {"result": 55, "error": None})
        errors = io.StringIO()
        with mock.patch.object(gt, "SAVE_RETRY_DELAYS", ()), failing_replace(denied()), contextlib.redirect_stderr(errors):
            code = gt.main(["enviar", "--estudio", str(folder)], anki)
        self.assertEqual(code, 1)
        self.assertIn("no lo borres", errors.getvalue())
        rerun = FakeTransport()
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gt.main(["enviar", "--estudio", str(folder)], rerun), 0)
        self.assertEqual(rerun.calls, [])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf8"))["cards"]["c"]["nid"], 55)
        self.assertFalse(self.temporary.exists())


class CliTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        data = {"version": 1, "highlights": [{"id": "h1", "note": NOTE, "page": 186, "section": "S", "line": 3, "text": "t", "context": "c", "link": "[[x]]"}]}
        (self.folder / "Subrayados.json").write_text(json.dumps(data), encoding="utf8")

    def run_main(self, *argv, transport=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = gt.main(list(argv), transport)
        return code, output.getvalue()

    def test_generate_requires_study_folder(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            gt.build_parser().parse_args(["generar"])

    def test_dry_run_needs_no_api_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            code, text = self.run_main("generar", "--estudio", str(self.folder), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("Subrayados seleccionados: 1", text)

    def test_real_run_without_key_or_model_stops_with_a_clear_message(self):
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(SystemExit) as caught:
            self.run_main("generar", "--estudio", str(self.folder))
        self.assertIn("OPENAI_API_KEY", str(caught.exception))

    def test_end_to_end_generate_then_send_with_fake_services(self):
        reply = {"choices": [{"message": {"content": json.dumps({"cards": [raw_basic("h1")], "skipped": []}), "refusal": None}, "finish_reason": "stop"}]}
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m"}, clear=True):
            code, text = self.run_main("generar", "--estudio", str(self.folder), transport=FakeTransport(reply))
        self.assertEqual(code, 0)
        self.assertIn("tarjetas nuevas: 1", text)
        anki = FakeTransport({"result": None, "error": None}, {"result": 55, "error": None})
        with mock.patch.object(gt, "refresh_iphone_voice") as voice:
            code, text = self.run_main("enviar", "--estudio", str(self.folder), transport=anki)
        self.assertEqual(code, 0)
        self.assertIn("Enviadas: 1", text)
        voice.assert_called_once_with(gt.ANKI_URL)
        code, text = self.run_main("resumen", "--estudio", str(self.folder))
        self.assertIn("sent=1", text)
        self.assertIn("procesados: 1", text)

    def test_verify_returns_nonzero_when_anki_is_not_ready(self):
        transport = FakeTransport({"result": 6, "error": None}, {"result": ["Basic"], "error": None}, {"result": ["Front", "Back"], "error": None})
        code, text = self.run_main("verificar", transport=transport)
        self.assertEqual(code, 1)
        self.assertIn("Cloze", text)

    def test_unreachable_anki_prints_error_and_fails(self):
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            code = gt.main(["verificar"], FakeTransport(gt.TransportError(None, "refused")))
        self.assertEqual(code, 1)
        self.assertIn("Abre Anki", errors.getvalue())

    def test_unknown_highlights_format_is_rejected(self):
        (self.folder / "Subrayados.json").write_text(json.dumps({"version": 9, "highlights": []}), encoding="utf8")
        with self.assertRaises(ValueError):
            gt.load_highlights(self.folder / "Subrayados.json")


if __name__ == "__main__":
    unittest.main()
