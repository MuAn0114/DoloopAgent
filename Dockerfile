# syntax=docker/dockerfile:1
# Pod별 이미지: docker build --target <collector|relay|worker|fastapi|langgraph> .
# 패키지 버전은 requirements.txt 한 곳에서 관리한다. LLM 학습 및 GPU는 포함하지 않는다.
#
# 멀티스테이지 구성
#   deps-<pod>  : 그 Pod에 필요한 패키지만 /venv에 설치한다. pip는 여기에만 있다.
#   <pod>       : slim 런타임에 /venv와 그 Pod가 쓰는 코드(app/common + 자기 폴더)만 복사한다.
# 레이어 순서는 잘 안 바뀌는 것부터: 의존성(/venv) → 공용 코드 → Pod 코드.
ARG PYTHON_IMAGE=python:3.12-slim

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

# 런타임 공통: 컴파일러·pip 없이 실행만 한다. 코드는 root 소유(읽기 전용)이고 실행은 appuser로 한다.
FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH=/venv/bin:$PATH
WORKDIR /app
RUN python -m pip uninstall -y -q pip \
    && useradd --create-home --uid 10001 appuser \
    && mkdir -p /model-cache && chown appuser:appuser /model-cache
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
COPY app/common app/common
COPY app/worker app/worker
USER appuser
CMD ["python", "-m", "app.worker"]

# 6. LangGraph RAG Pod
FROM runtime AS langgraph
COPY --from=deps-langgraph /venv /venv
COPY app/common app/common
COPY app/rag app/rag
USER appuser
EXPOSE 3002
CMD ["uvicorn", "app.rag.api:app", "--host", "0.0.0.0", "--port", "3002"]

# 5. FastAPI Pod (웹 화면·회원·요청 전달). 마지막 단계라 --target 없이 빌드하면 이 이미지가 된다.
FROM runtime AS fastapi
COPY --from=deps-fastapi /venv /venv
COPY app/common app/common
COPY app/web app/web
USER appuser
EXPOSE 3000
CMD ["uvicorn", "app.web.api:app", "--host", "0.0.0.0", "--port", "3000"]
