# Forward (`POST /v1/forward`) — Uygulama ve Canlı Doğrulama Notları (16.12.2026)

CONTRACT §18 uygulaması (`api-backend`). Sürüm `0.1.0` kalır; yalnız ekleme.
Canlı testler yalnızca `test` hesabıyla, hedef YALNIZ `me` (Kaydedilenler) olacak şekilde yapıldı.
Gruplara yazma yapılmadı, `a` hesabı kullanılmadı, Telegram'dan hiçbir mesaj silinmedi.

## 1. Değişen dosyalar

| Dosya | Değişiklik |
|---|---|
| `tgapi/models.py` | `ForwardRequest` (`extra="forbid"`, `model_validator` ile `drop_media_captions ⇒ hide_author`), `Job.kind` Literal'ına `"forward"` |
| `tgapi/errors.py` | `FORWARD_FAILED` (502, retryable=true), `FORWARD_NOT_ALLOWED` (403, retryable=false); model doğrulama hatasında `details.field` çıkarımı |
| `tgapi/main.py` | `POST /v1/forward` ucu, `_VALID_KINDS` += `"forward"`, `/v1/jobs?kind=` açıklaması, OpenAPI `forward` tag'i |
| `tgapi/telegram_manager.py` | `forward_messages(...)` metodu; `_run_telegram` opsiyonel `error_code` + `ChatForwardsRestrictedError` → `FORWARD_NOT_ALLOWED` |
| `tgapi/worker.py` | `_run_forward`, `build_forward_result`, `forwarded_from_summary`; durum makinesi `queued → running → done/failed/canceled` |
| `docs/openapi.json` | Canlı `/openapi.json`'dan yenilendi (23 path / 26 işlem) |
| `scripts/smoke_test.py` | `test_forward` bölümü + `EXPECTED_PATHS`'a `/v1/forward` |
| `data/FORWARD_NOTES.md` | Bu dosya |

## 2. Uç ve istek şeması

`POST /v1/forward` → **202** `JobEnvelope` (`job.kind="forward"`, ilk durum `queued`); idempotent replay **200** + `X-Idempotent-Replay: true`.

```json
{
  "account": "test",
  "message_link": "https://t.me/c/3930719892/256",
  "chat": null, "message_id": null,
  "target": "me",
  "topic": null,
  "hide_author": false,
  "drop_media_captions": false,
  "idempotency_key": null
}
```

- `account` opsiyonel (vars. `test`); bilinmeyen hesap → 404 `ACCOUNT_UNKNOWN`.
- Kaynak: **ya** `message_link` **ya** `chat` + `message_id`.
  - İkisi birlikte / ikisi de yok / `chat` var `message_id` yok / `message_id` var `chat` yok → 422 `VALIDATION_ERROR`
    (`details={"fields": [...]}` ya da `details={"field": "chat"|"message_id"}`).
  - `message_link` biçimleri §15 ile aynı (`parse_message_link`): `https://t.me/c/<internal>/<msg>`, `.../<topic>/<msg>`,
    `https://t.me/<username>/<msg>`, `http://`, şemasız `t.me/`, `www.`; geçersiz → 400 `LINK_INVALID`.
  - `chat` (`me`, sayısal ID, `@kullanıcıadı`) `normalize_target` ile normalize edilir; geçersiz biçim → 400 `TARGET_INVALID`.
- `target` zorunlu: `normalize_target` (sayısal ID, `@kullanıcıadı`, `me`). **İstek oluşturulurken eager çözülür**:
  çözülemezse 400 `TARGET_INVALID`; hesap oturumu yetkisizse 409 `ACCOUNT_NOT_AUTHORIZED`; job oluşmaz.
- `topic` (opsiyonel, `>=1`): hedef forum konusu; Telegram `ForwardMessagesRequest`'e `top_msg_id` olarak gider.
- `hide_author` (vars. false) → `drop_author=hide_author`.
- `drop_media_captions` (vars. false) → `drop_media_captions=true`; `hide_author=true` olmadan **422 `VALIDATION_ERROR`**,
  `details={"field": "drop_media_captions", "errors": [...]}` (pydantic `model_validator` + `errors.py` zarfı).
