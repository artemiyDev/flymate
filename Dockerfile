FROM node:22-alpine AS frontend-build

WORKDIR /web
COPY frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run test && npm run build


FROM python:3.11-slim AS runtime-base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=frontend-build /web/dist /app/frontend/dist

RUN mkdir -p /app/logs


FROM runtime-base AS test

RUN pip install --no-cache-dir -r requirements-dev.txt

RUN python -m pytest \
    --cov=app \
    --cov=bot.db \
    --cov=bot.main \
    --cov=bot.worker \
    --cov-report=term-missing \
    --cov-fail-under=70


FROM runtime-base AS runtime

CMD ["python", "bot/main.py"]
