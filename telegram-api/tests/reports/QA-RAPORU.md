# TG AI Panel — QA Raporu

- **Ürün / sözleşme:** TG AI Panel v0.1.0 — `CONTRACT.md` (tek doğruluk kaynağı)
- **QA sahibi:** `api-qa` (write scope: `tests/**`)
- **Tarih:** 2026-12-16 02:04–02:22 (yerel, UTC+3) / 2026-12-15 23:04–23:22 UTC
- **Sonuç (final tam koşu):** **241 passed, 1 skipped, 0 failed** — `tests/logs/final_run4.log` (60.74 s)
- **Açık P0/P1/P2 bulgu:** **yok** (4 bulgu bulundu; üçü backend tarafından aynı oturumda düzeltildi ve QA tarafından canlı doğrulandı, biri kalıcı testle kapsandı). Ayrıntı: §4.

---

## 1. Ortam

| Bileşen | Değer |
|---|---|
| Çalışma dizini | `/home/claudecodexsever/Projeler/3/telegram-api` |
| API | `http://127.0.0.1:8099` (backend'in bıraktığı sunucu; QA yeni sunucu başlatmadı) |
| Sunucu PID | `1261844` (`data/server.pid`), son restart 02:11:50 (backend, `worker.py` düzeltmesi için) |
| API anahtarı | `.env` → `TGAPI_API_KEY` (raporda paylaşılmaz; testler env veya `.env`'den okur) |
| Hesap | Yalnızca `test` (varsayılan); `a` hesabı **hiç kullanılmadı** (ne bağlantı ne gönderim; yalnızca listelerde adı görünür) |
| Gerçek gönderim hedefi | Yalnızca `me` (Kaydedilenler) |
| Silme | **Hiçbir silme çağrısı yapılmadı**; API'de silme ucu yok (openapi'de DELETE operasyonu yok, `DELETE /v1/jobs/{id}` → 405) |
| Python | 3.10.12 (`.venv/bin/python`) |
| Paketler | fastapi 0.162.5, uvicorn 0.54.0, telethon 1.46.0, cryptg (etkin; `health.aes_backend="cryptg"`), httpx 0.29.0, pytest 9.2.0 |
| Medya araçları | ffmpeg / ffprobe 4.4.2 (küçük mp4 üretimi + video metadata/kapak) |
| OS | Linux 5.15.0-203-generic |
| İzinli kökler | `TGAPI_ALLOWED_ROOTS=/home/claudecodexsever:/tmp`; büyük test dosyaları `/tmp/tgapi_qa_<token>/` altında sparse üretildi, koşu sonunda silindi |
| DB | `data/tgapi.sqlite3` (SQLite/WAL); `data/server.log` |

Sunucu durumu (rapor sonu): `/v1/health` 200, `status=ok`, `version=0.1.0`, `aes_backend=cryptg`, `uptime_s≈483`, `jobs={queued:0, running:0, done:154, failed:7, canceled:33}` (bu sayılar backend smoke + QA + api-docs dry-run koşularının toplamı; QA'nın `qa0216` token'lı job sayısı 119).

---

## 2. Çalıştırma

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
.venv/bin/python -m pytest tests -q
```

- Canlı sunucu gerekir; `/v1/health` yanıt vermezse entegrasyon testleri **skip** olur (unit testler yine çalışır). Bekleme süresi: `TGAPI_WAIT_S` (vars. 8 sn).
- Env: `TGAPI_TEST_URL` (vars. `http://127.0.0.1:8099`), `TGAPI_API_KEY` (yoksa `.env`), `TGAPI_QA_TOKEN` (mesaj/caption token'ı; vars. otomatik `qa<...>`), `TGAPI_ALLOW_RESTART=1` (yalnızca root onaylı restart testi için; varsayılan kapalı).
- Bu raporun final koşusu: `TGAPI_QA_TOKEN=qa0216 TGAPI_WAIT_S=10 .venv/bin/python -m pytest tests -q` (komutun kendisi aynı; `TGAPI_QA_TOKEN` yalnızca mesaj etiketini sabitler).
- Sunucu gerektirmeyen kısım: `pytest tests/test_unit_*.py -q` (110 test; Telegram'sız, ~6 sn).
- MCP: `tests/test_mcp.py` `mcp_server.py`'yi stdio alt süreç olarak başlatır; `mcp_server.py` yoksa skip.

### Test dosyaları ve sayıları (toplam 242 test)

| Dosya | Test | Ne doğrular |
|---|---|---|
| `tests/conftest.py` | — | `base_url`, `api_key`, `api` (X-API-Key), `bearer` (Bearer), `http` (anahtarsız), `server_ready` (yoksa skip), `run_token`, `/tmp` dosya üreticileri (`make_file`, `make_empty_file`, `make_sparse_file`, `make_mp4`, `make_garbage_mp4`) |
| `tests/qa_helpers.py` | — | zarf doğrulayıcıları (`assert_ok`, `assert_error`, `assert_job_shape`, `assert_progress_shape`), `wait_job`, `wait_idle`, mesaj listeleme/token yardımcıları |
| `tests/test_unit_upload_engine.py` | 52 | Fake client ile 512 KiB parça sayısı/ceil, `SaveFilePartRequest`/`SaveBigFilePartRequest`, `InputFile`+MD5 / `InputFileBig`, bayt bütünlüğü (SHA-256), concurrency/in-flight, progress, dry_run, cancel (başlangıç/orta/flood uykusu), FloodWait/FloodPremiumWait retry + 6 deneme + `max_flood_wait_s`, `saveFilePart False` tekrarı, bağlantı/RPC hataları + backoff + `UPLOAD_FAILED`, argüman/dosya hata yolları, `send_uploaded` kwarg'ları, `prepare_media` (as/thumbnail, ffprobe/ffmpeg, VIDEO_METADATA_FAILED, PATH_NOT_ALLOWED), AES arka ucu |
| `tests/test_unit_paths_auth_config.py` | 37 | `paths`: izinli kök, `/etc/passwd`, traversal, symlink kaçışı, olmayan dosya, dizin, boş dosya, relative, prefix tuzağı, thumbnail; `auth`: anahtar çıkarma (X-API-Key/Bearer), `verify_api_key`, `sanitize_request_id`, `generate_request_id`, `require_api_key` 401; `config`: env > `.env` > varsayılan, kümeler, anahtar üretimi/`data/api_key` 0600 |
| `tests/test_unit_db.py` | 21 | `Database`: CRUD, `public_job` iç alan sızdırmaz, benzersiz idempotency indeksi, `create_or_get_job` replay/çakışma/kapsam, eşzamanlı 8 thread tek job, `try_start_job`, `cancel_queued`, `finish_job`, `recover_on_startup` (running/uploading/sending → failed+SERVER_RESTARTED; queued korunur), filtreler/sıralama/sayfalama, yeniden açılışta kalıcılık |
| `tests/test_api_health_auth.py` | 27 | `/v1/health` anahtarsız 200 + zarf/alanlar + `cryptg`, custom `X-Request-ID` yankısı, güvensiz ID temizliği, 12 korumalı uçta anahtarsız 401 `UNAUTHORIZED`, yanlış X-API-Key/Bearer 401, X-API-Key ve Bearer ile 200, `accounts` list/detay (telefon yok, `max_file_bytes=max_parts*512*1024`), bilinmeyen hesap 404 `ACCOUNT_UNKNOWN` (accounts/chats/messages; jobs DB filtresi) |
| `tests/test_api_errors.py` | 27 | `/openapi.json` geçerli + 12 yol/13 operasyon + `ApiKeyAuth`/`BearerAuth` + `/v1/health security:[]` + diğer op'lar OR security + DELETE operasyonu yok; `/docs`, `/redoc` anahtarsız 200; bilinmeyen yol 404 zarfı; 7 metot hatası 405 zarfı; hata yanıtında request_id yankısı; path güvenliği (`/etc/passwd`, traversal, symlink kaçışı, izin dışı, olmayan, dizin, relative, boş dosya, thumbnail `/etc/hostname`) — hepsi `dry_run=true` ile (sızıntı riski yok) |
| `tests/test_api_reads.py` | 14 | `/v1/chats` listesi/limit/`count`/`query`, `/v1/chats/me`, bilinmeyen sohbet 400 `TARGET_INVALID`, `/v1/messages` listesi + media şekli (her öğede `media:{type,document,has_photo}`, `document.mime`), `limit`/`offset_id`, `limit` 0/1000 → 422, `chat` zorunlu 422, bilinmeyen chat/hesap |
| `tests/test_api_uploads.py` | 33 | Upload doğrulamaları (target yok, boş target, topic+target yok, part_size 64/1024/0/513/-128, concurrency 0/33/-1/100, `as`/`parse_mode` geçersiz, 129 karakter anahtar, hesap yok, topic tipi, boş/relative/dizin dosya, `FILE_TOO_LARGE` sınır simülasyonu); dry-run topic+caption target'sız; part_size 128 (8 parça); **64 MiB dry-run c=8 hız testi**; idempotency (aynı gövde → 200 replay + `X-Idempotent-Replay: true`, farklı gövde → 409 `IDEMPOTENCY_CONFLICT`); `/wait` kısa timeout/terminal; jobs filtreleri (`status`/`kind`/`account`/`limit`/`offset` + 0/101/-1 → 422); cancel (çalışırken + kuyrukta) ve retry (canceled → yeni job + `retry:<id>` anahtarı; failed → yeni job; done → 409 `JOB_NOT_CANCELABLE`/`JOB_NOT_RETRYABLE`; retry ikinci kez → 200 replay); eşzamanlı 2 upload (ikinci `queued`, A bitmeden başlamaz); bilinmeyen job 404 |
| `tests/test_api_media.py` | 12 | **Gerçek gönderimler (yalnızca `test` → `me`)**: küçük `.bin` (2048 B, unicode caption, `verification.size_ok=true`, mesaj listede), mp4 `as=auto` ve `as=video` (`has_video_attribute=true`, `has_thumbnail=true`, `media.type="video"`), mp4 `as=document`+`thumbnail=none` (uzun unicode caption 819 karakter; `has_video_attribute=false`, `media.type="document"`), bozuk mp4 `as=video` → 400 `VIDEO_METADATA_FAILED` (mesaj yok), `send_message` unicode + 2216 karakter + idempotency (replay 200 / çakışma 409; tek mesaj), send_message doğrulamaları (target/text/parse_mode/topic/hesap/geçersiz hedef) |
| `tests/test_api_resilience.py` | 3 | Job'un SQLite `jobs` tablosuna kalıcı yazımı + `request_hash` sha256 + `result`/idempotency alanları (canlı DB read-only); iptal/tamamlanmış job'un silinmemesi, `DELETE /v1/jobs/{id}` → 405; restart kalıcılığı testi (varsayılan **skip**, §5) |
| `tests/test_mcp.py` | 16 | `mcp_server.py` stdio: `initialize` (protocolVersion yankısı, serverInfo, capabilities.tools), `notifications/initialized`, `ping`, `tools/list` (tam 8 araç + JSON Schema + zorunlu alanlar), `tg_health` (status ok, cryptg), `tg_list_accounts`, `tg_get_messages`, bilinmeyen job → `isError=true` + `NOT_FOUND`, bilinmeyen araç, 5 eksik parametre kombinasyonu, geçersiz argüman tipi, olmayan dosya (job/mesaj oluşmaz), `examples/mcp_test.py` (21 kontrol) subprocess olarak |
| **Toplam** | **242** | 241 passed + 1 skipped |

---

## 3. Sonuçlar

### 3.1 Final tam koşu (definitive)

```
tests/logs/final_run4.log
241 passed, 1 skipped, 1 warning in 60.74s (0:01:00)   [exit 0]
```

- Tek skip: `test_api_resilience.py::test_restart_persistence` — "server restart testi atlandı: server'ı durdurmak backend/root koordinasyonu gerektirir (CONTRACT §7; QA yeni server başlatmaz)". Bkz. §5.
- Tek warning: fastapi/opentelemetry `DeprecationWarning` (paket kaynaklı; ürünle ilgisiz).
- Koşu sırasında `me`'de QA dışı yeni mesaj oluşmadı (yabancı mesaj uyarısı yok); tüm "dry-run/cancel sonrası mesaj oluşmadı" kontrolleri hem token hem max-id kıyasıyla temiz geçti.
- Koşu sırasında sunucu logunda yeni `ERROR`/`Traceback` yok (tek ERROR'lar 02:05'teki düzeltilmiş P0'a aittir; bkz. §4.1).

### 3.2 Ölçümler — dry-run hız (kabul kriteri §8.3)

`test_dry_run_64mib_speed_c8`: 64 MiB sparse dosya, `part_size_kb=512` (128 parça), `concurrency=8`, `dry_run=true`, hedef yok. Sonuç `done`, `result.dry_run=true`, `message_id` yok, `verification` yok, `me`'de yeni mesaj yok.

| Koşu | 64 MiB job | `parts` | `bytes` | `upload_seconds` | `avg_mb_s` | `flood_waits` / `retries` | Sonuç |
|---|---|---|---|---|---|---|---|
| final (run4) | `job_6a77cd001180` | 128 | 67.108.864 | 4.519 | **14.16** | 8 / 8 | ≥ 5 ✓ |
| run3 | `job_9db3fce6610b` | 128 | 67.108.864 | 3.228 | **19.83** | 0 / 0 | ≥ 5 ✓ |
| run2 | `job_38b011e701bf` | 128 | 67.108.864 | 4.249 | **15.06** | 0 / 0 | ≥ 5 ✓ |
| run1 | `job_8c578d77c454` | 128 | 67.108.864 | 2.972 | **21.53** | 0 / 0 | ≥ 5 ✓ |

- Tüm 64 MiB koşuları **14.16–21.53 MB/s** (eşik 5 MB/s; beklenti ~15–20). `avg_mb_s = bytes / upload_seconds` tutarlılığı test içinde ±%25 aralıkla doğrulanır.
- `progress`: başlangıçta `bytes_total=67108864`, `parts_total=128`; ara anlık görüntülerde `0 < bytes_done < bytes_total` (gerçekten güncelleniyor), `in_flight ≤ 8` (en az 1), `bytes_done` monoton; terminalde `bytes_done=bytes_total`, `parts_done=parts_total=128`, `percent=100.0`, `in_flight=0`, `elapsed_s>0`; `progress.flood_waits/retries == result.*`.
- **Flood gözlemi:** Yoğun tekrarlı QA koşularında (aynı hesaptan ardışık 64–96 MiB dry-run'lar) test hesabı Telegram `FloodWait` uyguladı; motor 1 sn+ bekleyip aynı parçayı tekrar denedi, işler yine `done` oldu (`flood_waits` 2–16, `retries` eşit). final koşusunda 64 MiB: 8 flood → 14.16 MB/s; 96 MiB cancel/retry: 16 flood → 14.82 MB/s; 48 MiB: 8 flood → 14.38–15.09 MB/s. Bu, §5 flood/retry davranışının canlı kanıtıdır; hepsi `avg_mb_s ≥ 5` eşiğini korudu.
- Diğer ölçümler (final koşu, dry-run): 96 MiB (192 parça, c=8) retry: 6.476 s → 14.82 MB/s; 48 MiB (96 parça): 3.181–3.337 s → 14.38–15.09 MB/s; 32 MiB (64 parça): 2.618–3.537 s → 9.05–12.22 MB/s; 1 MiB (2 parça): 0.052–0.116 s → 8.63–19.09 MB/s.
- `wait` testindeki 256 B dosya: 1 flood (0.4 sn+) → `avg_mb_s=0.0` (çok küçük dosyada yuvarlama; hız iddiası yok, test bunu kontrol etmez).

### 3.3 Gerçek gönderimler (`test` → `me`)

| Test | Mesaj | Doğrulanan |
|---|---|---|
| `test_real_small_file_to_me` | 2048 B `.bin`, caption `TGAPI QA qa0216-small — unicode: Ğüşiöç İı 日本語 🚀📦` | `message_id`, `verification.size_ok=true`, `remote_size=2048`, `local_size=2048`, `has_video_attribute=false`, `has_thumbnail=false`, `media.type="document"`, mesaj `me` listesinde (id eşleşir, caption/unicode korunur), tek mesaj |
| `test_video_auto_video_attribute_and_thumbnail` | `clip.mp4` (5390 B, ffmpeg testsrc 160×120 1 sn), `as=auto`, `thumbnail=auto` | `has_video_attribute=true`, `has_thumbnail=true`, `mime_type=video/mp4`, `verification.size_ok=true`, `media.type="video"` |
| `test_video_as_video_attribute_and_thumbnail` | aynı mp4, `as=video`, `thumbnail=auto`, `supports_streaming=true` | `has_video_attribute=true`, `has_thumbnail=true`, `media.type="video"` |
| `test_video_as_document_no_video_attribute_long_unicode_caption` | aynı mp4, `as=document`, `thumbnail=none`, 819 karakter unicode caption (`TGAPI QA qa0216-video-doc …`) | `has_video_attribute=false`, `media.type="document"`, caption tam ve unicode korunmuş (≥700 karakter); `has_thumbnail=true` (Telegram sunucu tarafı otomatik önizleme — bkz. §4.5) |
| `test_send_message_me_unicode_long_and_idempotency` | metin: `TGAPI QA qa0216-send` + Türkçe/日本語/العربية/emoji + 2216 karakter, `idempotency_key` | 202 → replay aynı gövde **200** + `X-Idempotent-Replay: true` + aynı job id; farklı gövde **409** `IDEMPOTENCY_CONFLICT`; `result.message_id/chat_id/topic=null/date/reply_to=null`; mesaj `me`'de bulunur, tüm unicode parçalar ve `SON` sonu korunur, `media.type=null`, `media.document=null`; **yalnızca 1 QA mesajı** oluşur |
| `test_garbage_mp4_as_video_rejected` | bozuk `.mp4` + `as=video` | Senkron **400** `VIDEO_METADATA_FAILED` (zarf), `me`'ye mesaj yok (backend bu davranışı 02:10'da netleştirdi: as=video geçersiz video → job oluşmaz) |
| send_message doğrulamaları | — | target yok / text yok / boş text → 400/422; `parse_mode="markdown"` → 422; topic+target yok → 400/422; bilinmeyen hesap 404; geçersiz hedef → 400 `TARGET_INVALID`, `me`'ye mesaj yok |

Tüm gerçek upload sonuçlarında: `message_id>0`, `chat_id`, `topic=null`, `topic_ok=null`, `reply_to=null`, `local_size`, `verification.size_ok=true`, `upload_seconds/send_seconds/total_seconds/avg_mb_s/flood_waits/retries` dolu; `doc.size == local_size`; mesaj `me` listesinde `id == message_id` ile bulunur.

### 3.4 Güvenlik / hata zarfı / kenar durumlar

- **Auth:** 12 korumalı uçta anahtarsız → 401 `UNAUTHORIZED` (`ok=false`, `error.code/message/retryable=false`, `request_id`, `X-Request-ID` başlığı = gövde); yanlış X-API-Key / yanlış Bearer → 401; doğru X-API-Key ve Bearer → 200/202. `/v1/health`, `/docs`, `/redoc`, `/openapi.json` anahtarsız.
- **Path güvenliği** (hepsi `dry_run=true`, sızıntı yok): `/etc/passwd` → 403 `PATH_NOT_ALLOWED`; `/tmp/…/../../../../etc/passwd` → 403 `PATH_NOT_ALLOWED`; izinli kökte `/etc/passwd`'e symlink → 403; `/etc/hostname` → 403; thumbnail `/etc/hostname` → 403; olmayan dosya → 400 `FILE_NOT_FOUND`; dizin → 422 `VALIDATION_ERROR`; boş dosya → 422; relative → 422.
- **`FILE_TOO_LARGE`:** hesap profilinden `max_parts` (4000) alınıp `(max_parts+1)*512 KiB` sparse dosya üretildi; 400 `FILE_TOO_LARGE`, `retryable=false`, mesaj max bayt/part/hesap tipi bilgisi içeriyor, hiçbir parça yüklenmiyor.
- **Zarf:** test edilen tüm hata yanıtlarında `ok=false`, `error.code`, `error.message`, `error.retryable` (bool), `details` (varsa dict), `request_id`; `request_id` başlıkla aynı. FastAPI varsayılan `{"detail": …}` gövdesi hiçbir yerde görülmedi (404/405/422/401 dahil).
- **OpenAPI:** 3.x, `info.version=0.1.0`, 12 path / 13 operasyon; `components.securitySchemes={ApiKeyAuth, BearerAuth}`; `/v1/health security:[]`, diğer 12 operasyon `[{"ApiKeyAuth":[]},{"BearerAuth":[]}]`; hiçbir yerde `delete` yok. `docs/openapi.json` canlı şemayla eş (path seti, securitySchemes, info aynı).
- **Idempotency:** upload: aynı anahtar+aynı gövde → 200 aynı job + `X-Idempotent-Replay: true`; farklı caption → 409; farklı dosya → 409; send_message: aynı gövde → 200 aynı job, farklı text → 409 (tek mesaj). Retry anahtarı `retry:<kaynak_job_id>`; aynı kaynak için ikinci retry → 200 aynı retry job + replay başlığı (hem `canceled` hem `failed` kaynakta doğrulandı).
- **Cancel/retry:** 96 MiB dry-run `uploading` + `bytes_done>0` iken cancel → 200 (güncel job) → terminal `canceled`, `error.code=CANCELED`, `result=null`, `finished_at`, `progress.parts_done<parts_total`, `in_flight=0`; `me`'de yeni mesaj yok; retry → 202 yeni job (`request` aynı, `idempotency_key=retry:<id>`) → `done`, 192 parça, `in_flight=0`. Kuyrukta bekleyen job cancel → anında `canceled`, `started_at=null`, `bytes_done=0`, çalışan iş etkilenmez. `done` job: cancel → 409 `JOB_NOT_CANCELABLE`, retry → 409 `JOB_NOT_RETRYABLE`. `failed` job (dosyası silinmiş kuyruk job'ı, `FILE_NOT_FOUND`): retry → yeni job, yine failed, `in_flight=0`, mesaj yok; ikinci retry → 200 replay.
- **Eşzamanlılık:** 48 MiB A çalışırken 1 MiB B `queued`, `started_at=null`, `bytes_done=0`; A bitmeden B başlamıyor; ikisi de `done`. `wait`: `timeout_seconds=0` → 200 `{job, timed_out:true}`, job aktif; 1 sn → 200; tamamlanınca `timed_out:false`; terminal job'da anında döner (`<10 s`); `timeout_seconds=601/-1/"abc"` → 422 `VALIDATION_ERROR`.
- **Jobs listesi:** `status`/`kind`/`account` filtreleri, `limit=1/100` kabul, `limit=0/101/-5` ve `offset=-1` → 422; `data={items,count,total,limit,offset}`, `count==len(items)`, `total>=count`; `offset` sıralamayı kaydırmıyor.
- **MCP:** `examples/mcp_test.py` 21/21 geçti (alt süreç); `tests/test_mcp.py` 16/16. `initialize` protocolVersion yankısı, `ping {}`, 8 araç + şemalar, `tg_health`/`tg_list_accounts`/`tg_get_messages` başarılı; bilinmeyen araç, eksik parametre, geçersiz tip, olmayan job/dosya → `isError=true` + `ok=false` + `error.code` + `request_id`; hatalı çağrılar job/mesaj oluşturmuyor.
- **İstemci/örnekler (bonus smoke, api-docs teslimatı):** `.venv/bin/python tgapi_client.py health --json` ve `accounts --json` çalışıyor; `bash examples/curl_examples.sh` (güvenli mod: salt okunur + 32 MiB dry-run + hata örnekleri) exit 0, "Gerçek gönderim yapılmadı" (log: `tests/logs/curl_examples_safe.log`). `--send` modu QA tarafından çalıştırılmadı (gerçek gönderim testleri pytest'te ayrıca yapıldı).

---

## 4. Bulgular

> Durum özeti: **P0/P1/P2 açık bulgu yok.** Bulgular koşu sırasında `api-backend`'e iletildi; düzeltmeler aynı oturumda canlıya alındı ve QA testleriyle doğrulandı. Aşağıda her bulgu için beklenen/gerçek, kanıt ve yeniden üretim var.

### 4.1 [P0 — düzeltildi] DB `_row_to_job` `request_hash` taşımıyordu → idempotency replay/conflict ve retry'da `KeyError` (HTTP 500)

- **Beklenen:** Aynı idempotency anahtarı + aynı gövde → 200 replay; farklı gövde → 409 `IDEMPOTENCY_CONFLICT`; `retry` → 202 yeni job.
- **Gerçek (02:05 civarı):** `tgapi/db.py::Database._row_to_job` döndürdüğü sözlükte `request_hash` yoktu; `find_idempotent()` sonucu `create_or_get_job`/`main.py` içinde `existing["request_hash"]` ile karşılaştırılınca `KeyError: 'request_hash'` → 500. `worker.retry` da `source["request_hash"]` kullanıyor.
- **Kanıt:** `data/server.log` satır 23–24 ve 125–126: `2026-12-16 02:05:12 … ERROR tgapi: Beklenmedik hata [request_id=req_952af569 path=/v1/uploads]: KeyError` (2 istek). QA'nın ilk birim koşusunda `test_unit_db.py` 6 testi `KeyError: 'request_hash'` ile kırmızıydı (102 passed / 8 failed; diğer 2 kırmızı test tarafındaki cancel kurgusuydu).
- **Düzeltme:** Backend `db.py`'ye `"request_hash": row["request_hash"]` ekledi (02:05); sunucu restart edildi. QA canlı doğruladı: ilk POST 202 → replay **200** + `X-Idempotent-Replay: true`, aynı job id; farklı gövde **409** `IDEMPOTENCY_CONFLICT`; `canceled` job retry → **202** yeni job (`idempotency_key=retry:<id>`); `done` job retry → 409 `JOB_NOT_RETRYABLE`. `test_unit_db.py` 21/21 ve `test_api_uploads.py` idempotency/retry testleri geçiyor.
- **Yeniden üretim (düzeltme öncesi):** `POST /v1/uploads` `{"file_path":"/tmp/x.bin","dry_run":true,"idempotency_key":"k"}` iki kez → ikinci istek 500.

### 4.2 [P1 — düzeltildi] `/openapi.json`'da güvenlik şeması yoktu

- **Beklenen:** OpenAPI'de `components.securitySchemes` (X-API-Key ve/veya Bearer) ve korumalı `/v1/*` operasyonlarında `security`; `/v1/health` anahtarsız.
- **Gerçek (02:07):** `components` yalnızca `schemas` içeriyordu; `securitySchemes`, global `security` ve operasyon `security` yoktu. AI istemcisi auth'u şemadan çıkaramıyordu (görev kabulü: "openapi.json geçerli + /v1/* yolları + güvenlik şeması").
- **Kanıt:** `curl -s http://127.0.0.1:8099/openapi.json | python -c "…components…"` → `['schemas']`; `test_api_errors.py::test_openapi_security_scheme_and_requirements` kırmızı ("components.securitySchemes yok/boş").
- **Düzeltme (backend, 02:10):** `ApiKeyAuth` (apiKey, header `X-API-Key`) + `BearerAuth` (http bearer); `/v1/health` → `security: []`; diğer 12 operasyon → `security: [{"ApiKeyAuth":[]},{"BearerAuth":[]}]`. QA doğruladı: 12 path / 13 operasyon, şema ve operasyon security'leri mevcut, `docs/openapi.json` ile eş; test yeşil.
- **Yeniden üretim:** `curl -s http://127.0.0.1:8099/openapi.json | jq '.components.securitySchemes, .paths["/v1/uploads"].post.security'` → dolu.

### 4.3 [P2 — düzeltildi] `GET /v1/messages` yanıt şekli sözleşmeden sapıyordu (`media: null`, `document.mime_type`)

- **Beklenen (CONTRACT §4.4):** Her mesaj öğesi `{id,date,sender_id,text,reply_to,media:{type,document:{id,size,name,mime}|null,has_photo}}`; medya yoksa bile `media` nesnesi.
- **Gerçek (02:07):** Metin mesajlarında `"media": null`; belge alanı `"mime_type": "video/mp4"` (`mime` yok). Kanıt: `GET /v1/messages?chat=me&limit=100` → `id=263` (metin, `media:null`), `id=434` (`document.mime_type`); `test_api_reads.py::test_messages_list_me` kırmızı.
- **Düzeltme (backend, 02:10):** `media` her öğede nesne (`{"type": null, "document": null, "has_photo": false}` metin için); `document` = `{id,size,name,mime,mime_type}` (`mime` sözleşme alanı, `mime_type` geriye dönük ek); `type`: `video`/`document`/`photo`/`webpage`/`null`. QA doğruladı: `test_messages_media_shape_and_document_fields` + tüm media testleri (video → `type="video"`, as=document → `type="document"`, metin → `type=null`) yeşil.
- **Yeniden üretim:** `GET /v1/messages?chat=me&limit=100` yanıtındaki her öğede `media.type/document/has_photo` var; belge varsa `document.mime` var.

### 4.4 [P2 — düzeltildi] `canceled`/`failed` job'da `progress.in_flight` bayat kalıyordu (terminal durumda > 0)

- **Beklenen:** Terminal (`canceled`/`failed`) job'da `progress.in_flight == 0`, son bilinen `bytes_done/parts_done/elapsed_s` yazılmış olmalı (AI istemcisi "hâlâ uçuşta mı?" diye yanılmasın; `done` job'da zaten 0 yazılıyordu).
- **Gerçek (02:14):** 96 MiB dry-run `uploading` + `bytes_done>0` iken cancel → terminal `canceled` job'da `progress.in_flight = 7` (son yazılan ara snapshot). Kanıt: `test_cancel_running_dry_run_then_retry` kırmızı (`assert 7 == 0`); `tests/logs/run_uploads1.log`.
- **Kök neden:** `worker._run_upload` içindeki `on_progress` throttle'ı (`now - last_write >= 0.4`) engine'in son emit'ini (`in_flight=0`) yazmıyordu; `except JobCanceled:` → `finish_job(job_id, "canceled", error=CANCELED_ERROR)` `progress` vermiyordu. Aynı durum `failed`/flood yolları için de geçerliydi.
- **Düzeltme (backend, 02:10/02:11):** `worker.py` her snapshot'ı `run_progress["last"]` olarak tutuyor; `canceled`/`failed`/`flood`/`SERVER_RESTARTED` terminal yazımlarında `progress = {**last_snapshot, "in_flight": 0}`. QA doğruladı: 96 MiB cancel → `in_flight=0`, `parts_done` son ilerleme korunuyor, retry başarılı; `FILE_NOT_FOUND` failed job ve retry'ı da `in_flight=0`; `test_cancel_running_dry_run_then_retry` + `test_retry_failed_job` yeşil.
- **Yeniden üretim:** Büyük dry-run başlat → `uploading` + `bytes_done>0` iken `POST /v1/jobs/{id}/cancel` → `GET /v1/jobs/{id}` → `progress.in_flight == 0`.

### 4.5 [P3 — ortam/sözleşme notu, aksiyon yok] `as=document` + mp4 + `thumbnail=none` → `has_thumbnail=true`

- **Gözlem:** `clip.mp4` `as=document`, `thumbnail="none"` ile gönderildiğinde `has_video_attribute=false` ve `media.type="document"` (doğru), ancak `result.document.has_thumbnail=true`. Backend `thumb=None` gönderiyor (`tests/test_unit_upload_engine.py::test_prepare_media_as_video_with_thumbnail_none`: `plan.thumb is None`); Telegram sunucusu `video/mp4` belgeye kendi önizleme kapağını ekliyor. `has_thumbnail` uzak belgedeki gerçek kapak varlığını yansıttığı için yanlış değil.
- **Beklenen/gerçek:** Sözleşme `as=document` için yalnızca "video attribute yok, `force_document=True`" şartı koyuyor; `thumbnail="none"` backend'in kapak göndermemesi anlamına geliyor — bu sağlanıyor. Canlı testte `has_thumbnail` yalnızca bool tipiyle doğrulanır; `none` davranışı birim testte katı test edilir.
- **Öneri:** README/AI_KULLANIM'da "`has_thumbnail` uzak belgedeki kapak varlığıdır; Telegram mp4 belgelere otomatik kapak ekleyebilir; `thumbnail=none` backend'in kapak göndermeyeceğini garanti eder" notu (api-docs).

### 4.6 [P3 — kabul edilen davranış] `GET /v1/jobs?account=olmayan` → 200 boş liste

- `jobs` SQLite filtresidir: bilinmeyen hesap için `200 {items:[],count:0,total:0}`; `chats`/`messages` ise Telegram hesabı gerektirdiğinden `404 ACCOUNT_UNKNOWN` döner. Backend ile mutabık kalındı; testler bu davranışı doğrular (`test_account_unknown_on_protected_subresources`).

### 4.7 [P3 — test/veri notu] Eşzamanlı backend smoke testi `me`'ye mesaj bıraktı; max-id kıyası kirlendi

- Backend'in smoke testi koşu sırasında `me`'ye 4'er mesaj yazdı (id 444–451, 461–464: `TGAPI smoke test …`, `TGAPI smoke video …`; QA'ya ait değil, silinmedi).
- İlk tam koşuda (`tests/logs/final_run.log`, 238 passed / 2 failed) iki kırmızı bu yüzden oluştu:
  1. `test_wait_short_timeout_and_completion`: max-id kıyası 461–462'yi gördü (QA token'ı yok; işimizden olmadığı kesin);
  2. `test_send_message_me_unicode_long_and_idempotency`: önceki media koşusundan kalan `qa-send-qa0216` anahtarı replay edildi → sözleşmeye uygun **200** döndü, test ilk POST'ta 202 bekliyordu.
