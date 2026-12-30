from __future__ import annotations

import re
from typing import Iterable

from .lyrics_models import LyricLine, WordSpan

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3130-\u318f\u4e00-\u9fff\uac00-\ud7af]")
_KANA_RE = re.compile(r"[\u3040-\u309fー]+|[\u30a0-\u30ffー]+")
_HAS_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HAS_HANZI_RE = re.compile(r"[\u4e00-\u9fff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]+")

_HANGUL_INIT = (
    "g", "kk", "n", "d", "tt", "r", "m", "b", "pp",
    "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h",
)
_HANGUL_MED = (
    "a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o",
    "wa", "wae", "oe", "yo", "u", "wo", "we", "wi", "yu",
    "eu", "ui", "i",
)
_HANGUL_FIN = (
    "", "k", "k", "k", "n", "n", "n", "t", "l", "k",
    "m", "l", "l", "l", "p", "l", "m", "p", "p", "t",
    "t", "ng", "t", "t", "k", "t", "p", "t",
)

_KANA_DIGRAPHS: dict[str, str] = {
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo",
    "しゃ": "sha", "しゅ": "shu", "しょ": "sho",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho",
    "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo",
    "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo",
    "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "じゃ": "ja", "じゅ": "ju", "じょ": "jo",
    "ぢゃ": "ja", "ぢゅ": "ju", "ぢょ": "jo",
    "びゃ": "bya", "びゅ": "byu", "びょ": "byo",
    "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo",
    "キャ": "kya", "キュ": "kyu", "キョ": "kyo",
    "シャ": "sha", "シュ": "shu", "ショ": "sho",
    "チャ": "cha", "チュ": "chu", "チョ": "cho",
    "ニャ": "nya", "ニュ": "nyu", "ニョ": "nyo",
    "ヒャ": "hya", "ヒュ": "hyu", "ヒョ": "hyo",
    "ミャ": "mya", "ミュ": "myu", "ミョ": "myo",
    "リャ": "rya", "リュ": "ryu", "リョ": "ryo",
    "ギャ": "gya", "ギュ": "gyu", "ギョ": "gyo",
    "ジャ": "ja", "ジュ": "ju", "ジョ": "jo",
    "ヂャ": "ja", "ヂュ": "ju", "ヂョ": "jo",
    "ビャ": "bya", "ビュ": "byu", "ビョ": "byo",
    "ピャ": "pya", "ピュ": "pyu", "ピョ": "pyo",
    "シェ": "she", "ジェ": "je", "チェ": "che",
    "ティ": "ti", "ディ": "di", "デュ": "dyu",
    "ファ": "fa", "フィ": "fi", "フェ": "fe", "フォ": "fo",
    "ウィ": "wi", "ウェ": "we", "ウォ": "wo",
    "ヴァ": "va", "ヴィ": "vi", "ヴ": "vu", "ヴェ": "ve", "ヴォ": "vo",
    "しぇ": "she", "じぇ": "je", "ちぇ": "che",
    "ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo",
}

_KANA_SINGLE: dict[str, str] = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o",
    "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so",
    "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no",
    "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo",
    "や": "ya", "ゆ": "yu", "よ": "yo",
    "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro",
    "わ": "wa", "ゐ": "i", "ゑ": "e", "を": "o", "ん": "n",
    "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go",
    "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
    "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do",
    "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
    "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po",
    "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o",
    "ゃ": "ya", "ゅ": "yu", "ょ": "yo", "ゎ": "wa",
    "ア": "a", "イ": "i", "ウ": "u", "エ": "e", "オ": "o",
    "カ": "ka", "キ": "ki", "ク": "ku", "ケ": "ke", "コ": "ko",
    "サ": "sa", "シ": "shi", "ス": "su", "セ": "se", "ソ": "so",
    "タ": "ta", "チ": "chi", "ツ": "tsu", "テ": "te", "ト": "to",
    "ナ": "na", "ニ": "ni", "ヌ": "nu", "ネ": "ne", "ノ": "no",
    "ハ": "ha", "ヒ": "hi", "フ": "fu", "ヘ": "he", "ホ": "ho",
    "マ": "ma", "ミ": "mi", "ム": "mu", "メ": "me", "モ": "mo",
    "ヤ": "ya", "ユ": "yu", "ヨ": "yo",
    "ラ": "ra", "リ": "ri", "ル": "ru", "レ": "re", "ロ": "ro",
    "ワ": "wa", "ヰ": "i", "ヱ": "e", "ヲ": "o", "ン": "n",
    "ガ": "ga", "ギ": "gi", "グ": "gu", "ゲ": "ge", "ゴ": "go",
    "ザ": "za", "ジ": "ji", "ズ": "zu", "ゼ": "ze", "ゾ": "zo",
    "ダ": "da", "ヂ": "ji", "ヅ": "zu", "デ": "de", "ド": "do",
    "バ": "ba", "ビ": "bi", "ブ": "bu", "ベ": "be", "ボ": "bo",
    "パ": "pa", "ピ": "pi", "プ": "pu", "ペ": "pe", "ポ": "po",
    "ァ": "a", "ィ": "i", "ゥ": "u", "ェ": "e", "ォ": "o",
    "ャ": "ya", "ュ": "yu", "ョ": "yo", "ヮ": "wa",
}

_KAKASI = None
_KAKASI_CHECKED = False
_PYPINYIN = None
_PYPINYIN_CHECKED = False


def _get_kakasi():
    global _KAKASI, _KAKASI_CHECKED
    if _KAKASI_CHECKED:
        return _KAKASI
    _KAKASI_CHECKED = True
    try:
        import pykakasi  # type: ignore[import-not-found]
        _KAKASI = pykakasi.kakasi()
    except Exception:
        _KAKASI = None
    return _KAKASI


