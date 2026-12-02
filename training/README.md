# LlamaFactory를 이용한 소규모 학습 실험

이 문서는 **실험 준비**에 관한 내용입니다. 이 작업 환경에서는 GPU와 PyTorch가 없어 모델을 학습하거나 추론하지 않았습니다. 아래 실험은 신청 자격을 판정하는 모델을 완성하지 않습니다. 학습 전후 어느 쪽이 더 나은지 아직 알 수 없습니다.

## 현재 서비스와의 관계

기존 수집·두 DB·벡터 검색과 LangGraph 검색 흐름은 그대로입니다. `app/llm_providers/local_server.py`는 나중에 OpenAI 호환 로컬 추론 서버를 연결할 수 있도록 준비한 코드이며 서버 자체는 없습니다. `MODEL_PROVIDER=local`, `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL`을 설정한 경우에만 기존 모델 선택 인터페이스에서 선택할 수 있습니다. **현재 `/database/search`는 이 모델을 호출하지 않습니다.** 자동 추천 설명이나 검증된 조건 비교도 아직 연결되지 않았습니다. 기존 외부 API 구현은 유지합니다.

장차 `검색 → 원문·출처 조회 → 검증된 규칙 비교 → 모델 설명 → 응답 검증` 순서로 연결하세요. 모델은 규칙의 판정 값을 변경하지 않아야 하며 검색 결과가 없으면 답을 지어내지 않아야 합니다. 학습 모델이 오래된 내용을 기억할 수 있으므로 최신 정보는 실제 DB와 검색을 통해 전달해야 합니다. 벡터 유사도는 신청 가능 여부가 아닙니다.

## CSV 확인 결과와 전처리

첨부 파일은 UTF-8 BOM CSV입니다. `public_service.csv`는 12,554,655바이트·22열·10,894행, `support_conditions.csv`는 1,352,167바이트·50열·10,894행입니다. 두 파일의 `서비스ID`는 각각 누락·중복 없이 10,894개가 모두 일치했습니다. 서비스명만으로는 중복이 있어 ID를 사용합니다. 행 수는 데이터 행 기준입니다.

