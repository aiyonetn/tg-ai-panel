# BACKEND_NOTES — TG AI Panel (api-backend / task-6)

> Geçici backend notları; asıl dokümantasyon `README.md` / `docs/**` (api-docs) ve `tests/QA-RAPORU.md` (api-qa).
> Son güncelleme: 2026-12-16 02:14 (Europe/Istanbul)

## 1. Sunucu durumu

- URL: **http://127.0.0.1:8099** (host/port `.env`: `TGAPI_HOST=127.0.0.1`, `TGAPI_PORT=8099`)
- Çalışan süreç: tek uvicorn worker — PID **`data/server.pid`** (son: 1261844), log **`data/server.log`**, DB **`data/tgapi.sqlite3`** (+ WAL).
- Başlatma: `cd telegram-api && nohup bash run.sh > data/server.log 2>&1 & echo $! > data/server.pid` (veya `bash run.sh`; `run.sh` `.env`'i yükler, `TGAPI_DATA_DIR`'i oluşturur, `uvicorn tgapi.main:app --workers 1` çalıştırır; gerçek env > `.env`).
- Yeniden başlatma: `kill "$(cat data/server.pid)"; sleep 1.5; (nohup bash run.sh >> data/server.log 2>&1 & echo $! > data/server.pid)`.
- **Aynı `test` session'ını başka süreçle açmayın** (server tek; `arastirma/*.py` betikleri server ayaktayken çalıştırılmamalı). `a` hesabı hiç kullanılmadı/test edilmedi.
- Sağlık: `curl -s http://127.0.0.1:8099/v1/health` → 200, `aes_backend:"cryptg"`, `cryptg:true`, `default_account:"test"`, `accounts:["test","a"]`.
- API anahtarı: `telegram-api/.env` → `TGAPI_API_KEY` (loglara yazılmaz; `data/server.log` içinde anahtar/session yok).

## 2. Dosyalar (write scope: `tgapi/**`, `requirements.txt`, `run.sh`, `scripts/smoke_test.py`)

| Dosya | İçerik |
|---|---|
| `tgapi/config.py` | `Config`, `load_config()`; env > `.env`; `TG_API_ID/HASH` `TGAPI_ENV_FILE`'den; `data/api_key` fallback/üretim; `TGAPI_ALLOWED_ROOTS`; `data/tmp` |
| `tgapi/errors.py` | `ApiError`, `ERROR_SPECS`, `CANCELED_ERROR`, `SERVER_RESTARTED_ERROR`, `error_envelope`/`ok_envelope`, tüm FastAPI exception handler'ları (varsayılan `detail` gövdesi yok) |
| `tgapi/paths.py` | `resolve_allowed_path`, `validate_file_path`, `validate_thumbnail_path`, `is_within_roots` (mutlak yol + `resolve()` + `is_relative_to`; symlink kaçışı reddedilir) |
| `tgapi/auth.py` | `require_api_key` dependency, `verify_api_key` (`hmac.compare_digest`), `extract_api_keys` (X-API-Key / Bearer), `sanitize_request_id`, `generate_request_id`, OpenAPI `api_key_scheme`/`bearer_scheme` |
| `tgapi/db.py` | `Database`: SQLite `jobs` tablosu, `(account,kind,idempotency_key)` unique, `create_or_get_job`, `try_start_job`, `cancel_queued`, `finish_job`, `recover_on_startup`, `status_counts`, `public_job` |
| `tgapi/models.py` | Pydantic v2 istek modelleri (`UploadRequest`, `MessageRequest`, `RetryRequest`) + tipli yanıt modelleri (`Job`, `JobEnvelope`, `JobsData`, `HealthData`, `AccountProfile`, `ChatItem`, `MessageItem`, ...) |
| `tgapi/upload_engine.py` | `parallel_upload`, `send_uploaded`, `prepare_media`, `probe_video`, `generate_thumbnail`, `aes_backend`, `UploadOutcome`, `MediaPlan` — FastAPI'den bağımsız, fake client ile test edilebilir |
| `tgapi/telegram_manager.py` | `TelegramManager`: lazy tek `TelegramClient`/hesap, `get_me`/`profile`, `resolve_entity`, `send_text`, `send_upload`, `get_dialogs`, `get_chat`, `get_messages`, `close_all`; hata eşleme; güvenli alan dönüşümleri |
| `tgapi/worker.py` | `JobWorker`: hesap başına kuyruk (`TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT` işçi), durum makinesi, cancel, retry, wait, progress DB, `build_upload_result` |
| `tgapi/main.py` | `create_app()`, `app`; tüm `/v1/*` uçları, request_id middleware, exception handler'lar, OpenAPI (securitySchemes + health `security: []`), lifespan (DB/manager/worker/recovery/shutdown) |
| `tgapi/__main__.py` | `python -m tgapi` → uvicorn tek worker |
| `run.sh` | `.env` yükle (env > `.env`), data dizini, uvicorn `--workers 1` |
| `scripts/smoke_test.py` | HTTP tabanlı smoke (aşağıda) |
| `requirements.txt` | Değişmedi; ek bağımlılık yok (fastapi, uvicorn, telethon, cryptg, httpx, pytest yeterli) |

