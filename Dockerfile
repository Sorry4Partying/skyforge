# syntax=docker/dockerfile:1
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[viz]" && useradd --create-home skyforge
USER skyforge

# Runs offline by default; pass -e XAI_API_KEY=... for Grok-written explanations.
ENTRYPOINT ["skyforge"]
CMD ["demo"]
