#!/usr/bin/env bash
# TG AI Panel — curl örnekleri (v0.1.0)
#
# Varsayılan çalıştırma GÜVENLİDİR: yalnızca sağlık, hesap listesi, dry_run
# yükleme (mesaj göndermez), idempotency (dry_run), job listesi, sohbet/mesaj
# okuma ve hata örneklerini çalıştırır. HİÇBİR mesaj göndermez, HİÇBİR şey silmez.
#
# Gerçek gönderim yapan bölümler (küçük dosya → `me` ve metin mesajı → `me`)
# açıkça işaretlidir ve YALNIZCA `--send` bayrağıyla çalışır:
#
#     bash examples/curl_examples.sh                 # güvenli (salt okunur + dry_run)
#     bash examples/curl_examples.sh --send          # + `me` hedefine küçük gerçek gönderim
#     bash examples/curl_examples.sh --dry-mb 64     # dry-run dosya boyutu (vars. 32 MiB)
#     bash examples/curl_examples.sh --help
#
# Gereksinimler: bash, curl, python3 (JSON biçimlendirme). API anahtarı `.env`
# dosyasından (TGAPI_API_KEY) veya ortamdan okunur; ekrana YAZILMAZ.
# Test kuralı: yalnızca `test` hesabı; gerçek gönderim yalnızca `me` hedefine;
# v0.1'de silme yoktur. Geçici dosyalar /tmp altında üretilir ve çıkışta silinir.

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -f "$ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$ROOT/.env"
  set +a
fi

BASE="${TGAPI_URL:-http://127.0.0.1:${TGAPI_PORT:-8099}}"
BASE="${BASE%/}"
API_KEY="${TGAPI_API_KEY:-}"
SEND=0
DRY_MB="${DRY_MB:-32}"

usage() {
  sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --send) SEND=1 ;;
    --dry-mb)
      shift
      DRY_MB="${1:-32}"
      ;;
    --dry-mb=*) DRY_MB="${1#--dry-mb=}" ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Bilinmeyen argüman: $1 (kullanım: bash examples/curl_examples.sh [--send] [--dry-mb N])" >&2
      exit 2
      ;;
  esac
  shift
done

case "$DRY_MB" in
  ''|*[!0-9]*)
    echo "HATA: --dry-mb sayısal olmalı (verilen: $DRY_MB)" >&2
    exit 2
    ;;
esac

if ! command -v curl >/dev/null 2>&1; then
  echo "HATA: curl bulunamadı." >&2
  exit 2
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "HATA: python3 bulunamadı (JSON biçimlendirme için gerekli)." >&2
  exit 2
fi

# JSON'u okunaklı yazdır (stdin → stdout).
pretty() { python3 -m json.tool 2>/dev/null || cat; }

# JSON yanıtından job id'sini çıkar (stdin → stdout).
job_id() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(((d.get("data") or d) or {}).get("id",""))'; }

# İstek atıp yanıtı biçimlendir; hata zarfını da okunaklı gösterir.
api() {
  # api <yöntem> <yol> [veri]
  local method="$1" path="$2" data="${3:-}"
  if [ -n "$data" ]; then
    curl -sS -X "$method" "$BASE$path" -H "X-API-Key: $API_KEY" \
      -H 'Content-Type: application/json' -d "$data"
  else
    curl -sS -X "$method" "$BASE$path" -H "X-API-Key: $API_KEY"
  fi
}

# Hata örneklerini çalıştırır: JSON gövdeyi okunaklı, HTTP kodunu ayrı yazar.
show_err() {
  # show_err <başlık> <curl argümanları...>
  local title="$1"
  shift
  local http_code
  http_code="$(curl -sS -o "$TMP_WORK/err_body" -w '%{http_code}' "$@" 2>/dev/null)"
  echo "-- $title"
  if [ -s "$TMP_WORK/err_body" ]; then
    pretty < "$TMP_WORK/err_body"
  else
    echo "(gövde yok; sunucuya ulaşılamadı olabilir)"
  fi
  echo "[HTTP $http_code]"
}

TMP_WORK="$(mktemp -d /tmp/tgapi_curl_examples.XXXXXX)"
cleanup() {
  if [ -n "${TMP_WORK:-}" ] && [ -d "$TMP_WORK" ]; then
    rm -rf "$TMP_WORK"
    echo
    echo "Geçici dosyalar silindi: $TMP_WORK"
  fi
}
trap cleanup EXIT

