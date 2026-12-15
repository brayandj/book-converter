import re
import zipfile

from lxml import etree

from accent_spans import ACCENT_RUN_COLOR, CLOSE_TOKEN, OPEN_TOKEN
from code_block_formatter import CodeBlockFormatter, CodeLine
from java_line_splitter import JavaLineSplitter
from markup_indenter import MarkupIndenter

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"
NAMESPACES = {
    "w": WORD_NS,
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
}
CONTAINER_TAGS = ("body", "tc", "txbxContent", "sdtContent")
MONOSPACE_FONT = "Courier New"
MINIMUM_MONOSPACE_RATIO = 0.6
MINIMUM_BOLD_RATIO = 0.8
MAXIMUM_NOTE_LENGTH = 240
MAXIMUM_NOTES_INSIDE_BLOCK = 6
MINIMUM_PICTURE_SIDE_EMU = 500000
DEFAULT_CHARACTER_WIDTH_TWIPS = 96
TWIPS_PER_HALF_POINT = 6
CODE_STYLE_ID = "SourceCode"
INLINE_CODE_STYLE_ID = "VerbatimChar"
LISTING_TITLE = re.compile(r"^\s*Listing\s+\d+\.\d+")
STYLE_DEFINITIONS = (
    (CODE_STYLE_ID, "paragraph", "Source Code"),
    (INLINE_CODE_STYLE_ID, "character", "Verbatim Char"),
)


def qualified(tag):
    return f"{{{WORD_NS}}}{tag}"


class Paragraph:
    RUN_PATHS = "./w:r | ./w:hyperlink/w:r | ./w:ins/w:r | ./w:smartTag/w:r"

    def __init__(self, element):
        self.element = element
        self._runs = element.xpath(self.RUN_PATHS, namespaces=NAMESPACES)

    @property
    def style_id(self):
        return self.element.xpath("string(./w:pPr/w:pStyle/@w:val)", namespaces=NAMESPACES)

    @property
    def first_line_indent_twips(self):
        return (
            self._indent_attribute("left")
            - self._indent_attribute("hanging")
            + self._indent_attribute("firstLine")
        )

    def _indent_attribute(self, name):
        value = self.element.xpath(f"string(./w:pPr/w:ind/@w:{name})", namespaces=NAMESPACES)
        return int(value) if value else 0

    @property
    def character_width_twips(self):
        for run in self._runs:
            size = run.xpath("string(./w:rPr/w:sz/@w:val)", namespaces=NAMESPACES)
            if size and self._run_text(run).strip():
                return int(size) * TWIPS_PER_HALF_POINT
        return DEFAULT_CHARACTER_WIDTH_TWIPS

    @property
    def text(self):
        return "".join(self._run_text(run) for run in self._runs)

    @property
    def is_empty(self):
        return not self.text.strip()

    @property
    def is_heading(self):
        return self.style_id.startswith("Heading")

    @property
    def is_listing_title(self):
        return bool(LISTING_TITLE.match(self.text))

    @property
    def is_code(self):
        return (
            not self.is_empty
            and not self.is_heading
            and not self.is_listing_title
            and self._ratio_of_characters(self._is_monospace) >= MINIMUM_MONOSPACE_RATIO
        )

    @property
    def is_callout_note(self):
        return (
            not self.is_heading
            and not self.is_listing_title
            and len(self.text) <= MAXIMUM_NOTE_LENGTH
            and self._ratio_of_characters(self._is_bold) >= MINIMUM_BOLD_RATIO
        )

    def as_code_line(self):
        return CodeLine(self.text, self.first_line_indent_twips, self.character_width_twips)

    def _ratio_of_characters(self, run_predicate):
        total = 0
        matching = 0
        for run in self._runs:
            visible = len("".join(self._run_text(run).split()))
            total += visible
            if run_predicate(run):
                matching += visible
        return matching / total if total else 0.0

    def _is_monospace(self, run):
        return run.xpath("string(./w:rPr/w:rFonts/@w:ascii)", namespaces=NAMESPACES) == MONOSPACE_FONT

    def _is_bold(self, run):
        bold = run.xpath("./w:rPr/w:b", namespaces=NAMESPACES)
        return bool(bold) and bold[0].get(qualified("val")) not in ("0", "false")

    def _run_text(self, run):
        parts = []
        for child in run:
            if child.tag == qualified("t"):
                parts.append(child.text or "")
            elif child.tag == qualified("tab"):
                parts.append("\t")
            elif child.tag == qualified("br") and child.get(qualified("type")) != "page":
                parts.append("\n")
        return "".join(parts)


class CodeRegion:
    def __init__(self, container):
        self.container = container
        self.code = []
        self.notes_between = []
        self.pending_notes = []


