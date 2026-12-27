# DocuMind

PDF, DOCX, TXT, Markdown 문서를 올려 문장 품질을 점검하고, 같은 내용을 독자에 맞게 다시 쓰는 Streamlit 앱입니다. 문서에 질문하면 답변과 함께 근거가 된 구절을 확인할 수 있습니다.

[팀 원본 저장소](https://github.com/Bjs-coder-kr/AIPOC) / [포트폴리오에서 개인 기여 보기](https://github.com/gmkoo-d3v/portfolio#documind) / [포크 수정 내역](docs/bug-audit.md)

## 로컬 실행

저장소 루트에서 실행합니다. 아래 명령은 테스트에 사용한 Python 3.12와 macOS 또는 Linux 환경을 기준으로 합니다.

```bash
uv venv --python 3.12
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m streamlit run documind/app/main.py
```

[http://localhost:8501](http://localhost:8501)에서 회원가입 후 로그인합니다. **분석** 메뉴에서 [마을도서관 이용 안내](docs/samples/library-guide.md)를 올리고 **분석하기**를 누르면 문서 유형과 점검 결과가 나옵니다. 규칙 기반 점검은 API 키 없이 실행할 수 있습니다.

<details>
<summary>독자와 모델을 선택하는 화면 보기</summary>

![타겟 최적화에서 문서 생성 모델, 평가 모델, 임베딩 모델과 독자를 선택하는 화면](docs/screens/target-optimizer.png)

</details>

## 기능과 실행 조건

| 메뉴 | 사용 방법 | 관련 코드 |
| --- | --- | --- |
| 분석 | 긴 문장, 반복 표현, 표기 불일치를 찾습니다. 추출한 텍스트가 부족하면 점수를 표시하지 않습니다. | [품질 검사](documind/quality/pipeline.py) |
| 질문(Q&A) | 분석한 문서에서 질문과 관련된 구절을 검색합니다. 답변 생성에는 OpenAI API, 검색에는 선택한 임베딩 모델이 필요합니다. | [검색](documind/rag/index.py) / [인용](documind/rag/qa.py) |
| 타겟 최적화 | 일반인, 대학생, 실무자, 전문가 중 독자를 정합니다. 생성 모델과 평가 모델을 따로 선택해 결과를 수락하거나 다시 작성할 수 있습니다. | [재작성](documind/target_optimizer/optimizer.py) / [평가와 재시도](documind/actor_critic/orchestrator.py) |
| 안티테제 | Claude로 문서의 주장과 근거를 검토하고 수정안을 만듭니다. 스캔한 PDF의 문자 인식에는 Tesseract와 한국어, 영어 언어 데이터가 필요합니다. | [비판 분석](documind/anti/rag/chain.py) |

API 방식은 사용할 서비스에 맞춰 `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`를 환경 변수로 설정한 뒤 앱을 실행합니다. CLI 방식은 선택한 도구를 먼저 설치하고 로그인합니다. [모델 설정](documind/llm/config.py)과 [임베딩 제공자](documind/ai/embeddings.py)를 확인하세요.

## 데이터 저장과 테스트

SQLite에 계정, 분석 이력, 설정과 임베딩 캐시를 저장합니다. 기본 파일은 `documind.db`이며 `DOCUMIND_DB_PATH`로 바꿀 수 있습니다. ChromaDB는 문서 검색에 `chroma_raw/`, 재작성 예시 검색에 `chroma_best_practices/`를 사용합니다.

```bash
.venv/bin/python -m pytest -q
.venv/bin/python scripts/eval.py
```

테스트 134개가 통과했습니다. 이 중 21개는 `scripts/eval.py`로 따로 실행할 수 있는 기본 평가 사례입니다. 외부 모델의 응답은 테스트에서 모의로 생성했습니다. 실제 모델의 답변 품질과 OCR 인식률은 측정하지 않았습니다.

## 이 포크에서 달라진 점

팀 프로젝트에서 맡은 기능은 재작성 제어, 우수사례 검색, 결과 조회와 내보내기입니다. 프로젝트 종료 후에는 파일을 바꿔도 이전 분석이 남는 문제, 재시도가 승인으로 처리되는 문제, 임베딩 제공자를 바꾸면 색인 생성이 실패하는 문제 등을 수정했습니다.

기존 DB를 사용할 경우 [캐시 형식 변경과 색인 재생성 안내](docs/bug-audit.md#기존-데이터에-적용할-때)를 먼저 확인하세요.
