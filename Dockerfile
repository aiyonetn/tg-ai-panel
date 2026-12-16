FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TGAPI_HOST=0.0.0.0 \
    TGAPI_PORT=8099 \
    TGAPI_DATA_DIR=/data \
    TGAPI_ACCOUNTS_FILE=/config/accounts.json \
    TGAPI_ALLOWED_ROOTS=/files:/downloads \
    TGAPI_ENV_FILE=/config/telegram.env

# ffmpeg paketi ffmpeg + ffprobe içerir (video attribute / kapak).
# cryptg tekerleği (cp310 manylinux_2_28) hazır gelir; derleme aracı gerekmez.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 1000 tgapi \
    && useradd --uid 1000 --gid 1000 --no-create-home --shell /usr/sbin/nologin tgapi

WORKDIR /app/telegram-api

COPY telegram-api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Uygulama kodu root sahipliğinde kalır; çalışma anında /app'a yazılmaz.
COPY telegram-api/ ./

# Volume bağlama noktaları (image içinde varsayılan sahiplik tgapi).
RUN mkdir -p /data /config /files /downloads \
    && chown -R tgapi:tgapi /data /config /files /downloads \
    && chmod 750 /config /data

USER 1000:1000

EXPOSE 8099

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8099/v1/health', timeout=4)"]

# Tek süreç / tek Telegram oturumu: --workers 1 zorunlu.
CMD ["uvicorn", "tgapi.main:app", "--host", "0.0.0.0", "--port", "8099", "--workers", "1", "--log-level", "info", "--access-log"]
