#!/usr/bin/env bash
# TG AI Panel — kolay kurulum betiği (root gerektirmez).
# Kullanım: bash install.sh [--dry-run] [--help]
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
ROOT_DIR="$SCRIPT_DIR"
API_DIR="$ROOT_DIR/telegram-api"
VENV_DIR="$API_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"
PYTHON="${PYTHON:-python3}"
DRY_RUN=0

usage() {
  cat <<'EOF'
TG AI Panel kolay kurulum

Kullanım:
  bash install.sh [seçenekler]

Seçenekler:
  -n, --dry-run   Hiçbir dosya/dizin/venv oluşturmadan yapılacak adımları yazdır
  -h, --help      Bu yardımı yazdır

Ortam değişkenleri:
  PYTHON          Python yorumlayıcısı (varsayılan: python3; >= 3.10 gerekir)

Yapılanlar:
  - telegram-api/.venv yoksa oluşturur; pip + requirements.txt kurar
    (bağımlılıklar zaten kuruluysa tekrar kurulum atlanır)
  - telegram-api/.env yoksa .env.example'dan kopyalar (chmod 600); varsa dokunmaz
  - telegram-api/data ve telegram-api/data/tmp dizinlerini oluşturur
  - ffmpeg/ffprobe yoksa uyarır (video özellikleri için gerekir)
  - config/accounts.json oluşturmaz; gerçek hesaplar sizin yapılandırmanızdır

Kullanım örneği:
  bash install.sh --dry-run
  bash install.sh
EOF
}

log() { printf '[install] %s\n' "$*"; }
warn() { printf '[install] UYARI: %s\n' "$*" >&2; }
die() { printf '[install] HATA: %s\n' "$*" >&2; exit 1; }

# --- Argümanlar -----------------------------------------------------------------
while [ "$#" -gt 0 ]; do
  case "$1" in
    -n|--dry-run)
      DRY_RUN=1
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      if [ "$#" -gt 0 ]; then
        die "Beklenmeyen argüman: $1 (--help yazdırır)"
      fi
      break
      ;;
    *)
      die "Bilinmeyen seçenek: $1 (--help yazdırır)"
      ;;
  esac
  shift
done

# --- Temel kontroller -----------------------------------------------------------
[ -d "$API_DIR" ] || die "telegram-api/ dizini bulunamadı: $API_DIR"
[ -f "$API_DIR/requirements.txt" ] || die "requirements.txt bulunamadı: $API_DIR/requirements.txt"

command -v "$PYTHON" >/dev/null 2>&1 || die "Python bulunamadı: '$PYTHON' (PYTHON ortam değişkeniyle belirtin)"
if ! "$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  FOUND_VER="$("$PYTHON" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null || printf 'bilinmiyor')"
  die "Python >= 3.10 gerekli; bulunan: $FOUND_VER ('$PYTHON')"
fi
PY_VER="$("$PYTHON" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))')"
log "Python bulundu: $PY_VER ($PYTHON)"
log "Repo kökü: $ROOT_DIR"

# --- Sanal ortam + bağımlılıklar ------------------------------------------------
deps_ready() {
  [ -x "$VENV_PY" ] && "$VENV_PY" -c 'import fastapi, uvicorn, telethon, cryptg, httpx, pytest' >/dev/null 2>&1
}

if [ -x "$VENV_PY" ]; then
  log "venv mevcut; yeniden oluşturulmuyor: $VENV_DIR"
else
  if [ "$DRY_RUN" -eq 1 ]; then
    log "[dry-run] venv oluşturulacak: $PYTHON -m venv \"$VENV_DIR\""
  else
    log "venv oluşturuluyor: $VENV_DIR"
    "$PYTHON" -m venv "$VENV_DIR" || die "venv oluşturulamadı: $VENV_DIR (Python venv modülü kurulu mu?)"
  fi
fi

if deps_ready; then
  log "bağımlılıklar zaten kurulu; pip kurulumu atlanıyor"
else
  if [ "$DRY_RUN" -eq 1 ]; then
    log "[dry-run] pip güncellenecek: \"$VENV_PY\" -m pip install --upgrade pip"
    log "[dry-run] bağımlılıklar kurulacak: \"$VENV_PY\" -m pip install -r \"$API_DIR/requirements.txt\""
  else
    log "pip güncelleniyor..."
    "$VENV_PY" -m pip install --upgrade pip \
      || die "pip güncellenemedi (ağ/indeks erişimi olmayabilir). Ayrıntı için yukarıdaki pip çıktısına bakın."
    log "bağımlılıklar kuruluyor (requirements.txt)..."
    "$VENV_PY" -m pip install -r "$API_DIR/requirements.txt" \
      || die "Bağımlılıklar kurulamadı (ağ/indeks erişimi olmayabilir). Ayrıntı için yukarıdaki pip çıktısına bakın."
  fi
fi

# --- .env -----------------------------------------------------------------------
ENV_FILE="$API_DIR/.env"
ENV_EXAMPLE="$API_DIR/.env.example"
ENV_CREATED=0
if [ -f "$ENV_FILE" ]; then
  log ".env mevcut; dokunulmuyor: $ENV_FILE"
