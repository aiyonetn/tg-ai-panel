# TG AI Panel — Ürün Sözleşmesi v0.1.0

Bu dosya, ürünün **tek doğruluk kaynağıdır** (root tarafından yazıldı; ajanlar değiştirmez).
Çelişki durumunda bu sözleşme ve `TEAM` talimatları geçerlidir.

## 1. Ürün cümlesi

Telegram kullanıcı hesabı için **yüksek hızlı dosya yükleme + mesaj/sohbet yönetimi** sunan,
**AI ajanlarının** REST/JSON + OpenAPI + (opsiyonel) MCP ile kolayca kullanabileceği yerel bir API.
Çekirdek fark: `cryptg` + 512 KiB parçalar + tek bağlantıda paralel parça (ölçülen en iyi yöntem),
async job modeli, idempotency, adil hata zarfı, dry-run ve doğrulama.

- Dizin: `~/tg-ai-panel/telegram-api`
- Python: `telegram-api/.venv/bin/python` (3.10; fastapi 0.162, uvicorn 0.54, telethon 1.46, cryptg 0.5.2, httpx, pytest kurulu)
- Çalıştırma: `bash run.sh` → `127.0.0.1:8099` (varsayılan), `.env`'den yapılandırma
- Varsayılan hesap: `test` (test hesabı, DC4, non-premium). `a` hesabı config'de tanımlı ama testlerde KULLANILMAZ.

## 2. Dosya sahipliği (write scope)

