import argparse
import asyncio
import io
import re
from pathlib import Path

from narration import Boundary, ChapterNarrator, SpeechResult, SrtFormatter, TimingFormatter
from speech_text import SpeechTextBuilder

READABLE_NOTE = re.compile(r"^\d\d (Cap \d\d|Apéndices)")
AUDIO_FOLDER = "audio"
DEFAULT_VOICE = "en-US-AriaNeural"
TICKS_PER_SECOND = 10_000_000
RETRIES = 3


class EdgeSpeechClient:
    def __init__(self, voice, rate):
        self._voice = voice
        self._rate = rate

    async def synthesize(self, text):
        for attempt in range(1, RETRIES + 1):
            try:
                return await self._synthesize_once(text)
            except Exception:
                if attempt == RETRIES:
                    raise
                await asyncio.sleep(2 * attempt)

    async def _synthesize_once(self, text):
        import edge_tts

        communicate = edge_tts.Communicate(text, self._voice, rate=self._rate, boundary="SentenceBoundary")
        audio = bytearray()
        boundaries = []
        async for message in communicate.stream():
            if message["type"] == "audio":
                audio.extend(message["data"])
            elif message["type"] == "SentenceBoundary":
                boundaries.append(
                    Boundary(
                        message["offset"] / TICKS_PER_SECOND,
                        message["duration"] / TICKS_PER_SECOND,
                        message["text"],
                    )
                )
        return SpeechResult(bytes(audio), tuple(boundaries))


class Mp3DurationMeter:
    def measure(self, audio):
        from mutagen.mp3 import MP3

        return MP3(io.BytesIO(audio)).info.length


def readable_notes(book_folder):
    return [path for path in sorted(book_folder.glob("*.md")) if READABLE_NOTE.match(path.name)]


def chunks_of(note_path):
    builder = SpeechTextBuilder()
    lines = note_path.read_text(encoding="utf8").split("\n")
    return builder.chunks(builder.paragraphs(lines))


def write_outputs(narration, voice, output_folder, stem):
    (output_folder / f"{stem}.mp3").write_bytes(narration.audio)
    (output_folder / f"{stem}.timing.json").write_text(TimingFormatter(voice).format(narration.cues), encoding="utf8")
    (output_folder / f"{stem}.srt").write_text(SrtFormatter().format(narration.cues), encoding="utf8")


def show_progress(done, total):
    print(f"  fragmento {done}/{total}", end="\r")


def main():
    parser = argparse.ArgumentParser(description="Genera MP3 y tiempos por frase para cada capítulo del libro")
    parser.add_argument("carpeta", type=Path, help="Carpeta 'Spring Start Here' con las notas")
    parser.add_argument("--voz", default=DEFAULT_VOICE)
    parser.add_argument("--velocidad", default="+0%", help="Por ejemplo -10%% o +15%%")
    parser.add_argument("--capitulo", help="Procesa solo la nota cuyo nombre empiece con este texto, por ejemplo '09'")
    parser.add_argument("--solo-texto", action="store_true", help="Solo escribe el texto que se leería")
    options = parser.parse_args()
    output_folder = options.carpeta / AUDIO_FOLDER
    output_folder.mkdir(exist_ok=True)
    narrator = ChapterNarrator(EdgeSpeechClient(options.voz, options.velocidad), Mp3DurationMeter())
    for note in readable_notes(options.carpeta):
        if options.capitulo and not note.name.startswith(options.capitulo):
            continue
        chunks = chunks_of(note)
        print(f"{note.stem}: {sum(len(chunk.text) for chunk in chunks)} caracteres, {len(chunks)} fragmentos")
        if options.solo_texto:
            (output_folder / f"{note.stem}.txt").write_text("\n\n".join(chunk.text for chunk in chunks), encoding="utf8")
        elif not (output_folder / f"{note.stem}.timing.json").exists():
            narration = asyncio.run(narrator.narrate(chunks, show_progress))
            write_outputs(narration, options.voz, output_folder, note.stem)
            print()


if __name__ == "__main__":
    main()