def _get_pypinyin():
    global _PYPINYIN, _PYPINYIN_CHECKED
    if _PYPINYIN_CHECKED:
        return _PYPINYIN
    _PYPINYIN_CHECKED = True
    try:
        import pypinyin  # type: ignore[import-not-found]
        _PYPINYIN = pypinyin
    except Exception:
        _PYPINYIN = None
    return _PYPINYIN


def has_cjk(text: str) -> bool:
    return bool(text and _CJK_RE.search(text))


def romanize_hangul_run(text: str) -> str:
    out: list[str] = []
    prev_ends_l = False
    for ch in text:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            s_idx = code - 0xAC00
            init_i = s_idx // 588
            med_i = (s_idx % 588) // 28
            fin_i = s_idx % 28
            init_s = _HANGUL_INIT[init_i]
            if prev_ends_l and init_s == "r":
                init_s = "l"
            med_s = _HANGUL_MED[med_i]
            fin_s = _HANGUL_FIN[fin_i]
            out.append(init_s + med_s + fin_s)
            prev_ends_l = fin_s.endswith("l")
        else:
            out.append(ch)
            prev_ends_l = False
    return "".join(out)


def _peek_kana_rom(text: str, pos: int) -> str:
    if pos >= len(text):
        return ""
    if pos + 1 < len(text) and text[pos : pos + 2] in _KANA_DIGRAPHS:
        return _KANA_DIGRAPHS[text[pos : pos + 2]]
    return _KANA_SINGLE.get(text[pos], "")


def romanize_kana_run(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    last_vowel = ""
    while i < n:
        ch = text[i]
        if ch in ("っ", "ッ"):
            nxt = _peek_kana_rom(text, i + 1)
            if nxt:
                if nxt.startswith("ch"):
                    out.append("t")
                elif nxt[0] not in "aeiou":
                    out.append(nxt[0])
            i += 1
            continue
        if ch == "ー":
            if last_vowel:
                out.append(last_vowel)
            i += 1
            continue
        if i + 1 < n and text[i : i + 2] in _KANA_DIGRAPHS:
            rom = _KANA_DIGRAPHS[text[i : i + 2]]
            out.append(rom)
            last_vowel = rom[-1] if rom[-1] in "aeiou" else ""
            i += 2
            continue
        rom = _KANA_SINGLE.get(ch)
        if rom is not None:
            out.append(rom)
            last_vowel = rom[-1] if rom and rom[-1] in "aeiou" else ""
        else:
            out.append(ch)
            last_vowel = ""
        i += 1
    return "".join(out)


def romanize_text(text: str) -> str:
    src = (text or "").strip()
    if not src or not has_cjk(src):
        return ""

    has_kana = bool(_HAS_KANA_RE.search(src))
    has_hanzi = bool(_HAS_HANZI_RE.search(src))
    has_hangul = bool(_HANGUL_RE.search(src))

    if has_hanzi and not has_kana and not has_hangul:
        pp = _get_pypinyin()
        if pp is not None:
            try:
                slug = pp.slug(src, style=pp.Style.NORMAL, separator=" ", errors="default")
                slug = re.sub(r"\s+", " ", slug).strip()
                if slug and slug != src:
                    return slug
            except Exception:
                pass

    if has_kana or has_hanzi:
        kakasi = _get_kakasi()
        if kakasi is not None:
            try:
                parts = [str(it.get("hepburn") or it.get("orig") or "") for it in kakasi.convert(src)]
                joined = re.sub(r"\s{2,}", " ", " ".join(p.strip() for p in parts if p.strip())).strip()
                joined = re.sub(r"\s+([,.;:!?)'\"])", r"\1", joined)
                if joined and joined != src:
                    return romanize_hangul_run(joined) if _HANGUL_RE.search(joined) else joined
            except Exception:
                pass

    res = _HANGUL_RE.sub(lambda m: romanize_hangul_run(m.group(0)), src)
    res = _KANA_RE.sub(lambda m: f" {romanize_kana_run(m.group(0))} ", res)
    res = re.sub(r"\s+", " ", res).strip()
    # Tighten space right before standard punctuation
    res = re.sub(r"\s+([,.;:!?)'\"])", r"\1", res)
    return "" if res == src else res


def map_words_to_roman(words: Iterable[WordSpan], roman_text: str) -> list[WordSpan]:
    w_list = list(words)
    if not w_list or not roman_text:
        return []
    tokens = list(re.finditer(r"\S+", roman_text))
    if not tokens:
        return []
    t0 = w_list[0].start
    t1 = max(t0 + 0.25, w_list[-1].end)
    total_chars = sum(max(1, len(m.group(0))) for m in tokens) or 1
    span = t1 - t0
    out: list[WordSpan] = []
    cur_t = t0
    for m in tokens:
        tok = m.group(0)
        dur = span * (max(1, len(tok)) / total_chars)
        out.append(WordSpan(start=cur_t, end=cur_t + max(0.05, dur), text=tok, char_start=m.start(), char_end=m.end()))
        cur_t += dur
    return out


def get_line_romanization(ln: LyricLine) -> tuple[str, list[WordSpan]]:
    if not ln.text:
        return "", []
    if ln.roman_text:
        if not ln.roman_words and ln.words:
            ln.roman_words = map_words_to_roman(ln.words, ln.roman_text)
        return ln.roman_text, ln.roman_words
    if not has_cjk(ln.text):
        return "", []
    rom = romanize_text(ln.text)
    if not rom:
        return "", []
    ln.roman_text = rom
    if ln.words:
        ln.roman_words = map_words_to_roman(ln.words, rom)
    return ln.roman_text, ln.roman_words