- `extra="forbid"`: bilinmeyen alan → 422 `VALIDATION_ERROR`.
- `idempotency_key` (1..128): kapsam `(account, "forward", key)`; request hash normalize edilmiş
  `{account, message_link, chat, message_id, source_topic, target, topic, hide_author, drop_media_captions}` içerir.
  Aynı istek → 200 replay; farklı istek → 409 `IDEMPOTENCY_CONFLICT`.
- `GET /v1/jobs?kind=forward` geçerlidir; geçersiz kind → 422 (`allowed: [upload, send_message, download, forward]`).

### Job `request` özeti (örnek, `job_f16a12b5b63b`)

```json
{
  "account": "test",
  "chat": "me",
  "drop_media_captions": false,
  "hide_author": false,
  "message_id": 483,
  "message_link": null,
  "source_topic": null,
  "target": "me",
  "topic": null
}
```

- `chat`/`message_id`: çözülmüş kaynak (link verildiyse `parse_message_link` sonucu).
- `source_topic`: kaynak linkten gelen topic (varsa); `topic`: hedef forum konusu (istek gövdesi).
- `topic`/`source_topic`/`message_link`/`hide_author`/`drop_media_captions` dahil tüm normalize alanlar hash'e girer.

### Worker akışı

1. `manager.get_message(account, chat, message_id)` → kaynak `(entity, message)`; mesaj yoksa job **failed `MESSAGE_NOT_FOUND`** (404, retryable=false).
2. `manager.resolve_entity(account, target)` → hedef.
3. `cancel_event` kontrolleri (kaynak/hedef öncesi); tek RPC: `client.forward_messages(entity, message_id, from_peer=source_entity, top_msg_id=topic?, drop_author=hide_author, drop_media_captions=...)`.
4. `queued → running → done/failed/canceled` (`sending` yok).
5. Hatalar: flood/slow-mode → `FLOOD_WAIT` (429, retryable=true, `_run_telegram` politikası);
   `ChatForwardsRestrictedError` → `FORWARD_NOT_ALLOWED` (403, retryable=false);
   diğer RPC/bağlantı → `FORWARD_FAILED` (502, retryable=true); kaynak/hedef yoksa sırasıyla `MESSAGE_NOT_FOUND`/`TARGET_INVALID`.

### Sonuç `result` (done)

```json
{"message_id": 540, "chat_id": 8880571411, "topic": null, "date": "2026-12-16T12:00:00Z",
 "source": {"chat": {"id": 8880571411, "title": "...", "type": "user", "username": "...", "is_forum": false},
            "message_id": 480, "message_link": null, "topic": null},
 "hide_author": false, "drop_media_captions": false,
 "forwarded_from": {"from_id": 8880571411, "from_name": null, "date": "...", "channel_post": null, "post_author": null},
 "verification": {"author_hidden": null, "caption_dropped": null}}
```

- `forwarded_from`: sonuç mesajının `fwd_from` başlığından güvenli özet (`from_id` sayısal peer ID, `from_name`, `date`, `channel_post`, `post_author`); başlık yoksa `null`.
- `verification.author_hidden`: `hide_author=true` ise `fwd_from` yoksa **veya** `from_id`/`from_name`/`channel_post`/`post_author` alanlarının hiçbiri dolu değilse `true`; aksi halde `false`; `hide_author=false` ise `null`.
- `verification.caption_dropped`: `drop_media_captions=true` ise sonuç mesajının caption/metni (`raw_text`/`message`) boşsa `true`, doluysa `false`; aksi halde `null`.
- `source.chat` mevcut `chat_profile` çıktısıdır (id, title, type, username, is_forum — `is_forum` additive).
- `source.message_link` istekte verildiyse echo, `chat`+`message_id` ise `null`; `source.topic` linkten gelen topic, yoksa `null`.

## 3. Hata kodları

