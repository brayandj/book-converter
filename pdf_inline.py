"""Turns the styled spans of a PDF paragraph into one line of Markdown."""

import re
from collections import Counter

WORD = re.compile(r"[A-Za-z]+(?:[-'’][A-Za-z]+)*")
TRAILING_WORD = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*-$")
LEADING_WORD = re.compile(r"^[A-Za-z]+")
SPLIT_URL_SCHEME = re.compile(r"(?<=:)/ /")
URL_DOT_GAP = re.compile(r"(https?://[^\s]+)\s+\.([A-Za-z0-9])")
# The PDF text layer writes a wrapped scheme as "http:/ /", and clean() joins it later.
URL_OPEN = re.compile(r"https?:/\s*/\S+$")
URL_QUERY_NEXT = re.compile(r"^[A-Za-z][A-Za-z0-9_]*=|^[A-Za-z][A-Za-z0-9]*\+")
MARKDOWN_SPECIALS = re.compile(r"([\\*\[\]$]|<(?=[A-Za-z/!])|==)")
NO_SPACE_AFTER = ("—", "/")
PARTICLES = ("in", "on", "off", "out", "up")
URL_AT_END = re.compile(r"https?://\S+$")
MEMBER_ACCESS = re.compile(r"^\.[A-Za-z]")
DROP_CAP_SIZE = 20.0
SUPERSCRIPT_SIZE = 7.0
SMALL_CAPITAL_SIZE = 7.6


def clean(text):
    text = text.replace("\u2010", "-").replace("\u2011", "-").replace("\u00ad", "")
    text = SPLIT_URL_SCHEME.sub("//", text.replace("\u00ad", "").replace("\u00a0", " "))
    return URL_DOT_GAP.sub(r"\1.\2", text)


class Vocabulary:
    def __init__(self, texts=()):
        self._words = Counter()
        self._standalone = Counter()
        lines = list(texts)
        for text in lines:
            self._words.update(word.lower() for word in WORD.findall(text))
        for index, text in enumerate(lines):
            tokens = re.findall(r"[A-Za-z]+", text)
            # A fragment at a line-end hyphen is not a whole word.
            if text.rstrip().endswith("-") and tokens:
                tokens = tokens[:-1]
            if index and lines[index - 1].rstrip().endswith("-") and tokens:
                tokens = tokens[1:]
            self._standalone.update(token.lower() for token in tokens)

    def joins_without_hyphen(self, head, tail, more_follows=False):
        """Whether `head-` at the end of a line and `tail` at the start of the next are one word.

        `more_follows` says that `tail` is itself followed by a hyphen, as in `chicken-|and-egg`.
        """
        joined = self._words[(head + tail).lower()]
        hyphenated = self._words[f"{head}-{tail}".lower()]
        if joined or hyphenated:
            return joined >= hyphenated
        if "-" in head or more_follows or (head.endswith("ed") and tail in PARTICLES):
            return False
        last_part = head.split("-")[-1]
        # Rare compounds such as "human-readable" never appear unsplit, and one side may be rare.
        # Keep the hyphen when both sides are whole words elsewhere and the glued form is not.
        if (
            self._standalone[last_part.lower()]
            and self._standalone[tail.lower()]
            and not self._standalone[(last_part + tail).lower()]
            and len(last_part) > 3
            and len(tail) > 3
        ):
            return False
        both_are_words = self._words[last_part.lower()] > 2 and self._words[tail.lower()] > 2
        return not (both_are_words and len(last_part) > 3 and len(tail) > 3)

    def rejoins_split_word(self, head_text, tail):
        """Join `cus` and `tomer` when the line break split one word and left no hyphen."""
        match = re.search(r"[A-Za-z]+$", head_text.rstrip())
        if not match or not tail[:1].islower():
            return False
        head = match.group(0)
        joined = (head + tail).lower()
        # The fragment itself is counted as a word, because the line break left no hyphen.
        if self._words[joined] <= self._standalone[head.lower()]:
            return False
        return len(head) <= 4 or len(tail) <= 4


