#!/usr/bin/env bash
# TG AI Panel başlatma betiği.
# - `telegram-api/.env` dosyasını yükler (gerçek ortam değişkenleri önceliklidir).
# - TGAPI_DATA_DIR dizinini oluşturur.
# - uvicorn'u TEK worker ile başlatır (tek süreç / tek Telegram oturumu).
#
# Kullanım:
#   bash run.sh
#   TGAPI_PORT=8099 TGAPI_HOST=127.0.0.1 bash run.sh
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

# --- .env yükle: yalnızca ortamda tanımlı OLMAYAN değişkenleri export et (env > .env) ---
# TGAPI_API_KEY bilinçli olarak export EDİLMEZ: load_config onu APP_ENV_FILE (.env)
# üzerinden okur. Böylece setup ekranı .env'deki anahtarı gerçek shell ortam değişkeni
# sanıp "değiştirilemez" saymaz. Kullanıcının gerçek shell ortam değişkeni varsa
# zaten süreç ortamında korunur ve APP_ENV_FILE'a göre önceliklidir.
if [ -f .env ]; then
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    trimmed="${line#"${line%%[![:space:]]*}"}"
    case "$trimmed" in
      ''|\#*) continue ;;
    esac
    if [[ "$trimmed" != *=* ]]; then
      continue
    fi
    key="${trimmed%%=*}"
    value="${trimmed#*=}"
    key="${key%"${key##*[![:space:]]}"}"
    key="${key#"${key%%[![:space:]]*}"}"
    [ -z "$key" ] && continue
    if [ "$key" = "TGAPI_API_KEY" ]; then
      continue
    fi
    # baştaki/sondaki tırnakları soy
    case "$value" in
      \"*\") value="${value#\"}"; value="${value%\"}" ;;
      \'*\') value="${value#\'}"; value="${value%\'}" ;;
    esac
    if [ -z "${!key+x}" ]; then
      export "$key=$value"
    fi
  done < .env
fi

HOST="${TGAPI_HOST:-127.0.0.1}"
PORT="${TGAPI_PORT:-8099}"
DATA_DIR="${TGAPI_DATA_DIR:-$(pwd)/data}"
mkdir -p "$DATA_DIR"

if [ ! -x ".venv/bin/python" ]; then
  echo "[run.sh] HATA: .venv/bin/python bulunamadı ($(pwd)/.venv)." >&2
  exit 1
fi

exec .venv/bin/python -m uvicorn tgapi.main:app \
  --host "$HOST" \
  --port "$PORT" \
  --workers 1 \
  --log-level info \
  --access-log
