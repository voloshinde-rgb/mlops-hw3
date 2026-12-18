FROM python:3.12.10-slim
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=ca,target=/etc/ssl/certs/ca-certificates.crt pip install --no-cache-dir --require-hashes -r requirements.txt
COPY --chmod=644 *.py *.sql *.json ./
COPY --chown=65534 data data
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 65534
