# Book Converter (DOCX/PDF → Markdown for Obsidian)

Set of Python and Lua scripts to convert technical programming books (Word .docx / PDF) into clean GitHub-Flavored Markdown with reconstructed code blocks, language detection, chapter splitting and extracted images.

Built primarily to transform Spring Start Here into a structured Obsidian vault, but reusable for other technical books with monospace code blocks and Listing X.Y markers.

## Pipeline

1. *DOCX preparation (docx_preparer.py)*
   - Unzips the .docx and edits word/document.xml and word/styles.xml.
   - Detects code paragraphs by monospace font ratio (Courier New) and excludes headings / Listing X.Y titles.
   - Groups contiguous code paragraphs, preserves/moves bold callout notes, marks inline code and removes unreliable Word indentation.
2. *Code reconstruction (code_block_formatter.py)*
   - Detects language via language_detector.py (java, xml, html, sql, properties, json, bash, text).
   - Splits merged Java lines and rebuilds indentation by braces/parentheses (java_line_splitter.py).
   - Re-indents XML/HTML (markup_indenter.py).
   - Normalizes typographic characters (NBSP, smart quotes, tabs).
3. *Pandoc + Lua filter (convert_book.py, code_blocks.lua)*
   - Runs Pandoc (docx → gfm, --wrap=none, --extract-media).
   - Merges split code spans/blocks, applies ###lang: markers into fenced code blocks, and emphasizes Listing X.Y titles.
   - Removes anchor spans and temporary files.
4. *PDF / post-processing helpers*
   - pdf_blocks.py, pdf_figures.py, pdf_pages.py
   - chapter_splitter.py, chapter_titles.py, figure_replacer.py, page_marker_inserter.py, text_normalization.py

## Requirements

- Python 3.10+
- Pandoc 3.x
- Python packages: lxml, python-docx (and any additional ones used by the PDF helpers)

## Usage

```bash
pandoc --version
python -m pip install lxml python-docx

python convert_book.py "path/to/book.docx" "path/to/output_dir"
```

---

## Updates (Dec 2025)

- Added dehyphenator.py and front_pages.py (cover/title pages and hyphen repair).
- Improved figure extraction (pdf_figures.py, figure_replacer.py): 209 figures, including appendices, repeated numbers, and footnotes.
- Fixed merged Java lines and mislabeled JSON blocks.

## Audiobook generator (audiobook/)

Generates one MP3 per chapter skipping code blocks, page markers and images using edge-tts (requires internet).

Install:
    python -m pip install edge-tts

Test text output first:
    python audiobook/generar_audio.py "path/to/Spring Start Here" --capitulo 09 --solo-texto

Generate audio for one chapter:
    python audiobook/generar_audio.py "path/to/Spring Start Here" --capitulo 09

Options:
- --solo-texto: write only the text that would be spoken.
- --incrustar: embed an audio player at the start of each chapter.
