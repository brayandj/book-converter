import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.request

from pygments import lex
from pygments.lexers import JavaLexer
from pygments.token import Token
from urllib.parse import quote
from dataclasses import asdict, dataclass, field
from pathlib import Path

HIGHLIGHTS_FILE = "Subrayados.json"
CARDS_FOLDER = "tarjetas"
STATE_FILE = "estado.json"
PROMPT_FILE = Path(__file__).with_name("prompt_tarjetas.md")
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
ANKI_URL = "http://127.0.0.1:8765"
ANKI_API_VERSION = 6
STATE_VERSION = 1
DEFAULT_BATCH_SIZE = 20
MAXIMUM_CARDS_PER_HIGHLIGHT = 3
FRONT_LENGTH = (8, 350)
BACK_LENGTH = (1, 600)
MINIMUM_LEAK_LENGTH = 15
MAXIMUM_CLOZES = 3
MAXIMUM_TOPIC_TAGS = 3
MAXIMUM_SECTION_TAG = 40
CHARACTERS_PER_TOKEN = 4
RETRYABLE_STATUS = (429, 500, 502, 503, 504)
RETRIES = 4
SAVE_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4)
CLOZE = re.compile(r"\{\{c\d+::.+?\}\}")
CHAPTER = re.compile(r"Cap (\d+)")
LEADING_NUMBER = re.compile(r"^\d+\s+")
SECTION_MARKER = re.compile(r"^## (SYSTEM|USER)\s*$", re.MULTILINE)
SPACES = re.compile(r"\s+")
INLINE_SPACES = re.compile(r"[ \t]+")
INLINE_CODE = re.compile(r"`([^`]+)`")
JAVA_FENCE = re.compile(r"```java\n(.*?)\n```", re.DOTALL)
CARD_ANNOTATION = re.compile(r"@([A-Za-z]+)")
CONSTRUCTOR = re.compile(r"public\s+\w+\s*\([^)]*\w+[^)]*\)")
JAVA_PRE = re.compile(r'<pre><code class="language-java">(.*?)</code></pre>', re.DOTALL)
HIGHLIGHT_MARK = 'style="color:'
DARCULA = {
    Token.Name.Decorator: "#bbb529",
    Token.Keyword: "#cc7832",
    Token.Keyword.Declaration: "#cc7832",
    Token.Keyword.Type: "#cc7832",
    Token.Literal.String: "#6a8759",
    Token.Literal.Number: "#6897bb",
    Token.Comment: "#808080",
    Token.Name.Function: "#ffc66d",
    Token.Name.Attribute: "#ffc66d",
    Token.Name.Class: "#a9b7c6",
}
DARCULA_TEXT = "#a9b7c6"
CODE_LINES = (3, 8)
CODE_HTML = "<pre><code"
SOURCE_TAIL = re.compile(r"(?:<br\s*/?>\s*)*<small>.*?</small>\s*$", re.DOTALL | re.IGNORECASE)
CODE_KEYWORDS = re.compile(
    r"@(?:ComponentScan|Component|Autowired|Qualifier|Primary|Scope|Lazy|Aspect|Around|Before|After|Order|"
    r"RequestScope|SessionScope|ApplicationScope|RestController|GetMapping|PostMapping|RequestBody|RequestMapping|"
    r"Bean|Configuration|Service|Repository)\b"
    r"|\b(?:singleton|prototype|injection|autowir(?:e|ed|ing)|aspect|pointcut|"
    r"request[- ]scope|session[- ]scope|application[- ]scope)\b",
    re.IGNORECASE,
)
SNIPPET_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["snippet"],
    "properties": {"snippet": {"type": "string"}},
}
SNIPPET_SYSTEM = """You add one minimal Java example to an existing Anki card.
Reply only with JSON that matches the required schema: {"snippet": "..."}.
The snippet must be empty when the card is a purely conceptual definition.
Otherwise the snippet must be exactly one fenced block: a line ```java, then 3 to 8 lines of Java, then a line ```.
Return a block only when the snippet itself demonstrates the card's answer. A nearby Listing or a matching topic is not enough.
Put the example only in the snippet. Do not rewrite the front or the prose answer.
If the context contains a nearby Listing, copy its minimal relevant fragment verbatim, or trim it only by dropping whole lines.
Do not add comments, ellipses, or invented lines that are not present in the Listing.
If you need to shorten the fragment, cut whole lines. Do not insert placeholders such as // omitted ...
Copy a nearby Listing only if it demonstrates the card's answer.
If no Listing demonstrates the answer, return an empty snippet. Do not invent code and do not borrow an unrelated Listing.
A declaration or annotation question may use the minimal snippet that shows that annotation.
A request-scope or session-scope card may use the scope annotation on the bean.
A race, exception, concurrency, or other runtime question may use code only when the Listing shows the mechanism, such as a getter, setter, mutable field, synchronized, Thread, static, volatile, or the call that triggers the behavior.
A pure definition gets an empty snippet.
An immutable card needs final fields and constructor injection.
A singleton card must not receive an @ApplicationScope mutable-counter example.
An @ApplicationScope or concurrency card may use a counter only with concurrency, synchronization, or avoid-in-production context.
A @RequestScope or @SessionScope card must use that annotation.
Do not invent a full application."""
PENDING = "pending"
SENT = "sent"
DUPLICATE = "duplicate"
FAILED = "failed"
GENERATED = "generated"
SKIPPED = "skipped"

CARD_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["cards", "skipped"],
    "properties": {
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["highlight_id", "type", "front", "back", "tags"],
                "properties": {
                    "highlight_id": {"type": "string"},
                    "type": {"type": "string", "enum": ["basic", "cloze"]},
                    "front": {"type": "string"},
                    "back": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "skipped": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["highlight_id", "reason"],
                "properties": {"highlight_id": {"type": "string"}, "reason": {"type": "string"}},
            },
        },
    },
}


class LlmError(RuntimeError):
    pass


class AnkiError(RuntimeError):
    pass


class AnkiConnectionError(AnkiError):
    pass


class CardRejected(ValueError):
    pass


class StateError(RuntimeError):
    pass


