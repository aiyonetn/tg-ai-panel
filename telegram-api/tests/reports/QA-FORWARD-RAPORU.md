# QA — Forward (`POST /v1/forward`) test raporu (CONTRACT §18)

**Görev:** `task-3` — QA: forward testleri + sayı güncellemeleri (yeni `tests/test_api_forward.py`, `tests/test_api_topics.py` OpenAPI 23/26, `tests/test_mcp.py` 13 araç).
**Tarih:** 16.12.2026 (TSİ ~13:22–13:40) · **Sunucu:** `http://127.0.0.1:8099` (PID `1687810`; backend restart'ı sonrası; QA sunucuya dokunmadı) · **Hesap:** yalnız `test` (`a` hesabı kullanılmadı).
**Hazırlık beklemesi:** Canlı `/openapi.json`'da `/v1/forward` ve `mcp_server.py`'de `tg_forward` görülene kadar beklendi (backend + AI yüzeyi yazımı tamamlandıktan sonra koşuldu).
**Kapsam dosyaları (write scope `tests/**`):**
- `tests/test_api_forward.py` — **yeni**: 21 test (12 fonksiyon + parametrik doğrulama/link vakaları).
- `tests/test_mcp.py` — **güncellendi**: 12 → **13 araç** (`tg_forward`), 35 → **43 test** (yeni `tg_forward` şema kontrolleri + 7 parametrik doğrulama hatası + eksik parametre vakası).
- `tests/test_api_topics.py` — **güncellendi**: yalnız OpenAPI testi 22/25 → **23 path / 26 işlem**, beklenen küme ve metot haritasına `/v1/forward` (`POST`) eklendi; test adı `test_openapi_has_23_paths_with_topic_and_feature_paths`; diğer 54 topic testine dokunulmadı.
- `tests/qa_helpers.py` — `JOB_KINDS` tuple'ına `"forward"` eklendi (geriye dönük uyumlu; `assert_job_shape` forward job'larını tanır).
- `tests/QA-FORWARD-RAPORU.md` — bu rapor.

> **Dokunulmayanlar:** `tgapi/**`, `docs/**`, `mcp_server.py`, `tgapi_client.py`, `README.md`, `llms.txt`, `examples/**`, `data/**`, `scripts/**`, `CONTRACT.md`, diğer test dosyaları.

---

## 1. Özet

| Ölçüt | Sonuç |
|---|---|
| Final komutu | `TGAPI_QA_TOKEN=fw1216 .venv/bin/python -m pytest tests/test_api_topics.py tests/test_mcp.py tests/test_api_forward.py tests/test_api_health_auth.py tests/test_api_errors.py tests/test_api_reads.py tests/test_api_resilience.py tests/test_unit_*.py -q -rs` |
| Final sonuç | **299 passed, 1 skipped, 0 failed** (16.87 s) — `tests/logs/forward_final.log` |
| Dağılım | forward 21 · MCP 43 · topics 55 · health_auth 27 · errors 27 · reads 14 · resilience 3 (2 geçti + 1 bilinen skip) · unit 110 (21+37+52) |
| Tek skip | `tests/test_api_resilience.py::test_restart_persistence` — sunucuyu durdurmak backend/root koordinasyonu gerektirir (bilinen skip; QA sunucuya dokunmaz) |
| Forward tek başına | **21 passed** — `tests/logs/forward_run1.log` (ilk tam koşu); hata-kümesi ön koşusu **17 passed** — `tests/logs/forward_errors.log` |
| API yüzeyi | Canlı OpenAPI **23 path / 26 işlem**; `/v1/forward` mevcut; MCP `tools/list` **13 araç** (`tg_forward` mevcut) |
| P0 / P1 / P2 (açık) | **0 / 0 / 0** — ürün hatası bulunmadı (1 test düzeltmesi: MCP yerel doğrulama zarfında `request_id` null olabilir) |
| QA'nın yeni `me` mesajları | **490, 491, 492** (3 mesaj; `me` son ID **492**) — bkz. §4 |
| `me` yeni mesaj bütçesi | QA 3 mesaj (düz metin 1 + hide_author 1 + medya 1); backend kendi canlı doğrulamasında 485–489 üretti (QA değil); toplam batch 485–492 |
| Gruplar | QA tarafından gruplara yazma **0**; `a` hesabı **0**; Telegram'dan silme **0** |