Çekirdek satır sayısı: `tgapi/` ~3.670 satır; `smoke_test.py` 746; `run.sh` 56.

## 3. Uçlar ve yanıt şekilleri (CONTRACT §4.4 birebir; 12 yol)

| Metot | Yol | Başarı | `data` |
|---|---|---|---|
| GET | `/v1/health` | 200 (anahtarsız) | `{status,version,time,uptime_s,aes_backend,cryptg,default_account,accounts,jobs}` |
| GET | `/v1/accounts` | 200 | `{items:[{id,label,default,session}],count}` |
| GET | `/v1/accounts/{account}` | 200 | `{id,label,user_id,first_name,username,premium,dc_id,server,max_parts,max_file_bytes}` (telefon yok) |
| POST | `/v1/uploads` | 202 yeni / 200 replay | job |
| POST | `/v1/messages` | 202 yeni / 200 replay | job |
| GET | `/v1/jobs` | 200 | `{items,count,total,limit,offset}` (yeni→eski; `count=len(items)`, `total`=filtre toplamı) |
| GET | `/v1/jobs/{id}` | 200 | job |
| GET | `/v1/jobs/{id}/wait?timeout_seconds=` | 200 | `{job,timed_out}` (0..600, vars. 60; timeout işi failed yapmaz) |
| POST | `/v1/jobs/{id}/cancel` | 200 | güncel job (queued → `canceled`; aktif → `running/uploading/sending` döner, sonra `canceled`) |
| POST | `/v1/jobs/{id}/retry` | 202 yeni / 200 replay | yeni job (opsiyonel gövde `{idempotency_key?}`; yoksa `retry:<kaynak_job_id>`) |
| GET | `/v1/chats?account=&limit=30&query=` | 200 | `{items:[{id,title,type,username,unread,last_message_date}],count}` |
| GET | `/v1/chats/{chat}?account=` | 200 | `{id,title,type,username,is_forum}` |
| GET | `/v1/messages?account=&chat=&limit=20&offset_id=` | 200 | `{items:[...],count}` |

