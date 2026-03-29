FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY streamlit_app.py ./
COPY samples ./samples
COPY models ./models

RUN pip install --no-cache-dir -e .

ENV HSM_APP_MODE=public_demo
ENV HSM_STORAGE_BACKEND=sqlite
ENV HSM_ARTIFACTS_DIR=/app/artifacts
ENV HSM_SQLITE_PATH=/app/artifacts/hidden_service_miner.db
ENV HSM_API_BASE_URL=http://internal-api:8000
ENV HSM_SAMPLE_BATCH_PATH=/app/samples/sample_sanitized_eotinish_batch.json

EXPOSE 8501
EXPOSE 8000

CMD ["streamlit", "run", "streamlit_app.py", "--server.address=0.0.0.0", "--server.port=8501"]
