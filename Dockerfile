FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BOT_API_HOST=0.0.0.0 \
    BOT_POLL_SECONDS=10 \
    BOT_SNAPSHOT_SECONDS=60 \
    BOT_DB_PATH=/tmp/paperbot.db

WORKDIR /app

COPY bot/ ./bot/

RUN useradd --create-home --shell /bin/sh appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 10000

CMD ["python3", "-m", "bot.server"]
