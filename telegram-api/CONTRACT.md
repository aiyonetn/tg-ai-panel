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

---

## 10. Topic (forum konusu) uçları — ek (16.12.2026)

Forum gruplarında **konu listeleme**, **tek konu** ve **konuya göre mesaj okuma**. Sürüm `0.1.0` kalır; mevcut uçlar/veri şekilleri değişmez. Tümü salt okunurdur; mesaj gönderme/silme yapmaz.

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
- MCP yeni araç: **`tg_list_topics`** (`chat` zorunlu; `account?`, `limit?`, `q?`) → `GET /v1/chats/{chat}/topics`; `tg_get_messages` aracına `topic?` parametresi eklenir. Toplam **9 araç**.
- `tgapi_client.py`: `topics --chat CHAT [--account] [--limit N] [--q METIN] [--topic-id ID] [--json]` (topic-id verilirse detay ucu); `messages --chat ... [--topic ID]`.

### 10.6 Test kuralları (bu ek için)
- Topic testleri **salt okunur**: test hesabındaki forum grupları `-1001234567001` (Regular Show) ve `-1001234567003` (Adventure Time) kullanılır; **gruplara mesaj GÖNDERİLMEZ**; gönderim gerekmez. Silme yok. `a` hesabı kullanılmaz.
- Read-only doğrulama örnekleri: `GET /v1/chats/-1001234567001/topics` (9 öğe: General + 8 sezon; `count=8`), `.../topics/180` → "🎬 Sezon 07"; `GET /v1/messages?chat=-1001234567001&topic=154&limit=3` → Sezon 06 mesajları; `GET /v1/chats/-1001234567002/topics` → 400 `NOT_A_FORUM`; `.../topics/999999` → 404 `TOPIC_NOT_FOUND`.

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
- Salt okunur; mesaj göndermez. Test: `q=Regular Show` / `q=Sezon` (global), `chat=-1001234567001&topic=180&q=Eileen` → mesaj 256, `q` boş → 422, `chat=-1001234567002&topic=5` → 400 `NOT_A_FORUM`.

## 14. Mükerrer yükleme ön kontrolü

### 14.1 `POST /v1/uploads/precheck` (senkron, salt okunur, job oluşturmaz)
Gövde:
```json
{"account": "test", "target": "-1001234567001", "topic": 180,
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
   "target": {"id": -1001234567001, "title": "...", "type": "supergroup", "is_forum": true},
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
   "message_link": "https://t.me/c/1234567001/256",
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
- Test: `me`'deki mevcut küçük dosya mesajı (ör. 444–451 / 452–479 arası 2048 B'lik `.bin`; `GET /v1/messages?chat=me` ile bul) `chat=me&message_id=...` ile `/tmp/tgai_dl_<token>/` altına indirilir; dosya boyutu/sha256 doğrulanır; ikinci indirme sonek alır; `message_link` en az `NO_MEDIA`/çözümleme veya küçük bir medya ile doğrulanır (gruplara yazma yok). Büyük indirme testi (130 MB grup videosu) opsiyonel; yapılırsa `/tmp` altına indirilip silinir veya iptal edilir — **Telegram'dan silme yok**.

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
- **Dosya sahipliği:** backend `tgapi/**`, `docs/openapi.json`, `data/FEATURES_NOTES.md`; AI `tgapi_client.py`, `mcp_server.py`, `README.md`, `docs/AI_KULLANIM.md`, `llms.txt`, `examples/**`; QA `tests/**`. Çapraz dosya düzenlenmez.
- **MCP (toplam 12 araç):** mevcut 9 + `tg_search` (`q`, `chat?`, `topic?`, `limit?`, `account?`), `tg_precheck_upload` (`file_path` zorunlu, `target` zorunlu, `topic?`, `caption?`, `hash?`, `scan_limit?`, `account?`), `tg_download` (`message_link?` / `chat`+`message_id`, `dest_dir` zorunlu, `filename?`, `account?`, `wait_seconds?` → `/wait`). `tg_send_message` + `reply_to_message_id?`; `tg_upload_file` + `reply_to_message_id?`, `precheck?`. Webhook'lar REST uçlarıyla (MCP aracı yok).
- **İstemci:** `search`, `precheck`, `download` komutları; `send`/`upload` `--reply-to`; `upload` `--precheck`; mevcut komutlar korunur.
- **Test kuralları:** Gruplara **mesaj gönderme** (topic/arama/precheck okumaları salt okunur; indirme yalnız okuma); `me`'ye toplam en fazla ~4 küçük mesaj (reply testi 1, medya/precheck upload 1–2, gerekirse duplicate kontrolü); `a` hesabı yok; **silme yok** (Telegram'da hiçbir mesaj silinmez; `/tmp` test dosyaları temizlenir). Webhook alıcısı `127.0.0.1`'de yerel; webhook testleri dry-run job ile yapılabilir. SSE dry-run job ile test edilir. Download testi `me`'deki mevcut küçük dosya mesajıyla `/tmp`'ye yapılır. Test mesajları (yeni `me` mesajları) kalır; QA raporunda ID'leri listelenir.
- Mevcut testler (241 + topics 260) yeşil kalmalı; QA gönderim yapan eski testleri bu batch'te koşmak zorunda değil (non-send regresyon + yeni testler; gerekirse `me`'ye sınırlı).
