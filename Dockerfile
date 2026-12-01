FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml run.py ./
COPY src ./src

ENV PULSETRIAGE_HOST=0.0.0.0 \
    PULSETRIAGE_PORT=8000 \
    PULSETRIAGE_DB_PATH=/app/data/pulsetriage.db \
    PYTHONUNBUFFERED=1

EXPOSE 8000
CMD ["python3", "run.py", "serve", "--host", "0.0.0.0", "--port", "8000", "--seed-demo"]
