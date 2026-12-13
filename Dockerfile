# syntax=docker/dockerfile:1
# Pod별 이미지: docker build --target <n8n|collector|relay|worker|fastapi|langgraph> .
# 패키지 버전은 requirements.txt 한 곳에서 관리한다. LLM 학습 및 GPU는 포함하지 않는다.
#
# 멀티스테이지 구성
#   deps-<pod>  : 그 Pod에 필요한 패키지만 /venv에 설치한다. pip는 여기에만 있다.
#   <pod>       : slim 런타임에 /venv와 그 Pod가 쓰는 코드(app/common + 자기 폴더)만 복사한다.
#   model       : 임베딩 모델(e5-small)을 빌드 때 받아 둔다. worker·langgraph가 /opt/models로 복사한다.
# 레이어 순서는 잘 안 바뀌는 것부터: 의존성(/venv) → 모델 → 공용 코드 → Pod 코드.
#
# 베이스 이미지는 digest로 고정한다(amd64·arm64 포함 멀티아키텍처 인덱스). 올릴 때는 아래로 새 digest를 확인한다.
#   docker buildx imagetools inspect python:3.12-slim
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
#   docker buildx imagetools inspect n8nio/n8n:1
ARG N8N_IMAGE=n8nio/n8n:1.123.27@sha256:289a52a09f6dd3d5fa1f1345713e967b92fe920aff2dd263edd413ffe69de0e5

FROM ${PYTHON_IMAGE} AS deps
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
COPY requirements.txt .
# 각 deps 단계는 표시한 패키지만 /venv에 설치하고, 런타임에 필요 없는 pip와 패키지 내부 tests 폴더는 지운다.

FROM deps AS deps-collector
RUN --mount=type=cache,target=/root/.cache/pip \
    grep -E "^(fastapi|uvicorn|httpx|psycopg)([<>=[]|$)" requirements.txt > req.txt \
    && python -m venv /venv && /venv/bin/pip install -r req.txt \
    && /venv/bin/python -m pip uninstall -y -q pip \
    && find /venv -type d -name tests -prune -exec rm -rf {} +

FROM deps AS deps-relay
RUN --mount=type=cache,target=/root/.cache/pip \
    grep -E "^(psycopg|redis)([<>=[]|$)" requirements.txt > req.txt \
    && python -m venv /venv && /venv/bin/pip install -r req.txt \
    && /venv/bin/python -m pip uninstall -y -q pip \
    && find /venv -type d -name tests -prune -exec rm -rf {} +

FROM deps AS deps-worker
RUN --mount=type=cache,target=/root/.cache/pip \
    grep -E "^(psycopg|redis|fastembed)([<>=[]|$)" requirements.txt > req.txt \
    && python -m venv /venv && /venv/bin/pip install -r req.txt \
    && /venv/bin/python -m pip uninstall -y -q pip \
    && find /venv -type d -name tests -prune -exec rm -rf {} +

FROM deps AS deps-langgraph
RUN --mount=type=cache,target=/root/.cache/pip \
    grep -E "^(fastapi|uvicorn|httpx|psycopg|langgraph|fastembed)([<>=[]|$)" requirements.txt > req.txt \
    && python -m venv /venv && /venv/bin/pip install -r req.txt \
    && /venv/bin/python -m pip uninstall -y -q pip \
    && find /venv -type d -name tests -prune -exec rm -rf {} +

FROM deps AS deps-fastapi
RUN --mount=type=cache,target=/root/.cache/pip \
    grep -E "^(fastapi|uvicorn|httpx|psycopg|redis)([<>=[]|$)" requirements.txt > req.txt \
    && python -m venv /venv && /venv/bin/pip install -r req.txt \
    && /venv/bin/python -m pip uninstall -y -q pip \
    && find /venv -type d -name tests -prune -exec rm -rf {} +

# 모델 미리 받기: 운영과 같은 Embedder 코드로 받아야 같은 파일 구조가 된다. 모델 관련 파일만 복사해 다른 코드 변경에 다시 받지 않는다.
FROM deps-worker AS model
COPY app/__init__.py app/__init__.py
COPY app/common/__init__.py app/common/__init__.py
COPY app/common/embedding/__init__.py app/common/embedding/embedding.py app/common/embedding/
RUN FASTEMBED_CACHE_PATH=/opt/models HF_HOME=/opt/models/huggingface \
    /venv/bin/python -c "from app.common.embedding.embedding import Embedder; Embedder().embed_query('확인')" \
    && rm -rf /opt/models/.locks && chmod -R a+rX /opt/models

# 런타임 공통: 컴파일러·pip 없이 실행만 한다. 코드는 root 소유(읽기 전용)이고 실행은 appuser로 한다.
FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH=/venv/bin:$PATH
WORKDIR /app
RUN python -m pip uninstall -y -q pip \
    && useradd --create-home --uid 10001 appuser
COPY app/__init__.py app/__init__.py

# 2. 공고 수집 Pod (DB 초기화 Job도 이 이미지를 쓴다)
FROM runtime AS collector
COPY --from=deps-collector /venv /venv
COPY app/common app/common
COPY app/collector app/collector
USER appuser
EXPOSE 3001
CMD ["uvicorn", "app.collector.api:app", "--host", "0.0.0.0", "--port", "3001"]

# 3. 작업 큐 Pod의 전달기(outbox-relay). Redis는 공식 이미지를 쓴다.
FROM runtime AS relay
COPY --from=deps-relay /venv /venv
COPY app/common app/common
COPY app/relay app/relay
USER appuser
CMD ["python", "-m", "app.relay.dispatcher"]

# 4. 문서 처리 Worker Pod
FROM runtime AS worker
COPY --from=deps-worker /venv /venv
COPY --from=model /opt/models /opt/models
# 이미지 안의 모델만 쓴다. 실행 중에 Hugging Face에 접속하지 않는다.
ENV FASTEMBED_CACHE_PATH=/opt/models HF_HOME=/opt/models/huggingface HF_HUB_OFFLINE=1
COPY app/common app/common
COPY app/worker app/worker
USER appuser
CMD ["python", "-m", "app.worker"]

# 6. LangGraph RAG Pod
FROM runtime AS langgraph
COPY --from=deps-langgraph /venv /venv
COPY --from=model /opt/models /opt/models
# 이미지 안의 모델만 쓴다. 실행 중에 Hugging Face에 접속하지 않는다.
ENV FASTEMBED_CACHE_PATH=/opt/models HF_HOME=/opt/models/huggingface HF_HUB_OFFLINE=1
COPY app/common app/common
COPY app/rag app/rag
USER appuser
EXPOSE 3002
CMD ["uvicorn", "app.rag.api:app", "--host", "0.0.0.0", "--port", "3002"]

# 1. n8n Pod: 공식 이미지에 버전을 고정하고 수집 워크플로 JSON만 넣는다.
# 워크플로는 자동으로 가져오지 않는다(활성 예약·사용자 수정을 덮어쓰지 않도록). 처음 한 번 직접 가져온다:
#   n8n import:workflow --input=/opt/doloop/workflows/gov24_collection_preview.json
FROM ${N8N_IMAGE} AS n8n
COPY n8n/workflows /opt/doloop/workflows

# 5. FastAPI Pod (웹 화면·회원·요청 전달). 마지막 단계라 --target 없이 빌드하면 이 이미지가 된다.
FROM runtime AS fastapi
COPY --from=deps-fastapi /venv /venv
COPY app/common app/common
COPY app/web app/web
USER appuser
EXPOSE 3000
CMD ["uvicorn", "app.web.api:app", "--host", "0.0.0.0", "--port", "3000"]