| Alan | Sahip | Not |
|---|---|---|
| `CONTRACT.md`, `.env`, `config/accounts.json` | root | ajanlar düzenlemez |
| `tgapi/**`, `requirements.txt`, `run.sh`, `scripts/smoke_test.py` | **api-backend** | çekirdek uygulama |
| `README.md`, `docs/**`, `examples/**`, `llms.txt`, `mcp_server.py`, `tgapi_client.py`, `.env.example`, `config/accounts.example.json` | **api-docs** | doküman + AI istemcisi + MCP |
| `tests/**` | **api-qa** | testler + `tests/QA-RAPORU.md` |
| `rapor/**` | **rapor-html** | HTML rapor (API'den bağımsız) |
| `data/**` | runtime | API çalışırken DB/log/PID; kalıcı sayılmaz |

Çakışma olursa root müdahale eder. Başka ajanın dosyasını düzenleme; hata bulursan `tests/QA-RAPORU.md`
veya root'a mesajla bildir.

## 3. Yapılandırma (env / `.env`, sırayla: gerçek env > `.env`)

| Değişken | Varsayılan | Anlam |
|---|---|---|
| `TGAPI_API_KEY` | yok (zorunlu; yoksa `data/api_key` dosyası; yoksa üret) | API anahtarı |
| `TGAPI_HOST` / `TGAPI_PORT` | `127.0.0.1` / `8099` | dinleme |
| `TGAPI_DATA_DIR` | `telegram-api/data` | SQLite, log, PID |
| `TGAPI_ACCOUNTS_FILE` | `config/accounts.json` | hesap tanımları |
| `TGAPI_ENV_FILE` | `~/telegram-user/.env` | `TG_API_ID`/`TG_API_HASH` kaynağı |
| `TGAPI_ALLOWED_ROOTS` | `~` | `:` ile ayrılmış izinli kök dizinler |
| `TGAPI_DEFAULT_CONCURRENCY` | `8` | varsayılan paralel parça (1..32) |
| `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT` | `1` | hesap başına eşzamanlı iş |
| `TGAPI_MAX_FLOOD_WAIT_S` | `120` | bu süreden uzun flood'da iş `retryable=true` hata ile biter |

`config/accounts.json` örneği (mevcut):
```json
{"default_account":"test","accounts":{
  "test":{"label":"Test hesabı (Kaydedilenler)","session":"/home/kullanici/telegram-sessions/test-hesabi"},
  "a":{"label":"A hesabı (ana hesap)","session":"/home/kullanici/telegram-sessions/ana-hesap"}}}
```
- `session`: Telethon SQLite session yolu (`.session` uzantısız veya uzantılı).
- Hesap başına `api_id`/`api_hash` alanı opsiyonel; yoksa `TGAPI_ENV_FILE`'den `TG_API_ID`/`TG_API_HASH`.
- Session dosyası süreç tarafından yazılabilir olmalı (SQLite). Aynı session'ı başka süreç kullanmamalı.

## 4. API sözleşmesi

Base: `http://127.0.0.1:8099`. Tüm `/v1/*` (health hariç) `X-API-Key: <key>` veya
`Authorization: Bearer <key>` ister. `/v1/health`, `/docs`, `/redoc`, `/openapi.json` anahtarsız.

### 4.1 Zarf ve hatalar

Başarılı: HTTP 200/201/202, gövde:
```json
{"ok": true, "data": <...>, "request_id": "req_ab12cd34"}
```
Hata: uygun 4xx/5xx, gövde:
```json
{"ok": false, "error": {"code": "FILE_NOT_FOUND", "message": "human readable", "retryable": false, "details": {}}, "request_id": "req_ab12cd34"}
```
- `request_id`: `X-Request-ID` başlığından (güvenli karakterler) ya da `req_<8 hex>`; yanıt başlığında da döner.
- Hata kodları (en az): `UNAUTHORIZED` (401), `FORBIDDEN` (403), `NOT_FOUND` (404), `VALIDATION_ERROR` (422),
  `PATH_NOT_ALLOWED` (400/403), `FILE_NOT_FOUND` (400), `ACCOUNT_UNKNOWN` (404), `ACCOUNT_NOT_AUTHORIZED` (409/401),
  `FILE_TOO_LARGE` (400), `IDEMPOTENCY_CONFLICT` (409), `JOB_NOT_CANCELABLE` (409), `JOB_NOT_RETRYABLE` (409),
  `TARGET_INVALID` (400), `VIDEO_METADATA_FAILED` (400), `FLOOD_WAIT` (429, retryable=true), `UPLOAD_FAILED` (502, retryable=true),
  `INTERNAL` (500, retryable=true), `SERVER_RESTARTED` (job error, retryable=true).
- `request_id` her yanıtta olsun; FastAPI varsayılan `{"detail": ...}` gövdesi kullanılmasın (exception handler).

### 4.2 Sağlık ve hesap

- `GET /v1/health` → `data`: `{status:"ok", version:"0.1.0", time:"ISO", uptime_s, aes_backend:"cryptg"|"libssl"|"pyaes", cryptg:bool, default_account, accounts:[id...], jobs:{queued,running,done,failed,canceled}}`.
- `GET /v1/accounts` → `data`: `{items:[{id,label,default,session}]}` (session yolu yerel; sır değil).
- `GET /v1/accounts/{account}` → bağlan, `get_me`; `data`: `{id,label,user_id,first_name,username,premium,dc_id,server,max_parts,max_file_bytes}` (`max_parts` 4000/8000; `max_file_bytes = max_parts*512*1024`). Telefon numarası dönmez.
- Geçersiz hesap: `ACCOUNT_UNKNOWN`; oturum yetkisiz: `ACCOUNT_NOT_AUTHORIZED`.

### 4.3 Job modeli

```json
{
  "id": "job_1a2b3c4d5e6f",
  "kind": "upload",                 // "upload" | "send_message"
  "account": "test",
  "status": "queued",               // queued | running | uploading | sending | done | failed | canceled
  "created_at": "2026-12-16T01:00:00Z",
  "started_at": null,
  "finished_at": null,
  "idempotency_key": "abc123",
  "request": { "...güvenli istek özeti..." },
  "progress": {
    "bytes_done": 0, "bytes_total": 67108864, "percent": 0.0,
    "speed_mb_s": 0.0, "parts_done": 0, "parts_total": 128,
    "in_flight": 8, "elapsed_s": 0.0, "flood_waits": 0, "retries": 0
  },
  "result": null,
  "error": null
}
```
- `progress` upload dışı işlerde de bulunur (0 değerlerle veya `null` alanlarla); upload sırasında en az 500 ms'de bir güncellenir.
- `error` terminal `failed`/`canceled` durumda `{code,message,retryable}`; `result` terminal `done` durumda aşağıdaki gibi.
- Yükleme sonucu (`done`, upload, `dry_run=false`):
```json
{"message_id": 444, "chat_id": -100..., "topic": 513,
 "document": {"id": 123, "size": 67108864, "mime_type": "video/x-matroska", "name": "bolum.mkv",
              "has_video_attribute": true, "has_thumbnail": true},
 "local_size": 67108864,
 "verification": {"size_ok": true, "remote_size": 67108864, "topic_ok": true, "reply_to": {"reply_to_msg_id": 513, "reply_to_top_id": 513}},
 "upload_seconds": 3.4, "send_seconds": 0.2, "total_seconds": 3.6, "avg_mb_s": 18.5,
 "flood_waits": 0, "retries": 0}
```
`topic` verilmediyse `topic:null`, `topic_ok:null`. `topic_ok`: `reply_to_top_id == topic` veya `reply_to_msg_id == topic` ise true; alanlar yoksa `null`; uyuşmuyorsa false (iş yine `done`; uyarı `verification.topic_warning` eklenebilir).
- Dry-run sonucu: `{"dry_run": true, "file_id": ..., "parts": 128, "bytes": 67108864, "upload_seconds":..., "avg_mb_s":..., "flood_waits":..., "retries":...}` — mesaj gönderilmez.
- `send_message` sonucu: `{"message_id": 445, "chat_id": ..., "topic": null, "date": "ISO", "reply_to": {...}|null}`.

### 4.4 Uçlar

| Metot | Yol | Açıklama |
|---|---|---|
| GET | `/v1/health` | anahtarsız sağlık |
| GET | `/v1/accounts` | hesap listesi |
| GET | `/v1/accounts/{account}` | hesap profili (bağlanır) |
| POST | `/v1/uploads` | upload job'ı oluştur (aşağıdaki gövde) |
| POST | `/v1/messages` | metin mesajı job'ı oluştur |
| GET | `/v1/jobs` | filtre: `account`, `status`, `kind`, `limit` (1..100, vars. 20), `offset`; `data:{items,count}` |
| GET | `/v1/jobs/{job_id}` | job durumu |
| GET | `/v1/jobs/{job_id}/wait?timeout_seconds=60` | job terminal olana kadar bekle (0..600, vars. 60); `data:{job, timed_out}`; süre dolarsa `timed_out:true`, HTTP 200 |
| POST | `/v1/jobs/{job_id}/cancel` | queued → anında canceled; çalışan → parça bitince durur, mesaj gönderilmez; terminalse `JOB_NOT_CANCELABLE` |
| POST | `/v1/jobs/{job_id}/retry` | failed/canceled için yeni job (aynı istek); aksi `JOB_NOT_RETRYABLE`; `data` = yeni job |
| GET | `/v1/chats?account=&limit=30&query=` | diyalog listesi: `{items:[{id,title,type,username,unread,last_message_date}], count}` |
| GET | `/v1/chats/{chat}?account=` | sohbet çözümle: `{id,title,type,username,is_forum?}` |
| GET | `/v1/messages?account=&chat=&limit=20&offset_id=` | mesaj listesi (salt okunur); her öğe: `{id,date,sender_id,text,reply_to,media:{type,document:{id,size,name,mime}|null,has_photo}}` |
| POST | `/v1/messages` | `{account?, target, text, topic?, parse_mode?:"html"|"md"|null, silent?:false, idempotency_key?}` → 202 job |

**`POST /v1/uploads` gövdesi** (JSON):
```json
{
  "account": "test",                 // opsiyonel; varsayılan hesap
  "file_path": "/abs/yol/bolum.mkv", // zorunlu; mutlak; izinli kök altında
  "target": "-1001234567890",        // dry_run=true değilse zorunlu; ID, @kullanıcıadı veya "me"
  "topic": 513,                      // opsiyonel int (forum konusu; target ile birlikte)
  "caption": "başlık",               // opsiyonel string (varsayılan "")
  "parse_mode": null,                // "html" | "md" | null
  "as": "auto",                      // "auto" | "video" | "document"
  "supports_streaming": true,
  "thumbnail": "auto",               // "auto" | "none" | "/abs/kapak.jpg"
  "concurrency": 8,                  // 1..32; yoksa TGAPI_DEFAULT_CONCURRENCY
  "part_size_kb": 512,               // 128 | 256 | 512
  "dry_run": false,
  "idempotency_key": "abc123"        // opsiyonel 1..128 karakter
}
```
- `as="auto"`: video uzantısı (`.mp4 .mkv .mov .webm .m4v .avi`) ve `ffprobe` başarılıysa video attribute + kapak; değilse doküman.
- `as="video"`: `ffprobe` zorunlu; başarısızsa `VIDEO_METADATA_FAILED`. `as="document"`: video attribute yok, `force_document=True`.
- `thumbnail="auto"` → video için 1. sn'den 320px JPG (`ffmpeg`), başarısızsa kapaksız devam. `"none"` → kapak yok. Yol → izinli kök altında olmalı.
- `topic` verilirse `target` zorunlu; `reply_to=topic` kullanılır. `dry_run=true` + `topic` yok sayılır.
- `file_path` doğrulama: `Path.resolve()` ile izinli köklerden birinin altında değilse `PATH_NOT_ALLOWED`; yoksa `FILE_NOT_FOUND`; dizin/boş dosya → `VALIDATION_ERROR`.
- Boyut: `part_count = ceil(size / (part_size_kb*1024))`; `part_count > max_parts` → `FILE_TOO_LARGE` (mesajda hesap tipi, max bayt, part sayısı).
- `idempotency_key`: kapsam `(account, kind, key)`; aynı anahtar + aynı istek özeti → mevcut job 200 ile döner (`data` job; `existing` alanı job'da yok; yanıt başlığı `X-Idempotent-Replay: true` yeterli); farklı istek özeti → 409 `IDEMPOTENCY_CONFLICT`. `request_hash`: normalize edilmiş gövdenin sha256'sı (varsayılanlar doldurulduktan sonra).
- `POST /v1/uploads` yanıtı: yeni job ise **202**, `data` = job. `wait` için ayrı uç kullanılır.

### 4.5 Durum makinesi ve işçi

- `queued` → `running` (worker aldı) → upload: `uploading` → (dry_run değilse) `sending` → `done`; hata: `failed`; cancel: `canceled`.
- `send_message`: `queued` → `running` → `done`/`failed`.
- Hesap başına eşzamanlı iş sayısı `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT` (vars. 1); fazlası `queued` bekler.
- Job'lar SQLite'ta (`data/tgapi.sqlite3`, tablo `jobs`) kalıcı; süreç yeniden başlarsa `running/uploading/sending` job'lar `failed` + `SERVER_RESTARTED` (retryable=true) yapılır; `queued` job'lar yeniden planlanır.
- İptal: worker parça döngüsünde cancel bayrağını kontrol eder; uçuştaki parçalar tamamlanır, yeni parça başlatılmaz; mesaj gönderilmez; `status=canceled`, `error={code:"CANCELED",...}`.
- `retry`: kaynak job'ın `request`'ini kullanır; yeni job `kind`/`account`/`request` aynı; `idempotency_key` gövdede verilmediyse `retry:<kaynak_job_id>`; yeni job döner.
- Tek süreç (uvicorn 1 worker). Aynı hesap için tek `TelegramClient` (lazy connect; asyncio.Lock ile); tüm yazma işlemleri o istemciden.
- `cancel` işlemi için: `POST /v1/jobs/{id}/cancel`; queued ise hemen; çalışıyorsa bayrak; yanıt `data` = güncel job.

## 5. Upload motoru gereksinimleri (api-backend)

- Telethon 1.46; `asyncio`; **tek TCP bağlantısı**; aynı istemcide `SaveBigFilePartRequest`/`SaveFilePartRequest` paralel (semaphore = concurrency). Ölçüm: tek bağlantı 8–16 parça en iyi; çok bağlantı yok.
- 512 KiB varsayılan (izin 128/256/512); >10 MiB `saveBigFilePart`, ≤10 MiB `saveFilePart` + MD5; `InputFileBig`/`InputFile`; `file_id = telethon.helpers.generate_random_long()`.
- `cryptg` varsa hızlı; yoksa uyarı logu (hata değil). `aes_backend()` health'te.
- Parça okuma: `os.pread` + executor; ilerleme: bytes_done, speed (son 2 sn penceresi veya ortalama), parts_done, in_flight, elapsed, flood_waits, retries.
- Hatalar: `FloodWaitError`/`FloodPremiumWaitError` → `seconds <= TGAPI_MAX_FLOOD_WAIT_S` ise bekle+retry (deneme sayısı 6; aynı parça); daha uzunsa `FLOOD_WAIT` (retryable=true) ile işi bitir. `FLOOD_PREMIUM_WAIT` ayrıca `flood_waits` sayacına yazılır. Bağlantı hataları: 2,4,8... sn backoff, 6 deneme. `saveFilePart` False → tekrar.
- Tamamlanınca: `InputFileBig(file_id, part_count, name)` / `InputFile(...)`; `await client.send_file(entity, input_file, caption=..., reply_to=topic?, attributes=..., thumb=..., supports_streaming=..., force_document=..., parse_mode=...)`; dönüş `msg`; doğrulama: `msg.document.size == local_size`; topic alanları; `result` yukarıdaki gibi.
- Motor FastAPI'den bağımsız (`upload_engine.py`): `parallel_upload(client, path, *, concurrency, part_size_kb, dry_run, cancel_event, progress_cb, ...)` + `send_uploaded(client, entity, input_file, ...)`; fake client ile test edilebilir.
- Mesaj gönderme: `send_message` job'ı → `client.send_message(entity, text, reply_to=topic?, parse_mode=..., silent=...)`; sonuç: message_id, chat_id, date, topic, reply_to.
- Sohbet/mesaj okuma: `get_dialogs`, `get_entity`, `get_messages`; güvenli alan dönüşümü; hata durumunda `TARGET_INVALID`/`NOT_FOUND`.
- **Silme yok:** v0.1'de hiçbir silme ucu/metodu yok; `delete_messages` çağrısı yapılmaz. Testlerde de silme yasak.

## 6. AI kullanımı (api-docs)

- `README.md`: ürün tanıtımı, kurulum/çalıştırma, hızlı başlangıç, mimari, güvenlik, API özeti, örnekler, yol haritası, sınırlar (silme yok, yerel dosya yolu, tek süreç), sık sorunlar.
- `docs/openapi.json`: sunucudan `GET /openapi.json` ile alınmış güncel şema (sunucu ayaktayken).
- `docs/AI_KULLANIM.md` + `llms.txt`: AI ajanları için kısa, net kullanım rehberi: auth, iş akışı (POST /v1/uploads → job → wait → sonuç), idempotency, hata kodları, örnek curl/Python, "asla silme yok", "büyük dosyada dry_run ile hız ölç", "aynı hesapta tek iş".
- `tgapi_client.py`: stdlib `urllib` (veya httpx) tabanlı, bağımlılıksız/az bağımlımlı Python istemcisi + CLI: `health`, `accounts`, `upload --path ... --target ... --topic ... --wait`, `send --target ... --text ...`, `job`, `wait`, `chats`, `messages`, `--json`.
- `examples/`: curl ve Python örnekleri (dry-run, gerçek gönderim, job bekleme, mesaj listeleme, idempotency).
- `mcp_server.py`: stdlib ile MCP stdio sunucusu (JSON-RPC 2.0): `initialize`, `notifications/initialized`, `tools/list`, `tools/call`, `ping`; araçlar: `tg_health`, `tg_list_accounts`, `tg_upload_file`, `tg_send_message`, `tg_get_job`, `tg_wait_job`, `tg_list_chats`, `tg_get_messages`; `TGAPI_URL`/`TGAPI_API_KEY` env; yanıtlar MCP `content:[{type:"text",text:...}]`; hatalar `isError:true`. Basit bir stdio istemci testi `examples/mcp_test.py` veya docs'ta komut.
- `.env.example`, `config/accounts.example.json` (gerçek `.env`/`accounts.json`'a dokunma).

## 7. Test kuralları (api-qa + tüm ajanlar)

- **Yalnızca `test` hesabı** (`test`) kullanılır; `a` hesabı ile hiçbir işlem yapılmaz.
- **Gerçek gönderim sadece `me` (Kaydedilenler)** hedefine yapılır; başka sohbete/kanala mesaj gönderilmez.
- **Hiçbir silme işlemi yapılmaz** (API'de yok; testlerde de yok). Test mesajları Kaydedilenler'de kalabilir; küçük tutulur (<= 2 MiB).
- Büyük dosya testleri `dry_run=true` ile; test dosyaları `/tmp` altında üretilir (izinli kök), test sonrası `rm` ile silinir.
- Aynı anda tek API süreci `test` session'ını kullanır; QA yeni sunucu başlatmaz; backend'in bıraktığı `http://127.0.0.1:8099` sunucusunu kullanır. Sunucu ayakta değilse `/v1/health`'i bekler; olmuyorsa yalnızca unit testleri çalıştırıp raporlar.
- API anahtarı `telegram-api/.env` içindeki `TGAPI_API_KEY`; testler `TGAPI_TEST_URL` (vars. `http://127.0.0.1:8099`) ve `TGAPI_API_KEY` env'lerini kullanır (`.env`'i okuyabilir).
- Testler: (a) health/auth (401), (b) accounts, (c) `POST /v1/uploads` dry_run (64–128 MiB, c=8; sonuç hız > 5 MB/s beklenir), (d) gerçek küçük dosya (`me`, ~1 KB, caption `TGAPI smoke test <token>`), (e) video attr + kapak (küçük mp4), (f) `send_message` (`me`, `TGAPI smoke test <token>`), (g) job wait/status/list, (h) idempotency (aynı anahtar → aynı job; farklı gövde → 409), (i) path traversal / izin dışı dosya / olmayan dosya / hesap yok / yetkisiz, (j) cancel (kuyrukta/çalışırken), (k) retry, (l) mesaj/chat listeleme, (m) MCP tools/list + tools/call smoke.
- QA `tests/QA-RAPORU.md`: geçen/kalan, bulgular (önem derecesi + yeniden üretim), öneriler; root'a mesaj.

## 8. Kabul kriterleri (v0.1)

1. `bash run.sh` ile API ayağa kalkar; `/v1/health` 200; `/docs` açılır; `openapi.json` geçerli.
2. Auth'suz `/v1/*` (health hariç) 401; yanlış anahtar 401; doğru anahtar ile 200/202.
3. Dry-run upload 64–128 MiB: iş `done`, `avg_mb_s` makul (>= 5 MB/s; bu ortamda ~15–20 MB/s beklenir), progress alanları dolu; mesaj gönderilmez.
4. Gerçek küçük dosya `me`'ye gider; `result.message_id`, `verification.size_ok=true`; mesaj Kaydedilenler'de görülür.
5. `send_message` `me`'ye gider; `message_id` döner; listelemeyle doğrulanır.
6. Idempotency, cancel, retry, path güvenliği, hata zarfı testleri geçer.
7. README/AI_KULLANIM/llms.txt/openapi/örnekler tutarlı; AI istemcisi ve MCP stdio çalışır.
8. HTML rapor self-contained, responsive, yazdırılabilir; Türkçe; kişisel veri (telefon/hesap id) içermez; test sonuçları ve öneriler doğru.
