FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    KNOWLEDGE_DIR=/data/knowledge \
    SESSION_COOKIE_SECURE=1 \
    SESSION_COOKIE_NAME=sdu_admissions \
    FLASK_DEBUG=0

WORKDIR /app
COPY requirements.txt requirements-production.txt ./
RUN pip install --no-cache-dir -r requirements-production.txt
COPY . .
CMD ["python", "-m", "scripts.start_production"]
