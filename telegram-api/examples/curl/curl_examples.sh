#!/usr/bin/env bash
# TG AI Panel — curl örnekleri (v0.1.0)
#
# Varsayılan çalıştırma GÜVENLİDİR: yalnızca sağlık, hesap listesi, dry_run
# yükleme (mesaj göndermez), idempotency (dry_run), job listesi, sohbet/mesaj
# okuma, forum konuları (topics; salt okunur list/detay/mesaj?topic=), arama
# (search), medya bilgisi (duration/width/height), mükerrer ön kontrol
# (precheck; dosya hash'ler, mesaj göndermez), webhook kaydı (enabled:false;
# list/get/patch, test ATILMAZ) ve hata örneklerini çalıştırır. HİÇBİR mesaj
# göndermez, HİÇBİR şey silmez. Telegram'dan silme yoktur.
#
# Opt-in (açıkça istenirse) bölümler:
#     --send       `me` hedefine küçük dosya + metin mesajı (GERÇEK GÖNDERİM)
#     --download   `me`'deki mevcut küçük dosyayı /tmp'ye indirir (salt okuma;
#                  Telegram'dan silme yok; geçici dizin çıkışta silinir)
#     --forward    `me`'deki mevcut bir mesajı `me`'ye Telegram forward olarak
#                  iletir (GERÇEK GÖNDERİM; içerik yeniden yüklenmez; yeni
#                  forward mesajı oluşur; Telegram'dan silme yok)
#     --album      `me`'ye küçük bir video + `.srt` altyazıyı TEK albüm job'ı
#                  olarak gönderir (GERÇEK GÖNDERİM; 1..10 öğe; tek job; yeni
#                  mesajlar oluşur; Telegram'dan silme yok; geçici medya /tmp'de
#                  üretilir ve çıkışta silinir). ffmpeg varsa video + `.srt`
#                  karışık medya sınıfıdır → ayrı ardışık mesajlar: grouped=false,
#                  grouped_id=null, result.groups iki tek-öğeli koşu. ffmpeg
#                  yoksa video yerine küçük metin dosyası kullanılır; iki belge
#                  aynı sınıf olduğundan tek grupta birleşir: grouped=true, ortak
#                  grouped_id, result.groups tek koşu.
#     --sse        dry-run job ile `curl -N` SSE akışı (yavaş; mesaj göndermez)
#     --webhook    webhook `test` ucu + dry-run job tetikleme (gerçek POST atar;
#                  önce alıcı: examples/webhook/webhook_receiver.py); sonunda enabled:false
#     --webhook-url URL  test/tetikleme için alıcı URL'si (vars. http://127.0.0.1:8765/hook)
#
#     bash examples/curl/curl_examples.sh                 # güvenli (salt okunur + dry_run)
#     bash examples/curl/curl_examples.sh --send          # + `me` hedefine küçük gerçek gönderim
#     bash examples/curl/curl_examples.sh --download      # + me'deki küçük dosyayı /tmp'ye indir
#     bash examples/curl/curl_examples.sh --forward       # + me'deki mevcut mesajı me'ye forward et
#     bash examples/curl/curl_examples.sh --album         # + me'ye video + .srt tek job (karışık sınıf → ayrı mesajlar)
#     bash examples/curl/curl_examples.sh --sse           # + dry-run job ile SSE curl -N
#     bash examples/curl/curl_examples.sh --webhook       # + webhook test + dry-run tetikleme
#     bash examples/curl/curl_examples.sh --dry-mb 64     # dry-run dosya boyutu (vars. 32 MiB)
#     bash examples/curl/curl_examples.sh --help
#
# Gereksinimler: bash, curl, python3 (JSON biçimlendirme). API anahtarı `.env`
# dosyasından (TGAPI_API_KEY) veya ortamdan okunur; ekrana YAZILMAZ.
# Test kuralı: yalnızca `test` hesabı; gerçek gönderim yalnızca `me` hedefine;
# forum gruplarına test mesajı GÖNDERİLMEZ; v0.1'de silme yoktur. Geçici
# dosyalar /tmp altında üretilir ve çıkışta silinir.

