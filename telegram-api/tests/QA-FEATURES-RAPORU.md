# QA — Feature eki raporu (webhook/SSE, indirme, precheck, arama, reply, medya)

**Görev:** `task-15` — TG AI Panel Feature QA (CONTRACT §11–§17; webhook/SSE, indirme, mükerrer ön kontrol, arama + `reply_to_message_id`, medya meta verisi, MCP 12 araç, regresyon).
**Tarih:** 16.12.2026 (TSİ ~12:13–12:56) · **Sunucu:** `http://127.0.0.1:8099` (PID `1664075`, 12:36:59 restart; backend'in reply fix'i sonrası; QA sunucuyu başlatmadı/durdurmadı) · **Hesap:** yalnız `test` (`a` hesabıyla işlem yapılmadı).
**Kapsam dosyaları (write scope `tests/**`):**
- `tests/test_api_features.py` — **yeni**, 35 fonksiyon / **51 test** (media/reply/search/precheck/download).
- `tests/test_api_events.py` — **yeni**, 21 fonksiyon / **37 test** (webhook + SSE).
- `tests/features_helpers.py` — **yeni** yardımcı modül (yerel webhook alıcısı, HMAC, SSE ayrıştırma, dry-run job).
- `tests/test_mcp.py` — **güncellendi**: 9 → **12 araç** (`tg_search`, `tg_precheck_upload`, `tg_download`), 25 → **35 test**; `tg_upload_file`/`tg_send_message` `reply_to_message_id`, `tg_upload_file` `precheck` şema alanları.
- `tests/test_api_topics.py` — **yalnız OpenAPI testi güncellendi** (`test_openapi_has_14_paths...` → `test_openapi_has_22_paths_with_topic_and_feature_paths`: 22 path / 25 işlem; eski 12 + topic 2 + feature 8 path korunur; `DELETE` yok; SSE `text/event-stream`). Diğer 54 topic testine dokunulmadı.
- `tests/qa_helpers.py` — `JOB_KINDS`/`JOB_STATUSES`/`ACTIVE_STATUSES` tuple'larına `download`/`downloading` eklendi (geriye dönük uyumlu).
- `tests/logs/features_final.log` — final koşu logu; `tests/logs/features_run1.log` / `features_run2.log` / `events_run1.log` — ara koşu kanıtları.

> **Dokunulmayanlar:** `tgapi/**`, `docs/**`, `README.md`, `llms.txt`, `examples/**`, `tgapi_client.py`, `mcp_server.py`, `data/**`, `tests/test_api_uploads.py`, `tests/test_api_media.py`, `tests/QA-RAPORU.md`, `tests/QA-TOPICS-RAPORU.md` (bu rapor ayrı dosyadır).

---

## 1. Özet

