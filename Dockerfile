FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PORT=8080

WORKDIR /app

RUN pip install --no-cache-dir \
    "mcp>=2.0,<3" \
    "httpx>=0.27,<1" \
    "uvicorn>=0.30,<1"

COPY server.py /app/server.py

EXPOSE 8080

CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips=*"]