| Kod | HTTP | retryable | Durum |
|---|---|---|---|
| `VALIDATION_ERROR` | 422 | false | kaynak kombinasyonu, `drop_media_captions` hide_author'sız, extra alan, eksik `target`, geçersiz `topic` |
| `LINK_INVALID` | 400 | false | `message_link` biçimi geçersiz |
| `TARGET_INVALID` | 400 | false | hedef biçimi geçersiz / hedef çözülemedi (eager, job oluşmaz; worker'da da) |
| `ACCOUNT_UNKNOWN` | 404 | false | bilinmeyen hesap |
| `ACCOUNT_NOT_AUTHORIZED` | 409 | false | oturum yetkisiz (`resolve_entity`/`get_client`) |
| `IDEMPOTENCY_CONFLICT` | 409 | false | aynı anahtar + farklı istek |
| `MESSAGE_NOT_FOUND` | 404 (job error) | false | kaynak mesaj yok (worker) |
| `FLOOD_WAIT` | 429 (job error) | true | flood/slow-mode sınırı aşıldı |
| `FORWARD_NOT_ALLOWED` | 403 (job error) | false | `ChatForwardsRestrictedError` |
| `FORWARD_FAILED` | 502 (job error) | true | diğer RPC/bağlantı hataları, boş forward yanıtı |

(Uçun kendisi job oluşturduktan sonra hata döndürmez; worker hataları `job.error` olarak terminal `failed` durumda görünür.)

## 4. Canlı doğrulama sonuçları

Sunucu: `http://127.0.0.1:8099`, yeni PID **1687810** (`data/server.pid`), health 200, `version 0.1.0`, `aes_backend=cryptg`.
Kaynak olarak `me`'deki mevcut `483` (metin) ve `480` (caption'lı küçük video) kullanıldı.

| # | Senaryo | Beklenen | Sonuç |
|---|---|---|---|
| 1 | `POST /v1/forward` `chat=me, message_id=483, target=me`, idempotency key `fwd-be-plain-1797415814` | 202, `kind=forward`, `queued` → done | **202**, `job_f16a12b5b63b`, done; yeni `me` mesajı **485**; `forwarded_from=null`; `verification={author_hidden:null, caption_dropped:null}` |
| 2 | Aynı gövde aynı key ile tekrar | 200 + `X-Idempotent-Replay: true`, aynı job | **200**, başlık `x-idempotent-replay: true`, aynı `job_f16a12b5b63b` |
| 3 | Aynı key, farklı gövde (`hide_author=true`) | 409 `IDEMPOTENCY_CONFLICT` | **409**, `existing_job_id=job_f16a12b5b63b` |
| 4 | `hide_author=true`, `483→me` | 202 → done, `author_hidden=true` | **done**, `job_48820e9ffca9`, yeni mesaj **486**; `forwarded_from=null`, `author_hidden=true`, `caption_dropped=null` |
| 5 | `hide_author=true, drop_media_captions=true`, `480→me` (video + caption) | 202 → done, caption düşer | **done**, `job_63a878f89e46`, yeni mesaj **487**; video korunur (`tgai_feat_clip.mp4`, 5390 B, 1.0s/160×120), metin `""`; `forwarded_from=null`, `author_hidden=true`, `caption_dropped=true` |
| 6 | Grup kaynağı (salt okunur): `-1004499591562` mesaj `321` ("S04E24", başka gönderen) → `me`, düz | `forwarded_from` başlıkla dolu | **done**, `job_697d52ed60e8`, yeni mesaj **488**; `forwarded_from={from_id:6147272956, from_name:null, date:"2026-10-01T07:20:38Z", channel_post:null, post_author:null}`, `author_hidden=null` |
| 7 | Aynı grup kaynağı → `me`, `hide_author=true` | başlık yok, `author_hidden=true` | **done**, `job_d90a5212936d`, yeni mesaj **489**; `forwarded_from=null`, `author_hidden=true` |
| 8 | Kaynak yok: `chat=me, message_id=999999999, target=me` | 202 → job failed `MESSAGE_NOT_FOUND` | **202** → failed, `job_273f059dd019`, `error={code:"MESSAGE_NOT_FOUND", retryable:false}` |
| 9 | Başarısız job retry (`POST /v1/jobs/job_273f059dd019/retry`) | 202 yeni `forward` job, yine failed | **202**, `job_c7555f79fe94`, failed `MESSAGE_NOT_FOUND` |
| 10 | `GET /v1/jobs?kind=forward&limit=10` | yalnız forward job'ları | **200**, `count=5`, `total=5`, tümü `kind=forward`, beklenen job'lar dahil |
| 11 | `GET /v1/jobs?kind=bogus` | 422 `VALIDATION_ERROR` | **422**, `allowed: [upload, send_message, download, forward]` |
| 12 | SSE `GET /v1/jobs/job_273f059dd019/events` | `event: job` + `event: end` | **akış doğrulandı** (`kind:"forward"`, `status:"failed"`, `event: end`) |
| 13 | Validation: iki kaynak / kaynak yok / `chat` yalnız / `message_id` yalnız | 422 `VALIDATION_ERROR` | **422** (`fields` / `field`) |
| 14 | Validation: `hide_author=false, drop_media_captions=true` | 422 `VALIDATION_ERROR`, `details.field=drop_media_captions` | **422**, `details={errors:[...], field:"drop_media_captions"}` |
| 15 | Validation: geçersiz link (`https://example.com/x`) | 400 `LINK_INVALID` | **400** `LINK_INVALID` |
| 16 | Validation: bilinmeyen alan (`bogus`) | 422 `VALIDATION_ERROR` | **422** `extra_forbidden` |
| 17 | Hedef: biçim geçersiz (`!!!`) / çözülemeyen `@zz_tgai_nonexistent_9q7x` | 400 `TARGET_INVALID`, job oluşmaz | **400** `TARGET_INVALID` (her ikisi) |
| 18 | Bilinmeyen hesap (`account=yok`) | 404 `ACCOUNT_UNKNOWN` | **404** `ACCOUNT_UNKNOWN` |
| 19 | Auth'suz `POST /v1/forward` | 401 `UNAUTHORIZED` | **401** `UNAUTHORIZED` |