class TransportError(RuntimeError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def normalize(text):
    return SPACES.sub(" ", text.lower()).strip()


def slugify(text):
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")


def short_note(note):
    chapter = CHAPTER.search(note)
    if chapter:
        return f"Cap {chapter.group(1)}"
    return LEADING_NUMBER.sub("", note)[:30]


@dataclass(frozen=True)
class SourceHighlight:
    id: str
    note: str
    page: int
    section: str
    text: str
    context: str
    block: str = ""

    @classmethod
    def from_json(cls, data):
        return cls(data["id"], data["note"], data["page"], data["section"], data["text"], data["context"], data.get("block", ""))

    def for_prompt(self):
        return {"id": self.id, "page": self.page, "section": self.section, "text": self.text, "context": self.context}


@dataclass(frozen=True)
class Card:
    id: str
    type: str
    front: str
    back: str
    tags: tuple
    highlight_id: str
    note: str
    page: int
    section: str
    source_highlight: str
    block: str = ""

    @classmethod
    def from_json(cls, data):
        return cls(**{**data, "tags": tuple(data["tags"])})

    def to_json(self):
        return {**asdict(self), "tags": list(self.tags)}


@dataclass(frozen=True)
class CardDraft:
    type: str
    front: str
    back: str
    tags: tuple


def load_highlights(path):
    data = json.loads(path.read_text(encoding="utf8"))
    if data.get("version") != 1:
        raise ValueError(f"Formato de subrayados desconocido en {path}")
    return [SourceHighlight.from_json(item) for item in data["highlights"]]


class StateStore:
    def __init__(self, path, sleep=time.sleep):
        self._path = path
        self._temporary = path.with_suffix(".tmp")
        self._sleep = sleep
        unsaved = self._unsaved_data()
        self.recovered = unsaved is not None
        if self.recovered:
            print(f"Aviso: recupero de {self._temporary.name} los cambios que no llegaron a {path.name}", file=sys.stderr)
            self._data = unsaved
            return
        empty = {"version": STATE_VERSION, "highlights": {}, "cards": {}}
        self._data = json.loads(path.read_text(encoding="utf8")) if path.exists() else empty

    def _unsaved_data(self):
        """A failed replace leaves the only copy of the newest state in the temporary file."""
        try:
            written = self._temporary.stat().st_mtime_ns
            if self._path.exists() and written < self._path.stat().st_mtime_ns:
                return None
            data = json.loads(self._temporary.read_text(encoding="utf8"))
        except (FileNotFoundError, ValueError):
            return None
        complete = (
            isinstance(data, dict)
            and data.get("version") == STATE_VERSION
            and all(isinstance(data.get(key), dict) for key in ("highlights", "cards"))
        )
        return data if complete else None

    def highlight_status(self, highlight_id):
        entry = self._data["highlights"].get(highlight_id)
        return entry["status"] if entry else None

    def mark_highlight(self, highlight_id, status, reason=""):
        self._data["highlights"][highlight_id] = {"status": status, "reason": reason}

    def card_status(self, card_id):
        entry = self._data["cards"].get(card_id)
        return entry["status"] if entry else None

    def register_card(self, card_id):
        self._data["cards"].setdefault(card_id, {"status": PENDING, "nid": None, "error": ""})

    def mark_card(self, card_id, status, nid=None, error=""):
        self._data["cards"][card_id] = {"status": status, "nid": nid, "error": error}

    def forget_card(self, card_id):
        self._data["cards"].pop(card_id, None)

    def card_counts(self):
        counts = {}
        for entry in self._data["cards"].values():
            counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        return counts

    def save(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(self._data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        written = False
        # Windows denies the replace while another process has either file open; that usually clears quickly.
        for delay in (*SAVE_RETRY_DELAYS, None):
            try:
                self._temporary.write_text(content, encoding="utf8")
                written = True
                self._temporary.replace(self._path)
                return
            except PermissionError as error:
                if delay is None:
                    raise StateError(self._save_failure(error, written)) from error
                self._sleep(delay)

    def _save_failure(self, error, written):
        kept = (
            f"Los cambios están en {self._temporary}: no lo borres; repite el comando y se recuperan solos."
            if written
            else "Los últimos cambios no quedaron en disco."
        )
        return (
            f"No pude guardar {self._path} ({error}). Cierra Obsidian, OneDrive o el editor que lo tenga abierto "
            f"y comprueba que no sea de solo lectura. {kept}"
        )


class CardStaging:
    def __init__(self, study_folder):
        self._folder = study_folder / CARDS_FOLDER

    def load(self, note):
        path = self._folder / f"{note}.json"
        if not path.exists():
            return []
        return [Card.from_json(item) for item in json.loads(path.read_text(encoding="utf8"))["cards"]]

    def save(self, note, cards):
        self._folder.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "note": note, "cards": [card.to_json() for card in cards]}
        (self._folder / f"{note}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8")

    def notes(self):
        return sorted(path.stem for path in self._folder.glob("*.json")) if self._folder.exists() else []


class PromptTemplate:
    def __init__(self, text):
        parts = SECTION_MARKER.split(text)
        self._sections = {parts[index]: parts[index + 1].strip() for index in range(1, len(parts) - 1, 2)}
        if "SYSTEM" not in self._sections or "USER" not in self._sections:
            raise ValueError("El prompt debe tener las secciones '## SYSTEM' y '## USER'")

    @classmethod
    def from_file(cls, path=PROMPT_FILE):
        return cls(path.read_text(encoding="utf8"))

    def system(self, language):
        return self._sections["SYSTEM"].replace("{{idioma}}", language)

    def user(self, book, chapter, language, highlights):
        items = ",\n".join(json.dumps(highlight.for_prompt(), ensure_ascii=False) for highlight in highlights)
        values = {"{{libro}}": book, "{{capitulo}}": chapter, "{{idioma}}": language, "{{subrayados}}": f"[\n{items}\n]"}
        text = self._sections["USER"]
        for placeholder, value in values.items():
            text = text.replace(placeholder, value)
        return text


class UrllibTransport:
    def post_json(self, url, payload, headers=None, timeout=120):
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf8"),
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf8"))
        except urllib.error.HTTPError as error:
            raise TransportError(error.code, error.read().decode("utf8", "replace")) from error
        except urllib.error.URLError as error:
            raise TransportError(None, str(error.reason)) from error


class OpenAiClient:
    def __init__(self, transport, api_key, model, sleep=time.sleep):
        self._transport = transport
        self._api_key = api_key
        self._model = model
        self._sleep = sleep

    def complete(self, system, user):
        return self._complete_schema(system, user, "tarjetas_anki", CARD_SCHEMA)

    def complete_snippet(self, system, user):
        return self._complete_schema(system, user, "java_snippet", SNIPPET_SCHEMA)

    def _complete_schema(self, system, user, name, schema):
        payload = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
        }
        response = self._post_with_retries(payload)
        choice = response["choices"][0]
        message = choice["message"]
        if message.get("refusal"):
            raise LlmError(f"El modelo rechazó la petición: {message['refusal']}")
        if choice.get("finish_reason") == "length":
            raise LlmError("La respuesta se truncó; usa un --lote más pequeño")
        try:
            return json.loads(message["content"])
        except (TypeError, json.JSONDecodeError) as error:
            raise LlmError(f"La respuesta no es JSON válido: {error}") from error

    def _post_with_retries(self, payload):
        headers = {"Authorization": f"Bearer {self._api_key}"}
        for attempt in range(1, RETRIES + 1):
            try:
                return self._transport.post_json(OPENAI_URL, payload, headers)
            except TransportError as error:
                retryable = error.status is None or error.status in RETRYABLE_STATUS
                if not retryable or attempt == RETRIES:
                    raise LlmError(f"Error de la API de OpenAI ({error.status}): {str(error)[:300]}") from error
                self._sleep(2**attempt)


class TagBuilder:
    def __init__(self, book_tag):
        self._book_tag = book_tag

    def base_tags(self, highlight):
        tags = [self._book_tag, self._chapter_tag(highlight.note)]
        if highlight.page:
            tags.append(f"pagina-{highlight.page}")
        section = slugify(highlight.section)[:MAXIMUM_SECTION_TAG].strip("-")
        if section:
            tags.append(f"sec-{section}")
        return tags

    def topic_tags(self, raw_tags):
        topics = [slugify(str(tag)) for tag in raw_tags or []]
        return [tag for tag in topics if tag][:MAXIMUM_TOPIC_TAGS]

    def _chapter_tag(self, note):
        chapter = CHAPTER.search(note)
        return f"cap-{chapter.group(1)}" if chapter else slugify(LEADING_NUMBER.sub("", note))


class CardValidator:
    def validate(self, raw, known_ids, tags):
        if raw.get("highlight_id") not in known_ids:
            raise CardRejected("highlight_id desconocido")
        card_type = raw.get("type")
        if card_type not in ("basic", "cloze"):
            raise CardRejected(f"tipo no válido: {card_type}")
        front = self._clean(raw.get("front"))
        back = self._clean(raw.get("back"))
        self._check_length("front", front, FRONT_LENGTH)
        self._check_code(front, back)
        prose = JAVA_FENCE.sub("", back).strip()
        if card_type == "basic":
            self._check_length("back", prose, BACK_LENGTH)
            self._check_basic(front, prose)
        else:
            self._check_cloze(front, prose)
        return CardDraft(card_type, front, back, tuple(tags.topic_tags(raw.get("tags"))))

    def _clean(self, value):
        if not isinstance(value, str):
            raise CardRejected("campo de texto ausente")
        pieces = []
        cursor = 0
        for match in JAVA_FENCE.finditer(value):
            pieces.append(INLINE_SPACES.sub(" ", value[cursor:match.start()]))
            pieces.append(match.group(0))
            cursor = match.end()
        pieces.append(INLINE_SPACES.sub(" ", value[cursor:]))
        return "".join(pieces).strip()

    def _check_length(self, name, value, bounds):
        if not bounds[0] <= len(value) <= bounds[1]:
            raise CardRejected(f"{name} fuera de rango ({len(value)} caracteres)")

    def _check_basic(self, front, back):
        if normalize(front) == normalize(back):
            raise CardRejected("front y back son iguales")
        if len(normalize(back)) >= MINIMUM_LEAK_LENGTH and normalize(back) in normalize(front):
            raise CardRejected("la respuesta está dentro de la pregunta")

    def _check_cloze(self, front, back):
        clozes = CLOZE.findall(front)
        if not clozes:
            raise CardRejected("cloze sin {{c1::...}}")
        if len(clozes) > MAXIMUM_CLOZES:
            raise CardRejected("demasiados huecos cloze")
        if len(back) > BACK_LENGTH[1]:
            raise CardRejected("back demasiado largo")

    def _check_code(self, front, back):
        if "```" in front:
            raise CardRejected("el código va en el reverso")
        fences = JAVA_FENCE.findall(back)
        if back.count("```") != len(fences) * 2:
            raise CardRejected("bloque de código no válido")
        if len(fences) > 1:
            raise CardRejected("demasiados bloques de código")
        if not fences:
            return
        lines = fences[0].splitlines()
        if not CODE_LINES[0] <= len(lines) <= CODE_LINES[1]:
            raise CardRejected("el ejemplo de código debe tener entre 3 y 8 líneas")
        if not semantic_guard(f"{front}\n{JAVA_FENCE.sub('', back)}", fences[0]):
            raise CardRejected("el ejemplo de código no apoya la tarjeta")


@dataclass(frozen=True)
class GenerationOptions:
    book: str = "Spring Start Here"
    book_tag: str = "spring-start-here"
    language: str = "English"
    batch_size: int = DEFAULT_BATCH_SIZE
    regenerate: bool = False
    chapter: str = ""
    limit: int = 0
    dry_run: bool = False


@dataclass
class GenerationReport:
    selected: int = 0
    batches: int = 0
    cards: int = 0
    skipped: int = 0
    unanswered: int = 0
    rejected: list = field(default_factory=list)
    prompt_characters: int = 0

    @property
    def estimated_tokens(self):
        return self.prompt_characters // CHARACTERS_PER_TOKEN


class CardGenerator:
    def __init__(self, llm, template, state, staging, options):
        self._llm = llm
        self._template = template
        self._state = state
        self._staging = staging
        self._options = options
        self._validator = CardValidator()
        self._tags = TagBuilder(options.book_tag)

    def run(self, highlights):
        report = GenerationReport()
        selected = self._select(highlights)
        report.selected = len(selected)
        for note, group in self._group_by_note(selected):
            staged = self._staging.load(note)
            for start in range(0, len(group), self._options.batch_size):
                batch = group[start:start + self._options.batch_size]
                report.batches += 1
                system = self._template.system(self._options.language)
                user = self._template.user(self._options.book, note, self._options.language, batch)
                report.prompt_characters += len(system) + len(user)
                if self._options.dry_run:
                    continue
                response = self._llm.complete(system, user)
                staged = self._apply(response, batch, self._without_pending(staged, batch), report)
                self._staging.save(note, staged)
                self._state.save()
        return report

    def _select(self, highlights):
        selected = [item for item in highlights if item.note.startswith(self._options.chapter)]
        if not self._options.regenerate:
            selected = [item for item in selected if self._state.highlight_status(item.id) is None]
        return selected[: self._options.limit] if self._options.limit else selected

    def _group_by_note(self, highlights):
        groups = {}
        for item in highlights:
            groups.setdefault(item.note, []).append(item)
        return groups.items()

    def _without_pending(self, staged, batch):
        if not self._options.regenerate:
            return staged
        ids = {item.id for item in batch}
        kept = []
        for card in staged:
            if card.highlight_id in ids and self._state.card_status(card.id) == PENDING:
                self._state.forget_card(card.id)
            else:
                kept.append(card)
        return kept

    def _apply(self, response, batch, staged, report):
        by_id = {item.id: item for item in batch}
        fronts = {normalize(card.front) for card in staged}
        per_highlight = {}
        staged = list(staged)
        for raw in response.get("cards", []):
            highlight = by_id.get(raw.get("highlight_id"))
            try:
                draft = self._validator.validate(raw, by_id, self._tags)
                self._check_novelty(draft, highlight, fronts, per_highlight)
            except CardRejected as error:
                report.rejected.append(str(error))
                continue
            card = self._build(draft, highlight)
            staged.append(card)
            fronts.add(normalize(card.front))
            per_highlight[highlight.id] = per_highlight.get(highlight.id, 0) + 1
            self._state.register_card(card.id)
            report.cards += 1
        self._record_outcomes(response, batch, per_highlight, report)
        return staged

    def _check_novelty(self, draft, highlight, fronts, per_highlight):
        if normalize(draft.front) in fronts:
            raise CardRejected("tarjeta repetida")
        if per_highlight.get(highlight.id, 0) >= MAXIMUM_CARDS_PER_HIGHLIGHT:
            raise CardRejected("demasiadas tarjetas para un subrayado")

    def _build(self, draft, highlight):
        identifier = hashlib.sha1(f"{highlight.id}\u001f{draft.type}\u001f{normalize(draft.front)}".encode("utf8")).hexdigest()[:12]
        tags = list(dict.fromkeys(self._tags.base_tags(highlight) + list(draft.tags)))
        return Card(identifier, draft.type, draft.front, draft.back, tuple(tags), highlight.id, highlight.note, highlight.page, highlight.section, highlight.text, highlight.block)

    def _record_outcomes(self, response, batch, per_highlight, report):
        reasons = {item.get("highlight_id"): str(item.get("reason", "")) for item in response.get("skipped", [])}
        for highlight in batch:
            if per_highlight.get(highlight.id):
                self._state.mark_highlight(highlight.id, GENERATED)
            elif highlight.id in reasons:
                self._state.mark_highlight(highlight.id, SKIPPED, reasons[highlight.id])
                report.skipped += 1
            else:
                report.unanswered += 1


@dataclass(frozen=True)
class AnkiModels:
    basic_name: str = "Basic"
    basic_fields: tuple = ("Front", "Back")
    cloze_name: str = "Cloze"
    cloze_fields: tuple = ("Text", "Back Extra")


class AnkiClient:
    def __init__(self, transport, url=ANKI_URL, key=None):
        self._transport = transport
        self._url = url
        self._key = key

    def invoke(self, action, **params):
        payload = {"action": action, "version": ANKI_API_VERSION, "params": params}
        if self._key:
            payload["key"] = self._key
        try:
            response = self._transport.post_json(self._url, payload, timeout=30)
        except TransportError as error:
            raise AnkiConnectionError(f"No se pudo conectar con Anki en {self._url}. Abre Anki con AnkiConnect instalado. Detalle: {error}") from error
        if response.get("error"):
            raise AnkiError(str(response["error"]))
        return response.get("result")


class CardFormatter:
    def __init__(self, book, vault=""):
        self._book = book
        self._vault = vault

    def rich(self, text):
        pieces = []
        cursor = 0
        for match in JAVA_FENCE.finditer(text):
            pieces.append(self._inline(text[cursor:match.start()]))
            pieces.append(self.code_block(match.group(1)))
            cursor = match.end()
            if text.startswith(".", cursor):
                cursor += 1
        pieces.append(self._inline(text[cursor:]))
        return "".join(pieces)

    def _inline(self, text):
        escaped = html.escape(text, quote=False)
        return INLINE_CODE.sub(r"<code>\1</code>", escaped).replace("\n", "<br>")

    def code_block(self, code):
        return f'<pre><code class="language-java">{highlight_java(code)}</code></pre>'

    def _page_word(self, note):
        path = Path(self._vault) / f"{note}.md" if self._vault else None
        if path and path.is_file() and "###### Page " in path.read_text(encoding="utf8"):
            return "Page"
        return "Página"

    def source(self, card):
        label = f"{self._book} · {short_note(card.note)}" + (f" · p. {card.page}" if card.page else "")
        safe_label = html.escape(label, quote=False)
        if not self._vault or not card.note:
            return f"<small>{safe_label}</small>"
        if card.block:
            target = f"{card.note}#^{card.block}"
        else:
            target = f"{card.note}#{self._page_word(card.note)} {card.page}" if card.page else card.note
        href = f"obsidian://open?vault={quote(self._vault)}&file={quote(target)}"
        return f'<small><a href="{html.escape(href, quote=True)}">{safe_label}</a></small>'

    def fields(self, card, models):
        source = self.source(card)
        if card.type == "cloze":
            names = models.cloze_fields
            extra = self.rich(card.back)
            return {names[0]: self.rich(card.front), names[1]: f"{extra}<br><br>{source}" if extra else source}
        names = models.basic_fields
        return {names[0]: self.rich(card.front), names[1]: f"{self.rich(card.back)}<br><br>{source}"}


@dataclass
class SendReport:
    sent: int = 0
    duplicates: int = 0
    failed: list = field(default_factory=list)


class AnkiSender:
    def __init__(self, client, formatter, state):
        self._client = client
        self._formatter = formatter
        self._state = state

    def send(self, cards, deck, models):
        report = SendReport()
        pending = [card for card in cards if self._state.card_status(card.id) in (PENDING, FAILED)]
        if not pending:
            return report
        self._client.invoke("createDeck", deck=deck)
        for card in pending:
            try:
                note_id = self._client.invoke("addNote", note=self._note(card, deck, models))
            except AnkiConnectionError:
                raise
            except AnkiError as error:
                self._record_error(card, str(error), report)
                continue
            self._state.mark_card(card.id, SENT, nid=note_id)
            report.sent += 1
            self._state.save()
        self._state.save()
        return report

    def _note(self, card, deck, models):
        model_name = models.cloze_name if card.type == "cloze" else models.basic_name
        return {
            "deckName": deck,
            "modelName": model_name,
            "fields": self._formatter.fields(card, models),
            "options": {"allowDuplicate": False, "duplicateScope": "deck"},
            "tags": list(card.tags),
        }

    def _record_error(self, card, message, report):
        if "duplicate" in message.lower():
            self._state.mark_card(card.id, DUPLICATE, error=message)
            report.duplicates += 1
        else:
            self._state.mark_card(card.id, FAILED, error=message)
            report.failed.append((card.front[:60], message))


class AnkiVerifier:
    def __init__(self, client):
        self._client = client

    def problems(self, models):
        found = []
        version = self._client.invoke("version")
        if version < ANKI_API_VERSION:
            found.append(f"AnkiConnect responde con API {version}; se necesita {ANKI_API_VERSION} o superior")
        available = self._client.invoke("modelNames")
        for name, fields in ((models.basic_name, models.basic_fields), (models.cloze_name, models.cloze_fields)):
            if name not in available:
                found.append(f"No existe el tipo de nota '{name}'. Tipos disponibles: {', '.join(available)}")
                continue
            present = self._client.invoke("modelFieldNames", modelName=name)
            missing = [field_name for field_name in fields if field_name not in present]
            if missing:
                found.append(f"El tipo '{name}' no tiene los campos {missing}. Campos: {present}")
        return found


class StudySummary:
    def render(self, highlights, state, staging):
        processed = sum(1 for item in highlights if state.highlight_status(item.id))
        counts = state.card_counts()
        lines = [
            f"Subrayados: {len(highlights)} | procesados: {processed} | pendientes: {len(highlights) - processed}",
            "Tarjetas: " + (", ".join(f"{name}={number}" for name, number in sorted(counts.items())) or "ninguna"),
            "",
            "Por nota (subrayados / procesados / tarjetas en preparación):",
        ]
        notes = {}
        for item in highlights:
            row = notes.setdefault(item.note, [0, 0])
            row[0] += 1
            row[1] += 1 if state.highlight_status(item.id) else 0
        for note, (total, done) in notes.items():
            lines.append(f"  {note[:48]:48} {total:4} / {done:4} / {len(staging.load(note)):4}")
        return "\n".join(lines)


def study_roots(estudio):
    estudio = Path(estudio).resolve()
    if (estudio / STATE_FILE).exists() or (estudio / CARDS_FOLDER).is_dir():
        roots = [estudio]
        sibling_name = "Estudio_Kindle" if estudio.name == "Estudio" else "Estudio" if estudio.name == "Estudio_Kindle" else ""
        sibling = estudio.parent / sibling_name if sibling_name else None
        if sibling and sibling.is_dir():
            roots.append(sibling)
        return roots
    return [estudio / name for name in ("Estudio", "Estudio_Kindle") if (estudio / name).is_dir()]


def sent_notes(state_path):
    if not state_path.exists():
        return {}
    data = json.loads(state_path.read_text(encoding="utf8"))
    found = {}
    for card_id, entry in data.get("cards", {}).items():
        if entry.get("status") == SENT and entry.get("nid"):
            found[card_id] = entry["nid"]
    return found


def load_study_cards(folder):
    cards = {}
    card_folder = folder / CARDS_FOLDER
    if not card_folder.is_dir():
        return cards
    for path in sorted(card_folder.glob("*.json")):
        if path.name.startswith("TEST"):
            continue
        payload = json.loads(path.read_text(encoding="utf8"))
        for item in payload.get("cards", []):
            cards[item["id"]] = Card.from_json(item)
    return cards


def nearby_listing(vault, card):
    note = Path(vault) / f"{card.note}.md"
    if not note.exists():
        return ""
    text = note.read_text(encoding="utf8")
    fences = [(match.start(), match.group(1).strip()) for match in re.finditer(r"``` ?java\n(.*?)```", text, re.DOTALL)]
    if not fences:
        return ""
    anchor = f"^{card.block}" if card.block else card.source_highlight[:40]
    position = text.find(anchor) if anchor else -1
    if position < 0:
        position = text.find(card.source_highlight[:40])
    if position >= 0:
        nearby = [(abs(start - position), code) for start, code in fences if abs(start - position) <= 1800]
        if nearby:
            return min(nearby)[1]
    mentioned = " ".join((card.front, card.back, card.source_highlight))
    names = re.findall(r"@([A-Za-z]+)", mentioned)
    for name in names:
        for _, code in fences:
            if f"@{name}" in code:
                return code
    return ""


JAVA_WORDS = {
    "public", "private", "protected", "class", "return", "void", "boolean", "int", "String",
    "if", "else", "new", "this", "true", "false", "null", "static", "final", "for", "while",
}


def snippet_is_balanced(code):
    return code.count("{") == code.count("}") and code.count("(") == code.count(")") and not code.rstrip().endswith((",", "(", "."))


def snippet_is_faithful(code, listing, support):
    lines = [line.strip() for line in code.splitlines() if line.strip()]
    if not snippet_is_balanced(code):
        return False
    if listing:
        allowed = {line.strip() for line in listing.splitlines() if line.strip()}
        return all(line in allowed for line in lines)
    if any("//" in line or "..." in line for line in lines):
        return False
    names = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", code)
    return all(name in JAVA_WORDS or name in support for name in names if len(name) > 2)


def load_highlight_context(folder):
    path = folder / HIGHLIGHTS_FILE
    if not path.exists():
        return {}
    return {item.id: item for item in load_highlights(path)}


def default_collection():
    root = Path(os.environ.get("APPDATA", "")) / "Anki2"
    if not root.is_dir():
        return None
    matches = sorted(root.glob("*/collection.anki2"))
    return matches[0] if matches else None


def backup_collection(collection):
    collection = Path(collection)
    if not collection.exists():
        raise AnkiError(f"No encuentro la colección de Anki en {collection}")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    destination = collection.parent / "backups" / f"collection-before-actualizar-codigo-{stamp}.anki2"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(collection, destination)
    for suffix in ("-wal", "-shm"):
        extra = Path(str(collection) + suffix)
        if extra.exists():
            shutil.copy2(extra, Path(str(destination) + suffix))
    return destination


def semantic_guard(card_text, code_text):
    card = JAVA_FENCE.sub("", card_text or "")
    code = code_text or ""
    card_lower = card.lower()
    code_lower = code.lower()
    if "immutable" in card_lower:
        if "final " not in code or not CONSTRUCTOR.search(code):
            return False
    counter = "count++" in code or "LoginCountService" in code
    if "singleton" in card_lower and "@ApplicationScope" in code and counter:
        return False
    application_or_concurrency = (
        "@ApplicationScope" in card
        or "application scope" in card_lower
        or "application-scope" in card_lower
        or "concurrency" in card_lower
        or "race" in card_lower
    )
    if counter and application_or_concurrency:
        if not any(word in card_lower for word in ("concurrency", "synchron", "avoid", "production", "race")):
            return False
    if counter and ("immutable" in card_lower or ("singleton" in card_lower and "race" not in card_lower and "concurrency" not in card_lower)):
        return False
    if "@RequestScope" in card or "request scope" in card_lower or "request-scope" in card_lower:
        if "@RequestScope" not in code:
            return False
    if "@SessionScope" in card or "session scope" in card_lower or "session-scope" in card_lower:
        if "@SessionScope" not in code:
            return False
    named = set(CARD_ANNOTATION.findall(card))
    if named and not any(f"@{name}" in code for name in named):
        return False
    supported_annotation = any(f"@{name}" in code for name in named)
    if not supported_annotation and any(word in card_lower for word in ("inject", "abstraction")):
        if "@Autowired" not in code and not CONSTRUCTOR.search(code):
            return False
    if any(word in card_lower for word in ("race", "concurrency", "thread")) and "immutable" not in card_lower:
        mutable = "++" in code or re.search(r"\bprivate\s+(?!final\b)\w+", code)
        if not mutable and "synchronized" not in code_lower:
            return False
    consequence = any(word in card_lower for word in (
        "race", "exception", "concurren", "what happens", "what issue", "thread",
    ))
    mechanism = bool(re.search(
        r"\b(?:get|set)[A-Z]\w*\s*\(|\bsynchronized\b|\bvolatile\b|\bstatic\b|\bThread\b|\.proceed\s*\(|\+\+",
        code,
    )) or bool(re.search(r"\bprivate\s+(?!final\b)\w+", code))
    scope_declaration = any(token in code for token in ("@RequestScope", "@SessionScope", "@ApplicationScope"))
    if consequence and not mechanism and not scope_declaration:
        return False
    if any(word in card_lower for word in ("attribute", "store any details", "stores any")):
        if not re.search(r"^\s*(?:private|protected)\s+\w+", code, re.MULTILINE):
            return False
    definition = " mean" in card_lower or card_lower.startswith("what is ") or "what does" in card_lower and "mean" in card_lower
    if definition and not CARD_ANNOTATION.search(card) and not re.search(r"inject|immutable|race|prototype", card_lower):
        return False
    if not CARD_ANNOTATION.search(card) and not re.search(
        r"inject|immutable|race|concurren|prototype|scope|aspect|annotation|bean|configuration|singleton",
        card_lower,
    ):
        return False
    return True


def darcula_color(token):
    while token is not Token:
        if token in DARCULA:
            return DARCULA[token]
        token = token.parent
    return DARCULA_TEXT


def highlight_java(code):
    pieces = []
    for token, value in lex(code, JavaLexer()):
        pieces.append(f'<span style="color:{darcula_color(token)}">{html.escape(value, quote=False)}</span>')
    rendered = "".join(pieces)
    trailing = '<span style="color:#a9b7c6">\n</span>'
    if rendered.endswith(trailing) and not code.endswith("\n"):
        rendered = rendered[: -len(trailing)]
    return rendered


def plain_java(inner):
    text = re.sub(r"<[^>]+>", "", inner)
    return html.unescape(text)


def rehighlight_java(current):
    def replace(match):
        inner = match.group(1)
        if HIGHLIGHT_MARK in inner:
            return match.group(0)
        return f'<pre><code class="language-java">{highlight_java(plain_java(inner))}</code></pre>'
    return JAVA_PRE.sub(replace, current)


def with_code_block(current, block):
    match = SOURCE_TAIL.search(current or "")
    prose = (current[:match.start()] if match else current or "").rstrip()
    source = re.sub(r"^(?:<br\s*/?>\s*)+", "", match.group(0)) if match else ""
    body = "<br>".join(part for part in (prose, block) if part)
    return f"{body}<br><br>{source}" if source else body


def note_field(note, name):
    field = note.get("fields", {}).get(name, {})
    return field.get("value", "") if isinstance(field, dict) else str(field or "")


class CodeCardUpdater:
    def __init__(self, llm, anki, formatter, models, dry_run=False, limit=0, deck="", query="", vault=""):
        self._llm = llm
        self._anki = anki
        self._formatter = formatter
        self._models = models
        self._dry_run = dry_run
        self._limit = limit
        self._deck = deck
        self._query = query
        self._vault = vault
        self._validator = CardValidator()
        self._tags = TagBuilder("spring-start-here")

    def run(self, roots, backup=None):
        report = {"found": 0, "updated": 0, "skipped": 0, "samples": []}
        allowed = self._allowed_notes()
        candidates = []
        for root in roots:
            sent = sent_notes(root / STATE_FILE)
            cards = load_study_cards(root)
            contexts = load_highlight_context(root)
            for card_id, nid in sent.items():
                card = cards.get(card_id)
                if card is None:
                    report["skipped"] += 1
                    continue
                if allowed is not None and nid not in allowed:
                    report["skipped"] += 1
                    continue
                note = self._note(nid)
                if note is None:
                    report["skipped"] += 1
                    continue
                field = self._back_field(note.get("modelName", ""))
                if field is None:
                    report["skipped"] += 1
                    continue
                current = note_field(note, field)
                front = note_field(note, self._front_field(note.get("modelName", "")))
                if CODE_HTML in current and HIGHLIGHT_MARK in current:
                    report["skipped"] += 1
                    continue
                if CODE_HTML in current:
                    candidates.append((card, nid, note, field, current, front, None, True))
                    continue
                haystack = " ".join((card.front, card.back, front, current))
                if not CODE_KEYWORDS.search(haystack):
                    report["skipped"] += 1
                    continue
                candidates.append((card, nid, note, field, current, front, contexts.get(card.highlight_id), False))
        report["found"] = len(candidates)
        selected = candidates[: self._limit] if self._limit else candidates
        report["skipped"] += len(candidates) - len(selected)
        backed_up = False
        for card, nid, note, field, current, front, highlight, recolor in selected:
            if recolor:
                new_back = rehighlight_java(current)
                if new_back == current:
                    report["skipped"] += 1
                    continue
            else:
                proposal = self._proposal(card, highlight)
                if proposal is None:
                    print(f"  omitida ({card.id}): sin ejemplo Java válido")
                    report["skipped"] += 1
                    continue
                new_back = with_code_block(current, proposal)
            print(f"nid {nid} | {note.get('modelName')} | {field}")
            print(f"FRONT: {front}")
            print("BEFORE:")
            print(current)
            print("AFTER:")
            print(new_back)
            print("---")
            if len(report["samples"]) < 4:
                report["samples"].append((card.type, current, new_back))
            if self._dry_run:
                continue
            if backup and not backed_up:
                print(f"Backup: {backup()}")
                backed_up = True
            self._anki.invoke("updateNoteFields", note={"id": nid, "fields": {field: new_back}})
            report["updated"] += 1
        return report

    def _allowed_notes(self):
        query = self._query.strip()
        if self._deck and not query:
            query = f'deck:"{self._deck}"'
        elif self._deck and query:
            query = f'deck:"{self._deck}" {query}'
        if not query:
            return None
        return set(self._anki.invoke("findNotes", query=query) or [])

    def _note(self, nid):
        notes = self._anki.invoke("notesInfo", notes=[nid]) or []
        return notes[0] if notes else None

    def _back_field(self, model_name):
        if model_name == self._models.basic_name:
            return self._models.basic_fields[1]
        if model_name == self._models.cloze_name:
            return self._models.cloze_fields[1]
        return None

    def _front_field(self, model_name):
        if model_name == self._models.cloze_name:
            return self._models.cloze_fields[0]
        return self._models.basic_fields[0]

    def _proposal(self, card, highlight):
        context = highlight.context if highlight else card.source_highlight
        listing = nearby_listing(self._vault, card) if self._vault else ""
        if not listing or not semantic_guard(f"{card.front}\n{card.back}", listing):
            return None
        if listing:
            context = f"{context}\nNearby Listing:\n{listing}"
        user = json.dumps({
            "type": card.type,
            "front": card.front,
            "back": card.back,
            "highlight": card.source_highlight,
            "context": context,
        }, ensure_ascii=False)
        listing = nearby_listing(self._vault, card) if self._vault else ""
        support = " ".join((card.front, card.back, card.source_highlight, context, listing))
        draft = self._validated_snippet(card, user, listing, support)
        if draft is None:
            draft = self._validated_snippet(card, user + "\nThe previous snippet was rejected. Copy 3 to 8 whole lines from the Listing. Do not add comments, ellipses, or placeholders.", listing, support)
        if draft is None or "```java" not in draft.back:
            return None
        return self._formatter.rich(JAVA_FENCE.search(draft.back).group(0))

    def _validated_snippet(self, card, user, listing, support):
        response = self._llm.complete_snippet(SNIPPET_SYSTEM, user)
        snippet = str(response.get("snippet", "")).replace("\r\n", "\n").strip()
        if not snippet:
            return None
        back = f"{card.back.rstrip()}\n{snippet}" if card.back.strip() else snippet
        raw = {"highlight_id": card.highlight_id, "type": card.type, "front": card.front, "back": back, "tags": list(card.tags)}
        try:
            draft = self._validator.validate(raw, {card.highlight_id}, self._tags)
        except CardRejected as error:
            print(f"  rechazada ({card.id}): {error}")
            return None
        match = JAVA_FENCE.search(draft.back)
        if not match or not snippet_is_faithful(match.group(1), listing, support):
            print(f"  rechazada ({card.id}): el ejemplo no copia el listing")
            return None
        if not semantic_guard(f"{card.front}\n{card.back}", match.group(1)):
            print(f"  rechazada ({card.id}): el ejemplo no apoya la tarjeta")
            return None
        return draft


def parse_fields(text):
    return tuple(part.strip() for part in text.split(",") if part.strip())


def models_from(options):
    return AnkiModels(options.modelo_basica, parse_fields(options.campos_basica), options.modelo_cloze, parse_fields(options.campos_cloze))


def anki_arguments():
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--anki-url", default=ANKI_URL)
    parent.add_argument("--anki-key", default=os.environ.get("ANKI_CONNECT_KEY"))
    parent.add_argument("--modelo-basica", default="Spring Reading Basic")
    parent.add_argument("--campos-basica", default="Front,Back")
    parent.add_argument("--modelo-cloze", default="Spring Reading Cloze")
    parent.add_argument("--campos-cloze", default="Text,Back Extra")
    return parent


def build_parser():
    study = argparse.ArgumentParser(add_help=False)
    study.add_argument("--estudio", type=Path, required=True, help="Carpeta de estudio con Subrayados.json")
    parser = argparse.ArgumentParser(description="Genera tarjetas Anki desde los subrayados y las envía a AnkiConnect")
    commands = parser.add_subparsers(dest="comando", required=True)
    generate = commands.add_parser("generar", parents=[study], help="Crea tarjetas con el LLM y las deja en preparación")
    generate.add_argument("--modelo", default=os.environ.get("OPENAI_MODEL"), help="Modelo de OpenAI (o variable OPENAI_MODEL)")
    generate.add_argument("--libro", default="Spring Start Here")
    generate.add_argument("--etiqueta", default="spring-start-here")
    generate.add_argument("--idioma", default="English")
    generate.add_argument("--capitulo", default="", help="Prefijo del nombre de la nota, por ejemplo 09")
    generate.add_argument("--lote", type=int, default=DEFAULT_BATCH_SIZE)
    generate.add_argument("--limite", type=int, default=0, help="Máximo de subrayados a procesar en esta ejecución")
    generate.add_argument("--regenerar", action="store_true")
    generate.add_argument("--dry-run", action="store_true", help="Muestra cuánto se enviaría sin llamar a la API")
    send = commands.add_parser("enviar", parents=[study, anki_arguments()], help="Envía las tarjetas en preparación a Anki")
    send.add_argument("--mazo", default="Spring Start Here")
    send.add_argument("--libro", default="Spring Start Here")
    send.add_argument("--capitulo", default="")
    commands.add_parser("verificar", parents=[anki_arguments()], help="Comprueba la conexión y los tipos de nota de Anki")
    commands.add_parser("resumen", parents=[study], help="Muestra el avance")
    update = commands.add_parser("actualizar-codigo", parents=[study, anki_arguments()], help="Añade un ejemplo Java a notas ya enviadas, sin borrarlas")
    update.add_argument("--modelo", default=os.environ.get("OPENAI_MODEL"), help="Modelo de OpenAI (o variable OPENAI_MODEL)")
    update.add_argument("--libro", default="Spring Start Here")
    update.add_argument("--mazo", default="Spring Start Here")
    update.add_argument("--query", default="", help="Filtro extra de Anki, además del mazo")
    update.add_argument("--limite", type=int, default=0, help="Máximo de candidatas a actualizar")
    update.add_argument("--dry-run", action="store_true", help="Muestra el antes y el después sin modificar Anki")
    update.add_argument("--coleccion", type=Path, default=None, help="Ruta de collection.anki2 para el backup")
    return parser


def run_generate(options, transport):
    api_key = os.environ.get("OPENAI_API_KEY")
    if not options.dry_run and (not api_key or not options.modelo):
        raise SystemExit("Define la variable OPENAI_API_KEY y el modelo (--modelo o OPENAI_MODEL)")
    highlights = load_highlights(options.estudio / HIGHLIGHTS_FILE)
    state = StateStore(options.estudio / STATE_FILE)
    generator_options = GenerationOptions(options.libro, options.etiqueta, options.idioma, options.lote, options.regenerar, options.capitulo, options.limite, options.dry_run)
    llm = OpenAiClient(transport, api_key, options.modelo)
    report = CardGenerator(llm, PromptTemplate.from_file(), state, CardStaging(options.estudio), generator_options).run(highlights)
    print(f"Subrayados seleccionados: {report.selected} | lotes: {report.batches} | tarjetas nuevas: {report.cards} | omitidos: {report.skipped} | sin respuesta: {report.unanswered}")
    print(f"Tamaño enviado al modelo: ~{report.estimated_tokens} tokens de entrada")
    for reason in sorted(set(report.rejected)):
        print(f"  rechazada ({report.rejected.count(reason)}): {reason}")


def run_send(options, transport):
    state = StateStore(options.estudio / STATE_FILE)
    if state.recovered:
        state.save()
    staging = CardStaging(options.estudio)
    cards = [card for note in staging.notes() if note.startswith(options.capitulo) for card in staging.load(note)]
    vault = options.estudio.resolve().parent.name
    sender = AnkiSender(AnkiClient(transport, options.anki_url, options.anki_key), CardFormatter(options.libro, vault), state)
    report = sender.send(cards, options.mazo, models_from(options))
    print(f"Enviadas: {report.sent} | duplicadas: {report.duplicates} | con error: {len(report.failed)}")
    for front, message in report.failed:
        print(f"  error en '{front}': {message}")
    if report.sent:
        refresh_iphone_voice(options.anki_url)


def run_update_code(options, transport):
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key or not options.modelo:
        raise SystemExit("Define la variable OPENAI_API_KEY y el modelo (--modelo o OPENAI_MODEL)")
    roots = study_roots(options.estudio)
    if not roots:
        raise SystemExit("No encuentro Estudio ni Estudio_Kindle")
    vault = roots[0].parent.name
    collection = options.coleccion or default_collection()
    updater = CodeCardUpdater(
        OpenAiClient(transport, api_key, options.modelo),
        AnkiClient(transport, options.anki_url, options.anki_key),
        CardFormatter(options.libro, vault),
        models_from(options),
        options.dry_run,
        options.limite,
        options.mazo,
        options.query,
        vault=roots[0].parent,
    )
    backup = None if options.dry_run or collection is None else (lambda: backup_collection(collection))
    if not options.dry_run and collection is None:
        raise SystemExit("No encuentro collection.anki2 para hacer el backup. Pasa --coleccion.")
    report = updater.run(roots, backup)
    print(f"Candidatas: {report['found']} | actualizadas: {report['updated']} | omitidas: {report['skipped']}")
    if report["updated"]:
        refresh_iphone_voice(options.anki_url)


def refresh_iphone_voice(anki_url):
    try:
        from generar_voz_iphone import generate
        voice = generate(anki_url)
        print(f"Audio para iPhone: {voice['created']} nuevos, {voice['skipped']} ya estaban")
    except Exception as error:
        print(f"No pude generar el audio de iPhone: {error}")


def run_verify(options, transport):
    problems = AnkiVerifier(AnkiClient(transport, options.anki_url, options.anki_key)).problems(models_from(options))
    print("Anki listo para recibir tarjetas." if not problems else "\n".join(problems))
    return 0 if not problems else 1


def main(argv=None, transport=None):
    options = build_parser().parse_args(argv)
    transport = transport or UrllibTransport()
    try:
        if options.comando == "generar":
            run_generate(options, transport)
        elif options.comando == "enviar":
            run_send(options, transport)
        elif options.comando == "verificar":
            return run_verify(options, transport)
        elif options.comando == "actualizar-codigo":
            run_update_code(options, transport)
        else:
            highlights = load_highlights(options.estudio / HIGHLIGHTS_FILE)
            print(StudySummary().render(highlights, StateStore(options.estudio / STATE_FILE), CardStaging(options.estudio)))
    except (LlmError, AnkiError, StateError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
