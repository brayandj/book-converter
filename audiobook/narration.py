import json
import re
from bisect import bisect_right
from dataclasses import dataclass

NON_ALPHANUMERIC = re.compile(r"[^0-9a-z]")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
TIMING_FORMAT_VERSION = 1


def normalize(text):
    return NON_ALPHANUMERIC.sub("", text.lower())


@dataclass(frozen=True)
class Boundary:
    start: float
    duration: float
    text: str


@dataclass(frozen=True)
class SpeechResult:
    audio: bytes
    boundaries: tuple


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str
    line: int


@dataclass(frozen=True)
class Narration:
    audio: bytes
    cues: tuple


class EstimatedBoundaries:
    def of(self, chunk, duration):
        sentences = [
            sentence
            for paragraph in chunk.paragraphs
            for sentence in SENTENCE_END.split(paragraph.text)
            if sentence.strip()
        ]
        total = sum(len(sentence) for sentence in sentences) or 1
        boundaries = []
        elapsed = 0.0
        for sentence in sentences:
            share = duration * len(sentence) / total
            boundaries.append(Boundary(elapsed, share, sentence))
            elapsed += share
        return tuple(boundaries)


class LineAssigner:
    def __init__(self, chunk):
        self._chunk = chunk
        self._stream = ""
        self._starts = []
        for paragraph in chunk.paragraphs:
            self._starts.append(len(self._stream))
            self._stream += normalize(paragraph.text)

    def assign(self, boundaries, time_shift):
        cues = []
        cursor = 0
        previous_line = self._chunk.paragraphs[0].line
        for boundary in boundaries:
            needle = normalize(boundary.text)
            index = self._stream.find(needle, cursor) if needle else -1
            if index >= 0:
                previous_line = self._chunk.paragraphs[bisect_right(self._starts, index) - 1].line
                cursor = index + len(needle)
            start = boundary.start + time_shift
            cues.append(Cue(start, start + boundary.duration, boundary.text, previous_line))
        return cues


class ChapterNarrator:
    def __init__(self, speech_client, duration_meter, estimated_boundaries=None):
        self._speech_client = speech_client
        self._duration_meter = duration_meter
        self._estimated_boundaries = estimated_boundaries or EstimatedBoundaries()

    async def narrate(self, chunks, on_progress=None):
        audio = bytearray()
        cues = []
        elapsed = 0.0
        for number, chunk in enumerate(chunks, start=1):
            result = await self._speech_client.synthesize(chunk.text)
            duration = self._duration_meter.measure(result.audio)
            boundaries = result.boundaries or self._estimated_boundaries.of(chunk, duration)
            cues.extend(LineAssigner(chunk).assign(boundaries, elapsed))
            audio.extend(result.audio)
            elapsed += duration
            if on_progress:
                on_progress(number, len(chunks))
        return Narration(bytes(audio), tuple(cues))


class SrtFormatter:
    def format(self, cues):
        blocks = [
            f"{number}\n{self._timestamp(cue.start)} --> {self._timestamp(cue.end)}\n{cue.text}\n"
            for number, cue in enumerate(cues, start=1)
        ]
        return "\n".join(blocks)

    def _timestamp(self, seconds):
        milliseconds = round(seconds * 1000)
        hours, remainder = divmod(milliseconds, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        secs, millis = divmod(remainder, 1000)
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


class TimingFormatter:
    def __init__(self, voice):
        self._voice = voice

    def format(self, cues):
        payload = {
            "version": TIMING_FORMAT_VERSION,
            "voice": self._voice,
            "cues": [
                {"start": round(cue.start, 3), "end": round(cue.end, 3), "text": cue.text, "line": cue.line}
                for cue in cues
            ],
        }
        return json.dumps(payload, ensure_ascii=False)
