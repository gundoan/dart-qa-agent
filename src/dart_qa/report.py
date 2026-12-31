"""사업보고서 원문(XML)에서 본문 문단과 표를 꺼낸다.

DART 원문은 XML처럼 생겼지만 제대로 된 XML이 아니라서, 표준 XML 파서로 읽으면 중간에 멈춘다.
2025년 사업보고서 8개로 확인한 것 (결정 9번):
- 'R&D'의 &, '< TV 시장점유율 추이 >'의 꺾쇠가 이스케이프되어 있지 않다.
- '<Manufacturing Excellence>'처럼 본문 글자가 태그 모양이다.
- 'ENG=""Snow Corporation"'처럼 속성 따옴표가 깨진 태그가 있다.
그래서 트리로 읽지 않는다. DART가 쓰는 태그 이름만 태그로 알아보고 나머지는 전부 글자로 본다.
속성은 쓰지 않으므로 통째로 건너뛴다.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

# 2025년 사업보고서 8개에 나온 태그 이름 전부
KNOWN_TAGS = (
    "DOCUMENT", "DOCUMENT-NAME", "FORMULA-VERSION", "COMPANY-NAME", "SUMMARY", "EXTRACTION",
    "BODY", "COVER", "COVER-TITLE", "SECTION-1", "SECTION-2", "SECTION-3", "TITLE",
    "P", "SPAN", "A", "PGBRK", "LIBRARY", "IMAGE", "IMG", "IMG-CAPTION",
    "TABLE-GROUP", "TABLE", "COLGROUP", "COL", "THEAD", "TBODY", "TR", "TH", "TD", "TE", "TU",
)

# 검색 대상 목차: 무슨 사업을 하는지, 실적이 왜 그렇게 나왔는지 쓰인 곳 (결정 8번)
SEARCH_SECTIONS = ("사업의 내용", "이사의 경영진단 및 분석의견")

_NAMES = "|".join(re.escape(t) for t in sorted(KNOWN_TAGS, key=len, reverse=True))
# <이름 ...> 또는 </이름>. 이름 바로 뒤가 공백, '/', '>'일 때만 태그로 본다.
_TAG = re.compile(rf"<(/?)({_NAMES})(?=[\s/>])[^>]*?(/?)>")
_SKIP = re.compile(r"<\?.*?\?>|<!--.*?-->|<!DOCTYPE[^>]*>", re.S)
_ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z]+);")
_CELLS = {"TD", "TH", "TE", "TU"}


@dataclass(frozen=True)
class Block:
    """본문의 한 줄: 문단의 한 줄이거나 표의 한 행."""

    path: tuple[str, ...]  # 목차 경로, 예: ("II. 사업의 내용", "1. 사업의 개요")
    text: str
    kind: str  # "text"(문단) 또는 "table"(표의 한 행)


def decode(data: bytes) -> str:
    """XML 선언에 적힌 인코딩으로 읽는다. 없으면 UTF-8."""
    m = re.match(rb"""\s*<\?xml[^>]*encoding=["']([\w-]+)["']""", data)
    encoding = m.group(1).decode("ascii") if m else "utf-8"
    return data.decode(encoding, errors="replace")


def main_document(files: dict[str, bytes], rcept_no: str) -> str:
    """공시 zip에서 본문 XML을 고른다. 함께 들어 있는 감사보고서 파일은 쓰지 않는다."""
    xmls = {name: data for name, data in files.items() if name.lower().endswith(".xml")}
    data = xmls.get(f"{rcept_no}.xml") or max(xmls.values(), key=len)
    return decode(data)


def parse_report(xml_text: str) -> list[Block]:
    """원문 전체를 줄 단위 블록으로 바꾼다. 각 블록에는 어느 목차 아래에 있었는지가 붙는다."""
    reader = _Reader()
    text = _SKIP.sub("", xml_text)
    pos = 0
    for m in _TAG.finditer(text):
        reader.text(_unescape(text[pos : m.start()]))
        closing, name, self_closing = m.groups()
        if closing:
            reader.end(name)
        else:
            reader.start(name)
            if self_closing:  # <PGBRK/> 처럼 스스로 닫는 태그
                reader.end(name)
        pos = m.end()
    reader.text(_unescape(text[pos:]))
    reader.flush()
    return reader.blocks


def select_sections(blocks: list[Block], keywords: tuple[str, ...] = SEARCH_SECTIONS) -> list[Block]:
    """맨 위 목차 제목에 keywords 중 하나가 들어간 블록만 남긴다."""
    return [b for b in blocks if b.path and any(k in b.path[0] for k in keywords)]


def _unescape(s: str) -> str:
    # '&amp;' 같은 완전한 엔티티만 바꾼다. 'R&D'처럼 혼자 있는 &는 그대로 둔다.
    return _ENTITY.sub(lambda m: html.unescape(m.group(0)), s)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class _Table:
    columns: int = 0
    row: list[str] | None = None
    cell: list[str] | None = None

    @property
    def is_box(self) -> bool:
        # 열이 하나뿐인 표는 데이터 표가 아니라 문단과 다른 표를 담는 상자로 쓰인다.
        # 상자 안은 표 밖과 똑같이 문단으로 읽는다.
        return self.columns == 1


class _Reader:
    """태그와 글자를 차례로 받아 블록을 만든다."""

    def __init__(self) -> None:
        self.blocks: list[Block] = []
        self.path: list[str] = []
        self.awaiting_title = False  # 목차가 막 시작돼 제목(TITLE)을 기다리는 중
        self.title: list[str] | None = None  # TITLE 안의 글자
        self.skip = 0  # IMG 안: 그림 파일 이름뿐이라 버린다
        self.tables: list[_Table] = []  # 표 안의 표가 있어서 스택으로 둔다
        self.flow: list[str] = []  # 데이터 표의 칸 밖에 있는 글자

    def _cell(self) -> list[str] | None:
        """지금 글자가 들어갈 데이터 표의 칸. 칸 안이 아니면 None."""
        if self.tables and not self.tables[-1].is_box:
            return self.tables[-1].cell
        return None

    def _emit(self, text: str, kind: str) -> None:
        if text:
            self.blocks.append(Block(tuple(self.path), text, kind))

    def flush(self) -> None:
        """모아 둔 글자를 줄 블록으로 내보낸다. 원문의 줄바꿈을 줄 경계로 쓴다."""
        if self.flow:
            for line in "".join(self.flow).split("\n"):
                self._emit(_clean(line), "text")
            self.flow = []

    def text(self, s: str) -> None:
        if not s or self.skip:
            return
        if self.title is not None:
            self.title.append(s)
        elif (cell := self._cell()) is not None:
            cell.append(s)
        else:
            self.flow.append(s)

    def start(self, name: str) -> None:
        if name.startswith("SECTION-"):
            self.flush()
            # 표나 제목이 목차를 넘어 이어질 수는 없다: 안 닫힌 것은 버린다
            self.tables, self.title = [], None
            self.path.append("")
            self.awaiting_title = True
        elif name == "TITLE":
            if self._cell() is None:
                self.flush()
            self.title = []
        elif name in ("P", "TABLE"):
            if self._cell() is None:
                self.flush()
            if name == "TABLE":
                self.tables.append(_Table())
        elif name == "IMG":
            self.skip += 1
        elif self.tables:
            table = self.tables[-1]
            if name == "COL":
                table.columns += 1
            elif name == "TR":
                table.row = []
            elif name in _CELLS:
                if table.is_box:
                    self.flush()
                else:
                    table.cell = []

    def end(self, name: str) -> None:
        if name.startswith("SECTION-"):
            self.flush()
            self.tables, self.title = [], None
            if self.path:
                self.path.pop()
            self.awaiting_title = False
        elif name == "TITLE":
            title = _clean("".join(self.title or []))
            self.title = None
            if self.awaiting_title and self.path:
                self.path[-1] = title
                self.awaiting_title = False
            elif (cell := self._cell()) is not None:
                cell.append(f" {title} ")
            else:
                self._emit(title, "text")  # 표 제목 같은 것
        elif name == "P":
            if (cell := self._cell()) is not None:
                cell.append(" ")  # 한 칸 안의 여러 문단은 띄어 쓰고 이어 붙인다
            else:
                self.flush()
        elif name == "IMG":
            self.skip = max(0, self.skip - 1)
        elif name == "TABLE":
            if self.tables:
                table = self.tables.pop()
                if table.is_box:
                    self.flush()
                else:
                    self._end_row(table)
        elif self.tables:
            table = self.tables[-1]
            if name in _CELLS:
                if table.is_box:
                    self.flush()
                elif table.cell is not None:
                    if table.row is None:
                        table.row = []
                    table.row.append(_clean("".join(table.cell)))
                    table.cell = None
            elif name == "TR":
                if table.is_box:
                    self.flush()
                else:
                    self._end_row(table)

    def _end_row(self, table: _Table) -> None:
        """한 행을 '칸 | 칸 | 칸'으로 내보낸다. 빈 칸은 자리를 지키려고 남기고, 모두 비면 버린다."""
        if table.cell is not None:  # 닫히지 않은 칸
            table.row = (table.row or []) + [_clean("".join(table.cell))]
            table.cell = None
        if table.row and any(table.row):
            self._emit(" | ".join(table.row), "table")
        table.row = None
