# QA — Albüm / çoklu dosya (`POST /v1/albums`) test raporu (CONTRACT §19 + §19.1)

**Görev:** `task-6` — QA: albüm testleri + sayı güncellemeleri (yeni `tests/test_api_albums.py`, `tests/test_api_topics.py` OpenAPI o gün 24/27, `tests/test_mcp.py` 14 araç, `tests/qa_helpers.py` `JOB_KINDS`).
**Tarihsel rapor:** Bu rapor albüm/çoklu dosya turu (16.12.2026) bulgularını ve o günün anlık görüntüsünü belgeler; tarihsel sayılar (565 = 200 unit + 365 integration, 24 path / 27 işlem) ve önceki anlık görüntü (816 = 452 unit + 364 integration, Wave 1 + setup-web) o turlara aittir. **Güncel anlık görüntü (Wave 1 + setup-web + MCP sonrası, VerifyFinal, 16.12.2026):** toplam collected **955** = **561 unit** + **394 integration**; `.venv/bin/python -m pytest -q -m unit` → **561 passed, 394 deselected, 0 skip**; tam integration suite bu turda **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı); OpenAPI güncel **40 path / 46 işlem**, MCP `tools/list` **46 araç** (`docs/openapi.json` sha256 `7c32490939996d24d55509bd991f7ac462c7b7936217bc82928aa299c8b330c1`). Ayrıntı §7 ve `telegram-api/README.md` "Katkı ve test".
**Güncelleme (tarihsel):** `task-8` (albüm inceleme takipleri, 16.12.2026 ~14:30–14:40) + **Minor 4 doküman güncellemesi (16.12.2026)** — o zamanki doğrulanmış anlık görüntü: toplam collected **565** = **200 unit** + **365 integration**; `.venv/bin/python -m pytest -q -m unit` → **200 passed, 365 deselected, 0 skip**; `tests/test_unit_album.py` **55 collected**; `tests/test_api_guards.py` **3 passed**; `tests/test_api_openapi_snapshot.py` **1 passed**. Tam integration suite o doğrulamada **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı). `task-8` hedefli birleşik koşu **427 passed, 1 skipped** (`tests/logs/album_fixup_final.log`) tam integration değildir ve tarihsel anlık görüntüdür. Ayrıntı §7.
**Tarih:** 16.12.2026 (TSİ ~13:40–14:08; sayı güncellemesi ~14:40) · **Sunucu:** `http://127.0.0.1:8099` (ilk QA anlık görüntüsü PID `1724163`; task-8 restart sonrası PID `1751284`) · **Hesap:** yalnız `test` (`a` hesabı kullanılmadı).
**Hazırlık beklemesi (tarihsel):** Canlı `/openapi.json`'da `/v1/albums` (o gün 24 path / 27 işlem; güncel 40/46) ve `clients/tgapi_mcp/` paketinde (`mcp_server.py` eski adı) `tg_send_album` görülene kadar beklendi; canlı koşu backend (task-4) ve AI yüzeyi (task-5) tamamlandıktan sonra yapıldı. Nihai davranış `CONTRACT.md` §19.1 + `data/ALBUM_NOTES.md` §4–5'e göre doğrulandı.
**Kapsam dosyaları (write scope `tests/**`):**
- `tests/test_api_albums.py` — **yeni**: **23 test** (11 parametrik doğrulama vakası dahil).
- `tests/test_mcp.py` — **güncellendi**: 13 → **14 araç** (`tg_send_album`), 43 → **58 test** (yeni `tg_send_album` şema kontrolleri + 14 parametrik doğrulama vakası + eksik parametre vakası).
- `tests/test_api_topics.py` — **güncellendi (o gün)**: yalnız OpenAPI testi 23/26 → **24 path / 27 işlem** (tarihsel), beklenen küme ve metot haritasına `/v1/albums` (`POST`) eklendi; o günkü test adı `test_openapi_has_24_paths_with_topic_and_feature_paths`; diğer 54 topic testine dokunulmadı. **Güncel (Wave 1):** `test_openapi_has_40_paths_with_topic_and_feature_paths`, `TOTAL_PATHS=40`, `TOTAL_OPERATIONS=46`.
- `tests/qa_helpers.py` — `JOB_KINDS` tuple'ına `"album"` eklendi (geriye dönük uyumlu; `assert_job_shape` albüm job'larını tanır).
- `tests/QA-ALBUM-RAPORU.md` — bu rapor.