- Zarf: başarı `{ok:true,data,request_id}`; hata `{ok:false,error:{code,message,retryable,details?},request_id}`. `X-Request-ID` yanıt başlığında; istemci `X-Request-ID` güvenliyse (`[A-Za-z0-9._-]{1,64}`) aynen, değilse `req_<8hex>`.
- `/v1/health`, `/docs`, `/redoc`, `/openapi.json` anahtarsız. Bilinmeyen yol → 404 `NOT_FOUND` (route eşleşmez, auth değerlendirilmez); yanlış metot → 405 `METHOD_NOT_ALLOWED` (ek kod; zarf içinde).
- `GET /v1/messages` öğesi: `{id,date,sender_id,text,reply_to,media}`; **`media` her zaman nesne**: `{type,document,has_photo}`; medya yoksa `{"type":null,"document":null,"has_photo":false}`. `type`: `photo|video|document|webpage` (video = `DocumentAttributeVideo` var; `as=document` mp4 → `document`). `document`: `{id,size,name,mime,mime_type}` (`mime` sözleşme alanı; `mime_type` geriye dönük ek). `reply_to`: `{reply_to_msg_id,reply_to_top_id}` veya `null`.
- `GET /v1/chats` `type`: `user|bot|group|supergroup|channel`; `id` = işaretli peer id (ör. `-100...`); `me` → kendi kullanıcı id'niz, `title` = görünen ad. `last_message_date` ISO-8601 UTC (`Z`) veya `null`.
- `POST /v1/uploads` / `POST /v1/messages` yanıtı **202 + job**; idempotent replay **200 + aynı job + `X-Idempotent-Replay: true`**; farklı gövde aynı anahtar → 409 `IDEMPOTENCY_CONFLICT`.
- `/v1/jobs` filtre: bilinmeyen `status`/`kind` → 422 `VALIDATION_ERROR`; bilinmeyen `account` filtresi → 200 boş (`total:0`; hata değil). `limit` 1..100 (vars. 20), `offset` ≥0.
- `/v1/chats` ve `/v1/messages` bilinmeyen `account` → 404 `ACCOUNT_UNKNOWN`. `GET /v1/chats/{chat}` / `messages?chat=` çözümlenemeyen hedef → 400 `TARGET_INVALID`.

### Hata kodları → HTTP (uygulanan)

`UNAUTHORIZED` 401 · `FORBIDDEN` 403 · `NOT_FOUND` 404 · `METHOD_NOT_ALLOWED` 405 (ek) · `VALIDATION_ERROR` 422 · `PATH_NOT_ALLOWED` **403** · `FILE_NOT_FOUND` 400 · `ACCOUNT_UNKNOWN` 404 · `ACCOUNT_NOT_AUTHORIZED` **409** · `FILE_TOO_LARGE` 400 · `IDEMPOTENCY_CONFLICT` 409 · `JOB_NOT_CANCELABLE` 409 · `JOB_NOT_RETRYABLE` 409 · `TARGET_INVALID` 400 · `VIDEO_METADATA_FAILED` 400 · `FLOOD_WAIT` 429 (retryable=true) · `UPLOAD_FAILED` 502 (retryable=true) · `INTERNAL` 500 (retryable=true). Job `error` kodları: `CANCELED` (retryable=false), `SERVER_RESTARTED` (retryable=true), yukarıdaki iş hataları (`FLOOD_WAIT`, `UPLOAD_FAILED`, `TARGET_INVALID`, `VIDEO_METADATA_FAILED`, `FILE_NOT_FOUND`, `FILE_TOO_LARGE`, `ACCOUNT_NOT_AUTHORIZED`, `INTERNAL`).

### Kararlar / yorumlar (sözleşmenin açık bıraktığı yerler)

