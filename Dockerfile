FROM python:3.10-slim

# Системные зависимости для urllib3/requests SSL
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Устанавливаем зависимости отдельным слоем (кэшируется)
COPY bot/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Копируем исходный код
COPY bot/ ./bot/

# Директория для персистентных данных (БД, cookies)
RUN mkdir -p /data

WORKDIR /app/bot

ENV PYTHONUNBUFFERED=1
ENV PYTHONIOENCODING=utf-8
ENV DB_PATH=/data/bot.db

CMD ["python", "main.py"]