def style_of(span):
    if span.size < SUPERSCRIPT_SIZE and span.text.strip().isdigit():
        return "sup"
    if span.font.startswith("Courier") or "Mono" in span.font:
        return "code"
    bold = "Bold" in span.font
    italic = (
        "Italic" in span.font or "BoldItal" in span.font or span.font.endswith("BookItal")
        or "Ital" in span.font or span.font.endswith("It")
    )
    if bold and italic:
        return "bolditalic"
    if italic:
        return "italic"
    return "bold" if bold else "plain"


def is_small_capital(span):
    """Small capitals are stored as smaller upper-case letters; the full-size ones were typed as capitals."""
    return span.font == "FranklinGothic-Demi" and span.size == SMALL_CAPITAL_SIZE


def line_segments(line):
    segments = []
    previous = None
    for span in line.spans:
        text = span.text.lower() if is_small_capital(span) else span.text
        text = text.replace("\u2010", "-").replace("\u2011", "-")
        if previous is not None and span.x0 - previous.x1 > 1.5 and previous.size < DROP_CAP_SIZE:
            if not previous.text.endswith(" ") and not text.startswith(" "):
                segments.append(("plain", " "))
        segments.append((style_of(span), text))
        previous = span
    return segments


class ParagraphText:
    def __init__(self, vocabulary):
        self._vocabulary = vocabulary

    def segments(self, lines):
        segments = []
        for line in lines:
            incoming = line_segments(line)
            if segments:
                self._join(segments, incoming)
            segments.extend(incoming)
        return segments

    def markdown(self, lines):
        return render(self.segments(lines))

    def plain(self, lines):
        text = "".join(text for _, text in self.segments(lines))
        return " ".join(clean(text).split())

    def _join(self, segments, incoming):
        while segments and not segments[-1][1].strip():
            segments.pop()
        style, text = segments[-1]
        text = text.rstrip()
        segments[-1] = (style, text)
        head_text = "".join(part for _, part in segments[-4:])
        tail_text = "".join(part for _, part in incoming).lstrip()
        if incoming:
            incoming[0] = (incoming[0][0], incoming[0][1].lstrip())
        head = TRAILING_WORD.search(head_text)
        tail = LEADING_WORD.match(tail_text)
        if head and tail:
            more_follows = tail_text[tail.end():].startswith("-")
            if self._vocabulary.joins_without_hyphen(head.group(0)[:-1], tail.group(0), more_follows):
                segments[-1] = (style, text[:-1])
        elif tail and self._vocabulary.rejoins_split_word(head_text, tail.group(0)):
            return
        elif text.endswith("-") or text.endswith(NO_SPACE_AFTER):
            return
        elif URL_AT_END.search(head_text) and tail_text.startswith((".", "/")):
            return
        elif URL_OPEN.search(head_text) and (head_text.endswith("&") or URL_QUERY_NEXT.match(tail_text)):
            # A URL wrapped after "&" or before the next query piece keeps no space.
            return
        elif MEMBER_ACCESS.match(tail_text) and (style == incoming[0][0] == "code" or text.endswith("}")):
            # A dotted name wrapped before one of its dots.
            return
        else:
            segments.append((style if style == incoming[0][0] else "plain", " "))


def render(segments):
    merged = []
    for style, text in segments:
        if merged and (merged[-1][0] == style or not text.strip()):
            merged[-1] = (merged[-1][0], merged[-1][1] + text)
        else:
            merged.append((style, text))
    parts = [_render_run(style, clean(text)) for style, text in merged]
    return re.sub(r" {2,}", " ", "".join(parts)).strip()


def _render_run(style, text):
    core = text.strip()
    if not core:
        return text
    leading = text[: len(text) - len(text.lstrip())]
    trailing = text[len(text.rstrip()):]
    if style == "code":
        fence = "``" if "`" in core else "`"
        return f"{leading}{fence}{core}{fence}{trailing}"
    core = MARKDOWN_SPECIALS.sub(r"\\\1", core)
    wrappers = {"italic": "*", "bold": "**", "bolditalic": "***"}
    if style in wrappers and any(character.isalnum() for character in core):
        core = f"{wrappers[style]}{core}{wrappers[style]}"
    elif style == "sup":
        core = f"<sup>{core}</sup>"
    return f"{leading}{core}{trailing}"
