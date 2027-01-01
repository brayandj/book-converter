"""Guarda la voz Jenny de Anki Desktop como audio para AnkiMobile."""

import argparse
import asyncio
import base64
import hashlib
import html
import json
import re
import urllib.request

VOICE = "en-US-JennyNeural"
RATE = "-8%"
ANKI_URL = "http://127.0.0.1:8765"
MODELS = ("Spring Reading Basic", "Spring Reading Cloze")


def spoken_text(fragment):
    text = fragment or ""
    text = re.sub(r"<pre\b[^>]*>.*?</pre>", "", text, flags=re.I | re.S)
    text = re.sub(r"<small\b[^>]*>.*?</small>", "", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("[...]", " blank ")
    return " ".join(text.split())


def audio_name(text):
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
    return f"sr_jenny_{digest}.mp3"


def hear_texts(card_html):
    found = []
    for fragment in re.findall(r'<div class="(?:sentence|extra)">(.*?)</div>\s*<button\b', card_html or "", flags=re.S):
        text = spoken_text(fragment)
        if text:
            found.append(text)
    return found


def anki(action, url=ANKI_URL, **params):
    request = urllib.request.Request(
        url,
        data=json.dumps({"action": action, "version": 6, "params": params}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.loads(response.read().decode())
    if payload.get("error"):
        raise RuntimeError(payload["error"])
    return payload["result"]


def collect_texts(url=ANKI_URL):
    texts = []
    seen = set()
    for model in MODELS:
        card_ids = anki("findCards", url=url, query=f'note:"{model}"')
        if not card_ids:
            continue
        for card in anki("cardsInfo", url=url, cards=card_ids):
            for side in ("question", "answer"):
                for text in hear_texts(card.get(side) or ""):
                    if text not in seen:
                        seen.add(text)
                        texts.append(text)
    return texts


def synthesize(text):
    import edge_tts

    async def collect():
        communicate = edge_tts.Communicate(text, VOICE, rate=RATE)
        chunks = []
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        return b"".join(chunks)

    audio = asyncio.run(collect())
    if not audio:
        raise RuntimeError("edge-tts returned no audio")
    return audio


def media_exists(name, url=ANKI_URL):
    try:
        data = anki("retrieveMediaFile", url=url, filename=name)
    except RuntimeError:
        return False
    return bool(data)


def store_audio(name, audio, url=ANKI_URL):
    anki("storeMediaFile", url=url, filename=name, data=base64.b64encode(audio).decode("ascii"))


def generate(url=ANKI_URL, force=False):
    texts = collect_texts(url)
    created = 0
    skipped = 0
    for text in texts:
        name = audio_name(text)
        if not force and media_exists(name, url):
            skipped += 1
            continue
        store_audio(name, synthesize(text), url)
        created += 1
        print(f"  {name}")
    return {"texts": len(texts), "created": created, "skipped": skipped}


def main():
    parser = argparse.ArgumentParser(description="Genera el audio Jenny de Hear para AnkiMobile")
    parser.add_argument("--anki-url", default=ANKI_URL)
    parser.add_argument("--force", action="store_true")
    options = parser.parse_args()
    report = generate(options.anki_url, options.force)
    print(f"Textos: {report['texts']} | nuevos: {report['created']} | ya estaban: {report['skipped']}")


if __name__ == "__main__":
    main()