# Sunucu ayakta mı? Değilse anlamlı bir hata ver.
if ! curl -sS -m 3 -o /dev/null "$BASE/v1/health" 2>/dev/null; then
  echo "HATA: $BASE adresine ulaşılamıyor. Sunucuyu başlatın: bash run.sh" >&2
  echo "      (TGAPI_URL veya .env içindeki TGAPI_HOST/TGAPI_PORT değerlerini kontrol edin.)" >&2
  exit 1
fi

if [ -z "$API_KEY" ]; then
  echo "UYARI: TGAPI_API_KEY boş; anahtar gerektiren çağrılar 401 dönecek." >&2
  echo "       .env dosyasını veya TGAPI_API_KEY ortam değişkenini ayarlayın." >&2
fi

echo "TG AI Panel curl örnekleri — base: $BASE"
echo "Mod: $([ "$SEND" = "1" ] && echo 'GÜVENLİ + GERÇEK GÖNDERİM (--send): hedef me' || echo 'güvenli (salt okunur + dry_run; gerçek gönderim yok)')"
echo "Dry-run dosya boyutu: ${DRY_MB} MiB"

TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(4))')"
DRY_FILE="$TMP_WORK/dry_${DRY_MB}mb_${TOKEN}.bin"
truncate -s "${DRY_MB}M" "$DRY_FILE" 2>/dev/null || dd if=/dev/zero of="$DRY_FILE" bs=1M count="$DRY_MB" status=none

# ---------------------------------------------------------------------------
echo
echo "### 1) Sağlık — anahtarsız (GET /v1/health)"
echo "curl -s $BASE/v1/health | python3 -m json.tool"
curl -sS "$BASE/v1/health" | pretty

# ---------------------------------------------------------------------------
echo
echo "### 2) Hesap listesi — anahtarlı (GET /v1/accounts)"
echo 'curl -s -H "X-API-Key: $TGAPI_API_KEY" '"$BASE"'/v1/accounts | python3 -m json.tool'
curl -sS "$BASE/v1/accounts" -H "X-API-Key: $API_KEY" | pretty

echo
echo "### 2b) Hesap profili — Telegram'a bağlanır (GET /v1/accounts/test)"
echo 'curl -s -H "X-API-Key: $TGAPI_API_KEY" '"$BASE"'/v1/accounts/test | python3 -m json.tool'
curl -sS "$BASE/v1/accounts/test" -H "X-API-Key: $API_KEY" | pretty

# ---------------------------------------------------------------------------
echo
echo "### 3) dry_run upload — ${DRY_MB} MiB, c=8; mesaj GÖNDERİLMEZ (POST /v1/uploads)"
echo "Dosya: $DRY_FILE"
echo 'curl -s -X POST .../v1/uploads -H "X-API-Key: \$TGAPI_API_KEY" -H "Content-Type: application/json" -d '"'"'{"file_path":"'"$DRY_FILE"'","dry_run":true,"concurrency":8,"part_size_kb":512}'"'"''
DRY_RESP="$(api POST /v1/uploads "{\"file_path\":\"$DRY_FILE\",\"dry_run\":true,\"concurrency\":8,\"part_size_kb\":512}")"
printf '%s' "$DRY_RESP" | pretty
DRY_ID="$(printf '%s' "$DRY_RESP" | job_id)"

if [ -n "$DRY_ID" ]; then
  echo
  echo "### 4) Job bekle — dry_run tamamlanana kadar (GET /v1/jobs/$DRY_ID/wait?timeout_seconds=180)"
  echo "curl -s -H \"X-API-Key: \$TGAPI_API_KEY\" \"$BASE/v1/jobs/$DRY_ID/wait?timeout_seconds=180\" | python3 -m json.tool"
  api GET "/v1/jobs/$DRY_ID/wait?timeout_seconds=180" | pretty

  echo
  echo "### 5) Job durumu (GET /v1/jobs/$DRY_ID)"
  api GET "/v1/jobs/$DRY_ID" | pretty
else
  echo "UYARI: dry_run job oluşturulamadı; bekleme adımları atlanıyor." >&2
fi

