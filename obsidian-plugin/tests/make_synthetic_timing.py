import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "audiobook"))

from narration import EstimatedBoundaries, LineAssigner, TimingFormatter
from speech_text import SpeechTextBuilder

CHARACTERS_PER_SECOND = 15.0


def is_readable(name):
    return name[:2].isdigit() and ("Cap " in name or "Apéndices" in name)


def synthetic_cues(lines):
    builder = SpeechTextBuilder()
    cues = []
    elapsed = 0.0
    for chunk in builder.chunks(builder.paragraphs(lines)):
        duration = len(chunk.text) / CHARACTERS_PER_SECOND
        cues += LineAssigner(chunk).assign(EstimatedBoundaries().of(chunk, duration), elapsed)
        elapsed += duration
    return cues


def main(notes_folder, output_folder):
    output_folder.mkdir(parents=True, exist_ok=True)
    for note in sorted(notes_folder.glob("*.md")):
        if is_readable(note.stem):
            cues = synthetic_cues(note.read_text(encoding="utf8").split("\n"))
            (output_folder / f"{note.stem}.timing.json").write_text(TimingFormatter("test").format(cues), encoding="utf8")
            print(f"{note.stem}: {len(cues)} frases")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