### Yeni `me` mesaj ID'leri (silinmedi; küçük)

- **485**: `483` metin forward'ı (düz; `hide_author=false`, `drop_media_captions=false`).
- **486**: `483` metin forward'ı (`hide_author=true`).
- **487**: `480` video forward'ı (`hide_author=true`, `drop_media_captions=true`; caption boş, video korunmuş).
- **488**: grup `321` ("S04E24") düz forward'ı (`forwarded_from` dolu).
- **489**: grup `321` forward'ı (`hide_author=true`; `forwarded_from=null`).

Toplam 5 yeni `me` mesajı (485–489). Hedef "2–4" idi; `forwarded_from`/`hide_author` davranışını `me→me`
forward'ıyla ayırt edemediğimiz için (aşağıya bakın) 2 ek grup→me forward'ı yapıldı (kaynak okuma; gruba yazma yok).
Grup kaynağı `-1004499591562` (Adventure Time | Arşiv) mesaj `321`; salt okunur kullanıldı.

## 5. Gözlemlenen `drop_author` / `drop_media_captions` davranışı (Telethon 1.46)

1. **`me → me` forward'ında Telegram `fwd_from` başlığı döndürmüyor** (kaynak ve hedef aynı hesap/Kaydedilenler):
   - `hide_author=false` → `forwarded_from=null` (485).
   - `hide_author=true` (`drop_author=true`) → `forwarded_from=null` (486).
   - Yani `me→me` forward'ında `hide_author` farkı sonuç mesajının başlığında görünmüyor; bu yüzden
     `verification.author_hidden` her iki durumda da `me` kaynağında anlamlı ayrım vermiyor (`hide_author=false` → `null`,
     `hide_author=true` → `true`). `forwarded_from` alanının gerçek davranışı **grup→me** forward'ıyla gözlemlendi (488/489).
