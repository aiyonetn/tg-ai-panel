# Album (`POST /v1/albums`) — Uygulama ve Canlı Doğrulama Notları (16.12.2026)

CONTRACT §19 uygulaması (`album-backend`). Sürüm `0.1.0` kalır; yalnız ekleme.
Canlı testler yalnızca `test` hesabıyla, hedef YALNIZ `me` (Kaydedilenler) olacak şekilde yapıldı.
Gruplara yazma yapılmadı, `a` hesabı kullanılmadı, Telegram'dan hiçbir mesaj silinmedi.

> **ÖNEMLİ BULGU (canlı):** Telegram sunucusu **video + `.srt` (belge) öğelerini aynı
> `messages.sendMultiMedia` medya grubunda kabul etmiyor** (`400 MEDIA_INVALID`).
> TDLib `MessageContentType.cpp` kuralı: `Document`/`Audio` "homogenous" medya grubu
> içeriktir; farklı türle (video/foto) karıştırılamaz. Bu yüzden uygulama, öğeleri
> `media_class` (`video` | `document`) başına **ardışık koşulara** böler ve her koşuyu
> ayrı `sendMultiMedia` çağrısıyla gönderir (tek job, tek `sending` adımı, öğe sırası
> korunur). Sonuç: video + `.srt` albümünde `grouped=false`, `grouped_id=null` (mesajlar
> iki ayrı tek-öğeli grup); aynı sınıf öğeler (ör. iki video, iki belge) tek grupta
> birleşir (`grouped=true`, aynı `grouped_id`). Ayrıntı §4.

## 1. Değişen dosyalar

| Dosya | Değişiklik |
|---|---|
| `tgapi/models.py` | `AlbumItem`, `AlbumRequest` (`extra="forbid"`, `items` 1..10), `Job.kind` Literal'ına `"album"` |
| `tgapi/main.py` | `POST /v1/albums` (202; idempotent replay 200; çakışma 409), `_normalize_album`, `_VALID_KINDS` += `"album"`, `/v1/jobs?kind=` açıklaması, OpenAPI `albums` tag'i |
| `tgapi/telegram_manager.py` | `send_album(...)`, `_album_messages_from_result(...)`; `ensure_message_exists` 32-bit dışı ID'yi RPC'siz 404 `MESSAGE_NOT_FOUND` yapar (aksi `struct.error` → `INTERNAL`) |
| `tgapi/worker.py` | `_run_album`, `build_album_result`, `_is_subtitle_name`, `_message_chat_id`; durum makinesi + retry başlangıç progress'i (`album`) |
| `docs/openapi.json` | Canlı `/openapi.json`'dan yenilendi (**24 path / 27 işlem**) |
| `scripts/smoke_test.py` | `EXPECTED_PATHS` += `/v1/albums`; `test_album` bölümü |
| `data/ALBUM_NOTES.md` | Bu dosya |

Yeni hata kodu eklenmedi; mevcut kodlar kullanıldı (`VALIDATION_ERROR`, `TARGET_INVALID`,
`ACCOUNT_UNKNOWN`, `ACCOUNT_NOT_AUTHORIZED`, `PATH_NOT_ALLOWED`, `FILE_NOT_FOUND`,
`FILE_TOO_LARGE`, `VIDEO_METADATA_FAILED`, `MESSAGE_NOT_FOUND`, `FLOOD_WAIT`,
`UPLOAD_FAILED`, `IDEMPOTENCY_CONFLICT`, `SERVER_RESTARTED`).

## 2. Uç ve istek şeması

`POST /v1/albums` → **202** `JobEnvelope` (`job.kind="album"`, ilk durum `queued`);
idempotent replay **200** + `X-Idempotent-Replay: true`.

`AlbumRequest` (`extra="forbid"`; bilinmeyen üst alan veya öğe alanı → 422 `VALIDATION_ERROR`):

