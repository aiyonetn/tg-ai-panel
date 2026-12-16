# AI Kullanım Rehberi — TG AI Panel v0.1.0

Bu rehber, **AI ajanları ve otomasyonlar** için TG AI Panel'yi güvenli ve
doğru kullanmanın kısa yol haritasıdır. İnsanlar için genel dokümantasyon:
[README.md](../README.md). Makine okunur şema: [openapi.json](openapi.json).
Kısa özet: [llms.txt](../llms.txt).

> **Tek cümle:** Yerel Telegram kullanıcı hesabınız için yüksek hızlı dosya
> yükleme + mesaj/sohbet API'si; async job'lar, idempotency, dry-run hız testi
> ve MCP araçları. **v0.1'de silme yoktur.**

---

## 1. Temel bilgiler

| Konu | Değer |
|---|---|
| Taban URL | `http://127.0.0.1:8099` (ortam: `TGAPI_URL`) |
| Kimlik doğrulama | `X-API-Key: <TGAPI_API_KEY>` **veya** `Authorization: Bearer <TGAPI_API_KEY>` |
| Anahtarsız uçlar | `GET /v1/health`, `/docs`, `/redoc`, `/openapi.json` |
| İçerik türü | İstek gövdeleri `Content-Type: application/json` |
| Anahtar kaynağı | `telegram-api/.env` içindeki `TGAPI_API_KEY` (asla loga/yazışmaya yazma) |
| Varsayılan hesap | `test` (test hesabı, DC4, non-premium) |
| Şema | `GET /openapi.json` veya [docs/openapi.json](openapi.json) |
| İstemciler | `tgapi_client.py` (CLI/Python), `mcp_server.py` (MCP stdio) |
| Örnekler | [examples/curl_examples.sh](../examples/curl_examples.sh), [examples/python_client_demo.py](../examples/python_client_demo.py), [examples/mcp_test.py](../examples/mcp_test.py) |

### Yanıt zarfı

Başarılı (HTTP 200/201/202):

```json
{"ok": true, "data": { }, "request_id": "req_ab12cd34"}
```

Hata (HTTP 4xx/5xx):

```json
{"ok": false,
 "error": {"code": "FILE_NOT_FOUND", "message": "İnsan okur açıklama",
           "retryable": false, "details": {}},
 "request_id": "req_ab12cd34"}
```

Her yanıtta `request_id` vardır (yanıt başlığında `X-Request-ID` olarak da
döner). Hata ayıklarken bu değeri sunucu loglarında arayın. HTTP durum kodu
tek başına yeterli değildir; **`ok` ve `error.code` alanlarını kontrol edin**.

---

## 2. Altın kurallar (ihlal etmeyin)

1. **Silme yoktur.** v0.1'de silme ucu/metodu yoktur; `delete_messages` veya
   benzeri bir çağrı denemeyin. Test mesajları Kaydedilenler'de kalabilir.
2. **Testte yalnızca `test` hesabı** (`"account": "test"` veya varsayılan)
   kullanılır. `a` hesabı ana hesaptır; test/otomasyon için kullanmayın.
3. **Gerçek gönderim yalnızca `me` (Kaydedilenler) hedefine** yapılır; kullanıcı
   açıkça başka bir sohbet/kanal belirtmedikçe `target` daima `"me"` olmalıdır.
   Rastgele sohbet ID'si/`@kullanıcıadı` denemeyin.
4. **Büyük dosyada önce `dry_run=true`** ile hız ölçün (mesaj gönderilmez),
   sonra gerçek gönderime geçin. `dry_run=true` iken `target` gerekmez.
5. **Boyut sınırı:** non-premium hesap **2 GiB** (2.097.152.000 bayt, 4000
   parça), premium **4 GiB** (8000 parça). `GET /v1/accounts/test` yanıtındaki
   `max_file_bytes` / `max_parts` değerleri belirleyicidir. Sınırı aşarsanız
   dosyayı bölün; sınırı zorlamayın.
6. **Aynı hesapta aynı anda tek iş çalışır** (`TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT=1`).
   İkinci ve sonraki işler kuyrukta `queued` bekler; aynı anda çok sayıda
   yükleme başlatmayın, işleri sırayla veya `wait` ile yürütün.
