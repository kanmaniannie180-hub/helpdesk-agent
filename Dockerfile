FROM python:3.13-slim AS base
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --create-home app

FROM base AS mcp
COPY mcp_server ./mcp_server
USER app
CMD ["python", "-m", "mcp_server.server"]

FROM base AS app
COPY scripts ./scripts
RUN python scripts/download_models.py /srv/models
COPY policies ./policies
COPY app ./app
RUN mkdir -p data && chown app data
USER app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