# ---------------------------------------------------------------------------
echo
echo "### 6) Idempotency — aynı anahtar + aynı gövde → aynı job (POST /v1/uploads, dry_run)"
IDEM_KEY="curl-ornek-${TOKEN}-$(date +%s)"
IDEM_BODY="{\"file_path\":\"$DRY_FILE\",\"dry_run\":true,\"concurrency\":8,\"idempotency_key\":\"$IDEM_KEY\"}"
echo "Idempotency anahtarı: $IDEM_KEY"
echo "-- ilk istek:"
curl -sS -D "$TMP_WORK/h1" -o "$TMP_WORK/b1" -X POST "$BASE/v1/uploads" \
  -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d "$IDEM_BODY"
if LC_ALL=C grep -qi '^x-idempotent-replay: *true' "$TMP_WORK/h1"; then
  echo "   X-Idempotent-Replay: true (beklenmiyordu; anahtar daha önce kullanılmış olabilir)"
else
  echo "   X-Idempotent-Replay başlığı yok (yeni job)"
fi
pretty < "$TMP_WORK/b1"
IDEM_ID_1="$(pretty < "$TMP_WORK/b1" | job_id)"

echo "-- ikinci istek (aynı anahtar + aynı gövde; X-Idempotent-Replay: true ve aynı job id beklenir):"
curl -sS -D "$TMP_WORK/h2" -o "$TMP_WORK/b2" -X POST "$BASE/v1/uploads" \
  -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d "$IDEM_BODY"
LC_ALL=C grep -i '^x-idempotent-replay' "$TMP_WORK/h2" || echo "   (X-Idempotent-Replay başlığı gelmedi)"
pretty < "$TMP_WORK/b2"
IDEM_ID_2="$(pretty < "$TMP_WORK/b2" | job_id)"
if [ -n "$IDEM_ID_1" ] && [ "$IDEM_ID_1" = "$IDEM_ID_2" ]; then
  echo "   OK: aynı job id döndü ($IDEM_ID_1)"
else
  echo "   UYARI: job id'leri farklı ($IDEM_ID_1 vs $IDEM_ID_2)" >&2
fi

echo "-- aynı anahtar + FARKLI gövde → 409 IDEMPOTENCY_CONFLICT beklenir:"
show_err "aynı anahtar + farklı gövde (409 IDEMPOTENCY_CONFLICT beklenir):" \
  -X POST "$BASE/v1/uploads" -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' \
  -d "{\"file_path\":\"$DRY_FILE\",\"dry_run\":true,\"caption\":\"farkli govde\",\"idempotency_key\":\"$IDEM_KEY\"}"

# ---------------------------------------------------------------------------
echo
echo "### 7) Job listesi (GET /v1/jobs?limit=5)"
api GET "/v1/jobs?limit=5" | pretty

echo
echo "### 8) Sohbet listesi — salt okunur (GET /v1/chats?limit=5)"
api GET "/v1/chats?limit=5" | pretty

echo
echo "### 9) Mesaj listesi — salt okunur, hedef 'me' (GET /v1/messages?chat=me&limit=5)"
api GET "/v1/messages?chat=me&limit=5" | pretty

# ---------------------------------------------------------------------------
echo
echo "### 10) Hata zarfı örnekleri"
show_err "10a) Anahtarsız istek → 401 UNAUTHORIZED:" "$BASE/v1/accounts"
show_err "10b) Yanlış anahtar → 401 UNAUTHORIZED:" "$BASE/v1/accounts" -H 'X-API-Key: yanlis-anahtar'
show_err "10c) Bilinmeyen hesap → 404 ACCOUNT_UNKNOWN:" "$BASE/v1/accounts/olmayan-hesap" -H "X-API-Key: $API_KEY"
show_err "10d) Olmayan dosya (dry_run) → 400 FILE_NOT_FOUND:" \
  -X POST "$BASE/v1/uploads" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d "{\"file_path\":\"$TMP_WORK/olmayan-dosya.bin\",\"dry_run\":true}"
show_err "10e) İzinli kök dışında dosya → 400/403 PATH_NOT_ALLOWED (/etc/passwd salt okunur deneme):" \
  -X POST "$BASE/v1/uploads" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"file_path":"/etc/passwd","dry_run":true}'