7. **Dosya yolu yereldir ve izinli kök altında olmalıdır** (`TGAPI_ALLOWED_ROOTS`,
   bu kurulumda `~` ve `/tmp`). Mutlak yol verin; `/etc`, `/proc` gibi yollar
   `PATH_NOT_ALLOWED` döner.
8. **API anahtarını sızdırmayın:** `.env`'den okuyun; komut çıktısına, loga,
   sohbet geçmişine yazmayın.
9. **Yalnızca `retryable=true` hatalarda** tekrar deneyin; aynı mantıksal işlem
   için **aynı `idempotency_key`**'i kullanın (bkz. §4). `retryable=false`
   hatalarda isteği düzeltmeden tekrar denemek sonucu değiştirmez.
10. **İşin kendi hatası ≠ API hatası:** HTTP çağrısı başarılı olsa bile job
    `failed`/`canceled` olabilir. Her zaman job'ın `status` ve `error` alanına
    bakın.

---

## 3. Önerilen akış (adım adım)

```
(1) health/accounts  →  (2) dosya hazırlık + dry_run hız testi  →  (3) POST /v1/uploads
        →  (4) GET /v1/jobs/{id}/wait  →  (5) sonuç + doğrulama (GET /v1/messages?chat=me)
```

### 1) Sunucu ve hesap durumunu doğrula

```bash
# anahtarsız
curl -s http://127.0.0.1:8099/v1/health | jq .
# anahtarlı: tanımlı hesaplar
curl -s -H "X-API-Key: $TGAPI_API_KEY" http://127.0.0.1:8099/v1/accounts | jq .
# test hesabının sınırları (Telegram'a bağlanır)
curl -s -H "X-API-Key: $TGAPI_API_KEY" http://127.0.0.1:8099/v1/accounts/test | jq .
```

Beklenen: `data.status == "ok"`, `data.aes_backend == "cryptg"` (hızlı yol),
`data.default_account == "test"`. `/v1/accounts/test` yanıtında `max_parts`
(4000/8000), `max_file_bytes`, `premium` alanlarını not edin.

MCP: `tg_health` → `tg_list_accounts` (isteğe bağlı `{"account": "test"}`).

### 2) Dosya hazırlığı ve `dry_run` hız testi

- Dosyanın **mutlak** yolunu alın (örn. `/tmp/bolum.mkv`), boyutunu `stat` ile
  öğrenin: `part_count = ceil(size / (part_size_kb * 1024))`. Varsayılan
  `part_size_kb=512`; 128/256/512 desteklenir.
- `size > max_file_bytes` ise **göndermeyin**; kullanıcıya bildirin.
- Büyük dosyalarda (ör. > 8 MiB veya video) önce hızı ölçün:

```bash
# 64 MiB /tmp dosyasıyla dry-run: mesaj GÖNDERİLMEZ, yalnızca yükleme hızı ölçülür
curl -s -X POST http://127.0.0.1:8099/v1/uploads \
  -H "X-API-Key: $TGAPI_API_KEY" -H 'Content-Type: application/json' \
  -d '{"file_path":"/tmp/tgapi_hiz_testi.bin","dry_run":true,"concurrency":8,"part_size_kb":512}'
# → {"ok":true,"data":{"id":"job_...","status":"queued",...}}

curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/jobs/job_.../wait?timeout_seconds=180" | jq .
```

