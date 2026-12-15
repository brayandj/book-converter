import re

INDENT_WIDTH = 2
CONTINUATION_INDENT = 4
MARKUP_UNIT = re.compile(r"<[^<>]+>[^<>]*</[^<>]+>|<[^<>]+>")
VOID_ELEMENTS = {"br", "hr", "img", "input", "meta", "link"}
NON_NESTING_PREFIXES = ("<?", "<!")


class MarkupIndenter:
    def indent(self, lines):
        depth = 0
        inside_tag = False
        opens_element = False
        output = []
        for line in lines:
            text = line.strip()
            if inside_tag:
                output.append(" " * (INDENT_WIDTH * depth + CONTINUATION_INDENT) + text)
                inside_tag = ">" not in text
                if not inside_tag and opens_element and not text.endswith("/>"):
                    depth += 1
                continue
            for unit, is_incomplete_tag in self._units(text):
                depth, opens_element, inside_tag = self._place_unit(
                    output, unit, is_incomplete_tag, depth, opens_element
                )
        return output

    def _units(self, text):
        position = 0
        for match in MARKUP_UNIT.finditer(text):
            remainder = text[position:match.start()].strip()
            if remainder:
                yield remainder, False
            yield match.group(), False
            position = match.end()
        tail = text[position:].strip()
        if tail:
            yield tail, tail.startswith("<") and ">" not in tail

    def _place_unit(self, output, unit, is_incomplete_tag, depth, opens_element):
        if is_incomplete_tag:
            output.append(" " * (INDENT_WIDTH * depth) + unit)
            return depth, self._is_nesting_open_tag(unit), True
        if unit.startswith("</"):
            depth = max(0, depth - 1)
            output.append(" " * (INDENT_WIDTH * depth) + unit)
            return depth, opens_element, False
        output.append(" " * (INDENT_WIDTH * depth) + unit)
        if self._is_nesting_open_tag(unit) and MARKUP_UNIT.fullmatch(unit) and "</" not in unit:
            depth += 1
        return depth, opens_element, False

    def _is_nesting_open_tag(self, unit):
        if not unit.startswith("<") or unit.startswith(NON_NESTING_PREFIXES + ("</",)):
            return False
        if unit.endswith("/>"):
            return False
        name = re.match(r"<(\w+)", unit)
        return bool(name) and name.group(1).lower() not in VOID_ELEMENTS
