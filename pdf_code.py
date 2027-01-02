"""Rebuilds a code listing from the position of its lines, so indentation is the printed one."""

import re

from language_detector import detect_language
from pdf_inline import clean

CHARACTER_WIDTH_RATIO = 0.6
LINE_PITCH_RATIO = 1.25
MAXIMUM_BLANK_LINES = 2
WRAP_MARKER = "➥"
TYPOGRAPHIC_REPLACEMENTS = str.maketrans({"\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'", "\t": "  "})
SHELL_START = re.compile(r"^([$%>] |\./mvnw|mvnw|\./gradlew|mvn |curl |http |spring (init|run)|java -|keytool |cf |docker |kubectl |git )")
YAML_KEY = re.compile(r"""^\s*(- )?["']?[A-Za-z_$][\w.\-\[\]/{}*]*["']?:(\s|$)""")
YAML_ITEM = re.compile(r"^\s*(- |#|---$)")
LOG_START = re.compile(r"^(\d{4}-\d{2}-\d{2}[ T]|\d{2}:\d{2}:\d{2}\.\d+|Exception in|Caused by|\s*at [\w.$]+\()")


def layout_code(placed_lines):
    """placed_lines: (line, left margin of its page), in reading order."""
    rows = []
    previous = None
    for line, margin in placed_lines:
        text = _row_text(line, margin)
        if text.lstrip().startswith(WRAP_MARKER) and rows:
            rows[-1] = rows[-1].rstrip() + " " + text.lstrip()[len(WRAP_MARKER):].lstrip()
        else:
            if previous is not None:
                rows.extend([""] * _blank_lines_between(previous, line))
            rows.append(text)
        previous = line
    indents = [len(row) - len(row.lstrip()) for row in rows if row.strip()]
    common = min(indents) if indents else 0
    return [row[common:].rstrip() for row in rows]


def _row_text(line, margin):
    row = ""
    for span in line.spans:
        text = span.text.translate(TYPOGRAPHIC_REPLACEMENTS).replace("\u00a0", " ")
        if not text.strip():
            if row and not row.endswith(" "):
                row += " "
            continue
        width = span.size * CHARACTER_WIDTH_RATIO
        column = max(0, round((span.x0 - margin) / width))
        if column > len(row):
            row += " " * (column - len(row))
        elif row and not row.endswith(" ") and text.startswith(WRAP_MARKER):
            row += " "
        row += text.rstrip() if span is line.spans[-1] else text
    return clean(row)


def _blank_lines_between(previous, line):
    pitch = max(span.size for span in line.spans) * LINE_PITCH_RATIO
    gap = line.baseline - previous.baseline
    if gap <= 0:
        return 0
    return min(MAXIMUM_BLANK_LINES, max(0, round(gap / pitch) - 1))


def language_of(rows):
    filled = [row for row in rows if row.strip()]
    if not filled:
        return "text"
    first = filled[0].strip()
    if SHELL_START.match(first):
        return "bash"
    if LOG_START.match(first):
        return "text"
    if _looks_like_yaml(filled):
        return "yaml"
    language = detect_language(filled)
    if language == "xml" and any("th:" in row for row in filled):
        return "html"
    return language


def _looks_like_yaml(rows):
    content = [row for row in rows if not YAML_ITEM.match(row) or YAML_KEY.match(row)]
    if not content or not YAML_KEY.match(content[0]):
        return False
    if any(row.rstrip().endswith((";", "{", "(", ",")) for row in content):
        return False
    return sum(bool(YAML_KEY.match(row)) for row in content) * 2 >= len(content)
