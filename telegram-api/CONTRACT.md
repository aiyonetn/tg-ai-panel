# TG AI Panel — Ürün Sözleşmesi v0.1.0

Bu dosya, ürünün **tek doğruluk kaynağıdır** (root tarafından yazıldı; ajanlar değiştirmez).
Çelişki durumunda bu sözleşme ve `TEAM` talimatları geçerlidir.

## 1. Ürün cümlesi

Telegram kullanıcı hesabı için **yüksek hızlı dosya yükleme + mesaj/sohbet yönetimi** sunan,
**AI ajanlarının** REST/JSON + OpenAPI + (opsiyonel) MCP ile kolayca kullanabileceği yerel bir API.
Çekirdek fark: `cryptg` + 512 KiB parçalar + tek bağlantıda paralel parça (ölçülen en iyi yöntem),
async job modeli, idempotency, adil hata zarfı, dry-run ve doğrulama.

- Dizin: `/home/claudecodexsever/Projeler/3/telegram-api`
- Python: `telegram-api/.venv/bin/python` (3.10; fastapi 0.162, uvicorn 0.54, telethon 1.46, cryptg 0.5.2, httpx, pytest kurulu)
- Çalıştırma: `bash run.sh` → `127.0.0.1:8099` (varsayılan), `.env`'den yapılandırma
- Varsayılan hesap: `test` (test hesabı, DC4, non-premium). `a` hesabı config'de tanımlı ama testlerde KULLANILMAZ.

## 2. Dosya sahipliği (write scope)

| Alan | Sahip | Not |
|---|---|---|
| `CONTRACT.md`, `.env`, `config/accounts.json` | root | ajanlar düzenlemez |
| `tgapi/**`, `requirements.txt`, `run.sh`, `scripts/smoke_test.py` | **api-backend** | çekirdek uygulama |
| `README.md`, `docs/**`, `examples/**`, `llms.txt`, `clients/tgapi_mcp/`, `clients/tgapi_client/`, `.env.example`, `config/accounts.example.json` | **api-docs** | doküman + AI istemcisi + MCP |
| `tests/**` | **api-qa** | testler + `tests/reports/QA-RAPORU.md` |
| `rapor/**` | **rapor-html** | HTML rapor (API'den bağımsız) |
| `data/**` | runtime | API çalışırken DB/log/PID; kalıcı sayılmaz |

Çakışma olursa root müdahale eder. Başka ajanın dosyasını düzenleme; hata bulursan `tests/reports/QA-RAPORU.md`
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
  "test":{"label":"Test hesabı (jake)","session":"/home/claudecodexsever/Projeler/3/arastirma/hesap_447862617899"},
  "a":{"label":"A hesabı (ana hesap)","session":"/home/claudecodexsever/kes/kes_send_session"}}}
