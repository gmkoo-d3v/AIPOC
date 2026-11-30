# DocuMind · 독자에 맞춰 문서를 다시 쓰는 AI

DocuMind는 같은 문서를 일반인·대학생·실무자·전문가에게 맞춰 재작성하고, 평가 모델의 피드백으로 결과를 개선하는 3인 팀 프로젝트입니다. 저는 사용자가 재작성을 제어하는 흐름, 우수사례 검색, 데이터 탐색과 내보내기를 맡았습니다. [원본 팀 저장소](https://github.com/Bjs-coder-kr/AIPOC)

![DocuMind에서 맡은 세 가지 기능과 사용자 흐름](docs/infographics/contribution-overview.png)

**기술 스택**　Python · Streamlit · ChromaDB · SQLite · LangChain · rank_bm25 · reportlab

## 팀 프로젝트 당시의 개인 기여

팀의 초기 Actor-Critic 루프는 문서를 생성하고 평가하는 기능을 제공했습니다. 저는 매 시도의 상태를 화면에 전달해 사용자가 결과를 수락하거나 재시도할 수 있게 했고, 추가 개선 중 점수가 떨어지면 최고 점수의 결과를 복원하도록 확장했습니다. [팀의 초기 Actor-Critic 생성·평가 루프](https://github.com/gmkoo-d3v/AIPOC/commit/423020e)

| 맡은 기능 | 구현한 내용 | 대표 커밋 |
|---|---|---|
| 최적화 실행 제어 | 생성·평가 도중의 상태를 Streamlit 세션과 연결하고 수락·1회 재시도·자동 진행을 구현 | [상태 관리와 최고 결과 복원](https://github.com/gmkoo-d3v/AIPOC/commit/76aaf60) · [수락·재시도·자동 진행 버튼](https://github.com/gmkoo-d3v/AIPOC/commit/30f4f66) |
| 우수사례 검색·저장 | 재작성에 참고할 예시를 임베딩과 BM25로 검색하고, 임베딩 제공자별로 컬렉션을 분리 | [재작성 프롬프트에 우수사례 연결](https://github.com/gmkoo-d3v/AIPOC/commit/76aaf60) · [임베딩 제공자별 컬렉션 분리](https://github.com/gmkoo-d3v/AIPOC/commit/4d1ba9a) |
| 데이터 탐색·내보내기 | ChromaDB의 문서·메타데이터와 SQLite의 분석 이력·사용자 목록을 조회하고, 우수사례와 최적화 결과를 TXT/PDF로 다운로드 | [ChromaDB·SQLite 탐색기 추가](https://github.com/gmkoo-d3v/AIPOC/commit/a3c48b1) · [우수사례 TXT/PDF 다운로드](https://github.com/gmkoo-d3v/AIPOC/commit/4d78fab) · [분석 이력에서 결과 다운로드](https://github.com/gmkoo-d3v/AIPOC/commit/aaf29f8) |

## 시스템 구조

Streamlit은 `documind/app/main.py`로 시작합니다. 이 파일이 실행하는 `views/analy_app.py`에서 화면을 구성하고, 사용자가 선택한 문서 품질 분석·대상 맞춤 최적화·문서 Q&A·비판 분석 기능을 호출합니다. ChromaDB에는 검색할 문서 청크와 우수사례를, SQLite에는 사용자·분석 이력·설정·임베딩 캐시를 저장합니다.

![DocuMind 기능 모듈과 모델·저장소의 관계](docs/infographics/system-overview.png)

### 상세 아키텍처와 유즈케이스

![DocuMind 상세 시스템 아키텍처](docs/diagrams/architecture.svg)

![일반 사용자와 관리자의 유즈케이스](docs/diagrams/use-cases.svg)

[다이어그램 원본 모음](docs/diagrams/README.md)

## 핵심 기능과 화면

### 대상 맞춤 최적화와 사용자 결정

원문과 대상 독자를 선택한 뒤, 문서를 다시 쓸 모델(Actor)과 결과를 평가할 모델(Critic)을 각각 지정합니다. 화면에서는 두 역할 모두 Gemini CLI를 선택한 상태입니다.

![대상 독자와 생성·평가 모델을 선택하는 최적화 화면](docs/screens/target-optimizer.png)

기본 시도 횟수는 5회이며 조건에 따라 연장됩니다. 기본 설정에서 85~89점은 사용자 확인 구간입니다. 처음 90점 이상에 도달하면 한 번 더 개선을 시도하고, 이때 점수가 떨어지면 앞선 최고 결과를 반환합니다. 점수는 Critic의 내부 평가값입니다. [평가 점수에 따른 재시도와 최고 결과 복원](documind/actor_critic/orchestrator.py)

![Actor-Critic 평가와 사용자 결정 흐름](docs/infographics/actor-critic.png)

#### 독자별 표현 기준과 재작성 과정

일반인에게는 일상적인 비유를, 대학생에게는 개념과 예시를 사용합니다. 실무자에게는 실행할 일을 요약하고, 전문가에게는 용어와 논리의 정밀성을 유지합니다. [네 독자 유형의 문체·어휘 가이드](documind/target_optimizer/personas.py)

![네 독자의 문체와 어휘 기준](docs/infographics/personas.png)

![참고 예시와 숫자·날짜 검사를 포함한 대상 맞춤 최적화 과정](docs/infographics/target-optimization.png)

### 우수사례 검색과 ChromaDB 탐색기

재작성에 쓸 참고 예시는 정규화한 임베딩 유사도와 BM25 점수를 `0.6 × 임베딩 + 0.4 × BM25`로 결합해 찾습니다. 기본 설정은 품질 점수 92 이상인 후보 중 상위 2개입니다. 가중치는 구현에 사용한 값이며, 순수 임베딩 검색 대비 적중률과 응답 시간은 별도로 비교 측정하지 않았습니다. [임베딩·BM25로 우수사례 순위를 매기는 코드](documind/utils/best_practice_manager.py)

![의미 유사도와 키워드 점수로 재작성 참고 예시를 선택하는 과정](docs/infographics/hybrid-search.png)

#### 제공자별 우수사례 조회

컬렉션 이름은 임베딩 제공자를 기준으로 정합니다. 같은 제공자에서 모델을 바꿀 때는 기존 벡터와 새 임베딩의 차원 호환성을 확인해야 합니다.

![OpenAI·Gemini·Ollama별 우수사례 컬렉션](docs/infographics/provider-isolation.png)

탐색기에서 OpenAI·Gemini·Ollama 중 하나를 선택하면 해당 컬렉션의 재작성문과 메타데이터를 확인하고 TXT/PDF로 내보낼 수 있습니다.

![시연 데이터로 확인한 제공자별 우수사례 조회 화면](docs/screens/chroma-best-practices.png)

#### 사용자별 RAG 문서 조회

파일명·페이지와 함께 저장된 청크 본문을 확인합니다. 일반 사용자는 본인이 올린 청크를, 관리자는 탐색기에 저장된 전체 사용자의 청크를 조회합니다.

![일반 사용자가 본인의 RAG 문서 청크를 조회하는 화면](docs/screens/chroma-rag-user.png)

### SQLite 분석 이력과 결과 내보내기

일반 사용자는 본인의 이력을, 관리자는 전체 이력을 조회합니다. 이력 한 건을 열면 분석 결과를 확인할 수 있고, 재작성문이 저장된 경우 TXT/PDF로 내려받을 수 있습니다. 한글 출력을 위해 TXT에는 UTF-8 BOM을 적용하고 PDF에는 한글 폰트를 등록했습니다. [SQLite 분석 이력 저장·사용자별 조회](documind/utils/db.py) · [한글 TXT·PDF 파일 생성](documind/utils/export.py)

![파일명을 가린 관리자 SQLite 분석 이력 화면](docs/screens/sqlite-history-public.jpg)

## 프로젝트 종료 후 개인 포크에서 고친 문제

2026-11-28, 앱의 색인 생성·문서 Q&A·우수사례 저장 경로에서 문제를 재현하고 회귀 테스트를 추가했습니다. [개인 포크의 RAG 수정과 회귀 테스트 변경 내역](https://github.com/gmkoo-d3v/AIPOC/commit/bad4d484a47899de9b86447671215ef7d2ef5736)

| 발견한 문제 | 수정과 검증 결과 |
|---|---|
| 일반 사용자가 찾은 문서가 관리자 Q&A에서는 0건으로 표시됨 | 파일 해시·언어·임베딩 제공자를 `$and`로 묶었습니다. 청크 5개를 넣은 테스트에서 사용자는 본인 청크 1개, 관리자는 조건에 맞는 두 사용자의 청크 2개를 찾았습니다. 통계와 삭제에도 같은 범위가 적용됐습니다. |
| 문서 Q&A에서 먼 청크가 가까운 청크보다 먼저 인용됨 | 코사인 점수를 `1 − 거리`로 계산했습니다. 키워드 가산점이 없는 테스트에서 거리 0.4와 0.8인 청크가 각각 0.6점, 0.2점 순으로 인용됐고, 거리 1.1인 청크는 답변 문맥에서 제외됐습니다. |
| 임베딩이 한 번 실패하면 같은 우수사례를 다시 저장할 수 없음 | 성공한 벡터만 메모리에 캐시합니다. 빈 배치·빈 벡터를 각각 반환한 테스트에서 다음 저장 시도는 성공했고, 이후 조회에는 캐시가 사용됐습니다. |

### 추가 수정과 평가 자료 정정

- ChromaDB 1.5.9에서 기본 반환값인 `ids`를 요청 필드에서 제외해 우수사례·문서 검색과 만료 청크 삭제를 복구했습니다.
- 임베딩 제공자를 생략해도 우수사례 저장과 검색이 같은 기본 컬렉션을 사용하도록 수정했습니다.
- 한글 테스트 파일 5개의 인코딩·입력을 복구하고, 테스트 수집 중 수동 시연 스크립트가 실행되던 문제를 수정했습니다.
- PDF 평가 자료의 59쪽(산출물 관리)과 62쪽(파일 업로드)을 검토해 기대 분류를 `UNCERTAIN`으로 정정했습니다. [PDF 페이지별 기대 분류값](documind/tests/golden_real/pdf_doc_880c166d.json)

**검증 결과**　Python 3.12.14와 ChromaDB 1.5.9에서 전체 테스트 **67개 통과**. 이 중 11개는 임시 ChromaDB에서 우수사례와 문서 Q&A 경로를 검증합니다. 재시도 테스트에는 임시 SQLite 캐시를 사용했습니다. 외부 임베딩·답변 모델은 테스트 대역을 사용했으며 OCR 엔진 실호출은 검증 범위에서 제외했습니다. [문서 Q&A·우수사례 저장 및 검색 테스트](documind/tests/test_optim_rag.py)

## 로컬 실행

저장소 루트에서 uv로 Python 3.11 환경을 만든 뒤 Streamlit을 실행합니다.

```bash
uv venv --python 3.11
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m streamlit run documind/app/main.py
```

기본 주소는 `http://localhost:8501`입니다. 규칙 기반 분석만 시연할 때는 API 키를 해제하고 실행합니다. 앱은 설정된 키를 감지하면 모델 호출을 시도할 수 있습니다. [생성·평가 모델과 기본 임베딩 제공자 설정](documind/llm/config.py)

전체 테스트는 같은 가상환경에서 `.venv/bin/python -m pytest -q`로 실행합니다.

## 포트폴리오로 돌아가기
[← 포트폴리오](https://github.com/gmkoo-d3v/portfolio)
