# dart-qa-agent

전자공시(DART) 데이터를 근거로 기업의 재무 숫자와 실적의 이유를 출처와 함께 답하는 금융 Q&A 에이전트입니다.

금융 질문에는 정확한 숫자와 출처가 필요한데, LLM은 기억에 기대 그럴듯하지만 틀린 숫자를 말할 수 있습니다. 이 에이전트는 숫자를 OpenDART API 도구로 가져오고, 이유는 사업보고서 본문 검색(RAG)으로 찾아 답합니다. 그리고 "도구와 검색을 붙이면 얼마나 정확해지고, 그 대가로 비용과 시간이 얼마나 드는가"를 평가로 잽니다. 같은 도구는 [MCP 서버](#mcp-서버)로도 공개했습니다.

> 2026-12 시작 · 진행 중

## 결과 한눈에 보기

평가 질문 25개를 모델 3개 × 도구 유무로, 같은 조건에서 돌린 결과입니다 (에이전트 v1).

| 모델 | 도구 없이 | 도구 사용 | 질문당 비용 (도구 사용) | 평균 시간 (도구 사용) |
|---|---|---|---|---|
| Claude Haiku 5.5 | 4/25 | **24/25** | $0.0010 | 5.4초 |
| Claude Sonnet 5.6 | 15/25 | **25/25** | $0.0205 | 6.5초 |
| Claude Opus 5.6 | 12/25 | **24/25** | $0.0376 | 7.0초 |

- 도구는 세 모델 모두의 정확도를 크게 올렸습니다. 도구 없이는 2025년 숫자를 모른다고 하거나(Haiku) 대략적인 값만 말했고(Sonnet·Opus), 기억으로 말한 숫자에는 틀린 것도 섞였습니다.
- 기본 모델은 **Haiku 5.5 + 도구**입니다. 도구를 쓰면 세 모델의 정확도 차이가 1문항 이내인데, 질문당 비용은 Haiku가 Sonnet의 약 1/20입니다.
- 평가에서 찾은 문제를 고친 현재 버전(v2)의 Haiku는 25문항 24/25, 질문당 $0.0011 · 5.7초입니다 ([개선 기록](#개선-기록)).
- 검색 품질도 따로 쟀습니다. 질문을 그대로 검색하면 10문항 모두 상위 5개 안에 정답 근거가 나왔고(Hit@5 10/10), Haiku가 놓친 1문항은 모델이 검색어에 덧붙인 낱말 때문이었습니다 ([검색 품질 평가](eval/retrieval.md)).

모든 설정의 유형별 점수와 실패 문항은 [eval/results.md](eval/results.md)에 있습니다.

## 예시

> **질문:** CJ제일제당의 2025년 영업이익은 얼마이고, 왜 줄었어?

에이전트는 첫 응답에서 도구 두 개를 함께 불렀습니다. `get_financials(company="CJ제일제당", year=2025)`로 숫자를, `search_reports(company="CJ제일제당", query="CJ제일제당 2025년 영업이익 감소 원인")`로 사업보고서의 설명을 가져와 답했습니다. 6.0초, $0.0014가 들었습니다 (Haiku 5.5, v2 평가 기록의 E3 문항, 채점 통과).

<details>
<summary>답 전체 보기</summary>

**CJ제일제당의 2025년 연결 영업이익은 1조 2,336억원으로, 전년(1조 4,521억원) 대비 15.0% 줄었습니다.** 영업이익률은 4.5%로 전년 5.3%에서 0.8%p 낮아졌습니다.

**감소 원인**

- **BIO사업 부진:** 영업이익이 전년 대비 35.1% 줄어 2,021억원이 됐습니다. 트립토판, 스페셜티 아미노산 등 고수익 제품의 경쟁이 심해지고 판가가 떨어진 것이 주된 이유입니다. 매출도 6.3% 감소했습니다.
- **식품 부문 원가 부담:** 식품 영업이익은 15.3% 줄어 5,254억원이 됐습니다. 회사는 식품 전반의 원가 부담과 국내 내수 소비 침체를 영향 요인으로 들었습니다. 해외식품 성장이 이를 일부 상쇄했습니다.
- **물류 부문:** 영업이익이 2.8% 줄어 5,061억원이 됐습니다. 해상운임 하락과 대형 건설현장 공사 종료가 글로벌·건설사업 매출 감소로 이어졌습니다.

매출은 27조 3,426억원으로 0.4% 늘었습니다. 해외식품 확장이 국내 부진을 상쇄했습니다.

**참고 사항**

- 당기 중 F&C부문 종속기업 14개사의 매각 계약(SPA)을 체결해, 이 부문 손익은 중단영업손익으로 표시됐습니다. 전기 수치도 이에 맞춰 재작성된 값입니다.
- 당기순이익은 4,170억원 적자(전년 3,459억원 흑자)로 적자 전환했습니다. 법인세차감전 순이익은 649억원으로 88.7% 줄었습니다.
- 회사는 2026년 하반기 중국산 라이신에 대한 미국 반덤핑 관세 등 보호무역조치가 본격화되면 BIO 판가가 회복될 것으로 기대하고 있습니다. 다만 단기간 내 업황 회복은 제한적일 것으로 봤습니다.

**출처**
- 숫자: CJ제일제당 2025 사업보고서 (https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260316001116)
- 설명: CJ제일제당 사업보고서 > IV. 이사의 경영진단 및 분석의견 > 3. 재무상태 및 영업실적, 2. 개요 (https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260316001116)

</details>

## 구조

```mermaid
flowchart LR
    Q["질문"] --> L["도구 루프<br/>Claude Messages API"]
    L -- "재무 숫자" --> F["get_financials<br/>OpenDART 재무제표 API<br/>증감률·비율은 코드로 계산"]
    L -- "실적의 이유" --> S["search_reports<br/>bge-m3 임베딩 + Qdrant"]
    S --- C[("사업보고서 청크 818개<br/>8개사 · 2025년")]
    F --> L
    S --> L
    L --> A["답 + 출처 링크"]
```

1. **도구 루프**: 프레임워크 없이 Anthropic Messages API로 직접 짰습니다. Claude가 도구를 부르면(`stop_reason`이 `tool_use`) 실행해 결과를 돌려주고, 질문마다 API 호출 수·토큰·비용·시간을 기록합니다. 한 질문에 API 호출은 최대 10번입니다. 도구 정의와 시스템 프롬프트는 프롬프트 캐싱으로 재사용합니다.
2. **get_financials (재무 숫자)**: OpenDART 재무제표 주요계정을 조회해 금액을 '27조 3,426억원'처럼 바꾸고, 전년 대비 증감률, 흑자·적자 전환, 영업이익률·순이익률·부채비율을 코드로 계산해 줍니다. 모델이 큰 숫자를 옮기거나 계산하다 틀릴 여지를 없애고, 계산은 테스트로 확인합니다.
3. **search_reports (실적의 이유)**: 사업보고서 원문(XML)에서 'II. 사업의 내용'과 'IV. 이사의 경영진단 및 분석의견'을 꺼내, 소제목 안에서 최대 800자(겹침 최대 150자)씩 청크 818개로 자릅니다. 청크 앞에 회사·목차를 붙여 BAAI/bge-m3로 임베딩하고 Qdrant(로컬 모드)에 넣습니다. 회사를 알면 그 회사 안에서만 찾고(질문 하나 약 0.1~0.2초), 결과마다 목차 경로와 DART 원문 링크가 붙어 답의 출처가 됩니다.

재무 숫자는 DART에서 조회되는 상장사면 물어볼 수 있습니다. 본문 검색은 8개사의 2025년 사업보고서가 대상입니다: 삼성전자, 현대자동차, LG에너지솔루션, 셀트리온, NAVER, 한화에어로스페이스, HD현대중공업, CJ제일제당 (업종이 겹치지 않게 고름, 이유는 [결정 7번](docs/decisions.md)).

## MCP 서버

같은 도구 두 개(get_financials, search_reports)를 [MCP](https://modelcontextprotocol.io)(Model Context Protocol) 서버로도 공개합니다. MCP를 지원하는 앱(예: Claude Desktop)에 연결하면, 그 앱의 모델이 이 도구로 DART 숫자와 사업보고서 본문을 직접 찾아 답합니다. 에이전트와 같은 도구 정의와 코드를 그대로 쓰고, 모델은 앱이 돌리므로 이 서버는 Claude API를 부르지 않습니다 ([결정 22번](docs/decisions.md)).

`pip install -e .` 후 MCP 클라이언트 설정에 다음처럼 넣습니다 (Claude Desktop은 `%APPDATA%\Claude\claude_desktop_config.json`). 경로는 저장소를 받은 위치로 바꿉니다.

```json
{
  "mcpServers": {
    "dart-qa": {
      "command": "C:\\path\\to\\dart-qa-agent\\.venv\\Scripts\\dart-qa-mcp.exe"
    }
  }
}
```

- **통신**: stdio입니다. 앱이 이 컴퓨터에서 서버를 실행하므로 DART 키(`.env`)와 검색 인덱스가 밖으로 나가지 않습니다.
- **확인**: `scripts/check_mcp.py`로 서버를 띄워 SDK의 MCP 클라이언트로 연결했습니다. get_financials 0.4초, search_reports는 첫 호출 10.8초(임베딩 모델 불러오기), 두 번째부터 0.1초였습니다. 잘못된 입력은 오류 결과로, 없는 도구는 MCP 오류로 돌아옵니다. 실제 앱(Claude Desktop 등)에서는 아직 연결해 보지 않았습니다.
- **한계**: 검색 인덱스(Qdrant 로컬 모드)는 한 번에 한 프로세스만 열 수 있습니다. 서버가 한 번 검색한 뒤로는, 서버가 떠 있는 동안 `ask.py`나 `run_eval.py`를 함께 쓸 수 없습니다.

## 평가 방법

- 질문 25개, 여섯 유형: 숫자 조회 6, 증감·계산 5, 비교 2, 이유·설명 6, 숫자+이유 3, 함정 3 ([eval/questions.jsonl](eval/questions.jsonl))
- 정답은 모두 DART 재무 API 값과 사업보고서 원문 문장에서 뽑았습니다.
- 채점은 금액(±0.1%), 비율(±0.1%p), 핵심어, 결론을 자동으로 봅니다. 함정 문항처럼 규칙으로 판정하기 어려운 답은 사람이 읽고 판정해 [eval/reviews.jsonl](eval/reviews.jsonl)에 남기고, 사람 판정을 자동 채점보다 우선합니다.
- 질문마다 시간과 비용을 기록합니다. 모든 실행 기록은 [eval/runs/](eval/runs/)에 있습니다.
- 검색 품질은 따로 잽니다. 검색이 필요한 10문항마다 답의 근거가 되는 원문 구절을 정해 두고([eval/retrieval_gold.jsonl](eval/retrieval_gold.jsonl)), 그 구절이 든 청크가 검색 결과 몇 번째에 나오는지로 Hit@k와 MRR을 잽니다. 질문을 그대로 검색할 때(검색기 성능)와 에이전트가 실제로 쓴 검색어로 검색할 때를 나눠 봅니다 ([결정 23번](docs/decisions.md)).

## 개선 기록

**v1 → v2: 평가 기록에서 프롬프트 모순을 찾아 고침** ([결정 21번](docs/decisions.md))

- 발견: v1 프롬프트는 "직접 계산하지 않는다"였는데, 도구는 비율을 주지 않았습니다. 평가 기록을 다시 보니 비율 문항 9번(3개 모델 × 3문항) 중 8번은 모델이 지시를 어기고 직접 계산했고, 지시를 지킨 1번(Opus C2)만 답을 못 해 실패했습니다. 점수로는 한 문항이었지만, 실제로는 모델마다 모순을 제각각 풀고 있었습니다.
- 수정: 도구가 영업이익률·순이익률·부채비율을 계산해 주고, 프롬프트는 "도구 값을 그대로 쓰고, 그 밖의 계산이 필요하면 계산식을 함께 적는다"로 바꿨습니다.
- 재측정: 비율 문항에서 Opus 2/3 → 3/3, Sonnet 3/3. Haiku는 25문항 전체를 다시 돌려 다른 문항이 나빠지지 않았음을 확인했습니다 (24/25 → 24/25).

**자동 채점이 통과시킨 오답을 사람 판정으로 잡음 (Haiku D2)**

- 한화에어로스페이스의 실적 이유를 묻는 문항에서 자동 채점은 '해양'이라는 낱말로 통과시켰지만, 답은 핵심 이유(한화오션 연결 편입)를 찾지 못했습니다. 같은 문항에서 Sonnet·Opus가 짚은 기준에 못 미쳐 실패로 판정했습니다.
- 검색 품질 평가로 원인을 좁혔습니다. 질문을 그대로 검색하면 근거 문단이 4위인데, Haiku가 검색어에 '방산 수출'을 덧붙이자 7위로 밀려 받은 5개 밖으로 나갔습니다. 실패의 원인은 검색기가 아니라 모델이 만든 검색어였습니다 ([결정 23번](docs/decisions.md)).

## 한계와 다음 할 일

- **검색어 쏠림**: Haiku가 검색어에 짐작한 낱말('방산 수출')을 덧붙여 핵심 문단을 놓쳤습니다(D2, 근거 4위 → 7위). 질문 원문으로도 함께 검색하기, 키워드 검색(BM25) 섞기를 검색 품질 지표로 비교할 예정입니다.
- **범위**: 본문 검색은 8개사, 2025년 사업보고서 한 해, 두 목차만 다룹니다.
- **평가 규모**: 25문항이라 모델 간 1~2문항 차이는 우연일 수 있고, 문항마다 한 번씩 돌린 결과입니다. 핵심어 채점은 일반론으로도 통과할 수 있어 사람 판정으로 보완합니다.
- **대화**: 지금은 한 번 묻고 답하는 구조입니다. 이어지는 질문(멀티턴)이 다음 할 일입니다.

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
python scripts/eval_retrieval.py    # 검색 품질 평가 → eval/retrieval.md (Claude API를 쓰지 않음)
python scripts/check_mcp.py         # MCP 서버를 띄워 도구 호출 확인 (Claude API를 쓰지 않음)
pytest                              # 테스트
```

## 코드 구성

| 파일 | 하는 일 |
|---|---|
| `src/dart_qa/dart.py` | OpenDART API 클라이언트: 회사 찾기, 재무제표 주요계정, 공시 원본 받기 |
| `src/dart_qa/report.py` | 사업보고서 원문(XML) 파서: 목차 경로가 붙은 문단과 표 행으로 바꾼다 |
| `src/dart_qa/chunking.py` | 본문을 검색용 청크(최대 800자)로 자른다 |
| `src/dart_qa/search.py` | 청크를 임베딩해 Qdrant에 넣고, 질문과 가까운 청크를 찾는다 (회사 필터) |
| `src/dart_qa/tools.py` | 에이전트의 도구 두 개: 재무 숫자 조회(계산까지), 사업보고서 검색 |
| `src/dart_qa/agent.py` | 도구 루프: Claude가 도구를 부르면 실행해 돌려주고, 토큰·비용·시간을 기록한다 |
| `src/dart_qa/mcp_server.py` | MCP 서버: 같은 도구 두 개를 MCP(stdio)로 공개한다 |
| `src/dart_qa/grading.py` | 평가 자동 채점: 답에서 금액·비율·핵심어·결론을 찾는다 |
| `src/dart_qa/retrieval_eval.py` | 검색 품질 평가: 정답 근거가 든 청크의 순위로 Hit@k와 MRR을 계산한다 |
| `scripts/build_corpus.py` | 대상 회사 8곳의 사업보고서 → `data/processed/chunks.jsonl` |
| `scripts/build_index.py` | 청크 → 검색 인덱스(`data/index/qdrant`), 예시 질문으로 확인 |
| `scripts/search.py` | 질문을 넣어 직접 검색해 보기 |
| `scripts/ask.py` | 에이전트에게 질문하기 (답 + 도구 호출·토큰·비용·시간 기록) |
| `scripts/run_eval.py` | 평가 세트를 한 설정(모델 × 도구 유무)으로 돌려 `eval/runs/`에 기록 |
| `scripts/eval_report.py` | 실행 기록과 사람 판정(`eval/reviews.jsonl`)을 모아 `eval/results.md` 표를 만든다 |
| `scripts/check_mcp.py` | MCP 서버를 하위 프로세스로 띄워 도구 목록, 호출, 오류 응답, 걸린 시간을 확인한다 |
| `scripts/eval_retrieval.py` | 질문 그대로와 에이전트의 실제 검색어로 검색 품질을 재서 `eval/retrieval.md`에 쓴다 |
| `eval/questions.jsonl` | 평가 질문 25개와 정답 (DART 숫자, 사업보고서 원문에서 뽑음) |
| `eval/retrieval_gold.jsonl` | 검색이 필요한 10문항의 정답 근거 구절 |

## 개발 방식

- Claude Code(AI 코딩 도구)로 구현하고, 테스트 83개(`pytest`)와 위 평가로 검증했습니다.
- 왜 그렇게 만들었는지는 [docs/decisions.md](docs/decisions.md)에 결정 23개로 남겼습니다. 예를 들어 프레임워크 대신 도구 루프를 직접 짠 이유(15번), 계산을 도구로 옮긴 이유(16번), 기본 모델을 Haiku로 정한 근거(20번), MCP 서버를 같은 도구 정의로 만든 이유(22번)가 있습니다.
