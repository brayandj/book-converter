import re
from dataclasses import dataclass

from text_normalization import normalize

IMAGE_MARKUP = re.compile(r"!\[[^\]]*\]\([^)]*\)")
HTML_TAG = re.compile(r"<[^>]+>")
LINK_TARGET = re.compile(r"\]\([^)]*\)")
FENCE = "```"
CAPTION_PREFIX_LENGTH = 40
FIGURE_FOLDER = "imagenes/figuras"


def figure_image_path(label):
    return f"{FIGURE_FOLDER}/figura-{label.replace('.', '-')}.png"


ANCHOR_LENGTH = 40


@dataclass(frozen=True)
class ReplacementResult:
    lines: list
    placed: list


@dataclass(frozen=True)
class Placement:
    index: int
    figure: object
    by_caption: bool


class FigureReplacer:
    def replace(self, lines, figures):
        placements = self._locate(lines, figures)
        for placement in reversed(placements):
            if placement.by_caption:
                self._replace_one(lines, placement.index, placement.figure)
            else:
                self._insert_after(lines, placement.index, placement.figure)
        return ReplacementResult(lines, [placement.figure for placement in placements])

    def _locate(self, lines, figures):
        placements = []
        cursor = 0
        for figure in figures:
            needle = normalize(figure.caption)[:CAPTION_PREFIX_LENGTH]
            index = self._find_line_starting_with(lines, needle, cursor)
            by_caption = index is not None
            if not by_caption:
                index = self._find_line_ending_with(lines, normalize(figure.anchor)[-ANCHOR_LENGTH:], cursor)
            if index is not None:
                placements.append(Placement(index, figure, by_caption))
                cursor = index + 1
        return placements

    def _find_line_ending_with(self, lines, anchor, cursor):
        if len(anchor) < ANCHOR_LENGTH:
            return None
        inside_fence = False
        for index in range(len(lines)):
            if lines[index].startswith(FENCE):
                inside_fence = not inside_fence
            if index >= cursor and not inside_fence and anchor in self._text_of(lines[index]):
                return index
        return None

    def _insert_after(self, lines, index, figure):
        image = f"![Figure {figure.label}]({figure_image_path(figure.file_label)})"
        lines[index + 1:index + 1] = ["", image, "", " ".join(figure.caption.split()), ""]

    def _find_line_starting_with(self, lines, needle, cursor):
        inside_fence = False
        for index in range(len(lines)):
            if lines[index].startswith(FENCE):
                inside_fence = not inside_fence
            if index >= cursor and not inside_fence and self._text_of(lines[index]).startswith(needle):
                return index
        return None

    def _text_of(self, line):
        return normalize(HTML_TAG.sub("", IMAGE_MARKUP.sub("", line)))

    def _replace_one(self, lines, caption_index, figure):
        figure_text = normalize(figure.text)
        caption_text = normalize(figure.caption)
        start = self._scan_backward(lines, caption_index, figure_text)
        end = self._scan_forward(lines, caption_index, figure_text, caption_text)
        image = f"![Figure {figure.label}]({figure_image_path(figure.file_label)})"
        caption = IMAGE_MARKUP.sub("", lines[caption_index]).strip()
        continuation = self._caption_continuation(lines, caption_index, end, figure_text, caption_text)
        lines[start:end + 1] = ["", image, "", " ".join([caption] + continuation), ""]

    def _caption_continuation(self, lines, caption_index, end, figure_text, caption_text):
        fragments = []
        for line in lines[caption_index + 1:end + 1]:
            stripped = HTML_TAG.sub("", IMAGE_MARKUP.sub("", line)).strip()
            text = normalize(stripped)
            if text and text in caption_text and text not in figure_text:
                fragments.append(stripped)
        return fragments

    def _scan_backward(self, lines, caption_index, figure_text):
        start = caption_index
        index = caption_index - 1
        while index >= 0:
            line = lines[index]
            if not line.strip():
                index -= 1
            elif line.startswith(FENCE):
                opening = self._opening_fence(lines, index)
                if opening is None or not self._fits(lines[opening + 1:index], figure_text):
                    break
                start = opening
                index = opening - 1
            elif self._belongs_to_figure(line, figure_text):
                start = index
                index -= 1
            else:
                break
        return start

    def _scan_forward(self, lines, caption_index, figure_text, caption_text):
        end = caption_index
        index = caption_index + 1
        while index < len(lines):
            line = lines[index]
            if not line.strip():
                index += 1
            elif line.startswith(FENCE):
                closing = self._closing_fence(lines, index)
                if closing is None or not self._fits(lines[index + 1:closing], figure_text):
                    break
                end = closing
                index = closing + 1
            elif self._belongs_to_figure(line, figure_text) or self._belongs_to_figure(line, caption_text):
                end = index
                index += 1
            else:
                break
        return end

    def _opening_fence(self, lines, closing_index):
        for index in range(closing_index - 1, -1, -1):
            if lines[index].startswith(FENCE):
                return index
        return None

    def _closing_fence(self, lines, opening_index):
        for index in range(opening_index + 1, len(lines)):
            if lines[index].startswith(FENCE):
                return index
        return None

    def _fits(self, code_lines, figure_text):
        return normalize("".join(code_lines)) in figure_text

    def _belongs_to_figure(self, line, figure_text):
        if FIGURE_FOLDER in line:
            return False
        stripped = LINK_TARGET.sub("]", HTML_TAG.sub("", IMAGE_MARKUP.sub("", line)))
        text = normalize(stripped)
        return text == "" or text in figure_text
