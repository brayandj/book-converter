import re
from collections import Counter

HYPHENATED = re.compile(r"\b([A-Za-z]{2,})-([a-z]{2,})\b")
STANDALONE_WORD = re.compile(r"(?<![A-Za-z-])[A-Za-z]+(?![A-Za-z-])")
PROTECTED = re.compile(r"(`[^`]*`|\]\([^)]*\)|<[^>]+>|!\[[^\]]*\]\([^)]*\)|https?://\S+)")
FENCE = "```"
MINIMUM_JOINED_OCCURRENCES = 3
JOINED_TO_HYPHENATED_RATIO = 3


class Dehyphenator:
    def apply(self, lines):
        prose_indexes = self._prose_indexes(lines)
        joined_counts, hyphenated_counts = self._count(lines, prose_indexes)
        for index in prose_indexes:
            lines[index] = self._join_in_line(lines[index], joined_counts, hyphenated_counts)
        return lines

    def _prose_indexes(self, lines):
        indexes = []
        inside_fence = False
        for index, line in enumerate(lines):
            if line.startswith(FENCE):
                inside_fence = not inside_fence
            elif not inside_fence:
                indexes.append(index)
        return indexes

    def _count(self, lines, prose_indexes):
        words = Counter()
        hyphenated = Counter()
        for index in prose_indexes:
            for segment in self._unprotected_segments(lines[index]):
                words.update(word.lower() for word in STANDALONE_WORD.findall(segment))
                hyphenated.update(match.group(0).lower() for match in HYPHENATED.finditer(segment))
        return words, hyphenated

    def _unprotected_segments(self, line):
        return [part for position, part in enumerate(PROTECTED.split(line)) if position % 2 == 0]

    def _join_in_line(self, line, words, hyphenated):
        parts = PROTECTED.split(line)
        for position in range(0, len(parts), 2):
            parts[position] = HYPHENATED.sub(lambda match: self._decide(match, words, hyphenated), parts[position])
        return "".join(parts)

    def _decide(self, match, words, hyphenated):
        joined = (match.group(1) + match.group(2)).lower()
        occurrences = words.get(joined, 0)
        hyphen_occurrences = hyphenated.get(match.group(0).lower(), 1)
        should_join = (
            occurrences >= MINIMUM_JOINED_OCCURRENCES
            and occurrences >= JOINED_TO_HYPHENATED_RATIO * hyphen_occurrences
        )
        return match.group(1) + match.group(2) if should_join else match.group(0)
