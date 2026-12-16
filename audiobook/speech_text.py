import html
import re

FENCE = "```"
PAGE_HEADING = re.compile(r"^###### Página \d+$")
NAVIGATION_LINE = re.compile(r"^\[\[.*\]\]( · \[\[.*\]\])*$")
HEADING = re.compile(r"^#{1,6}\s+(.*)$")
LIST_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
WIKILINK = re.compile(r"\[\[([^\]|]*)\|?([^\]]*)\]\]")
MARKDOWN_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
HTML_TAG = re.compile(r"<[^>]+>")
URL = re.compile(r"https?://\S+")
EMPHASIS = re.compile(r"\*\*|__|`|(?<!\w)\*|\*(?!\w)|(?<!\w)_|_(?!\w)")
ESCAPED_CHARACTER = re.compile(r"\\([\\`*_{}\[\]()#+\-.!<>|])")
SPACES = re.compile(r"\s+")
RULE = re.compile(r"^-{3,}$")
MAXIMUM_CHUNK_LENGTH = 2500
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


class SpeechTextBuilder:
    def __init__(self, code_announcement="Code example.", link_announcement="link"):
        self._code_announcement = code_announcement
        self._link_announcement = link_announcement

    def paragraphs(self, lines):
        spoken = []
        inside_code = False
        inside_table = False
        for line in lines:
            if line.startswith(FENCE):
                if not inside_code:
                    spoken.append(self._code_announcement)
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
                    spoken.append(text)
        return spoken

    def chunks(self, paragraphs):
        chunks = []
        current = ""
        for paragraph in paragraphs:
            for piece in self._pieces(paragraph):
                if current and len(current) + len(piece) + 1 > MAXIMUM_CHUNK_LENGTH:
                    chunks.append(current)
                    current = ""
                current = f"{current}\n{piece}" if current else piece
        if current:
            chunks.append(current)
        return chunks

    def _pieces(self, paragraph):
        if len(paragraph) <= MAXIMUM_CHUNK_LENGTH:
            return [paragraph]
        pieces = []
        current = ""
        for sentence in SENTENCE_END.split(paragraph):
            if current and len(current) + len(sentence) + 1 > MAXIMUM_CHUNK_LENGTH:
                pieces.append(current)
                current = ""
            current = f"{current} {sentence}".strip()
        return pieces + [current] if current else pieces

    def _speakable(self, line):
        if not line.strip() or PAGE_HEADING.match(line) or NAVIGATION_LINE.match(line) or RULE.match(line.strip()):
            return ""
        heading = HEADING.match(line)
        text = heading.group(1) if heading else line
        text = IMAGE.sub("", text)
        text = WIKILINK.sub(lambda match: match.group(2) or match.group(1), text)
        text = MARKDOWN_LINK.sub(r"\1", text)
        text = URL.sub(self._link_announcement, HTML_TAG.sub("", text))
        text = ESCAPED_CHARACTER.sub(r"\1", html.unescape(LIST_MARKER.sub("", text)))
        text = SPACES.sub(" ", EMPHASIS.sub("", text)).strip()
        if heading and text and text[-1] not in ".!?:":
            text += "."
        return text