| Ölçüt | Sonuç |
|---|---|
| Final komutu | `TGAPI_QA_TOKEN=feat1216 .venv/bin/python -m pytest tests/test_api_topics.py tests/test_mcp.py tests/test_api_health_auth.py tests/test_api_errors.py tests/test_api_reads.py tests/test_api_resilience.py tests/test_api_features.py tests/test_api_events.py tests/test_unit_*.py -q -rs` |
| Final sonuç | **358 passed, 1 skipped, 0 failed** (49.86 s) — `tests/logs/features_final.log` |
| Yeni testler | `test_api_features.py`: **51** (35 fonksiyon) · `test_api_events.py`: **37** (21 fonksiyon) = **88 yeni test** |
| Güncellenen testler | `test_mcp.py`: 25 → **35** (+6 yeni fonksiyon, +4 eksik-parametre vakası; `tools/list` 12 araç) · `test_api_topics.py`: yalnız OpenAPI testi (22 path / 25 işlem) |
| Regresyon | topics 55, mcp 35, health_auth 27, errors 27, reads 14, resilience 3 (2 geçti + 1 bilinen skip), unit 110 (21+37+52), features 51, events 37 → **358 passed + 1 skipped** |
| Tek skip | `tests/test_api_resilience.py::test_restart_persistence` — sunucuyu durdurmak backend/root koordinasyonu gerektirir (bilinen skip; QA sunucuya dokunmaz) |
| **P0 / P1 / P2 (açık)** | **0 / 0 / 0** — açık bulgu yok. (Ara sürümde kapatılmış 1 backend hatası + 3 gözlem §5'te.) |
| `me` yeni mesajları | **480, 481, 482 (backend) + 483, 484 (QA)** = 5 yeni mesaj; `me` son id **484**; silme **0** (bkz. §4) |
| Webhook kayıtları | Koşu sonunda toplam **58** kayıt (backend testleri + QA koşuları), **enabled = 0** (tamamı `PATCH enabled:false`; `DELETE` ucu yok, kullanılmadı) |
| Gruplar | Salt okunur; RS son mesaj **256**, AT son mesaj **321** değişmedi; gruplara mesaj **0** |
| Sunucu | Çalışıyor: health `ok`, `version=0.1.0`, PID `1664075`; QA tarafından başlatılmadı/durdurulmadı |
| `/tmp` | QA'ya ait `tgai_dl_feat1216/`, `tgapi_qa_feat1216/` ve probe dosyaları temizlendi; büyük dosya bırakılmadı |

**Kısa değerlendirme:** CONTRACT §11–§16'nın tüm yeni davranışları canlıda doğrulandı: medya meta verisi (mesaj + upload sonucu + job + sha256), `reply_to_message_id` (metin + upload + geçersiz ID → failed, mesaj yok), `/v1/search` (global/chat/topic/me/offset), `/v1/uploads/precheck` (caption/size/name/hash + `me` hash defteri) ve `precheck:true` (409/202), `/v1/downloads` (boyut/sha256/sonek/NO_MEDIA/idempotency/link-cancel), webhook'lar (HMAC/retry/test/disable/event/account filtre/deliveries) ve SSE (`job`/`end`/`timeout`/`canceled`/401/404/422). MCP 12 araç ve OpenAPI 22 path/25 işlem canlıda uyumlu. Açık P0/P1/P2 yok.

---

## 2. Eklenen / güncellenen testler

### 2.1 `tests/test_api_events.py` — 37 test (webhook §16.1–16.2 + SSE §16.3)

| Grup | Testler | Adet |
|---|---|---|
| Webhook auth / doğrulama | `test_webhook_endpoints_require_auth_401[6 uç]` (GET/POST list, GET/PATCH detail, POST test, GET deliveries → 401 `UNAUTHORIZED`), `test_webhook_create_validation_422[12 vaka]` (url yok/boş/ftp/şemasız/host yok/>2048, bilinmeyen event, events tipi, secret <8 / 7, enabled tipi), `test_webhook_unknown_account_404` (`ACCOUNT_UNKNOWN`), `test_webhook_bearer_auth_allowed` | 21 |
| Webhook CRUD | `test_webhook_crud_secret_mask_and_patch` (201 + secret yalnız oluşturmada; liste/detay/PATCH maskeli, `secret_set`; `PATCH enabled:false/true`, `events`, `account`, secret rotasyonu; `GET /v1/webhooks` 200), `test_webhook_patch_validation_422` (boş gövde, bilinmeyen event, kısa secret, geçersiz url, bilinmeyen hesap; kayıt değişmez), `test_webhook_unknown_id_404` (GET/PATCH/test/deliveries) | 3 |
| `/test` | `test_webhook_test_event_and_failed_attempt`: PATCH secret rotasyonu → alıcı 500'de `delivered=false`, `status_code=500`, **tek deneme** (retry yok); alıcı 200'de `delivered=true`, `status_code=200`; `webhook.test` gövdesi (`job:null`), başlıklar, yeni sırla HMAC | 1 |
| `job.done` teslimatı | `test_webhook_job_done_delivery_hmac_and_deliveries`: dry-run 16 MiB → alıcıya POST; `X-TGAI-Event: job.done`, `X-TGAI-Delivery: dl_...`, `X-TGAI-Signature: sha256=<HMAC-SHA256(secret, raw body)>`; gövde `{event, delivery_id, created_at, job}`; `job` = `GET /v1/jobs/{id}` (id/kind/account/status/request/result/error eşit, progress var); `deliveries` kaydı `delivered`, `attempts>=1`, `last_status_code=200`, `last_error=null`, `delivered_at` ISO; başarılı teslimde tek istek | 1 |
| Filtreler | `test_webhook_disabled_no_delivery` (`enabled:false` → 3 sn bekleme, alıcıya 0 istek, delivery kaydı 0), `test_webhook_event_filter_failed_only_no_done_delivery` (`events:["job.failed"]` + done job → 0 istek/0 kayıt), `test_webhook_account_filter_mismatch` (`account:"a"` webhook'u `test` job'ına tetiklenmez; `a` ile işlem yok), `test_webhook_job_failed_event_delivery` (`POST /v1/messages reply_to_message_id=999999999` → job `failed MESSAGE_NOT_FOUND`, mesaj yok → alıcıya `job.failed`, HMAC, `deliveries` delivered) | 4 |
| Retry | `test_webhook_retry_500_then_200`: alıcı planı `[500, 200]` → en az 2 istek; aynı `delivery_id` + birebir aynı raw body + iki imza geçerli; denemeler arası ≥0.4 sn (~1 sn); `deliveries` `delivered`, `attempts>=2`, `last_status_code=200`; 200 sonrası ek deneme yok (1.8 sn bekleme) | 1 |
| SSE | `test_sse_auth_required_401` (JSON zarf), `test_sse_unknown_job_404_json` (`NOT_FOUND` JSON zarf, stream başlamaz), `test_sse_timeout_seconds_validation_422` (0/301/-1/abc), `test_sse_stream_job_events_and_end` (48 MiB dry-run: ilk olay `job`; `job` olayları `id/kind/progress/status`; son job `done`; `end {job_id,status:"done"}`; timeout yok), `test_sse_timeout_seconds_1_end_or_timeout` (64 MiB: `timeout` veya `end`; job yine `done`), `test_sse_canceled_job_end_canceled` (64 MiB dry-run; `downloading` sırasında cancel → `end {status:"canceled"}`, son job `canceled`, job `canceled`/`CANCELED`/`result:null`) | 6 |
| Temizlik | `test_webhooks_cleanup_all_created_disabled` (bu koşuda oluşturulan tüm webhook'lar `enabled=false` + sır maskeli; listede de disabled) | 1 |

### 2.2 `tests/test_api_features.py` — 51 test (medya §11, reply §12, arama §13, precheck §14, indirme §15)

| Grup | Testler | Adet |
|---|---|---|
| Reply | `test_reply_validation_invalid_reply_to_message_id_422[0,-1,abc,1.5]`, `test_reply_text_to_existing_message` (POST → done; `result.reply_to.reply_to_msg_id`, `result.reply_to_message_id` echo, `me` son 3 + `reply_to`), `test_reply_invalid_message_id_job_failed_no_message` (job failed `MESSAGE_NOT_FOUND`, `retryable=false`, `result=null`, mesaj yok) | 6 |
| Medya | `test_media_group_regular_show_msg256` (duration 677.0 / 1600×900; `has_video_attribute=true`), `test_media_group_adventure_time` (video mesajları; msg 315), `test_media_existing_me_messages_non_video_null` (`.bin` ve video-document: `duration/width/height=null`, `has_video_attribute=false`), `test_upload_video_result_media_meta_and_sha256` (result `document`+`verification` medya alanları, 1.0 sn / 160×120, `file_sha256`=yerel sha256=64 hex, `local_sha256`, `GET /v1/jobs` ve `GET /v1/messages` tutarlı), `test_upload_video_reply_fields` (`result.reply_to`, `reply_to_message_id` echo, `verification.reply_to_ok=true`, mesaj `reply_to`) | 5 |
| Arama | `test_search_global_regular_show`, `test_search_global_sezon`, `test_search_chat_topic_eileen` (msg 256), `test_search_chat_sezon`, `test_search_me_tgapi_and_offset_id` (offset sayfası daha eski ID'ler, çakışma yok), `test_search_limit_1`, `test_search_validation_422[7 vaka]`, `test_search_non_forum_with_topic_400`, `test_search_auth_401_and_bearer_ok` | 14 |
| Precheck (grup) | `test_precheck_group_caption_match_msg256` (reasons `["caption"]`; match document 130249653 B, 1600×900; `scanned`, `target`, `file`, `query`), `test_precheck_group_wrong_caption_other_file_false` (`exists=false`, `matches=[]`), `test_precheck_validation_errors[8 vaka]` (target yok/scan_limit 0/201/hash geçersiz ×3 → 422; olmayan dosya → `FILE_NOT_FOUND`; `/etc/passwd` → `PATH_NOT_ALLOWED`), `test_precheck_non_forum_with_topic_400` | 11 |
| Precheck (`me` + `precheck:true`) | `test_precheck_me_same_file_same_caption_hash_and_telegram` (telegram `caption/size/name` + uploads `hash`; `job_id`/`message_id`), `test_precheck_me_hash_only` (yalnız uploads `["hash"]`; `file=null`), `test_precheck_me_same_file_different_caption_hash_reason` (uploads `["hash"]` + telegram `["size","name"]`, `caption` yok), `test_precheck_me_different_file_false`, `test_upload_precheck_duplicate_409_no_message` (409 `DUPLICATE_UPLOAD`, `details.matches`/`scanned`, mesaj ve job oluşmaz), `test_upload_precheck_ignored_for_dry_run` (202, `dry_run=true`, mesaj yok) | 6 |
| İndirme | `test_downloads_require_auth_401`, `test_download_validation_and_errors[10 vaka]` (kaynak yok/chat-only/msgid-only/ikisi birlikte → 422; `LINK_INVALID` ×2 → 400; `/etc` → `PATH_NOT_ALLOWED`; dosya dest → `DEST_INVALID`; `filename ../` ve `a/b` → 422), `test_download_me_small_file_size_sha256` (2048 B, sha256=disk=64 hex, `size_ok`, `source.chat` profili, `file_name`, `GET /v1/jobs` aynı), `test_download_second_gets_suffix_first_preserved` (`small_qa0216 (1).bin`; ilk dosya korunur), `test_download_no_media_and_message_not_found` (`NO_MEDIA`, `MESSAGE_NOT_FOUND`; dosya yok), `test_download_idempotency_replay_and_conflict` (200 replay + `X-Idempotent-Replay: true`; farklı gövde 409 `IDEMPOTENCY_CONFLICT`; tek dosya), `test_download_message_link_large_cancel_cleans_part` (`downloading` sırasında `.part` gözlendi → cancel → `canceled`/`CANCELED`, `.part` ve hedef dosya yok), `test_download_jobs_kind_filter` (`kind=download`, `kind=download&status=done`) | 9 |

### 2.3 `tests/test_mcp.py` — 25 → 35 test

- `EXPECTED_TOOLS`: 9 → **12** (`tg_search`, `tg_precheck_upload`, `tg_download` eklendi); `test_mcp_tools_list_has_nine_tools_with_schemas` → `test_mcp_tools_list_has_twelve_tools_with_schemas` (12 araç, benzersiz, hepsi `inputSchema` object).
- Şema doğrulamaları: `tg_search` (`required=["q"]`, `q` string 1..200; `chat/topic/limit/offset_id/account` opsiyonel; `topic` int≥1; `limit` 1..100); `tg_precheck_upload` (`required={file_path,target}`; `topic/caption/hash/scan_limit/account` opsiyonel; `scan_limit` 1..200); `tg_download` (`required={dest_dir}`; `message_link/chat/message_id/filename/account/idempotency_key/wait_seconds` opsiyonel; `message_id` int≥1); `tg_upload_file` `reply_to_message_id` (int≥1, opsiyonel) + `precheck` (bool, opsiyonel); `tg_send_message` `reply_to_message_id` (int≥1, opsiyonel).
- Yeni salt okunur çağrılar: `test_mcp_tg_search_call` (`q="Regular Show"`, `limit=2` → `isError=false`, `scope.global=true`, chat+message şekli), `test_mcp_tg_search_chat_topic_call` (RS 180 + `Eileen` → msg 256), `test_mcp_tg_search_empty_q_is_error` (`q=""` → `isError=true`, `VALIDATION_ERROR`), `test_mcp_tg_search_non_forum_topic_is_error` (`NOT_A_FORUM`), `test_mcp_tg_precheck_upload_call` (RS 180 + msg 256 caption + `tmp_path` dosyası → `exists=true`, `reasons=["caption"]`, `document.size=130249653`; `me`'ye mesaj gitmedi), `test_mcp_tg_precheck_upload_non_forum_is_error` (`NOT_A_FORUM`).
- Eksik-parametre listesine `tg_search {}`, `tg_precheck_upload {}`, `tg_precheck_upload {file_path}`, `tg_download {}` eklendi. Gerçek download/send MCP çağrısı yapılmadı (task kuralı).

### 2.4 `tests/test_api_topics.py` — yalnız OpenAPI testi

- `test_openapi_has_14_paths_and_topic_paths` → `test_openapi_has_22_paths_with_topic_and_feature_paths`: **22 path / 25 işlem** (eski 12 + topic 2 + feature 8); path kümesi tam eşitlik; `DELETE` metodu yok; feature path'lerinde beklenen metotlar + `security`; SSE 200 `text/event-stream`. Eski path'lerin topic davranış doğrulamaları (path/parametre/şema) aynen korundu.

---

## 3. Doğrulanan davranışlar (canlı kanıt)

> Final koşu: `358 passed, 1 skipped`; tüm aşağıdaki davranışlar final koşuda geçen testlerle doğrulandı (aksi belirtilmedikçe). Ek kanıtlar `tests/logs/features_final.log`, `features_run1.log`, `events_run1.log` ve aşağıdaki job/mesaj ID'leri.

### 3.1 Webhook (§16.1–16.2)

| Davranış | Beklenen | Canlı sonuç |
|---|---|---|
| Kayıt | `POST /v1/webhooks` 201; `id:"wh_..."`, `secret` düz metin yalnız oluşturmada, `secret_set:true`, varsayılan `events` 3 olay, `account:null`, `enabled:true` | ✅ |
| Maskeleme | `GET /v1/webhooks`, `GET /v1/webhooks/{id}`, `PATCH` yanıtlarında `secret` anahtarı yok; düz metin sır yanıtlarda görünmüyor | ✅ (yanıt metninde sır aranarak doğrulandı) |
| Güncelleme | `PATCH enabled:false/true`, `events:["job.done"]`, `account:"test"`, `secret` rotasyonu (yanıt maskeli, yeni sırla imza) | ✅ |
| Doğrulama | url yok/boş/ftp/şemasız/host yok/>2048; bilinmeyen event; secret <8; boş PATCH; geçersiz url/secret/event → **422 `VALIDATION_ERROR`**; bilinmeyen hesap → **404 `ACCOUNT_UNKNOWN`**; bilinmeyen id → **404 `NOT_FOUND`** | ✅ (12 create + 7 PATCH vakası) |
| Auth | 6 webhook ucu anahtarsız → 401 `UNAUTHORIZED`; Bearer → 200 | ✅ |
| `webhook.test` | `POST /v1/webhooks/{id}/test`; alıcı 500 → HTTP 200 `{delivered:false, status_code:500}`, **tek deneme**; alıcı 200 → `{delivered:true, status_code:200, error:null, event:"webhook.test", delivery_id:"dl_...", duration_ms}`; gövde `{event:"webhook.test", delivery_id, created_at, job:null}`; `User-Agent: TG-AI-Panel-Webhook/0.1`, `Content-Type: application/json` | ✅ |
| `job.done` | Dry-run 16 MiB `done` → alıcıya POST **≤~1 sn** (8 sn poll); `X-TGAI-Event: job.done`; `X-TGAI-Delivery: dl_...`; `X-TGAI-Signature: sha256=<HMAC-SHA256(secret, raw_body)>` (raw body + secret ile birebir); gövde `{event, delivery_id, created_at, job}`; `job` = `GET /v1/jobs/{id}` public job (id/kind/account/status/request/result/error aynı; `progress` var; `result.dry_run=true`); başarılı teslimde **tek istek** | ✅ |
| `deliveries` | `{items, count}`; kayıt 9 alan: `id, event, job_id, status, attempts, last_status_code, last_error, created_at, delivered_at`; `delivered`, `attempts=1`, `last_status_code=200`, `last_error=null`, ISO tarihler | ✅ |
| Disable | `PATCH enabled:false` sonrası dry-run job → alıcıya **0 istek**, delivery kaydı **0** | ✅ (3 sn bekleme) |
| Event filtresi | `events:["job.failed"]` + `done` job → 0 istek/0 kayıt; `job.failed` aboneliğine **failed job** (`reply_to_message_id=999999999` → `MESSAGE_NOT_FOUND`) → `job.failed` teslimatı, HMAC, `job.status="failed"`, `job.error.code` GET ile aynı, `deliveries` delivered | ✅ |
| Retry | Alıcı `[500, 200]`: **2 istek** (~1 sn arayla; ölçülen aralık ≥0.4 sn), aynı `delivery_id` + birebir aynı raw body, iki imza da geçerli; `deliveries`: `delivered`, `attempts>=2`, `last_status_code=200`; 200 sonrası 1.8 sn'de ek deneme yok | ✅ |
| Account filtresi | `account:"a"` webhook kaydı 201 (`account:"a"`); `test` job'ı (dry-run done) → alıcıya 0 istek/0 kayıt; `a` hesabıyla hiçbir API işlemi yapılmadı | ✅ |

### 3.2 SSE (§16.3)

| Davranış | Beklenen | Canlı sonuç |
|---|---|---|
| Akış | 48 MiB dry-run: 200 `text/event-stream`; ilk olay hemen `event: job` (`id/kind/progress/status`); durum değiştikçe `event: job` (running → uploading → done); terminalde `event: end` `data:{"job_id":"...","status":"done"}`; akış kapanır | ✅ (`job_88562beb6805`, `upload_seconds=3.816`) |
| `timeout_seconds=1` | 64 MiB dry-run: 1 sn'de `event: timeout` `data:{"job_id":"...","status":"uploading"}` (QA probe + test); job sonra `done` (`upload_seconds≈6.0`); 16 MiB hızlı job'da `end` gözlendi (probe; 0.30 sn) | ✅ (test `timeout` **veya** `end` kabul eder; final koşuda 64 MiB → `timeout`, `job_01e2cdd3baf8` `upload_seconds=6.022`) |
| Cancel | 64 MiB dry-run `downloading` sırasında `POST /cancel` → 200; `.part` dosyası gözlendi; `event: end` `{status:"canceled"}`; son `job` `canceled`; job `canceled`, `error.code="CANCELED"`, `result=null` | ✅ (`job_768dcdb3db95`) |
| Auth / 404 / 422 | Anahtarsız → 401 `UNAUTHORIZED` JSON zarf; olmayan job → 404 `NOT_FOUND` JSON zarf (stream başlamaz); `timeout_seconds` 0/301/-1/abc → 422 `VALIDATION_ERROR` | ✅ |

### 3.3 İndirme (§15)

| Davranış | Beklenen | Canlı sonuç |
|---|---|---|
| `me` küçük dosya | `chat:"me"`, `message_id=475` (2048 B `small_qa0216.bin`) → 202 `kind=download` → 202→done; `result.path` `/tmp/tgai_dl_feat1216/small_qa0216.bin`; `size=bytes=2048`; `sha256` 64 hex = diskteki dosyanın sha256'sı = `verification.sha256`; `verification.size_ok=true`, `expected_size=2048`; `media_type="document"`, medya meta null; `source.chat` tam profil (`id/type/title/username/is_forum`), `source.message_id=475`, `message_link=null`, `topic=null`; `GET /v1/jobs` aynı | ✅ (`job_a3047f9fcb2a`) |
| Sonek | Aynı hedefe ikinci indirme → `small_qa0216 (1).bin` (`ad (1).ext`); ilk dosya byte-byte korunur; ikinci sha256 aynı; `result.file_name` sonekli ad; dizinde iki dosya | ✅ (`job_c4226870e5d8`) |
| `NO_MEDIA` / bulunamadı | Metin mesajı (`me` en yeni salt metin; 483) → 202 job → failed `NO_MEDIA` (`retryable=false`, `result=null`); `message_id=999999999` → failed `MESSAGE_NOT_FOUND`; iki job da dosya bırakmaz | ✅ (`job_17f2d71b44b4`, `job_a62710f57a2f`) |
| Idempotency | Aynı anahtar + aynı gövde → 200 replay, aynı job id, `X-Idempotent-Replay: true`, `kind=download`; aynı anahtar + farklı `filename` → 409 `IDEMPOTENCY_CONFLICT`; tek dosya | ✅ (`job_ceb01b72d674`) |
| `message_link` büyük | `https://t.me/c/3930719892/256` → 202 → `downloading` sırasında `.part` gözlendi → cancel → `canceled`, `CANCELED`, `result=null`; `.part` temizlendi, `temp_S07E14.mp4` oluşmadı, `dest` altında dosya kalmadı | ✅ (`job_96816b04aff9`; 130 MB tamamlanmadı, `/tmp` temiz) |
| Doğrulama / auth | Kaynak yok / chat-only / msgid-only / ikisi birlikte → 422 `VALIDATION_ERROR`; `https://example.com/x` ve `not-a-link` → 400 `LINK_INVALID`; `dest_dir=/etc/...` → 403 `PATH_NOT_ALLOWED`; `dest_dir` dosya → 400 `DEST_INVALID`; `filename` `../x.bin` / `a/b.bin` → 422; anahtarsız → 401 | ✅ |
| `kind=download` | `GET /v1/jobs?kind=download` yalnız download; `&status=done` yalnız done download; ilk indirme job'ı listede; `result.path` eşleşir | ✅ |

### 3.4 Precheck (§14)

| Davranış | Beklenen | Canlı sonuç |
|---|---|---|
| Grup caption | RS topic 180, msg 256 caption'ı + 300 B yerel dosya → `exists=true`; match: `source:"telegram"`, `message_id:256`, `job_id:null`, `reasons:["caption"]`, caption birebir, `document`: `temp_S07E14.mp4`, 130249653 B, `video/mp4`, 677.0 sn / 1600×900, `has_video_attribute=true`; `scanned.telegram_messages` 1..100, `local_uploads>=0`; `target` forum; `topic=180`; `file {path,name,size,sha256}`; `query.caption=caption`, `query.hash=file hash` | ✅ |
| Grup yanlış | Yanlış caption + farklı dosya (1234 B `feat_other_1234.bin`) → `exists=false`, `matches=[]`; dosya bilgisi + `query.hash` yine dolu | ✅ |
| `me` aynı dosya+caption | Video upload (484) sonrası: `exists=true`; **uploads** match `reasons:["hash"]`, `message_id=484`, `job_id=job_9dd4958ed6c1`; **telegram** match `message_id=484`, `reasons` caption+size+name; `scanned.local_uploads>=1`; `target` user (`is_forum=false`); `file.sha256`=yerel sha; `query.hash`=dosya hash | ✅ |
| `me` hash-only | Yalnız `hash` → `exists=true`, yalnız uploads `reasons:["hash"]`, `file=null`, `query.hash=hash`, `query.caption=""` | ✅ |
| `me` aynı dosya farklı caption | `exists=true`; uploads `["hash"]`; telegram `["size","name"]` (`caption` nedeni yok) | ✅ |
| `me` farklı dosya | Hiç yüklenmemiş 1234 B dosya + yanlış caption → `exists=false`, `matches=[]`; `scanned.local_uploads>=1` | ✅ |
| `precheck:true` 409 | Aynı dosya+caption+`target:"me"` → **409 `DUPLICATE_UPLOAD`** (`retryable=false`); `details.matches` telegram 484 + uploads hash içerir; `details.scanned`; yeni mesaj yok (caption'lı tek mesaj 484), yeni upload job yok (aynı dosya+caption için tek job) | ✅ |
| `precheck:true` + dry_run | Aynı dosya+caption + `dry_run:true` → **202** job, `done`, `result.dry_run=true`; mesaj yok (409 uygulanmadı) | ✅ |
| Hatalar | target yok, scan_limit 0/201, hash `xyz`/63 hex/non-hex → 422; olmayan `file_path` → 400 `FILE_NOT_FOUND`; `/etc/passwd` → 400/403 `PATH_NOT_ALLOWED`; `me`+topic → 400 `NOT_A_FORUM` | ✅ |

### 3.5 Arama (§13)

| Davranış | Beklenen | Canlı sonuç |
|---|---|---|
| Global `Regular Show` | 200; `query="Regular Show"`; `scope={global:true, chat:null, topic:null}`; 1..5 öğe; `count==len`; her öğe `chat{id,title,type,username}` + `message` (MessageItem: id/date/sender_id/text/reply_to/media); en az bir metin "Regular Show" | ✅ (`[256,255,...]`, RS sohbeti) |
| Global `Sezon` | 200; global scope; 1..3 öğe; en az bir metin "Sezon" (218); not: 217 `text=""` (Telegram konu/servis eşleşmesi) | ✅ |
| Chat+topic `Eileen` | RS 180: `scope.global=false`, `scope.chat.id=RS`, `is_forum=true`, `scope.topic=180`; `items` → **msg 256** ("Eileen"); tüm öğeler RS | ✅ |
| Chat `Sezon` | RS: `scope.global=false`, `scope.chat` forum, `scope.topic=null`; sonuçlar RS'ten; en az bir metin "Sezon" | ✅ |
| `me` `TGAPI` + `offset_id` | `scope.chat` user profili (`is_forum=false`); limit=3 → 3 öğe yeni→eski; `offset_id=son id` → daha eski 3 öğe, çakışma yok, sıralı; hepsi `chat.id` ile aynı | ✅ (`[480,479,478]` → `[477,476,475]`) |
| Limit / doğrulama | `limit=1` → 1 öğe; `q=""`, `q` yok, `q` 201 karakter, `topic` chat'siz, `topic=0`, `limit=0/101` → 422 `VALIDATION_ERROR`; non-forum + topic → 400 `NOT_A_FORUM`; anahtarsız 401; Bearer 200 | ✅ |

### 3.6 Reply (§12)

| Davranış | Beklenen | Canlı sonuç |
|---|---|---|
| Metin reply | `POST /v1/messages {target:"me", text:"TGAPI FEAT feat1216 reply", reply_to_message_id:475}` → 202 `send_message`; `job.request.reply_to_message_id=475`; done; `result.message_id=483`, `result.reply_to={reply_to_msg_id:475, reply_to_top_id:null}`, `result.reply_to_message_id=475`; `GET /v1/messages?chat=me&limit=3` mesajı içerir; mesaj metni birebir, `reply_to.reply_to_msg_id=475` | ✅ (`job_f3939c00bcb7`) |
| Upload reply | mp4 upload `reply_to_message_id=475` → done; `result.message_id=484`, `result.reply_to_message_id=475`, `result.reply_to={reply_to_msg_id:475,...}`, `verification.reply_to.reply_to_msg_id=475`, **`verification.reply_to_ok=true`**; `me` listesinde 484 `reply_to=475` | ✅ (`job_9dd4958ed6c1`; backend'in ham `SendMediaRequest` yolu canlıda ilk kez doğrulandı) |
| Geçersiz reply ID | `reply_to_message_id=999999999` → 202 job → **failed** `MESSAGE_NOT_FOUND` (`retryable=false`, `result=null`); `me`'ye mesaj gitmez | ✅ (post-fix; `job_a69b84705b42` backend + QA testi) |
| Doğrulama | `reply_to_message_id` 0/-1/"abc"/1.5 → 422 `VALIDATION_ERROR` | ✅ |

### 3.7 Medya (§11)

| Davranış | Beklenen | Canlı sonuç |
|---|---|---|
| Mesaj listesi (grup) | RS msg 256: `media.type="video"`, `document`: duration **677.0** (float>0), width **1600**, height **900** (int>0), `has_video_attribute=true`; mevcut `id/size/name/mime/mime_type` korunur (`temp_S07E14.mp4`, 130249653) | ✅ |
| Mesaj listesi (AT) | Adventure Time son 10: video mesajları (315 vb.) duration/width/height > 0; msg 315 `Adventure_Time_2008_S00E14...`, 110290793 B | ✅ |
| Non-video | `me` mevcut `.bin` (475 vb.) ve video-document (`as=document`) mesajları: duration/width/height **null**, `has_video_attribute=false` | ✅ |
| Upload sonucu (video) | `as=auto` mp4 (`feat_feat1216_clip.mp4`, 5390 B, 1.0 sn, 160×120): `result.document` duration=1.0/width=160/height=120, `has_video_attribute=true`; `result.verification` duration=1.0/width=160/height=120, `size_ok=true`, `remote_size=5390`, `topic_ok=null`; `result.file_sha256=8504a412…` (64 hex) = dosya sha256 = `verification.local_sha256`; `GET /v1/jobs` aynı; `GET /v1/messages` mesaj 484 aynı document alanları | ✅ (`job_9dd4958ed6c1`) |

---

## 4. `me` yeni mesajları / bütçe

`me` son mesaj ID: **484** (önceki 479). Bu batch'te `me`'ye eklenen **5** küçük mesaj:

| ID | Kaynak | Caption / metin | reply_to | Not |
|---|---|---|---|---|
| 480 | backend | `TGAPI FEAT upload+reply precheck 1797413483` (`tgai_feat_clip.mp4`, 5390 B, video 1.0 sn/160×120) | — | backend'in upload testi; `reply_to` yok (ara sürüm) |
| 481 | backend | `TGAPI FEAT reply to 480 1797413621 — reply testi` | 480 | backend'in metin reply testi (fix sonrası) |
| 482 | backend | `TGAPI FEAT invalid reply (not sent)` | — | **Kaza:** backend'in ara sürümünde geçersiz reply'ın Telegram tarafından yok sayılıp mesajın yine gönderilmesi (`job_1279f94bc2ca` done). Güncel kodda `ensure_message_exists` → job failed `MESSAGE_NOT_FOUND`, mesaj yok. Silinmedi (silme yok); lead onayıyla "duplicate/invalid reply" slotu sayıldı. |
| 483 | **QA** | `TGAPI FEAT feat1216 reply` | 475 | QA reply metni (`job_f3939c00bcb7`) |
| 484 | **QA** | `TGAPI FEAT feat1216 video auto` (`feat_feat1216_clip.mp4`, 5390 B, video 1.0 sn/160×120) | 475 | QA mp4 upload + reply (`job_9dd4958ed6c1`) |

- Planlanan bütçe 4 idi (backend 480+481 + QA 2); backend'in ara sürüm kazası 482 ile toplam **5** oldu; lead onay verdi (§5). QA yalnız **2** mesaj gönderdi (483, 484); başka mesaj yok.
- Tekrar koşularda mesaj spam'ini önlemek için `sent_reply`/`uploaded_video` fixture'ları aynı `run_token` ile mevcut mesaj+job'ı yeniden kullanır (ilk canlı gönderim `features_run1.log`'da; `features_run2.log` ve `features_final.log` yeni mesaj göndermedi — `me` max id 484 sabit).
- Gruplara mesaj **gönderilmedi** (RS son 256, AT son 321); `a` hesabıyla işlem yapılmadı; **silme yok**.

---

## 5. Bulgular

**Açık P0 / P1 / P2: 0 / 0 / 0.** Aşağıdakiler kapalı bulgu ve gözlemlerdir:

1. **[KAPALI — backend ara sürüm hatası, P1] Reply gönderimi:** İlk fix denemesinde `send_message(reply_to=InputReplyToMessage)` Telethon'da `TypeError` verdi; ara sürümde geçersiz `reply_to_message_id` sessizce yok sayılıp mesaj yine gönderildi (msg 482, `job_1279f94bc2ca`). Backend `ensure_message_exists` + ham `SendMessageRequest`/`SendMediaRequest` ile düzeltti; QA post-fix davranışı doğruladı: geçerli reply (481→480, 483→475, 484→475) çalışıyor; geçersiz reply → job `failed MESSAGE_NOT_FOUND`, mesaj yok (`job_a69b84705b42`, QA testi). **Açık değil.** 482 silinmedi; raporda §4'te kayıtlı.
2. **[Gözlem — doküman, P2 değil] OpenAPI işlem sayısı:** CONTRACT §17 "22 path / 24 işlem" derken canlı OpenAPI **22 path / 25 işlem** (mevcut 15 işlem + 8 yeni path'te 10 işlem; `/v1/messages` GET+POST, `/v1/webhooks/{webhook_id}` GET+PATCH). Path sayısı 22 tutuyor; işlem sayısı 25. `test_api_topics.py` 22/25'e göre güncellendi. API davranışı doğru; sözleşme metnindeki 24 ifadesi düzeltilebilir.
3. **[Gözlem] `media.document.has_thumbnail`:** `GET /v1/messages` çıktısında video/belge dokümanlarında `has_thumbnail` `true/false` yerine `null` olabiliyor (ör. `me` 480/484). §11 `has_thumbnail`'i korunacak alanlar arasında saymıyor; upload `result.document.has_thumbnail` bool. Sözleşme ihlali değil; ileride tutarlılık için not.
4. **[Gözlem] `me`'de eski benchmark `.bin` mesajları:** 390–415 aralığında 15–20 MB `.bin` mesajları (ör. 414/415: 20 MiB) mevcut; `test_media_existing_me_messages_non_video_null` ilk koşuda tüm `.bin`'leri 2048 B varsaydığı için kırmızıydı (`features_run1.log`). Test düzeltildi (boyut varsayımı kaldırıldı; meta null + `has_video_attribute=false` doğrulanıyor); API bulgusu değil. 475 seçimi 444–479 aralığındaki 2048 B `.bin` olarak korunuyor.
5. **[Gözlem] Global `q=Sezon`:** Sonuçlardan biri (msg 217) `text=""` dönüyor (Telegram global aramasının konu/servis mesajı eşleşmesi); API şekli doğru, test en az bir metin eşleşmesi (218) arıyor.

---

## 6. Sınırlar / test edilmeyenler

- **`a` hesabı:** Hiçbir API işi/oturumu kullanılmadı. Yalnız `account:"a"` ile webhook **kaydı** denendi (201) ve `test` job'ının bu webhook'a teslim edilmediği doğrulandı; kayıt sonunda disable edildi.
- **Forum reply (`topic` + `reply_to_message_id`, `top_msg_id`):** Gruplara yazma yasak olduğu için canlı gönderimle test edilmedi; `me` reply (metin + upload) canlı doğrulandı; birleşik forum yolu yalnız şema/request düzeyinde (OpenAPI/MCP) kapsanıyor.
- **Webhook 3 deneme:** QA canlıda 500→200 (2 deneme, ~1 sn retry) doğruladı; 3. deneme/`failed` (1 sn + 5 sn) ve restart-resume backend testlerinde doğrulandı, QA tarafından ayrıca koşulmadı. `webhook.test` teslimatının `deliveries` kaydı (sözleşmede opsiyonel) doğrulanmadı.
- **`job.failed` olayı:** Geçersiz reply job'ı (`MESSAGE_NOT_FOUND`) ile doğrulandı; `NO_MEDIA`/`DOWNLOAD_FAILED`/`FLOOD_WAIT` gibi diğer failed türleriyle ayrıca denenmedi.
- **`precheck:true` + farklı dosya (non-dry):** Mesaj bütçesi nedeniyle canlı gönderim yapılmadı; `precheck` endpoint `exists=false` + `precheck:true`+`dry_run` 202 + `precheck:true` eşleşmede 409 yolları doğrulandı.
- **Non-video upload sonucu (`duration/width/height=null`):** Yeni `.bin` upload gönderilmedi; `me`'deki mevcut `.bin` ve video-document mesajlarında null + video upload sonucu doğrulandı.
- **Büyük indirme:** 130 MB `https://t.me/c/3930719892/256` tamamlanmadı; `downloading` sırasında cancel → `.part` temizliği + hedef dosya oluşmaması doğrulandı; `/tmp`'de büyük dosya bırakılmadı. Küçük medya ile pozitif `message_link` indirmesi ayrıca test edilmedi (`chat+message_id` pozitif indirme + link cancel + `LINK_INVALID`/`NO_MEDIA` kapsandı).
- **SSE:** `: ping` (~10 sn) kısa akışlarda gözlenmedi; `timeout` olayı 64 MiB dry-run'da gözlendi; `end` 16 MiB hızlı job'da gözlendi. `timeout_seconds` üst sınırı 300/1 doğrulandı.
- **Eski gönderim testleri:** `tests/test_api_uploads.py` / `tests/test_api_media.py` tam koşulmadı (çok mesaj gönderiyor; task kuralı). Regresyon non-send set + yeni testler + `test_api_events.py` dry-run/başarısız job'larıdır. `test_api_resilience.py::test_restart_persistence` bilinen skip (sunucu durdurma yasak).
- **Webhook kayıtları:** `DELETE` ucu yok; bu batch'te oluşan 58 kayıt (backend + QA koşuları) disabled bırakıldı, silinmedi. QA koşularında her webhook testi kendi kaydını oluşturup teardown'da `PATCH enabled:false` yapar; `test_webhooks_cleanup_all_created_disabled` bunu doğrular.

---

## 7. Temizlik ve son durum

- **Sunucu:** `http://127.0.0.1:8099` çalışıyor; PID `1664075` (12:36:59 restart), health `ok`, `version=0.1.0`; QA sunucuyu başlatmadı/durdurmadı. Final sağlık: `jobs={queued:0, running:0, done:236, failed:38, canceled:51}`, `accounts=["test","a"]`.
- **Webhook:** toplam 58 kayıt, **enabled=0** (tamamı disabled; `enabled` listesi boş).
- **`me`:** son mesaj 484; yeni 480–484; silme yok. Gruplar: RS 256, AT 321 (değişmedi).
- **`/tmp`:** QA'ya ait `/tmp/tgai_dl_feat1216/` (indirmeler) ve `/tmp/tgapi_qa_feat1216/` (dry-run/upload dosyaları) fixture teardown'larında silindi; probe dosyaları (`/tmp/feat_bin.bin`, `/tmp/feat_kucuk.bin`, `/tmp/feat_openapi.json`) silindi; büyük dosya yok. ( `/tmp`'de backend'e ait `feat_*_test.py`, `tgai_feat_*` ve pytest `tmp_path` artıkları bırakıldı; bana ait değil. )
- **Loglar:** `tests/logs/features_final.log` (358 passed, 1 skipped); ara koşular `features_run1.log` (50 passed, 1 failed — test assertion'ı; düzeltildi), `features_run2.log` (51 passed), `events_run1.log` (36 passed, 1 skip — `job.failed` o yolla tetiklenememişti; `reply_to=999999999` ile passa çevrildi), `topics_final.log` (önceki topics koşusu, 260 passed/1 skipped).

### Yeniden üretim
```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
# yalnız yeni feature testleri (me'de 483/484 varsa yeniden kullanılır; yoksa 2 küçük mesaj gönderir):
TGAPI_QA_TOKEN=feat1216 .venv/bin/python -m pytest tests/test_api_features.py tests/test_api_events.py -q -rs
# final regresyon + feature seti (gönderim yapan eski uploads/media testleri hariç):
TGAPI_QA_TOKEN=feat1216 .venv/bin/python -m pytest tests/test_api_topics.py tests/test_mcp.py \
  tests/test_api_health_auth.py tests/test_api_errors.py tests/test_api_reads.py \
  tests/test_api_resilience.py tests/test_api_features.py tests/test_api_events.py \
  tests/test_unit_*.py -q -rs
```

**Sonuç:** 358 passed, 1 skipped, 0 failed · açık P0/P1/P2 yok · rapor: `tests/QA-FEATURES-RAPORU.md`.
