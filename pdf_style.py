"""Learns the fonts, sizes and colours of one PDF so the notes can reuse them."""

from collections import Counter
from dataclasses import dataclass

from pdf_lines import page_lines

MANNING_FONTS = ("FranklinGothic", "NewBaskerville")
MONOSPACE = ("Courier", "Consolas", "Mono", "Menlo", "Inconsolata", "LiberationMono", "mplus1mn", "SourceCode")
INK = {0x000000, 0x262626, 0x333333, 0xFFFFFF}


@dataclass(frozen=True)
class BookStyle:
    manning: bool
    body_font: str
    body_size: float
    heading_font: str
    heading_size: float
    heading_color: int
    caption_font: str
    caption_size: float
    caption_color: int
    code_font: str
    title_size: float
    title_font: str

    def css(self):
        heading = _family(self.heading_font)
        body = _family(self.body_font)
        code = _family(self.code_font)
        color = f"#{self.heading_color:06X}"
        caption = f"#{self.caption_color:06X}"
        return "\n".join([
            "/* Fonts, sizes and colours read from this book's PDF. */",
            ".markdown-preview-view, .markdown-rendered, .markdown-source-view {",
            f"  font-family: {body};",
            "}",
            ".markdown-preview-view h1, .markdown-preview-view h2, .markdown-preview-view h3,",
            ".markdown-preview-view h4, .markdown-rendered h1, .markdown-rendered h2,",
            ".markdown-rendered h3, .markdown-rendered h4 {",
            f"  font-family: {heading};",
            f"  color: {color};",
            "}",
            ".markdown-preview-view code, .markdown-rendered code {",
            f"  font-family: {code};",
            "}",
            f".book-caption {{ color: {caption}; }}",
            "",
        ])


DEFAULT_STYLE = BookStyle(
    True, "NewBaskerville-Roman", 10.0, "FranklinGothic-DemiItal", 12.5, 0x476B85,
    "FranklinGothic-Demi", 8.0, 0x656565, "Courier", 24.0, "NewBaskerville-Italic",
)

_CURRENT = DEFAULT_STYLE


def current_style():
    return _CURRENT


def use_style(style):
    global _CURRENT
    _CURRENT = style


def learn_style(document):
    body = Counter()
    accents = Counter()
    accent_fonts = Counter()
    code_fonts = Counter()
    title_sizes = Counter()
    title_fonts = Counter()
    manning = 0
    lines = 0
    for page in document:
        for line in page_lines(page):
            text = line.text.strip()
            if not text:
                continue
            lines += 1
            first = line.first
            if first.font.startswith(MANNING_FONTS):
                manning += 1
            if _mono(first.font):
                code_fonts[first.font] += 1
            if len(text) >= 40 and first.color in INK and not _mono(first.font):
                body[(first.font, first.size)] += 1
            # Body-size colour is often a cross-reference, not the heading face.
            if first.color not in INK and first.size >= 10 and len(text) <= 90:
                accents[first.color] += 1
                accent_fonts[(first.font, first.size, first.color)] += 1
            if first.size >= 18:
                title_sizes[first.size] += 1
                title_fonts[first.font] += 1
    body_font, body_size = body.most_common(1)[0][0] if body else ("serif", 10.0)
    heading_color = accents.most_common(1)[0][0] if accents else 0x000000
    heading_choices = [
        (font, size) for (font, size, color), _count in accent_fonts.most_common()
        if color == heading_color and size >= body_size + 1.5
    ]
    if heading_choices:
        heading_font, heading_size = heading_choices[0]
    else:
        heading_font, heading_size, heading_color = _heading_from_size(document, body_font, body_size)
    caption_colors = Counter()
    for page in document:
        for line in page_lines(page):
            text = line.text.strip()
            first = line.first
            if text.startswith(("Figure ", "Table ")) and (
                "Ital" in first.font or first.font.endswith("It") or first.size <= body_size - 0.5
            ):
                caption_colors[first.color] += 1
    caption_color = caption_colors.most_common(1)[0][0] if caption_colors else 0x656565
    code_font = code_fonts.most_common(1)[0][0] if code_fonts else "Courier"
    title_size = title_sizes.most_common(1)[0][0] if title_sizes else heading_size
    title_font = title_fonts.most_common(1)[0][0] if title_fonts else heading_font
    return BookStyle(
        manning > lines * 0.15,
        body_font, body_size, heading_font, heading_size, heading_color,
        heading_font, max(body_size - 2, 8.0), caption_color, code_font, title_size, title_font,
    )


def _heading_from_size(document, body_font, body_size):
    """When headings are the same colour as the text, take the larger face used for short lines."""
    choices = Counter()
    colors = Counter()
    for page in document:
        for line in page_lines(page):
            text = line.text.strip()
            first = line.first
            if not text or _mono(first.font) or len(text) > 80:
                continue
            if first.size >= body_size + 2 and first.font != body_font:
                choices[(first.font, first.size)] += 1
                colors[first.color] += 1
    if not choices:
        return body_font, body_size, 0x000000
    font, size = choices.most_common(1)[0][0]
    return font, size, colors.most_common(1)[0][0]


def is_monospace(font):
    return _mono(font)


def _mono(font):
    return any(name.lower() in font.lower() for name in MONOSPACE)


def _family(font):
    clean = font.replace('"', "")
    return f'"{clean}", serif'