- **Test tarafı düzeltmeler:** (a) idempotency anahtarlarına `unique_id()` eklendi (`qa-send-<token>-<8hex>`, `qa-idem-<token>-<8hex>`, `qa-persist-<token>-<8hex>`); (b) "mesaj oluşmadı" kontrolü QA `run_token`'ına göre yapılır — QA işlerinin her mesajı `run_token` içerir (caption veya dosya adı); `run_token` içermeyen yeni mesajlar başka süreç kaynağı olarak uyarıyla tolere edilir, QA token'ı içeren yeni mesaj varsa test kırmızı olur; (c) `send_message` testi yalnızca QA mesaj sayısını (`len(ours)==1`) kontrol eder.
- Sonraki koşular (run3/run4) temizdi: yabancı mesaj uyarısı yok; 241 passed / 0 failed. **Ürün hatası değildir.**
- **Öneri:** QA/pytest koşarken backend smoke testi eşzamanlı çalıştırılmasın (max-id kıyası için); mümkünse smoke mesajları ayrı bir etiketle (`TGAPI smoke …`) kalıcı olarak ayrıştırılsın (zaten öyle) ve QA raporunda QA dışı olarak listelensin.

### 4.8 [P3 — kısmen doğrulanan] Canlı server restart kalıcılığı

