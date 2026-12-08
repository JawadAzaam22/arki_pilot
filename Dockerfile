# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build

ENV PIP_DEFAULT_TIMEOUT=300 \
    PIP_RETRIES=10

WORKDIR /build
COPY requirements/api.txt requirements/ml.txt ./
RUN python -m pip install --no-cache-dir --prefix=/install -r api.txt -r ml.txt


FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/install/lib/python3.12/site-packages \
    PATH=/install/bin:/usr/local/bin:/usr/bin:/bin

COPY --from=build /install /install
WORKDIR /app
COPY app/ app/
COPY ml/ ml/
COPY pipeline/ pipeline/
COPY data_hub/ data_hub/
COPY data/ data/
COPY migrations/ migrations/
COPY scripts/ scripts/
COPY --from=web /web/dist/ web/dist/
COPY alembic.ini ./

RUN mkdir -p /app/ml/artifacts /app/data/external /app/data/processed \
    && chown -R 10001:10001 /app

USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).read()" || exit 1

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
