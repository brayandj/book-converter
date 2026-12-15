from dataclasses import dataclass

from language_detector import detect_language

INDENT_WIDTH = 2
CONTINUATION_INDENT = 4
STATEMENT_TERMINATORS = (";", "{", "}")
MARKUP_LANGUAGES = ("xml", "html")
LANGUAGE_MARKER_PREFIX = "###lang:"
TYPOGRAPHIC_REPLACEMENTS = {
    "\u00a0": " ",
    "\u201c": '"',
    "\u201d": '"',
    "\u2018": "'",
    "\u2019": "'",
    "\t": "  ",
}


@dataclass(frozen=True)
class CodeLine:
    text: str
    left_twips: int
    character_width_twips: int


@dataclass(frozen=True)
class RenderedLine:
    level: int
    text: str
    inside_parentheses: bool


class CodeBlockFormatter:
    def __init__(self, java_splitter, markup_indenter):
        self._java_splitter = java_splitter
        self._markup_indenter = markup_indenter

    def format_block(self, code_lines):
        physical = [(code_line, line) for code_line in code_lines for line in self._physical_lines(code_line.text)]
        language = detect_language([line for _, line in physical])
        if language == "java":
            body = self._format_java([line for _, line in physical])
        elif language in MARKUP_LANGUAGES:
            body = self._markup_indenter.indent([line for _, line in physical])
        else:
            body = self._format_with_source_indentation(physical, code_lines)
        return [LANGUAGE_MARKER_PREFIX + language] + body

    def _format_java(self, physical_lines):
        rendered = []
        depth = 0
        open_parentheses = 0
        for physical_line in physical_lines:
            result = self._java_splitter.split(physical_line, open_parentheses)
            open_parentheses = result.open_parentheses
            rendered.extend(
                RenderedLine(depth + line.level, line.text, line.inside_parentheses)
                for line in result.lines
            )
            depth += result.depth_change
        return self._indent_by_structure(rendered)

    def _indent_by_structure(self, rendered):
        if not rendered:
            return []
        minimum_level = min(line.level for line in rendered)
        indented = []
        previous = None
        for line in rendered:
            extra = CONTINUATION_INDENT if self._is_continuation(line, previous) else 0
            indent = INDENT_WIDTH * (line.level - minimum_level) + extra
            indented.append(" " * indent + line.text)
            previous = line
        return indented

    def _is_continuation(self, line, previous):
        if previous is None or line.text.startswith("}"):
            return False
        if line.inside_parentheses:
            return True
        if previous.text.endswith(STATEMENT_TERMINATORS) or previous.text.startswith("//"):
            return False
        return not self._is_annotation_line(previous)

    def _is_annotation_line(self, line):
        return line.text.startswith("@") and not line.inside_parentheses

    def _format_with_source_indentation(self, physical, code_lines):
        base_left = min(line.left_twips for line in code_lines)
        return [
            " " * self._indent_in_spaces(code_line, base_left) + text.strip()
            for code_line, text in physical
        ]

    def _indent_in_spaces(self, code_line, base_left):
        return max(0, round((code_line.left_twips - base_left) / code_line.character_width_twips))

    def _physical_lines(self, text):
        for original, replacement in TYPOGRAPHIC_REPLACEMENTS.items():
            text = text.replace(original, replacement)
        return [line for line in text.split("\n") if line.strip()]