else
  [ -f "$ENV_EXAMPLE" ] || die ".env yok ve .env.example bulunamadı: $ENV_EXAMPLE"
  ENV_CREATED=1
  if [ "$DRY_RUN" -eq 1 ]; then
    log "[dry-run] .env oluşturulacak: \"$ENV_EXAMPLE\" -> \"$ENV_FILE\" (chmod 600)"
  else
    log ".env oluşturuluyor: .env.example -> .env (chmod 600)"
    cp -- "$ENV_EXAMPLE" "$ENV_FILE" || die ".env kopyalanamadı: $ENV_FILE"
    chmod 600 -- "$ENV_FILE" || die ".env izinleri ayarlanamadı (chmod 600): $ENV_FILE"
  fi
fi

# --- Hesaplar (kullanıcıya bırakılır) -------------------------------------------
ACCOUNTS_FILE="$API_DIR/config/accounts.json"
ACCOUNTS_EXAMPLE="$API_DIR/config/accounts.example.json"
if [ -f "$ACCOUNTS_FILE" ]; then
  log "config/accounts.json mevcut; dokunulmuyor: $ACCOUNTS_FILE"
else
  log "config/accounts.json yok; OTOMATİK OLUŞTURULMADI (gerçek session yolları size aittir)"
  if [ -f "$ACCOUNTS_EXAMPLE" ]; then
    log "Öneri: \"$ACCOUNTS_EXAMPLE\" dosyasını \"$ACCOUNTS_FILE\" olarak kopyalayıp session yollarını düzenleyin (örnek değerler gerçek hesap değildir)."
  else
    log "config/accounts.json dosyasını hesaplarınıza göre kendiniz oluşturun."
  fi
fi

# --- Çalışma zamanı dizinleri ---------------------------------------------------
DATA_DIR="$API_DIR/data"
TMP_DIR="$DATA_DIR/tmp"
for d in "$DATA_DIR" "$TMP_DIR"; do
  if [ -d "$d" ]; then
    log "dizin mevcut: $d"
  elif [ -e "$d" ]; then
    die "$d var ama dizin değil; elle kontrol edin"
  elif [ "$DRY_RUN" -eq 1 ]; then
    log "[dry-run] dizin oluşturulacak: $d"
  else
    mkdir -p -- "$d" || die "dizin oluşturulamadı: $d"
    log "dizin oluşturuldu: $d"
  fi
done
log "Not: telegram-api/data/ çalışma zamanı verisidir (SQLite/log/PID/tmp); kalıcı değildir ve git'e eklenmez."

# --- ffmpeg / ffprobe (opsiyonel) -----------------------------------------------
MISSING_TOOLS=""
for tool in ffmpeg ffprobe; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    if [ -n "$MISSING_TOOLS" ]; then
      MISSING_TOOLS="$MISSING_TOOLS, $tool"
    else
      MISSING_TOOLS="$tool"
    fi
  fi
done
if [ -n "$MISSING_TOOLS" ]; then
  warn "$MISSING_TOOLS bulunamadı; video attribute/kapak özellikleri (as=video) için gereklidir. Kurulum başarılı sayıldı."
else
  log "ffmpeg/ffprobe bulundu."
fi

# --- Yönlendirme ----------------------------------------------------------------
if [ "$ENV_CREATED" -eq 1 ]; then
  log "Oluşturulan .env dosyasını düzenleyin: TGAPI_API_KEY (API anahtarı) ve gerekirse yolları."
  log "TG_API_ID/TG_API_HASH .env alanı değildir; TGAPI_ENV_FILE yolundaki dosyayı (varsayılan ~/telegram-user/.env) veya ortam değişkenlerini düzenleyin."
  if [ "$DRY_RUN" -eq 1 ]; then
    log "(Dry-run: dosya oluşturulmadı; gerçek kurulumda bu alanları düzenlemeniz gerekecek.)"
  fi
fi

printf '\n[install] Sonraki adımlar:\n'
printf '  1) telegram-api/.env dosyasını düzenleyin: TGAPI_API_KEY (API anahtarı) ve gerekirse TGAPI_DATA_DIR/TGAPI_ACCOUNTS_FILE/TGAPI_ALLOWED_ROOTS.\n'
printf '     TG_API_ID/TG_API_HASH için telegram-api/.env içindeki TGAPI_ENV_FILE yolundaki dosyayı (varsayılan ~/telegram-user/.env) veya ortam değişkenlerini düzenleyin.\n'
printf '  2) telegram-api/config/accounts.json dosyasını telegram-api/config/accounts.example.json örneğine göre oluşturup gerçek session yollarınızı yazın.\n'
printf '  3) Sunucuyu başlatın: bash telegram-api/run.sh\n'
printf '     API dokümanı: http://127.0.0.1:8099/docs\n'
printf '     API anahtarı: telegram-api/.env içindeki TGAPI_API_KEY (boşsa telegram-api/data/api_key dosyası)\n'
printf '  4) CLI kontrolü: cd telegram-api && .venv/bin/python -m clients.tgapi_client --help\n'

if [ "$DRY_RUN" -eq 1 ]; then
  log "Dry-run tamamlandı; hiçbir dosya, dizin veya venv değiştirilmedi."
else
  log "Kurulum tamamlandı."
fi