set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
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
SSE=0
DOWNLOAD=0
FORWARD=0
ALBUM=0
WEBHOOK=0
WEBHOOK_URL="${WEBHOOK_URL:-http://127.0.0.1:8765/hook}"
DRY_MB="${DRY_MB:-32}"

usage() {
  sed -n '2,/^$/p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

while [ $# -gt 0 ]; do
  case "$1" in
    --send) SEND=1 ;;
    --sse) SSE=1 ;;
    --download) DOWNLOAD=1 ;;
    --forward) FORWARD=1 ;;
    --album) ALBUM=1 ;;
    --webhook) WEBHOOK=1 ;;
    --webhook-url)
      shift
      WEBHOOK_URL="${1:-http://127.0.0.1:8765/hook}"
      ;;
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
      echo "Bilinmeyen argüman: $1 (kullanım: bash examples/curl/curl_examples.sh [--send] [--download] [--forward] [--album] [--sse] [--webhook] [--webhook-url URL] [--dry-mb N])" >&2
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
echo "Opt-in: download=$([ "$DOWNLOAD" = "1" ] && echo açık || echo kapalı) forward=$([ "$FORWARD" = "1" ] && echo açık || echo kapalı) album=$([ "$ALBUM" = "1" ] && echo açık || echo kapalı) sse=$([ "$SSE" = "1" ] && echo açık || echo kapalı) webhook=$([ "$WEBHOOK" = "1" ] && echo 'açık (test + tetikleme)' || echo 'kapalı (yalnız kayıt/liste/patch)')"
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
# Forum konuları (topics) — SALT OKUNUR; mesaj göndermez, silmez.
# Test forum grupları: -1003930719892 (Regular Show; 9 öğe = General + 8 sezon,
# count=8) ve -1004499591562 (Adventure Time; 13 öğe, count=12). 'me' forum
# değildir. Topic ID = mesajlardaki reply_to = topics listesindeki id.
# ---------------------------------------------------------------------------
echo
echo "### 9b) Forum konuları — salt okunur (GET /v1/chats/{chat}/topics...)"
echo "-- 9b-1) Konu listesi: GET /v1/chats/-1003930719892/topics?limit=10 (Regular Show; 9 öğe, count=8)"
echo "curl -s -H \"X-API-Key: \$TGAPI_API_KEY\" \"$BASE/v1/chats/-1003930719892/topics?limit=10\" | python3 -m json.tool"
api GET "/v1/chats/-1003930719892/topics?limit=10" | pretty

echo
echo "-- 9b-2) Başlıkta arama: GET /v1/chats/-1003930719892/topics?q=Sezon%2007"
api GET "/v1/chats/-1003930719892/topics?q=Sezon%2007" | pretty

echo
echo "-- 9b-3) Tek konu: GET /v1/chats/-1003930719892/topics/180 (\"🎬 Sezon 07\", top_message=256)"
api GET "/v1/chats/-1003930719892/topics/180" | pretty

echo
echo "-- 9b-4) Konunun mesajları: GET /v1/messages?chat=-1003930719892&topic=154&limit=3 (Sezon 06; reply_to 154)"
api GET "/v1/messages?chat=-1003930719892&topic=154&limit=3" | pretty

echo
echo "-- 9b-5) İkinci forum grubu: GET /v1/chats/-1004499591562/topics?limit=100 (Adventure Time; 13 öğe, count=12)"
api GET "/v1/chats/-1004499591562/topics?limit=100" | pretty

# ---------------------------------------------------------------------------
# Yeni özellikler — SALT OKUNUR: arama, medya bilgisi, mükerrer ön kontrol,
# webhook kaydı (enabled:false). İndirme/SSE/test-tetikleme opt-in'dir.
# ---------------------------------------------------------------------------
echo
echo "### 9c) Arama — salt okunur (GET /v1/search)"
echo "-- 9c-1) Tüm sohbetlerde arama: GET /v1/search?q=Regular%20Show&limit=3"
echo 'curl -s -H "X-API-Key: $TGAPI_API_KEY" "'"$BASE"'/v1/search?q=Regular%20Show&limit=3" | python3 -m json.tool'
api GET "/v1/search?q=Regular%20Show&limit=3" | pretty

