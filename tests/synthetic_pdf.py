"""Made-up lines, pages and books for the tests. No text comes from a real book."""

import pymupdf

from pdf_lines import Line, Span

BODY = "NewBaskerville-Roman"
DEMI = "FranklinGothic-Demi"
BOOK = "FranklinGothic-Book"


def span(text, font=BODY, size=10.0, color=0, x=93.2, width=None):
    return Span(text, font, size, color, x, x + (width if width is not None else len(text) * size * 0.5))


def line(*spans, y=100.0):
    size = max(item.size for item in spans)
    return Line(spans[0].x0, spans[-1].x1, y - size * 0.8, y + size * 0.2, y, tuple(spans))


def text_line(text, font=BODY, size=10.0, color=0, x=93.2, y=100.0, width=None):
    return line(span(text, font, size, color, x, width), y=y)


def code_line(text, x=93.2, y=100.0):
    return text_line(text, "Courier", 8.0, 0x262626, x, y, width=len(text) * 4.8)


class FakePage:
    """The parts of a PyMuPDF page that the layout code reads."""

    def __init__(self, drawings=(), images=(), lines=(), number=0):
        self.number = number
        self.rect = pymupdf.Rect(0, 0, 531, 666)
        self._drawings = [{"rect": pymupdf.Rect(rect)} for rect in drawings]
        self._images = [{"bbox": rect} for rect in images]
        self._lines = lines

    def get_drawings(self):
        return self._drawings

    def get_image_info(self):
        return self._images

    def get_text(self, _kind):
        return {"blocks": [{"type": 0, "lines": [self._raw(item) for item in self._lines]}]}

    def _raw(self, item):
        spans = [
            {
                "text": part.text, "font": part.font, "size": part.size, "color": part.color,
                "bbox": (part.x0, item.y0, part.x1, item.y1), "origin": (part.x0, item.baseline),
            }
            for part in item.spans
        ]
        return {"spans": spans, "bbox": (item.x0, item.y0, item.x1, item.y1)}


PAGE_COUNT = 8


def write_book(path, with_outline=True):
    """A tiny book: cover, preface, one chapter on two pages, an appendix and an index."""
    document = pymupdf.open()
    for number in range(PAGE_COUNT):
        page = document.new_page(width=531, height=666)
        if number:
            page.insert_text((460, 30), str(number), fontname="tiro", fontsize=9)

    def write(page_index, x, y, text, font="tiro", size=10):
        document[page_index].insert_text((x, y), text, fontname=font, fontsize=size)

    def margin(page_index):
        return 93.2 if page_index % 2 == 0 else 102.2

    write(0, 100, 200, "Imaginary Book", size=24)
    write(1, margin(1), 80, "This preface was written for a test.")
    write(2, margin(2), 80, "A greeter says hello to whoever asks for it.")
    for row, code in enumerate(["public class Greeter {", "  String greet() {", '    return "hi";', "  }", "}"]):
        write(2, margin(2), 110 + row * 10, code, font="cour", size=8)
    write(3, margin(3), 80, "The settings file keeps the port number:")
    for row, code in enumerate(["server:", "  port: 8080"]):
        write(3, margin(3), 110 + row * 10, code, font="cour", size=8)
    write(4, margin(4), 80, "The appendix explains how to install the greeter.")
    write(5, margin(5) - 36, 80, "G", size=10)
    write(5, margin(5) - 36, 95, "greeter 2, 3", size=9)
    write(5, margin(5) - 36, 107, "port 3", size=9)
    if with_outline:
        document.set_toc([
            [1, "preface", 2],
            [1, "Part 1\u2014Basics", 3],
            [2, "1 First steps", 3],
            [3, "1.1 Settings", 4],
            [1, "Appendix\u2014Installing", 5],
            [1, "index", 6],
        ])
    document.set_metadata({"title": "Imaginary Book", "author": "Nobody Real"})
    document.save(path)
    document.close()
