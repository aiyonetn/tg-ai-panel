# FEATURES_NOTES — Feature backend (task-13)

**Tarih:** 16.12.2026 · **Sürüm:** `0.1.0` (değişmedi) · **Sunucu:** `http://127.0.0.1:8099`
**Son restart / güncel PID:** `1664075` (12:38; `data/server.pid`; 12:41'de restart kurtarma testi için bir kez daha restart edildi — güncel PID için `cat data/server.pid`)
**Kapsam:** `tgapi/**`, `docs/openapi.json`, `data/FEATURES_NOTES.md`.
**Dokunulmayanlar:** `tgapi_client.py`, `mcp_server.py`, `README.md`, `docs/AI_KULLANIM.md`, `llms.txt`, `examples/`, `tests/`, `CONTRACT.md`, `run.sh`, `.env`, `requirements.txt` (`httpx` zaten vardı).
**Silme yok:** Hiçbir Telegram silme çağrısı yok; webhook DELETE ucu yok (`DELETE /v1/webhooks/{id}` → 405 `METHOD_NOT_ALLOWED`); yalnız kendi geçici indirme `.part` dosyası temizlenir. `a` hesabı kullanılmadı; gruplara mesaj gönderilmedi.

---

## 1. Eklenenler (özet)

| İstek | Sözleşme | Uçlar / davranış |
|---|---|---|
| (7) Ham medya bilgisi | §11 | `GET /v1/messages` `media.document` + upload sonucu `result.document` / `verification`: `duration`, `width`, `height`; upload sonucuna `file_sha256` + `verification.local_sha256`; `upload_hashes` defteri |
| (6) Yanıt + arama | §12–§13 | `reply_to_message_id` (`POST /v1/messages`, `POST /v1/uploads`); `GET /v1/search` (global / chat / chat+topic, salt okunur) |
| (5) Mükerrer ön kontrol | §14 | `POST /v1/uploads/precheck` (senkron, salt okunur); `POST /v1/uploads` `precheck:true` → 409 `DUPLICATE_UPLOAD` (job oluşmaz) |
| (3) İndirme | §15 | `POST /v1/downloads` (`kind=download`, durum `downloading`); `iter_download`; `.part` + atomik `os.replace`; otomatik sonek `ad (1).ext`; cancel/retry; `DEST_INVALID`/`LINK_INVALID`/`NO_MEDIA`/`DOWNLOAD_FAILED`/`MESSAGE_NOT_FOUND` |
| (2) Olaylar | §16 | Webhook CRUD (DELETE yok) + `test` + `deliveries`; HMAC-SHA256, 3 deneme (1 sn, 5 sn), 5 sn timeout, arka plan, restart pending resume; `GET /v1/jobs/{job_id}/events` SSE (`text/event-stream`) |

**Yeni dosyalar:** `tgapi/features.py` (link/dosya adı/hedef doğrulama, SHA-256, precheck, webhook URL), `tgapi/webhooks.py` (`WebhookDispatcher`: HMAC, teslimat, retry, restart, test).
**Değişen dosyalar:** `tgapi/db.py` (+`upload_hashes`, `webhooks`, `webhook_deliveries` tabloları + metotlar), `tgapi/errors.py` (yeni kodlar/statüler), `tgapi/models.py` (istek/yanıt modelleri), `tgapi/paths.py` (`validate_dest_dir`), `tgapi/telegram_manager.py` (medya meta, reply, `ensure_message_exists`, arama, tarama, indirme kaynağı), `tgapi/upload_engine.py` (`send_uploaded(reply_to=...)` geriye dönük uyumlu), `tgapi/worker.py` (upload hash/reply, `_run_download`, terminal hook), `tgapi/main.py` (uçlar, lifespan dispatcher, health).

### 1.1 OpenAPI

- Canlıdan yenilendi: `curl -s http://127.0.0.1:8099/openapi.json > docs/openapi.json` — canlı ile birebir.
- **22 path / 25 işlem**: mevcut 14 path / 15 işlem (`/v1/messages` POST+GET) + 8 yeni path / 10 yeni işlem (`POST /v1/uploads/precheck`, `GET /v1/search`, `POST /v1/downloads`, `POST+GET /v1/webhooks`, `GET+PATCH /v1/webhooks/{webhook_id}`, `POST /v1/webhooks/{webhook_id}/test`, `GET /v1/webhooks/{webhook_id}/deliveries`, `GET /v1/jobs/{job_id}/events`).
  - **Not:** Görev metnindeki "22 path / 24 işlem" ile fark: 8 yeni path ve 10 yeni işlem zorunlu; mevcut 15 işlemle toplam 25 olur. 24 muhtemelen mevcut `GET /v1/messages`'ın sayılmamasından kaynaklanıyor. Yeni uçlardan hiçbiri eksik değil.
- `info.version: 0.1.0`; `components.securitySchemes` = `ApiKeyAuth`, `BearerAuth` korunuyor; korumalı tüm yeni işlemlerde `security` dolu; `/v1/health` `security: []`.
- SSE: `200` içeriği yalnız `text/event-stream` (şema `string`); 401/404/422 vb. `application/json` zarf.
- `Job.kind` enum: `upload|send_message|download`; `Job.status` enum: `queued|running|uploading|sending|downloading|done|failed|canceled`; `MediaDocument`: `+duration,+width,+height,+has_video_attribute`; `Job.request`/`result` `dict` kaldı (geriye dönük uyumlu).

### 1.2 DB / migration

- Otomatik `CREATE TABLE IF NOT EXISTS` (`db.init()`): `upload_hashes`, `webhooks`, `webhook_deliveries` + index'ler. Mevcut `jobs` tablosu ve verisi korunur.
- Canlı DB şemasında `kind`/`status` üzerinde `CHECK` kısıtı yoktu (yalnız `TEXT NOT NULL`); bu yüzden `kind=download`, `status=downloading` için `jobs` migration'ı gerekmedi. Yeni durumlar `errors.ACTIVE_STATUSES`/`ALL_STATUSES` ve health'e eklendi.
- `upload_hashes`: `id, sha256, account, target, topic, job_id, message_id, file_name, size, caption, created_at` (index: `(account,target,topic,sha256)`, `sha256`). Yalnız gerçek (dry-run olmayan) ve `done` upload'larda yazılır; yazım hatası job'ı bozmaz (loglanır).
- `webhooks`: `id, url, events_json, account, enabled, secret, created_at, updated_at` (secret DB'de düz; HMAC için gerekli; API'de yalnız oluşturmada döner).
- `webhook_deliveries`: `id, webhook_id, event, job_id, status(pending|delivered|failed), attempts, next_attempt_at, last_status_code, last_error, payload_json, created_at, delivered_at, updated_at`.

### 1.3 Yeni hata kodları

| Kod | HTTP | retryable | Kullanım |
|---|---|---|---|
| `DUPLICATE_UPLOAD` | 409 | false | `precheck:true` eşleşmesi; `details: {matches, scanned, target, topic, query}` |
| `NO_MEDIA` | 400 | false | İndirilecek mesajda medya yok (job failed) |
| `LINK_INVALID` | 400 | false | `message_link` biçimi geçersiz (istek anında) |
| `DEST_INVALID` | 400 | false | `dest_dir` mevcut dosya / oluşturulamadı |
| `DOWNLOAD_FAILED` | 502 | true | İndirme denemeleri tükendi (job failed) |
| `MESSAGE_NOT_FOUND` | 404 | false | Mesaj yok (download job failed) / geçersiz `reply_to_message_id` (job failed, mesaj gönderilmez) |

Mevcut kodlar/anlamlar korunur (`NOT_A_FORUM` 400, `FILE_NOT_FOUND` 400, `PATH_NOT_ALLOWED` 403, `TARGET_INVALID` 400, `ACCOUNT_UNKNOWN` 404, `VALIDATION_ERROR` 422, `FLOOD_WAIT` 429, `UPLOAD_FAILED` 502, ...).

---

## 2. Uçlar ve davranış ayrıntıları

### 2.1 §11 Medya meta verisi

- `GET /v1/messages` `media.document`: `id, size, name, mime, mime_type, has_video_attribute, duration, width, height` (video: `DocumentAttributeVideo` → `duration` float saniye, `w/h`; ses: `DocumentAttributeAudio.duration`; belge/bin: null). Canlı örnek: msg `256` → `duration=677.0, width=1600, height=900, has_video_attribute=true` (Telegram attribute'un ham değeri; caption'daki "55:56" ile farklı olabilir); `me` 475 (`small_qa0216.bin`) → hepsi null.
- Upload sonucu: `result.document` aynı alanlar + `mime`; `result.verification`: `{size_ok, remote_size, topic_ok, reply_to, duration, width, height, local_sha256, reply_to_ok, (topic_warning?)}`; `result.file_sha256` = `verification.local_sha256` = yüklenen yerel dosyanın SHA-256'sı. Dry-run sonucu da `file_sha256` taşır (deftere yazılmaz).
- Canlı örnek (480): `document={name:"tgai_feat_clip.mp4", size:5390, mime:"video/mp4", duration:1.0, width:160, height:120, has_video_attribute:true}`, `verification.duration=1.0,width=160,height=120,local_sha256=file_sha256,size_ok:true,reply_to_ok:true`.

### 2.2 §12 `reply_to_message_id`

- İstek: `POST /v1/messages` / `POST /v1/uploads` gövdesinde `reply_to_message_id?: int >= 1`. `dry_run=true` upload'da yok sayılır (request/echo null).
- Kurulum: reply varsa `InputReplyToMessage(reply_to_msg_id=id, top_msg_id=topic)`; yalnız topic varsa eski davranış (`reply_to=topic` int); ikisi yoksa yok. Request özetine ve idempotency hash'ine `reply_to_message_id` dahildir.
- **Uygulama notu (önemli):** Telethon 1.46'nın high-level `send_message`/`send_file`'ı `reply_to` olarak yalnız int/Message kabul edip kendi içinde `InputReplyToMessage(id)` üretiyor; `top_msg_id` kurulamıyor ve `InputReplyToMessage` doğrudan verilince `TypeError` atıyor. Bu yüzden `reply_to_message_id` verildiğinde `telegram_manager` ham TL isteklerini kullanır: metin → `messages.SendMessageRequest`, dosya → `messages.SendMediaRequest` (medya `client._file_to_media` ile hazırlanır); yanıt `_get_response_message` / `UpdateShortSentMessage` ile `Message`'a çevrilir. Reply'siz yollar eski high-level çağrılarıyla aynıdır. Bu, Telethon 1.46 iç yardımcılarına bağlıdır (Telethon yükseltmesinde gözden geçirilmeli).
- **Geçersiz `reply_to_message_id`:** Telegram `me` (kendi kendine sohbet) geçersiz reply ID'sini sessizce yok sayıp mesajı yine gönderdi (canlı görüldü: 482). Sözleşme "job failed" dediği için gönderim öncesi `ensure_message_exists` eklendi: hedef mesaj sohbette yoksa job **failed `MESSAGE_NOT_FOUND`** (`retryable=false`), **mesaj gönderilmez**. `POST /v1/messages` ve `POST /v1/uploads` için canlı doğrulandı (job `job_a69b84705b42` failed, yeni mesaj yok). Forum grubunda Telegram'ın kendi hatası olursa mevcut `UPLOAD_FAILED` eşlemesi geçerli.
- Sonuç: `send_message`: `result.reply_to` (`{reply_to_msg_id, reply_to_top_id}` | null), `result.reply_to_message_id` (echo). Upload: `result.reply_to`, `result.reply_to_message_id` (echo), `verification.reply_to_ok` (bool; `reply_to_msg_id==id` veya `reply_to_top_id==id`; `reply_to_message_id` yoksa `null`). `topic`+reply kombinasyonu `top_msg_id=topic` ile kurulur; **forum'da canlı gönderim yapılmadı** (kural), birim/şema düzeyinde doğrulanabilir.
- Canlı: `481` → `reply_to={reply_to_msg_id:480, reply_to_top_id:null}`, `reply_to_message_id=480`. **Upload reply (ham `SendMediaRequest` yolu) QA mesajıyla canlı doğrulandı:** `job_9dd4958ed6c1` → mesaj `484` (`feat_feat1216_clip.mp4`, 5390 B, video 1.0 sn/160×120), `reply_to={reply_to_msg_id:475, reply_to_top_id:null}`, `reply_to_message_id=475`, `verification.reply_to_ok=true`. Idempotent replay 200 + `X-Idempotent-Replay: true`; farklı `reply_to_message_id` aynı key → 409 `IDEMPOTENCY_CONFLICT`.

### 2.3 §13 `GET /v1/search`

- Query: `q` (1..200, zorunlu; boş/boşluk → 422), `account?`, `chat?`, `topic?` (int>=1; yalnız `chat` ile; chat yoksa 422), `limit` 1..100 (vars. 20), `offset_id` (>=0; yalnız chat aramasında kullanılır).
- Global (`chat` yok): `client.get_messages(None, limit, search=q)` → Telethon `messages.SearchGlobalRequest`. Her öğe için sohbet `client.get_entity(chat_id)` ile çözülür (aynı sohbet için önbellek); item `chat` = `{id,title,type,username}`.
- Chat (`chat` var): `client.get_messages(entity, limit, search=q, offset_id=offset_id)` → `messages.SearchRequest` (Telegram sunucu araması).
- Chat+topic: sohbet forum olmalı (değilse 400 `NOT_A_FORUM`). **Telethon'da `reply_to` parametresi `search` ile birlikte `GetRepliesRequest`'e gidiyor (sunucu araması yok)**; bu yüzden son 200 konu mesajı çekilip `q` üzerinde **yerel case-insensitive substring filtresi** uygulanır (sözleşme §13 açıkça izin veriyor). `offset_id` topic aramasında yok sayılır.
- Yanıt: `{query, scope: {global, chat: ChatProfile|null, topic: int|null}, items: [{chat: {...}, message: MessageItem}], count}`. `scope.chat` tam `ChatProfile` (`+is_forum`); `item.chat` örnekteki 4 alan. Salt okunur.
- Canlı: `q=Regular Show` (global, ≥1; ilk öğe chat -1003930719892 supergroup), `q=Sezon` (global), `chat=-1003930719892&q=Sezon`, `chat=-1003930719892&topic=180&q=Eileen` → tek sonuç msg `256`, `chat=-1004394009245&topic=5&q=x` → 400 `NOT_A_FORUM`, `topic` tek başına → 422, `q=`/`q="  "` → 422, `limit=0/101`, `offset_id=-1` → 422, auth yok → 401.

### 2.4 §14 Precheck

- `POST /v1/uploads/precheck` gövde: `{account?, target (zorunlu), topic?, caption?, file_path?, hash?, scan_limit?=100 (1..200)}`; extra alan → 422. `hash` 64 hex değilse 422. `file_path` mutlak + izinli kök + mevcut dosya (`PATH_NOT_ALLOWED` 403 / `FILE_NOT_FOUND` 400 / göreli-boş 422); verilirse `name`, `size`, SHA-256 hesaplanır; `file_path` + `hash` birlikteyse dosya hash'i esas alınır.
- Telegram taraması: hedefte (`topic` varsa o konuda; forum değilse 400 `NOT_A_FORUM`) son `scan_limit` mesaj (`get_messages(entity, limit, reply_to=topic?)`); `scanned.telegram_messages` = **gerçekten çekilen** mesaj sayısı (topic 180'de 100 değil 38). Nedenler: `caption` (trim + çoklu boşluk/satır normalizasyonu; caption herhangi bir mesaj metniyle eşleşebilir), `size` (dosya boyutu = belge boyutu), `name` (dosya adı = belge adı; ikisi de eşleşirse `["name","size"]`). Örnek sıra: `["caption","size","name"]`.
- Defter: `account+target+topic` kapsamında `upload_hashes`; `sha256` eşleşirse `source:"uploads"`, `reasons:["hash"]`, `job_id`/`message_id` dolu, `document.id=null`, `document.mime="application/octet-stream"` (defterde yalnız ad/boyut/caption var). `scanned.local_uploads` = kapsamdaki defter kayıt sayısı. Aynı dosya farklı hedef/topic'te eşleşmez (kapsam).
- Yanıt `data`: `{exists, matches (en yeni önce; date desc), scanned, target (chat_profile), topic, file ({path,name,size,sha256}|null), query ({caption, hash})}`. `hash` yalnız verilmişse `file:null`; Telegram taraması caption/boyut/ad ile yine yapılır.
- `POST /v1/uploads` `precheck:true` (`dry_run=false`): job oluşturmadan önce aynı kontrol (`caption`, `file_path`, `target/topic`, `scan_limit=100`); eşleşme → **409 `DUPLICATE_UPLOAD`**, `details: {matches, scanned, target, topic, query}`, job/ledger oluşmaz; idempotency anahtarı tüketilmez (tekrar 409). Eşleşme yoksa normal 202 akış. `dry_run=true` ise precheck yok sayılır (202 + dry-run job). `precheck` request özetine/idempotency hash'ine dahildir. `precheck=true` + forum olmayan `topic` → 400 `NOT_A_FORUM` (precheck kontrolünde).
- Canlı: `me` 480 (tgai_feat_clip.mp4) + caption ile `["caption","size","name"]` (telegram) + `["hash"]` (uploads); caption boş → `["size","name"]`; farklı caption → `["size","name"]`; hash-only → yalnız uploads; `precheck:true` aynı dosya → 409, job sayısı değişmedi; `dry_run:true, precheck:true` aynı dosya → 202 done.

### 2.5 §15 `POST /v1/downloads`

- Gövde: `{account?, message_link?, chat?, message_id?, dest_dir (zorunlu), filename?, idempotency_key?}`; `extra=forbid`.
- Kaynak: tam biri — `message_link` **veya** `chat`+`message_id`; ikisi birlikte / ikisi de yok / eksik eş → 422 `VALIDATION_ERROR`. `chat` `normalize_target` ile doğrulanır (geçersiz biçim → 400 `TARGET_INVALID`).
- Link biçimleri (`features.parse_message_link`): `t.me/c/<internal>/<msg>` → `chat=-100<internal>`; `t.me/c/<internal>/<topic>/<msg>` → aynı chat, `msg_id` son sayı, `topic` orta sayı; `t.me/<username>/<msg>` → `@username`; `t.me/<username>/<topic>/<msg>` → `topic` orta sayı. `http://`, `https://`, şemasız `t.me/`, `www.` kabul; sorgu/fragment/ekstra segment → 400 `LINK_INVALID`. Link'te `source.topic` = orta sayı; `source.message_link` = istekteki ham link.
- `dest_dir`: mutlak + izinli kök (`PATH_NOT_ALLOWED` 403); göreli/boş → 422; mevcut dosya → 400 `DEST_INVALID`; yoksa **istek anında** `mkdir -p` (`DEST_INVALID` 400 hata olursa). `filename`: güvenli tek ad (boş/`.`/`..`/`/`/`\`/kontrol karakteri/`..` içeriyorsa 422); değilse belge adı (sanitize: basename, kontrol karakterleri, baştaki/sondaki nokta-boşluk; `..` içeriyorsa fallback) veya `telegram_<chat>_<msg>.<uzantı>` (MIME→uzantı; video `.mp4`, foto `.jpg`, bilinmeyen `.bin`).
- Job akışı: `queued → running → downloading → done|failed|canceled`. Çözümleme job içinde: `resolve_entity(chat)` (TARGET_INVALID job failed) → `get_messages(entity, ids=[message_id])` → yoksa `MESSAGE_NOT_FOUND` (404 eşdeğeri, false) → medya yoksa `NO_MEDIA` (400 eşdeğeri, false) → `client.iter_download(media, request_size=512*1024)`.
- Dosya yazımı: geçici `dest_dir/.<name>.part-<job_id>`; her 0.25 sn `progress` (bytes_done/bytes_total/percent/speed_mb_s/elapsed_s/flood_waits/retries; parts_*=0); tamamlanınca `flush`+`fsync` (best effort), SHA-256 artımlı, boyut beklenenle karşılaştırılır (`expected_size` belge boyutu; fotoğrafta en büyük `PhotoSize.size` varsa), sonra hedef ad belirlenir: ad varsa `ad (1).ext`, `ad (2).ext`… (mevcut dosya asla ezilmez/silinmez) ve `os.replace` (atomik). Hata/iptalde `.part` silinir; hedef dosya yalnız tamamlanınca oluşur.
- Denemeler: aynı job içinde en fazla 3 deneme (flood/bağlantı/RPC/boyut uyuşmazlığı); flood `TGAPI_MAX_FLOOD_WAIT_S`'i aşarsa `FLOOD_WAIT` (429, job failed, retryable); hepsi başarısızsa `DOWNLOAD_FAILED` (502, retryable=true). `cancel`: `queued` → anında `canceled`; `downloading/running` → `cancel_event` her parçada kontrol, `.part` silinir, `canceled` + `CANCELED`; terminal job tekrar cancel → 409 `JOB_NOT_CANCELABLE`. `retry` aynı request ile yeni job (`source_job_id`); `retry` idempotency_key destekler; done job retry → 409 `JOB_NOT_RETRYABLE`.
- `result`: `{source: {chat: chat_profile (id,title,type,username,is_forum), message_id, message_link, topic}, path, file_name, size, bytes, sha256, media_type ("video"|"document"|"photo"|"audio"?), duration, width, height, dest_dir, verification: {size_ok, expected_size, sha256}}`. `duration/width/height`: video → `DocumentAttributeVideo`; ses → duration; belge/bin → null. `media_type`: `DocumentAttributeVideo` varsa `video`, diğer belgeler `document`; foto `photo` (foto indirme kodu var; canlı test edilmedi).
- Idempotency: `(account, "download", key)`; request hash `{account, message_link, chat, message_id, topic, dest_dir, filename}` (resolved dest_dir; link'te chat/message_id/topic de dahil). Aynı → 200 + `X-Idempotent-Replay: true`; farklı → 409 `IDEMPOTENCY_CONFLICT`.
- Canlı doğrulama: `me` 475 (`small_qa0216.bin`, 2048 B) → `done`, boyut/sha256/binary doğru, `media_type=document`, meta null; ikinci/üçüncü indirme → `small_qa0216 (1).bin`, `small_qa0216 (2).bin`, ilk dosya korunur; `me` 480 (video) → `tgai_feat_clip.mp4`, `media_type=video, duration=1.0,width=160,height=120`, sha eşleşir; `message_link=https://t.me/c/3930719892/180/256` → **başlat + iptal** → `canceled`, `.part`/hedef dosya kalmadı, health `running` `downloading`i saydı; link `.../218` (metin) → `NO_MEDIA`; `chat=me&message_id=999999999` → `MESSAGE_NOT_FOUND`; retry aynı hatayla failed; geçersiz link/kök dışı hedef/mevcut dosya/unsafe filename → 400/403/400/422. Büyük dosya tamamlanmadı; indirilen hiçbir test dosyası `/tmp`'de bırakılmadı.

### 2.6 §16 Webhook

- `POST /v1/webhooks` → **201**; gövde `{url (http/https, host, <=2048), events? (["job.done","job.failed","job.canceled"] alt kümesi; vars. üçü; boş liste kabul), secret? (>=8; yoksa 24 byte hex = 48 karakter), account? (id veya null=tümü; bilinmeyen 404 `ACCOUNT_UNKNOWN`), enabled? (vars. true)}`. Yanıt `data`: `{id:"wh_...", url, events, account, enabled, secret_set:true, created_at, updated_at, secret:<düz; yalnız burada>}`. `events` sıra korunarak dedupe edilir.
- `GET /v1/webhooks` → `{items:[maskeli], count}`; `GET /v1/webhooks/{webhook_id}` → maskeli (secret yok); yoksa 404 `NOT_FOUND`. `PATCH /v1/webhooks/{webhook_id}`: `{url?, events?, secret?, account?, enabled?}`; gövde boş → 422; bilinmeyen alan → 422 (`extra=forbid`); `url`/`events`/`secret`/`enabled` için `null` → 422; `account:null` = tüm hesaplar; bilinmeyen hesap 404; yanıt maskeli. **DELETE yok** → 405 `METHOD_NOT_ALLOWED`; devre dışı `PATCH {enabled:false}`.
- `POST /v1/webhooks/{webhook_id}/test`: kayıtlı URL'ye tek POST (`webhook.test`, 5 sn timeout, retry yok); yanıt her durumda **200** `data: {delivered, status_code|null, error|null, duration_ms, event:"webhook.test", delivery_id:"dl_..."}`. Bağlantı reddi/timeout → `delivered:false, status_code:null, error` dolu; HTTP 500 → `delivered:false, status_code:500, error:"HTTP 500"`. Test teslimatı da `webhook_deliveries`'e yazılır (`event:"webhook.test"`, `job_id:null`, `attempts:1`, `status:delivered|failed`); `enabled:false` olsa da test çalışır.
- `GET /v1/webhooks/{webhook_id}/deliveries?limit=20` (1..100): `{items:[{id, event, job_id, status:"pending"|"delivered"|"failed", attempts, last_status_code, last_error, created_at, delivered_at}], count}` yeni→eski (created_at desc, rowid desc); yoksa 404. `webhook.test` kayıtları da listede.
- Tetikleme: job terminal (`done`→`job.done`, `failed`→`job.failed`, `canceled`→`job.canceled`; `kind=upload|send_message|download`, dry-run dahil) → eşleşme: `enabled=true`, `account is null or account == job.account`, `event in events`. Worker `_run_job` `finally`'sinde `on_job_terminal` çağrılır; dispatcher yalnız DB kaydı + `create_task` yapar (worker bloklanmaz). Sunucu kapanışındaki `SERVER_RESTARTED` (CancelledError) yolu webhook tetiklemez.
- Gövde (raw, compact JSON, `ensure_ascii=False`): `{"event","delivery_id","created_at","job"}`; `job` = `GET /v1/jobs/{id}` public job (id,kind,account,status,created_at,started_at,finished_at,idempotency_key,request,progress,result,error; `request_hash`/`source_job_id` yok). `webhook.test`: `{"event":"webhook.test","delivery_id","created_at","job":null}`.
- Başlıklar: `Content-Type: application/json`, `User-Agent: TG-AI-Panel-Webhook/0.1`, `X-TGAI-Event`, `X-TGAI-Delivery`, `X-TGAI-Signature: sha256=<HMAC-SHA256(secret, raw_body) hex>`. 2xx = başarı; 3xx takip edilmez (başarısız); diğer/timeout/bağlantı hatası = başarısız.
- Teslimat: en fazla 3 deneme (ilk + 1 sn + 5 sn sonra; her deneme 5 sn timeout); denemeler aynı `delivery_id` ve **aynı raw gövde** ile (at-least-once; alıcı `X-TGAI-Delivery` ile idempotent olmalı). `attempts` başarısız deneme sayısını dahil eder (3 = ilk + 2 retry). Başarısız denemeden sonra kayıt `pending` + `next_attempt_at`; 3. deneme başarısızsa `failed` + `last_status_code`/`last_error`, `delivered_at:null`.
- Restart: `pending` kayıtlar `next_attempt_at`e göre yeniden planlanır; `attempts >= 3` ise `failed` işaretlenir. Deneme sırasında kapanış olursa kayıt `pending` kalır; restart'ta aynı `delivery_id` ile yeniden denenebilir (at-least-once). Canlı doğrulandı: `/flaky1` ilk deneme 500 → pending; restart; 2. deneme 200 → delivered `attempts=2`; logda `Webhook restart kurtarma: N bekleyen teslimat planlanıyor.`
- Canlı doğrulama: `job.done` (dry-run upload), `job.failed` (download `MESSAGE_NOT_FOUND`), `job.canceled` (büyük indirme iptali) → doğru `event`/imza/başlık/gövde; `/flaky2` (500,500,200) → delivered `attempts=3`, aralıklar ~1 sn ve ~5 sn, aynı delivery/body; `/fail` → failed `attempts=3, last_status_code=500, last_error="HTTP 500"`; `account:"a"` webhook'u `test` job'larını almadı; `enabled:false` almadı; `events:["job.canceled"]` yalnız canceled aldı; `webhook.test` başarı/başarısızlık/bağlantı reddi; `deliveries` kalıcı ve restart sonrası listelenebilir.
- **Güvenlik notu:** URL kullanıcı tanımlıdır; `127.0.0.1`/özel ağ adresleri engellenmez (yerel test için gerekli; API anahtarına sahip güvenilir istemci varsayılır). `http`/`https` dışı reddedilir.

### 2.7 §16.3 SSE — `GET /v1/jobs/{job_id}/events`

- Auth zorunlu (`X-API-Key` veya `Authorization: Bearer`; `EventSource` başlık gönderemez → `fetch`/`curl -N -H`). `timeout_seconds` int 1..300 (vars. 120; 0/301 → 422). Job yoksa stream başlamadan **404 JSON zarfı** (`NOT_FOUND`); auth yoksa 401 JSON.
- Yanıt `text/event-stream` (`Cache-Control: no-cache`, `X-Accel-Buffering: no`, `Connection: keep-alive`). Hemen ilk `event: job\ndata: <public job JSON>\n\n`. 0.2 sn'de bir DB yoklanır; public job değiştiğinde (status/progress/result/error) `event: job` yazılır. Terminal durumda son `event: job` + `event: end\ndata: {"job_id","status"}\n\n` ve akış kapanır (job zaten terminalse ilk `job` + `end`). `timeout_seconds` dolunca `event: timeout\ndata: {"job_id","status":<son durum>}\n\n` ve akış kapanır (job iptal edilmez). Bağlantı açıkken ~10 sn'de bir `: ping\n\n` yorumu. İstemci bağlantıyı kesince generator sonlanır.
- OpenAPI: `include_in_schema=True` (varsayılan), `responses.200.content` yalnız `text/event-stream`.
- Canlı: dry-run upload (job…done/end), başarılı download (`done`/end), başarısız download (`failed`/end + error), büyük download iptali (`downloading` görüldü → `canceled`/end), `timeout_seconds=1` çalışan job'da (`job`…`timeout`), 404/401/422.

### 2.8 Health / job filtreleri

- `GET /v1/health` `jobs.running` = `running + uploading + sending + downloading`; diğer sayımlar aynı. Canlı: büyük indirme `downloading` iken `running>=1`.
- `GET /v1/jobs`: `kind` filtresi `upload|send_message|download`; `status` filtresi `downloading` dahil; geçersiz değer → 422.
- `GET /v1/jobs/{id}`, `/wait`, `/cancel`, `/retry` download job'larıyla aynı şekilde çalışır (`wait` durum ne olursa olsun; `cancel` yukarıda; `retry` `failed|canceled`).

---

## 3. Örnek istek/yanıtlar (kısa)

```bash
KEY=$(grep '^TGAPI_API_KEY=' .env | cut -d= -f2-); BASE=http://127.0.0.1:8099
```

**Arama**
```bash
curl -s -H "X-API-Key: $KEY" "$BASE/v1/search?chat=-1003930719892&topic=180&q=Eileen"
# {"ok":true,"data":{"query":"Eileen","scope":{"global":false,"chat":{"id":-1003930719892,"title":"Regular Show ...","type":"supergroup","username":null,"is_forum":true},"topic":180},
#  "items":[{"chat":{"id":-1003930719892,"title":"Regular Show ...","type":"supergroup","username":null},
#            "message":{"id":256,"date":"2026-10-01T15:04:28Z","sender_id":8880571411,"text":"🎬 Regular Show - S07E14: The Eileen Plan\n🇹🇷 Türkçe Dublaj | 1080p/720p",
#                       "reply_to":{"reply_to_msg_id":180,"reply_to_top_id":null},"media":{"type":"video","document":{"id":5904487048722522647,"size":130249653,"name":"temp_S07E14.mp4","mime":"video/mp4","mime_type":"video/mp4","duration":677.0,"width":1600,"height":900,"has_video_attribute":true},"has_photo":false}}}],
#  "count":1},"request_id":"req_..."}
```

**Precheck**
```bash
curl -s -H "X-API-Key: $KEY" -H 'Content-Type: application/json' -X POST "$BASE/v1/uploads/precheck" \
  -d '{"target":"me","file_path":"/tmp/tgai_feat_clip.mp4","caption":"TGAPI FEAT upload+reply precheck 1797413483"}'
# data: {"exists":true,"matches":[{"source":"telegram","message_id":480,"reasons":["caption","size","name"],"date":"...","document":{"id":...,"name":"tgai_feat_clip.mp4","size":5390,"mime":"video/mp4","duration":1.0,"width":160,"height":120}},
#        {"source":"uploads","message_id":480,"job_id":"job_...","reasons":["hash"],"document":{"id":null,"name":"tgai_feat_clip.mp4","size":5390,"mime":"application/octet-stream"}}],
#        "scanned":{"telegram_messages":N,"local_uploads":1},"target":{...},"topic":null,"file":{"path":"/tmp/tgai_feat_clip.mp4","name":"tgai_feat_clip.mp4","size":5390,"sha256":"a036..."},"query":{"caption":"...","hash":"a036..."}}
```

**Upload precheck 409**
```json
{"ok":false,"error":{"code":"DUPLICATE_UPLOAD","message":"Mükerrer yükleme: 2 eşleşme bulundu (caption/size/name/hash); job oluşturulmadı.","retryable":false,"details":{"matches":[...],"scanned":{"telegram_messages":N,"local_uploads":1},"target":{...},"topic":null,"query":{...}}},"request_id":"req_..."}
```

**İndirme**
```bash
curl -s -H "X-API-Key: $KEY" -H 'Content-Type: application/json' -X POST "$BASE/v1/downloads" \
  -d '{"chat":"me","message_id":475,"dest_dir":"/tmp/tgai_dl_backend_x","filename":null,"idempotency_key":null}'
# 202 job: {"id":"job_...","kind":"download","status":"queued",...}
# wait → done, result:
# {"source":{"chat":{"id":8880571411,"title":"...","type":"user","username":"...","is_forum":false},"message_id":475,"message_link":null,"topic":null},
#  "path":"/tmp/tgai_dl_backend_x/small_qa0216.bin","file_name":"small_qa0216.bin","size":2048,"bytes":2048,"sha256":"...",
#  "media_type":"document","duration":null,"width":null,"height":null,"dest_dir":"/tmp/tgai_dl_backend_x",
#  "verification":{"size_ok":true,"expected_size":2048,"sha256":"..."}}
```
Hata örnekleri: `{"error":{"code":"NO_MEDIA",...}}` (job failed, 400 eşdeğeri), `{"error":{"code":"MESSAGE_NOT_FOUND",...}}` (job failed, 404 eşdeğeri), istek anı: `400 LINK_INVALID`, `403 PATH_NOT_ALLOWED`, `400 DEST_INVALID`, `422 VALIDATION_ERROR`, `409 IDEMPOTENCY_CONFLICT`.

**Webhook oluşturma + test**
```bash
curl -s -H "X-API-Key: $KEY" -H 'Content-Type: application/json' -X POST "$BASE/v1/webhooks" \
  -d '{"url":"http://127.0.0.1:9000/hook","events":["job.done","job.failed","job.canceled"],"account":"test"}'
# 201: {"ok":true,"data":{"id":"wh_...","url":"http://127.0.0.1:9000/hook","events":[...],"account":"test","enabled":true,"secret_set":true,"created_at":"...","updated_at":"...","secret":"<48 hex>"},...}
curl -s -H "X-API-Key: $KEY" -X POST "$BASE/v1/webhooks/wh_.../test"
# 200: {"ok":true,"data":{"delivered":true,"status_code":200,"error":null,"duration_ms":3,"event":"webhook.test","delivery_id":"dl_..."},...}
curl -s -H "X-API-Key: $KEY" -X PATCH "$BASE/v1/webhooks/wh_..." -H 'Content-Type: application/json' -d '{"enabled":false}'
```

**SSE**
```bash
curl -sN -H "X-API-Key: $KEY" "$BASE/v1/jobs/job_.../events?timeout_seconds=30"
# event: job
# data: {"id":"job_...","kind":"upload","status":"running",...}
#
# event: job
# data: {...,"status":"done",...}
#
# event: end
# data: {"job_id":"job_...","status":"done"}
```

---

## 4. Test sonuçları (canlı + birim)

**Birim:** `pytest tests/test_unit_db.py tests/test_unit_paths_auth_config.py tests/test_unit_upload_engine.py` → **110 passed** (mevcut testler; `send_uploaded(topic=...)` geriye dönük uyumluluğu dahil). Mevcut salt-okunur API testleri: `tests/test_api_reads.py` → yeşil; `tests/test_api_topics.py` 68/69 (aşağıdaki güncelleme notu).

**Canlı doğrulama (kendi scriptlerim; `/tmp/feat_*`):**

| Alan | Sonuç | Kapsam |
|---|---|---|
| Medya meta + arama | **18/18** | GET messages video/bin meta, global/chat/topic arama, `NOT_A_FORUM`, 422/401 |
| Precheck | **13/13** (+ ek 6) | caption normalizasyonu, size/name, hash-only, file hash önceliği, hedef kapsamı, tarama limiti, hata kodları |
| Reply + upload + `precheck:true` | **16/16** | 481 reply→480, replay/conflict, geçersiz reply → failed `MESSAGE_NOT_FOUND` + mesaj yok, 480 upload meta/sha, precheck 409/no-job, dry-run precheck yok sayma, hash-only, hedef kapsamı |
| Upload reply (raw TL) | **QA canlı** | `job_9dd4958ed6c1` → 484, `reply_to=475`, `reply_to_ok=true`, video meta 1.0/160/120, caption `TGAPI FEAT feat1216 video auto`; ayrıca 483 metin reply→475 (`reply_to={reply_to_msg_id:475}`) |
| İndirme | **59/59** | 475 `.bin` + 480 video, sonek `(1)/(2)`, explicit filename, nested dest, idempotency replay/conflict, 422/403/400/404, `NO_MEDIA` (link + chat), `MESSAGE_NOT_FOUND`, retry (failed→yeni job, replay, done→409), büyük link `.../180/256` başlat+iptal (`canceled`, `.part` yok, health `running`), tekrar cancel 409 |
| Webhook + SSE | **35/36 + 2/2** | 3 olay türü, HMAC/başlık/gövde, test (ok/500/bağlantı reddi), flaky 3 deneme (~1 sn, ~5 sn) same delivery/body, always-500 → failed `attempts=3`, account a/disabled/events filtreleri, deliveries sıra/şekil/kalıcılık, restart pending resume (attempts=2), SSE done/failed/canceled/timeout, `downloading` durumu (özel testte 2/2), 404/401/422 |

> Not: İlk geniş webhook scriptimde 52 kontrolün 8'i, aynı sunucuyu kullanan diğer ajanların job'ları hesap-geneli webhook'lara düştüğü için "fazla kayıt" gördü; odaklanmış scriptte job/delivery ID'sine göre filtreleyerek hepsi doğrulandı (log: `/flaky2` 3/3 → 200; `/fail` 3/3 → 500). Kod hatası değildi. "SSE downloading" örnekleme yarışı da ayrı testte `downloading` görülerek doğrulandı.

**Mevcut testlerle ilgili QA aksiyonu:** `tests/test_api_topics.py::test_openapi_has_14_paths_and_topic_paths` artık **22 path** beklemeli (test 14 path'a sabit); `docs/openapi.json` yeni sürümde 22 path / 25 işlem. Bu test `tests/**` QA kapsamında olduğu için backend dokunmadı. Diğer eski testlerde kırılma beklenmiyor (ek alanlar additive; `send_uploaded(topic=...)` korundu).

**Canlı test mesajları (`me`, silme yok):**
- `480`: `tgai_feat_clip.mp4` (5390 B, video 1.0 sn / 160×120), caption `TGAPI FEAT upload+reply precheck 1797413483` — backend upload (reply_to yok; reply job'ı o sırada `InputReplyToMessage` TypeError ile failed oldu, sonra düzeltildi).
- `481`: `TGAPI FEAT reply to 480 1797413621 — reply testi`, `reply_to={reply_to_msg_id:480}` — backend reply (canlı doğrulandı).
- `482`: `TGAPI FEAT invalid reply (not sent)` — backend **kazası**: düzeltme öncesi geçersiz reply testi; Telegram `me`'de geçersiz reply'ı yok sayıp mesajı yine gönderdi. `ensure_message_exists` sonrası geçersiz reply mesaj göndermiyor (failed `MESSAGE_NOT_FOUND`). Silinmedi.
- `483`: `TGAPI FEAT feat1216 reply` — QA metin reply, `reply_to={reply_to_msg_id:475}` (canlı doğrulandı).
- `484`: `feat_feat1216_clip.mp4` (5390 B, video 1.0 sn / 160×120), caption `TGAPI FEAT feat1216 video auto` — QA upload, `reply_to={reply_to_msg_id:475}`; `job_9dd4958ed6c1` done, `reply_to_ok=true` → **upload reply ham TL yolu canlı doğrulandı**.
- Toplam 5 yeni `me` mesajı: 480, 481, 482 (backend; 482 kaza) + 483, 484 (QA). Hedef ~4 idi; 482 kaza nedeniyle 5. QA raporunda ayrıca listelenecek.
- Gruplara hiç mesaj gönderilmedi; `a` hesabı hiç kullanılmadı.

**Not:** QA'nın `tests/test_api_events.py` ve feature testleri ayrıca koşuldu; bu not yalnız backend doğrulamasını ve eski testlerdeki tek kırığı (`test_openapi_has_14_paths_and_topic_paths`) raporlar.

**Test artıkları:** `webhooks` tablosunda testlerden kalan ~40 webhook kaydı **disabled** (`enabled:false`) durumda; DELETE ucu olmadığı için silinmedi (PATCH ile devre dışı bırakıldı). `webhook_deliveries` test kayıtları ve `jobs` test job'ları DB'de kalır. `/tmp` altındaki kendi test dosyalarım (`tgai_feat_*`, `tgai_dl_backend_*`, `tgai_wh2_*`) silindi; `.part` artığı yok.

---

## 5. Bilinen sınırlar / notlar

1. **Telethon iç yardımcıları:** reply'lı gönderim `SendMessageRequest`/`SendMediaRequest` + `_parse_message_text`/`_file_to_media`/`_get_response_message` kullanır (Telethon 1.46). Telethon yükseltmesinde gözden geçirilmeli; reply'siz yollar high-level API'de kalır.
2. **Forum topic + reply canlı test edilmedi** (gruplara yazma yasak). `InputReplyToMessage(reply_to_msg_id=..., top_msg_id=topic)` kodu ve şema hazır; `message_link`/`search`/`precheck` topic okumaları canlı doğrulandı.
3. **Topic araması:** son 200 konu mesajı üzerinde yerel case-insensitive substring; Telegram sunucu araması değil. `offset_id` yalnız chat aramasında; global/topic'te yok sayılır. 200'den eski konu mesajları bulunmaz.
4. **Global arama:** Telegram'ın kendi sıralaması/sonucu; `get_entity(chat_id)` başarısız olursa sohbet `{id, title:"", type:"supergroup", username:null}` placeholder'ı ile döner (canlıda görülmedi).
5. **Precheck:** `scanned.telegram_messages` gerçekten çekilen sayı (konu kısa ise `scan_limit`'ten az); `uploads` eşleşmesi `reasons:["hash"]` yalnız hash; `document.id=null`; defter sınırsız büyür (temizleme yok); yalnız API üzerinden tamamlanan non-dry-run upload'lar kaydedilir; caption herhangi bir mesaj metniyle eşleşebilir (medya şartı yok); `name` tek başına eşleşince de raporlanır (`size` da eşleşirse ikisi). `precheck` alanı dry-run'da davranışı etkilemez ama idempotency hash'ine dahildir (dry-run'da `precheck` farkı aynı key ile 409 `IDEMPOTENCY_CONFLICT` verebilir).
6. **İndirme:** `dest_dir` istek anında oluşturulur (job sonradan başarısız olsa bile dizin kalır); `filename`/ad çakışması kontrolü ile `os.replace` arasında tek süreç varsayımıyla yarış penceresi vardır (çoklu süreç yok); foto indirme (`media_type:"photo"`) kodda var ama canlı test edilmedi; `media_type` ses dosyaları için `"document"` döner (duration yine dolu); büyük dosya (130 MB) tamamlanana kadar indirilmedi, yalnız başlat+iptal; `message_link` yalnız `t.me` alan adı (sorgu/fragment kabul edilmez); `username` linkleri job anında çözülür, çözülemezse job failed `TARGET_INVALID`; `expected_size` uyuşmazlığı `DOWNLOAD_FAILED` ile 3 denemeye tabidir.
7. **Webhook:** secret DB'de düz (HMAC için); URL için SSRF engeli yok (yerel test amacıyla `127.0.0.1` serbest); 3xx başarısız sayılır (redirect takip edilmez); `webhook.test` retry'siz tek deneme; `webhook.test` kaydı `deliveries` listesinde görünür; restart sırasında uçuşta olan deneme `pending` kalır ve tekrar denenebilir (at-least-once; `attempts` bir eksik sayılabilir); sunucu kapanışındaki `SERVER_RESTARTED` job'ları webhook tetiklemez; `events` boş liste kabul edilir (hiç olay almaz); test webhook'ları silinemediği için DB'de disabled kalır.
8. **SSE:** poll tabanlı (~0.2 sn) — ilerleme/throttle nedeniyle çok hızlı job'larda ara durumlar atlanabilir (ör. `downloading` 0.2 sn'den kısa sürerse yalnız `running`→`canceled` görülebilir); `: ping` yalnız ~10 sn'yi aşan akışlarda; `timeout_seconds` int (float değil); `Last-Event-ID`/resume yok.
9. **OpenAPI işlem sayısı:** 25 (yukarıdaki not); 22 path.
10. **Test mesajları silinmez** (silme yok); 482 kaza kaydı kalır.

---

## 6. Sunucu / sağlık

- Son restart: 12:38 (`ensure_message_exists` sonrası) + 12:41 restart resume testi (PID `1664075`; güncel PID `data/server.pid`; log `data/server.log`; health `uptime_s` yeni).
- `GET /v1/health`: `status:"ok"`, `version:"0.1.0"`, `aes_backend:"cryptg"`, `default_account:"test"`, `accounts:["test","a"]`; `jobs.running` = aktif toplam (`running+uploading+sending+downloading`).
- OpenAPI: `http://127.0.0.1:8099/openapi.json` = `docs/openapi.json`; **22 path / 25 işlem**; güvenlik şemaları `ApiKeyAuth`, `BearerAuth`; `/v1/health` `security: []`; tüm yeni korumalı uçlarda `security` dolu; SSE 200 `text/event-stream`.
