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

# APP_PASSWORD must be set, and should be long: the right password always signs in at once and wrong ones are
# only slowed (the answer is held back, up to 60 seconds), so nobody can be locked out and length is the defence.
# Behind a reverse proxy also set FORWARDED_ALLOW_IPS to the proxy's address (uvicorn reads it), so that each
# visitor's wrong passwords slow that visitor only and X-Forwarded-Proto is believed. If it is missing, the app
# says so in this log at the owner's first proxied request and on its Settings page, with the address to set.
# With no APP_PASSWORD nothing is served; local-only mode refuses anything that came through a proxy.
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