```
- `session`: Telethon SQLite session yolu (`.session` uzantısız veya uzantılı).
- Hesap başına `api_id`/`api_hash` alanı opsiyonel; yoksa `TGAPI_ENV_FILE`'den `TG_API_ID`/`TG_API_HASH`.
- Session dosyası süreç tarafından yazılabilir olmalı (SQLite). Aynı session'ı başka süreç kullanmamalı.
- `config/accounts.json` çalışan API ile de güncellenebilir: `POST /v1/accounts` hesap ekler (yeni session yolu verilmezse `<data_dir>/sessions/<id>`; yalnız bu kök altına yazılabilir), `POST /v1/accounts/{account}/remove` kaldırır (default hesap kaldırılamaz; `delete_session` yalnız yönetilen `.session` dosyasını siler). Güncellemeler dosya kilidi + atomik yazma (`write`+`replace`) ile yapılır; `api_hash` yanıtta dönmez.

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
- Wave 1 ek hata kodları: `ACCOUNT_EXISTS` (409), `ACCOUNT_DEFAULT` (409), `ACCOUNT_BUSY` (409; temizlik sürerken aynı id ile ekleme), `SESSION_LOCKED` (409), `SERVER_ALREADY_RUNNING` (409/başlangıç hatası), `LOGIN_FAILED` (400), `PASSWORD_REQUIRED` (400), `RATE_LIMITED` (429, retryable=true), `CHAT_NOT_FOUND` (404), `CHAT_WRITE_FORBIDDEN` (403), `MESSAGE_NOT_FOUND` (404), `MESSAGE_ID_INVALID` (400), `MESSAGE_ACTION_FAILED` (502, retryable=true), `FORWARD_NOT_ALLOWED` (403), `FORWARD_FAILED` (502, retryable=true), `NOT_A_FORUM` (400), `TOPIC_NOT_FOUND` (404).
- `request_id` her yanıtta olsun; FastAPI varsayılan `{"detail": ...}` gövdesi kullanılmasın (exception handler).

### 4.2 Sağlık ve hesap

- `GET /v1/health` → `data`: `{status:"ok", version:"0.1.0", time:"ISO", uptime_s, aes_backend:"cryptg"|"libssl"|"pyaes", cryptg:bool, default_account, accounts:[id...], jobs:{queued,running,done,failed,canceled}}`.
- `GET /v1/accounts` → `data`: `{items:[{id,label,default,session}]}` (session yolu yerel; sır değil).
- `GET /v1/accounts/{account}` → bağlan, `get_me`; `data`: `{id,label,user_id,first_name,username,premium,dc_id,server,max_parts,max_file_bytes}` (`max_parts` 4000/8000; `max_file_bytes = max_parts*512*1024`). Telefon numarası dönmez.
- Geçersiz hesap: `ACCOUNT_UNKNOWN`; oturum yetkisiz: `ACCOUNT_NOT_AUTHORIZED`.
- `POST /v1/accounts` (201) → `{id,label,default,session}` ( `api_hash` yanıtta dönmez); `POST /v1/accounts/{account}/remove` → `{account,removed,session_deleted}` (default → 409 `ACCOUNT_DEFAULT`); `GET /v1/accounts/{account}/status` → canlı durum (`configured, default, session_exists, authorized, connected, reason, locked, retry_after_s`); login/QR/logout uçları §20'de.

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
| POST | `/v1/accounts` | hesap ekle (201; `api_hash` dönmez) |
| POST | `/v1/accounts/{account}/remove` | hesap kaldır (`delete_session?`; default hesap 409 `ACCOUNT_DEFAULT`) |
| GET | `/v1/accounts/{account}/status` | canlı hesap durumu (500 üretmez) |
| POST | `/v1/accounts/{account}/login/send-code` | login kodu gönder (`phone_code_hash` yanıtta dönmez) |
| POST | `/v1/accounts/{account}/login/verify` | kodu doğrula; 2FA gerekiyorsa `password` |
| POST | `/v1/accounts/{account}/login/qr/start` | QR login başlat (`login_id`, `url`, `expires_at`) |
| GET | `/v1/accounts/{account}/login/qr/{login_id}` | QR durumu (`pending|authorized|expired|error`) |
| POST | `/v1/accounts/{account}/logout` | Telegram `log_out`; client/session kilidi kapanır |
| POST | `/v1/messages/edit` | mesaj metnini düzenle (senkron 200) |
| POST | `/v1/messages/delete` | mesaj sil (senkron 200; `revoke` vars. true; HTTP DELETE yok) |
| POST | `/v1/messages/react` | reaction ekle/temizle (RGI emoji; `emoji:null`→temizle) |
| POST | `/v1/chats/join` | davet linki / `@kullanıcıadı` / ID ile katıl |
| POST | `/v1/chats/leave` | kanal/süper grup veya legacy gruptan ayrıl |
| GET | `/v1/chats/{chat}/participants` | katılımcı listele/ara (`limit` 1..200, `search?`) |
| POST | `/v1/chats/{chat}/invite` | davet linki oluştur (`expire_seconds?`, `usage_limit?`, `request_needed?`) |
| POST | `/v1/chats/{chat}/topics` | forum konusu oluştur (400 `NOT_A_FORUM`) |
| PATCH | `/v1/chats/{chat}/topics/{topic_id}` | forum konusu güncelle (`title?`/`closed?` en az biri) |
| POST | `/v1/chats/{chat}/pin` | mesaj sabitle / `unpin:true` ile kaldır |
| POST | `/v1/forward/bulk` | 1..50 öğeli toplu forward (202; tümü replay ise 200 + `X-Idempotent-Replay`) |

**`POST /v1/uploads` gövdesi** (JSON):
```json
{
  "account": "test",                 // opsiyonel; varsayılan hesap
  "file_path": "/abs/yol/bolum.mkv", // zorunlu; mutlak; izinli kök altında
  "target": "-1003910636325",        // dry_run=true değilse zorunlu; ID, @kullanıcıadı veya "me"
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
- `thumbnail="auto"` → **yalnızca video için** 1. sn'den 320px JPG (`ffmpeg`), başarısızsa kapaksız devam. `"none"` → kapak yok. Açık JPG yolu → izinli kök altında olmalı; **video olmayan öğede de doğrulanır ve Telethon medyasına eklenir (yok sayılmaz).** Otomatik kapak üretimi yalnız video içindir.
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
- Süreçler arası kilitler (`tgapi/security/locks.py`, POSIX `flock`, `0600` kil dosyası, symlink/non-regular reddedilir): aynı `data_dir` için global `server.lock` (`SERVER_ALREADY_RUNNING`), session başına `locks/session-<sha>.lock` (`SESSION_LOCKED`), `accounts.json` mutasyonları için `locks/accounts.lock` + süreç içi lock. Hesap yaşam döngüsü (login/QR/logout/remove) hesap bazlı `asyncio.Lock` ile serileştirilir; remove temizliği sürerken aynı id ile ekleme `ACCOUNT_BUSY` döner.
- `cancel` işlemi için: `POST /v1/jobs/{id}/cancel`; queued ise hemen; çalışıyorsa bayrak; yanıt `data` = güncel job.

## 5. Upload motoru gereksinimleri (api-backend)

- Telethon 1.46; `asyncio`; **tek TCP bağlantısı**; aynı istemcide `SaveBigFilePartRequest`/`SaveFilePartRequest` paralel (semaphore = concurrency). Ölçüm: tek bağlantı 8–16 parça en iyi; çok bağlantı yok.
- 512 KiB varsayılan (izin 128/256/512); >10 MiB `saveBigFilePart`, ≤10 MiB `saveFilePart` + MD5; `InputFileBig`/`InputFile`; `file_id = telethon.helpers.generate_random_long()`.
- `cryptg` varsa hızlı; yoksa uyarı logu (hata değil). `aes_backend()` health'te.
- Parça okuma: `os.pread` + executor; ilerleme: bytes_done, speed (son 2 sn penceresi veya ortalama), parts_done, in_flight, elapsed, flood_waits, retries.
- Hatalar: `FloodWaitError`/`FloodPremiumWaitError` → `seconds <= TGAPI_MAX_FLOOD_WAIT_S` ise bekle+retry (deneme sayısı 6; aynı parça); daha uzunsa `FLOOD_WAIT` (retryable=true) ile işi bitir. `FLOOD_PREMIUM_WAIT` ayrıca `flood_waits` sayacına yazılır. Bağlantı hataları: 2,4,8... sn backoff, 6 deneme. `saveFilePart` False → tekrar.
- Tamamlanınca: `InputFileBig(file_id, part_count, name)` / `InputFile(...)`; `await client.send_file(entity, input_file, caption=..., reply_to=topic?, attributes=..., thumb=..., supports_streaming=..., force_document=..., parse_mode=...)`; dönüş `msg`; doğrulama: `msg.document.size == local_size`; topic alanları; `result` yukarıdaki gibi.
- Motor FastAPI'den bağımsız (`tgapi/uploads/engine.py` + `tgapi/uploads/sender.py`): `parallel_upload(client, path, *, concurrency, part_size_kb, dry_run, cancel_event, progress_cb, ...)` + `send_uploaded(client, entity, input_file, ...)`; fake client ile test edilebilir.
- Mesaj gönderme: `send_message` job'ı → `client.send_message(entity, text, reply_to=topic?, parse_mode=..., silent=...)`; sonuç: message_id, chat_id, date, topic, reply_to.
- Sohbet/mesaj okuma: `get_dialogs`, `get_entity`, `get_messages`; güvenli alan dönüşümü; hata durumunda `TARGET_INVALID`/`NOT_FOUND`.
- **Mesaj silme (Wave 1):** HTTP `DELETE` metodu yoktur; Telegram'dan mesaj silme istemli olarak `POST /v1/messages/delete` (`{account?, target, message_id, revoke?}`) ile yapılır ve geri alınamaz. Varsayılan `revoke=true` tüm katılımcılardan siler; `revoke=false` yalnız kendi tarafından siler. Kanal/süper grupta Telethon `delete_messages(entity, [id], revoke=...)` semantiği geçerlidir. Test/örnek akışları kullanıcı onayı olmadan silme çağırmaz.

## 6. AI kullanımı (api-docs)

- `README.md`: ürün tanıtımı, kurulum/çalıştırma, hızlı başlangıç, mimari, güvenlik, API özeti, örnekler, yol haritası, sınırlar (mesaj silme yalnız istemli `POST /v1/messages/delete` ve geri alınamaz; HTTP `DELETE` yok; yerel dosya yolu; tek süreç/global server lock), sık sorunlar.
- `docs/openapi.json`: sunucudan `GET /openapi.json` ile alınmış güncel şema (canlı ile birebir; güncel 40 path / 46 işlem).
- `docs/AI_KULLANIM.md` + `llms.txt`: AI ajanları için kısa, net kullanım rehberi: auth, iş akışı (POST /v1/uploads → job → wait → sonuç), idempotency, hata kodları, örnek curl/Python, "silme yalnız açık kullanıcı isteğiyle POST /v1/messages/delete; geri alınamaz; HTTP DELETE yok", "büyük dosyada dry_run ile hız ölç", "aynı hesapta tek iş".
- `clients/tgapi_client/`: stdlib Python istemcisi + CLI (`python -m clients.tgapi_client`; `health`, `accounts`, `upload`, `send`, `job`, `wait`, `jobs`, `cancel`, `retry`, `chats`, `messages`, `topics`, `search`, `precheck`, `download`, `forward`, `album`, `webhook`, `events`, `--json`).
- `examples/`: curl ve Python örnekleri (dry-run, gerçek gönderim, job bekleme, mesaj listeleme, idempotency).
- `clients/tgapi_mcp/`: stdlib ile MCP stdio sunucusu (JSON-RPC 2.0): `initialize`, `notifications/initialized`, `tools/list`, `tools/call`, `ping`; güncel **46 araç** (mevcut 14 + hesap 9, mesaj 3, toplu forward 1, chat admin 9, job 4, webhook 6; tam liste ve kategoriler §25); `TGAPI_URL`/`TGAPI_API_KEY` env; yanıtlar MCP `content:[{type:"text",text:...}]`; hatalar `isError:true`. Basit bir stdio istemci testi `examples/mcp/mcp_test.py` (68 kontrol) veya docs'ta komut. Eski `mcp_server.py` adı kullanılmaz; paket `clients/tgapi_mcp`'dir.
- `.env.example`, `config/accounts.example.json` (gerçek `.env`/`accounts.json`'a dokunma).

## 7. Test kuralları (api-qa + tüm ajanlar)

- **Yalnızca `test` hesabı** (`jake`) kullanılır; `a` hesabı ile hiçbir işlem yapılmaz.
- **Gerçek gönderim sadece `me` (Kaydedilenler)** hedefine yapılır; başka sohbete/kanala mesaj gönderilmez.
- **Test akışları bilinçli mesaj silmez.** API'de Telegram mesaj silme `POST /v1/messages/delete` ile vardır (HTTP `DELETE` yok, geri alınamaz); yalnızca silme davranışını sınayan özel testler `me` üzerindeki kendi test mesajlarını siler. Genel test mesajları Kaydedilenler'de kalabilir; küçük tutulur (<= 2 MiB).
- Güncel test envanteri (16.12.2026, Wave 1 + setup-web + MCP sonrası): toplam collected **955** = **561 unit** + **394 integration**; unit sonucu **561 passed, 394 deselected, 0 skip**. Tam integration suite bu turda yeniden koşulmadı.
- Tarihsel anlık görüntüler: **816** = **452 unit** + **364 integration** (Wave 1 + setup-web) ve **565** = **200 unit** + **365 integration** (albüm turu).
- Büyük dosya testleri `dry_run=true` ile; test dosyaları `/tmp` altında üretilir (izinli kök), test sonrası `rm` ile silinir.
- Aynı anda tek API süreci `test` session'ını kullanır; QA yeni sunucu başlatmaz; backend'in bıraktığı `http://127.0.0.1:8099` sunucusunu kullanır. Sunucu ayakta değilse `/v1/health`'i bekler; olmuyorsa yalnızca unit testleri çalıştırıp raporlar.
- API anahtarı `telegram-api/.env` içindeki `TGAPI_API_KEY`; testler `TGAPI_TEST_URL` (vars. `http://127.0.0.1:8099`) ve `TGAPI_API_KEY` env'lerini kullanır (`.env`'i okuyabilir).
- Testler: (a) health/auth (401), (b) accounts, (c) `POST /v1/uploads` dry_run (64–128 MiB, c=8; sonuç hız > 5 MB/s beklenir), (d) gerçek küçük dosya (`me`, ~1 KB, caption `TGAPI smoke test <token>`), (e) video attr + kapak (küçük mp4), (f) `send_message` (`me`, `TGAPI smoke test <token>`), (g) job wait/status/list, (h) idempotency (aynı anahtar → aynı job; farklı gövde → 409), (i) path traversal / izin dışı dosya / olmayan dosya / hesap yok / yetkisiz, (j) cancel (kuyrukta/çalışırken), (k) retry, (l) mesaj/chat listeleme, (m) MCP tools/list + tools/call smoke.
- QA `tests/reports/QA-RAPORU.md`: geçen/kalan, bulgular (önem derecesi + yeniden üretim), öneriler; root'a mesaj.

## 8. Kabul kriterleri (v0.1)

1. `bash run.sh` ile API ayağa kalkar; `/v1/health` 200; `/docs` açılır; `openapi.json` geçerli.
2. Auth'suz `/v1/*` (health hariç) 401; yanlış anahtar 401; doğru anahtar ile 200/202.
3. Dry-run upload 64–128 MiB: iş `done`, `avg_mb_s` makul (>= 5 MB/s; bu ortamda ~15–20 MB/s beklenir), progress alanları dolu; mesaj gönderilmez.
4. Gerçek küçük dosya `me`'ye gider; `result.message_id`, `verification.size_ok=true`; mesaj Kaydedilenler'de görülür.
5. `send_message` `me`'ye gider; `message_id` döner; listelemeyle doğrulanır.
6. Idempotency, cancel, retry, path güvenliği, hata zarfı testleri geçer.
7. README/AI_KULLANIM/llms.txt/openapi/örnekler tutarlı; AI istemcisi ve MCP stdio çalışır.
8. HTML rapor self-contained, responsive, yazdırılabilir; Türkçe; kişisel veri (telefon/hesap id) içermez; test sonuçları ve öneriler doğru.

---

## 10. Topic (forum konusu) uçları — ek (16.12.2026)

Forum gruplarında **konu listeleme**, **tek konu** ve **konuya göre mesaj okuma**. Sürüm `0.1.0` kalır; mevcut uçlar/veri şekilleri değişmez. Bu bölümdeki GET uçları salt okunurdur; mesaj gönderme/silme yapmaz. Konu oluşturma/güncelleme uçları Wave 1'de ayrıca eklendi (bkz §22).

### 10.1 `GET /v1/chats/{chat}/topics`
- Query: `account?` (vars. varsayılan hesap), `limit` 1..100 (vars. 50), `q?` (arama metni; boşsa yok).
- `chat` mevcut kuralla çözümlenir (ID, `@kullanıcıadı`, `me`); sohbet forum grubu değilse **400 `NOT_A_FORUM`** (`retryable=false`).
- Telegram `messages.getForumTopics(peer, offset_date=0, offset_id=0, offset_topic=0, limit, q)` kullanılır.
- `data`:
  ```json
  {"chat": {"id": -100..., "title": "...", "type": "supergroup", "username": null, "is_forum": true},
   "items": [TopicItem, ...],
   "count": 8}
  ```
- `TopicItem`: `{id:int, title:str, top_message:int, unread_count:int, closed:bool, pinned:bool, hidden:bool, date:str|null, icon_color:int}`.
  - `date` ISO-8601 UTC (yoksa `null`); `ForumTopicDeleted` öğeleri atlanır; sıra Telegram'dan geldiği gibidir.
  - `count` Telegram'ın toplam sayısıdır; `items` General (id=1) dahil olabilir → `len(items) != count` olabilir.
- Hata: mevcut hesap/chat hataları; `NOT_A_FORUM`; Telegram hatası → uygun mevcut kod (502 `UPLOAD_FAILED`, flood vb.).

### 10.2 `GET /v1/chats/{chat}/topics/{topic_id}`
- `topic_id`: int >= 1. Forum değilse **400 `NOT_A_FORUM`**.
- `messages.getForumTopicsByID(peer, [topic_id])`; bulunamazsa/`ForumTopicDeleted` ise (gerekirse limit=100 listesinde id eşleştirme yedeğiyle) **404 `TOPIC_NOT_FOUND`** (`retryable=false`).
- `data`: `{"chat": {...}, "topic": TopicItem}`.

### 10.3 `GET /v1/messages` + `topic`
- Yeni query parametresi: `topic?` int >= 1.
- Verilirse sohbet forum grubu olmalı (değilse **400 `NOT_A_FORUM`**) ve `client.get_messages(entity, limit=limit, offset_id=offset_id, reply_to=topic)` kullanılır; yalnız o konunun mesajları döner.
- `topic` yoksa davranış aynen eskisi gibi. Yanıt şekli değişmez: `{"items": [...], "count": n}`; ek alan eklenmez.

### 10.4 Hata kodları
- `NOT_A_FORUM`: HTTP 400, `retryable=false`, mesaj "Sohbet forum grubu değil".
- `TOPIC_NOT_FOUND`: HTTP 404, `retryable=false`, mesaj "Forum konusu bulunamadı".

### 10.5 MCP / istemci
- MCP yeni araç: **`tg_list_topics`** (`chat` zorunlu; `account?`, `limit?`, `q?`) → `GET /v1/chats/{chat}/topics`; `tg_get_messages` aracına `topic?` parametresi eklenir. O batch sonunda tarihsel toplam **9 araç**; güncel 46 araç için §25.
- `clients/tgapi_client/`: `topics --chat CHAT [--account] [--limit N] [--q METIN] [--topic-id ID] [--json]` (topic-id verilirse detay ucu); `messages --chat ... [--topic ID]`.

### 10.6 Test kuralları (bu ek için)
- Topic testleri **salt okunur**: test hesabındaki forum grupları `-1003930719892` (Regular Show) ve `-1004499591562` (Adventure Time) kullanılır; **gruplara mesaj GÖNDERİLMEZ**; gönderim gerekmez. HTTP `DELETE` yoktur; bu testler mesaj silmez (mesaj silme ancak bilinçli `POST /v1/messages/delete` çağrısıdır). `a` hesabı kullanılmaz.
- Read-only doğrulama örnekleri: `GET /v1/chats/-1003930719892/topics` (9 öğe: General + 8 sezon; `count=8`), `.../topics/180` → "🎬 Sezon 07"; `GET /v1/messages?chat=-1003930719892&topic=154&limit=3` → Sezon 06 mesajları; `GET /v1/chats/-1004394009245/topics` → 400 `NOT_A_FORUM`; `.../topics/999999` → 404 `TOPIC_NOT_FOUND`.

---

## 11. Medya meta verisi (duration / width / height) — ek (16.12.2026)

Amaç: "E55 55:56 720p" tarzı doğrulamayı ffprobe'a gitmeden yapabilmek. Yeni uç yok; mevcut yanıtlara alan eklenir. Sürüm `0.1.0` kalır.

- `GET /v1/messages` → `media.document` alanlarına **`duration`** (float|null, saniye), **`width`** (int|null), **`height`** (int|null) eklenir (video: `DocumentAttributeVideo`; ses: `DocumentAttributeAudio.duration`; yoksa null). Mevcut `has_video_attribute` / `id` / `size` / `name` / `mime` korunur.
- `POST /v1/uploads` sonucu: `result.document` aynı alanları içerir (`duration`, `width`, `height`); `result.verification` alanlarına **`duration`**, **`width`**, **`height`** eklenir (Telegram'a giden belge/video attribute'undan; yoksa null). Mevcut `size_ok` / `bytes` / `local_size` / `remote_size` / `reply_to` / `topic_ok` korunur. `verification.duration` = video süresi (saniye, ondalıklı olabilir).
- `POST /v1/uploads` sonucuna **`file_sha256`** (string, 64 hex) eklenir: yüklenen yerel dosyanın SHA-256'sı (yeni hash defteri için; §14). `result.file_sha256` ve `result.verification.local_sha256` aynı değeri taşır.
- Diğer uçlar (`/v1/jobs`, `/v1/search`, `/v1/messages`, webhook job payload'ı) aynı `document` alanlarını taşır.

## 12. Belirli mesaja yanıt (`reply_to_message_id`)

- `POST /v1/messages` gövdesine **`reply_to_message_id?: int`** (>=1) eklenir.
- `POST /v1/uploads` gövdesine **`reply_to_message_id?: int`** (>=1) eklenir (dosya, verilen mesaja yanıt olarak gönderilir).
- Davranış: `reply_to = InputReplyToMessage(reply_to_msg_id=reply_to_message_id, top_msg_id=topic)` (forum + topic birlikteyse); yalnız `reply_to_message_id` varsa `reply_to=reply_to_message_id`; yalnız `topic` varsa mevcut davranış (`reply_to=topic`).
- Idempotency hash'ine ve job `request`'ine `reply_to_message_id` dahil edilir. `me` hedefinde yanıt çalışır (canlı test edilir); forum'da `topic`+`reply_to_message_id` kombinasyonu `top_msg_id` ile kurulur (canlı gönderim testi yapılmaz; birim/şema doğrulanır).
- Sonuç: `POST /v1/messages` job sonucu `result.reply_to` (`{reply_to_msg_id, reply_to_top_id}` | null) ve `result.reply_to_message_id` (echo) içerir. Upload sonucu `result.reply_to` / `verification.reply_to` mevcut alanları korur; `reply_to_message_id` verildiyse `verification.reply_to_ok` (bool; `reply_to_msg_id == reply_to_message_id` veya `reply_to_top_id == reply_to_message_id`) eklenir. `reply_to_message_id` yoksa `reply_to_ok: null` (eklenmeyebilir).
- Geçersiz mesaj ID'si Telegram hatasıyla job `failed` olur (mevcut hata eşleme).

## 13. Arama (`GET /v1/search`)

- Query: `q` (zorunlu, 1..200 karakter), `account?`, `chat?` (ID/@kullanıcıadı/`me`), `topic?` (int>=1; yalnız `chat` ile), `limit` 1..100 (vars. 20), `offset_id?` (int>=0; yalnız `chat` aramasında anlamlı).
- `chat` verilmezse **tüm sohbetlerde** arama (Telegram global search; ör. `client.get_messages(None, limit=limit, search=q)` veya `messages.SearchGlobalRequest`); `chat` verilirse o sohbette arama; `chat`+`topic` verilirse forum konusunda arama (Telegram search + `reply_to`/`top_msg_id`; desteklenmiyorsa son 200 konu mesajı üzerinde yerel `q` filtresi — sonuç aynı şekil).
- `chat` verilip sohbet forum değilken `topic` verilirse **400 `NOT_A_FORUM`**. `topic` yalnız `chat` ile kullanılabilir (`chat` yoksa 422 doğrulama).
- Yanıt `data`:
  ```json
  {"query": "...", "scope": {"global": true, "chat": null, "topic": null},
   "items": [{"chat": {"id": -100..., "title": "...", "type": "supergroup", "username": null},
              "message": { /* MessageItem: id,date,sender_id,text,reply_to,media */ }}],
   "count": 5}
  ```
  `chat` aramasında `scope.global=false`, `scope.chat` = chat özeti ({id,title,type,username,is_forum}); `message` öğeleri `GET /v1/messages` ile aynı `MessageItem` şekli. Global aramada her öğe için sohbet bilgisi çözülür (aynı sohbet için tekrar fetch etmeden).
- Salt okunur; mesaj göndermez. Test: `q=Regular Show` / `q=Sezon` (global), `chat=-1003930719892&topic=180&q=Eileen` → mesaj 256, `q` boş → 422, `chat=-1004394009245&topic=5` → 400 `NOT_A_FORUM`.

## 14. Mükerrer yükleme ön kontrolü

### 14.1 `POST /v1/uploads/precheck` (senkron, salt okunur, job oluşturmaz)
Gövde:
```json
{"account": "test", "target": "-1003930719892", "topic": 180,
 "caption": "🎬 Regular Show - S07E14: The Eileen Plan\n🇹🇷 Türkçe Dublaj | 1080p/720p",
 "file_path": "/tmp/bolum.mp4", "hash": null, "scan_limit": 100}
```
- `target` zorunlu; `topic?` (forum değilse 400 `NOT_A_FORUM`); `caption?`; `file_path?` (mutlak, izinli kök; varsa `name`, `size`, **`sha256`** hesaplanır); `hash?` (SHA-256 hex; `file_path` ile birlikteyse dosya hash'i esas alınır); `scan_limit` 1..200 (vars. 100).
- **Telegram taraması:** hedefte (topic varsa o konuda) son `scan_limit` mesaj taranır. Eşleşme nedenleri:
  - `caption`: caption (trim + satır sonu/çoklu boşluk normalize) mesaj metniyle birebir eşleşir;
  - `size`: `file_path` boyutu, mesajdaki belge boyutuna eşit;
  - `name`: `file_path` dosya adı, belge adına eşit (boyut da eşitse `name`+`size` birlikte).
- **Yerel defter (hash):** API üzerinden tamamlanan upload job'ları `upload_hashes` tablosuna yazılır (`sha256, account, target, topic, job_id, message_id, file_name, size, caption, created_at`). `file_path`/`hash` verildiyse aynı `account+target+topic` kapsamında sha256 eşleşmesi `reasons: ["hash"]` ve `source:"uploads"` ile raporlanır (eski, hash'i kayıtlı olmayan mesajlar yalnız caption/size/name ile yakalanır).
- Yanıt `data`:
  ```json
  {"exists": true,
   "matches": [{"source": "telegram", "message_id": 256, "job_id": null, "date": "2026-10-01T15:04:28Z",
                "caption": "...", "reasons": ["caption","size","name"],
                "document": {"id": 590..., "name": "...", "size": 130249653, "mime": "video/mp4", "duration": 3356.0, "width": 1280, "height": 720}}],
   "scanned": {"telegram_messages": 100, "local_uploads": 12},
   "target": {"id": -1003930719892, "title": "...", "type": "supergroup", "is_forum": true},
   "topic": 180,
   "file": {"path": "/tmp/bolum.mp4", "name": "bolum.mp4", "size": 123, "sha256": "..."},
   "query": {"caption": "...", "hash": null}}
  ```
  `matches` en yeni önce; `exists = len(matches) > 0`. `file` yoksa null. Salt okunur; mesaj göndermez; `me` / gruplar taranabilir.
- Hatalar: mevcut dosya/chat/hesap hataları; `NOT_A_FORUM`; `file_path` yok → `FILE_NOT_FOUND`; `hash` geçersiz format → 422.

### 14.2 `POST /v1/uploads` içinde `precheck`
- Yeni alan: **`precheck?: bool`** (vars. false). `dry_run=false` ve `precheck=true` ise job oluşturulmadan önce §14.1 kontrolü çalıştırılır; eşleşme varsa **409 `DUPLICATE_UPLOAD`** (`retryable=false`, `details: {"matches":[...], "scanned":{...}}`) döner, **job oluşturulmaz**. Eşleşme yoksa normal job akışı (202) başlar.
- `dry_run=true` ise `precheck` yok sayılır (dry-run hız testi engellenmez). `precheck=true` + `target` yok → mevcut `TARGET_INVALID` (dry_run değilse target zaten zorunlu).
- `precheck` idempotency hash'ine dahil edilir; `details` içinde en az `matches` ve `scanned` bulunur.

## 15. İndirme (`POST /v1/downloads`)

- Gövde:
  ```json
  {"account": "test",
   "message_link": "https://t.me/c/3930719892/256",
   "chat": null, "message_id": null,
   "dest_dir": "/tmp/indirilenler", "filename": null,
   "idempotency_key": null}
  ```
  Kaynak: **ya** `message_link` **ya** `chat` + `message_id` (ikisi birlikte → 422; ikisi de yok → 422). `dest_dir` zorunlu, mutlak, izinli kök altında; yoksa oluşturulur (`mkdir -p`); izin dışıysa **403 `PATH_NOT_ALLOWED`**; dosya ise 400 `DEST_INVALID`/`VALIDATION_ERROR`. `filename?` güvenli tek dosya adı (yol ayırıcı/`..` yok; yoksa belge adı veya `telegram_<chat>_<msg>.<uzantı>`).
- `message_link` biçimleri: `https://t.me/c/<internal_id>/<msg_id>` → `chat=-100<internal_id>`; `https://t.me/c/<internal_id>/<topic_id>/<msg_id>` → aynı chat, `msg_id` son sayı; `https://t.me/<username>/<msg_id>` → `@username`; `https://t.me/<username>/<topic_id>/<msg_id>` → `msg_id` son sayı; `http://` ve `t.me/` (şemasız) kabul; diğerleri **400 `LINK_INVALID`**. `chat`+`message_id` ile çözümleme mevcut `resolve_entity` + `get_messages(ids=[message_id])` ile.
- Job: **`kind="download"`**, yeni durum **`downloading`** (`queued → running → downloading → done/failed/canceled`); hesap başına aynı kuyruk (upload/mesaj ile sıralı). `POST /v1/downloads` → **202** + job (idempotent replay 200 + `X-Idempotent-Replay: true`; request hash kaynak+dest+filename içerir). `GET /v1/jobs?kind=download` ile izlenir; `/wait`, `/cancel`, `/retry` aynı şekilde çalışır (`cancel`: indirme iptal, geçici `.part` dosyası temizlenir; `retry`: yeni job).
- İndirme: `client.iter_download(media, request_size=512*1024)` ile parça parça; geçici dosya `dest_dir/.<name>.part-<job_id>`; tamamlanınca atomik `os.replace` (hedef ad varsa **otomatik sonek**: `ad (1).ext`, `ad (2).ext`…; mevcut dosya ezilmez/silinmez). İlerleme: `progress.bytes_done/bytes_total/percent/speed_mb_s`; `flood_waits`/`retry_count` uygun. `cancel_event` her parçada kontrol edilir.
- Sonuç `result`:
  ```json
  {"source": {"chat": {"id": -100..., "title": "...", "type": "supergroup"}, "message_id": 256,
              "message_link": null, "topic": null},
   "path": "/tmp/indirilenler/foo.mp4", "file_name": "foo.mp4",
   "size": 130249653, "bytes": 130249653, "sha256": "...",
   "media_type": "video", "duration": 3356.0, "width": 1280, "height": 720,
   "dest_dir": "/tmp/indirilenler",
   "verification": {"size_ok": true, "expected_size": 130249653, "sha256": "..."}}
  ```
  `message_link` verildiyse `source.message_link` echo; `chat`+`message_id` ise `source.chat`/`source.message_id`. Medya yoksa (metin/servis mesajı) job **failed** `NO_MEDIA` (400 eşdeğeri; `retryable=false`). Mesaj bulunamazsa `NOT_FOUND`/`MESSAGE_NOT_FOUND` (404; `retryable=false`). İndirme hatası → `DOWNLOAD_FAILED` (502, `retryable=true`). Geçici dosya hata/iptalde silinir; hedef dosya yalnız tamamlanınca oluşur.
- Yeni hata kodları: `NO_MEDIA` (400, false), `LINK_INVALID` (400, false), `DEST_INVALID` (400, false), `DOWNLOAD_FAILED` (502, true). `FILE_NOT_FOUND`/`PATH_NOT_ALLOWED` mevcut.
- Test: `me`'deki mevcut küçük dosya mesajı (ör. 444–451 / 452–479 arası 2048 B'lik `.bin`; `GET /v1/messages?chat=me` ile bul) `chat=me&message_id=...` ile `/tmp/tgai_dl_<token>/` altına indirilir; dosya boyutu/sha256 doğrulanır; ikinci indirme sonek alır; `message_link` en az `NO_MEDIA`/çözümleme veya küçük bir medya ile doğrulanır (gruplara yazma yok). Büyük indirme testi (130 MB grup videosu) opsiyonel; yapılırsa `/tmp` altına indirilip silinir veya iptal edilir — indirme Telegram'dan silme yapmaz (API'de mesaj silme yalnız bilinçli `POST /v1/messages/delete`, geri alınamaz).