`result` beklenen: `{"dry_run": true, "file_id": ..., "parts": 128, "bytes": 67108864,
"upload_seconds": ..., "avg_mb_s": ...}`. Bu ortamda ölçülen hız ~10–50 MB/s aralığındadır (dosya boyutuna ve eşzamanlı
yüke göre; 32 MiB'de ~11–46 MB/s görüldü); kabul eşiği `avg_mb_s >= 5`'tir. `avg_mb_s < 5` ise
ağ/flood/CPU yükünü kontrol edin (`flood_waits`, `retries`).
`concurrency` 8–16 arası en iyisidir; 32'ye kadar izin verilir.

MCP: `tg_upload_file {"file_path": "/tmp/...", "dry_run": true, "wait_seconds": 180}`.

### 3) Gerçek yükleme job'ı oluştur

```bash
curl -s -X POST http://127.0.0.1:8099/v1/uploads \
  -H "X-API-Key: $TGAPI_API_KEY" -H 'Content-Type: application/json' \
  -d '{
    "account": "test",
    "file_path": "/tmp/kucuk_dosya.txt",
    "target": "me",
    "caption": "TGAPI test <token>",
    "as": "auto",
    "concurrency": 8,
    "part_size_kb": 512,
    "idempotency_key": "yukleme-2026-12-16-kucuk-001"
  }'
```

Yanıt **202** ve `data` = job (`status: "queued"` veya `"running"`). `target`
`dry_run=false` iken zorunludur; `topic` yalnızca forum hedeflerinde `target`
ile birlikte verilir. `as`: `auto` (varsayılan; video uzantısı + `ffprobe`
başarılıysa video + kapak, değilse doküman), `video` (zorunlu ffprobe),
`document`. `thumbnail`: `auto` (varsayılan), `none` veya izinli kök altında JPG.

MCP: `tg_upload_file {"file_path": "/tmp/kucuk_dosya.txt", "target": "me",
"caption": "TGAPI test", "idempotency_key": "...", "wait_seconds": 180}`.

### 4) Job'ı bekle

```bash
# terminal (done/failed/canceled) olana kadar en fazla 180 sn bekle
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/jobs/job_.../wait?timeout_seconds=180" | jq .
# → data: {"job": {...}, "timed_out": false}
```

- `timed_out: true` **hata değildir**; süre dolmuştur, job hâlâ çalışıyor
  olabilir. `GET /v1/jobs/{id}` ile durumu okuyun ve gerekirse tekrar bekleyin
  (veya `tgapi_client.py wait <id> --timeout 60`).
- `POST /v1/jobs/{id}/cancel`: `queued` ise anında `canceled`; çalışıyorsa
  parça bitince durur, mesaj gönderilmez.
- `POST /v1/jobs/{id}/retry`: yalnızca `failed`/`canceled` için yeni job
  oluşturur (aynı istek; `idempotency_key` verilmezse `retry:<kaynak_id>`).

MCP: `tg_wait_job {"job_id": "job_...", "timeout_seconds": 180}` veya
`tg_get_job {"job_id": "job_..."}`.

### 5) Sonucu doğrula

Başarılı upload (`status == "done"`, `dry_run=false`) `result` örneği:

```json
{"message_id": 444, "chat_id": -100..., "topic": null,
 "document": {"id": 123, "size": 1048576, "mime_type": "text/plain", "name": "kucuk_dosya.txt",
              "has_video_attribute": false, "has_thumbnail": false},
 "local_size": 1048576,
 "verification": {"size_ok": true, "remote_size": 1048576, "topic_ok": null, "reply_to": null},
 "upload_seconds": 0.2, "send_seconds": 0.1, "total_seconds": 0.3, "avg_mb_s": 5.1,
 "flood_waits": 0, "retries": 0}
```

Kontrol listesi:
- `status == "done"`, `result.message_id` dolu, `verification.size_ok == true`
  (ve `local_size == document.size`).
- `topic` verildiyse `verification.topic_ok == true` olmalı; `false` ise
  `verification.topic_warning` alanına bakın (iş yine `done` olabilir).
- Mesaj gerçekten gitti mi? `GET /v1/messages?chat=me&limit=5` (MCP:
  `tg_get_messages {"chat": "me", "limit": 5}`) ile `message_id`/caption'ı
  kontrol edin. **Doğrulama için silme yapmayın.**
- `send_message` sonucu: `{"message_id": ..., "chat_id": ..., "topic": null,
  "date": "ISO", "reply_to": ...}`.

`status == "failed"` ise `error.code` + `error.retryable` + `request_id`'yi
raporlayın; `retryable=true` ise yeni deneme yapın (§7).

---

## 4. Idempotency (`idempotency_key`)

- Kapsam: `(account, kind, key)` — `kind` `upload` veya `send_message`.
- **Aynı anahtar + aynı normalize edilmiş istek gövdesi** → mevcut job döner
  (**HTTP 200**, yanıt başlığı `X-Idempotent-Replay: true`). Yeni iş
  oluşmaz; ağ hatası sonrası güvenle tekrar deneyebilirsiniz.
- **Aynı anahtar + farklı gövde** → **409 `IDEMPOTENCY_CONFLICT`**. Aynı
  anahtarı farklı içerik için kullanmayın; yeni içerik = yeni anahtar.
- Anahtar 1..128 karakterdir. Öneri: `f"{kind}-{içerik_hash}-{tarih}"` veya
  `f"yukleme-{uuid4()}"`. Geri dönüşü olmayan gönderimlerde (gerçek upload,
  `send_message`) mutlaka anahtar kullanın.
- `POST /v1/jobs/{id}/retry` yeni job üretir; gövdede `idempotency_key`
  verilmediyse `retry:<kaynak_job_id>` kullanılır.
- Aynı anahtarı **aynı** istekle tekrar denemek güvenlidir; farklı istekle
  denemek 409 üretir.

```bash
KEY="yukleme-$(date +%s)-001"
# 1. istek → 202 + job_id
curl -s -X POST http://127.0.0.1:8099/v1/uploads -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d "{\"file_path\":\"/tmp/kucuk.txt\",\"target\":\"me\",\"caption\":\"test\",\"idempotency_key\":\"$KEY\"}"
# Ağ hatası oldu → aynı gövdeyle tekrar → 200 + X-Idempotent-Replay: true + aynı job
```

MCP: `tg_upload_file` / `tg_send_message` araçlarında `idempotency_key` parametresi.

---

## 5. Job modeli ve durumlar

```
          ┌─────────┐  worker alır   ┌─────────┐  upload (dry_run değil)  ┌───────────┐
POST ───► │ queued  │ ─────────────► │ running │ ────────────────────────► │ uploading │
          └─────────┘                └─────────┘                           └───────────┘
               │                          │                                     │ parça bitti
               │ cancel (anında)          │ hata                                ▼
               ▼                          ▼                              ┌───────────┐
          ┌─────────┐                ┌────────┐  (dry_run değilse)      │ sending   │
          │ canceled│◄───────────────│ failed │◄────────────────────────└───────────┘
          └─────────┘   cancel       └────────┘                                │
               ▲         (parça bitince, mesaj yok)                            ▼
               │                                                          ┌────────┐
               └───────────────────────────────────────────────────────── │  done  │
                                                                          └────────┘
```

- `send_message`: `queued → running → done | failed` (upload/sending yok).
- Terminal durumlar: `done`, `failed`, `canceled`. Diğerleri (`queued`,
  `running`, `uploading`, `sending`) geçicidir; `wait`/`poll` ile izleyin.
- `progress` her job'da bulunur: `bytes_done`, `bytes_total`, `percent`,
  `speed_mb_s`, `parts_done`, `parts_total`, `in_flight`, `elapsed_s`,
  `flood_waits`, `retries`. Upload sırasında en az 500 ms'de bir güncellenir.
- `error` yalnızca terminal `failed`/`canceled` durumda doludur:
  `{code, message, retryable}`. `canceled` için `code: "CANCELED"`.
- `result` yalnızca `done` durumda doludur (upload / dry_run / send_message
  biçimleri §3'te).
- Sunucu yeniden başlarsa yarıda kalan `running/uploading/sending` job'lar
  `failed` + `SERVER_RESTARTED` (`retryable=true`) olur; `queued` job'lar
  yeniden planlanır. Job'lar SQLite'ta kalıcıdır (`data/tgapi.sqlite3`).

---

## 6. Hata kodları ve `retryable`

| Kod | HTTP | `retryable` | Anlam / ne yapmalı |
|---|---|---|---|
| `UNAUTHORIZED` | 401 | false | Anahtar yok/yanlış. `TGAPI_API_KEY` ve `X-API-Key` başlığını kontrol edin. |
| `FORBIDDEN` | 403 | false | Erişim reddedildi (ör. izin verilmeyen işlem). |
| `NOT_FOUND` | 404 | false | Kayıt/uç bulunamadı (job, sohbet, mesaj). ID'yi kontrol edin. |
| `VALIDATION_ERROR` | 422 | false | Alan/format hatası. `details` alanına bakın; şemayı düzeltin. |
| `PATH_NOT_ALLOWED` | 400/403 | false | `file_path`/`thumbnail` izinli köklerin dışında. Dosyayı `/tmp` veya ev dizini altına koyun; mutlak yol verin. |
| `FILE_NOT_FOUND` | 400 | false | Yol yok. Dosyanın var olduğunu ve sunucuyla aynı makinede olduğunu doğrulayın. |
| `ACCOUNT_UNKNOWN` | 404 | false | Hesap ID'si tanımlı değil. `GET /v1/accounts` ile kontrol edin. |
| `ACCOUNT_NOT_AUTHORIZED` | 409/401 | false | Session geçersiz/yetkisiz. Yapılandırma sorunu; kullanıcıya bildirin. |
| `FILE_TOO_LARGE` | 400 | false | `part_count > max_parts` (2 GiB / 4 GiB). Dosyayı bölün; `dry_run` ile sınırı aşmayın. |
| `IDEMPOTENCY_CONFLICT` | 409 | false | Aynı anahtar farklı gövdeyle kullanılmış. Yeni anahtar üretin veya isteği aynen tekrarlayın. |
| `JOB_NOT_CANCELABLE` | 409 | false | Job zaten terminal. Güncel durumu `GET /v1/jobs/{id}` ile okuyun. |
| `JOB_NOT_RETRYABLE` | 409 | false | Yalnızca `failed`/`canceled` job'lar retry edilebilir. |
| `TARGET_INVALID` | 400 | false | Hedef çözümlenemedi. `me`, sayısal ID veya `@kullanıcıadı`; testte `me`. |
| `VIDEO_METADATA_FAILED` | 400 | false | `as=video` için `ffprobe` başarısız. `as=auto`/`document` deneyin. |
| `FLOOD_WAIT` | 429 | **true** | Telegram flood beklemesi (`TGAPI_MAX_FLOOD_WAIT_S` üstü). Bir süre bekleyip tekrar deneyin; aynı `idempotency_key` ile `retry` veya yeni istek. |
| `UPLOAD_FAILED` | 502 | **true** | Yükleme/bağlantı hatası. Backoff ile tekrar deneyin (`retry` ucu). |
| `INTERNAL` | 500 | **true** | Sunucu iç hatası. `request_id` ile loglara bakın; kısa bekleme sonrası tekrar. |
| `SERVER_RESTARTED` | job error | **true** | Sunucu yeniden başlarken iş kesildi. `retry` ucu ile yeniden deneyin. |

İstemci/MCP tarafında üretilen ek kodlar (API zarfı değil, taşıma hatası):

| Kod | `retryable` | Anlam |
|---|---|---|
| `CONNECTION_ERROR` | true | Sunucuya ulaşılamıyor. `bash run.sh` ile başlatın; `TGAPI_URL`'i kontrol edin. |
| `TIMEOUT` | true | İstek zaman aşımı. Job'ı `tg_get_job`/`GET /v1/jobs/{id}` ile kontrol edin; `--wait` için daha uzun bütçe kullanın. |
| `CONFIG_ERROR` | false | `TGAPI_API_KEY` yok. Ortam değişkeni veya `.env` ayarlayın. |
| `INVALID_RESPONSE` | true | Sunucu JSON olmayan/boş yanıt döndürdü (yanlış port/URL olabilir). |
| `UNKNOWN_TOOL` / `INVALID_ARGUMENTS` | false | MCP: araç adı/argümanları hatalı; `tools/list` şemasına bakın. |

> Not: `retryable=true` olsa bile **sınırsız** denemeyin: 2, 4, 8… sn artan
> backoff, en fazla 6 deneme. `retryable=false` hatalarda önce isteği/veriyi
> düzeltin. `FLOOD_WAIT` sonrası hemen tekrar denemek flood'u uzatabilir.

---

## 7. Örnek tam akış (küçük dosya → `me`)

```bash
BASE=http://127.0.0.1:8099
KEY_HDR="X-API-Key: $TGAPI_API_KEY"
TOKEN="$(python3 -c 'import secrets;print(secrets.token_hex(4))')"
FILE="/tmp/tgapi_ai_ornek_${TOKEN}.txt"
printf 'TGAPI AI ornegi %s\n' "$TOKEN" > "$FILE"

# 1) health
curl -s "$BASE/v1/health" | jq -e '.data.status == "ok"'

# 2) gerçek küçük yükleme (idempotency anahtarıyla)
JOB_JSON="$(curl -s -X POST "$BASE/v1/uploads" \
  -H "$KEY_HDR" -H 'Content-Type: application/json' \
  -d "{\"account\":\"test\",\"file_path\":\"$FILE\",\"target\":\"me\",\"caption\":\"TGAPI AI test $TOKEN\",\"idempotency_key\":\"ai-ornek-$TOKEN\"}")"
JOB_ID="$(printf '%s' "$JOB_JSON" | jq -r '.data.id')"

# 3) bekle
curl -s -H "$KEY_HDR" "$BASE/v1/jobs/$JOB_ID/wait?timeout_seconds=120" \
  | jq -e '.data.timed_out == false'

# 4) sonucu oku ve doğrula
curl -s -H "$KEY_HDR" "$BASE/v1/jobs/$JOB_ID" \
  | jq '{status: .data.status, message_id: .data.result.message_id, size_ok: .data.result.verification.size_ok}'
curl -s -H "$KEY_HDR" "$BASE/v1/messages?chat=me&limit=5" \
  | jq --argjson mid "$(curl -s -H "$KEY_HDR" "$BASE/v1/jobs/$JOB_ID" | jq '.data.result.message_id')" \
      '.data.items | map(select(.id == $mid)) | length'   # 1 beklenir

# 5) metin mesajı (hedef me)
curl -s -X POST "$BASE/v1/messages" -H "$KEY_HDR" -H 'Content-Type: application/json' \
  -d "{\"account\":\"test\",\"target\":\"me\",\"text\":\"TGAPI AI mesaj $TOKEN\",\"idempotency_key\":\"ai-mesaj-$TOKEN\"}" | jq .
```

Dosyayı işiniz bitince `rm -f "$FILE"` ile silebilirsiniz (API'de silme yok;
yerel geçici dosya temizliği sizin sorumluluğunuzdur).

### Python (`tgapi_client.py`)

```python
import sys
sys.path.insert(0, "~/tg-ai-panel/telegram-api")
from tgapi_client import TGAPIClient, wait_for_job, ApiError

client = TGAPIClient()                      # TGAPI_URL + TGAPI_API_KEY (env/.env)
health = client.health()
assert health["status"] == "ok"

job = client.create_upload({
    "account": "test",
    "file_path": "/tmp/tgapi_ai_ornek.txt",
    "target": "me",
    "caption": "TGAPI AI test",
    "idempotency_key": "ai-ornek-001",
})
final_job, timed_out, _ = wait_for_job(client, job["id"], total_timeout=180)
if final_job["status"] == "done":
    print("message_id:", final_job["result"]["message_id"],
          "size_ok:", final_job["result"]["verification"]["size_ok"])
else:
    print("hata:", final_job["error"])      # örn. FLOOD_WAIT / UPLOAD_FAILED
```

CLI karşılığı: `python tgapi_client.py upload --path /tmp/kucuk.txt --target me
--caption "TGAPI AI test" --idempotency-key ai-ornek-001 --wait --json`.

---

## 8. MCP araçları (stdio)

`mcp_server.py` bir MCP istemcisi tarafından alt süreç olarak başlatılır
(`python3 mcp_server.py`); stdout'a yalnızca JSON-RPC yazar. Kurulum örnekleri
README'de "MCP kurulumu" bölümündedir.

| Araç | Zorunlu | Opsiyonel | Dönen `data` |
|---|---|---|---|
| `tg_health` | — | — | health verisi |
| `tg_list_accounts` | — | `account` | hesap listesi veya profil |
| `tg_upload_file` | `file_path` | `target`, `topic`, `caption`, `account`, `as`, `concurrency`, `part_size_kb`, `thumbnail`, `parse_mode`, `supports_streaming`, `dry_run`, `idempotency_key`, `wait_seconds` | job; `wait_seconds>0` ise `{job, timed_out}` |
| `tg_send_message` | `target`, `text` | `topic`, `account`, `parse_mode`, `silent`, `idempotency_key`, `wait_seconds` | job; `wait_seconds>0` ise `{job, timed_out}` |
| `tg_get_job` | `job_id` | — | job |
| `tg_wait_job` | `job_id` | `timeout_seconds` (vars. 60; 0 = anında durum) | `{job, timed_out}` |
| `tg_list_chats` | — | `account`, `limit`, `query` | `{items, count}` |
| `tg_get_messages` | `chat` | `account`, `limit`, `offset_id` | `{items, count}` |

**Yanıt biçimi:** `{"content": [{"type": "text", "text": "<JSON>"}], "isError": false}`.
`text` içindeki JSON başarıda `{"ok": true, "data": <sonuç>, "request_id": ...}`,
hatada `{"ok": false, "error": {...}, "request_id": ..., "hint": "..."}` olur.

**`isError` yorumu:** `isError: true` yalnızca API/istek/doğrulama/ağ hatasını
gösterir (ör. 401, `FILE_NOT_FOUND`, `PATH_NOT_ALLOWED`, `target` eksik).
Job'ın kendisi `failed`/`canceled` olduysa çağrı `isError: false` döner; job
verisindeki `status` ve `error` alanlarını kontrol edin. `timed_out: true` da
hata değildir; `tg_wait_job` ile tekrar bekleyin.

`wait_seconds` kullanımı: gerçek gönderimde `tg_upload_file(..., wait_seconds=180)`
çağrısı işi terminal olana kadar bekler ve `{job, timed_out}` döndürür; böylece
ayrı bir `tg_wait_job` çağrısına gerek kalmaz. Küçük dosyalarda 60–120 sn,
büyük dosyalarda 300–600 sn makul bir bütçedir; süre dolarsa `timed_out: true`
ile job'ın son durumu döner.

**Örnek `tools/call` (JSON-RPC):**

```json
{"jsonrpc":"2.0","id":7,"method":"tools/call",
 "params":{"name":"tg_upload_file",
           "arguments":{"file_path":"/tmp/kucuk.txt","target":"me",
                        "caption":"TGAPI MCP test","dry_run":false,
                        "idempotency_key":"mcp-ornek-001","wait_seconds":120}}}
```

**Hata örneği (hedef yok, dry_run=false):** `isError: true`, `text` içinde
`{"ok": false, "error": {"code": "VALIDATION_ERROR", "message": "target zorunlu
(dry_run=false iken)...", ...}, "hint": ...}`.

---

## 9. Örnek AI prompt'ları ve beklenen araç çağrıları

Sistem talimatı olarak kullanabileceğiniz kısa metin:

> Sen TG AI Panel (yerel Telegram hesabı) araçlarını kullanan bir ajansın.
> Önce `tg_health` ile sunucuyu doğrula. Testlerde yalnızca `test` hesabı ve
> `me` (Kaydedilenler) hedefi kullan; başka sohbete mesaj gönderme. Silme yok;
> silme denemesi yapma. Büyük dosyalarda önce `tg_upload_file(dry_run=true)`
> ile hızı ölç, sonra `target="me"` ve `idempotency_key` ile gerçek yüklemeyi
> başlat ve `wait_seconds` ile bekle. Sonuçta `status`, `message_id`,
> `verification.size_ok` ve `error` alanlarını kontrol et. Hata `retryable=true`
> ise backoff ile tekrar dene; `retryable=false` ise isteği düzelt veya
> kullanıcıya bildir. `PATH_NOT_ALLOWED`/`FILE_NOT_FOUND`/`FILE_TOO_LARGE`
> durumlarında dosyayı zorlamayıp açıkça raporla.

| Kullanıcı isteği | Araç çağrısı | Not |
|---|---|---|
| "API ayakta mı, hız durumu ne?" | `tg_health` | `data.status == "ok"`, `aes_backend == "cryptg"` |
| "Hesaplarım neler?" | `tg_list_accounts` (gerekirse `{"account":"test"}`) | `a` hesabını testte kullanma |
| "Şu dosyayı Kaydedilenler'e yükle: /tmp/bolum.mkv" | `tg_upload_file {"file_path":"/tmp/bolum.mkv","dry_run":true,"wait_seconds":180}` → `avg_mb_s` kontrol → `tg_upload_file {"file_path":..., "target":"me", "caption":"...", "idempotency_key":"...", "wait_seconds":600}` → gerekirse `tg_get_job` | Büyük dosyada önce dry_run; `size > max_file_bytes` ise gönderme |
| "Kaydedilenler'e 'test tamam' yaz" | `tg_send_message {"target":"me","text":"test tamam","idempotency_key":"...","wait_seconds":60}` | `result.message_id` döner |
| "Kaydedilenler'deki son mesajları göster" | `tg_get_messages {"chat":"me","limit":5}` | Salt okunur |
| "Şu iş ne durumda: job_...?" | `tg_get_job {"job_id":"job_..."}` | `status`/`progress`/`error` |
| "Şu iş bitene kadar bekle" | `tg_wait_job {"job_id":"job_...","timeout_seconds":120}` | `timed_out:true` ise tekrar çağır |
| "Hangi sohbetler var?" | `tg_list_chats {"limit":10}` | Hedef doğrulamak için; testte hedef `me` |
| "Hızı ölç: /tmp/test.bin" | `tg_upload_file {"file_path":"/tmp/test.bin","dry_run":true,"concurrency":8,"wait_seconds":180}` | Mesaj gönderilmez |
| "Başarısız yüklemeyi tekrar dene" | `tg_get_job` → `status in (failed,canceled)` ve `error.retryable` ise `tg_upload_file` aynı istekle **aynı `idempotency_key`** veya `retry` ucu (`POST /v1/jobs/{id}/retry`) | Yeni anahtar üretme; aynı işi tekrar dene |

---

## 10. Sık sorunlar ve hızlı çözümler

| Belirti | Neden / çözüm |
|---|---|
| `CONNECTION_ERROR` | Sunucu kapalı. `bash run.sh`; `curl -s http://127.0.0.1:8099/v1/health`. |
| `UNAUTHORIZED` (401) | `TGAPI_API_KEY` yok/yanlış; `.env`'den okuyun; `X-API-Key` veya `Authorization: Bearer` başlığını kontrol edin. |
| `PATH_NOT_ALLOWED` | Dosya izinli kök dışında (`TGAPI_ALLOWED_ROOTS`: örn. `~`, `/tmp`). Dosyayı `/tmp` altına kopyalayın veya kullanıcıdan izinli yol isteyin. |
| `FILE_TOO_LARGE` | 2 GiB (non-premium) / 4 GiB (premium) veya 4000/8000 parça sınırı. Dosyayı bölün; `GET /v1/accounts/test` ile `max_file_bytes`'ı okuyun. |
| `FLOOD_WAIT` (429, retryable) | Telegram yavaşlatma; bir süre bekleyin. `TGAPI_MAX_FLOOD_WAIT_S` (vars. 120 sn) altındaki flood'lar sunucu tarafından otomatik beklenir. |
| `VIDEO_METADATA_FAILED` | `as=video` + `ffprobe` başarısız. `as=auto` veya `as=document` kullanın. |
| Job `queued`'da bekliyor | Aynı hesapta başka iş çalışıyor olabilir (hesap başına 1 eşzamanlı iş). Önceki işin bitmesini bekleyin veya `cancel` edin. |
| `IDEMPOTENCY_CONFLICT` (409) | Aynı anahtar farklı gövdeyle kullanılmış. Yeni anahtar üretin. |
| `timed_out: true` | Hata değil; süre doldu. `tg_get_job` + `tg_wait_job` ile devam edin. |
| MCP yanıt vermiyor | `python3 mcp_server.py`'yi elle test edin; stdout'a log karışmamalı (loglar stderr). `.env`/`TGAPI_API_KEY` erişilebilir mi? `python examples/mcp_test.py`. |
| `aes_backend` `pyaes`/`libssl` | `cryptg` yüklenmemiş; yavaş yol. Kurulum notu README'de. |

**Yapmayın:** silme denemesi; `a` hesabını testte kullanma; `me` dışına test
mesajı gönderme; 2 GiB üstü dosyayı zorlama; aynı `idempotency_key`'i farklı
içerikle kullanma; API anahtarını paylaşma; sunucuyu 0.0.0.0'a açma.

---

## 11. Dosya bağlantıları

- [README.md](../README.md) — kurulum, API tablosu, MCP kurulumu, sorun giderme
- [llms.txt](../llms.txt) — AI için kısa özet + uç listesi
- [docs/openapi.json](openapi.json) — OpenAPI 3 şeması (sunucudan alınmıştır)
- [examples/curl_examples.sh](../examples/curl_examples.sh) — güvenli + `--send` örnekleri
- [examples/python_client_demo.py](../examples/python_client_demo.py) — Python istemci demosu
- [examples/mcp_test.py](../examples/mcp_test.py) — MCP stdio duman testi
- [tgapi_client.py](../tgapi_client.py) — Python istemcisi + CLI
- [mcp_server.py](../mcp_server.py) — MCP stdio sunucusu
- [CONTRACT.md](../CONTRACT.md) — ürün sözleşmesi (tek doğruluk kaynağı)
