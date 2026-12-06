# Pod별 이미지: docker build --target <collector|relay|worker|fastapi|langgraph> .
# 각 이미지는 그 역할에 필요한 패키지만 설치하고, 버전은 requirements.txt 한 곳에서 관리한다.
# LLM 학습 및 GPU는 포함하지 않는다.
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /model-cache \
    && chown appuser:appuser /model-cache

# 2. 공고 수집 Pod (DB 초기화 Job도 이 이미지를 쓴다)
FROM base AS collector
RUN grep -E "^(fastapi|uvicorn|httpx|psycopg)([<>=[]|$)" requirements.txt > /tmp/req.txt \
    && pip install --no-cache-dir -r /tmp/req.txt
COPY --chown=appuser:appuser app /app/app
USER appuser
EXPOSE 3001
CMD ["uvicorn", "app.collector.api:app", "--host", "0.0.0.0", "--port", "3001"]

# 3. 작업 큐 Pod의 전달기(outbox-relay). Redis는 공식 이미지를 쓴다.
FROM base AS relay
RUN grep -E "^(psycopg|redis)([<>=[]|$)" requirements.txt > /tmp/req.txt \
    && pip install --no-cache-dir -r /tmp/req.txt
COPY --chown=appuser:appuser app /app/app
USER appuser
CMD ["python", "-m", "app.relay.dispatcher"]

# 4. 문서 처리 Worker Pod
FROM base AS worker
RUN grep -E "^(psycopg|redis|fastembed)([<>=[]|$)" requirements.txt > /tmp/req.txt \
    && pip install --no-cache-dir -r /tmp/req.txt
COPY --chown=appuser:appuser app /app/app
USER appuser
CMD ["python", "-m", "app.worker"]

# 6. LangGraph RAG Pod
FROM base AS langgraph
RUN grep -E "^(fastapi|uvicorn|httpx|psycopg|langgraph|fastembed)([<>=[]|$)" requirements.txt > /tmp/req.txt \
    && pip install --no-cache-dir -r /tmp/req.txt
COPY --chown=appuser:appuser app /app/app
USER appuser
EXPOSE 3002
CMD ["uvicorn", "app.rag.api:app", "--host", "0.0.0.0", "--port", "3002"]

# 5. FastAPI Pod (웹 화면·회원·요청 전달). 마지막 단계라 --target 없이 빌드하면 이 이미지가 된다.
FROM base AS fastapi
RUN grep -E "^(fastapi|uvicorn|httpx|psycopg|redis)([<>=[]|$)" requirements.txt > /tmp/req.txt \
    && pip install --no-cache-dir -r /tmp/req.txt
COPY --chown=appuser:appuser app /app/app
USER appuser
EXPOSE 3000
CMD ["uvicorn", "app.web.api:app", "--host", "0.0.0.0", "--port", "3000"]
