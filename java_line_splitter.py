import re
from dataclasses import dataclass

CONTINUATION_AFTER_BRACE = re.compile(r"(else|catch|finally|while)\b|[,;).\]]")
COMMENT_RESUME = re.compile(r"\s(?=@[A-Z]\w*|(?:public|private|protected)\s)")
ANNOTATION_NAME = re.compile(r"@\w+(?:\.\w+)*")
DECLARATION_START = re.compile(r"(?:public|private|protected|static|final|abstract|class|interface|enum|@[A-Z])\b")
MAX_COMMENT_WORDS_BEFORE_RESUME = 5


@dataclass(frozen=True)
class SplitLine:
    level: int
    text: str
    inside_parentheses: bool


@dataclass(frozen=True)
class SplitResult:
    lines: tuple
    open_parentheses: int
    depth_change: int


class JavaLineSplitter:
    def split(self, text, open_parentheses=0):
        return _Scanner(text, open_parentheses).scan()


class _Scanner:
    def __init__(self, text, open_parentheses):
        self._text = text
        self._position = 0
        self._parentheses = open_parentheses
        self._brace_is_value = []
        self._depth = 0
        self._buffer = ""
        self._buffer_depth = 0
        self._buffer_parentheses = 0
        self._lines = []

    def scan(self):
        while self._position < len(self._text):
            self._consume_next()
        self._flush()
        return SplitResult(tuple(self._lines), self._parentheses, self._depth)

    def _consume_next(self):
        char = self._text[self._position]
        if char in "\"'":
            self._consume_string(char)
        elif self._text.startswith("//", self._position):
            self._consume_line_comment()
        elif char == "@" and self._parentheses == 0 and not self._buffer.strip():
            self._consume_annotation()
        elif char == "(":
            self._parentheses += 1
            self._take(1)
        elif char == ")":
            self._parentheses = max(0, self._parentheses - 1)
            self._take(1)
            if self._parentheses == 0 and self._buffer_parentheses > 0 and self._declaration_follows():
                self._flush()
        elif self._parentheses > 0:
            self._take(1)
        elif char == ";":
            self._take(1)
            self._flush()
        elif char == "{":
            self._open_brace()
        elif char == "}":
            self._close_brace()
        else:
            self._take(1)

    def _declaration_follows(self):
        return bool(DECLARATION_START.match(self._text[self._position:].lstrip()))

    def _take(self, length):
        chunk = self._text[self._position:self._position + length]
        if not self._buffer.strip() and chunk.strip():
            self._buffer_depth = self._depth
            self._buffer_parentheses = self._parentheses
        self._buffer += chunk
        self._position += length

    def _skip(self, length):
        self._position += length

    def _flush(self):
        text = self._buffer.strip()
        if text:
            level = self._buffer_depth - (1 if text.startswith("}") else 0)
            self._lines.append(SplitLine(level, text, self._buffer_parentheses > 0))
        self._buffer = ""

    def _consume_string(self, quote):
        end = self._position + 1
        while end < len(self._text):
            if self._text[end] == "\\":
                end += 2
                continue
            if self._text[end] == quote:
                end += 1
                break
            end += 1
        self._take(min(end, len(self._text)) - self._position)

    def _consume_line_comment(self):
        rest = self._text[self._position:]
        resume = self._find_resume_after_comment(rest)
        if resume is None:
            self._take(len(rest))
            return
        self._take(resume.start())
        self._flush()
        self._skip(resume.end() - resume.start())

    def _find_resume_after_comment(self, comment_and_rest):
        for match in COMMENT_RESUME.finditer(comment_and_rest):
            words_before = len(comment_and_rest[:match.start()].split())
            if words_before <= MAX_COMMENT_WORDS_BEFORE_RESUME:
                return match
        return None

    def _consume_annotation(self):
        name = ANNOTATION_NAME.match(self._text, self._position)
        if name is None:
            self._take(1)
            return
        name_end = name.end()
        if self._text[name_end:name_end + 1] != "(":
            self._take(name_end - self._position)
            self._flush()
            return
        arguments_end = self._end_of_balanced_parentheses(name_end)
        if arguments_end is None:
            self._take(name_end - self._position)
            return
        self._take(arguments_end - self._position)
        self._flush()

    def _end_of_balanced_parentheses(self, opening_index):
        depth = 0
        index = opening_index
        while index < len(self._text):
            char = self._text[index]
            if char in "\"'":
                index = self._end_of_string(index)
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    return index + 1
            index += 1
        return None

    def _end_of_string(self, opening_index):
        quote = self._text[opening_index]
        index = opening_index + 1
        while index < len(self._text):
            if self._text[index] == "\\":
                index += 2
                continue
            if self._text[index] == quote:
                return index + 1
            index += 1
        return len(self._text)

    def _open_brace(self):
        is_value = self._brace_opens_value()
        self._brace_is_value.append(is_value)
        self._take(1)
        if not is_value:
            self._depth += 1
            self._flush()

    def _brace_opens_value(self):
        before = self._buffer.rstrip()
        after = self._text[self._position + 1:].lstrip()
        return before.endswith(("=", "]")) or after.startswith("}")

    def _close_brace(self):
        is_value = self._brace_is_value.pop() if self._brace_is_value else False
        if is_value:
            self._take(1)
            return
        if self._buffer.strip():
            self._flush()
        self._take(1)
        self._depth -= 1
        rest = self._text[self._position:].lstrip()
        if rest and not CONTINUATION_AFTER_BRACE.match(rest):
            self._flush()