class DocxPreparer:
    def __init__(self, formatter):
        self._formatter = formatter

    def prepare(self, source_path, target_path):
        with zipfile.ZipFile(source_path) as source, zipfile.ZipFile(
            target_path, "w", zipfile.ZIP_DEFLATED
        ) as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "word/document.xml":
                    data = self._prepare_document(data)
                elif item.filename == "word/styles.xml":
                    data = self._add_code_styles(data)
                target.writestr(item, data)

    def _prepare_document(self, document_xml):
        root = etree.fromstring(document_xml)
        self._remove_decorative_pictures(root)
        containers = [element for element in root.iter() if self._is_container(element)]
        for container in containers:
            self._rewrite_code_regions(container)
        self._mark_inline_code(root)
        self._mark_accent_text(root)
        self._remove_paragraph_indentation(root)
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    def _is_container(self, element):
        return isinstance(element.tag, str) and etree.QName(element).localname in CONTAINER_TAGS \
            and etree.QName(element).namespace == WORD_NS

    def _remove_decorative_pictures(self, root):
        for drawing in root.xpath("//w:drawing", namespaces=NAMESPACES):
            if self._is_small_picture(drawing):
                drawing.getparent().remove(drawing)

    def _is_small_picture(self, drawing):
        is_picture = bool(drawing.xpath(".//pic:pic", namespaces=NAMESPACES))
        has_text = bool(drawing.xpath(".//w:txbxContent", namespaces=NAMESPACES))
        extent = drawing.xpath(".//wp:extent", namespaces=NAMESPACES)
        if not is_picture or has_text or not extent:
            return False
        sides = (int(extent[0].get("cx", "0")), int(extent[0].get("cy", "0")))
        return min(sides) < MINIMUM_PICTURE_SIDE_EMU

    def _rewrite_code_regions(self, container):
        region = None
        for child in list(container):
            if child.tag != qualified("p"):
                self._emit(region)
                region = None
                continue
            paragraph = Paragraph(child)
            if paragraph.is_code:
                region = self._extend_with_code(region, container, child, paragraph)
            elif region and self._can_hold_note(region, paragraph):
                region.pending_notes.append(child)
            else:
                self._emit(region)
                region = None
        self._emit(region)

    def _extend_with_code(self, region, container, element, paragraph):
        if region is None:
            region = CodeRegion(container)
        region.notes_between.extend(region.pending_notes)
        region.pending_notes = []
        region.code.append((element, paragraph))
        return region

    def _can_hold_note(self, region, paragraph):
        if paragraph.is_empty:
            return True
        non_empty_notes = [note for note in region.pending_notes if not Paragraph(note).is_empty]
        return paragraph.is_callout_note and len(non_empty_notes) < MAXIMUM_NOTES_INSIDE_BLOCK

    def _emit(self, region):
        if region is None or not region.code:
            return
        lines = self._formatter.format_block([paragraph.as_code_line() for _, paragraph in region.code])
        anchor = region.code[0][0]
        for line in lines:
            anchor.addprevious(self._code_paragraph(line))
        for note in region.notes_between:
            self._relocate_note(anchor, note)
        for element, _ in region.code:
            region.container.remove(element)

    def _relocate_note(self, anchor, note):
        if Paragraph(note).is_empty and not note.xpath(".//w:drawing", namespaces=NAMESPACES):
            note.getparent().remove(note)
        else:
            anchor.addprevious(note)

    def _code_paragraph(self, text):
        paragraph = etree.Element(qualified("p"))
        properties = etree.SubElement(paragraph, qualified("pPr"))
        etree.SubElement(properties, qualified("pStyle")).set(qualified("val"), CODE_STYLE_ID)
        run = etree.SubElement(paragraph, qualified("r"))
        content = etree.SubElement(run, qualified("t"))
        content.text = text
        content.set(f"{{{XML_NS}}}space", "preserve")
        return paragraph

    def _mark_inline_code(self, root):
        for run in root.iter(qualified("r")):
            font = run.xpath("string(./w:rPr/w:rFonts/@w:ascii)", namespaces=NAMESPACES)
            has_style = run.xpath("./w:rPr/w:rStyle", namespaces=NAMESPACES)
            if font != MONOSPACE_FONT or has_style:
                continue
            properties = run.find(qualified("rPr"))
            style = etree.Element(qualified("rStyle"))
            style.set(qualified("val"), INLINE_CODE_STYLE_ID)
            properties.insert(0, style)

    def _mark_accent_text(self, root):
        for run in root.iter(qualified("r")):
            color = run.xpath("string(./w:rPr/w:color/@w:val)", namespaces=NAMESPACES)
            if color.upper() != ACCENT_RUN_COLOR:
                continue
            for text in run.findall(qualified("t")):
                if text.text and text.text.strip():
                    text.text = self._wrap_with_accent_tokens(text.text)

    def _wrap_with_accent_tokens(self, value):
        core = value.strip()
        leading = value[: len(value) - len(value.lstrip())]
        trailing = value[len(value.rstrip()):]
        return leading + OPEN_TOKEN + core + CLOSE_TOKEN + trailing

    def _remove_paragraph_indentation(self, root):
        for properties in root.xpath("//w:p/w:pPr[w:ind and not(w:numPr)]", namespaces=NAMESPACES):
            if properties.xpath("string(w:pStyle/@w:val)", namespaces=NAMESPACES) == CODE_STYLE_ID:
                continue
            for indentation in properties.findall(qualified("ind")):
                properties.remove(indentation)

    def _add_code_styles(self, styles_xml):
        root = etree.fromstring(styles_xml)
        existing_ids = {style.get(qualified("styleId")) for style in root.iter(qualified("style"))}
        for style_id, kind, name in STYLE_DEFINITIONS:
            if style_id in existing_ids:
                continue
            style = etree.SubElement(root, qualified("style"))
            style.set(qualified("type"), kind)
            style.set(qualified("styleId"), style_id)
            etree.SubElement(style, qualified("name")).set(qualified("val"), name)
        return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def build_preparer():
    return DocxPreparer(CodeBlockFormatter(JavaLineSplitter(), MarkupIndenter()))
