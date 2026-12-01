# 로컬 수집·자동 임베딩 서비스. LLM 학습 및 GPU는 포함하지 않는다.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 appuser \
    && mkdir -p /model-cache \
    && chown appuser:appuser /model-cache
COPY --chown=appuser:appuser app /app/app
USER appuser
EXPOSE 3000
# DB가 준비된 후 스키마 초기화(멱등)와 수집 API를 함께 시작한다.
CMD ["/bin/sh", "-c", "python -m app.storage.cli init && exec uvicorn app.gov24_ingestion.api:app --host 0.0.0.0 --port 3000"]
