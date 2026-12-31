import uuid

import pytest
from qdrant_client import QdrantClient

from dart_qa.search import ReportIndex, passage_text, point_id

KEYWORDS = ["반도체", "자동차", "배터리", "식품", "수주", "손실"]


class FakeEmbedder:
    """키워드가 몇 번 나오는지로 만든 작은 벡터. 진짜 모델 없이 검색 흐름만 시험한다."""

    dim = len(KEYWORDS) + 1

    def _vector(self, text: str) -> list[float]:
        return [float(text.count(k)) for k in KEYWORDS] + [0.1]  # 0벡터가 되지 않게

    def embed_documents(self, texts):
        return [self._vector(t) for t in texts]

    def embed_query(self, text):
        return self._vector(text)


def chunk(chunk_id: str, company: str, text: str, section: str = "II. 사업의 내용 > 1. 사업의 개요") -> dict:
    return {
        "id": chunk_id,
        "company": company,
        "stock_code": "000000",
        "corp_code": "00000000",
        "year": 2025,
        "report": "사업보고서",
        "rcept_no": chunk_id.split("-")[0],
        "section": section,
        "text": text,
        "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={chunk_id.split('-')[0]}",
    }


CHUNKS = [
    chunk("1-0000", "삼성전자", "메모리 반도체 수요가 늘었습니다. 반도체 가격도 올랐습니다."),
    chunk("1-0001", "삼성전자", "스마트폰 판매가 줄었습니다."),
    chunk("2-0000", "현대자동차", "자동차 판매가 늘었습니다. 전기 자동차 비중이 커졌습니다."),
    chunk("3-0000", "CJ제일제당", "식품 사업은 성장했지만 바이오 사업 손실로 순손실을 냈습니다.", "IV. 이사의 경영진단 및 분석의견 > 2. 개요"),
]


@pytest.fixture
def index():
    idx = ReportIndex(QdrantClient(":memory:"), FakeEmbedder())
    idx.build(CHUNKS)
    yield idx
    idx.close()


def test_passage_text_puts_company_and_section_first():
    text = passage_text(CHUNKS[3])
    assert text.startswith("CJ제일제당 2025년 사업보고서 | IV. 이사의 경영진단 및 분석의견 > 2. 개요\n")
    assert text.endswith(CHUNKS[3]["text"])


def test_point_id_is_a_stable_uuid():
    assert point_id("1-0000") == point_id("1-0000")
    assert point_id("1-0000") != point_id("1-0001")
    uuid.UUID(point_id("1-0000"))  # UUID가 아니면 예외


def test_search_returns_the_closest_chunk_with_its_source(index):
    hit = index.search("반도체 업황", k=1)[0]
    assert hit.id == "1-0000"
    assert hit.company == "삼성전자"
    assert hit.section == "II. 사업의 내용 > 1. 사업의 개요"
    assert hit.url.endswith("rcpNo=1")


def test_company_filter_limits_results_to_that_company(index):
    hits = index.search("반도체", company="현대자동차", k=5)
    assert [h.company for h in hits] == ["현대자동차"]


def test_rebuilding_replaces_instead_of_adding(index):
    index.build(CHUNKS)
    assert index.count() == len(CHUNKS)