2. **Başka bir sohbetten (grup) düz forward** (488): `fwd_from` gelir; `from_id` sayısal kullanıcı peer ID'si
   (`6147272956`), `from_name=null`, `date` orijinal gönderim tarihi (`2026-10-01T07:20:38Z`), `channel_post=null`,
   `post_author=null`. `verification.author_hidden=null` (hide_author=false olduğu için).
3. **`hide_author=true` (`drop_author=true`) ile forward** (489): `fwd_from` tamamen `null`; mesaj metni korunur;
   `verification.author_hidden=true`. Yani `drop_author=true` Telegram tarafından başlığı kaldırıyor.
4. **`drop_media_captions=true` + `hide_author=true`** (487, kaynak 480 caption'lı video): video medyası
   (document id/name/size/çözünürlük) korunuyor, caption tamamen boşalıyor (`text=""`);
   `verification.caption_dropped=true` (`raw_text`/`message` boş). `drop_media_captions=true` `drop_author=true`
   olmadan Telegram tarafından reddedileceği için istek katmanında 422 ile engellendi.
5. Telethon'un `forward_messages` dönüşü `ForwardMessagesRequest` yanıtındaki `UpdateNewMessage.message`'dır;
   `fwd_from` bu mesajdan okunur. Başarılı tek mesaj forward'ında `Message` (tek öğe) döner; worker bunu kullanır.

## 6. OpenAPI / smoke

- `docs/openapi.json` canlı `GET /openapi.json` yanıtından kaydedildi; sha256 canlı ile birebir aynı:
  `68421f907eaa8b2257f12bc5db6c65210f4154cc5504384d7207a7391d9a318f` (86608 bayt).
- **23 path / 26 işlem**; `/v1/forward` `tags: ["forward"]`, `Job.kind` enum `upload|send_message|download|forward`.
- `scripts/smoke_test.py` güncellendi (`test_forward`: 202/kind, replay 200+başlık, 409 çakışma, done/result alanları,
  `drop_media_captions` 422, iki kaynak 422, kaynak yok → failed `MESSAGE_NOT_FOUND`, `GET /v1/jobs?kind=forward`).
  Bu batch'te canlı smoke'un tamamı çalıştırılmadı (gerçek gönderimleri tekrarlamamak için); dosya derlenir durumda.
- Mevcut unit testler: `pytest tests/test_unit_db.py tests/test_unit_paths_auth_config.py tests/test_unit_upload_engine.py`
  → **110 passed** (değişiklik öncesi/sonrası aynı).
- QA aksiyonu: `tests/test_api_topics.py::test_openapi_has_14_paths_and_topic_paths` (14 path sabiti) ve eski 22 path
  bekleyen testler artık **23 path / 26 işlem** beklemeli; `tests/**` backend kapsamı dışında olduğu için dokunulmadı.

## 7. Bilinen sınırlar / riskler

1. **`ChatForwardsRestrictedError` canlı test edilemedi** (erişilebilir kaynaklarda korunan içerik yok; grupların
   iletilmesi serbest). Kod: `_run_telegram` RPC yakalamasında `isinstance(exc, ChatForwardsRestrictedError)` ve
   `error_code == "FORWARD_FAILED"` → `FORWARD_NOT_ALLOWED` (403, retryable=false). Birim testle sınırlı doğrulanabilir.
2. **`topic` / `top_msg_id` canlı test edilemedi**: forum grubundaki bir konuya forward yazmak gruplara yazma
   kuralına girer; yalnızca parametre iletimi (`top_msg_id`, `ForwardMessagesRequest` alanı) kod düzeyinde hazır.
   Hedef forum olmayan bir sohbette `topic` gönderilirse Telegram RPC hatası → `FORWARD_FAILED` (502) döner.
3. **`message_link` yalnız `me` kaynaklı değil, link biçimi doğrulandı** (geçersiz link 400 `LINK_INVALID`);
   geçerli bir `t.me/c/...` linkiyle canlı kaynak erişimi (özellikle `/c/` internal-ID eşlemesi) bu testte kullanılmadı;
   §15'teki aynı `parse_message_link` + worker `get_message` yolu kullanılır.
4. **Albüm/çoklu mesaj kapsam dışı** (tek `message_id`); `as_album` gönderilmez. Servis mesajları / iletilemeyen
   mesajlar Telegram RPC hatasına göre `FORWARD_FAILED` (veya `FORWARD_NOT_ALLOWED`) olur.
5. **İptal tek RPC ortasında kesilmez**: `cancel_event` RPC öncesi kontrol edilir; RPC uçuşta ise tamamlanıp mesaj
   oluşabilir (`send_message` ile aynı davranış). Kuyrukta ise anında `canceled`.
6. **`forwarded_from.from_id`** `utils.get_peer_id` ile sayısal peer ID'ye çevrilir (kullanıcı için pozitif kullanıcı ID'si,
   kanal için `-100...`). `from_name` yalnız Telegram'ın sağladığı durumlarda (ör. imzalı kanal gönderileri) dolu olur.