**Kısa değerlendirme:** CONTRACT §18'in test edilebilir tüm davranışları canlıda doğrulandı: auth 401, doğrulama 422 (kaynak yok / ikisi birlikte / chat–message_id eksik / `drop_media_captions` + `hide_author=false` / `topic=0` / `extra=forbid` / `target` yok), `LINK_INVALID` 400, `TARGET_INVALID` 400, `ACCOUNT_UNKNOWN` 404, 202 `JobEnvelope` (`kind=forward`), idempotent replay 200 + `X-Idempotent-Replay: true`, çakışma 409, `me`→`me` düz metin / `hide_author=true` / `hide_author+drop_media_captions=true` forward'ları (`result` alanları + `verification` + yeni mesajın `GET /v1/messages?chat=me` listesinde doğrulanması), kaynak yok → failed `MESSAGE_NOT_FOUND`, `GET /v1/jobs?kind=forward`, failed job retry. OpenAPI 23/26 ve MCP 13 araç uyumlu.

---

## 2. `tests/test_api_forward.py` — test listesi (21 test)

Write scope: `tests/test_api_forward.py` (yeni). Canlı API'ye karşı; `api` fixture, `assert_ok`/`assert_error`, `assert_job_shape`, `wait_job`, `list_messages`. `POST /v1/forward` yoksa (probe 404) oturum fixture'ı skip eder; canlıda boş gövde 422 beklenir.

| Test | Kapsam / doğrulama |
|---|---|
| `test_forward_requires_auth_401` | Anahtarsız `POST /v1/forward` → 401 `UNAUTHORIZED` (retryable=false) |
| `test_forward_validation_422` (8 parametrik vaka) | 422 `VALIDATION_ERROR` (retryable=false): kaynak yok; `message_link` + `chat`/`message_id` birlikte; `chat` var `message_id` yok; `message_id` var `chat` yok; `drop_media_captions=true` + `hide_author=false` (`details.field == "drop_media_captions"`); `topic=0`; bilinmeyen ek alan (`extra="forbid"`); `target` yok |
| `test_forward_link_invalid_400` (3 parametrik) | `https://example.com/x`, `not-a-link`, `https://t.me/c/0/256` → 400 `LINK_INVALID` (retryable=false) |
| `test_forward_target_invalid_400` | Biçimi geçersiz `target` (`"gecersiz hedef!!"`) → 400 `TARGET_INVALID` (retryable=false); job oluşmaz |
| `test_forward_account_unknown_404` | Bilinmeyen hesap → 404 `ACCOUNT_UNKNOWN` (retryable=false) |
| `test_forward_text_me_to_me` | `me` mevcut metin mesajı (dinamik seçim; koşuda **483**) → `me`: 202 job `kind=forward`; `/wait` done; `result` §18 alanları (`message_id` int ve kaynaktan büyük, `chat_id`, `topic=null`, ISO `date`, `source.chat/message_id/message_link/topic`, `hide_author=false`, `drop_media_captions=false`, `forwarded_from` yapısı, `verification={author_hidden:null, caption_dropped:null}`); `GET /v1/jobs/{id}` aynı sonuç; yeni mesaj `GET /v1/messages?chat=me` listesinde id = `result.message_id`, metin kaynakla aynı |
| `test_forward_hide_author_true` | Aynı metin kaynağı + `hide_author=true` → done; `forwarded_from=null`; `verification.author_hidden=true`, `caption_dropped=null`; yeni mesajda metin korunur; `GET /v1/jobs/{id}` aynı |
| `test_forward_media_drop_media_captions` | Caption'lı küçük medya (dinamik seçim; koşuda video **484**, caption'lı) + `hide_author=true` + `drop_media_captions=true` → done; `verification.caption_dropped=true`, `author_hidden=true`; yeni mesajda metin/caption boş, medya korunur (document size aynı); `GET /v1/jobs/{id}` aynı |
| `test_forward_source_not_found_job_failed` | `chat=me, message_id=999999999` → 202 `kind=forward` → `/wait` failed `MESSAGE_NOT_FOUND` (retryable=false, `result=null`) |
| `test_forward_failed_job_retry` | Failed forward job → `POST /v1/jobs/{id}/retry` → 202 yeni job (`kind=forward`, `idempotency_key="retry:<id>"`, `request` kaynakla aynı) → yine failed `MESSAGE_NOT_FOUND` (retryable=false, `result=null`); mesaj oluşmaz |
| `test_forward_idempotency_replay_and_conflict` | `idempotency_key` ile ilk istek 202 → aynı gövde tekrar **200** + `X-Idempotent-Replay: true` + aynı job ID; farklı gövde aynı anahtar → **409** `IDEMPOTENCY_CONFLICT` (retryable=false). Kaynak bilinçli olarak olmayan mesaj (999999999): job failed olur, yeni `me` mesajı oluşmaz |
| `test_forward_jobs_kind_filter` | `GET /v1/jobs?kind=forward` yalnız forward job'ları; oluşan forward job'ı listede; `kind=forward&status=done` listesinde de var, `result.message_id` aynı |