- `test_restart_persistence` **skip**: CONTRACT §7 gereği QA sunucuyu durdurmaz/yeni sunucu başlatmaz; root/backend koordinasyonu olmadan restart yapılmadı.
- **Dolaylı doğrulama:** (a) birim: `test_persistence_across_reopen` (DB kapanıp açıldığında job/sonuç/idempotency kalıcı), `test_recover_on_startup_*` (running/uploading/sending → failed + `SERVER_RESTARTED` retryable=true; queued korunur ve yeniden planlanır); (b) canlı: `test_job_persisted_to_sqlite_and_listed` (API job'ı `data/tgapi.sqlite3` `jobs` tablosunda `request_hash`/`result` ile yazılı); (c) backend'in 02:11 notu: 8098'de ayrı kopya DB ile gerçek restart testi yapıldı — uploading/sending → failed+`SERVER_RESTARTED`, queued yeniden planlandı, ikinci süreç kapandı.
- **Öneri:** Root onaylı kısa bir pencere + `TGAPI_ALLOW_RESTART=1` ile canlı restart testi koşulabilir; veya backend'in 8098 kopya-DB restart senaryosu CI/otomatik teste alınabilir.

---

## 5. Sözleşmeye uyum kontrol listesi

| Kabul kriteri / kural | Durum | Kanıt |
|---|---|---|
| §8.1 `run.sh` ile ayağa kalkar; `/v1/health` 200; `/docs` açılır; `openapi.json` geçerli | ✅ | QA yeni sunucu başlatmadı (backend `bash run.sh` ile 8099'da); health 200 + zarf; `/docs` 200 HTML, `/redoc` 200; openapi 3.x, 12 path/13 op, 39.7 KB |
| §8.2 Auth'suz `/v1/*` 401; yanlış anahtar 401; doğru anahtar 200/202 | ✅ | 12 uç parametrik 401 `UNAUTHORIZED`; yanlış X-API-Key/Bearer 401; X-API-Key ve Bearer 200/202; health/docs/redoc/openapi anahtarsız |
| §8.3 Dry-run 64–128 MiB: `done`, `avg_mb_s >= 5`, progress dolu, mesaj yok | ✅ | 64 MiB c=8, 128 parça: avg **14.16–21.53 MB/s** (4 koşu); progress ara/terminal alanları; `result.dry_run=true`; `me`'de mesaj yok (token + max-id) |
| §8.4 Gerçek küçük dosya `me`: `message_id`, `size_ok=true`, mesaj görünür | ✅ | 2048 B `.bin`: `verification.size_ok=true`, `remote_size=2048`, `me` listesinde id eşleşmeli, caption/unicode korunur |
| §8.5 `send_message` `me`: `message_id` döner; listeleme doğrular | ✅ | 2216 karakter unicode mesaj; `result.message_id` = `me` listesindeki id; tek mesaj (idempotency) |
| §8.6 Idempotency, cancel, retry, path güvenliği, hata zarfı | ✅ | §3.4; P0/P2 düzeltmeleri sonrası tüm testler yeşil |
| §8.7 README/AI_KULLANIM/llms/openapi/örnekler tutarlı; AI istemcisi + MCP çalışır | ✅ (QA kapsamı) | MCP stdio 16/16 + `examples/mcp_test.py` 21/21; `tgapi_client.py health/accounts --json`; `curl_examples.sh` güvenli mod exit 0; `docs/openapi.json` canlı şemayla eş. README/AI_KULLANIM/llms.txt içerik tutarlılığı api-docs kapsamı (QA tam metin denetimi yapmadı) |
| §8.8 HTML rapor self-contained/responsive/yazdırılabilir/Türkçe/PII yok | ⚠️ QA kapsamı dışı | `rapor/**` sahibi rapor-html; QA bu raporu doğrulamadı (sözleşme §2 write scope) |
| §7 Yalnızca `test` hesabı; `a` kullanılmaz | ✅ | Tüm testler `account=test`; `a` yalnızca listelerde görünür; `/v1/accounts/a` hiç çağrılmadı |
| §7 Gerçek gönderim yalnızca `me` | ✅ | Media testleri `target="me"`; başka sohbet/kanala gönderim yok; chat listeleme salt okunur |
| §7 Hiçbir silme çağrısı yok | ✅ | Testlerde `delete_messages` çağrısı yok (grep); `DELETE /v1/jobs/{id}` → 405 ve job silinmiyor; openapi'de DELETE operasyonu yok; test mesajları `me`'de duruyor (§6) |
| §7 Büyük dosyalar `dry_run=true`, `/tmp`, test sonrası `rm` | ✅ | 32–96 MiB sparse dosyalar `/tmp/tgapi_qa_qa0216/`; `conftest.tmp_dir` finalizer `rmtree`; `test_upload_file_too_large` kendi dosyasını siler; `ls /tmp/tgapi_qa_*` koşu sonrası yok |
| §7 Tek API süreci; QA yeni sunucu başlatmaz | ✅ | Yalnızca backend'in 8099 sunucusu kullanıldı; QA hiçbir süreç başlatmadı (MCP alt süreçleri hariç, onlar API sunucusu değil) |
| §7 `tests/QA-RAPORU.md`: geçen/kalan, bulgular, öneriler, root'a mesaj | ✅ | Bu dosya + root'a mesaj |
| §3 Yapılandırma: env > `.env` > varsayılan; `TGAPI_ALLOWED_ROOTS` | ✅ (birim) | `test_unit_paths_auth_config.py` (env önceliği, `.env` ayrıştırma, kümeler, anahtar üretimi/0600, izinli kökler) |
| §4.3 Job/progress/result/error şekilleri | ✅ | `assert_job_shape`, `assert_progress_shape`, media sonuç alanları, dry-run/send_message sonuç şekilleri; `error={code,message,retryable}` |
| §4.5 Durum makinesi: queued→running→uploading→sending→done; hata/cancel | ✅ | `test_concurrent_two_uploads_second_queued`, `test_cancel_queued_job`, `test_cancel_running_dry_run_then_retry`, `test_retry_failed_job`, `test_wait_short_timeout_and_completion` |
| §5 Upload motoru: 512 KiB, `SaveBigFilePart`/`SaveFilePart`, `InputFileBig`/`InputFile`+MD5, dry-run, cancel, flood/retry, `send_uploaded` | ✅ (birim + canlı) | `test_unit_upload_engine.py` 52 test; canlı 64/96/48/32 MiB dry-run ve gerçek mp4/küçük dosya |
| §5 `cryptg` etkin; `aes_backend()` health'te | ✅ | `health.aes_backend="cryptg"`, `cryptg=true`; `test_aes_backend_cryptg` |
| §5 Silme yok; `delete_messages` çağrılmaz | ✅ | openapi DELETE yok; 405 zarfı; testlerde silme yok |

---

## 6. Testlerin bıraktığı mesajlar (silinmedi — v0.1'de silme yok)

Tümü `test` hesabının `me` (Kaydedilenler) sohbetinde, `TGAPI QA qa0216…` etiketli, **küçük** (toplam ≈ 100 KB; tek mesaj ≤ 2216 karakter / belge ≤ 5390 B; ≤ 2 MiB kuralına uygun). Token'lar koşuya özeldir (`qa0216`); aynı token'ın tekrar kullanıldığı koşular (run1–run4 + hedefli yeniden koşular) nedeniyle her token'dan birkaç kopya vardır.

| Caption / metin token'ı | Tür | Mesaj id'leri | Adet | Boyut |
|---|---|---|---|---|
| `TGAPI QA qa0216-small — unicode: Ğüşiöç İı 日本語 🚀📦` | belge `small_qa0216.bin` | 452, 457, 465, 470, 475 | 5 | 2048 B |
| `TGAPI QA qa0216-video-auto — video auto` | video `clip.mp4` | 453, 458, 466, 471, 476 | 5 | 5390 B |
| `TGAPI QA qa0216-video-as — video as=video` | video `clip.mp4` | 454, 459, 467, 472, 477 | 5 | 5390 B |
| `TGAPI QA qa0216-video-doc — Uzun caption dayanıklılık: …` (819 karakter, unicode) | belge `clip.mp4` | 456, 460, 468, 473, 478 | 5 | 5390 B |
| `TGAPI QA qa0216-send` + unicode + 2216 karakter | metin | 455, 469, 474, 479 | 4 | 2216 karakter |
| **Toplam QA mesajı** | | **452–479 aralığı** | **24** | **≈ 100.686 B** |

- **QA dışı (backend smoke testleri, QA tarafından oluşturulmadı, silinmedi):** 444–451 ve 461–464 (`TGAPI smoke test …`, `TGAPI smoke video …`). Bunlar `me`'de QA mesajlarıyla birlikte durur; raporda QA mesajlarından ayrı listelenmiştir.
- **Silme çağrısı:** 0. Hiçbir test `delete_messages`/silme çağrısı yapmaz; API'de silme ucu yoktur (`DELETE /v1/jobs/{id}` → 405 `METHOD_NOT_ALLOWED`, job kaydı kalır). Test mesajları bilinçli olarak `me`'de bırakılmıştır.
- **QA job'ları:** `qa0216` etiketli 119 job (dry-run/cancel/failed/send); DB durumları: ağırlıklı `done`/`canceled`, 2 `failed` (kasıtlı `FILE_NOT_FOUND` + retry). DB'de QA dışı job'lar da vardır (backend/api-docs). **Job/mesaj silinmedi.**

---

## 7. Bilinen sınırlar (QA kapsamı)

- **Canlı restart:** `test_restart_persistence` skip; sunucu QA tarafından durdurulmadı/başlatılmadı. Kalıcılık birim testleri + canlı SQLite yazımı + backend'in 8098 kopya-DB restart testiyle kapsandı (§4.8).
- **Topic'li gerçek gönderim:** Gerçek gönderim yalnızca `me` hedefine yapılabildiği için forum `topic`'li gerçek bir gönderim denenmedi; `topic` doğrulaması (target yokken red, `dry_run=true`'da yok sayılma, tip doğrulaması) ve motorun `reply_to=topic` kwarg'ı birim testle doğrulandı.
- **`a` hesabı:** Kural gereği hiç bağlanılmadı; `a`'nın oturum/hesap detayı, yetkisiz oturum (`ACCOUNT_NOT_AUTHORIZED`) canlı test edilmedi (yalnızca hesap listesinde adı görünür).
- **MCP gerçek gönderim:** MCP testleri salt okunur çağrılar (`tg_health`, `tg_list_accounts`, `tg_get_messages`) ve hata yollarını kapsar; `tg_send_message`/`tg_upload_file` ile gerçek gönderim MCP üzerinden yapılmadı (gerçek gönderim REST testlerinde ayrıca doğrulandı; `tg_upload_file` dry_run/hata yolları api-docs tarafından doğrulandı).
- **Örnek scriptlerin `--send` modu:** `examples/curl_examples.sh --send` ve `python_client_demo.py --send-small` QA tarafından çalıştırılmadı (gerçek gönderim pytest media testleriyle kapsandı; güvenli modlar çalıştırıldı).
- **Yük/ölçek:** Eşzamanlılık testi 2 upload (hesap başına 1 iş kuralı) ve tek 64–96 MiB dry-run ölçümleriyle sınırlı; çok kullanıcılı/yüksek QPS, uzun süreli soak veya 2–4 GiB gerçek upload denenmedi (boyut sınırı `FILE_TOO_LARGE` sparse dosyayla doğrulandı).
- **Mesaj listeleme:** `chat=me` geçmişi 100+ mesaj içeriyor; testler `limit≤100` ve `offset_id` ile ilk sayfaları doğrular; tüm geçmişin dışa aktarımı/derin sayfalama kapsam dışı.
- **HTML rapor ve doküman metinleri:** `rapor/**` (rapor-html) ve README/AI_KULLANIM/llms.txt içerik tutarlılığı (api-docs) QA tarafından denetlenmedi; QA yalnızca çalıştırılabilir teslimatları (MCP, `tgapi_client`, `curl_examples.sh`, `docs/openapi.json` eşleşmesi) smoke etti.
- **Sunucu logu:** İlk dakikadaki `KeyError` (02:05, P0) dışında QA koşularında ERROR yok; backend smoke/api-docs koşularının logları da aynı dosyada birleşir.
- **Test bağımlılığı:** `pytest tests` canlı sunucu + `test` oturumu ister; sunucu yoksa entegrasyon testleri skip olur (unit 110 test yine çalışır).

---

## 8. Öneriler

1. **Canlı restart testi:** Root onaylı kısa bir bakım penceresinde `TGAPI_ALLOW_RESTART=1` ile `test_restart_persistence` koşulsun (veya backend'in 8098 kopya-DB restart senaryosu otomatik teste alınsın). Şu an restart kalıcılığı birim + dolaylı canlı kanıtlarla doğrulanmıştır.
2. **Doküman notları (api-docs):** (a) `has_thumbnail` uzak belgedeki kapak varlığıdır; Telegram mp4 belgelere otomatik kapak ekleyebilir, `thumbnail="none"` backend'in kapak göndermeyeceğini garanti eder; (b) `GET /v1/jobs?account=olmayan` → 200 boş (DB filtresi), `chats`/`messages` → 404 `ACCOUNT_UNKNOWN`; (c) `GET /v1/messages` media şekli (`media` her zaman nesne; `document.mime` + geriye dönük `mime_type`).
3. **İstemci idempotency anahtarları:** İstemciler her mantıksal işlem için benzersiz anahtar üretsin (UUID). Aynı anahtar + aynı gövde **200 replay** döner (yeni job değil); aynı anahtar + farklı gövde 409 `IDEMPOTENCY_CONFLICT`. Örneklerde/istemcide bu davranış açıkça belirtilsin (tgapi_client/MCP zaten anahtar üretmiyor; kullanıcıya bırakılıyorsa doküman notu).
4. **Test koşusu disiplini:** `pytest tests` koşarken backend smoke testi/başka süreçler `me`'ye mesaj göndermesin (max-id kıyası için). QA testleri yabancı mesajı artık uyarıyla tolere eder, ancak temiz koşu daha güçlü kanıttır.
5. **Flood yönetimi:** Yoğun ardışık büyük dry-run'larda Telegram `FloodWait` kaçınılmaz; motor doğru davranıyor (bekle+retry, `flood_waits`/`retries` raporlanıyor, `avg_mb_s` 14+ MB/s). Gelecekte hız testini tek 64 MiB dry-run ile sınırlı tutmak (veya flood sonrası ölçümü ayrı raporlamak) gürültüyü azaltır; `avg_mb_s >= 5` eşiği flood'lu koşularda bile korunuyor.
6. **`FILE_TOO_LARGE` mesajı:** Canlı testte mesajın max bayt/part/hesap tipi bilgisini içerdiği doğrulandı; mesaj metni Türkçe ve `details` ile birlikte AI dostu.
7. **Küçük iyileştirme (opsiyonel):** `POST /v1/messages` / `/v1/uploads` idempotency kapsamı `(account, kind, key)`; aynı anahtarın farklı `kind`'da kullanımı yeni job oluşturur — doküman bunu netleştirebilir.
8. **QA dışı doğrulama:** HTML rapor (`rapor/**`) ve README/AI_KULLANIM/llms.txt içerik tutarlılığı ilgili sahiplerin (rapor-html, api-docs) sorumluluğunda; QA yalnızca çalıştırılabilir teslimatları (MCP, istemci, curl örnekleri, openapi) smoke etti.

---

## 9. Ekler / kanıt dosyaları

| Dosya | İçerik |
|---|---|
| `tests/logs/final_run4.log` | **Definitive final koşu:** 241 passed, 1 skipped, 0 failed (60.74 s) |
| `tests/logs/final_run3.log` | Önceki tam koşu: 240 passed, 1 skipped (flaky unit test düzeltmesi öncesi; 1 unit kırmızı, ürünle ilgisiz) |
| `tests/logs/final_run.log` | İlk tam koşu: 238 passed, 2 failed (backend smoke + idempotency anahtar tekrarı; §4.7) |
| `tests/logs/run_uploads1.log` | P2 cancel `in_flight=7` bulgusunun kanıtı (31 passed, 1 failed) |
| `tests/logs/run_uploads2.log` | Uploads paketi: 33 passed (failed-retry testi dahil) |
| `tests/logs/run_media1.log`, `run_media_doc1.log` | Media ilk koşu (11 passed, 1 failed: caption uzunluğu test hatası) ve as=document `has_thumbnail=true` gözlemi |
| `tests/logs/curl_examples_safe.log` | `examples/curl_examples.sh` güvenli mod çıktısı (exit 0; gerçek gönderim yok) |
| `data/server.log` | Sunucu logu; satır 23–24, 125–126: P0 `KeyError` (02:05, düzeltme öncesi); sonrasında QA koşularında ERROR yok |
| `data/tgapi.sqlite3` | `jobs` tablosu: QA `qa0216` token'lı 119 job; dry-run hız ölçümleri `result_json`'da |

**Sonuç:** Ürün, CONTRACT §8 kabul kriterlerini QA kapsamında karşılıyor; açık P0/P1/P2 bulgu yok. Tek skip, koordinasyon gerektiren canlı restart testidir (birim + dolaylı canlı kanıt + backend'in kopya-DB restart testi ile kapsanmıştır). Tüm gerçek gönderimler yalnızca `test` hesabından `me` hedefine yapılmış, hiçbir silme çağrısı kullanılmamıştır; bırakılan mesajlar §6'da listelenmiştir.

---

## Topic eki (16.12.2026 — CONTRACT §10)

Ayrıntılı rapor: **`tests/QA-TOPICS-RAPORU.md`**. Özet:

- **Yeni testler:** `tests/test_api_topics.py` **55 test** (salt okunur GET: Regular Show 9 öğe/`count=8`, Adventure Time 13 öğe/`count=12`, `q`/`limit`, detay 180 `"🎬 Sezon 07"`/`top_message=256`, 404 `TOPIC_NOT_FOUND`, 400 `NOT_A_FORUM`, 422 doğrulama, `messages?topic=154/180/2`, OpenAPI 14 path + 5 şema + `topic` parametresi, regresyon); `tests/test_mcp.py` 16 → **25 test** (`tools/list` **9 araç**, `tg_list_topics`, `tg_get_messages.topic`, hata yolları).
- **Koşum:** `tests/logs/topics_final.log` → **260 passed, 1 skipped, 0 failed** (13.07 s; non-send set: topics 55 + MCP 25 + health_auth 27 + errors 27 + reads 14 + resilience 3 + unit 110). Tek skip bilinen `test_restart_persistence`. Gönderim yapan `test_api_uploads.py`/`test_api_media.py` kural gereği koşulmadı (önceki tam koşu: 241 passed/1 skip).
- **Bulgular:** P0/P1/P2 **yok**. `count`/`items` farkı (General) ve Telegram sırası/emoji başlıklar sözleşmeye uygun; ayrıntı ve sınırlar (`a` hesabı, topic üyeliği/izni, `me` forum değil, silinmiş konu senaryosu, CLI) `QA-TOPICS-RAPORU.md` §4–§5'te.
- **Kalan mesaj:** Bu ek için **yeni mesaj yok**; `me` son mesaj id **479** (QA mesajları 452–479, 24 adet) ve gruplar (RS 256 / AT 321) değişmedi; silme 0.