echo
echo "-- 9c-2) Forum konusunda arama: GET /v1/search?q=Eileen&chat=-1003930719892&topic=180&limit=5 (msg 256 beklenir)"
api GET "/v1/search?q=Eileen&chat=-1003930719892&topic=180&limit=5" | pretty

echo
echo "-- 9c-3) Sohbette arama: GET /v1/search?q=TGAPI&chat=me&limit=3"
api GET "/v1/search?q=TGAPI&chat=me&limit=3" | pretty

echo
echo "### 9d) Medya bilgisi — duration/width/height (GET /v1/messages?chat=...&topic=180&limit=1; msg 256)"
MEDIA_JSON="$(api GET "/v1/messages?chat=-1003930719892&topic=180&limit=1")"
printf '%s' "$MEDIA_JSON" | pretty
printf '%s' "$MEDIA_JSON" | python3 -c 'import json,sys
d=json.load(sys.stdin); d=d.get("data") or d; items=d.get("items") or []
m=items[0] if items else {}
doc=((m.get("media") or {}).get("document") or {})
print("  -> msg", m.get("id"), "duration=", doc.get("duration"), "width=", doc.get("width"), "height=", doc.get("height"))' 2>/dev/null || true

echo
echo "### 9e) Mükerrer ön kontrol — salt okunur, job oluşturmaz (POST /v1/uploads/precheck)"
PRECHECK_FILE="$TMP_WORK/precheck_kucuk_${TOKEN}.bin"
printf 'TGAPI precheck ornegi %s\n' "$TOKEN" > "$PRECHECK_FILE"
echo "Dosya: $PRECHECK_FILE ($(wc -c < "$PRECHECK_FILE" | tr -d ' ') bayt)"
PRECHECK_JSON="$(api GET "/v1/messages?chat=-1003930719892&topic=180&limit=1")"
PRECHECK_CAPTION="$(printf '%s' "$PRECHECK_JSON" | python3 -c 'import json,sys
d=json.load(sys.stdin); d=d.get("data") or d; items=d.get("items") or []
m=next((x for x in items if x.get("id")==256), items[0] if items else {})
print(m.get("text") or "")')"
echo "-- hedefteki msg 256 caption'ı alındı (ilk 80 karakter): $(printf '%s' "$PRECHECK_CAPTION" | head -c 80 | tr '\n' ' ')..."
echo "-- 9e-1) caption eşleşmesi (dosya farklı → exists=true, reasons=[caption] beklenir):"
BODY="$(python3 -c 'import json,sys; print(json.dumps({"target":"-1003930719892","topic":180,"caption":sys.argv[1],"file_path":sys.argv[2],"scan_limit":100}, ensure_ascii=False))' "$PRECHECK_CAPTION" "$PRECHECK_FILE")"
api POST /v1/uploads/precheck "$BODY" | pretty

echo
echo "-- 9e-2) yanlış caption + farklı dosya → exists=false beklenir:"
BODY="$(python3 -c 'import json,sys; print(json.dumps({"target":"-1003930719892","topic":180,"caption":"TGAPI olmayan caption "+sys.argv[1],"file_path":sys.argv[2],"scan_limit":100}, ensure_ascii=False))' "$TOKEN" "$PRECHECK_FILE")"
api POST /v1/uploads/precheck "$BODY" | pretty

echo
echo "-- 9e-3) me hedefi + olmayan caption → exists=false beklenir:"
BODY="$(python3 -c 'import json,sys; print(json.dumps({"target":"me","caption":"olmayan-caption-"+sys.argv[1],"file_path":sys.argv[2]}, ensure_ascii=False))' "$TOKEN" "$PRECHECK_FILE")"
api POST /v1/uploads/precheck "$BODY" | pretty