show_err "10f) Geçersiz concurrency → 422 VALIDATION_ERROR (dry_run; yükleme başlamaz):" \
  -X POST "$BASE/v1/uploads" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d "{\"file_path\":\"$DRY_FILE\",\"dry_run\":true,\"concurrency\":99}"

# ---------------------------------------------------------------------------
# GERÇEK GÖNDERİM BÖLÜMLERİ — yalnızca `--send` ile çalışır; hedef daima `me`
# (Kaydedilenler). Test mesajları küçüktür ve v0.1'de silinmez; Kaydedilenler'de
# kalabilir. Başka sohbete/kanala gönderim yapmayın.
# ---------------------------------------------------------------------------
echo
if [ "$SEND" != "1" ]; then
  echo "### 11) GERÇEK GÖNDERİM atlandı (küçük dosya → me; POST /v1/uploads, target=me)"
  echo "    Çalıştırmak için: bash examples/curl_examples.sh --send"
  echo "### 12) GERÇEK GÖNDERİM atlandı (metin mesajı → me; POST /v1/messages, target=me)"
  echo "    Çalıştırmak için: bash examples/curl_examples.sh --send"
  echo
  echo "Güvenli örnekler tamamlandı. Gerçek gönderim yapılmadı."
  exit 0
fi

# --- 11) GERÇEK: küçük dosya → me -----------------------------------------
SMALL_FILE="$TMP_WORK/tgapi_curl_kucuk_${TOKEN}.txt"
printf 'TGAPI curl ornegi\ntoken: %s\nBu kucuk test dosyasi `me` (Kaydedilenler) hedefine gonderildi.\n' "$TOKEN" > "$SMALL_FILE"
echo "### 11) GERÇEK GÖNDERİM — küçük dosya → me (Kaydedilenler), caption: TGAPI curl smoke $TOKEN"
echo "curl -s -X POST $BASE/v1/uploads -H \"X-API-Key: \$TGAPI_API_KEY\" -H 'Content-Type: application/json' -d '{\"file_path\":\"$SMALL_FILE\",\"target\":\"me\",\"caption\":\"TGAPI curl smoke $TOKEN\"}'"
SMALL_RESP="$(api POST /v1/uploads "{\"file_path\":\"$SMALL_FILE\",\"target\":\"me\",\"caption\":\"TGAPI curl smoke $TOKEN\"}")"
printf '%s' "$SMALL_RESP" | pretty
SMALL_ID="$(printf '%s' "$SMALL_RESP" | job_id)"
if [ -n "$SMALL_ID" ]; then
  echo "-- gönderim tamamlanana kadar bekle (GET /v1/jobs/$SMALL_ID/wait?timeout_seconds=120):"
  api GET "/v1/jobs/$SMALL_ID/wait?timeout_seconds=120" | pretty
  echo "-- doğrulama: Kaydedilenler'de son mesajlar (GET /v1/messages?chat=me&limit=3):"
  api GET "/v1/messages?chat=me&limit=3" | pretty
else
  echo "UYARI: küçük dosya job'ı oluşturulamadı." >&2
fi

# --- 12) GERÇEK: metin mesajı → me ----------------------------------------
echo
echo "### 12) GERÇEK GÖNDERİM — metin mesajı → me (Kaydedilenler)"
MESSAGE_TEXT="TGAPI curl smoke test ${TOKEN} — bu bir test mesajıdır; v0.1'de silme yoktur."
echo "curl -s -X POST $BASE/v1/messages -H \"X-API-Key: \$TGAPI_API_KEY\" -H 'Content-Type: application/json' -d '{\"target\":\"me\",\"text\":\"$MESSAGE_TEXT\"}'"
MSG_RESP="$(api POST /v1/messages "{\"target\":\"me\",\"text\":\"$MESSAGE_TEXT\"}")"
printf '%s' "$MSG_RESP" | pretty
MSG_ID="$(printf '%s' "$MSG_RESP" | job_id)"
if [ -n "$MSG_ID" ]; then
  echo "-- gönderim tamamlanana kadar bekle (GET /v1/jobs/$MSG_ID/wait?timeout_seconds=60):"
  api GET "/v1/jobs/$MSG_ID/wait?timeout_seconds=60" | pretty
fi

echo
echo "Gerçek gönderim örnekleri tamamlandı (hedef: me). Test mesajları Kaydedilenler'de kalır; silme yapılmadı."
