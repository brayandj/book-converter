import html
import re
from dataclasses import dataclass

BLOCK_ID = re.compile(r"^\^[A-Za-z0-9_-]+\s*$")
TRAILING_BLOCK_ID = re.compile(r"(?<=\s)\^[A-Za-z0-9_-]+\s*$")
BLOCK_WIKILINK = re.compile(r"\[\[[^\]|#]*#\^[^\]|]+(?:\|([^\]]*))?\]\]")
FENCE = "```"
FRONTMATTER_DELIMITER = "---"
PAGE_HEADING = re.compile(r"^###### (?:Página|Page) \d+$")
NAVIGATION_LINE = re.compile(r"^\[\[.*\]\]( · \[\[.*\]\])*$")
HEADING = re.compile(r"^#{1,6}\s+(.*)$")
LIST_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
WIKILINK = re.compile(r"\[\[([^\]|]*)\|?([^\]]*)\]\]")
MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
HTML_TAG = re.compile(r"<[^>]+>")
URL = re.compile(r"https?://[^\s\x00]+")
CODE_SPAN = re.compile(r"`([^`]+)`")
CODE_SLOT = re.compile(r"\x00(\d+)\x00")
EMPHASIS = re.compile(r"\*\*|__|`|(?<!\w)\*(?!\s)|(?<!\s)\*(?!\w)|(?<!\w)_|_(?!\w)")
HIGHLIGHT = re.compile(r"==(?=\S)(.+?)(?<=\S)==")
EMOJI = r"\U0001F000-\U0001FAFF\u203C\u2049\u2139\u231A\u231B\u23E9-\u23FA\u2600-\u27BF\u2B00-\u2BFF\u20E3\uFE0F\u200D"
LEADING_EMOJI = re.compile(rf"^[{EMOJI}\s]+")
# An emoji that opens a highlight marks its colour. Any other emoji inside a sentence is content.
HIGHLIGHT_EMOJI = re.compile(rf"(==[*_]*)[{EMOJI}]+\s*")
ESCAPED_CHARACTER = re.compile(r"\\([\\`*_{}\[\]()#+\-.!<>|])")
SPACES = re.compile(r"\s+")
RULE = re.compile(r"^-{3,}$")
TABLE_SEPARATOR_CELL = re.compile(r"^[-: ]*$")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
MAXIMUM_CHUNK_LENGTH = 2500


@dataclass(frozen=True)
class SpokenParagraph:
    text: str
    line: int


@dataclass(frozen=True)
class Chunk:
    paragraphs: tuple

    @property
    def text(self):
        return "\n".join(paragraph.text for paragraph in self.paragraphs)


class SpeechTextBuilder:
    def __init__(self, code_announcement="Code example.", link_announcement="link"):
        self._code_announcement = code_announcement
        self._link_announcement = link_announcement

    def paragraphs(self, lines):
        spoken = []
        inside_code = False
        inside_table = False
        body_start = self._frontmatter_length(lines)
        for number, line in enumerate(lines[body_start:], body_start):
            if line.lstrip().startswith(FENCE):
                if not inside_code:
                    spoken.append(SpokenParagraph(self._code_announcement, number))
                inside_code = not inside_code
            elif inside_code:
                continue
            elif line.startswith("<table"):
                inside_table = True
            elif inside_table:
                inside_table = "</table>" not in line
            else:
                text = self._speakable(line)
                if text:
                    spoken.append(SpokenParagraph(text, number))
        return spoken

    def chunks(self, paragraphs):
        chunks = []
        current = []
        length = 0
        for paragraph in paragraphs:
            for piece in self._pieces(paragraph):
                if current and length + len(piece.text) + 1 > MAXIMUM_CHUNK_LENGTH:
                    chunks.append(Chunk(tuple(current)))
                    current = []
                    length = 0
                current.append(piece)
                length += len(piece.text) + 1
        if current:
            chunks.append(Chunk(tuple(current)))
        return chunks

    def _frontmatter_length(self, lines):
        # Obsidian treats `---` as properties only on the first line of a note; elsewhere it is a rule.
        if not lines or lines[0].lstrip("\ufeff").rstrip() != FRONTMATTER_DELIMITER:
            return 0
        for number, line in enumerate(lines[1:], 1):
            if line.rstrip() == FRONTMATTER_DELIMITER:
                return number + 1
        return 0

    def _pieces(self, paragraph):
        if len(paragraph.text) <= MAXIMUM_CHUNK_LENGTH:
            return [paragraph]
        pieces = []
        current = ""
        for sentence in SENTENCE_END.split(paragraph.text):
            if current and len(current) + len(sentence) + 1 > MAXIMUM_CHUNK_LENGTH:
                pieces.append(SpokenParagraph(current, paragraph.line))
                current = ""
            current = f"{current} {sentence}".strip()
        if current:
            pieces.append(SpokenParagraph(current, paragraph.line))
        return pieces

    def _table_row_as_text(self, line):
        stripped = line.strip()
        if not stripped.startswith("|"):
            return line
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(TABLE_SEPARATOR_CELL.match(cell) for cell in cells):
            return ""
        return ", ".join(cell for cell in cells if cell)

    def _speakable(self, line):
        line = TRAILING_BLOCK_ID.sub("", line)
        # Before the navigation check, which would otherwise drop a line that is only a block link.
        line = BLOCK_WIKILINK.sub(lambda match: (match.group(1) or "").strip(), line)
        stripped = line.strip()
        if (
            not stripped
            or BLOCK_ID.match(stripped)
            or PAGE_HEADING.match(line)
            or NAVIGATION_LINE.match(line)
            or RULE.match(stripped)
        ):
            return ""
        heading = HEADING.match(line)
        text = heading.group(1) if heading else self._table_row_as_text(line)
        if not text.strip():
            return ""
        # Inline code is shown literally, so its `<tags>`, `==` and `_` are not markup.
        code_spans = []

        def set_aside(match):
            code_spans.append(match.group(1))
            return f"\x00{len(code_spans) - 1}\x00"

        text = CODE_SPAN.sub(set_aside, text)
        text = IMAGE.sub("", text)
        text = WIKILINK.sub(lambda match: match.group(2) or match.group(1), text)
        text = MARKDOWN_LINK.sub(r"\1", text)
        text = URL.sub(self._link_announcement, HTML_TAG.sub("", text))
        text = ESCAPED_CHARACTER.sub(r"\1", html.unescape(LIST_MARKER.sub("", text)))
        text = HIGHLIGHT_EMOJI.sub(r"\1", text)
        text = HIGHLIGHT.sub(r"\1", text)          # quita == ... == dejando el texto interior
        text = LEADING_EMOJI.sub("", text)         # quita cualquier emoji inicial (🟠🟢🟡…)
        text = EMPHASIS.sub("", text)
        text = CODE_SLOT.sub(lambda match: URL.sub(self._link_announcement, code_spans[int(match.group(1))]), text)
        text = SPACES.sub(" ", text).strip()
        if heading and text and text[-1] not in ".!?:":
            text += "."
        return text
