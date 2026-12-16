import argparse
import asyncio
import re
from pathlib import Path

from speech_text import SpeechTextBuilder

READABLE_NOTE = re.compile(r"^\d\d (Cap \d\d|Apéndices)")
AUDIO_FOLDER = "audio"
DEFAULT_VOICE = "en-US-AriaNeural"
RETRIES = 3


def readable_notes(book_folder):
    return [path for path in sorted(book_folder.glob("*.md")) if READABLE_NOTE.match(path.name)]


def chunks_of(note_path):
    builder = SpeechTextBuilder()
    lines = note_path.read_text(encoding="utf8").split("\n")
    return builder.chunks(builder.paragraphs(lines))


async def synthesize(chunks, voice, rate, target_path):
    import edge_tts

    with open(target_path, "wb") as output:
        for index, chunk in enumerate(chunks, start=1):
            await write_chunk(edge_tts, chunk, voice, rate, output)
            print(f"  fragmento {index}/{len(chunks)}", end="\r")
    print()


async def write_chunk(edge_tts, chunk, voice, rate, output):
    for attempt in range(1, RETRIES + 1):
        try:
            data = bytearray()
            async for message in edge_tts.Communicate(chunk, voice, rate=rate).stream():
                if message["type"] == "audio":
                    data.extend(message["data"])
            output.write(data)
            return
        except Exception:
            if attempt == RETRIES:
                raise
            await asyncio.sleep(2 * attempt)


def embed_audio(note_path, audio_name):
    embed = f"![[{AUDIO_FOLDER}/{audio_name}]]"
    lines = note_path.read_text(encoding="utf8").split("\n")
    if embed not in lines:
        lines[2:2] = [embed, ""]
        note_path.write_text("\n".join(lines), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description="Genera audio MP3 por capítulo a partir de las notas del libro")
    parser.add_argument("carpeta", type=Path, help="Carpeta 'Spring Start Here' con las notas")
    parser.add_argument("--voz", default=DEFAULT_VOICE)
    parser.add_argument("--velocidad", default="+0%", help="Por ejemplo -10%% o +15%%")
    parser.add_argument("--solo-texto", action="store_true", help="Solo escribe el texto que se leería, sin generar audio")
    parser.add_argument("--incrustar", action="store_true", help="Añade el reproductor de audio al inicio de cada nota")
    parser.add_argument("--capitulo", help="Procesa solo la nota cuyo nombre empiece con este texto, por ejemplo '09'")
    options = parser.parse_args()
    output_folder = options.carpeta / AUDIO_FOLDER
    output_folder.mkdir(exist_ok=True)
    for note in readable_notes(options.carpeta):
        if options.capitulo and not note.name.startswith(options.capitulo):
            continue
        chunks = chunks_of(note)
        characters = sum(len(chunk) for chunk in chunks)
        print(f"{note.stem}: {characters} caracteres, {len(chunks)} fragmentos")
        if options.solo_texto:
            (output_folder / f"{note.stem}.txt").write_text("\n\n".join(chunks), encoding="utf8")
            continue
        target = output_folder / f"{note.stem}.mp3"
        if not target.exists():
            asyncio.run(synthesize(chunks, options.voz, options.velocidad, target))
        if options.incrustar:
            embed_audio(note, target.name)


if __name__ == "__main__":
    main()
