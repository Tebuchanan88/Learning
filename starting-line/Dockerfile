FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    DATA_DIR=/data

WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY app ./app

RUN useradd --system --uid 10001 --home-dir /srv starting-line \
    && mkdir -p /data && chown starting-line /data
USER starting-line
VOLUME ["/data"]
EXPOSE 8000

# APP_PASSWORD must be set. Behind a reverse proxy also set FORWARDED_ALLOW_IPS to the proxy's address
# (uvicorn reads it), so each visitor is throttled on their own address and X-Forwarded-Proto is believed.
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