공공서비스 쪽에는 `서비스명`, `지원대상`, `선정기준`, `지원내용`, `신청기한`, `상세조회URL`, `소관기관명`, `등록일시`, `수정일시` 등이 있습니다. 지원조건 쪽에는 ID·서비스명과 JA 코드 48개가 있습니다. [공식 Swagger](https://infuser.odcloud.kr/api/stages/44436/api-docs?1684891964110)에서 코드별 필드 설명은 일부 확인했지만 값의 0과 빈칸의 의미, 예외와 기준일을 충분히 확인하지 못했습니다. **JA 값으로 자격 정답을 만들지 않습니다.** 공고 URL이 제공되어도 URL의 실제 내용이나 공식 여부를 별도로 확인하지 않았습니다.

[공공데이터포털 제공 페이지](https://www.data.go.kr/data/15113968/openapi.do)에는 이용허락범위 제한 없음으로 표시됩니다. 다만 이번 CSV의 출처·부가 문서 권리 및 학습 결과물 배포 조건은 별도 확인이 필요합니다. 문자열에 개인정보가 없다는 보장도 없습니다. 제공 자료를 외부로 배포하기 전에 검수하세요.

`training/prepare.py`는 기존 `app/storage/csv_import.py`의 읽기·ID 연결을 재사용합니다. 공고 원문에서 텍스트를 발췌하고 공백을 정리하며, 필수 내용 누락·긴 문장·연락처로 의심되는 패턴 등을 제외합니다. 연락처 필터는 완전한 개인정보 탐지가 아닙니다. 제공된 공고를 바탕으로 **원문 JSON 발췌**와 **사용자 정보 부족 시 판단 보류**라는 자동 생성 예시를 각각 만듭니다. 판정용 정답은 만들지 않았고 사람이 아직 검수하지 않았습니다.

이번 파일로 토크나이저 길이를 검사하여 사업 400개, 예시 800개를 만들었습니다. 학습 620개, 검증 100개, 평가 80개입니다. 공통 사업 ID 및 텍스트 3-gram Jaccard 0.90 이상 유사 그룹은 같은 분할에 넣습니다. 이 방법이 유사 공고 누출을 완전히 방지하지는 못하며 시간 기준 분할도 아닙니다. 자동 검사는 일치 여부를 점검할 뿐 사람의 검토를 대체하지 않습니다. `training/generated/report.json`, `metadata.jsonl`에 건수와 추적 정보를 기록합니다. 원본에 수집 시각은 확인되지 않아 null로 둡니다.

사람이 원문·출처·개인정보와 생성 예시를 검토해야 합니다. 나이·지역 경계, 실제 불일치, 자격 확정 금지와 없는 정보를 답하는 사례는 공식 조건과 실제 질문을 기반으로 별도 검수·구축해야 합니다. 현재 평가셋은 이 전부를 포함하지 않으므로 실서비스 성능 판단에 충분하지 않습니다.

## 주요 파일

- `prepare.py`: 원본 연결, 학습 예시 생성, 그룹 분할 및 기록
- `validate.py`: 형식, 분할 중복, 원문 비교 및 길이 검사
- `fetch_tokenizer.py`: 고정된 공개 토크나이저 다운로드·해시 확인
- `configs/qwen25_lora_pilot.yaml`: 20단계 이하 LoRA 실험 설정
- `run_pilot.py`: GPU·데이터 확인 후 실행 및 기록
- `configs/qwen25_*_predict.yaml`, `compare.py`: 동일 평가셋의 전후 출력 비교
- `preflight.py`: Python·GPU·PyTorch·디스크 환경 확인

## WSL에서 준비하기

아래는 사용자의 WSL에서 직접 실행하는 절차입니다. 기존 `.env`, `.venv`, Docker 볼륨은 삭제하지 마세요. 실제 WSL GPU 인식·패키지 설치·훈련은 이 환경에서 확인하지 못했습니다. LlamaFactory v0.9.4는 Python 3.10~3.13 지원을 명시하고 있어 Python 3.14 대신 **별도 Python 3.12 가상환경**을 권장합니다. `python3.12`와 `venv`가 없다면 사용 중인 Ubuntu 버전에 맞게 먼저 설치하세요. 사용자의 기존 프로젝트 폴더가 다르면 경로를 바꾸세요.

```bash
cd ~/DoloopAgent/welfare-agent
nvidia-smi
python3.12 --version
df -h .
python3.12 -m venv .llama_env
source .llama_env/bin/activate
python -m pip install --upgrade pip
```

예시 모델 Qwen/Qwen2.5-1.5B-Instruct는 [Apache-2.0](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct)으로 공개되어 있으며 한국어 포함 다국어 지원을 밝힙니다. 실제 한국어 자격 설명 성능은 평가 전입니다. 모델 가중치만 약 3.09GB이며 라이브러리·캐시·학습 출력 공간도 추가로 필요합니다. 16GB VRAM에서 이 설정이 꼭 들어간다고 보장할 수 없습니다. 다른 GPU 프로그램이 사용 중이면 여유 메모리는 더 적습니다.

PyTorch는 GPU 드라이버와 호환되는 CUDA 빌드를 [PyTorch 공식 설치 안내](https://pytorch.org/get-started/locally/)에서 선택해 설치하세요. 예를 들어 해당 안내 또는 [공식 이전 버전 안내](https://pytorch.org/get-started/previous-versions/)에서 환경과 호환됨을 확인한 경우 CUDA 12.8용 PyTorch 2.7.1 설치 명령은 다음과 같습니다. 이 환경에서는 조합을 설치·검증하지 못했습니다.

```bash
python -m pip install torch==2.7.1 torchvision==0.22.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cu128
```

`nvidia-smi`의 CUDA 표시는 드라이버가 지원하는 버전이며 PyTorch가 GPU를 사용할 수 있다는 뜻은 아닙니다. 다음은 상위 `DoloopAgent`에 LlamaFactory 폴더가 **아직 없을 때만** 실행하세요. 정확한 태그는 v0.9.4입니다.

```bash
cd ~/DoloopAgent
git clone --depth 1 --branch v0.9.4 https://github.com/hiyouga/LlamaFactory.git LlamaFactory
cd welfare-agent
python -m pip install -e ../LlamaFactory
python -m pip install 'psycopg[binary]>=3.2,<4'
python -m training.preflight
```

출력에 `cuda_available: true`, GPU 이름, LlamaFactory 버전이 표시되어야 다음 단계로 진행하세요. GPU가 표시되지 않으면 GPU 드라이버, WSL 연동과 GPU용 PyTorch 설치부터 확인하세요. CPU 학습으로 자동 전환하지 않습니다. 위 과정에서 패키지와 모델을 인터넷에서 내려받습니다. 데이터·질문은 공개 모델 다운로드 요청에 포함하지 않습니다.

## 데이터 준비 및 검수

첨부받은 두 CSV를 직접 프로젝트의 `data/imports/`에 넣으세요. 이 폴더와 생성 결과는 Git에서 제외됩니다. 아래 명령은 공개 토크나이저 약 6.8MB를 Hugging Face에서 내려받아 고정 해시를 확인하며 CSV는 업로드하지 않습니다.

```bash
mkdir -p data/imports
python -m training.fetch_tokenizer
python -m training.prepare --public data/imports/public_service.csv --conditions data/imports/support_conditions.csv --tokenizer-json .llama_cache/tokenizer.json
python -m training.validate --public data/imports/public_service.csv --conditions data/imports/support_conditions.csv --tokenizer-json .llama_cache/tokenizer.json
```

`training/generated`에 기존 파일이 있으면 덮어쓰지 않고 중단합니다. 보존할 데이터는 먼저 별도 위치에 복사하거나 `--out`으로 다른 빈 폴더에 생성하세요. 기본 학습 설정은 `training/generated`를 읽습니다. 토크나이저 길이 확인은 템플릿용 여유를 둔 사전 검사이며 실제 LlamaFactory 토큰 처리까지 보장하지는 않습니다. 생성된 자료에는 원문이 포함되므로 사람 검수와 이용 조건 확인 후 사용하세요.

## 과적합을 살펴보는 방법

학습·검증 손실을 기존 로그에서 확인하고 SVG 그래프로 표시할 수 있습니다. 사용 방법과 실시간 확인은 [과적합 모니터 사용법](과적합_모니터_사용법.md)을 참고하세요. 손실만으로 정확도나 과적합 여부를 확정하지 않습니다.

## 실험 실행과 평가

설정은 Qwen2.5-1.5B-Instruct 고정 revision, SFT + LoRA rank 8, 배치 1, gradient accumulation 4, 학습 최대 20단계, 학습 예시 최대 256개입니다. 검증과 결과 저장도 설정되어 있습니다. 처음 실행하면 기본 모델 가중치를 외부에서 다운로드합니다. 전처리된 공고와 프로필을 Hugging Face에 업로드하지 않습니다. 학습 프로그램의 버전 및 외부 로깅 설정은 실행 전 직접 확인하고, 이 설정은 `report_to: none`입니다.

```bash
python -m training.run_pilot
```

기존 체크포인트가 있으면 덮어쓰지 않습니다. `training/results/pilot-*.json`에 환경, GPU 메모리, 설정, 실행 시간과 상태를 기록하며 결과는 `training/runs/qwen25-lora-pilot/`에 저장될 예정입니다. 메모리 부족 등 실패 시 기록과 터미널 메시지를 확인하세요. 현재 이 작업에서는 실제 파일이 만들어지지 않았습니다.

학습이 **실제 성공한 뒤에만** 같은 평가 자료로 기본 모델과 어댑터를 비교하세요. 최대 20개를 평가하며 평가 결과에는 원문이 포함될 수 있습니다.

```bash
llamafactory-cli train training/configs/qwen25_base_predict.yaml
llamafactory-cli train training/configs/qwen25_adapter_predict.yaml
python -m training.compare --base training/results/base/generated_predictions.jsonl --adapter training/results/adapter/generated_predictions.jsonl
```

`compare.py`는 두 입력·정답이 동일한지 확인하고 JSON 일치, 정보 부족 안내 표현, 새 URL 및 확정 표현의 일부 패턴을 셉니다. 이것만으로 환각, 공식 출처, 불일치 자격 및 한국어 품질을 완전히 평가할 수 없습니다. 예측 JSONL의 원문·답변을 사람이 직접 비교해야 합니다. 토큰 잘림·순서 불일치를 감지하면 중단하며, 실제 LlamaFactory 실행 호환성은 아직 검증되지 않았습니다.

## 보안과 보관

`.env`, `data/imports/`, `.llama_env/`, `.llama_cache/`, `training/generated/`, `training/runs/`, `training/results/`, 일반 학습 체크포인트는 Git에 올리지 마세요. 사용자가 제공한 최신 LoRA 어댑터만 예외로 `models/qwen25-lora-continued-1000/`에 포함되어 있습니다. 학습 예시와 평가 출력에는 공고 원문과 연락처 등 민감 내용이 남을 수 있습니다. 실제 사용자 프로필을 학습에 사용하지 마세요. 로컬 추론 서버로 전달하는 내용에는 검색 원문과 사용자 정보가 포함될 수 있으므로 전송 범위·접근 통제를 설계해야 합니다.