echo
echo "### 9f) Webhook kaydı — REST (MCP aracı yok; DELETE ucu yok; devre dışı bırakma: enabled:false)"
WEBHOOK_SECRET="${WEBHOOK_SECRET:-tgapi-ornek-sir-${TOKEN}}"
if [ "$WEBHOOK" = "1" ]; then WH_ENABLED="true"; else WH_ENABLED="false"; fi
echo "URL: $WEBHOOK_URL · secret: (8+ karakter; örnek değer) · enabled: $WH_ENABLED"
echo "-- 9f-1) Kayıt: POST /v1/webhooks (secret yalnız bu yanıtta düz metin döner)"
WH_BODY="$(python3 -c 'import json,sys; print(json.dumps({"url":sys.argv[1],"events":["job.done","job.failed"],"secret":sys.argv[2],"enabled":sys.argv[3]=="true"}, ensure_ascii=False))' "$WEBHOOK_URL" "$WEBHOOK_SECRET" "$WH_ENABLED")"
WH_RESP="$(api POST /v1/webhooks "$WH_BODY")"
printf '%s' "$WH_RESP" | pretty
WH_ID="$(printf '%s' "$WH_RESP" | python3 -c 'import json,sys
try:
    d=json.load(sys.stdin)
except Exception:
    d={}
print(((d.get("data") or d) or {}).get("id",""))')"
if [ -n "$WH_ID" ]; then
  echo
  echo "-- 9f-2) Liste: GET /v1/webhooks (secret gizli; secret_set=true)"
  api GET "/v1/webhooks" | pretty

  echo
  echo "-- 9f-3) PATCH: GET /v1/webhooks/$WH_ID ile güncelle (olaylar + url aynı; enabled korunur)"
  api PATCH "/v1/webhooks/$WH_ID" '{"events":["job.done","job.failed"]}' | pretty

  if [ "$WEBHOOK" = "1" ]; then
    echo
    echo "-- 9f-4) TEST teslimatı: POST /v1/webhooks/$WH_ID/test — kayıtlı URL'ye webhook.test POST atar"
    echo "    Alıcı: $WEBHOOK_URL (çalışmıyorsa delivered:false döner; HTTP yine 200)"
    api POST "/v1/webhooks/$WH_ID/test" | pretty

    echo
    echo "-- 9f-5) Uçtan uca: dry-run job tetikle (mesaj GÖNDERİLMEZ) → job.done teslimatı alıcıya gider"
    WH_JOB_ID="$(api POST /v1/uploads "{\"file_path\":\"$DRY_FILE\",\"dry_run\":true,\"concurrency\":8}" | job_id)"
    echo "    job: $WH_JOB_ID (dry-run; $DRY_FILE)"
    if [ -n "$WH_JOB_ID" ]; then
      api GET "/v1/jobs/$WH_JOB_ID/wait?timeout_seconds=180" >/dev/null
      sleep 2
    fi
  else
    echo
    echo "-- 9f-4) test teslimatı atlandı (gerçek POST atar): bash examples/curl/curl_examples.sh --webhook"
    echo "-- 9f-5) uçtan uca job tetikleme atlandı (opt-in): --webhook"
  fi

  echo
  echo "-- 9f-6) Teslimat kayıtları: GET /v1/webhooks/$WH_ID/deliveries?limit=5"
  api GET "/v1/webhooks/$WH_ID/deliveries?limit=5" | pretty

  echo
  echo "-- 9f-7) Devre dışı bırak: PATCH /v1/webhooks/$WH_ID {\"enabled\":false} (silme yok; listede kalır)"
  api PATCH "/v1/webhooks/$WH_ID" '{"enabled":false}' | pretty
else
  echo "UYARI: webhook kaydı oluşturulamadı (uç henüz canlı değil olabilir): $WH_RESP" >&2
fi

echo
echo "### 9g) SSE — job olayları (GET /v1/jobs/{job_id}/events; opt-in: --sse)"
if [ "$SSE" = "1" ]; then
  echo "-- dry-run job başlat (mesaj GÖNDERİLMEZ; $DRY_FILE):"
  SSE_ID="$(api POST /v1/uploads "{\"file_path\":\"$DRY_FILE\",\"dry_run\":true,\"concurrency\":8}" | job_id)"
  echo "    job: $SSE_ID"
  if [ -n "$SSE_ID" ]; then
    echo "-- curl -N -H \"X-API-Key: \$TGAPI_API_KEY\" \"$BASE/v1/jobs/$SSE_ID/events?timeout_seconds=60\""
    curl -sS -N -H "X-API-Key: $API_KEY" -H 'Accept: text/event-stream' \
      "$BASE/v1/jobs/$SSE_ID/events?timeout_seconds=60" || true
    echo
    echo "-- (akış bitti: event: job ... event: end; SSE EventSource başlık gönderemez → fetch/curl -H kullanın)"
  fi