> **Dokunulmayanlar (tarihsel adlarla):** `tgapi/**`, `docs/**`, `mcp_server.py` (güncel paket `clients/tgapi_mcp/`), `tgapi_client.py` (güncel paket `clients/tgapi_client/`), `README.md`, `llms.txt`, `examples/**`, `data/**`, `scripts/**`, `CONTRACT.md`, diğer test dosyaları.

---

## 1. Özet

| Ölçüt | Sonuç |
|---|---|
| Güncel doğrulama komutu (anlık görüntü, 16.12.2026) | `.venv/bin/python -m pytest -q -m unit` |
| Güncel sonuç (Wave 1 + setup-web + MCP sonrası anlık görüntü, 16.12.2026) | **561 passed, 394 deselected, 0 skip**; toplam collected **955** = **561 unit** + **394 integration**. Tam integration suite bu turda **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı). |
| Tarihsel sonuç (Wave 1 + setup-web anlık görüntüsü, 16.12.2026) | **452 passed, 364 deselected, 0 skip**; toplam collected **816** = **452 unit** + **364 integration**. Tam integration suite o doğrulamada **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı). |
| Tarihsel sonuç (albüm turu anlık görüntüsü, 16.12.2026) | **200 passed, 365 deselected, 0 skip**; toplam collected **565** = **200 unit** + **365 integration**; `tests/test_unit_album.py` **55 collected**; `tests/test_api_guards.py` **3 passed**; `tests/test_api_openapi_snapshot.py` **1 passed**. Tam integration suite o doğrulamada **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı). |
| Önceki hedefli birleşik koşu (`task-8`; tam integration değil) | **427 passed, 1 skipped, 0 failed** (20.05 s) — `tests/logs/album_fixup_final.log` |
| Dağılım (önceki `task-8` anlık görüntüsü) | albums 23 · topics 55 · MCP 58 · forward 21 · health_auth 27 · errors 27 · reads 14 · resilience 3 (2 geçti + 1 bilinen skip) · unit **200** (album 55 + db 21 + forward 35 + paths_auth_config 37 + upload_engine 52) |
| Daha önceki anlık görüntü (`task-6` sonu) | **337 passed, 1 skipped, 0 failed** (29.63 s) — `tests/logs/album_final.log`; unit 110 (21+37+52) |
| Tek skip | `tests/test_api_resilience.py::test_restart_persistence` — sunucuyu durdurmak backend/root koordinasyonu gerektirir (bilinen skip; QA sunucuya dokunmaz) |
| Albüm tek başına | **23 passed** (canlı ilk tam koşu 22 passed — `tests/logs/album_run1.log`; sıkılaştırma sonrası 81 passed [albums+MCP] — `tests/logs/album_run2.log`) |
| Albüm non-send alt küme | **19 passed, 4 deselected** — `tests/logs/album_errors.log` |
| API yüzeyi | **Güncel:** OpenAPI **40 path / 46 işlem** (Wave 1: accounts/session, mesaj eylemleri, sohbet yönetimi, toplu forward; HTTP `DELETE` yok, `POST /v1/messages/delete` var); MCP `tools/list` **46 araç** (mevcut 14 + hesap/mesaj/forward/chat admin/job/webhook). **Tarihsel (albüm turu):** 24 path / 27 işlem (`/v1/albums` POST), MCP 14 araç (`tg_send_album` mevcut). |
| P0 / P1 / P2 (açık) | **0 / 0 / 0** — ürün hatası bulunmadı; Telegram'ın medya grubu homojenlik kısıtı (§19.1) backend tarafından doğru uygulanmış ve testlerle doğrulandı |
| QA'nın albüm `me` mesajları | **503–507** (5 mesaj) — bkz. §4 |
| `me` yeni mesaj bütçesi | Albüm QA **5** mesaj (video+.srt 2 + homojen 2 belge 2 + tek öğe 1); backend kendi canlı doğrulamasında 493–502 üretti (QA değil) |
| Gruplar | QA tarafından gruplara yazma **0**; `a` hesabı **0**; Telegram'dan silme **0** |

