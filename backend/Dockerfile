# syntax=docker/dockerfile:1
FROM python:3.12-slim

# Copia o binário do uv para instalações 10-20x mais rápidas que pip
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Instala apenas curl para healthcheck (sem build-essential, pois as libs têm wheels prontas)
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Copia apenas requirements.txt primeiro para maximizar cache de camadas
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system --no-compile -r requirements.txt

# Copia o código fonte (arquivos pesados/venvs filtrados no .dockerignore)
COPY . .

EXPOSE 8000

ENV MODULE_NAME=main \
    VARIABLE_NAME=app \
    PORT=8000 \
    PYTHONUNBUFFERED=1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
