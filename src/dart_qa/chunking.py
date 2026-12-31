"""본문 줄들을 검색하기 좋은 크기의 조각(청크)으로 자른다. (결정 10번)

- 한 청크는 최대 MAX_CHARS자. 줄 경계에서 자르고, 너무 긴 줄은 문장 단위로, 그래도 길면 글자 수로 자른다.
- 앞 청크의 끝 문장들(최대 OVERLAP자)을 다음 청크 앞에 다시 붙인다(겹침).
  경계에 걸친 내용이 적어도 한 청크에는 온전히 들어가게 하려는 것이다.
- 목차의 소제목을 넘나들며 묶지는 않는다. 그건 부르는 쪽에서 소제목별로 나눠 넘긴다.
"""

from __future__ import annotations

import re

MAX_CHARS = 800
OVERLAP = 150

# 문장 끝: 마침표 등 뒤의 공백, 또는 '다.' 바로 뒤.
# 원문에는 '있습니다.또한'처럼 문장 사이 공백이 빠진 곳이 많다.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|(?<=다\.)(?=[가-힣A-Za-z0-9])")


def split_long(line: str, max_chars: int = MAX_CHARS) -> list[str]:
    """max_chars보다 긴 줄을 문장 단위로 나눈다. 한 문장이 그래도 길면 띄어쓰기에서 끊는다."""
    if len(line) <= max_chars:
        return [line]
    pieces = []
    for sentence in _SENTENCE_END.split(line):
        sentence = sentence.strip()
        while len(sentence) > max_chars:
            cut = sentence.rfind(" ", 0, max_chars + 1)
            if cut < max_chars // 2:  # 띄어쓰기가 너무 앞에만 있으면 그냥 글자 수로 끊는다
                cut = max_chars
            pieces.append(sentence[:cut].rstrip())
            sentence = sentence[cut:].lstrip()
        if sentence:
            pieces.append(sentence)
    return pieces


def chunk_lines(lines: list[str], max_chars: int = MAX_CHARS, overlap: int = OVERLAP) -> list[str]:
    """줄들을 순서대로 담다가 max_chars를 넘기 직전에 청크를 닫는다. 줄 사이는 줄바꿈으로 잇는다."""
    pieces = [p for line in lines for p in split_long(line, max_chars)]
    chunks: list[str] = []
    current: list[str] = []
    for piece in pieces:
        if current and _length(current + [piece]) > max_chars:
            chunks.append("\n".join(current))
            tail = _tail(current, overlap)
            # 겹침을 붙이면 다음 조각이 안 들어갈 때는 겹침 없이 시작한다.
            current = tail if _length(tail + [piece]) <= max_chars else []
        current.append(piece)
    if current:
        chunks.append("\n".join(current))
    return chunks


def _length(pieces: list[str]) -> int:
    """조각들을 줄바꿈으로 이었을 때의 글자 수."""
    return sum(len(p) for p in pieces) + max(len(pieces) - 1, 0)


def _tail(pieces: list[str], overlap: int) -> list[str]:
    """끝에서부터, 합친 길이가 overlap자를 넘지 않는 만큼의 조각들. 조각을 중간에서 자르지는 않는다."""
    tail: list[str] = []
    for piece in reversed(pieces):
        if _length([piece] + tail) > overlap:
            break
        tail.insert(0, piece)
    return tail