else
  echo "SSE bölümü atlandı (opt-in): bash examples/curl/curl_examples.sh --sse"
  echo "  Örnek: curl -N -H \"X-API-Key: \$TGAPI_API_KEY\" \"$BASE/v1/jobs/JOB_ID/events?timeout_seconds=60\""
fi

echo
echo "### 9h) İndirme — POST /v1/downloads (opt-in: --download; yalnız me'deki mevcut küçük dosya)"
if [ "$DOWNLOAD" = "1" ]; then
  ME_JSON="$(api GET "/v1/messages?chat=me&limit=100")"
  DL_PICK="$(printf '%s' "$ME_JSON" | python3 -c 'import json,sys
try:
    d=json.load(sys.stdin)
except Exception:
    d={}
d=d.get("data") or d
items=d.get("items") or []
cands=[]
for m in items:
    doc=((m.get("media") or {}).get("document") or {})
    size=doc.get("size")
    if isinstance(size,int) and 0 < size <= 2*1024*1024:
        cands.append((size, m.get("id")))
cands.sort()
print(cands[0][1] if cands else "")')"
  if [ -n "$DL_PICK" ]; then
    DL_DIR="$TMP_WORK/indirilenler_$TOKEN"
    echo "-- kaynak: me / message_id=$DL_PICK; hedef dizin: $DL_DIR (çıkışta silinir; Telegram'dan silme yok)"
    DL_BODY="$(python3 -c 'import json,sys; print(json.dumps({"chat":"me","message_id":int(sys.argv[1]),"dest_dir":sys.argv[2]}))' "$DL_PICK" "$DL_DIR")"
    echo "-- 9h-1) POST /v1/downloads (chat+message_id):"
    DL_RESP="$(api POST /v1/downloads "$DL_BODY")"
    printf '%s' "$DL_RESP" | pretty
    DL_ID="$(printf '%s' "$DL_RESP" | job_id)"
    if [ -n "$DL_ID" ]; then
      echo "-- bekle: GET /v1/jobs/$DL_ID/wait?timeout_seconds=180"
      api GET "/v1/jobs/$DL_ID/wait?timeout_seconds=180" | pretty
      echo "-- indirilen dosyalar:"
      ls -la "$DL_DIR" 2>/dev/null || echo "  (dizin yok)"
      echo "-- 9h-2) İkinci indirme aynı hedefe (otomatik sonek ' (1)' beklenir; ilk dosya korunur):"
      DL2_ID="$(api POST /v1/downloads "$DL_BODY" | job_id)"
      if [ -n "$DL2_ID" ]; then
        api GET "/v1/jobs/$DL2_ID/wait?timeout_seconds=180" | pretty
        ls -la "$DL_DIR" 2>/dev/null || true
      fi
      echo "-- 9h-3) GET /v1/jobs?kind=download&limit=5:"
      api GET "/v1/jobs?kind=download&limit=5" | pretty
    fi
  else
    echo "UYARI: me'de <=2 MiB küçük dosya mesajı bulunamadı; indirme örneği atlandı." >&2
  fi
else
  echo "İndirme bölümü atlandı (opt-in): bash examples/curl/curl_examples.sh --download"
  echo "  Yalnızca me'deki mevcut küçük dosya /tmp'ye indirilir; çıkışta geçici dizin silinir."
fi

# ---------------------------------------------------------------------------
echo
echo "### 9i) İletme — POST /v1/forward (opt-in: --forward; yalnız me'deki mevcut mesaj → me)"
if [ "$FORWARD" = "1" ]; then
  FWD_ME_JSON="$(api GET "/v1/messages?chat=me&limit=10")"
  FWD_PICK="$(printf '%s' "$FWD_ME_JSON" | python3 -c 'import json,sys
try:
    d=json.load(sys.stdin)
except Exception:
    d={}
