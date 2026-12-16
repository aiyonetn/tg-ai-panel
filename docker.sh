#!/usr/bin/env bash
# TG AI Panel — Docker Compose sarmalayıcısı.
#
# Kullanım:
#   bash docker.sh up -d --build
#   bash docker.sh logs -f api
#   bash docker.sh down
#   bash docker.sh exec -T api python -m clients.tgapi_client health
#
# Volume dizinlerini oluşturur, Docker rootless mi rootful mu algılar ve
# container kullanıcısını (TGAPI_UID/TGAPI_GID) buna göre ayarlar:
#   - rootless Docker: 0:0 (container root host kullanıcısına map olur)
#   - rootful Docker:  $(id -u):$(id -g)
# Önceden tanımlı TGAPI_UID / TGAPI_GID değerleri korunur.
# Doğrudan `docker compose` kullananlar aynı değişkenleri kendileri set etmelidir.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

usage() {
  cat <<'EOF'
Kullanım: bash docker.sh <docker compose args...>

Örnekler:
  bash docker.sh up -d --build
  bash docker.sh logs -f api
  bash docker.sh ps
  bash docker.sh down
  bash docker.sh exec -T api python -m clients.tgapi_client health

Ortam değişkenleri:
  TGAPI_UID / TGAPI_GID  Container kullanıcısı (varsayılan: rootless=0:0,
                         rootful=id -u:id -g; önceden set edilirse korunur).
EOF
}

case "${1:-}" in
  ""|-h|--help|help)
    usage
    [ "$#" -eq 0 ] && exit 2 || exit 0
    ;;
esac

# Volume dizinleri (varsa dokunmaz).
mkdir -p \
  "$ROOT_DIR/telegram-api/data/sessions" \
  "$ROOT_DIR/telegram-api/config" \
  "$ROOT_DIR/telegram-api/files" \
  "$ROOT_DIR/telegram-api/downloads"

if [ -z "${TGAPI_UID:-}" ] || [ -z "${TGAPI_GID:-}" ]; then
  security_options="$(docker info --format '{{json .SecurityOptions}}' 2>/dev/null || true)"
  if printf '%s' "$security_options" | grep -qi 'rootless'; then
    default_uid=0
    default_gid=0
  else
    default_uid="$(id -u)"
    default_gid="$(id -g)"
  fi
  : "${TGAPI_UID:=$default_uid}"
  : "${TGAPI_GID:=$default_gid}"
fi
export TGAPI_UID TGAPI_GID

exec docker compose "$@"
