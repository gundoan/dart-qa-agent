# dart-qa-agent

전자공시(DART) 데이터를 근거로 기업의 재무 숫자와 그 이유를 답하는 금융 Q&A 에이전트입니다.

> 진행 중 (2026-12-31 시작)

## 하려는 것

- 재무 숫자는 OpenDART API를 도구로 불러 정확한 값을 가져온다 (Tool Calling)
- "왜 그런가"는 사업보고서 본문에서 찾아 출처와 함께 답한다 (RAG)
- 테스트 질문 세트로 정답률, 응답 시간, 질문당 비용을 재고, 도구를 쓰지 않을 때와 비교한다

## 대상 회사

삼성전자, 현대자동차, LG에너지솔루션, 셀트리온, NAVER, 한화에어로스페이스, HD현대중공업, CJ제일제당 (업종이 겹치지 않게 고름, 이유는 [결정 7번](docs/decisions.md))

## 진행 상황

- [x] 프로젝트 시작, 결정 기록 ([docs/decisions.md](docs/decisions.md))
- [x] DART 클라이언트: 회사 찾기, 재무제표 주요계정 조회 (대상 회사 8곳 확인)
- [ ] 사업보고서 본문 받기
- [ ] 문서 검색 (RAG)
- [ ] 에이전트 (Tool Calling)
- [ ] 평가

## 실행

`.env.example`을 복사해 `.env`를 만들고 OpenDART 인증키를 넣습니다. `.env`는 깃에 올리지 않습니다.

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"

python scripts/check_companies.py   # 대상 회사 8곳이 조회되는지 확인
pytest                              # 테스트
```