**Mesaj bütçesi tasarımı:** Mesaj oluşturan 3 fixture (`text_forward`, `hide_author_forward`, `media_forward`) `run_token`'a bağlı deterministik idempotency anahtarı (`fwd-<token>-text|hide|media`) kullanır; aynı `TGAPI_QA_TOKEN` ile tekrar koşuda yeni mesaj oluşturmaz (200 replay). Önceki koşudan başarısız job replay edilirse fixture `POST /v1/jobs/{id}/retry` ile yeniden dener. Kaynak seçimi sabit ID'ye bağımlı değildir: `GET /v1/messages?chat=me&limit=100` içinden ≤ 484 ID'li medyasız metin mesajı ve caption'lı küçük medya (video tercih edilir) seçilir.

---

## 3. `tests/test_mcp.py` ve `tests/test_api_topics.py` güncellemeleri

**`tests/test_mcp.py` (35 → 43 test):**
- `EXPECTED_TOOLS` 12 → 13: `tg_forward` eklendi.
- `test_mcp_tools_list_has_twelve_tools_with_schemas` → `test_mcp_tools_list_has_thirteen_tools_with_schemas`; 12 → 13 sayı kontrolleri, docstring §18.
- `tg_forward` şema kontrolleri eklendi: `required == {"target"}`; `message_link`, `chat`, `message_id`, `topic`, `hide_author`, `drop_media_captions`, `account`, `idempotency_key`, `wait_seconds` opsiyonel parametreler; tipler (`target`/`message_link`/`chat` string, `message_id`/`topic` integer min 1, `hide_author`/`drop_media_captions` boolean, `idempotency_key` string).
- `test_mcp_missing_required_params_is_error` parametrik listesine `("tg_forward", {})` eklendi.
- Yeni `test_mcp_tg_forward_validation_errors_is_error` (7 parametrik vaka): target yok; kaynak yok; chat var message_id yok; message_id var chat yok; `message_link` + chat/message_id birlikte; `drop_media_captions=true` + `hide_author=false`; `message_id=0` → `isError=true`, `ok=false`, `error.code="VALIDATION_ERROR"`, mesaj dolu, `request_id` anahtarı var. **Canlı `me` mesajı oluşturulmaz** (doğrulama hataları API'ye gitmeden/`create_forward` çağrılmadan döner).
- Docstring güncellendi: 13 araç, `tg_forward`, gerçek forward/send/download çağrısı yapılmadığı belirtildi.

**`tests/test_api_topics.py`:**
- `TOTAL_PATHS = 23`, `TOTAL_OPERATIONS = 26`; `FEATURE_PATHS`/`FEATURE_METHODS` içine `/v1/forward: {"post"}` eklendi; yorumlar ve hata mesajları 22/25 → 23/26 güncellendi.
- Test adı `test_openapi_has_23_paths_with_topic_and_feature_paths`; docstring "CONTRACT §10 + §11–§16 + §18".
- Diğer topic testleri değişmedi; dosya yalnız GET + 405 metot reddi istekleri yapar (gönderim yok).

---

## 4. Canlı kanıt: QA'nın yeni `me` mesajları

Kaynaklar: `me` mevcut **483** (metin, `TGAPI FEAT feat1216 reply`) ve **484** (küçük video + caption, 5390 B `feat_feat1216_clip.mp4`).

| Yeni `me` mesaj ID | Kaynak | Tür / ayar | Job ID | Sonuç özeti |
|---|---|---|---|---|
| **490** | 483 (metin) | düz forward (`hide_author=false`, `drop_media_captions=false`) | `job_586a3d3e8c80` | done; `forwarded_from=null`; `verification={author_hidden:null, caption_dropped:null}`; metin aynı |
| **491** | 483 (metin) | `hide_author=true` | `job_147d6b745c4c` | done; `forwarded_from=null`; `verification={author_hidden:true, caption_dropped:null}`; metin aynı |
| **492** | 484 (video + caption) | `hide_author=true` + `drop_media_captions=true` | `job_4f4daf3e7986` | done; `forwarded_from=null`; `verification={author_hidden:true, caption_dropped:true}`; caption/metin `""`, video korunmuş (5390 B) |

Ortak `result` alanları (üçünde de): `chat_id=8880571411`, `topic=null`, `date` ISO 8601 UTC, `source.chat={id:8880571411, title:"jake", type:"user", username:null, is_forum:false}`, `source.message_link=null`, `source.topic=null`, `source.message_id=483|484`.

> **Not:** Bu batch'te `me`'ye eklenen toplam mesajlar **485–489** (backend'in kendi canlı doğrulaması: 485/486/487 `me`→`me`, 488/489 grup→`me`) + QA'nın **490–492** = **485–492** (8 mesaj). QA'nın kendi bütçesi **3** mesajdır; tekrar koşu (aynı `TGAPI_QA_TOKEN=fw1216`) yeni mesaj oluşturmadı (`me` son ID 492'de kaldı). Mesajlar silinmedi; `a` hesabı ve gruplara yazma kullanılmadı.

**Idempotency / jobs kontrolü (koşu sonrası):** `GET /v1/jobs?kind=forward&account=test&limit=100` → tümü `kind=forward`; QA'nın 3 done job'ı yukarıdaki 3 job. Tekrar koşuda idempotent replay 200 döndü, yeni done forward job oluşmadı (yalnız `message_id=999999999` kaynaklı failed job'lar eklendi; mesaj yok).

---

## 5. Bulgular, sınırlar, riskler

1. **Açık ürün hatası yok (P0/P1/P2 = 0).** Tüm §18 doğrulamaları, hata kodları, idempotency, job/retry, `jobs?kind=forward`, sonuç alanları ve yeni mesaj doğrulaması canlıda beklendiği gibi çalıştı.
2. **`me`→`me` forward'ında Telegram `fwd_from` başlığı döndürmüyor:** `forwarded_from=null` (hem `hide_author=false` hem `true`). Bu nedenle `me` kaynağında `hide_author=false` ile `forwarded_from` dolu senaryosu gözlenemez; `author_hidden=false` durumu bu testle üretilemez. Backend `data/FORWARD_NOTES.md`'de grup→`me` forward'ıyla (488 dolu başlık, 489 `hide_author=true` → başlık yok) bunu ayrıca doğrulamış; QA mesaj bütçesi ve kural gereği (gruplara yazma yok; yalnız `me` hedefi) grup kaynaklı forward yapmadı. Gruptan **okuma** da QA forward testlerinde kullanılmadı.
3. **`FORWARD_NOT_ALLOWED` (403, `ChatForwardsRestrictedError`) canlı test edilemedi:** erişilebilir kaynaklarda korunan içerik yok; backend notunda da sınır olarak kayıtlı. `FORWARD_FAILED` (502) da canlı zorlanmadı.
4. **`topic` (hedef forum konusu / `top_msg_id`) başarılı akışı canlı test edilmedi:** hedef forum grubuna yazmak gruplara yazma kuralına girer; yalnız `topic=0` → 422 doğrulaması test edildi. `topic` doğrulama dışı başarılı forward kapsam dışı bırakıldı (backend notuyla aynı sınır).
5. **`ACCOUNT_NOT_AUTHORIZED` (409) test edilmedi:** tek yetkili oturum (`test`) var; yetkisiz oturum senaryosu bu ortamda yok (backend notuyla aynı sınır).
6. **MCP yerel argüman doğrulama zarfı:** `tg_forward` geçersiz argümanları HTTP'ye gitmeden `ToolValidationError` ile döner; zarf `{"ok":false,"error":{"code":"VALIDATION_ERROR",...},"request_id":null,"hint":...}` biçimindedir (mevcut MCP aracı davranışıyla tutarlı; `request_id` anahtarı vardır, değeri `null`). İlk koşuda test bu alanın string olmasını beklediği için 7 kırmızı verdi; test mevcut kalıba uyarlandı (ürün değişikliği gerekmedi).
7. **Kaynak seçimi:** Testler 483/484 gibi sabit ID'lere bağımlı değildir; `me` listesindeki ≤ 484 ID'li metin ve caption'lı küçük medya mesajlarından seçim yapar. `me`'ye bu batch'te 8 yeni mesaj eklendiği için ≤ 484 sınırı kaynakları (483/484) yeni forward çıktılarından (485+) ayırır.
8. **Koordinasyon:** Canlı koşu öncesi `/openapi.json` → `/v1/forward` var (23 path / 26 işlem) ve `mcp_server.py` → `tg_forward` var (13 araç) doğrulandı. `examples/mcp_test.py` `tg_forward`'ı yalnız şema + doğrulama çağrılarıyla test eder (gerçek forward yok); `test_examples_mcp_test_script` geçti.

---

## 6. Loglar

| Dosya | İçerik |
|---|---|
| `tests/logs/forward_errors.log` | Forward hata-kümesi ön koşusu: **17 passed, 4 deselected** (auth/validation/link/target/account/source_not_found/retry/idempotency; mesaj oluşturmaz) |
| `tests/logs/forward_run1.log` | `test_api_forward.py` ilk tam koşu: **21 passed** |
| `tests/logs/forward_final.log` | **Definitive final koşu:** topics + MCP + forward + health_auth + errors + reads + resilience + unit → **299 passed, 1 skipped, 0 failed** (16.87 s) |