**Kısa değerlendirme:** CONTRACT §19 + §19.1'in test edilebilir tüm davranışları canlıda doğrulandı: auth 401, doğrulama 422 (`items` yok/boş/11+; öğede `file_path` eksik/boş; `topic=0`; bilinmeyen ek alan; `dry_run`; `part_size_kb=300`; `concurrency=0`; `target` yok), dosya hataları (403 `PATH_NOT_ALLOWED`, 400 `FILE_NOT_FOUND`; job oluşmaz), `TARGET_INVALID` 400, `ACCOUNT_UNKNOWN` 404, 202 `JobEnvelope` (`kind=album`), idempotent replay 200 + `X-Idempotent-Replay: true`, çakışma 409, `me`→`me` 2 öğeli video+`.srt` albüm (tek job, iki ayrı koşu, `grouped=false`), homojen 2 belgeli albüm (`grouped=true`, ortak `grouped_id`), tek öğeli albüm + `silent=true`, `reply_to_message_id=999999999` → failed `MESSAGE_NOT_FOUND`, failed job retry, `GET /v1/jobs?kind=album`. OpenAPI 24/27 ve MCP 14 araç uyumlu.

---

## 2. `tests/test_api_albums.py` — test listesi (23 test)

Write scope: `tests/test_api_albums.py` (yeni). Canlı API'ye karşı; `api` fixture, `assert_ok`/`assert_error`, `assert_job_shape`, `wait_job`, `wait_idle`, `list_messages`. `POST /v1/albums` yoksa (probe 404) oturum fixture'ı skip eder; canlıda boş gövde 422 beklenir. Autouse `_ensure_account_idle` her testten önce hesapta aktif iş kalmadığını doğrular.

| Test | Kapsam / doğrulama |
|---|---|
| `test_album_requires_auth_401` | Anahtarsız `POST /v1/albums` → 401 `UNAUTHORIZED` (retryable=false) |
| `test_album_validation_422` (11 parametrik vaka) | 422 `VALIDATION_ERROR` (retryable=false): `items` yok; `items: []`; 11 öğe (>10); öğede `file_path` yok; öğede `file_path` boş (`""`); `topic=0`; bilinmeyen ek alan (`extra="forbid"`); `part_size_kb=300`; `concurrency=0`; `dry_run=true` ek alanı (`extra="forbid"`); `target` yok |
| `test_album_path_not_allowed_403` | `/etc/passwd` → 403 `PATH_NOT_ALLOWED` (status 400/403 kabul, kod kesin); aynı `idempotency_key` için job oluşmadığı `GET /v1/jobs?kind=album` ile doğrulanır |
| `test_album_file_not_found_400` | `/tmp/...` altında olmayan dosya → 400 `FILE_NOT_FOUND` (status 400/422, kod `FILE_NOT_FOUND`/`VALIDATION_ERROR`); job oluşmadığı doğrulanır |
| `test_album_target_invalid_400` | Biçimi geçersiz `target` (`"gecersiz hedef!!"`) → 400 `TARGET_INVALID` (retryable=false); job oluşmaz |
| `test_album_account_unknown_404` | Bilinmeyen hesap → 404 `ACCOUNT_UNKNOWN` (retryable=false) |
| `test_album_two_items_video_and_srt_me` | `me` → `me` 2 öğeli albüm (1 sn küçük mp4 `as:"video"` + caption; `.srt` `as` auto + caption `""`): 202 job `kind=album`; `/wait` done; §19.1: `count=2`, `message_ids` 2 benzersiz int, `grouped=false`, `grouped_id=null`, `groups` **2 tek-öğeli koşu** (`indexes=[i]`, `message_ids=[mi]`, `grouped_id=null`, `grouped=false`); `chat_id` int, `topic=null`, ISO `date`, `reply_to=null`, `reply_to_message_id=null`, `silent=false`; `items` sırayla: `index`, `message_id`, `file_name` (mp4/srt), `size` yerel boyut, `sha256` 64 hex + yerel SHA-256 ile aynı, `document` (id/size/mime/name/has_video_attribute/has_thumbnail), `verification.size_ok=true`/`remote_size=size`; `items[0].media_type=="video"`, `has_video_attribute=true`, `subtitle=false`, `grouped_id=null`; `items[1].media_type=="document"`, `has_video_attribute=false`, `subtitle=true`, `grouped_id=null`; `verification={count:2, all_size_ok:true, grouped:false}`; `GET /v1/jobs/{id}` aynı sonuç; `GET /v1/messages?chat=me` listesinde iki mesaj (ID eşleşmesi), video mesajı `media.type=="video"` + caption aynı + document.size 5390, `.srt` mesajı `media.type=="document"` + caption boş + document.name `.srt` + size 143 |
| `test_album_two_homogeneous_docs_grouped_me` | Homojen 2 öğeli albüm (`.srt` + `.srt`, biri caption'lı): done; `count=2`, `message_ids` 2 int; `grouped=true`, `grouped_id` dolu int (>0); `groups` **tek koşu** (`indexes=[0,1]`, `message_ids` aynı sıra, aynı `grouped_id`, `grouped=true`); öğelerde `media_type=="document"`, `subtitle=true`, `has_video_attribute=false`, `grouped_id==result.grouped_id`; `verification={count:2, all_size_ok:true, grouped:true}`; `GET /v1/messages` iki belge (type `document`, size 143/76, name `.srt`, caption'lar sırayla) |
| `test_album_single_item_and_silent_me` | Tek öğeli albüm + `silent:true`: done; `count=1`, `message_ids` 1 int; `grouped=false`, `grouped_id=null`; `groups` 1 koşu (`grouped=false`, `grouped_id=null`); `silent=true` sonuçta; öğede `media_type=="document"`, `subtitle=false`, `grouped_id=null`; `verification.count=1`, `all_size_ok=true`, `grouped=false`; `GET /v1/messages` mesajı (caption aynı, document.size 1024) |
| `test_album_reply_to_missing_message_job_failed` | `reply_to_message_id=999999999` → 202 `JobEnvelope` (`kind=album`, `idempotency_key=null`, ilk status queued/running/failed) → `/wait` failed `MESSAGE_NOT_FOUND` (retryable=false, `result=null`); mesaj oluşmaz |
| `test_album_failed_job_retry` | Failed albüm job → `POST /v1/jobs/{id}/retry` → 202 yeni job (`kind=album`, `idempotency_key="retry:<id>"`, `request` kaynakla aynı, `source_job_id` varsa doğru) → yine failed `MESSAGE_NOT_FOUND` (retryable=false, `result=null`); mesaj oluşmaz |
| `test_album_idempotency_replay_and_conflict` | `idempotency_key` ile ilk istek 202 → aynı gövde tekrar **200** + `X-Idempotent-Replay: true` + aynı job ID; farklı gövde (`silent:true`) aynı anahtar → **409** `IDEMPOTENCY_CONFLICT` (retryable=false). `reply_to_message_id=999999999` seçildiği için job failed olur, yeni `me` mesajı oluşmaz |
| `test_album_jobs_kind_filter` | `GET /v1/jobs?kind=album` yalnız albüm job'ları; oluşan albüm job'ı listede; `kind=album&status=done` listesinde de var; `result.message_ids` aynı |