| Alan | Kural | Varsayılan |
|---|---|---|
| `account` | hesap id'si; bilinmeyen → 404 `ACCOUNT_UNKNOWN` | varsayılan hesap (`test`) |
| `target` | zorunlu; `normalize_target` (sayısal ID, `@kullanıcıadı`, `me`) | — |
| `topic` | int `>=1`; forum konusu | `null` |
| `reply_to_message_id` | int `>=1`; worker'da `ensure_message_exists` | `null` |
| `silent` | bool | `false` |
| `part_size_kb` | `128` / `256` / `512` (tüm öğeler için ortak) | `512` |
| `concurrency` | `1..32`; yoksa `TGAPI_DEFAULT_CONCURRENCY` | config |
| `idempotency_key` | 1..128 karakter; kapsam `(account, "album", key)` | `null` |
| `items` | `1..10` öğe (`AlbumItem`); boş/11+ → 422 | — |

`AlbumItem` (`extra="forbid"`, `populate_by_name=True`):

| Alan | Kural | Varsayılan |
|---|---|---|
| `file_path` | zorunlu, mutlak, `TGAPI_ALLOWED_ROOTS` altında | — |
| `caption` | <=1024 | `""` |
| `parse_mode` | `html` / `md` / `null` | `null` |
| `as` | `auto` / `video` / `document` (`as_mode`, alias `as`) | `auto` |
| `supports_streaming` | bool (video olmayan öğede yok sayılır) | `true` |
| `thumbnail` | `auto` (yalnız video için otomatik kapak) / `none` / izinli kök altında mutlak JPG (açık yol öğe türünden bağımsız doğrulanır; yoksa `400 FILE_NOT_FOUND`; Telethon medyasına eklenir, yok sayılmaz) | `auto` |

- `items` boş / 11 öğe → 422 `VALIDATION_ERROR` (`details.errors` pydantic listesi).
- `target` yoksa → 422 `VALIDATION_ERROR`; biçim geçersizse → 400 `TARGET_INVALID`.
- `topic`/`reply_to_message_id` `0` → 422 `VALIDATION_ERROR`.

### Doğrulama sırası (create_upload kalıbı)

1. Hesap kontrolü (bilinmeyen → 404 `ACCOUNT_UNKNOWN`).
2. `_normalize_album`: `normalize_target`; öğe `file_path` ve açık `thumbnail` yolları
   `resolve_allowed_path(..., require_exists=False)` ile çözülür (mutlak değilse 422
   `VALIDATION_ERROR`; izinli kök dışı → 403 `PATH_NOT_ALLOWED`). Öğe `as`/`supports_streaming`/
   `thumbnail`/`caption`/`parse_mode` normalize edilip `request` özetine yazılır.
3. Idempotency: aynı `(account, "album", key)` + aynı `request_hash` → 200 replay; farklı gövde
   → 409 `IDEMPOTENCY_CONFLICT` (`existing_job_id` ile).
4. Öğe dosyaları `validate_file_path` (varlık/dizin/boş): yok → 400 `FILE_NOT_FOUND`,
   dizin/boş → 422 `VALIDATION_ERROR`; açık thumbnail `validate_thumbnail_path`.
5. `as=video` olan öğe için `probe_video` (`ffprobe`) başarısız → 400 `VIDEO_METADATA_FAILED`
   (`details={"file","as":"video","index"}`).
6. `manager.profile(account)` (bağlan + `get_me`; yetkisiz → 409 `ACCOUNT_NOT_AUTHORIZED`);
   her öğe için `part_count = ceil(size / (part_size_kb*1024))`; `max_parts` aşılırsa →
   400 `FILE_TOO_LARGE` (`details={"index","file","size","part_count","max_parts","part_size_kb","max_file_bytes","premium","account"}`).
7. Hedef eager çözümü `manager.resolve_entity(account, target)` → çözülemezse 400
   `TARGET_INVALID`, yetkisiz → 409 `ACCOUNT_NOT_AUTHORIZED`; **job oluşmaz**.
8. Job atomik `create_or_get_job(kind="album", ...)`; progress başlangıcı toplam bayt/parça.
9. Hata durumlarında dosya yolu doğrulamaları idempotency sorgusundan **sonra** yapılır (upload
   ile aynı: replay, dosya silinmiş olsa da 200 döner).

