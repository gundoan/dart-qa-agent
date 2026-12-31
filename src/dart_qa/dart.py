"""OpenDART 오픈API 클라이언트.

DART는 종목코드가 아니라 자체 8자리 고유번호(corp_code)로 회사를 구분한다.
그래서 먼저 고유번호 목록(corpCode.xml)을 받아 회사명·종목코드와 이어 둔다.
"""

from __future__ import annotations

import dataclasses
import io
import json
import os
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

import httpx
from dotenv import load_dotenv

BASE_URL = "https://opendart.fss.or.kr/api/"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = PROJECT_ROOT / "data" / "raw"

# 보고서 종류 → DART 보고서 코드(reprt_code)
REPORT_CODES = {
    "annual": "11011",  # 사업보고서
    "half": "11012",  # 반기보고서
    "q1": "11013",  # 1분기보고서
    "q3": "11014",  # 3분기보고서
}

NO_DATA = "013"  # DART 상태 코드: 조회된 데이터가 없음


class DartError(Exception):
    """DART가 정상(000)이 아닌 응답을 돌려줬을 때."""

    def __init__(self, status: str, message: str):
        super().__init__(f"DART {status}: {message}")
        self.status = status
        self.message = message


@dataclass(frozen=True)
class Company:
    corp_code: str  # DART 고유번호 (8자리)
    name: str
    stock_code: str  # 종목코드 (6자리)


def parse_amount(text: str | None) -> int | None:
    """'1,234,567' 같은 금액 문자열을 원 단위 정수로 바꾼다. 비어 있거나 '-'면 None."""
    if text is None:
        return None
    cleaned = text.strip().replace(",", "")
    if cleaned in ("", "-"):
        return None
    return int(cleaned)


def parse_corp_codes(xml_bytes: bytes) -> list[Company]:
    """corpCode.xml에서 상장사(종목코드가 있는 회사)만 뽑는다."""
    root = ET.fromstring(xml_bytes)
    companies = []
    for item in root.iter("list"):
        stock_code = (item.findtext("stock_code") or "").strip()
        if not stock_code:
            continue
        companies.append(
            Company(
                corp_code=(item.findtext("corp_code") or "").strip(),
                name=(item.findtext("corp_name") or "").strip(),
                stock_code=stock_code,
            )
        )
    return companies


def normalize_name(name: str) -> str:
    """'삼성전자(주)'와 '삼성전자', 'naver'와 'NAVER'를 같은 이름으로 본다."""
    return name.replace("(주)", "").replace("주식회사", "").replace(" ", "").upper()


def match_companies(companies: list[Company], query: str) -> list[Company]:
    """종목코드(6자리)나 회사명으로 찾는다.

    이름이 정확히 같은 회사가 있으면 그 회사만, 없으면 이름에 검색어가 들어간 회사들을 돌려준다.
    """
    q = query.strip()
    if len(q) == 6 and q.isdigit():
        return [c for c in companies if c.stock_code == q]
    key = normalize_name(q)
    exact = [c for c in companies if normalize_name(c.name) == key]
    if exact:
        return exact
    return [c for c in companies if key in normalize_name(c.name)]


def _error_from_xml(content: bytes) -> DartError:
    """zip을 기대한 요청에 오류가 나면, zip 대신 상태 코드가 담긴 XML이 온다."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return DartError("?", "응답을 해석하지 못했습니다")
    return DartError(root.findtext("status") or "?", root.findtext("message") or "")


def load_api_key() -> str:
    load_dotenv(PROJECT_ROOT / ".env")
    key = os.environ.get("DART_API_KEY", "").strip()
    if not key:
        raise RuntimeError("DART_API_KEY가 없습니다. .env.example을 복사해 .env를 만들고 키를 넣어 주세요.")
    return key


class DartClient:
    def __init__(self, api_key: str | None = None, cache_dir: Path = CACHE_DIR, timeout: float = 30.0):
        self._key = api_key or load_api_key()
        self._cache_dir = cache_dir
        self._http = httpx.Client(base_url=BASE_URL, timeout=timeout)
        self._companies: list[Company] | None = None

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> DartClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _get(self, path: str, **params) -> httpx.Response:
        resp = self._http.get(path, params={"crtfc_key": self._key, **params})
        if resp.is_error:
            # httpx 예외 메시지에는 URL 전체(= API 키)가 찍히므로, 경로와 상태 코드만 남긴다.
            raise DartError(f"HTTP {resp.status_code}", path)
        return resp

    def _get_json(self, path: str, **params) -> dict:
        data = self._get(path, **params).json()
        if data.get("status") != "000":
            raise DartError(data.get("status", "?"), data.get("message", ""))
        return data

    def companies(self) -> list[Company]:
        """상장사 목록. 처음 한 번만 DART에서 받아 data/raw/corp_codes.json에 저장해 두고 다시 쓴다."""
        if self._companies is None:
            cache = self._cache_dir / "corp_codes.json"
            if cache.exists():
                rows = json.loads(cache.read_text(encoding="utf-8"))
                self._companies = [Company(**row) for row in rows]
            else:
                self._companies = self._download_corp_codes()
                cache.parent.mkdir(parents=True, exist_ok=True)
                rows = [dataclasses.asdict(c) for c in self._companies]
                cache.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return self._companies

    def _download_corp_codes(self) -> list[Company]:
        content = self._get("corpCode.xml").content
        if not zipfile.is_zipfile(io.BytesIO(content)):
            raise _error_from_xml(content)
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            xml_bytes = zf.read(zf.namelist()[0])
        return parse_corp_codes(xml_bytes)

    def document(self, rcept_no: str) -> dict[str, bytes]:
        """공시서류 원본(zip)을 받아 {파일 이름: 내용}으로 돌려준다.

        받은 zip은 data/raw/docs에 저장해 두고 다시 쓴다.
        """
        cache = self._cache_dir / "docs" / f"{rcept_no}.zip"
        if cache.exists():
            content = cache.read_bytes()
        else:
            content = self._get("document.xml", rcept_no=rcept_no).content
            if not zipfile.is_zipfile(io.BytesIO(content)):
                raise _error_from_xml(content)
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(content)
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            return {name: zf.read(name) for name in zf.namelist()}

    def find_company(self, query: str) -> list[Company]:
        return match_companies(self.companies(), query)

    def key_accounts(self, corp_code: str, year: int, report: str = "annual") -> list[dict]:
        """단일회사 주요계정: 매출액, 영업이익, 당기순이익, 자산·부채·자본총계 등.

        금액은 원 단위 정수로 바꿔 돌려준다. 해당 보고서가 없으면 빈 목록.
        """
        try:
            data = self._get_json(
                "fnlttSinglAcnt.json",
                corp_code=corp_code,
                bsns_year=str(year),
                reprt_code=REPORT_CODES[report],
            )
        except DartError as e:
            if e.status == NO_DATA:
                return []
            raise
        return [
            {
                "account": item.get("account_nm"),
                "statement": item.get("sj_nm"),  # 재무상태표 / 손익계산서
                "basis": "연결" if item.get("fs_div") == "CFS" else "별도",
                "current_period": item.get("thstrm_nm"),  # 예: 제 57 기
                "current": parse_amount(item.get("thstrm_amount")),
                "previous_period": item.get("frmtrm_nm"),
                "previous": parse_amount(item.get("frmtrm_amount")),
                "before_previous": parse_amount(item.get("bfefrmtrm_amount")),
                "currency": item.get("currency"),
                "rcept_no": item.get("rcept_no"),  # 이 숫자가 나온 공시의 접수번호
            }
            for item in data.get("list", [])
        ]