1. **`as` / `thumbnail`:** `as=auto`: video uzantısı (`.mp4 .mkv .mov .webm .m4v .avi`) + `ffprobe` başarılıysa video attr + otomatik kapak; değilse doküman. `as=video`: `ffprobe` zorunlu; geçersizse **senkron 400 `VIDEO_METADATA_FAILED`** (job oluşmaz; worker'da da tekrar kontrol edilir). `as=document`: `force_document=True`, video attribute yok; otomatik kapak üretilmez; açık `thumbnail` yolu verilirse gönderilir. `thumbnail=auto`: 1. sn'den 320px JPG (`ffmpeg`, `-ss 1`, olmazsa `-ss 0` fallback); başarısızsa kapaksız devam; geçici kapak `data/tmp/thumb_<job_id>.jpg` üretilir ve gönderim sonrası silinir. Açık `thumbnail` yolu job oluştururken doğrulanır (izinli kök + mevcut dosya).
2. **`as=document` + mp4 `has_thumbnail=true`:** Backend thumb göndermez; Telegram sunucusu `video/mp4` belgeye kendi önizleme kapağını ekliyor. `has_thumbnail` uzak dokümanın `thumbs` alanını yansıtır (ortam notu; api-qa P3 olarak raporluyor).
3. **`dry_run=true`:** `target` ve `topic` **yok sayılır** (normalize request'te `null`); dosya yine de parça parça yüklenir, mesaj gönderilmez. `dry_run=false` + `target` yok → 422 `VALIDATION_ERROR`; geçersiz `target` biçimi → 400 `TARGET_INVALID`. `dry_run=true` + `topic` → kabul, yok sayılır.
4. **Hedef senkron doğrulama:** Gerçek upload ve `POST /v1/messages` hedefi job oluşturmadan çözer: geçersiz/çözümlenemeyen hedef → 400 `TARGET_INVALID` (job oluşmaz). Worker send aşamasında tekrar çözer (arada silinmişse job `failed` + `TARGET_INVALID`). `me` → `get_me` (önbellekli); sayısal ID → `get_entity(int)`; `@kullanıcıadı` → `get_entity(username)`. `self`/`Me` → `me` normalize edilir; kullanıcı adı `@` ile normalize edilir.
5. **`topic`:** int ≥1; verilirse `reply_to=topic`; `topic` yalnızca `target` ile (upload'da `target` yoksa zaten 422). `topic=0`/negatif → 422. `result.topic` = verilen topic veya `null`; `verification.topic_ok`: `reply_to_top_id == topic` veya `reply_to_msg_id == topic` → true; reply_to alanları yoksa `null`; uyuşmazsa `false` + `verification.topic_warning` (iş yine `done`). **Not:** Gerçek gönderimler yalnızca `me`'ye yapıldığı için gerçek forum topic E2E test edilmedi (Saved Messages'ta topic yok; `me` + `topic` Telegram'da hata verebilir — test etmeyin); `topic_ok` mantığı birim/fake seviyesinde doğrulanabilir.
6. **`idempotency`:** kapsam `(account, kind, key)`; `request_hash = sha256(JSON(normalize edilmiş request özeti, sort_keys, ayraçsız))` — varsayılanlar doldurulmuş, `file_path`/`thumbnail` resolve edilmiş, `dry_run`'da target/topic null, `account` dahil, `idempotency_key` hariç. Aynı anahtar + aynı hash → mevcut job 200 + header; farklı hash → 409. `POST .../retry` de aynı mekanizmayı kullanır (ikinci retry çağrısı 200 replay).
7. **Retry:** yalnızca `failed`/`canceled`; yeni job `kind/account/request/request_hash` kaynaktan aynen; `idempotency_key = gövdedeki değer veya "retry:<kaynak_job_id>"`; yeni job kuyruğa girer. Dosya silindiyse retry job'ı `failed` + `FILE_NOT_FOUND` olur.
8. **Cancel:** `queued` → atomik `UPDATE ... WHERE status='queued'` ile anında `canceled` + `error=CANCELED` (`retryable=false`). Aktif job → `cancel_event`; worker yeni parça başlatmaz, uçuştaki parçaların yanıtını bekler, flood/backoff uykusu iptal edilebilir; `sending` öncesi bayrak kontrol edilir → mesaj gönderilmez; `result=null`. Terminal job → 409 `JOB_NOT_CANCELABLE`. Aktif cancel yanıtı o anki job'ı döner (`uploading`/`running`), terminal duruma worker geçirir (tipik <0.2–2 sn; flood uykusundaysa anında).
9. **Progress:** upload'da engine her parça/flood/retry'de snapshot üretir; worker DB'ye en fazla 0.4 sn'de bir yazar (final her zaman). Alanlar: `bytes_done,bytes_total,percent,speed_mb_s,parts_done,parts_total,in_flight,elapsed_s,flood_waits,retries`. `speed_mb_s` son ~2 sn penceresi (burst'lerde yüksek görünebilir); `result.avg_mb_s` = toplam boyut / `upload_seconds` (genel ortalama). **Terminal `canceled`/`failed`/`SERVER_RESTARTED` yazımında `progress` son bilinen snapshot + `in_flight:0` ile yazılır** (bayat in_flight yok). `send_message` job'larında progress sıfırlarla durur.
10. **Durum makinesi:** upload `queued→running→uploading→sending→done` (dry_run'da `sending` yok); `send_message` `queued→running→done`; hata `failed`; cancel `canceled`. `send_message` için `sending` durumu kullanılmaz (sözleşme §4.5).
11. **Hesap başına eşzamanlılık:** `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT` (vars. 1) işçi task/hesap; fazlası `queued` FIFO bekler. Kuyruk `asyncio.Queue`; job kuyruktan çıkınca `queued` değilse atlanır.
12. **Restart kurtarma:** startup'ta `running/uploading/sending` → `failed` + `error={code:"SERVER_RESTARTED",retryable:true}`; `queued` job'lar oluşturulma sırasıyla yeniden planlanır; config'de olmayan hesabın queued job'ı `failed` + `ACCOUNT_UNKNOWN`. Graceful shutdown'da worker task'ları iptal edilir → aktif job `failed` + `SERVER_RESTARTED`; kuyruktaki `queued` job'lar DB'de kalır, sonraki açılışta planlanır. Test: kopya DB + ayrı port (8098) ile doğrulandı (ana server/session etkilenmedi).
13. **Upload motoru:** tek `TelegramClient` (hesap başına, lazy, `asyncio.Lock`), `flood_sleep_threshold=0` (flood yönetimi bizde); `concurrency` işçi + `asyncio.Semaphore(concurrency)`; 512 KiB varsayılan (128/256/512); >10 MiB `SaveBigFilePartRequest` + `InputFileBig`, ≤10 MiB `SaveFilePartRequest` + MD5 + `InputFile`; `file_id = telethon.helpers.generate_random_long()`; parça okuma `os.pread` + `run_in_executor`; `saveFilePart` False → tekrar; flood: `seconds <= TGAPI_MAX_FLOOD_WAIT_S` ise `seconds+1` uyu + aynı parça (toplam 6 deneme), sınır aşılırsa `FLOOD_WAIT` (job failed, retryable); bağlantı/RPC hatası: 2,4,8... sn backoff (6 deneme) → `UPLOAD_FAILED` (retryable); `FLOOD_PREMIUM_WAIT` de `flood_waits`'e sayılır; `cryptg` yoksa uyarı logu (hata değil); `aes_backend()` health'te.
14. **Doğrulama (`result`):** `verification.size_ok = (msg.document.size == local_size)`; `remote_size`; `reply_to`; `topic_ok`; `document.{id,size,mime_type,name,has_video_attribute,has_thumbnail}` (`name` `DocumentAttributeFilename`'dan; `has_thumbnail` = uzak `doc.thumbs` dolu mu); `chat_id` = `msg.chat_id`; `avg_mb_s` upload süresine göre; `total_seconds = upload+send`.
15. **`GET /v1/jobs` sıralaması:** `created_at DESC, rowid DESC` (en yeni önce; aynı saniyedeki job'larda son eklenen önce). `count` = bu sayfadaki öğe sayısı; `total` = filtreye uyan toplam. `limit`/`offset` ek alanlar.
16. **Zaman damgaları:** ISO-8601 UTC, saniye hassasiyetli (`2026-12-15T23:05:08Z`). `started_at` job `running`'e geçince, `finished_at` terminalde dolar.
17. **Health `jobs`:** yalnızca 5 anahtar: `queued`, `running` (= `running`+`uploading`+`sending` aktif toplam), `done`, `failed`, `canceled`.
18. **Auth:** `X-API-Key` veya `Authorization: Bearer`; ikisi de varsa herhangi biri geçerliyse kabul; `hmac.compare_digest`; anahtar yok/yanlış → 401 `UNAUTHORIZED`; yetkisiz istek gövdesi doğrulanmadan 401 döner.
19. **OpenAPI:** `components.securitySchemes`: `ApiKeyAuth` (apiKey, header `X-API-Key`), `BearerAuth` (http bearer); `/v1/health` → `security: []`; diğer 12 operation → `security: [{"ApiKeyAuth": []}, {"BearerAuth": []}]`; tipli response modelleri (31 schema); `/docs`, `/redoc` açık. (`app.openapi` custom; `get_openapi` + health `security: []`.)
20. **Silme yok:** `tgapi/` ve `scripts/` içinde `delete_messages`/`DeleteMessages`/`DeleteChat` çağrısı yok (yalnızca doküman/uyarı metinlerinde geçer). Hiçbir silme ucu yok.
21. **Loglama/gizlilik:** API key, session içeriği, telefon numarası loglanmaz; Telethon logger'ları `WARNING`'a kısılır; `request_id` hata loglarında; access log yalnızca yol/metot/status. `GET /v1/accounts` session dosya yolunu döner (sözleşme: sır değil). `data/server.log`'da `tgapi_<...>` anahtar deseni yok (doğrulandı).

## 4. Doğrulama sonuçları (kendi çalıştırdıklarım)

### 4.1 `scripts/smoke_test.py` (HTTP tabanlı, 02:13 koşusu)

```
.venv/bin/python scripts/smoke_test.py
SONUÇ: 211 geçti, 0 başarısız, 0 atlandı | süre 21.6s
```
Kapsam: health; auth 401 (anahtarsız/yanlış anahtar/yanlış Bearer) + Bearer 200; accounts + profil (`premium=false`, `dc_id=4`, `max_parts=4000`, `max_file_bytes=2097152000`, telefon yok) + bilinmeyen hesap 404; path güvenliği (`/etc/passwd` 403, `/home/.../../../etc/passwd` 403, göreli 422, olmayan 400, dizin 422, boş 422); `as=video`+metin 400 `VIDEO_METADATA_FAILED`; bilinmeyen yol/job 404; `status=bogus`/`limit=0` 422; dry-run 64 MiB c=8 (128 parça, `avg_mb_s≈17–18`, flood/retry sayaçları, progress alanları, replay 200 + `X-Idempotent-Replay`, conflict 409, dry-run mesaj göndermez); gerçek 1 KB dosya `me`'ye (`message_id`, `size_ok=true`, `document.size=local_size`, `GET /v1/messages?chat=me` ile görünür); `send_message` `me`'ye (`message_id`, metin listelemede); video mp4 (`as=auto` → `has_video_attribute=true`, `has_thumbnail=true`, `mime=video/mp4`, listede `media.type=video`; `as=document` → `has_video_attribute=false`); cancel (queued → anında `canceled` + `CANCELED` + `result=null`; aktif upload → `canceled`, `in_flight=0`), retry (202 yeni job, `retry:<kaynak>`, replay 200, aynı request), terminal job'lar 409; wait timeout (`timed_out=true`, iş failed olmaz, sonra cancel); jobs list/filtre/wait; OpenAPI 12 yol + securitySchemes + health `security: []` + korumalı operation security; `/docs`, `/redoc`; chats + mesaj listesi.

Ayrıca manuel doğrulamalar:
- Dry-run 64 MiB c=8: `avg_mb_s=17.32`, `upload_seconds=3.696`, `flood_waits=8`, `retries=8` (c=8'de ara sıra 2 sn'lik flood; başarıyla beklendi). 96 MiB c=8: ~18 MB/s; 48 MiB c=8: ~17–18 MB/s.
- Cancel aktif: `bytes_done=23068672` iken cancel → 27.7 MB'da `canceled`, `progress.in_flight=0`, `parts_done=53`, `elapsed_s=0.46`; cancel→terminal ~0.19 sn.
- Restart kurtarma (kopya DB, port 8098): `uploading` + `sending` job'lar `failed` + `SERVER_RESTARTED` (`retryable=true`), `queued` job yeniden planlandı (dosyası olmayan test job'ı `FILE_NOT_FOUND` ile bitti; Telegram'a dokunulmadı), retry failed job → 202 → `failed FILE_NOT_FOUND`; ikinci süreç kapatıldı.
- `POST /v1/jobs/{id}/retry` gövdesiz (Content-Type'sız) → 202 çalışıyor; `{}` gövde → 202; ikinci çağrı → 200 replay.
- `GET /v1/jobs?account=yok` → 200 `{items:[],count:0,total:0}`; `GET /v1/chats/olmayan_kullanici_xyz` → 400 `TARGET_INVALID`.
- `X-Request-ID: qa-test-123` → yanıt başlığı ve `request_id` aynı; `bad id!` → `req_<8hex>` üretildi.
- `data/tmp` gönderim sonrası boş (üretilen kapaklar temizleniyor); `data/server.log`'da API anahtarı yok.

### 4.2 Saved Messages'e bırakılan test mesajları (silinmedi — kural)

api-backend testleri (küçük, ≤2 MiB): **444, 445, 446, 447, 448–451, 461–464** civarı (bir kısmı api-qa testleriyle iç içe). Silme yapılmadı; Kaydedilenler'de kalabilir. Kullanılan hedefler yalnızca `me`; başka sohbet/kanala mesaj gönderilmedi. `a` hesabı hiç kullanılmadı.

## 5. Bilinen eksikler / riskler / notlar

1. **`a` hesabı:** config'de tanımlı; server hesabı listeler ama hiç bağlanmadı/test edilmedi. Testler `a` kullanmamalı. `GET /v1/accounts/a` veya `account:"a"` çağrısı o session'a bağlanır (kural gereği yapılmadı).
2. **Tek süreç / tek session:** uvicorn 1 worker; aynı `test` session'ı başka süreçle açılmamalı. `arastirma/ornek_hizli_yukle.py` vb. server ayaktayken çalıştırılmamalı. Çoklu worker desteklenmez (SQLite + kuyruk tek süreç varsayımı).
3. **Forum `topic`:** gerçek gönderim yalnızca `me`'ye yapıldığı için gerçek forum konusuna gönderim E2E test edilmedi; `topic`/`reply_to`/`topic_ok` mantığı kodda ve `build_upload_result`'ta mevcut. `me` + `topic` gerçek gönderimde Telegram hatası verebilir (Saved Messages'ta topic yok) — test etmeyin.
4. **`has_thumbnail`:** `as=document` + mp4 veya `thumbnail=none` durumunda Telegram sunucusu `video/mp4` belgeye kendi önizlemesini ekleyebilir; `has_thumbnail` uzak dokümanı yansıttığı için `true` görülebilir. Backend'in kapak göndermediği `prepare_media(thumbnail_mode="none").thumb is None` ile doğrulanır (api-qa P3/ortam notu).
5. **Flood davranışı:** c=8'de 64 MiB yüklemede 8× 2 sn flood görülebildi (hesap/DC yoğunluğu); motor bekleyip tekrar deniyor, `avg_mb_s` yine ~17–18 MB/s. `speed_mb_s` anlık 2 sn penceresi olduğundan 70+ MB/s gibi spike gösterebilir; `result.avg_mb_s` genel ortalamadır. Uzun flood (>120 sn) `FLOOD_WAIT` (job failed, retryable) ile biter; E2E tetiklenmedi (gerçek uzun flood gelmedi), birim mantığı mevcut.
6. **`as=video` + `duration`:** `DocumentAttributeVideo.duration` tam sayı saniyeye yuvarlanır (kısa videoda 0 olabilir; Telegram kabul etti). `supports_streaming` attribute'a ve `send_file`'a geçirilir.
7. **`thumbnail` açık yolu + `as=document`:** açıkça verilen kapak dokümana eklenir (auto değilse üretilmez).
8. **`GET /v1/messages` `text`:** ham `msg.message` (caption dahil), entity/format dönüşümü yok; `parse_mode` uygulanmaz. `media.type` `DocumentAttributeVideo`'ya göre `video`/`document`; ses/özel belgeler `document`.
9. **`idempotency` + dry-run:** `dry_run=true` iken `target`/`topic` normalize edilip `null` yapıldığı için aynı anahtarla `target` farklı iki dry-run isteği aynı hash'e düşer (dry-run'da hedef anlamsız olduğundan bilinçli). `idempotency_key` gövdede yoksa replay yok.
10. **`GET /v1/jobs` bilinmeyen `account`:** 200 boş (hata değil) — api-qa kabul etti. `/v1/chats` ve `/v1/messages` bilinmeyen hesapta 404 `ACCOUNT_UNKNOWN`.
11. **`GET /v1/messages` `chat` zorunlu** (sözleşme tablosunda `chat=` vardı; eksikse 422 `VALIDATION_ERROR`). api-docs istemcisi `--chat` zorunlu yaptı.
12. **Session dosyası yazılabilir olmalı:** Telethon SQLite session; aynı session'ı iki süreç açarsa kilit/`AUTH_KEY_DUPLICATED` riski. Sunucu `test` session'ını tek başına kullanır.
13. **`POST /v1/uploads` senkron maliyet:** ilk istekte `get_me`/bağlanma (~0.5 sn) + hedef çözümleme; sonrası önbellekli. `as=video`'da ek `ffprobe` (~50–150 ms). Dry-run'da hedef çözümlenmez.
14. **`SERVER_RESTARTED` job'ların retry'ı:** worker restart sonrası failed job'lar retry edilebilir; dosya hâlâ yerindeyse yeniden yüklenir (gerçek gönderimde yeni mesaj oluşur).
15. **Veri dizini:** `data/` runtime; `tgapi.sqlite3`, `server.log`, `server.pid`, `tmp/`; `.gitignore` kapsamı root'ta. DB şeması `jobs` tablosu + unique index; migration yok (v0.1).
16. **Testler:** `tests/**` api-qa'ya ait; backend kendi smoke'unu `scripts/smoke_test.py` ile çalıştırır. QA paketi `tests/QA-RAPORU.md`'de.

## 6. Hızlı komutlar

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
set -a; . ./.env; set +a

# health
curl -s http://127.0.0.1:8099/v1/health | .venv/bin/python -m json.tool

# smoke (yalnızca test hesabı, yalnızca me, silme yok; /tmp dosyaları temizlenir)
.venv/bin/python scripts/smoke_test.py                 # tam (≈20 sn; 64 MiB dry-run + gerçek küçük dosya/video/mesaj)
.venv/bin/python scripts/smoke_test.py --skip-large --skip-video   # hızlı
.venv/bin/python scripts/smoke_test.py --large-mb 128 --keep-files # büyük dry-run, /tmp dosyalarını koru

# örnek dry-run
truncate -s 64M /tmp/tgapi_64m.bin
curl -s -H "X-API-Key: $TGAPI_API_KEY" -H 'Content-Type: application/json' \
  -d '{"account":"test","file_path":"/tmp/tgapi_64m.bin","dry_run":true,"concurrency":8}' \
  http://127.0.0.1:8099/v1/uploads
# → 202 job.id; sonra:
curl -s -H "X-API-Key: $TGAPI_API_KEY" "http://127.0.0.1:8099/v1/jobs/<job_id>/wait?timeout_seconds=60"
rm -f /tmp/tgapi_64m.bin

# durdurma / yeniden başlatma
kill "$(cat data/server.pid)"; sleep 1.5
(nohup bash run.sh >> data/server.log 2>&1 & echo $! > data/server.pid); sleep 3.5
curl -s -o /dev/null -w 'health HTTP %{http_code}\n' http://127.0.0.1:8099/v1/health

# log
tail -f data/server.log
```

## 7. api-qa ile koordinasyon özeti

- OpenAPI güvenlik şeması (`ApiKeyAuth`+`BearerAuth`, health `security: []`) eklendi (QA P1 → düzeltildi/doğrulandı).
- `GET /v1/messages` `media` her zaman nesne + `document.mime` (+`mime_type`) (QA P2 → düzeltildi/doğrulandı).
- `canceled`/`failed` job'da `progress.in_flight=0` + son snapshot yazımı (QA P2 → düzeltildi: `tgapi/worker.py`; canlıda doğrulandı).
- `as=document`+mp4 `has_thumbnail=true` → Telegram sunucu tarafı önizleme; backend thumb göndermiyor (QA P3/ortam notu olarak raporlanıyor; ek aksiyon yok).
- `GET /v1/jobs?account=olmayan` → 200 boş; chats/messages → 404 `ACCOUNT_UNKNOWN` (QA kabul etti).
- `_row_to_job` `request_hash` eksikliği (idempotency replay 500) 02:05'te düzeltildi; replay/conflict/retry/cancel canlıda doğrulandı.