`request` özeti (hash'e giren alanlar): `{account, target, topic, reply_to_message_id, silent,
part_size_kb, concurrency, items:[{file_path, caption, parse_mode, as, supports_streaming,
thumbnail}]}`. Yollar `resolve()` edilmiş mutlak yollardır; dosya içeriği hash'e girmez.

## 3. Worker akışı

`queued → running → uploading → sending → done/failed/canceled` (dry-run yok).

1. Dosyalar yeniden doğrulanır; boyut/parça sayıları ve `max_parts` kontrolü (`FILE_TOO_LARGE`).
2. Her öğe için `sha256_file` (thread), ardından `upload_engine.prepare_media` (video attribute +
   kapak; `as=video` ffprobe zorunlu → `VIDEO_METADATA_FAILED`).
3. `status="uploading"`: öğeler `items` sırasıyla `upload_engine.parallel_upload` ile yüklenir
   (`part_size_kb`, `concurrency`, `max_parts`, `cancel_event`, flood/retry politikası).
   İlerleme toplam üzerinden birleştirilir: `bytes_done/bytes_total/percent/speed_mb_s/
   parts_done/parts_total/in_flight/elapsed_s/flood_waits/retries`; 0.4 sn throttle ile yazılır.
4. `cancel_event`: öğeler arasında, parça döngüsünde (motor), hedef çözümü/`reply_to` doğrulaması
   sonrası ve her gönderim koşusunun başında kontrol edilir. İptalde mesaj gönderilmez; job
   `canceled` (`CANCELED`, retryable=false). Yüklenmiş ama gönderilmemiş parçalar geri alınamaz.
   Çok koşullu albümde (ör. video + `.srt`) `cancel_event` koşular arasında tetiklenirse
   **önceki koşuların gönderilmiş mesajları geri alınamaz** (silme yoktur); job `canceled`
   olsa bile o mesajlar hedefte kalır.
5. Hedef `resolve_entity`; `reply_to_message_id` varsa `ensure_message_exists`; mesaj yoksa
   job `failed` + `MESSAGE_NOT_FOUND` (404, retryable=false), **mesaj gönderilmez**.
   32-bit dışı `reply_to_message_id` RPC'ye gitmeden aynı hatayı verir.
6. `status="sending"`: `manager.send_album(...)`; öğeler `media_class` başına ardışık koşulara
   ayrılır, her koşu tek `sendMultiMedia` çağrısıdır (aşağıda §4). Yanıt `Updates`'ten mesajlar
   `InputSingleMedia` sırasıyla çıkarılır; eksikse `UPLOAD_FAILED` (502, retryable=true).
7. `status="done"`: `build_album_result` sonucu ve son ilerleme yazılır; geçici kapaklar silinir.
   `failed`/`canceled` terminal durumlarında `result` yazılmaz (`null`); kısmi gönderimde
   gönderilmiş mesajlar `GET /v1/messages` ile görülür.

Hata eşlemesi: motor `UPLOAD_FAILED`/`FLOOD_WAIT`/`FILE_*`/`VIDEO_METADATA_FAILED`; gönderim
`_run_telegram(operation="albüm gönderme")` → RPC hatası 502 `UPLOAD_FAILED` (retryable),
flood → bekle+retry / 429 `FLOOD_WAIT`; restart `SERVER_RESTARTED`.
Çok koşullu albümde ilk koşu gönderildikten sonra sonraki koşu hata verirse job `failed` olur;
ilk koşunun mesajları geri alınamaz. `retry`: kaynak job'ın `request`'i ve `kind="album"` ile
yeni job; başlangıç progress'i toplam bayt/parçadan hesaplanır. **Retry aynı isteği yeni job
olarak çalıştırır: tüm öğeler yeniden yüklenir ve ilk koşu dahil tüm koşular yeniden gönderilir
→ çift mesaj riski (dedupe yok).** `result.groups` yalnızca başarılı (`done`) job'da vardır;
`failed`/`canceled` job'da `result` yoktur (`null`). Kısmi gönderimde hangi mesajların
gittiğini `GET /v1/messages` ile kontrol edin.

## 4. Albüm gönderimi: Telegram davranışı ve uygulama kararı

### 4.1 Canlı doğrulanan Telegram kısıtları

| Deneme | Sonuç |
|---|---|
| `sendMultiMedia` + ham `InputMediaUploadedDocument` (video / `.srt`; tek veya 2 öğe) | `400 MEDIA_INVALID` (`MediaInvalidError`). API dokümanı: *"they must be separately uploaded using messages.uploadMedia first, using raw inputMediaUploaded* constructors is not supported."* |
| `InputMediaUploadedDocument` → `messages.uploadMedia` → `InputMediaDocument`; tek video | ✅ `done`, video attribute + kapak korunur (`has_video_attribute=true`, `has_thumbnail=true`, duration/width/height) |
| Aynı yol; tek `.srt` | ✅ `done`, `type=document` (`mime=text/plain`) |
| Aynı yol; 2 belge (`.srt` + `.srt`) | ✅ `done`, `grouped=true`, aynı `grouped_id` (497, 498 → `14379348961066964`) |
| Aynı yol; **video + `.srt`** (video önce / `.srt` önce; `thumbnail=auto`/`none`; sessiz 1 sn video / sesli 2 sn video; `nosound_video` açık/kapalı) | ❌ `400 MEDIA_INVALID` (`MediaEmptyError` yalnız `nosound_video` kapalıyken sessiz kısa video `DocumentAttributeAnimated` olunca) — **video + belge aynı grupta kabul edilmiyor** |
| `as=document` video + `.srt` (ikisi de belge sınıfı) | ✅ `done`, `grouped=true`, aynı `grouped_id` (`14379351604457596`, mesajlar 501, 502); video `DocumentAttributeVideo`'sunu kaybeder (`is_video=false`, oynatım yok) |

TDLib kaynağı (`td/telegram/MessageContentType.cpp`): `is_homogenous_media_group_content`
`Audio` ve `Document` için `true`; `check_message_group_message_contents`, farklı içerik
türleri varsa homojen türlerin karıştırılmasını reddeder. Yani `Photo`+`Video` karışabilir;
`Document` yalnız `Document` ile, `Audio` yalnız `Audio` ile gruplanır. Telegram Desktop
kaynağında `.srt`/altyazı eşleştirmesi yoktur (istemcinin `.srt`'yi aynı albümdeki videoya
otomatik bağladığı doğrulanamadı).

### 4.2 Uygulama kararı (backend)

- `manager.send_album` öğeleri `media_class` (`video` = `plan.is_video`; aksi `document`)
  başına **ardışık koşulara** ayırır; her koşu `_run_telegram` ile (flood/retry politikası)
  tek `SendMultiMediaRequest` olarak gönderilir. Koşu yanıtındaki mesajlar öğe sırasıyla
  birleştirilir; `result.items` sırası istek `items` sırasıyla aynıdır.
  - Tümü aynı sınıf (ör. iki video veya iki belge) → **tek** koşu → Telegram grubu →
    `grouped=true`, `grouped_id` ortak değer.
  - Karışık (ör. video + `.srt`) → video koşusu ve belge koşusu (her biri 1 öğe) →
    `grouped=false`, `grouped_id=null`; `result.groups` hangi öğelerin bir arada olduğunu
    raporlar. Mesajlar `me`'de öğe sırasıyla ve öğe başına kendi caption'ıyla görünür.
  - Koşu sırası: `reply_to` (verildiyse) yalnız **ilk** koşuya uygulanır; sonraki koşular
    yalnız `topic` varsa forum konusuna (`reply_to=InputReplyToMessage(reply_to_msg_id=topic)`)
    gider. `silent` tüm koşulara uygulanır.
- Öğe başına medya: `client._file_to_media(input_file, force_document=not is_video,
  attributes=plan.attributes, thumb=plan.thumb, supports_streaming=..., nosound_video=True)`
  → `InputMediaUploadedDocument` → `messages.uploadMedia(peer, media=...)` →
  `utils.get_input_media(uploaded.document)` (`InputMediaDocument`). `nosound_video=True`
  Telethon `_send_album` ile aynıdır: sessiz kısa videoların `DocumentAttributeAnimated`
  (GIF) olmasını engeller (animasyonlu belge grupta `MediaEmptyError` veriyordu).
- Caption: öğe başına `client._parse_message_text(caption, parse_mode)` → `InputSingleMedia
  (message=caption, entities=entities)`; `parse_mode=null` düz metin, `html`/`md` entities.
  Parse hatası → `VALIDATION_ERROR` (422).
- Thumbnail: `thumbnail=auto` yalnızca video (`is_video`) öğede `ffmpeg` ile otomatik kapak
  üretir; `none` kapak eklemez; **açık JPG yolu öğe türünden bağımsız doğrulanır
  (`validate_thumbnail_path`; yoksa `400 FILE_NOT_FOUND`) ve `thumb=plan.thumb` ile Telethon
  medyasına eklenir — video olmayan öğede de yok sayılmaz.** Video olmayan öğede otomatik
  kapak üretimi yoktur.
- `random_id`: öğe başına `InputSingleMedia` tarafından otomatik üretilir (TL'de zorunlu).
- Yanıt çıkarımı (`_album_messages_from_result`): `Updates`/`UpdatesCombined` →
  `client._get_response_message(random_ids, ...)` (öğe sırası); `UpdateShortSentMessage`
  (tek öğe) → sentetik `Message`; eşleme eksikse hedef sohbetin son N mesajı (id artan).
  Koşu için beklenen sayıda mesaj çıkmazsa `UPLOAD_FAILED` (502).
- Ürün notu: video + `.srt` için tek Telegram medya grubu ancak video `as=document`
  yapılarak (oynatım/metadata kaybıyla) mümkün; varsayılan davranış video'yu video,
  `.srt`'yi belge olarak ayrı ardışık mesajlarda gönderir. Video + `.srt` tek job içinde
  sıralı gönderilir; iki ayrı upload job'ı/kuyruk beklemesi oluşmaz.

## 5. Sonuç `result` (done)

```json
{
  "chat_id": 8880571411,
  "topic": null,
  "date": "2026-12-16T11:01:16Z",
  "count": 2,
  "message_ids": [499, 500],
  "grouped": false,
  "grouped_id": null,
  "reply_to": null,
  "reply_to_message_id": null,
  "silent": false,
  "items": [
    {"index": 0, "message_id": 499, "file_name": "tgapi_album_test.mp4", "size": 31285,
     "sha256": "111216752045bd942d48fe6200c0eb74dc4e458e18dcd1092bcaee99649d862c",
     "media_type": "video", "subtitle": false, "grouped_id": null,
     "document": {"id": 5841380780709781734, "size": 31285, "mime_type": "video/mp4",
                  "name": "tgapi_album_test.mp4", "has_video_attribute": true,
                  "has_thumbnail": true, "duration": 2.0, "width": 320, "height": 240},
     "verification": {"size_ok": true, "remote_size": 31285}},
    {"index": 1, "message_id": 500, "file_name": "tgapi_album_test.srt", "size": 57,
     "sha256": "df2f8b3d...", "media_type": "document", "subtitle": true, "grouped_id": null,
     "document": {"id": 5841380780709781735, "size": 57, "mime_type": "text/plain",
                  "name": "tgapi_album_test.srt", "has_video_attribute": false,
                  "has_thumbnail": false},
     "verification": {"size_ok": true, "remote_size": 57}}
  ],
  "verification": {"count": 2, "all_size_ok": true, "grouped": false},
  "groups": [
    {"indexes": [0], "message_ids": [499], "grouped_id": null, "grouped": false},
    {"indexes": [1], "message_ids": [500], "grouped_id": null, "grouped": false}
  ],
  "upload_seconds": 0.155, "send_seconds": 0.451, "total_seconds": 0.606,
  "avg_mb_s": 0.19, "flood_waits": 0, "retries": 0
}
```

Alan anlamları:

- `message_ids`: öğe sırasıyla mesaj ID'leri; `count == len(message_ids) == len(items)`.
- `items[i]`: `index`, `message_id`, `file_name` (yerel dosya adı), `size` (yerel bayt),
  `sha256` (yerel dosya SHA-256), `document` (`document_info`), `verification.size_ok`
  (uzak belge boyutu == yerel boyut), `verification.remote_size`.
  Ek: `media_type` (`video` | `document`), `subtitle` (`.srt/.vtt/.ass/.ssa` ise `true`),
  `grouped_id` (o mesajın Telegram `grouped_id`'si; yoksa `null`).
- `grouped`: **tüm** `message_ids` (>=2) aynı ve dolu bir `grouped_id`'ye sahipse `true`;
  aksi halde `false` (tek öğe, ya da karışık sınıf nedeniyle birden fazla koşu).
- `grouped_id`: tüm mesajlar aynı dolu `grouped_id`'ye sahipse o değer (büyük int); aksi halde `null`.
- `verification`: `count` (mesaj sayısı), `all_size_ok` (tüm `items[i].verification.size_ok`),
  `grouped` (`grouped` ile aynı).
- `groups` (ek alan): ardışık mesajların oluşturduğu gerçek medya grupları
  `{indexes, message_ids, grouped_id, grouped}` — çoklu koşu durumunu açıklar.
- `reply_to`: ilk mesajın `reply_to` alanı (`{reply_to_msg_id, reply_to_top_id}` ya da `null`),
  `reply_to_message_id`: istekteki değer (echo), `silent`: istekteki değer (echo),
  `topic`: istekteki değer (echo), `date`: ilk mesajın tarihi (ISO UTC).
- Ek üst düzey: `upload_seconds`, `send_seconds`, `total_seconds`, `avg_mb_s`, `flood_waits`, `retries`.

## 6. Canlı doğrulama sonuçları (16.12.2026, sunucu PID 1724163 — o oturumun anlık görüntüsü; PID yeniden başlatmada değişebilir)

### 6.1 Doğrulama / limit / hata (mesaj göndermez — tümü beklendiği gibi)

| İstek | HTTP | `error.code` |
|---|---|---|
| `items: []` | 422 | `VALIDATION_ERROR` (`too_short`) |
| 11 öğe | 422 | `VALIDATION_ERROR` (`too_long`) |
| `target` yok | 422 | `VALIDATION_ERROR` (`missing`) |
| `topic: 0` / `reply_to_message_id: 0` | 422 | `VALIDATION_ERROR` (`greater_than_equal`) |
| üst düzey ek alan / öğe ek alanı | 422 | `VALIDATION_ERROR` (`extra_forbidden`) |
| `part_size_kb: 1024` | 422 | `VALIDATION_ERROR` (`literal_error`) |
| `concurrency: 33` | 422 | `VALIDATION_ERROR` (`less_than_equal`) |
| `caption` 1025 karakter | 422 | `VALIDATION_ERROR` (`string_too_long`) |
| `account: "nope"` | 404 | `ACCOUNT_UNKNOWN` |
| göreli `file_path` | 422 | `VALIDATION_ERROR` |
| `file_path: "/etc/passwd"` | 403 | `PATH_NOT_ALLOWED` |
| olmayan `file_path` | 400 | `FILE_NOT_FOUND` |
| `target: "!!!"` | 400 | `TARGET_INVALID` |
| çözülemeyen `target: "@tgapi_olmayan_kullanici_987654"` | 400 | `TARGET_INVALID` |
| `.srt` + `as: "video"` | 400 | `VIDEO_METADATA_FAILED` |
| `reply_to_message_id: 999999999999` (job sonrası) | — | job `failed` + `MESSAGE_NOT_FOUND` (404, retryable=false), mesaj yok |

### 6.2 Başarılı albümler (me)

| Job | Öğeler | Durum | Mesajlar | `grouped` / `grouped_id` |
|---|---|---|---|---|
| `job_7ccb8a5669e8` / `job_9b984080bd26` / `job_429c88f7c589` / `job_a7f2da3b6ca4` | 2 öğe video + `.srt` (ilk sürüm/ham `InputMediaUploadedDocument`, sonra `uploadMedia` dönüşümü) | `failed` `UPLOAD_FAILED` (`MediaInvalidError` / `MediaEmptyError`) | — | — |
| `job_19ca5626aa01` | 1 öğe `.srt` (`as=document`, `parse_mode=html`, `reply_to=492`, `silent=true`) | `done` | 493 | `false` / `null`; `reply_to={492,null}`, `silent=true`, metin `TGAPI album test reply` |
| `job_0677f21b38f6` | aynı 1 öğe `.srt` (`reply_to=492`, `silent=true`, `html`) | `done` | 494 | `false` / `null` |
| `job_fc3397263500` | 1 öğe video (`as=auto`, `thumbnail=auto`) | `done` | 495 | `false` / `null`; `has_video_attribute=true`, `has_thumbnail=true`, `duration=1.0` (2290 baytlık 1 sn'lik mp4) |
| `job_ae53bc4d1e3a` | 1 öğe video (2 sn, sesli, 31285 bayt; probe) | `done` | 496 | `false` / `null` |
| `job_98e6c5909f76` | 2 öğe `.srt` + `.srt` (probe) | `done` | 497, 498 | **`true` / `14379348961066964`** (aynı `grouped_id`) |
| `job_912661fae669` | 2 öğe video + `.srt` (final senaryo, `idempotency_key=album-final-2`) | `done` | 499 (video), 500 (`.srt`) | `false` / `null`; `groups=[{0},{1}]`; iki mesaj da öğe başına kendi caption'ıyla `me`'de |
| `job_828bd642e3d1` | 2 öğe video (`as=document`) + `.srt` (bilgi denemesi) | `done` | 501, 502 | **`true` / `14379351604457596`**; ikisi de `media_type=document`, `has_video_attribute=false` (oynatım yok) |

- Final 2 öğeli albüm (`album-final-2`): `POST /v1/albums` → 202 `kind=album`, `status=queued`,
  başlangıç progress `bytes_total=31342, parts_total=2`; aynı gövde → 200 replay +
  `X-Idempotent-Replay: true` (aynı job); caption değiştirilmiş gövde → 409 `IDEMPOTENCY_CONFLICT`;
  `wait` → `done`; progress `bytes_done=31342, parts_done=2, percent=100.0`.
- `GET /v1/messages?chat=me`: 499 `"TGAPI album test video"` (video, `tgapi_album_test.mp4`,
  31285), 500 `"TGAPI album test altyazi"` (document, `tgapi_album_test.srt`, 57) — öğe
  sırası ve öğe başına caption doğrulandı.
- `GET /v1/jobs?kind=album`: yalnız `kind=album` job'lar; `kind=bogus` → 422
  `VALIDATION_ERROR` (`allowed: [upload, send_message, download, forward, album]`).
- `GET /v1/messages?chat=me` 493/494: `.srt` belgesi `text/plain`, `reply_to.reply_to_msg_id=492`.

### 6.3 Bu oturumda `me`'ye bırakılan yeni mesajlar (silinmedi; kural gereği silme yok)

| ID | Kaynak | İçerik |
|---|---|---|
| 493 | `job_19ca5626aa01` | 1 öğe `.srt` (reply 492, silent, html) |
| 494 | `job_0677f21b38f6` | 1 öğe `.srt` (reply 492, silent, html) |
| 495 | `job_fc3397263500` | 1 öğe video |
| 496 | `job_ae53bc4d1e3a` | 1 öğe video (hata ayıklama probe'u) |
| 497, 498 | `job_98e6c5909f76` | 2 öğe `.srt` albümü (probe; `grouped=true`) |
| 499, 500 | `job_912661fae669` | 2 öğe video + `.srt` (final senaryo) |
| 501, 502 | `job_828bd642e3d1` | 2 öğe video `as=document` + `.srt` (bilgi denemesi; `grouped=true`) |

Toplam **10** yeni `me` mesajı oluştu (hedeflenen ≤4; 496–498 ve 501–502 hata ayıklama /
bilgi denemeleridir, 496–498 yanlışlıkla oluşturuldu ve silinmedi). 493–502 dışında yeni mesaj yok.

## 7. OpenAPI, sunucu, bilinen sınırlar

- `docs/openapi.json` canlı `GET /openapi.json`'dan üretildi: **24 path / 27 işlem**
  (yeni `POST /v1/albums`; `AlbumItem`/`AlbumRequest` şemaları; `Job.kind` enum'una `album`;
  `/v1/jobs?kind` açıklaması; `albums` tag'i). Canlı ile birebir eşit.
- Sunucu (16.12.2026 anlık görüntüsü): o oturumda `data/server.pid` = **1724163**
  (`127.0.0.1:8099`), `/v1/health` 200, `version=0.1.0`, `aes_backend=cryptg`.
  PID ve sağlık değerleri canlı sistemde yeniden başlatmayla değişebilir; güncel PID
  için `data/server.pid` dosyasına bakın.
- Sınırlar:
  - Tek albümde en fazla 10 öğe; Telegram sınırı.
  - **Video + belge (`.srt`) aynı Telegram medya grubunda gruplanamaz** (server `MEDIA_INVALID`);
    bu durumda `grouped=false` / `grouped_id=null`, öğeler öğe sırasıyla ayrı ardışık
    mesajlarda gider. Aynı sınıf öğeler (tümü video veya tümü belge) tek grupta birleşir.
  - Foto ayrımı yoktur; video olmayan her öğe `force_document=True` ile belge gider
    (`.jpg` vb. dahil). `as=document` video oynatım attribute'larını kaybeder.
  - Öğe yüklemeleri sırayla yapılır (dosyalar arası paralellik yok); parça içi `concurrency`
    öğe başına uygulanır.
  - Dry-run yoktur; `precheck` yoktur.
  - `.srt`/`.vtt` altyazının Telegram istemcisinde videoya bağlanması istemci davranışına
    bağlıdır; Telegram Desktop kaynağında böyle bir eşleştirme bulunmadı ve sunucu
    video + belgeyi aynı grupta reddettiği için bu API tek grup içinde garanti edemez.
  - `cancel_event` canlıda ayrıca test edilmedi (küçük test dosyaları iptalden önce biter);
    mantık upload ile aynı motorda + öğe/koşu arası kontrollerle uygulanır. Çok koşullu
    albümde koşular arasında tetiklenen iptal, **önceki koşuların gönderilmiş mesajlarını
    geri alamaz** (silme yok).
  - Çok koşullu albümde (ör. video + `.srt`) ilk koşu gönderildikten sonra sonraki koşu hata
    verirse job `failed` olur; ilk koşunun mesajları kalır. **`retry` aynı isteği yeni job
    olarak çalıştırır: tüm öğeleri yeniden yükler ve ilk koşuyu tekrar gönderir → çift mesaj
    riski (dedupe yok).** `result.groups` yalnızca başarılı (`done`) job'da vardır;
    `failed`/`canceled` job'da `result` yoktur (`null`). Kısmi gönderimde hangi mesajların
    gittiğini `GET /v1/messages` ile kontrol edin.
  - Aşırı uzun süren flood/bağlantı hatalarında `_run_telegram` koşuyu tekrar dener; tekrar
    gönderim riski mevcut upload/`send_media` davranışıyla aynıdır (tek RPC sonrası yanıt
    kaybı olsa dahi).
- QA için beklenen semantik: video + `.srt` albümünde `count=2`, `message_ids` 2 eleman,
  `grouped=false`, `grouped_id=null`, `groups` 2 tek-öğeli koşu; tümü belge (`.srt`+`.srt`)
  veya tümü video albümlerinde `grouped=true` ve dolu `grouped_id`.
