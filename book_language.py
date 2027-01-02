"""Chooses the note labels from the language of the book."""

import re

WORD = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+")
ENGLISH = {
    "the", "of", "and", "to", "in", "is", "that", "for", "with", "this", "from", "are", "was", "you",
}
SPANISH = {
    "el", "la", "los", "las", "de", "del", "que", "en", "un", "una", "por", "para", "con", "es",
    "se", "su", "como", "más", "pero", "este", "esta",
}

LABELS = {
    "en": {
        "home_file": "00 Home",
        "home_title": "Home",
        "front_file": "01 Cover and contents",
        "front_title": "Cover and contents",
        "cover_alt": "Cover",
        "back_cover": "Back cover",
        "chapter_title": "Chapter {number}. {title}",
        "chapter_file": "{order:02d} Chapter {number:02d} - {title}",
        "appendix_title": "Appendix",
        "index_title": "Index",
        "page": "Page",
        "previous": "← Previous",
        "next": "Next →",
        "chapters": "Chapters",
        "chapter_links": "Chapter links",
        "how_title": "How to move around",
        "how": [
            "- To go to a page, search for `Page 185` in Obsidian and open the result.",
            "- To jump between sections, use the Outline panel of the open note.",
            "- To save your place, write the page link below, in this form: `[[Note name#Page 185]]`.",
        ],
        "reading_place": "My reading place",
    },
    "es": {
        "home_file": "00 Inicio",
        "home_title": "Inicio",
        "front_file": "01 Portada y contenido",
        "front_title": "Portada y contenido",
        "cover_alt": "Portada",
        "back_cover": "Contraportada",
        "chapter_title": "Capítulo {number}. {title}",
        "chapter_file": "{order:02d} Cap {number:02d} - {title}",
        "appendix_title": "Apéndices",
        "index_title": "Índice alfabético",
        "page": "Página",
        "previous": "← Anterior",
        "next": "Siguiente →",
        "chapters": "Capítulos",
        "chapter_links": "Índice de capítulos",
        "how_title": "Cómo moverte",
        "how": [
            "- Para ir a una página, busca `Página 185` en el buscador de Obsidian y abre el resultado.",
            "- Para saltar entre secciones, usa el panel Esquema (Outline) de la nota abierta.",
            "- Para guardar tu lugar, anota abajo el enlace de la página donde vas, con este formato: `[[Nombre de la nota#Página 185]]`.",
        ],
        "reading_place": "Mi punto de lectura",
    },
}


def detect_language(texts):
    words = [word.lower() for text in texts for word in WORD.findall(text)]
    english = sum(word in ENGLISH for word in words)
    spanish = sum(word in SPANISH for word in words)
    return "es" if spanish > english else "en"


def labels_for(language):
    return LABELS[language]


def restore_ligatures(text, words):
    """Joins a word that the PDF text layer split with a space, such as `Th is`."""
    def replace(match):
        left, right = match.group(1), match.group(2)
        candidate = left + right
        if candidate.lower() in words:
            return candidate
        return match.group(0)

    return re.sub(r"\b([A-Za-z]{1,12}) ([a-z]{1,16})\b", replace, text)
