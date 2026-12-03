FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=America/Sao_Paulo \
    PORT=8080

# Fuso horário de São Paulo (garante data do dia e alarme corretos no Brasil)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY dados/catalogo_base.json ./dados/catalogo_base.json
COPY src ./src

# Usuário sem privilégios de root para segurança no Cloud Run
RUN useradd -m appuser \
    && mkdir -p /app/dados/fotos_produtos /app/backups \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

CMD ["sh", "-c", "uvicorn app:app --app-dir src --host 0.0.0.0 --port ${PORT:-8080}"]