**Mesaj bütçesi tasarımı:** Mesaj oluşturan 3 fixture (`album_two`, `album_docs_two`, `album_single`) `run_token`'a bağlı deterministik idempotency anahtarı (`album-<token>-two|docs|one`) kullanır; aynı `TGAPI_QA_TOKEN` ile tekrar koşuda yeni mesaj oluşturmaz (200 replay). Önceki koşudan başarısız job replay edilirse fixture `POST /v1/jobs/{id}/retry` ile yeniden dener. Test dosyaları (`/tmp/tgapi_qa_<token>/...`) `tmp_dir` fixture'ıyla koşu sonunda silinir (`/tmp/tgapi_qa_alb16qa` koşu sonrası yok doğrulandı).

---

## 3. `tests/test_mcp.py` ve `tests/test_api_topics.py` güncellemeleri

**`tests/test_mcp.py` (43 → 58 test):**
- `EXPECTED_TOOLS` 13 → 14: `tg_send_album` eklendi.
- `test_mcp_tools_list_has_thirteen_tools_with_schemas` → `test_mcp_tools_list_has_fourteen_tools_with_schemas`; 13 → 14 sayı kontrolleri, docstring §19.
- `tg_send_album` şema kontrolleri eklendi: `required == {"items", "target"}`; opsiyonel `topic`, `reply_to_message_id`, `silent`, `part_size_kb`, `concurrency`, `account`, `idempotency_key`, `wait_seconds`; `items` array, `minItems=1`, `maxItems=10`; öğe şeması `type=object`, `required=={"file_path"}`, `file_path` string, opsiyonel `caption`/`parse_mode`/`as`/`supports_streaming`/`thumbnail`; `as` enum `{auto,video,document}`, `parse_mode` enum `{html,md}`, `supports_streaming` boolean; `topic`/`reply_to_message_id` integer min 1; `silent` boolean; `part_size_kb` enum `{128,256,512}`; `concurrency` integer 1..32; `idempotency_key` string.
- `test_mcp_missing_required_params_is_error` parametrik listesine `("tg_send_album", {})` eklendi.
- Yeni `test_mcp_tg_send_album_validation_errors_is_error` (14 parametrik vaka): target+items yok; items yok; target yok; items boş; 11 öğe (>10); öğede file_path yok; öğede file_path boş; öğede `as:"audio"`; `topic=0`; öğede caption sayı; `part_size_kb=300`; `concurrency=0`; `reply_to_message_id=0`; `dry_run=true` → `isError=true`, `ok=false`, `error.code="VALIDATION_ERROR"`, mesaj dolu, `request_id` anahtarı var. **Canlı `me` mesajı oluşturulmaz** (yerel MCP doğrulaması; HTTP'ye gitmeden döner).
- Docstring güncellendi: 14 araç, `tg_send_album`, gerçek albüm/forward/send/download çağrısı yapılmadığı belirtildi.

**`tests/test_api_topics.py`:**
- **Tarihsel (albüm turu):** `TOTAL_PATHS = 24`, `TOTAL_OPERATIONS = 27`; `FEATURE_PATHS`/`FEATURE_METHODS` içine `/v1/albums: {"post"}` eklendi; yorumlar ve hata mesajları 23/26 → 24/27 güncellendi.
- **Tarihsel test adı:** `test_openapi_has_24_paths_with_topic_and_feature_paths`; docstring "CONTRACT §10 + §11–§16 + §18–§19". **Güncel (Wave 1):** `test_openapi_has_40_paths_with_topic_and_feature_paths`, `TOTAL_PATHS = 40`, `TOTAL_OPERATIONS = 46`; yeni yollar için metot + `security` doğrulamaları eklendi.
- Diğer topic testleri değişmedi; dosya yalnız GET + 405 metot reddi istekleri yapar (gönderim yok).

---

## 4. Canlı kanıt: QA'nın yeni `me` mesajları

Kaynak dosyalar `/tmp/tgapi_qa_alb16qa/` altında üretildi (koşu sonunda `tmp_dir` tarafından silindi): `album_alb16qa_clip.mp4` (1 sn, 5390 B, ffmpeg `testsrc 160x120@10`), `album_alb16qa.srt` (143 B, 2 satır altyazı), `album_alb16qa_2.srt` (76 B), `album_alb16qa_tek.bin` (1024 B).

| Yeni `me` mesaj ID | Kaynak job | İstek / ayar | Sonuç özeti |
|---|---|---|---|
| **503** | `job_4d04a3047979` (`album-alb16qa-two`) | video `as:"video"` + caption `TGAPI QA albüm alb16qa — 2 öğe (video + altyazı)` | done; `count=2`, `grouped=false`, `grouped_id=null`, `groups` 2 tek-öğeli koşu; mesaj `media.type=video`, document `album_alb16qa_clip.mp4` 5390 B, caption aynı |
| **504** | aynı job | `.srt` (`as` auto, caption `""`) | aynı job'ın ikinci mesajı; `media.type=document`, document `album_alb16qa.srt` 143 B, caption boş; öğe `subtitle=true`, `media_type=document`, `grouped_id=null` |
| **505** | `job_38f5fb0d079d` (`album-alb16qa-docs`) | homojen `.srt` + `.srt` (ilk caption `TGAPI QA albüm alb16qa — homojen 2 belge`) | done; `count=2`, `grouped=true`, `grouped_id=14379352712913188`, `groups` tek koşu `indexes=[0,1]`; mesaj `media.type=document`, `album_alb16qa.srt` 143 B |
| **506** | aynı job | ikinci `.srt` (caption `""`) | aynı grupta ikinci belge; `media.type=document`, `album_alb16qa_2.srt` 76 B, caption boş; `verification.grouped=true` |
| **507** | `job_ba3e81a8d220` (`album-alb16qa-one`) | tek öğe `.bin` + `silent:true`, caption `TGAPI QA albüm alb16qa — tek öğe (silent)` | done; `count=1`, `grouped=false`, `grouped_id=null`, `silent=true`; mesaj `media.type=document`, `album_alb16qa_tek.bin` 1024 B |

Ortak `result` alanları (başarılı üç job): `chat_id=8880571411`, `topic=null`, ISO 8601 UTC `date`, `reply_to=null`, `reply_to_message_id=null`; her öğede `index`, `message_id`, `file_name`, `size` (yerel boyut), `sha256` (yerel dosyanın SHA-256'sı, 64 hex), `media_type`, `subtitle`, `grouped_id`, `document` (document_info), `verification={size_ok:true, remote_size:size}`; üst düzey ek `upload_seconds/send_seconds/total_seconds/avg_mb_s/flood_waits/retries` + `groups`.

**Idempotency / jobs kontrolü (koşu sonrası):** Aynı `TGAPI_QA_TOKEN=alb16qa` ile tekrar koşuda (final + run2) yeni mesaj oluşmadı: `me` son ID **510**'da kaldı (tekrar koşuda albüm fixture'ları 200 replay döndü; yeni done albüm job'ı oluşmadı). `GET /v1/jobs?kind=album&account=test&limit=100` → tümü `kind=album`; QA'nın done albüm job'ları `job_4d04a3047979`, `job_38f5fb0d079d`, `job_ba3e81a8d220`; failed job'lar (`reply_to=999999999`, idempotency ve retry testleri) mesaj üretmedi.

> **Not (forward regresyonu):** Final koşuya dahil edilen `tests/test_api_forward.py`, forward fixture'ları `run_token`'a bağlı idempotency anahtarı kullandığı için `TGAPI_QA_TOKEN=alb16qa` ile önceki `fw1216` mesajlarını replay etmedi; bu koşuda **508, 509, 510** (düz metin 2 + medya 1; içerik `TGAPI FEAT feat1216...`) oluştu. Bunlar albüm QA testlerinin değil, forward regresyon koşusunun yan etkisidir; forward davranışı değişmedi ve 21 forward testi geçti. Bu batch'te `me`'ye eklenen toplam mesajlar: backend 493–502, albüm QA 503–507, forward regresyon 508–510 → 493–510. Albüm QA'nın kendi bütçesi **5** mesajdır; silme yapılmadı.

---

## 5. Bulgular, sınırlar, riskler

1. **Açık ürün hatası yok (P0/P1/P2 = 0).** Tüm testler geçti; §19.1'in nihai semantiği canlıda doğrulandı.
2. **Telegram medya grubu homojenlik kısıtı (bilinen ürün sınırı, §19.1):** `messages.sendMultiMedia` video ile `.srt` belgesini aynı grupta reddediyor (`400 MEDIA_INVALID`). Backend öğeleri `media_class` (`video`|`document`) başına ardışık koşulara bölüyor; video + `.srt` tek job içinde 2 ayrı mesaj olarak gidiyor (`grouped=false`, `grouped_id=null`, `groups` 2 tek-öğeli koşu). Test bu davranışı ve öğe sırası/caption korunmasını doğruladı. Aynı sınıf öğeler (`.srt`+`.srt`) gerçek grupla `grouped=true` döndü (505/506). Video + `.srt` için tek Telegram grubu ancak video `as=document` yapılarak (oynatım/video attribute kaybıyla) mümkün; varsayılan değil, QA testleri bunu beklenen davranış olarak kullanmıyor.
3. **Altyazının istemcide videoya bağlanması doğrulanamadı:** Telegram istemcisinin aynı albümdeki `.srt`'yi videoya otomatik bağladığına dair canlı kanıt yok; §19.1 bunu ürün iddiası olarak saymıyor. Test yalnız `.srt`'nin doğru belge (`document`, `subtitle=true`) olarak gittiğini doğrular.
4. **Doğrulanmayan kapsam dışı alanlar:** `topic` (forum hedefi) başarılı akışı gruplara yazmayı gerektirdiği için test edilmedi (yalnız `topic=0` → 422 doğrulandı). Geçerli `reply_to_message_id` ile albüm (ek mesaj bütçesi nedeniyle) ve `ACCOUNT_NOT_AUTHORIZED` (yalnız yetkili `test` oturumu; `a` hesabı kullanılmıyor) test edilmedi. `FILE_TOO_LARGE`, `VIDEO_METADATA_FAILED` (as=video geçersiz dosya), `cancel` albüm akışı bu QA kümesinin kapsamı dışında bırakıldı (mevcut upload/forward test kalıpları ve backend birim doğrulamaları kapsıyor).
5. **MCP yerel argüman doğrulama zarfı:** `tg_send_album` geçersiz argümanları HTTP'ye gitmeden `ToolValidationError` ile döner; zarf `{"ok":false,"error":{"code":"VALIDATION_ERROR",...},"request_id":null,...}` biçimindedir (mevcut MCP araç kalıbıyla tutarlı; `request_id` anahtarı vardır, değeri `null`). Test `request_id` anahtarının varlığını kontrol eder.
6. **Dosya hata yolu:** `/etc/passwd` → 403 `PATH_NOT_ALLOWED`, olmayan dosya → 400 `FILE_NOT_FOUND`; ikisi de job oluşturmadan döner (test job listesiyle doğrular). Doğrulama sırası §19.1/ALBUM_NOTES §2 ile uyumlu (idempotency sorgusu → dosya/ffprobe/max_parts → target çözümü).
7. **Parametrik doğrulama zarfı:** `VALIDATION_ERROR` 422 yanıtları pydantic `details.errors` listesiyle gelir; test yalnız durum kodu, kod ve `retryable=false` doğrular (alan bazlı `details.field` albüm modelinde zorunlu değil; `dry_run` gibi bilinmeyen alanlar `extra="forbid"` ile 422).
8. **Koordinasyon (tarihsel):** Canlı koşu öncesi `/openapi.json` 24 path / 27 işlem (`/v1/albums` POST) ve `clients/tgapi_mcp/` paketinde (`mcp_server.py` eski ad) `tg_send_album` (14 araç) doğrulandı. Backend task-4/`album-surface` task-5 tamamlandıktan sonra koşuldu; backend'in `me` mesajları (493–502) QA'nınkinden (503–507) önce oluştu ve testler sabit mesaj ID'sine bağımlı değildir. Güncel OpenAPI 40 path / 46 işlem (Wave 1).

---

## 6. Loglar

| Dosya | İçerik |
|---|---|
| `tests/logs/album_errors.log` | Albüm hata-kümesi (non-send): **19 passed, 4 deselected** — auth, 11 validation, path/file/target/account, reply-yok, retry, idempotency; mesaj oluşturmaz |
| `tests/logs/album_run1.log` | `test_api_albums.py` ilk tam canlı koşu: **22 passed** (sıkılaştırma öncesi) |
| `tests/logs/album_run2.log` | Sıkılaştırılmış `test_api_albums.py` + `test_mcp.py`: **81 passed** |
| `tests/logs/album_topics_mcp1.log` | Ara koşu: topics + MCP (examples hariç): **111 passed, 1 deselected** |
| `tests/logs/album_final.log` | Önceki definitive final koşu (`task-6`): albums + topics + MCP + forward + health_auth + errors + reads + resilience + unit → **337 passed, 1 skipped, 0 failed** (29.63 s) |
| `tests/logs/album_fixup_unit.log` | `task-8` unit koşusu: `tests/test_unit_*.py` → **200 passed** |
| `tests/logs/album_fixup_live.log` | `task-8` hedefli canlı koşu (`TGAPI_QA_TOKEN=alb16qa`): albums + topics + MCP + forward → **157 passed**; yeni `me` mesajı yok |
| `tests/logs/album_fixup_mcp.log` | `examples/mcp_test.py` → **62/62 kontrol geçti** |
| `tests/logs/album_fixup_final.log` | `task-8` önceki hedefli birleşik koşu (tam integration değil): albums + topics + MCP + forward + health_auth + errors + reads + resilience + unit → **427 passed, 1 skipped, 0 failed** (20.05 s) |

---

## 7. `task-8` albüm inceleme takipleri — tarihsel anlık görüntü (16.12.2026 ~14:30–14:40)

**Değişen dosyalar:** `tgapi/models.py` (`AlbumItem`/`AlbumRequest` docstring'leri + `thumbnail` açıklaması), `tgapi/main.py` (`POST /v1/albums` summary), `tgapi/worker.py` (`_run_album` docstring + modül açıklaması; ölü `items_meta.index` kaldırıldı), `tgapi/telegram_manager.py` (`get_message` 32-bit `message_id` koruması: `1..2147483647` dışı → RPC'siz `MESSAGE_NOT_FOUND` 404 retryable=false), `docs/openapi.json` (canlıdan yenilendi), `data/ALBUM_NOTES.md` (iptal/retry çift mesaj uyarısı, thumbnail, PID anlık görüntü notu), `README.md` / `docs/AI_KULLANIM.md` (retry/çift mesaj + thumbnail + iptal notları), `examples/curl_examples.sh` (ffmpeg fallback'te iki belge → `grouped=true` beklentisi), `tests/test_unit_album.py` (**yeni, 55 test**), `tests/QA-ALBUM-RAPORU.md` (bu sayı güncellemesi).

**Doğrulama sonuçları:**
- **Güncel anlık görüntü (Wave 1 + setup-web + MCP sonrası, VerifyFinal, 16.12.2026):** toplam collected **955** = **561 unit** + **394 integration**; `.venv/bin/python -m pytest -q -m unit` → **561 passed, 394 deselected, 0 skip**. Tam integration suite bu turda **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı). OpenAPI güncel **40 path / 46 işlem**; MCP `tools/list` **46 araç**; `docs/openapi.json` canlı şemayla birebir (sha256 `7c32490939996d24d55509bd991f7ac462c7b7936217bc82928aa299c8b330c1`).
- **Tarihsel anlık görüntü (Wave 1 + setup-web, 16.12.2026):** toplam collected **816** = **452 unit** + **364 integration**; `.venv/bin/python -m pytest -q -m unit` → **452 passed, 364 deselected, 0 skip**. Tam integration suite o doğrulamada **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı).
- **Tarihsel anlık görüntü (Minor 4 doküman doğrulaması, albüm turu 16.12.2026):** toplam collected **565** = **200 unit** + **365 integration**; `.venv/bin/python -m pytest -q -m unit` → **200 passed, 365 deselected, 0 skip**; `tests/test_unit_album.py` **55 collected**; `tests/test_api_guards.py` **3 passed**; `tests/test_api_openapi_snapshot.py` **1 passed**. Tam integration suite o doğrulamada **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı).
- Unit (`task-8`): `pytest tests/test_unit_*.py -q` → **200 passed** (`tests/logs/album_fixup_unit.log`). Dağılım: `test_unit_album.py` 55 (yeni; build_album_result homojen/karışık/tek öğe/legacy/kısmi grouped_id/size_ok/altyazı sonekleri, send_album koşu bölme + `SendMultiMediaRequest` argümanları, `_album_messages_from_result` eşleme/fallback, `get_message`/`ensure_message_exists` 32-bit sınırları, `AlbumRequest` doğrulamaları), `test_unit_db.py` 21, `test_unit_forward.py` 35, `test_unit_paths_auth_config.py` 37, `test_unit_upload_engine.py` 52.
- Hedefli canlı: `TGAPI_QA_TOKEN=alb16qa pytest tests/test_api_albums.py tests/test_api_topics.py tests/test_mcp.py tests/test_api_forward.py -q -rs` → **157 passed** (`tests/logs/album_fixup_live.log`); `me` en yüksek mesaj ID'si **510** idi, koşu sonrası **510** kaldı (yeni mesaj yok; albüm/forward fixture'ları replay).
- `examples/mcp_test.py` → **62/62** (`tests/logs/album_fixup_mcp.log`).
- `task-8` önceki hedefli birleşik koşu (**tam integration değil; tarihsel**): **427 passed, 1 skipped, 0 failed** (20.05 s) — `tests/logs/album_fixup_final.log`; `me` en yüksek ID koşu öncesi/sonrası **510** (yeni mesaj yok). Tek skip bilinen `test_api_resilience.py::test_restart_persistence`.
- Sunucu restart: `kill $(cat data/server.pid)` → yeni PID **1751284** (`data/server.pid`), `/v1/health` **200**; sonraki yenileme (lead; docstring/OpenAPI senkronu): PID **1754941**, `/v1/health` **200**.
- OpenAPI: güncel `docs/openapi.json` canlı `/openapi.json` / `create_app().openapi()` ile birebir (sha256 `7c32490939996d24d55509bd991f7ac462c7b7936217bc82928aa299c8b330c1`), **40 path / 46 işlem** (HTTP `DELETE` yok; `POST /v1/messages/delete` var). **Tarihsel (albüm turu):** 24 path / 27 işlem; o günkü sha256 `73a5607b9593484e31d85b425722b962097a371d812e5034fdbb59cb38f0d3e0` → `a4b991a44b1353b2694ef8d6876eb6832a39b71f8db396d1baa232ab280ddb74`.
- QA'nın `me` mesaj bütçesi değişmedi: bu takip oturumunda **yeni `me` mesajı 0**; mevcut en yüksek ID 510 (önceki batch 493–510).