## 16. Olaylar: Webhook ve SSE

### 16.1 Webhook kaydı
- `POST /v1/webhooks` (201): gövde `{url (zorunlu; http/https, <=2048), events? (["job.done","job.failed","job.canceled"] alt kümesi; vars. üçü), secret? (>=8 karakter; yoksa 24 byte hex üretilir), account? (hesap id veya null=tümü; bilinmeyen hesap 404 ACCOUNT_UNKNOWN), enabled? (vars. true)}`. Yanıt `data`: `{id:"wh_...", url, events, account, enabled, secret:"<düz metin; yalnız oluşturmada döner>", secret_set:true, created_at, updated_at}`.
- `GET /v1/webhooks` → `{items:[{id,url,events,account,enabled,secret_set:true,created_at,updated_at}], count}` (secret gizli). `GET /v1/webhooks/{webhook_id}` → aynı (secret yok); yoksa 404 `NOT_FOUND`.
- `PATCH /v1/webhooks/{webhook_id}`: `{url?, events?, secret?, account?, enabled?}` (en az bir alan; `enabled:false` = devre dışı bırakma; **DELETE ucu yoktur**). Yanıt maskeli webhook.
- `POST /v1/webhooks/{webhook_id}/test`: kayıtlı URL'ye **`webhook.test`** olayı ile tek deneme POST atar (5 sn timeout); yanıt 200 `data: {delivered: bool, status_code: int|null, error: str|null, duration_ms: int, event:"webhook.test", delivery_id:"dl_..."}` (teslim başarısız olsa da HTTP 200; `delivered:false`).
- `GET /v1/webhooks/{webhook_id}/deliveries?limit=20` (1..100): son teslimat kayıtları `{items:[{id, event, job_id, status:"pending"|"delivered"|"failed", attempts, last_status_code, last_error, created_at, delivered_at}], count}` (yeni önce).
- Webhook URL doğrulama: `http://`/`https://`, host zorunlu; `events` bilinmeyen ad → 422; `secret` <8 → 422; `url` yok → 422. **Silme ucu yok.**