d=d.get("data") or d
items=d.get("items") or []
print(items[0].get("id") if items and items[0].get("id") else "")')"
  if [ -n "$FWD_PICK" ]; then
    echo "-- kaynak: me / message_id=$FWD_PICK → hedef: me (yeni forward mesajı oluşur; Telegram'dan silme yok)"
    FWD_BODY="$(python3 -c 'import json,sys; print(json.dumps({"chat":"me","message_id":int(sys.argv[1]),"target":"me"}))' "$FWD_PICK")"
    echo "-- 9i-1) POST /v1/forward (chat+message_id, target=me):"
    FWD_RESP="$(api POST /v1/forward "$FWD_BODY")"
    printf '%s' "$FWD_RESP" | pretty
    FWD_ID="$(printf '%s' "$FWD_RESP" | job_id)"
    if [ -n "$FWD_ID" ]; then
      echo "-- bekle: GET /v1/jobs/$FWD_ID/wait?timeout_seconds=120"
      api GET "/v1/jobs/$FWD_ID/wait?timeout_seconds=120" | pretty
      echo "-- 9i-2) GET /v1/jobs?kind=forward&limit=5:"
      api GET "/v1/jobs?kind=forward&limit=5" | pretty
    fi
  else
    echo "UYARI: me'de forward edilecek mesaj bulunamadı; iletme örneği atlandı." >&2
  fi
else
  echo "İletme bölümü atlandı (opt-in): bash examples/curl/curl_examples.sh --forward"
  echo "  Yalnızca me'deki mevcut bir mesaj me'ye forward edilir (yeni mesaj oluşur)."
fi

# ---------------------------------------------------------------------------
echo
echo "### 9j) Albüm / çoklu dosya — POST /v1/albums (opt-in: --album; video + .srt tek job)"
# Beklenti: ffmpeg varsa video + .srt karışık medya sınıfıdır; Telegram bunları tek
# grupta kabul etmez (400 MEDIA_INVALID); backend media_class başına ardışık koşulara
# böler: sonuçta grouped=false, grouped_id=null, result.groups iki tek-öğeli koşu olur.
# ffmpeg yoksa video yerine küçük metin dosyası kullanılır; iki belge (metin + .srt)
# aynı sınıftır → tek Telegram medya grubu: grouped=true, ortak grouped_id, result.groups
# tek koşu olur. Her iki durumda da TEK job'dur (ikinci upload job'ı/kuyruk beklemesi yok;
# öğe sırası/caption korunur). Aynı sınıf öğeler (ör. 2 .srt veya 2 video) tek grupta
# birleşir. Altyazının Telegram istemcisinde videoya otomatik bağlanması doğrulanmadı
# (ürün vaadi değil); .srt/.vtt auto'da doküman olarak gider.
if [ "$ALBUM" = "1" ]; then
  ALBUM_VIDEO="$TMP_WORK/tgapi_album_video_${TOKEN}.mp4"
  ALBUM_SRT="$TMP_WORK/tgapi_album_altyazi_${TOKEN}.srt"
  # 1 sn'lik küçük mp4 üret (ffmpeg varsa); yoksa iki küçük metin dosyasıyla dene.
  if command -v ffmpeg >/dev/null 2>&1 && \
     ffmpeg -hide_banner -loglevel error -y -f lavfi -i "color=c=black:s=160x120:d=1" \
       -pix_fmt yuv420p -movflags +faststart "$ALBUM_VIDEO" >/dev/null 2>&1; then
    ALBUM_ITEM1="$ALBUM_VIDEO"
    ALBUM_EXPECT="grouped=false, grouped_id=null, result.groups 2 tek-öğeli koşu (video + belge ayrı mesajlar; tek job)"
  else
    echo "UYARI: ffmpeg yok/başarısız; video yerine küçük metin dosyası kullanılıyor (iki belge → grouped=true)." >&2
    ALBUM_ITEM1="$TMP_WORK/tgapi_album_medya_${TOKEN}.txt"
    printf 'TGAPI album ornek icerik %s\n' "$TOKEN" > "$ALBUM_ITEM1"
    ALBUM_EXPECT="grouped=true, ortak grouped_id, result.groups tek koşu (iki belge aynı grupta; tek job)"
  fi
  printf '1\n00:00:00,000 --> 00:00:01,000\nTGAPI album altyazi ornegi %s\n' "$TOKEN" > "$ALBUM_SRT"
  echo "-- öğeler: $(basename "$ALBUM_ITEM1") + $(basename "$ALBUM_SRT") → hedef: me (yeni mesajlar oluşur; Telegram'dan silme yok)"
  ALBUM_BODY="$(python3 -c 'import json,sys
