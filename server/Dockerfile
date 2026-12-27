# Build from the repository root:  docker build -f server/Dockerfile .
FROM python:3.12-slim AS build
WORKDIR /src
COPY shared ./shared
COPY server ./server
RUN python -m venv /venv && /venv/bin/pip install --no-cache-dir ./shared ./server

FROM python:3.12-slim
RUN useradd --system --uid 10001 --no-create-home app
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=build /venv /venv
WORKDIR /app
COPY server/alembic.ini ./
COPY server/alembic ./alembic
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/readyz', timeout=4)"
# One worker: live connections are held in process memory (docs/ARCHITECTURE.md, "Scaling").
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn visionguard_server.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