### 16.2 Tetikleme ve teslimat
- Bir job terminal duruma geçtiğinde (`done`, `failed`, `canceled`; `kind=upload|send_message|download`, dry-run dahil) eşleşen webhook'lara olay üretilir: `event = "job.done" | "job.failed" | "job.canceled"`; eşleşme: `enabled=true`, `account is null or account == job.account`, `event in events`.
- POST gövdesi (JSON, raw body imzalanır):
  ```json
  {"event": "job.done", "delivery_id": "dl_...", "created_at": "2026-12-16T...Z",
   "job": { /* GET /v1/jobs/{id} data'sı (public job) */ }}
  ```
  `webhook.test` gövdesi: `{"event":"webhook.test","delivery_id":"dl_...","created_at":"...","job":null}`.
- Başlıklar: `Content-Type: application/json`, `User-Agent: TG-AI-Panel-Webhook/0.1`, `X-TGAI-Event: <event>`, `X-TGAI-Delivery: <delivery_id>`, `X-TGAI-Signature: sha256=<hex>`, hex = `HMAC-SHA256(secret, raw_body)`.
- Teslimat: **en fazla 3 deneme** (ilk + 2 tekrar; tekrar araları 1 sn ve 5 sn; her deneme timeout 5 sn); 2xx = başarı; diğer durum/timeout = başarısız. Kayıt `webhook_deliveries` tablosunda; sunucu restart'ında `pending` kalanlar (next_attempt) devam eder (mümkünse; en azından yeniden denenebilir kayıt). Teslimat job worker'ını bloklamaz (arka plan görevi/kuyruğu). Aynı olay için en az bir kez (at-least-once) teslim hedeflenir; alıcı `X-TGAI-Delivery` ile idempotent davranmalı.
- Webhook istekleri dışarıya (kullanıcı URL'si) gider; URL'yi kullanıcı belirler. Testlerde alıcı `127.0.0.1` üzerinde yerel HTTP sunucusudur; dış ağ gerekmez.
- `webhook.test` teslimatı da `webhook_deliveries`'e yazılabilir (opsiyonel; status delivered/failed).

### 16.3 SSE — `GET /v1/jobs/{job_id}/events`
- Auth zorunlu (`X-API-Key`/Bearer; `EventSource` başlık gönderemez — `fetch`/`curl -N -H` kullanın). Query `timeout_seconds` 1..300 (vars. 120).
- `text/event-stream` yanıtı: hemen `event: job\ndata: <public job JSON>\n\n`; her değişimde (veya en geç ~1 sn'de bir) `event: job`; terminal durumda son `event: job` + `event: end\ndata: {"job_id":"...","status":"done|failed|canceled"}\n\n` ve akış kapanır. Süre dolarsa `event: timeout\ndata: {"job_id":"...","status":"..."}\n\n` ve kapanır. Bağlantı açıkken her ~10 sn `: ping\n\n` yorumu. Job yoksa ilk yanıt 404 JSON zarfı (stream başlamadan). İstemci bağlantıyı kesince görev sonlanır.
- SSE job'ı `GET /v1/jobs/{id}` ile aynı public job şekli; `job_id` yolu `{job_id}` (mevcut `/wait` ile aynı). OpenAPI'ye `text/event-stream` yanıtıyla girer.

## 17. Bu batch için uygulama ve test kuralları

- **Sürüm 0.1.0 kalır.** Mevcut uçlar/veri şekilleri korunur; yalnız ekleme (yeni alanlar geriye dönük uyumlu).
- **Faz 1:** §11 medya alanları, §12 `reply_to_message_id`, §13 `/v1/search`, §14 precheck (uç + `precheck:true`) → backend restart + `docs/openapi.json` + `topics-ai`/`topics-qa`/root'a mesaj. **Faz 2:** §15 `/v1/downloads`, §16 webhook + SSE → restart + OpenAPI + mesaj.
- **Dosya sahipliği:** backend `tgapi/**`, `docs/openapi.json`, `docs/notes/`; AI `clients/tgapi_client/`, `clients/tgapi_mcp/`, `README.md`, `docs/AI_KULLANIM.md`, `llms.txt`, `examples/**`; QA `tests/**`. Çapraz dosya düzenlenmez.
- **MCP (bu batch sonunda — tarihsel — toplam 12 araç; güncel toplam 46 araç için §25):** mevcut 9 + `tg_search` (`q`, `chat?`, `topic?`, `limit?`, `account?`), `tg_precheck_upload` (`file_path` zorunlu, `target` zorunlu, `topic?`, `caption?`, `hash?`, `scan_limit?`, `account?`), `tg_download` (`message_link?` / `chat`+`message_id`, `dest_dir` zorunlu, `filename?`, `account?`, `wait_seconds?` → `/wait`). `tg_send_message` + `reply_to_message_id?`; `tg_upload_file` + `reply_to_message_id?`, `precheck?`. Webhook'lar o batch'te REST uçlarıyla (MCP aracı yoktu; güncel webhook MCP araçları §25'te).
- **İstemci:** `search`, `precheck`, `download` komutları; `send`/`upload` `--reply-to`; `upload` `--precheck`; mevcut komutlar korunur.
- **Test kuralları (bu batch için tarihsel):** Gruplara **mesaj gönderme** (topic/arama/precheck okumaları salt okunur; indirme yalnız okuma); `me`'ye toplam en fazla ~4 küçük mesaj (reply testi 1, medya/precheck upload 1–2, gerekirse duplicate kontrolü); `a` hesabı yok; bu batch'te **silme yapılmadı** (Telegram'da hiçbir mesaj silinmez; `/tmp` test dosyaları temizlenir; güncel silme sözleşmesi §5/§21). Webhook alıcısı `127.0.0.1`'de yerel; webhook testleri dry-run job ile yapılabilir. SSE dry-run job ile test edilir. Download testi `me`'deki mevcut küçük dosya mesajıyla `/tmp`'ye yapılır. Test mesajları (yeni `me` mesajları) kalır; QA raporunda ID'leri listelenir.
- Tarihsel batch tabanı: mevcut testler (241 + topics 260) yeşil kalmalı (güncel doğrulanmış sayılar için `tests/reports/QA-ALBUM-RAPORU.md`); QA gönderim yapan eski testleri bu batch'te koşmak zorunda değil (non-send regresyon + yeni testler; gerekirse `me`'ye sınırlı).

## 18. İletme / forward (`POST /v1/forward`) — ek (16.12.2026)

Hedef: bir Telegram mesajını (metin/medya) kaynak sohbetten başka bir sohbete **Telegram forward** olarak iletmek; içerik indirilip yeniden yüklenmez. Kök neden: kullanıcı "forward + gönderen adını göstermeme" istedi.

- Gövde (`ForwardRequest`, `extra="forbid"`):
  ```json
  {"account": "test",
   "message_link": "https://t.me/c/3930719892/256",
   "chat": null, "message_id": null,
   "target": "me",
   "topic": null,
   "hide_author": false,
   "drop_media_captions": false,
   "idempotency_key": null}
  ```
- Kaynak (§15 ile aynı): **ya** `message_link` **ya** `chat` + `message_id`. İkisi birlikte → 422 `VALIDATION_ERROR`; ikisi de yok → 422; `chat` var `message_id` yok → 422; `message_id` var `chat` yok → 422. `message_link` biçimleri §15 gibi (`https://t.me/c/...`, `t.me/<username>/...`, `http://`, şemasız; topic'li link kabul); geçersiz → 400 `LINK_INVALID`.
- `target` zorunlu (normalize_target: sayısal ID, `@kullanıcıadı`, `me`); istek oluşturulurken çözülür: çözülemezse 400 `TARGET_INVALID`; hesap yetkisiz 409 `ACCOUNT_NOT_AUTHORIZED`. Bilinmeyen hesap 404 `ACCOUNT_UNKNOWN`.
- `topic` (opsiyonel, `>=1`): hedef forum konusu; Telegram forward isteğine `top_msg_id` olarak geçirilir.
- `hide_author` (vars. false): true → `drop_author=true` (forward başlığında orijinal gönderen gösterilmez).
- `drop_media_captions` (vars. false): true → `drop_media_captions=true`; **`hide_author=true` olmadan kullanılamaz** → 422 `VALIDATION_ERROR` (`details={"field": "drop_media_captions"}`).
- `idempotency_key` (opsiyonel 1..128): `(account, "forward", key)` kapsamında idempotent; request hash normalize edilmiş kaynak + target + topic + hide_author + drop_media_captions içerir. Aynı istek → 200 replay + `X-Idempotent-Replay: true`; farklı istek → 409 `IDEMPOTENCY_CONFLICT`.
- `POST /v1/forward` → **202** `JobEnvelope`; `job.kind="forward"`, ilk durum `queued`. Worker durum makinesi: `queued → running → done/failed/canceled` (tek RPC; `sending` kullanılmaz — `send_message` gibi). `POST /v1/forward` tek mesaj destekler (albüm medya grubu forward'ı bu batch'te kapsam dışı; Wave 1 `POST /v1/forward/bulk` 1..50 öğeyi ayrı `kind=forward` job'ları olarak iletir — bkz §23). `/wait`, `/cancel`, `/retry`, `/jobs?kind=forward`, SSE ve webhook (`job.done/failed/canceled`) mevcut altyapıyla çalışır.
- Worker: kaynak `manager.get_message(account, chat, message_id)` ile doğrulanır (mesaj yok → job failed `MESSAGE_NOT_FOUND` 404); hedef `resolve_entity(account, target)`; `cancel_event` kontrolü; Telethon `client.forward_messages(entity, message_id, from_peer=source_entity, top_msg_id=topic, drop_author=hide_author, drop_media_captions=drop_media_captions)`. Flood/bağlantı: mevcut `_run_telegram` politikası (flood → `FLOOD_WAIT` 429, retryable). `ChatForwardsRestrictedError` → `FORWARD_NOT_ALLOWED` (403, retryable=false); diğer RPC → `FORWARD_FAILED` (502, retryable=true).
- Yeni hata kodları: `FORWARD_FAILED` (502, true), `FORWARD_NOT_ALLOWED` (403, false). Mevcut kodlar kullanılır: `MESSAGE_NOT_FOUND`, `TARGET_INVALID`, `LINK_INVALID`, `VALIDATION_ERROR`, `FLOOD_WAIT`, `ACCOUNT_UNKNOWN`, `IDEMPOTENCY_CONFLICT`, `ACCOUNT_NOT_AUTHORIZED`.
- Sonuç `result` (done):
  ```json
  {"message_id": 540,
   "chat_id": 8880571411,
   "topic": null,
   "date": "2026-12-16T12:00:00Z",
   "source": {
     "chat": {"id": 8880571411, "title": "...", "type": "user", "username": "..."},
     "message_id": 480,
     "message_link": null,
     "topic": null
   },
   "hide_author": false,
   "drop_media_captions": false,
   "forwarded_from": {"from_id": 8880571411, "from_name": null, "date": "...", "channel_post": null, "post_author": null},
   "verification": {"author_hidden": null, "caption_dropped": null}}
  ```
  - `forwarded_from`: sonuç mesajının `fwd_from` başlığından güvenli özet; başlık yoksa `null`. Alanlar: `from_id`, `from_name`, `date`, `channel_post`, `post_author` (yoksa null).
  - `verification.author_hidden`: `hide_author=true` ise sonuç mesajında orijinal gönderenin görünmemesi (fwd_from yoksa veya `from_id`/`from_name`/`channel_post`/`post_author` yoksa `true`; aksi halde `false`); `hide_author=false` ise `null`.
  - `verification.caption_dropped`: `drop_media_captions=true` ise sonuç mesajının caption/metninin boş olması (`true`/`false`); aksi halde `null`.
  - Backend canlı davranışı `docs/notes/FORWARD_NOTES.md`'ye yazar; şema bu alanlarla sabittir (gerekirse yalnız ek alan).
- OpenAPI: `/v1/forward` eklenir → o batch sonunda **23 path / 26 işlem** (tarihsel); §19 ile **24 path / 27 işlem** (tarihsel); Wave 1 + setup-web + MCP sonrası güncel **40 path / 46 işlem** (bkz §20–§25). `docs/openapi.json` canlıdan yenilenir. `/v1/jobs?kind=` ve CLI `--kind` geçerli değerlerine `forward` eklenir.
- MCP: o batch sonunda **13 araç** (tarihsel; o dönem 13, §19'da 14, güncel **46 araç** — bkz §25) (`tg_forward`: `message_link?` / `chat`+`message_id`, `target` zorunlu, `topic?`, `hide_author?`, `drop_media_captions?`, `account?`, `idempotency_key?`, `wait_seconds?` → `/v1/forward` + gerekirse `/wait`; `wait_seconds>0` ise `{job, timed_out}`). CLI: `forward` komutu (`--message-link` / `--chat`+`--message-id`, `--target`, `--topic`, `--hide-author`, `--drop-media-captions`, `--account`, `--idempotency-key`, `--wait`, `--wait-timeout`, `--json`); `jobs --kind` `forward` kabul eder.
- Test kuralları: `me`'deki mevcut mesajlar (ör. 480/483/484) `me`'ye forward edilir; gruplara yazma yok; `a` hesabı yok; bu test akışı Telegram'dan silme yapmaz (API'de silme yalnız bilinçli `POST /v1/messages/delete`, geri alınamaz). Yeni `me` mesajları (forward çıktıları) küçük ve az sayıda tutulur; QA raporunda ID'leri listelenir. `drop_author`/`drop_media_captions` davranışı canlı `me` forward'ı ile doğrulanır (kaynak medya caption'lı küçük video: 480 veya 484). `ChatForwardsRestrictedError` canlı test edilemezse not edilir (korunan içerik yok).
- Dosya sahipliği: backend `tgapi/**`, `docs/openapi.json`, `docs/notes/FORWARD_NOTES.md`, `scripts/smoke_test.py`; AI/docs `clients/tgapi_mcp/`, `clients/tgapi_client/`, `README.md` (telegram-api), `docs/AI_KULLANIM.md`, `llms.txt`, `examples/**`, kök `README.md`; QA `tests/**` (+ `tests/reports/QA-FORWARD-RAPORU.md`). Çapraz dosya düzenlenmez; CONTRACT.md root'a aittir.

## 19. Albüm / çoklu dosya (`POST /v1/albums`) — ek (16.12.2026)

Hedef: **tek job içinde 1..10 dosyayı tek Telegram medya grubu (album) olarak** göndermek. Motivasyon: kullanıcının video + altyazı akışı iki ayrı upload job'ı açıyordu; hesap başına tek eşzamanlı iş nedeniyle altyazı kuyrukta bekliyordu. Telegram istemcileri `.srt`/`.vtt` altyazıyı **aynı albümdeki videoya** bağlar; bu yüzden çözüm tek uç + tek job + `messages.sendMultiMedia`.

- Uç: `POST /v1/albums` → **202** `JobEnvelope`; `job.kind="album"`; ilk durum `queued`; idempotent replay 200 + `X-Idempotent-Replay: true`; farklı gövde aynı key → 409 `IDEMPOTENCY_CONFLICT`.
- Gövde (`AlbumRequest`, `extra="forbid"`):
  ```json
  {"account": "test",
   "target": "me",
   "topic": null,
   "reply_to_message_id": null,
   "silent": false,
   "part_size_kb": 512,
   "concurrency": null,
   "idempotency_key": null,
   "items": [
     {"file_path": "/tmp/bolum.mp4", "caption": "🎬 Bölüm 1", "parse_mode": null,
      "as": "auto", "supports_streaming": true, "thumbnail": "auto"},
     {"file_path": "/tmp/bolum.srt", "caption": "", "parse_mode": null,
      "as": "auto", "supports_streaming": false, "thumbnail": "none"}
   ]}
  ```
  - `items`: **1..10** öğe (Telegram medya grubu sınırı 10). Her öğe: `file_path` (mutlak, `TGAPI_ALLOWED_ROOTS` altında; §4.4 upload kuralları), `caption` (vars. "", <=1024), `parse_mode` (`html`/`md`/null), `as` (`auto`/`video`/`document`; vars. auto; `.srt`/`.vtt`/`.ass`/`.ssa` auto'da doküman olur), `supports_streaming` (vars. true), `thumbnail` (`auto`/`none`/mutlak JPG; vars. `auto`; `auto` yalnız video için otomatik kapak üretir, `none` kapak eklemez; açık JPG yolu video olmayan öğede de doğrulanır ve Telethon medyasına eklenir — yok sayılmaz).
  - Üst düzey: `account?`, `target` zorunlu (normalize_target; istekte eager `resolve_entity` → geçersiz 400 `TARGET_INVALID`, hesap yetkisiz 409 `ACCOUNT_NOT_AUTHORIZED`, bilinmeyen hesap 404 `ACCOUNT_UNKNOWN`), `topic?` (>=1; forum konusu), `reply_to_message_id?` (>=1; job oluşturulur; worker'da hedef sohbette var mı `ensure_message_exists`, yoksa job `failed` + `MESSAGE_NOT_FOUND` 404 eşdeğeri, mesaj gönderilmez), `silent` (vars. false), `part_size_kb` (128/256/512; vars. 512), `concurrency` (1..32; vars. `TGAPI_DEFAULT_CONCURRENCY`), `idempotency_key?` (1..128; `(account, "album", key)`).
  - Request hash: normalize edilmiş items (file_path/caption/parse_mode/as/supports_streaming/thumbnail/gerçek dosya adı?) + target/topic/reply_to/silent/part_size_kb/concurrency içerir (mevcut upload hash kalıbına bak; dosya içeriği hash'e girmez).
  - En az bir öğe zorunlu (boş items → 422); >10 öğe → 422 `VALIDATION_ERROR`.
- Worker durum makinesi: `queued → running → uploading → sending → done/failed/canceled` (upload ile aynı; dry-run yok). Her öğe için §5 upload engine kuralları uygulanır (parça boyutu, paralel parça, cryptg, flood/retry, `FILE_NOT_FOUND`/`PATH_NOT_ALLOWED`/`FILE_TOO_LARGE`/`VIDEO_METADATA_FAILED`). Öğeler **sırayla** yüklenir (v1; sıra `items` sırasıyla korunur; kazanç ikinci job/kuyruk beklemesinin kalkması ve tek gönderimdir); tümü yüklendikten sonra tek `sending` adımı:
  - Telegram `messages.sendMultiMedia` (`InputSingleMedia` per öğe; max 10), her öğe `InputMediaUploadedDocument` (foto ayrımı yok; mevcut `send_uploaded` gibi her şey doküman, video öğeleri `DocumentAttributeVideo` + kapak ile), `message` = öğe caption'ı (+ entities `parse_mode` ile), `random_id` öğe başına.
  - `peer`, `reply_to` (`build_reply_to(topic, reply_to_message_id)`; §12), `silent`.
  - Gönderim sonrası: dönen `Updates`'ten mesajlar çıkarılır; öğe sırası sonuç `items` sırasıyla aynıdır. Grup oluşumu: sonuç mesajlarının `grouped_id` değeri (en az 2 öğede) dolu ve aynıdır; `grouped`/`grouped_id` result'ta raporlanır (canlı doğrulanır; Telegram'ın 1 öğeli albümü gruplamaması normaldir).
  - `cancel_event`: öğeler arasında ve parça döngüsünde kontrol edilir; iptalde o ana kadar Telegram'a yüklenmiş parçalar geri alınamaz (mesaj gönderilmez); job `canceled`.
  - Hata eşleme: mevcut upload hata kodları; sendMultiMedia RPC hatası `UPLOAD_FAILED` (502, retryable), flood `FLOOD_WAIT`; reply hedefi yoksa job `failed` + `MESSAGE_NOT_FOUND` (404 eşdeğeri; mesaj gönderilmez); restart `SERVER_RESTARTED`. Yeni hata kodu gerekmez.
- Progress: toplam bayt/parça üzerinden toplanır (`bytes_done`, `bytes_total`, `percent`, `speed_mb_s`, `parts_done`, `parts_total`, `in_flight`, `elapsed_s`, `flood_waits`, `retries`); mevcut `JobProgress` alanlarıyla uyumlu.
- Sonuç `result` (done):
  ```json
  {"chat_id": 8880571411, "topic": null, "date": "2026-12-16T12:00:00Z",
   "count": 2, "message_ids": [540, 541], "grouped": true, "grouped_id": 12345678901234567890,
   "reply_to": null, "reply_to_message_id": null, "silent": false,
   "items": [
     {"index": 0, "message_id": 540, "file_name": "bolum.mp4", "size": 1024, "sha256": "...",
      "document": { /* document_info şeması */ },
      "verification": {"size_ok": true, "remote_size": 1024}},
     {"index": 1, "message_id": 541, "file_name": "bolum.srt", "size": 123, "sha256": "...",
      "document": { /* document_info şeması */ },
      "verification": {"size_ok": true, "remote_size": 123}}
   ],
   "verification": {"count": 2, "all_size_ok": true, "grouped": true}}
  ```
  - Her öğede `message_id`, `file_name`, `size`, `sha256`, `document` (document_info), `verification.size_ok/remote_size`; `media_type`/`subtitle` ek alanları opsiyonel eklenebilir (özellikle `.srt`/`.vtt` için `subtitle: true` faydalı). `grouped_id` büyük int olarak JSON sayısı kalabilir (mevcut int kullanımı gibi).
  - `result` alan adları `items`, `message_ids`, `count`, `chat_id`, `topic`, `date`, `grouped`, `grouped_id`, `verification` sabittir (ek alan serbest).
- OpenAPI: `/v1/albums` eklenir → **24 path / 27 işlem** (bu batch sonu tarihsel; Wave 1 güncel **40 path / 46 işlem** — bkz §24); `docs/openapi.json` canlıdan yenilenir. `Job.kind` Literal'ına `"album"`; `_VALID_KINDS`/`/v1/jobs?kind=`/CLI `--kind` değerlerine `album`.
- MCP: o batch sonunda **14 araç** (tarihsel; güncel **46 araç** — bkz §25) (`tg_send_album`: `items` zorunlu dizi (1..10; her öğe `file_path` zorunlu + opsiyonel `caption`, `parse_mode`, `as`, `supports_streaming`, `thumbnail`), `target` zorunlu, `topic?`, `reply_to_message_id?`, `silent?`, `part_size_kb?`, `concurrency?`, `account?`, `idempotency_key?`, `wait_seconds?` → `/v1/albums` + gerekirse `/wait`; `wait_seconds>0` ise `{job, timed_out}`). Girdi şeması 1..10 sınırını belgeler.
- CLI: `album` komutu: `--file` (tekrarlı; her biri `yol` veya `yol::caption` biçiminde — v1 için en basit biçim; `--caption` tekrarı ile eşleştirme alternatif olabilir; backend/CLI ajanı belirler ve README'de örnekler), `--target` (zorunlu), `--topic`, `--reply-to`, `--silent`, `--part-size-kb`, `--concurrency`, `--account`, `--idempotency-key`, `--wait`, `--wait-timeout`, `--json`. `jobs --kind album` kabul eder.
- Bilinen sınırlar: tek albümde en fazla 10 öğe; foto öğesi ayrı gönderim tipi olarak desteklenmez (mevcut upload gibi doküman olarak gider); albüm öğeleri sırayla yüklenir (paralel dosya yükleme yok); dry-run yok; altyazının istemcide görünmesi Telegram istemcisine ve medya grubunun korunmasına bağlıdır (API tarafında `.srt` aynı albümde doküman olarak gider); albüm caption davranışı istemciye bağlıdır (foto albümlerinde tek caption kuralı; doküman/videolarda öğe başına caption).
- Test kuralları: YALNIZ `me`; gruplara yazma yok; `a` hesabı yok; bu test akışı silme yapmaz (API'de mesaj silme yalnız bilinçli `POST /v1/messages/delete`, geri alınamaz). Canlı albüm testi `me`'ye 2 öğeli (küçük video + `.srt` metin dosyası) en fazla 1-2 albüm gönderir (yeni me mesajları 2-4); validation/limit/hata testleri mesaj göndermez. Küçük video mevcut test varlıklarından (ör. 480/484'ün dosyası varsa yeniden kullanılamaz; `/tmp` altında test amaçlı 1 sn'lik küçük mp4 üretilebilir — ffmpeg mevcut, mevcut testlerde kullanılıyor; dosyalar `/tmp`'de temizlenir). `.srt` dosyası `/tmp` altında üretilip temizlenir. Yeni me mesaj ID'leri QA raporunda listelenir.
- Dosya sahipliği: backend `tgapi/**`, `docs/openapi.json`, `docs/notes/ALBUM_NOTES.md`, `scripts/smoke_test.py`; AI/docs `clients/tgapi_mcp/`, `clients/tgapi_client/`, `README.md` (telegram-api), `docs/AI_KULLANIM.md`, `llms.txt`, `examples/**`, kök `README.md`; QA `tests/**` (+ `tests/reports/QA-ALBUM-RAPORU.md`). CONTRACT.md root'a aittir.

### 19.1 Uygulama düzeltmesi — Telegram medya grubu homojenlik kısıtı (canlı doğrulandı, 16.12.2026)

§19'daki "tüm öğeler tek `sendMultiMedia` grubunda" ifadesi Telegram'ın canlı davranışıyla düzeltilmiştir:

- Telegram `messages.sendMultiMedia` **farklı medya sınıflarını aynı grupta kabul etmez** (`400 MEDIA_INVALID`; TDLib `is_homogenous_media_group_content`: `Document`/`Audio` homojen, video/foto ile karıştırılamaz). Ham `InputMediaUploadedDocument` de kabul edilmez; önce `messages.uploadMedia` → `InputMediaDocument` dönüşümü zorunludur.
- Uygulama: öğeler `media_class` (`video` = video attribute'lu plan; aksi `document`) başına **ardışık koşulara** bölünür; her koşu tek `sendMultiMedia` çağrısıdır. Tek job, tek `sending` adımı, `items` sırası ve öğe başına caption korunur.
  - Tümü aynı sınıf (ör. 2 video veya 2 belge) → tek koşu → gerçek Telegram medya grubu → `grouped=true`, ortak `grouped_id`.
  - Karışık (ör. video + `.srt`) → ayrı koşular (video mesajı + belge mesajı) → `grouped=false`, `grouped_id=null`; ikisi de aynı job içinde gönderilir (ikinci upload job'ı/kuyruk beklemesi YOK — kullanıcı motivasyonu korunur). Video `as=document` + `.srt` aynı grupta birleşir ama video attribute/oynatım kaybolur; varsayılan değildir.
  - `reply_to` yalnız ilk koşuya, `topic` tüm koşulara, `silent` tüm koşulara uygulanır.
- `result` şemasına ek alan olarak `groups` katılır: `[{"indexes":[...], "message_ids":[...], "grouped_id": int|null, "grouped": bool}]`; her `items[i]` ek alanları `grouped_id` (o mesajın), `media_type` (`video`|`document`), `subtitle` (`.srt/.vtt/.ass/.ssa` ise true). `grouped` = tüm `message_ids` (>=2) aynı dolu `grouped_id`'ye sahipse true; `verification.grouped` aynı değer. Ek üst düzey `upload_seconds/send_seconds/total_seconds/avg_mb_s/flood_waits/retries` (opsiyonel).
- Test beklentisi: video + `.srt` 2 öğeli albüm → done, `count==2`, `message_ids` 2 eleman, `grouped==false`, `grouped_id==null`, `groups` 2 tek-öğeli koşu, `items[1].subtitle==true`, `items[0].document.has_video_attribute==true`; homojen 2 belge (`.srt`+`.srt`) → `grouped==true`, ortak `grouped_id`. Tek öğe → `grouped==false`, `grouped_id==null`.
- Altyazı eşleşmesi: Telegram istemcisinin aynı albümdeki `.srt`'yi videoya otomatik bağladığı doğrulanamadı; bu ürün iddia edilmez. Video + altyazı akışındaki kazanç: tek job, ikinci kuyruk beklemesi yok, öğe sırası ve tek hata/retry birimi.
- Retry/iptal gerçeği (çok koşullu albüm): İlk koşu gönderildikten sonra sonraki koşu hata verirse job `failed` olur; ilk koşunun mesajları geri alınamaz. `retry` aynı isteği yeni job olarak çalıştırır: tüm öğeler yeniden yüklenir ve ilk koşu dahil tüm koşular yeniden gönderilir → **çift mesaj riski (dedupe yok)**. `cancel_event` koşular arasında tetiklenirse önceki koşuların mesajları geri alınamaz. `result.groups` yalnızca başarılı (`done`) job'da vardır; `failed`/`canceled` job'da `result` yoktur (`null`); kısmi gönderimde hangi mesajların gittiğini `GET /v1/messages` ile kontrol edin.
- `ALBUM_NOTES.md` canlı deneyler ve varyant tablosu için tek kaynaktır.

---

## 20. Hesap / oturum yaşam döngüsü — ek (Wave 1, 16.12.2026)

Hesap ekleme/kaldırma, kod/2FA login, QR login, logout ve canlı durum uçları. Tümü mevcut `X-API-Key`/Bearer auth zorunludur; hata zarfı ortaktır.

### 20.1 `POST /v1/accounts` (201)
- Gövde (`AccountCreateRequest`, `extra="forbid"`): `id` (1..64; `^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`), `label?` (≤200; yoksa id), `session?` (mutlak yol; yoksa `<data_dir>/sessions/<id>`), `api_id?` (int/str), `api_hash?` (yanıtta dönmez).
- `session` yalnız sunucunun yönettiği `<data_dir>/sessions` kökü altında olabilir; göreli yol/`..`/symlink/kök dışı → 403 `PATH_NOT_ALLOWED` veya 422 `VALIDATION_ERROR`; başka hesapla paylaşılan/çakışan yol → 422; korunmuş dosyalarla çakışma → 403. Dizinler `0700` oluşturulur.
- `accounts.json` güncellemesi `locks/accounts.lock` + süreç içi lock ile atomik yazılır; mevcut alanlar korunur; ilk hesap/eksik default → yeni hesap default olur; aynı id veya temizliği süren id → 409 `ACCOUNT_EXISTS` / `ACCOUNT_BUSY`.
- Yanıt `data`: `{id,label,default,session}`; `api_hash` asla dönmez. Dosya yoksa oluşturulur.

### 20.2 `POST /v1/accounts/{account}/remove`
- Gövde opsiyonel (`AccountRemoveRequest`): `{delete_session?:false}`.
- Default hesap kaldırılamaz → **409 `ACCOUNT_DEFAULT`**; bilinmeyen hesap → 404 `ACCOUNT_UNKNOWN`.
- Config commit öncesi tüm doğrulamalar (session symlink/regular/korunmuş/paylaşılan yol) yapılır; commit başarısızsa yan etki yoktur. Commit sonrası bekleyen login/QR iptal edilir, client kapatılır, session kilidi bırakılır; `delete_session:true` ise yalnız gerçek `.session` dosyası güvenli `unlink` edilir (base path asla silinmez; yönetilen kök dışındaki legacy session için 403 `PATH_NOT_ALLOWED`).
- Temizlik sürerken aynı id ile yeniden ekleme **409 `ACCOUNT_BUSY`** (kısa süreli tombstone) döner. Yanıt `data`: `{account,removed:true,session_deleted:bool}`.

### 20.3 `GET /v1/accounts/{account}/status`
- Canlı durum; bağlantı/yetki hatalarında bile 200 döner (500 üretmez): `{account,configured,default,session_exists,authorized,connected?,user_id?,username?,first_name?,reason?,locked?,retry_after_s?}`.
- Bilinmeyen hesap: `configured:false, authorized:false, reason:"ACCOUNT_UNKNOWN"`; session yok: `reason:"SESSION_MISSING"`; kilit yarışı: `locked:true, reason:"SESSION_LOCKED"`; flood: `retry_after_s`.

### 20.4 Kod / 2FA login
- `POST /v1/accounts/{account}/login/send-code` gövde `{phone?}` (yoksa hesap kaydındaki/önceki telefon). Telefon yoksa 422 `VALIDATION_ERROR`. Hesap bazlı `asyncio.Lock` ile serileştirilir; cooldown RPC'den önce rezerve edilir (başarısız deneme de cooldown başlatır): 30 sn içinde tekrar → **429 `RATE_LIMITED`** (`details.retry_after_s`, `retryable=true`). Yanıt `data`: `{account}` — **`phone_code_hash` ve telefon yanıtta dönmez** (hash yalnız bellek içi pending state'te).
- `POST /v1/accounts/{account}/login/verify` gövde `{code,password?}`. Pending TTL **600 sn**; süre aşımı → 400 `LOGIN_FAILED` (`reason:"code_expired"`). Hatalı denemeler ≤ **5**; sonrası pending temizlenir → 400 `LOGIN_FAILED` (`reason:"too_many_attempts"`). Hatalı denemelerde kısa üstel backoff (1,2,4,8 sn; sınır 8 sn) → erken deneme **429 `RATE_LIMITED`** (`retryable=true`).
- 2FA gerekiyorsa `password` yoksa **400 `PASSWORD_REQUIRED`** (`details.password_required:true`); yanlış şifre → 400 `LOGIN_FAILED`; başarı → `data:{account,authorized:true,user:{id,username,first_name,last_name}}` (telefon/şifre/hash dönmez). Telegram FloodWait/SlowMode → beklemeden **429 `FLOOD_WAIT`** (`details.seconds`, `retryable=true`).

### 20.5 QR login
- `POST /v1/accounts/{account}/login/qr/start` → 200 `data:{login_id:"qr_<hex>",url,expires_at?}`. Hesap bazlı kilit; aynı hesabın önceki pending QR'ları iptal edilir; pending TTL **300 sn**; global en fazla **16** pending QR (en eskiler expired yapılır); geçmiş son 64 kayıt tutulur.
- `GET /v1/accounts/{account}/login/qr/{login_id}` → `data:{login_id,account,status:"pending"|"authorized"|"expired"|"error",expires_at?,url?,user?,error?}`; `url` yalnız pending'de, `user` yalnız authorized'da döner. Bilinmeyen/başka hesaba ait `login_id` → 404 `NOT_FOUND`. 2FA gerektiren QR → `status:"error"`.
- `POST /v1/accounts/{account}/logout` → `log_out()`; bekleyen QR/kod/cooldown temizlenir, client kapatılır ve session kilidi bırakılır; `AuthKeyUnregistered` idempotent başarı sayılır; yanıt `data:{account,logged_out:true}`.

### 20.6 Kilitler ve kaynaklar
- `tgapi/security/locks.py`: POSIX `flock` (`FileLock`, `LockBusyError`, non-blocking/timeout, `0600` kilit dosyası, `0700` dizin, symlink/non-regular reddi). Global `server.lock` aynı `data_dir` için ikinci instance'ı engeller (`SERVER_ALREADY_RUNNING`); session başına kilit (`locks/session-<sha>.lock`) ikinci süreçte `SESSION_LOCKED`; `accounts.lock` config mutasyonu içindir.
- Modüller: `tgapi/api/routes/accounts.py`, `tgapi/api/routes/account_auth.py`, `tgapi/services/account_service.py`, `tgapi/telegram/account_auth.py`, `tgapi/api/schemas/account.py`, `tgapi/security/locks.py`, `tgapi/telegram/manager.py` (config CRUD, session yolu yönetimi, client/session kilidi).

## 21. Mesaj eylemleri — ek (Wave 1, 16.12.2026)

Senkron uçlar (job oluşturmaz; 200). **HTTP `DELETE` metodu yoktur**; silme `POST /v1/messages/delete` ile yapılır. Tümünde `message_id` 1..2147483647 dışındaysa RPC'ye gitmeden **404 `MESSAGE_NOT_FOUND`** (`retryable=false`).

- `POST /v1/messages/edit`: gövde `{account?,target,message_id,text (1..4096),parse_mode?:"html"|"md"|null}`; `client.edit_message`. Aynı metinle düzenleme (`MessageNotModifiedError`) idempotent başarıdır. Yanıt `data:{account,chat,message_id,edited:true}`. Geçersiz HTML/Markdown → 422 `VALIDATION_ERROR`; yazar değilseniz → 403 `FORBIDDEN`; yazma izni yok → 403 `CHAT_WRITE_FORBIDDEN`; mesaj yok → 404 `MESSAGE_NOT_FOUND`; diğer RPC → 502 `MESSAGE_ACTION_FAILED` (retryable=true).
- `POST /v1/messages/delete`: gövde `{account?,target,message_id,revoke?:true}`; `client.delete_messages(entity,[message_id],revoke=revoke)`. `revoke:true` tüm katılımcılardan siler, `false` yalnız kendi tarafından; **silme geri alınamaz**. Kanal/süper grupta Telethon `delete_messages` `revoke` semantiği uygulanır. Yanıt `data:{account,chat,message_id,deleted:true,revoke}`. `MessageIdInvalid` → 400 `MESSAGE_ID_INVALID`; izin yok → 403 `CHAT_WRITE_FORBIDDEN`; diğer RPC → 502 `MESSAGE_ACTION_FAILED`.
- `POST /v1/messages/react`: gövde `{account?,target,message_id,emoji?:str|null,big?:false}`; `SendReactionRequest` ile reaction ekler veya `emoji` `null`/boş/boşluk ise reaction'ı temizler (`reaction=[]`). `emoji` doluysa **RGI emoji doğrulaması** uygulanır: tek emoji (taban + en fazla bir varyasyon seçici + en fazla bir ten tonu), keycap, tam iki bölgesel gösterge (bayrak) veya yalnız UTS #51 RGI fully-qualified ZWJ dizileri; en çok 16 kod noktası; boşluk/kontrol karakteri yok. Geçersizse RPC'siz **422 `VALIDATION_ERROR`** (`details.field="emoji"`); Telegram `ReactionInvalidError` → 422. Yanıt `data:{account,chat,message_id,reacted,emoji}` (`reacted=false` temizlemede).
- Modüller: `tgapi/api/routes/message_actions.py`, `tgapi/services/message_service.py`, `tgapi/telegram/message_actions.py`, `tgapi/api/schemas/message_actions.py` + `tgapi/api/schemas/rgi_emoji.py` (RGI ZWJ tablosu).

## 22. Sohbet yönetimi — ek (Wave 1, 16.12.2026)

Senkron uçlar (200). Hedef çözümleme: sayısal ID, `@kullanıcıadı` veya username; boş/çözülemeyen → 404 `CHAT_NOT_FOUND`; **`me`/`self` hedefi desteklenmez → 400 `TARGET_INVALID`** (RPC'siz). Kullanıcı hedefleri katılım/ayrılma/katılımcı işlemlerinde desteklenmez → 400 `TARGET_INVALID`.

- `POST /v1/chats/join`: gövde `{account?,chat}`; davet linki (`t.me/+hash`, `telegram.me/joinchat/hash`, `tg://join?invite=hash`, `+hash`) → `ImportChatInviteRequest`; zaten katılımcı idempotent (`joined:true, chat:null` davet yolunda); diğer hedefler yalnız `Channel` ise `JoinChannelRequest` (legacy `Chat`/kullanıcı → 400 `TARGET_INVALID`). Yanıt `data:{joined:true,chat}`. Geçersiz/süresi dolmuş davet → 400 `TARGET_INVALID`.
- `POST /v1/chats/leave`: legacy `Chat` → `DeleteChatUserRequest` (`InputUserSelf`); `Channel`/süper grup → `LeaveChannelRequest`; diğer entity → 400 `TARGET_INVALID`. Yanıt `data:{left:true,chat}`.
- `GET /v1/chats/{chat}/participants?account=&limit=50&search=`: `limit` 1..200 (vars. 50; aralık dışı → 422 `VALIDATION_ERROR`), `search?` (başlık/kullanıcıadı; legacy grupta yerel `casefold` filtre + dilim). Kanal/süper grup `GetParticipantsRequest` + `ChannelParticipantsSearch`; legacy grup `GetFullChatRequest`. Güvenli kullanıcı özeti: `{id,username,first_name,last_name,bot,admin}`; `data:{participants,count,total}`.
- `POST /v1/chats/{chat}/invite`: gövde `{account?,expire_seconds?:1..31536000,usage_limit?:1..1000000,request_needed?:false}`; `ExportChatInviteRequest`; yanıt `data:{invite_link,expire_date?:ISO|null,usage_limit?:int|null,request_needed}` (varsayılan süresiz/kalıcı). Telegram link döndürmezse 502 `UPLOAD_FAILED` (retryable=true).
- `POST /v1/chats/{chat}/topics`: gövde `{account?,title (1..128, trim sonrası boş olamaz),icon_color?:0..16777215,icon_emoji_id?:>=1}`; yalnız forum grubu (değilse 400 `NOT_A_FORUM`); `CreateForumTopicRequest`; oluşturulan `ForumTopic` `TopicAdminItem` (`TopicItem` + `icon_emoji_id`) olarak döner; ID alınamazsa 502 `UPLOAD_FAILED`.
- `PATCH /v1/chats/{chat}/topics/{topic_id}` (`topic_id>=1`): gövde `{account?,title?:1..128,closed?:bool}`; **en az biri zorunlu** (yoksa 422 `VALIDATION_ERROR`); `EditForumTopicRequest`; güncel konu `GetForumTopicsByID`, bulunamazsa `limit=100` listesinde aranır; yoksa 404 `TOPIC_NOT_FOUND`; yanıt `TopicAdminItem`.
- `POST /v1/chats/{chat}/pin`: gövde `{account?,message_id,unpin?:false}`; `message_id` 1..2147483647 dışı → RPC'siz 404 `MESSAGE_NOT_FOUND`; `UpdatePinnedMessageRequest(silent=True, unpin=bool(unpin))`; yanıt `data:{chat,message_id,pinned:!unpin}`.
- Hata eşlemesi: yazma izni yok → 403 `CHAT_WRITE_FORBIDDEN`; admin/izin gerekli → 403 `FORBIDDEN`; peer/kanal yok → 404 `CHAT_NOT_FOUND`; topic silinmiş → 404 `TOPIC_NOT_FOUND`; `MessageIdInvalid` → 404 `MESSAGE_NOT_FOUND`; flood/slow-mode → 429 `FLOOD_WAIT` (retryable).
- Modüller: `tgapi/api/routes/chat_admin.py`, `tgapi/services/chat_admin_service.py`, `tgapi/telegram/chat_admin.py`, `tgapi/api/schemas/chat_admin.py`.

## 23. Toplu forward (`POST /v1/forward/bulk`) — ek (Wave 1, 16.12.2026)

- Gövde (`BulkForwardRequest`, `extra="forbid"`): `account?`, `target` (zorunlu), `topic?` (>=1), `hide_author?` (false), `drop_media_captions?` (false), `messages` **1..50** öğe. Her öğe (`BulkForwardItem`): `message_link?` VEYA `chat?`+`message_id?` (tekil forward kaynak kuralları), `idempotency_key?` (1..128), öğe override'ları `hide_author?`, `drop_media_captions?`, `topic?` (yoksa batch değeri geçerli). Etkin `drop_media_captions=true` için etkin `hide_author=true` şarttır; değilse 422 `VALIDATION_ERROR`.
- Her öğe tekil forward ile aynı `kind="forward"` job'ını, aynı request özeti/hash'ini üretir (`idempotency_key` kapsamı `(account,"forward",key)`).
- **Atomik preflight:** tüm öğeler için hesap, hedef normalize, kaynak biçimi (`LINK_INVALID`/`VALIDATION_ERROR`), mevcut DB replay/çatışmaları ve batch içi aynı key tutarlılığı job oluşturulmadan denetlenir; herhangi bir hata → hiç job oluşmaz. Batch içinde aynı key farklı istek → 409 `IDEMPOTENCY_CONFLICT`.
- Tüm öğeler replay ise `resolve_entity` çağrılmaz ve **200** + `X-Idempotent-Replay: true` döner; en az bir yeni öğe varsa hedef bir kez `resolve_entity` edilir (geçersiz 400 `TARGET_INVALID`) ve job satırları tek DB kilidi + SQLite transaction içinde oluşturulur (commit sonrası yalnız yeni job'lar worker'a teslim edilir; kısmi job kalmaz). Yanıt **202** (veya tümü replay 200) `data:{jobs:[Job...],count}`.
- Modüller: `tgapi/api/routes/forwards.py`, `tgapi/services/forward_service.py` (`create_bulk_forward`, `_atomic_jobs_transaction`), `tgapi/api/schemas/forward.py`.

## 24. Wave 1 dosya haritası, OpenAPI ve test envanteri (16.12.2026)

- **Yeni/ana modüller:** `tgapi/api/routes/account_auth.py`, `accounts.py`, `message_actions.py`, `chat_admin.py`, `forwards.py`; `tgapi/api/schemas/account.py`, `message_actions.py`, `chat_admin.py`, `rgi_emoji.py`, `forward.py`; `tgapi/services/account_service.py`, `message_service.py`, `chat_admin_service.py`, `forward_service.py`; `tgapi/telegram/account_auth.py`, `message_actions.py`, `chat_admin.py`, `manager.py`; `tgapi/security/locks.py`; `tgapi/app/factory.py` (global server lock, router bağlama); `tgapi/api/router.py`.
- **Docker:** `Dockerfile`, `compose.yaml`, `.dockerignore`, `docker.sh`, `install.sh`. `docker.sh` rootless Docker'ı algılar (`TGAPI_UID=0 TGAPI_GID=0`) veya rootful'da host uid/gid kullanır; önceden set edilmiş değerleri korur. `config/accounts.json` volume'dur ve artık yalnız elle değil API ile de (`POST /v1/accounts`, `POST /v1/accounts/{account}/remove`) güncellenebilir; API tarafından eklenen session'lar `data_dir/sessions` (`/data/sessions/...`) altındadır.
- **OpenAPI:** canlı `create_app().openapi()` / `GET /openapi.json` = `docs/openapi.json`; **40 path / 46 işlem** (12 eski + 2 topic + 26 feature; topic path'lerine POST/PATCH ve `/v1/accounts` POST dahil). HTTP `DELETE` operasyonu yoktur; `POST /v1/messages/delete` vardır. `test_api_topics.py` envanteri `TOTAL_PATHS=40`, `TOTAL_OPERATIONS=46`; yeni yollar için metot + `security` doğrulanır.
- **Test envanteri:** `pytest --collect-only` toplam **955** = **561 unit** + **394 integration**; unit sonucu **561 passed, 394 deselected, 0 skip**. Tam integration suite bu turda yeniden koşulmadı (canlı Telegram gerektiren testler çalıştırılmadı). Snapshot testi `tests/integration/api/test_api_openapi_snapshot.py` izole alt süreçte `docs/openapi.json` eşitliğini doğrular. Tarihsel anlık görüntüler: **816** = **452 unit** + **364 integration** (Wave 1 + setup-web) ve **565** = **200 unit** + **365 integration** (albüm turu).
- **Doküman senkronu:** kök `README.md`, `telegram-api/README.md`, bu `CONTRACT.md`, `docs/AI_KULLANIM.md`, `llms.txt`, `examples/README.md`, `tests/reports/QA-ALBUM-RAPORU.md` (güncel anlık görüntü + tarihsel işaretleme) Wave 1 + setup-web + MCP uçları/araçları ve sayılarıyla güncellenir; eski `tgapi_client.py` / `mcp_server.py` atıfları `clients/tgapi_client/` / `clients/tgapi_mcp/` paketlerine işaret eder.

## 25. MCP araçları (46 araç) — Wave 1 + setup-web + MCP genişletmesi (16.12.2026)

`clients/tgapi_mcp` stdio JSON-RPC 2.0 sunucusu `tools/list` içinde **46 araç** sunar; mevcut 14 araç korunur, 32 yeni araç kategorilere eklenir. `tg_delete_message` vardır (HTTP `DELETE` yoktur; mesaj silme `POST /v1/messages/delete` üzerinden, geri alınamaz ve `revoke` semantiğiyle çalışır). Webhook araçları ve SSE için `tg_job_events` mevcuttur.

- **Mevcut 14:** `tg_health`, `tg_list_accounts`, `tg_upload_file`, `tg_send_message`, `tg_get_job`, `tg_wait_job`, `tg_list_chats`, `tg_get_messages`, `tg_list_topics`, `tg_search`, `tg_precheck_upload`, `tg_download`, `tg_forward`, `tg_send_album`.
- **Hesap (9):** `tg_get_account`, `tg_add_account`, `tg_remove_account`, `tg_account_status`, `tg_login_send_code`, `tg_login_verify`, `tg_login_qr_start`, `tg_login_qr_status`, `tg_logout`.
- **Mesaj (3):** `tg_edit_message`, `tg_delete_message`, `tg_react_message`.
- **Forward (1):** `tg_bulk_forward`.
- **Chat admin (9):** `tg_get_chat`, `tg_join_chat`, `tg_leave_chat`, `tg_list_participants`, `tg_create_invite`, `tg_create_topic`, `tg_get_topic`, `tg_update_topic`, `tg_pin_message`.
- **Job (4):** `tg_list_jobs`, `tg_cancel_job`, `tg_retry_job`, `tg_job_events`.
- **Webhook (6):** `tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`, `tg_update_webhook`, `tg_test_webhook`, `tg_list_webhook_deliveries`.

Araçlar `tools/call` ile mevcut MCP zarfını (`content:[{type:"text",text:"<JSON>"}]`, `isError`) kullanır; test/duman doğrulaması `examples/mcp/mcp_test.py` (46 araç, 68 kontrol) ile yapılır. Test envanteri bu turda **955 = 561 unit + 394 integration** (unit: 561 passed, 394 deselected; tam integration suite yeniden koşulmadı).