7. **`author_hidden` yorumu**: `hide_author=true` iken `fwd_from` başlığında `from_id`, `from_name`, `channel_post`,
   `post_author` alanlarından **hiçbiri** dolu değilse `true`; bir tanesi bile doluysa `false`. `me` kaynağında başlık
   hiç gelmediği için `hide_author=false` ve `true` aynı `forwarded_from=null` sonucunu verir (yukarıdaki §5.1).
8. **Sonuç `result` şeması** sözleşmedeki alanlarla sabit; `source.chat` içindeki `is_forum` mevcut `chat_profile`
   çıktısından gelir (additive). Yeni alan eklenmedi.
9. **Test mesajları silinmez** (silme yok): 485–489 Kaydedilenler'de kalır.

## 8. Sunucu / sağlık

- Restart: `kill $(cat data/server.pid)` → `nohup bash run.sh >> data/server.log 2>&1 & echo $! > data/server.pid`.
- Yeni PID: **1687810**; `GET /v1/health` → 200 (`status:"ok"`, `version:"0.1.0"`, `aes_backend:"cryptg"`,
  `accounts:["test","a"]`, `default_account:"test"`).
- OpenAPI: canlı `/openapi.json` == `docs/openapi.json` (23 path / 26 işlem; yukarıdaki sha256).

## 9. İnceleme takipleri (16.12.2026)

Forward incelemesi (karar: GEÇTİ) sonrası takip değişiklikleri. Kapsam yalnız
`tgapi/telegram_manager.py`, `tgapi/worker.py`, `data/FORWARD_NOTES.md`,
`tests/test_unit_forward.py`; API sözleşmesi/şema değişmedi.

### 9.1 `get_message` `error_code` davranışı (Minor 2)

- `TelegramManager.get_message(account, chat, message_id, *, error_code="UPLOAD_FAILED")` artık
  opsiyonel `error_code` alır ve `_run_telegram(..., error_code=error_code)` ile RPC/bağlantı hatalarını
  bu kodla raporlar. Mesaj yoksa yine 404 `MESSAGE_NOT_FOUND` (retryable=false) döner.
- `worker._run_forward` kaynak çağrısında `get_message(account, chat_raw, message_id, error_code="FORWARD_FAILED")`
  geçirir; kaynak `get_messages` RPC/bağlantı hataları `FORWARD_FAILED` (502, retryable=true) olur.
  `ChatForwardsRestrictedError` + `error_code="FORWARD_FAILED"` → `FORWARD_NOT_ALLOWED` (403, retryable=false)
  eşlemesi korunur; `forward_messages` zaten `FORWARD_FAILED` geçiyordu.
- Download/send/read'in mevcut `get_message` çağrıları değişmedi: varsayılan `UPLOAD_FAILED` ile aynı davranış.
- Bilinen minor: kaynak `chat` çözümlenemezse `resolve_entity` kaynak çağrısı içinde de çalışır ve
  `TARGET_INVALID` (400) döndürür; hata mesajı "Hedef çözümlenemedi" diyebilir. Hedef eager çözüldüğü
  için normalde yalnızca kaynak sohbet için görülür; bu notla bırakıldı, büyük refactor yapılmadı.

### 9.2 Link idempotency hash davranışı (Minor 3 — doküman notu, davranış değişmedi)