print(json.dumps({"target":"me","items":[
    {"file_path":sys.argv[1],"caption":"🎬 TGAPI album smoke","as":"auto"},
    {"file_path":sys.argv[2],"caption":"","as":"auto"}]}))' "$ALBUM_ITEM1" "$ALBUM_SRT")"
  echo "-- 9j-1) POST /v1/albums (2 öğe, target=me):"
  ALBUM_RESP="$(api POST /v1/albums "$ALBUM_BODY")"
  printf '%s' "$ALBUM_RESP" | pretty
  ALBUM_ID="$(printf '%s' "$ALBUM_RESP" | job_id)"
  if [ -n "$ALBUM_ID" ]; then
    echo "-- bekle: GET /v1/jobs/$ALBUM_ID/wait?timeout_seconds=180"
    api GET "/v1/jobs/$ALBUM_ID/wait?timeout_seconds=180" | pretty
    echo "-- beklenti: status=done, count=2, $ALBUM_EXPECT; items[].subtitle (.srt için true) ve media_type kontrol edin"
    echo "-- 9j-2) GET /v1/jobs?kind=album&limit=5:"
    api GET "/v1/jobs?kind=album&limit=5" | pretty
  fi
else
  echo "Albüm bölümü atlandı (opt-in): bash examples/curl/curl_examples.sh --album"
  echo "  Küçük video + .srt altyazı me'ye TEK albüm job'ı olarak gönderilir; ffmpeg varsa karışık sınıf →"
  echo "  ayrı ardışık mesajlar (grouped=false, result.groups), ffmpeg yoksa iki belge → grouped=true; yeni mesajlar oluşur."
fi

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

echo
echo "### 10c) Yeni özellik hata zarfı örnekleri — salt okunur"
show_err "10j) Arama: q boş → 422 VALIDATION_ERROR:" \
  "$BASE/v1/search?q=" -H "X-API-Key: $API_KEY"
show_err "10k) Arama: forum olmayan sohbet + topic → 400 NOT_A_FORUM:" \
  "$BASE/v1/search?q=test&chat=-1004394009245&topic=5" -H "X-API-Key: $API_KEY"
show_err "10l) Arama: topic chat'siz → 422 VALIDATION_ERROR:" \
  "$BASE/v1/search?q=test&topic=5" -H "X-API-Key: $API_KEY"
show_err "10m) Precheck: olmayan dosya → 400 FILE_NOT_FOUND:" \
  -X POST "$BASE/v1/uploads/precheck" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"target":"me","file_path":"/tmp/tgapi-olmayan-dosya-zzz.bin"}'
show_err "10n) Precheck: forum olmayan me + topic → 400 NOT_A_FORUM:" \
  -X POST "$BASE/v1/uploads/precheck" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d "{\"target\":\"me\",\"topic\":5,\"file_path\":\"$PRECHECK_FILE\"}"
show_err "10o) Precheck: target yok → 422 VALIDATION_ERROR:" \
  -X POST "$BASE/v1/uploads/precheck" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d "{\"file_path\":\"$PRECHECK_FILE\",\"caption\":\"x\"}"
show_err "10p) Precheck: geçersiz hash → 422 VALIDATION_ERROR:" \
  -X POST "$BASE/v1/uploads/precheck" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d "{\"target\":\"me\",\"file_path\":\"$PRECHECK_FILE\",\"hash\":\"zz\"}"
show_err "10q) İndirme: kaynak yok → 422 VALIDATION_ERROR:" \
  -X POST "$BASE/v1/downloads" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"dest_dir":"/tmp/tgapi_dl_ornek"}'
show_err "10r) İndirme: geçersiz link → 400 LINK_INVALID:" \
  -X POST "$BASE/v1/downloads" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"message_link":"https://example.com/x","dest_dir":"/tmp/tgapi_dl_ornek"}'
