# book-converter

Converts a technical book (Word + PDF, or the PDF alone) into an Obsidian vault: one note per chapter, syntax-highlighted code blocks, figures cropped from the PDF, printed page numbers as headings, and optional audio with sentence-level timings.

The source book files are not part of this repository, and the generated notes should stay in a private repository.

## Requirements

- Python 3.10+
- [pandoc](https://pandoc.org/installing.html) available in `PATH`
- `pip install -r requirements.txt`

## Convert the book

```
python convert_book.py "book.docx" "book.pdf" "output_dir"
```

The Word file provides the text and code (monospace runs become fenced blocks, split by Java and XML structure). The PDF provides the cover, figures, and printed page numbers.

Title and author come from the PDF metadata; `--title` and `--author` override them.

### Books with only a PDF

```
python convert_book.py "book.pdf" "output_dir"
```

This route needs no Word file or pandoc. Word's PDF reflow merges code lines and loses YAML indentation in some books, while the PDF keeps the position of every line. The text and code are read from the PDF, and the chapters, appendix and index come from its bookmarks.

The converter reads the book's own fonts, colors and margins, so a new PDF does not need a manual layout profile (see `pdf_lines.py`, `pdf_page.py` and `pdf_style.py`). Chapter bookmarks can be `1 Title`, `Chapter 1: Title` or `Chapter 1. Title`. An appendix and an index are optional. Front pages that have no bookmark are still included. Note names and page labels follow the book's language: English books use `00 Home.md`, `01 Cover and contents.md` and `###### Page N`; Spanish books use the Spanish equivalents. Check a new book before relying on the notes, especially when a page mixes several fonts.

Use a new output folder: existing notes with the same names are overwritten.

Output:

- `00 Home.md` or `00 Inicio.md`: index with links to every note
- the cover and contents note, one note per chapter, plus appendix and index notes when the book has them, each with previous and next links
- `imagenes/figuras/`: one image per figure, plus the cover pages

Page numbers are `###### Page N` or `###### Página N` headings, so they appear in the Obsidian outline and can be linked from that heading.

## Audio with synchronized highlighting

```
cd audiobook
pip install -r requirements.txt
python generar_audio.py "path/to/vault" --capitulo 09
```

For each chapter note it writes, inside `<vault>/audio/`:

- `<note>.mp3`: the narration (code, images, and page numbers are not read)
- `<note>.timing.json`: start/end time, text, and source line of every sentence
- `<note>.srt`: the same sentences as subtitles, usable by any SRT-aware player

It uses `edge-tts` (Microsoft neural voices, no API key). Timings come from the service's sentence boundaries; if a voice returns none, they are estimated from text length. Use `--solo-texto` to inspect what would be read.

MP3 files are ignored by Git. Copy them to each device by hand.

## Obsidian plugin: Spring Audio Follow

Folder: `obsidian-plugin/spring-audio-follow`. Copy it to `<vault>/.obsidian/plugins/` and enable it under Community plugins.

When a note has `audio/<note>.mp3` and `audio/<note>.timing.json`, a player bar appears in Reading view. While it plays, the sentence being read is highlighted, the rest of the text is dimmed, and the note scrolls to follow it. A double tap on a sentence jumps the audio there. The last position of each chapter is remembered per device.

Limits: Reading view only; highlighting needs the CSS Custom Highlight API (Chromium 105+, Safari 17.2+, so iOS 17.2+).

## Study cards

Highlights in the vault become Anki cards. The card back links to the highlighted paragraph in Obsidian when that passage can be anchored, and to the page when the highlight sits in a table or the Kindle wording is not in the converted note.

```
python study/extraer_subrayados.py "path/to/vault/Estudio"
python study/generar_tarjetas.py generar --estudio "path/to/vault/Estudio" --capitulo 09
python study/generar_tarjetas.py enviar --estudio "path/to/vault/Estudio" --capitulo 09
```

Cards are written in English by default. Sending uses the note types `Spring Reading Basic` and `Spring Reading Cloze`.

## Tests

```
python -m unittest discover -s tests
python -m unittest discover -s audiobook/tests
python -m unittest discover -s study/tests

cd obsidian-plugin/tests
npm install
python make_synthetic_timing.py "path/to/vault" timing
NOTES_FOLDER="path/to/vault" npm test
```

The plugin tests run against the real notes in a simulated browser and check that each spoken sentence is found in the rendered note, that the highlighted range matches the sentence, and that tap-to-seek, scrolling, and cleanup work.
