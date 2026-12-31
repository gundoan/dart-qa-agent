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
- [x] 사업보고서 본문: 8개사 2025년 사업보고서에서 사업의 내용·경영진단 목차를 꺼내 청크 818개로 나눔
- [x] 문서 검색 (RAG): bge-m3 임베딩 + Qdrant 로컬 모드, 회사 필터 (질문 하나 검색 약 0.1~0.2초)
- [x] 에이전트 (Tool Calling): Messages API + 직접 짠 도구 루프, 도구 2개. 첫 실제 실행(Haiku 5.5)에서 도구 두 개를 한 번에 불러 7.3초 · $0.0017에 답했고, 답의 숫자와 이유가 사업보고서 원문과 일치
- [x] 평가: 25문항 × 3개 모델 × 도구 유무. 도구를 쓰면 Haiku 24/25 · Sonnet 25/25 · Opus 24/25, 도구 없이는 4 · 15 · 12/25. 질문당 비용은 Haiku $0.0010 · Sonnet $0.0205 · Opus $0.0376 ([eval/results.md](eval/results.md))
- [x] 평가에서 찾은 문제 고치기 (v2): "직접 계산하지 않는다"는 지시와 비율 질문이 부딪쳐, 비율 문항 9번 중 8번은 모델이 지시를 어기고 직접 계산했고 지시를 지킨 1번(Opus)은 답을 못 했다. 도구가 영업이익률·순이익률·부채비율을 계산하게 바꾼 뒤 Opus도 3/3, Haiku 전체 재측정은 24/25로 다른 문항이 나빠지지 않았다 (결정 21번)
- [ ] 남은 개선 후보: 검색어가 한쪽으로 쏠려 핵심 문단을 놓치는 문제 (Haiku D2). 키워드 검색 혼합, 다시 찾기

## 코드 구성

| 파일 | 하는 일 |
|---|---|
| `src/dart_qa/dart.py` | OpenDART API 클라이언트: 회사 찾기, 재무제표 주요계정, 공시 원본 받기 |
| `src/dart_qa/report.py` | 사업보고서 원문(XML) 파서: 목차 경로가 붙은 문단과 표 행으로 바꾼다 |
| `src/dart_qa/chunking.py` | 본문을 검색용 청크(최대 800자)로 자른다 |
| `src/dart_qa/search.py` | 청크를 임베딩해 Qdrant에 넣고, 질문과 가까운 청크를 찾는다 (회사 필터) |
| `src/dart_qa/tools.py` | 에이전트의 도구 두 개: 재무 숫자 조회(계산까지), 사업보고서 검색 |
| `src/dart_qa/agent.py` | 도구 루프: Claude가 도구를 부르면 실행해 돌려주고, 토큰·비용·시간을 기록한다 |
| `scripts/build_corpus.py` | 대상 회사 8곳의 사업보고서 → `data/processed/chunks.jsonl` |
| `scripts/build_index.py` | 청크 → 검색 인덱스(`data/index/qdrant`), 예시 질문으로 확인 |
| `scripts/search.py` | 질문을 넣어 직접 검색해 보기 |
| `scripts/ask.py` | 에이전트에게 질문하기 (답 + 도구 호출·토큰·비용·시간 기록) |
| `src/dart_qa/grading.py` | 평가 자동 채점: 답에서 금액·비율·핵심어·결론을 찾는다 |
| `eval/questions.jsonl` | 평가 질문 25개와 정답 (DART 숫자, 사업보고서 원문에서 뽑음) |
| `scripts/run_eval.py` | 평가 세트를 한 설정(모델 × 도구 유무)으로 돌려 `eval/runs/`에 기록 |
| `scripts/eval_report.py` | 실행 기록과 사람 판정(`eval/reviews.jsonl`)을 모아 `eval/results.md` 표를 만든다 |

## 실행

`.env.example`을 복사해 `.env`를 만들고 OpenDART 인증키를 넣습니다. `.env`는 깃에 올리지 않습니다.

Claude API는 `ant auth login`으로 로그인하거나 `.env`에 `ANTHROPIC_API_KEY`를 넣습니다 (ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart, Windows는 https://github.com/anthropics/anthropic-cli/releases 의 zip을 풀어 씁니다).

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"

python scripts/check_companies.py   # 대상 회사 8곳이 조회되는지 확인
python scripts/build_corpus.py      # 사업보고서 본문 → data/processed/chunks.jsonl
python scripts/build_index.py       # 청크 → 검색 인덱스 (처음엔 임베딩 모델 2.3GB를 받음, CPU로 약 30분)
python scripts/search.py "순손실을 낸 이유" --company CJ제일제당   # 검색해 보기
python scripts/ask.py "CJ제일제당이 2025년에 순손실을 낸 이유는?"      # 에이전트에게 질문
python scripts/run_eval.py --model claude-haiku-5-5            # 평가 (도구 사용)
python scripts/run_eval.py --model claude-haiku-5-5 --no-tools # 평가 (도구 없이)
python scripts/run_eval.py --model claude-opus-5-6 --ids B2,B3,C2  # 일부 문항만 다시
python scripts/eval_report.py       # 평가 결과 표 → eval/results.md
pytest                              # 테스트
```
