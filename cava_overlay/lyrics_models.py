from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class WordSpan:

    start: float
    end: float
    text: str
    char_start: int = 0
    char_end: int = 0

    def progress_at(self, pos: float) -> float:
        if pos <= self.start:
            return 0.0
        if pos >= self.end:
            return 1.0
        dur = self.end - self.start
        if dur <= 1e-4:
            return 1.0
        return (pos - self.start) / dur


@dataclass(slots=True)
class LyricLine:

    start: float
    text: str
    end: float | None = None
    words: list[WordSpan] = field(default_factory=list)
    bg_text: str = ""
    bg_words: list[WordSpan] = field(default_factory=list)
    is_synthetic_words: bool = False
    roman_text: str = ""
    roman_words: list[WordSpan] = field(default_factory=list)

    @property
    def has_real_words(self) -> bool:
        return bool(self.words) and not self.is_synthetic_words

    @property
    def is_instrumental(self) -> bool:
        return not self.text


@dataclass(slots=True)
class LyricsResult:

    lines: list[LyricLine]
    is_synced: bool = True
    is_word_synced: bool = False
    source: str = "none"
    alternatives: list[LyricsResult] = field(default_factory=list, repr=False, compare=False)

    @property
    def times(self) -> list[float]:
        return [ln.start for ln in self.lines]

    def __bool__(self) -> bool:
        return bool(self.lines)
