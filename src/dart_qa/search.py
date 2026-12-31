"""사업보고서 청크를 벡터로 바꿔 Qdrant에 넣고, 질문과 가까운 청크를 찾는다. (결정 12~14번)

- 벡터 저장소: Qdrant 로컬 모드. 서버 없이 data/index/qdrant 폴더에 파일로 저장한다.
  서버로 옮길 때는 QdrantClient(url=...)로 바꾸기만 하면 나머지 코드는 그대로다.
- 임베딩: BAAI/bge-m3를 이 컴퓨터에서 돌린다. 무료이고 문서가 밖으로 나가지 않는다.
- 청크 앞에 '회사 연도 보고서 | 목차 경로'를 붙여 임베딩한다.
  본문에는 회사 이름 대신 '당사는'이라고만 쓰여 있어서, 붙이지 않으면 어느 회사 이야기인지 벡터에 담기지 않는다.
- 회사를 알면 그 회사 청크 안에서만 찾는다 (Qdrant의 payload 필터).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from qdrant_client import QdrantClient, models

from dart_qa.dart import PROJECT_ROOT

CHUNKS_PATH = PROJECT_ROOT / "data" / "processed" / "chunks.jsonl"
INDEX_PATH = PROJECT_ROOT / "data" / "index" / "qdrant"
COLLECTION = "reports"
EMBED_MODEL = "BAAI/bge-m3"


class Embedder(Protocol):
    """글자를 벡터로 바꾸는 것. 테스트에서는 진짜 모델 대신 가짜를 끼운다."""

    dim: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class LocalEmbedder:
    """sentence-transformers로 이 컴퓨터(CPU)에서 임베딩한다.

    벡터는 길이를 1로 맞춰(normalize) 코사인 유사도로 비교한다.
    질문과 문서는 encode_query / encode_document로 따로 만든다. 질문용 접두어가 필요한 모델
    (예: e5의 'query: ')로 바꿔도 모델 설정에 따라 알아서 붙는다. bge-m3는 접두어가 없다.
    """

    def __init__(self, model_name: str = EMBED_MODEL, batch_size: int = 16):
        from sentence_transformers import SentenceTransformer  # 불러오는 데 몇 초 걸려서 쓸 때만

        self._model = SentenceTransformer(model_name, device="cpu")
        self._batch_size = batch_size
        self.dim = self._model.get_embedding_dimension()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._model.encode_document(
            list(texts), batch_size=self._batch_size, normalize_embeddings=True, show_progress_bar=False
        )
        return vectors.tolist()

    def embed_query(self, text: str) -> list[float]:
        return self._model.encode_query([text], normalize_embeddings=True)[0].tolist()


@dataclass(frozen=True)
class Hit:
    """검색 결과 하나. 답할 때 출처(회사, 목차, 링크)로 쓴다."""

    score: float  # 코사인 유사도 (1에 가까울수록 가깝다)
    id: str
    company: str
    section: str
    text: str
    url: str


def load_chunks(path: Path = CHUNKS_PATH) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def passage_text(chunk: dict) -> str:
    """임베딩할 글자: 본문 앞에 회사·연도·보고서·목차를 붙인다."""
    return f"{chunk['company']} {chunk['year']}년 {chunk['report']} | {chunk['section']}\n{chunk['text']}"


def point_id(chunk_id: str) -> str:
    """Qdrant의 점 ID는 정수나 UUID만 된다. 청크 ID로 늘 같은 UUID를 만들어, 다시 넣으면 덮어쓰게 한다."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"dart-qa-agent/{chunk_id}"))


class ReportIndex:
    def __init__(self, client: QdrantClient, embedder: Embedder, collection: str = COLLECTION):
        self.client = client
        self.embedder = embedder
        self.collection = collection

    @classmethod
    def open(cls, path: Path = INDEX_PATH, embedder: Embedder | None = None) -> ReportIndex:
        """디스크에 저장된 인덱스를 연다. 로컬 모드는 한 번에 한 프로세스만 열 수 있다."""
        path.mkdir(parents=True, exist_ok=True)
        return cls(QdrantClient(path=str(path)), embedder or LocalEmbedder())

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> ReportIndex:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def build(
        self,
        chunks: list[dict],
        batch_size: int = 64,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> None:
        """컬렉션을 새로 만들고 청크를 모두 넣는다. 청크를 바꿨으면 처음부터 다시 만든다."""
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection,
            vectors_config=models.VectorParams(size=self.embedder.dim, distance=models.Distance.COSINE),
        )
        for start in range(0, len(chunks), batch_size):
            batch = chunks[start : start + batch_size]
            vectors = self.embedder.embed_documents([passage_text(c) for c in batch])
            points = [
                models.PointStruct(id=point_id(c["id"]), vector=v, payload=c) for c, v in zip(batch, vectors)
            ]
            self.client.upsert(self.collection, points=points)
            if on_progress:
                on_progress(start + len(batch), len(chunks))

    def count(self) -> int:
        return self.client.count(self.collection, exact=True).count

    def search(self, query: str, company: str | None = None, k: int = 5) -> list[Hit]:
        """질문과 가장 가까운 청크 k개. company를 주면 그 회사 청크 안에서만 찾는다."""
        query_filter = None
        if company:
            query_filter = models.Filter(
                must=[models.FieldCondition(key="company", match=models.MatchValue(value=company))]
            )
        response = self.client.query_points(
            self.collection,
            query=self.embedder.embed_query(query),
            query_filter=query_filter,
            limit=k,
            with_payload=True,
        )
        return [
            Hit(
                score=p.score,
                id=p.payload["id"],
                company=p.payload["company"],
                section=p.payload["section"],
                text=p.payload["text"],
                url=p.payload["url"],
            )
            for p in response.points
        ]