show_err "10s) İndirme: izin dışı dest_dir → 403 PATH_NOT_ALLOWED / 400 DEST_INVALID:" \
  -X POST "$BASE/v1/downloads" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"chat":"me","message_id":444,"dest_dir":"/etc/tgapi_dl_ornek"}'
show_err "10t) İletme: kaynak yok → 422 VALIDATION_ERROR:" \
  -X POST "$BASE/v1/forward" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"target":"me"}'
show_err "10u) İletme: geçersiz link → 400 LINK_INVALID:" \
  -X POST "$BASE/v1/forward" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"message_link":"https://example.com/x","target":"me"}'
show_err "10v) İletme: drop_media_captions hide_author'sız → 422 VALIDATION_ERROR:" \
  -X POST "$BASE/v1/forward" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"chat":"me","message_id":480,"target":"me","drop_media_captions":true}'
show_err "10w) İletme: target yok → 422 VALIDATION_ERROR:" \
  -X POST "$BASE/v1/forward" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"chat":"me","message_id":480}'
show_err "10x) Albüm: items boş → 422 VALIDATION_ERROR (mesaj gönderilmez):" \
  -X POST "$BASE/v1/albums" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"target":"me","items":[]}'
show_err "10y) Albüm: 11 öğe → 422 VALIDATION_ERROR (max 10):" \
  -X POST "$BASE/v1/albums" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' \
  -d "$(python3 -c 'import json; print(json.dumps({"target":"me","items":[{"file_path":f"/tmp/x{i}.bin"} for i in range(11)]}))')"
show_err "10z) Albüm: target yok → 422 VALIDATION_ERROR:" \
  -X POST "$BASE/v1/albums" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"items":[{"file_path":"/tmp/x.bin"}]}'
show_err "10aa) Albüm: dry_run alanı (bilinmeyen alan) → 422 VALIDATION_ERROR:" \
  -X POST "$BASE/v1/albums" -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' -d '{"target":"me","dry_run":true,"items":[{"file_path":"/tmp/x.bin"}]}'

echo
echo "### 10b) Topic hata zarfı örnekleri — salt okunur"
show_err "10g) Forum olmayan sohbet (me) → 400 NOT_A_FORUM:" \
  "$BASE/v1/chats/me/topics" -H "X-API-Key: $API_KEY"
show_err "10h) Olmayan forum konusu → 404 TOPIC_NOT_FOUND:" \
  "$BASE/v1/chats/-1003930719892/topics/999999" -H "X-API-Key: $API_KEY"
show_err "10i) Forum olmayan sohbet + topic filtresi → 400 NOT_A_FORUM:" \
  "$BASE/v1/messages?chat=-1004394009245&topic=5" -H "X-API-Key: $API_KEY"

# ---------------------------------------------------------------------------
# GERÇEK GÖNDERİM BÖLÜMLERİ — yalnızca `--send` ile çalışır; hedef daima `me`
# (Kaydedilenler). Test mesajları küçüktür ve v0.1'de silinmez; Kaydedilenler'de
# kalabilir. Başka sohbete/kanala gönderim yapmayın.
# ---------------------------------------------------------------------------
echo
if [ "$SEND" != "1" ]; then
  echo "### 11) GERÇEK GÖNDERİM atlandı (küçük dosya → me; POST /v1/uploads, target=me)"
  echo "    Çalıştırmak için: bash examples/curl/curl_examples.sh --send"
  echo "### 12) GERÇEK GÖNDERİM atlandı (metin mesajı → me; POST /v1/messages, target=me)"
  echo "    Çalıştırmak için: bash examples/curl/curl_examples.sh --send"
  echo
  echo "Güvenli örnekler tamamlandı. Gerçek gönderim yapılmadı."
  echo "Opt-in: --download (me'deki küçük dosyayı /tmp'ye indir), --forward (me'deki mesajı me'ye forward et), --album (video + .srt me'ye tek job; ffmpeg varsa karışık sınıf → ayrı ardışık mesajlar, grouped=false; ffmpeg yoksa iki belge → grouped=true), --sse (dry-run job + curl -N), --webhook (test + tetikleme; alıcı gerekir)."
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