- Idempotency kapsamı `(account, "forward", key)`; request hash normalize edilmiş
  `{account, message_link, chat, message_id, source_topic, target, topic, hide_author, drop_media_captions}`
  alanlarını içerir. `message_link` ile `chat`+`message_id` birbirinin yerine geçmez; aynı kaynağın
  farklı link yazımı (ör. `t.me/...` ile `https://t.me/...`) veya link ↔ `chat`+`message_id` farkı
  **farklı** request hash üretir.
- Sonuç: aynı `idempotency_key` ile bu tür yazımlar → 409 `IDEMPOTENCY_CONFLICT`; farklı key → yeni job.
  Bu davranış download (§15) idempotency'siyle bilinçli olarak tutarlı bırakıldı ve değiştirilmedi.

### 9.3 `caption_dropped` ve metin mesajı davranışı

- `drop_media_captions=true` iken sonuç mesajının metni `raw_text` (`None`/yoksa `message`) üzerinden
  `str(...).strip()` ile değerlendirilir: boş veya yalnızca boşluk (whitespace) → `caption_dropped=true`;
  dolu → `false`. `drop_media_captions=false` → `null`.
- Metin mesajında `drop_media_captions=true` (`hide_author=true` ile) Telegram **metni korur**;
  sonuç mesajının `raw_text`'i dolu olduğu için `caption_dropped=false` raporlanır (caption düşmüş sayılmaz).
- `hide_author=true` iken `fwd_from` başlığındaki `from_id`/`from_name`/`channel_post`/`post_author`
  alanlarının hiçbiri dolu değilse `author_hidden=true`, biri bile doluysa `false`; `hide_author=false` → `null`.

### 9.4 Birim testler

- `tests/test_unit_forward.py` eklendi (**35 test**, Telegram'a yazmayan, `pytest.mark.unit`):
  `forwarded_from_summary`/`build_forward_result` (PeerUser/PeerChannel → sayısal `from_id`,
  `from_name`/`channel_post`/`post_author`/`date=null`, `hide_author` true/false → `author_hidden`,
  `drop_media_captions` true/false → `raw_text` `""`/boşluk/`"caption"` → `caption_dropped`,
  kaynak `source` echo + `chat_profile` alanları, `peer_id` fallback);
  `TelegramManager._run_telegram` sahte `fn` ile (ChatForwardsRestrictedError + `FORWARD_FAILED` →
  403 `FORWARD_NOT_ALLOWED`/retryable=false, varsayılan `UPLOAD_FAILED` 502/true, BadRequestError →
  `FORWARD_FAILED` 502/true, kısa FloodWait'te tekrar deneme, uzun FloodWait → `FLOOD_WAIT` 429,
  `JobCanceled` korunumu, cancel_event ön kontrolü); `get_message` varsayılan/forward `error_code`
  ve `_run_forward` kaynak çağrısı kablolaması.
- Doğrulama: `pytest tests/test_unit_forward.py tests/test_unit_*.py -q` → **145 passed**
  (35 yeni + mevcut 110).
- Entegrasyon (restart sonrası): `TGAPI_QA_TOKEN=fw1216 pytest tests/test_api_forward.py
  tests/test_api_topics.py tests/test_mcp.py -q -rs` → **134 passed**. Aynı token ile idempotent replay
  oldu; `GET /v1/messages?chat=me` en yeni ID **510**'da kaldı (yeni Telegram mesajı oluşmadı).

### 9.5 Sunucu restart (bu takip için)

- Restart öncesi `/openapi.json` 200; ardından `kill $(cat data/server.pid)` → `run.sh` ile yeniden başlatma.
- Yeni PID: **1733581** (`data/server.pid`); `GET /v1/health` → 200 (`status:"ok"`, `version:"0.1.0"`,
  `aes_backend:"cryptg"`, `accounts:["test","a"]`), `GET /openapi.json` → 200.
- Kaynak yok senaryosu (`message_id=999999999`) değişmedi: job failed `MESSAGE_NOT_FOUND` (404, retryable=false).
