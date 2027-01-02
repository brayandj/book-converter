import pymupdf

BODY_FONT_PREFIXES = ("TimesNewRoman", "Palatino", "BookAntiqua", "CourierNew", "FranklinGothic", "NewBaskerville")
BODY_MINIMUM_FONT_SIZE = 9.5
BODY_MINIMUM_WIDTH = 150


def block_text(block):
    return " ".join(span["text"] for line in block["lines"] for span in line["spans"]).strip()


def dominant_font(block):
    weights = {}
    for line in block["lines"]:
        for span in line["spans"]:
            name = span["font"].split("+")[-1]
            weights[name] = weights.get(name, 0) + len(span["text"].strip())
    return max(weights, key=weights.get) if weights else ""


def is_body_block(block):
    rect = pymupdf.Rect(block["bbox"])
    largest = max(span["size"] for line in block["lines"] for span in line["spans"])
    is_body_font = dominant_font(block).startswith(BODY_FONT_PREFIXES)
    return is_body_font and (rect.width > BODY_MINIMUM_WIDTH or largest >= BODY_MINIMUM_FONT_SIZE)
