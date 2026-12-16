# AI Kullanım Rehberi — TG AI Panel v0.1.0

Bu rehber, **AI ajanları ve otomasyonlar** için TG AI Panel'yi güvenli ve
doğru kullanmanın kısa yol haritasıdır. İnsanlar için genel dokümantasyon:
[README.md](../README.md). Makine okunur şema: [openapi.json](openapi.json).
Kısa özet: [llms.txt](../llms.txt).

> **Tek cümle:** Yerel Telegram kullanıcı hesabınız için yüksek hızlı dosya
> yükleme + mesaj/sohbet API'si; async job'lar, idempotency, dry-run hız testi
> ve MCP araçları. Forum gruplarında salt okunur topic listeleme/okuma (§8);
> **arama, mükerrer ön kontrol, indirme, iletme (forward/toplu forward), albüm/çoklu dosya (video + altyazı tek job; aynı sınıf tek grup, karışık sınıf ayrı ardışık mesajlar), webhook/SSE olayları, yanıt (reply)
> ve medya meta verisi** (§8b); **Wave 1: hesap ekleme/kaldırma + kod/2FA/QR login/logout/status, mesaj düzenleme/silme/reaction, sohbet yönetimi (join/leave/participants/invite/pin + forum konu create/edit), toplu forward (`POST /v1/forward/bulk`)** (§8c)
> da vardır. HTTP `DELETE` metodu yoktur; **mesaj silme yalnız açık kullanıcı
> isteğiyle `POST /v1/messages/delete` ile ve geri alınamaz** (test/otomasyon
> kendi kendine silmez). **Kalıcı web paneli yoktur/kapsam dışıdır** — günlük
> kullanım REST/OpenAPI + CLI + MCP'dir. İlk kurulum için tek seferlik yerel
> `/setup` ekranı vardır (aşağıda §1.1); `/setup/api/*` API anahtarı yerine
> `X-Setup-Token` ister ve OpenAPI'de (40 yol / 46 işlem) görünmez.

### 1.1 İlk kurulum ekranı (yalnız ilk kurulum)

- `accounts.json` boş/eksikse veya `data/setup_token` varsa sunucu açılışta tek
  seferlik bir token üretir ve **loga bir kez**
  `http://127.0.0.1:8099/setup?token=<token>` yazar (Docker: `bash docker.sh logs api`).
- Tarayıcıda bu linki açın: (1) Telegram API ID/API Hash + isteğe bağlı API
  anahtarı, (2) hesap adı + telefon, (3) kod ve 2FA şifresi, (4) QR ile giriş
  alternatifi (`tg://login?...` bağlantısı ve durum takibi), (5) başarı ekranı
  (API anahtarı, `/docs`, CLI/MCP örnekleri).
- Kurulum tamamlanınca `data/setup_token` silinir, `/setup` kapanır ve mevcut
  kurulumlarda olduğu gibi `/docs` çalışmaya devam eder. Token yalnızca bu
  log satırında ve tamamlama yanıtındaki API anahtarında görünür; health veya
  OpenAPI'ye sızmaz.

---

## 1. Temel bilgiler

| Konu | Değer |
|---|---|
| Taban URL | `http://127.0.0.1:8099` (ortam: `TGAPI_URL`) |
| Kimlik doğrulama | `X-API-Key: <TGAPI_API_KEY>` **veya** `Authorization: Bearer <TGAPI_API_KEY>` |
| Anahtarsız uçlar | `GET /v1/health`, `/docs`, `/redoc`, `/openapi.json` |
| İçerik türü | İstek gövdeleri `Content-Type: application/json` |
| Anahtar kaynağı | `telegram-api/.env` içindeki `TGAPI_API_KEY` (asla loga/yazışmaya yazma) |
| Varsayılan hesap | `test` (test hesabı, DC4, non-premium) |
| Şema | `GET /openapi.json` veya [docs/openapi.json](openapi.json) |
| Forum/topic uçları | `GET /v1/chats/{chat}/topics`, `GET /v1/chats/{chat}/topics/{topic_id}`, `GET /v1/messages?topic=ID` (salt okunur); `POST /v1/chats/{chat}/topics` + `PATCH /v1/chats/{chat}/topics/{topic_id}` (forum yönetimi); `topic` gövde alanı ile konuya gönderim — §8, §8c |
| Yeni uçlar (önceki batch, tarihsel) | `GET /v1/search` (arama), `POST /v1/uploads/precheck` + `uploads` `precheck:true`, `POST /v1/downloads`, `POST /v1/forward` (iletme), `POST /v1/albums` (albüm/çoklu dosya; 1..10 öğe tek job; aynı sınıf tek Telegram grubu, karışık sınıf video + altyazı ayrı ardışık mesajlar), `GET /v1/jobs/{id}/events` (SSE), `/v1/webhooks*` (webhook kaydı/liste/patch/test/deliveries), `reply_to_message_id` (mesaj/upload), `duration`/`width`/`height` + `file_sha256` — §8b |
| Wave 1 uçları | `POST /v1/accounts`, `POST /v1/accounts/{account}/remove`, `GET .../status`, `POST .../login/send-code`, `POST .../login/verify`, `POST .../login/qr/start`, `GET .../login/qr/{login_id}`, `POST .../logout`; `POST /v1/messages/{edit,delete,react}`; `POST /v1/chats/{join,leave}`, `GET /v1/chats/{chat}/participants`, `POST /v1/chats/{chat}/{invite,pin}`, forum konu POST/PATCH; `POST /v1/forward/bulk` — §8c; şema: **40 yol / 46 işlem** |
| İstemciler | `clients.tgapi_client` (`python -m clients.tgapi_client`; CLI/Python, `search`, `precheck`, `download`, `forward`, `album`, `webhook`, `events` dahil), `clients.tgapi_mcp` (`python -m clients.tgapi_mcp`; **46 araç**: mevcut 14 + hesap 9, mesaj 3, toplu forward 1, chat admin 9, job 4, webhook 6) |
| Örnekler | [examples/curl/curl_examples.sh](../examples/curl/curl_examples.sh), [examples/python/python_client_demo.py](../examples/python/python_client_demo.py), [examples/mcp/mcp_test.py](../examples/mcp/mcp_test.py), [examples/webhook/webhook_receiver.py](../examples/webhook/webhook_receiver.py) |
| Web arayüzü | **Yok / kapsam dışı** (ürün adı TG AI Panel kalır; tarayıcıdan yükleme yok) |

### Yanıt zarfı

Başarılı (HTTP 200/201/202):

```json
{"ok": true, "data": { }, "request_id": "req_ab12cd34"}
```

Hata (HTTP 4xx/5xx):

```json
{"ok": false,
 "error": {"code": "FILE_NOT_FOUND", "message": "İnsan okur açıklama",
           "retryable": false, "details": {}},
 "request_id": "req_ab12cd34"}
```

Her yanıtta `request_id` vardır (yanıt başlığında `X-Request-ID` olarak da
döner). Hata ayıklarken bu değeri sunucu loglarında arayın. HTTP durum kodu
tek başına yeterli değildir; **`ok` ve `error.code` alanlarını kontrol edin**.

---

## 2. Altın kurallar (ihlal etmeyin)

1. **HTTP `DELETE` yoktur; mesaj silme bilinçli ve geri alınamazdır.** Telegram
   mesaj silme yalnız açık kullanıcı isteğiyle `POST /v1/messages/delete`
   (`{target, message_id, revoke?:true}`) ile yapılır; kanal/süper grupta
   Telethon `revoke` semantiği geçerlidir. Test/otomasyon kendi kendine mesaj
   silmez; test mesajları Kaydedilenler'de kalabilir. Webhook silme ucu yoktur
   (`PATCH {"enabled":false}`).
2. **Testte yalnızca `test` hesabı** (`"account": "test"` veya varsayılan)
   kullanılır. `a` hesabı ana hesaptır; test/otomasyon için kullanmayın.
3. **Gerçek gönderim yalnızca `me` (Kaydedilenler) hedefine** yapılır; kullanıcı
   açıkça başka bir sohbet/kanal belirtmedikçe `target` daima `"me"` olmalıdır.
   Rastgele sohbet ID'si/`@kullanıcıadı` denemeyin.
4. **Büyük dosyada önce `dry_run=true`** ile hız ölçün (mesaj gönderilmez),
   sonra gerçek gönderime geçin. `dry_run=true` iken `target` gerekmez.
5. **Boyut sınırı:** non-premium hesap **2 GiB** (2.097.152.000 bayt, 4000
   parça), premium **4 GiB** (8000 parça). `GET /v1/accounts/test` yanıtındaki
   `max_file_bytes` / `max_parts` değerleri belirleyicidir. Sınırı aşarsanız
   dosyayı bölün; sınırı zorlamayın.
6. **Aynı hesapta aynı anda tek iş çalışır** (`TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT=1`).
   İkinci ve sonraki işler kuyrukta `queued` bekler; aynı anda çok sayıda
   yükleme başlatmayın, işleri sırayla veya `wait` ile yürütün.
7. **Dosya yolu yereldir ve izinli kök altında olmalıdır** (`TGAPI_ALLOWED_ROOTS`,
   bu kurulumda `~` ve `/tmp`). Mutlak yol verin; `/etc`, `/proc` gibi yollar
   `PATH_NOT_ALLOWED` döner.
8. **API anahtarını sızdırmayın:** `.env`'den okuyun; komut çıktısına, loga,
   sohbet geçmişine yazmayın.
9. **Yalnızca `retryable=true` hatalarda** tekrar deneyin; aynı mantıksal işlem
   için **aynı `idempotency_key`**'i kullanın (bkz. §4). `retryable=false`
   hatalarda isteği düzeltmeden tekrar denemek sonucu değiştirmez.
10. **İşin kendi hatası ≠ API hatası:** HTTP çağrısı başarılı olsa bile job
    `failed`/`canceled` olabilir. Her zaman job'ın `status` ve `error` alanına
    bakın.
11. **Forum (topic) GET uçları salt okunurdur:** `GET .../topics`,
    `GET .../topics/{id}` ve `GET /v1/messages?topic=` yalnızca okur; gruplara
    test mesajı **GÖNDERMEYİN** (gönderim yalnızca `me` hedefine; `topic`
    gönderim örnekleri gerçek kullanım içindir). Wave 1'de `POST .../topics`
    (oluştur) ve `PATCH .../topics/{id}` (başlık/kapalı) forum yönetimi
    uçlarıdır; yalnız gerçek kullanımda. Topic ID = mesajlardaki `reply_to`;
    liste üyeliğe/izne bağlıdır; `a` hesabıyla test yapılmamıştır. Ayrıntı: §8, §8c.
12. **Arama, precheck, indirme ve topic GET'leri salt okunurdur:** `GET
    /v1/search`, `POST /v1/uploads/precheck`, `POST /v1/downloads` ve topic
    GET'leri mesaj göndermez/silmez; gruplarda okuma amaçlı kullanılabilir.
    İndirme yalnızca yerel `/tmp` altına yazar. API'de Telegram'dan silme
    yalnız bilinçli `POST /v1/messages/delete` çağrısıyla yapılır. Ayrıntı: §8b.
13. **Mükerrer göndermeden önce `precheck`:** aynı bölümü/dosyayı ikinci kez
    yüklememek için `POST /v1/uploads/precheck` (salt okunur) veya
    `upload`/`tg_upload_file` `precheck:true` kullanın. Eşleşme varsa
    `precheck:true` **409 `DUPLICATE_UPLOAD`** döner ve **job oluşmaz**;
    `precheck` işlemi `dry_run=true` iken yok sayılır. Ayrıntı: §8b.
14. **Webhook'lar at-least-once'dir:** aynı olay için birden fazla teslimat
    gelebilir; alıcı `X-TGAI-Delivery` (`delivery_id`) ile **idempotent**
    davranmalıdır. `X-TGAI-Signature: sha256=<hex>` değerini **ham gövde** +
    secret ile HMAC-SHA256 olarak doğrulayın; geçersizse 401 dönün. Secret
    yalnız create yanıtında düz metin döner; webhook **silme ucu yoktur**
    (`PATCH {"enabled":false}`). Ayrıntı: §8b.
15. **SSE'de başlık gerekir:** `EventSource` özel başlık gönderemez; `curl -N
    -H "X-API-Key: ..."`, `fetch` veya `python -m clients.tgapi_client events` kullanın.
    Anahtarı query'ye koymayın. Ayrıntı: §8b.
16. **Yanıt (reply) ve medya meta verisi:** `reply_to_message_id` yalnız
    `POST /v1/messages` / `POST /v1/uploads` gövdesindedir; canlı yanıt testi
    yalnızca `me`'de yapılır (forum `topic` + reply kombinasyonu canlı test
    edilmedi; gruplara test mesajı yok). `duration`/`width`/`height` ve
    `file_sha256` doğrulama içindir. Ayrıntı: §8b.
17. **İletme (forward) gerçek bir gönderimdir:** `POST /v1/forward` hedef
    sohbete yeni bir forward mesajı oluşturur (içerik yeniden yüklenmez;
    Telegram forward'ıdır). Testte hedef yalnızca `me`'dir; gruplara test
    iletmesi yapılmaz. `hide_author` (`drop_author`) orijinal göndereni gizler
    ama mesaj **senin hesabından forward** olarak görünür;
    `drop_media_captions` yalnız `hide_author=true` ile kullanılır; korunan
    içerik (`noforwards`) iletilemez → `FORWARD_NOT_ALLOWED` (`retryable=false`;
    yeniden denemeyin). `POST /v1/forward` tek mesaj, `POST /v1/forward/bulk`
    tek istekte 1..50 öğe iletir (öğe başına `kind=forward` job; atomik
    preflight; öğe override'ları `hide_author`/`drop_media_captions`/`topic`;
    tümü replay ise 200 + `X-Idempotent-Replay`, aksi 202 `{jobs,count}`);
    albüm medya grubu forward'ı desteklemez (çoklu dosya için `POST /v1/albums`
    — 4c). Ayrıntı: §8b, §8c.
18. **Albüm tek job'dır (çoklu dosya):** `POST /v1/albums` 1..10 dosyayı tek
    job'da gönderir; Telegram `sendMultiMedia` **farklı medya sınıflarını aynı
    grupta kabul etmez** (`400 MEDIA_INVALID`). Aynı sınıf öğeler (tümü video
    veya tümü belge; ör. 2 `.srt`) tek Telegram medya grubunda birleşir
    (`grouped=true`, ortak `grouped_id`); karışık sınıf (ör. video +
    `.srt`/`.vtt` altyazı) ayrı ardışık mesajlarda gider (`grouped=false`,
    `grouped_id=null`, `result.groups`) — yine tek job'dur (ikinci job/kuyruk
    yok, öğe sırası ve öğe başına caption korunur). Video `as=document` +
    `.srt` tek grupta birleşir ama video oynatımı/attribute'u kaybolur
    (önerilmez). `dry_run` **yoktur** (hız testi için upload `dry_run=true`);
    öğeler sırayla yüklenir; `.srt`/`.vtt`/`.ass`/`.ssa` `as=auto`'da
    dokümandır; foto ayrı tür değildir (doküman). Altyazının Telegram
    istemcisinde videoya otomatik bağlanması **doğrulanmadı**; ürün vaadi
    değildir. **Çok koşullu albümde (ör. video + `.srt`) `retry` aynı isteği yeni
    job olarak çalıştırır; tüm öğeleri yeniden yükler ve ilk koşuyu tekrar gönderir
    → çift mesaj riski (dedupe yok).** Koşular arasında iptal önceki koşuların
    gönderilmiş mesajlarını geri alamaz. Testte hedef yalnızca `me`; canlı albüm
    testi 1–2 küçük albüm (2–4 yeni `me` mesajı) ile sınırlıdır. Ayrıntı: §8b.
19. **Hesap/oturum yönetimi güvenlik sınırlarına uyar:** `POST /v1/accounts`
    yeni session'ı yalnız `<data_dir>/sessions/` altına yazar, `api_hash`
    yanıtta dönmez; default hesap kaldırılamaz (`409 ACCOUNT_DEFAULT`); yeni
    hesabın login akışı `send-code` (30 sn cooldown; `phone_code_hash` yanıtta
    **dönmez**) → `verify` (`code`, gerekirse `password`; pending TTL 600 sn,
    ≤5 deneme) veya `qr/start` + `qr/{login_id}` (pending TTL 300 sn) → gerekirse
    `logout`. Aynı `data_dir` için tek süreç (`SERVER_ALREADY_RUNNING`), session
    başına tek süreç (`SESSION_LOCKED`); kaldırma temizliği sürerken aynı id ile
    yeniden ekleme `ACCOUNT_BUSY` (aynı hesabı temizlik sırasında tekrar kaldırma
    `ACCOUNT_UNKNOWN`). Ayrıntı: §8c.
20. **Mesaj eylemleri senkrondur (200):** `POST /v1/messages/edit` (aynı metin
    idempotent başarı; parse hatası 422), `POST /v1/messages/delete` (MCP:
    `tg_delete_message`; `revoke` vars. true; **geri alınamaz**; HTTP `DELETE`
    yok), `POST /v1/messages/react` (RGI emoji doğrulaması; `emoji:null`/boş
    reaction'ı temizler). `message_id` 1..2147483647 dışı RPC'siz 404
    `MESSAGE_NOT_FOUND`. Ayrıntı: §8c.
21. **Sohbet yönetimi:** join/leave/participants/invite/pin ve forum konu
    create/edit gerçek Telegram işlemleridir; testte gruplara yazma yapmayın.
    `me`/`self` hedefi admin uçlarında desteklenmez → `400 TARGET_INVALID`;
    kullanıcı hedefi join/leave/participants için de `400 TARGET_INVALID`.
    Ayrıntı: §8c.
22. **Toplu forward atomik preflight yapar:** `POST /v1/forward/bulk` 1..50
    öğe; herhangi bir öğe doğrulama/idempotency hatasında hiç job oluşmaz.
    Öğe override'ları batch değerlerini ezer; etkin `drop_media_captions=true`
    için etkin `hide_author=true` şart. Testte yalnız `me` hedefi. Ayrıntı: §8c.

---

## 3. Önerilen akış (adım adım)

```
(1) health/accounts  →  (2) dosya hazırlık + dry_run hız testi  →  (3) POST /v1/uploads
        →  (4) GET /v1/jobs/{id}/wait  →  (5) sonuç + doğrulama (GET /v1/messages?chat=me)
```

### 1) Sunucu ve hesap durumunu doğrula

```bash
# anahtarsız
curl -s http://127.0.0.1:8099/v1/health | jq .
# anahtarlı: tanımlı hesaplar
curl -s -H "X-API-Key: $TGAPI_API_KEY" http://127.0.0.1:8099/v1/accounts | jq .
# test hesabının sınırları (Telegram'a bağlanır)
curl -s -H "X-API-Key: $TGAPI_API_KEY" http://127.0.0.1:8099/v1/accounts/test | jq .
```

Beklenen: `data.status == "ok"`, `data.aes_backend == "cryptg"` (hızlı yol),
`data.default_account == "test"`. `/v1/accounts/test` yanıtında `max_parts`
(4000/8000), `max_file_bytes`, `premium` alanlarını not edin.

MCP: `tg_health` → `tg_list_accounts` (isteğe bağlı `{"account": "test"}`).

### 2) Dosya hazırlığı ve `dry_run` hız testi

- Dosyanın **mutlak** yolunu alın (örn. `/tmp/bolum.mkv`), boyutunu `stat` ile
  öğrenin: `part_count = ceil(size / (part_size_kb * 1024))`. Varsayılan
  `part_size_kb=512`; 128/256/512 desteklenir.
- `size > max_file_bytes` ise **göndermeyin**; kullanıcıya bildirin.
- Büyük dosyalarda (ör. > 8 MiB veya video) önce hızı ölçün:

```bash
# 64 MiB /tmp dosyasıyla dry-run: mesaj GÖNDERİLMEZ, yalnızca yükleme hızı ölçülür
curl -s -X POST http://127.0.0.1:8099/v1/uploads \
  -H "X-API-Key: $TGAPI_API_KEY" -H 'Content-Type: application/json' \
  -d '{"file_path":"/tmp/tgapi_hiz_testi.bin","dry_run":true,"concurrency":8,"part_size_kb":512}'
# → {"ok":true,"data":{"id":"job_...","status":"queued",...}}

curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/jobs/job_.../wait?timeout_seconds=180" | jq .
```

`result` beklenen: `{"dry_run": true, "file_id": ..., "parts": 128, "bytes": 67108864,
"upload_seconds": ..., "avg_mb_s": ...}`. Bu ortamda ölçülen hız ~10–50 MB/s aralığındadır (dosya boyutuna ve eşzamanlı
yüke göre; 32 MiB'de ~11–46 MB/s görüldü); kabul eşiği `avg_mb_s >= 5`'tir. `avg_mb_s < 5` ise
ağ/flood/CPU yükünü kontrol edin (`flood_waits`, `retries`).
`concurrency` 8–16 arası en iyisidir; 32'ye kadar izin verilir.

MCP: `tg_upload_file {"file_path": "/tmp/...", "dry_run": true, "wait_seconds": 180}`.

### 3) Gerçek yükleme job'ı oluştur

```bash
curl -s -X POST http://127.0.0.1:8099/v1/uploads \
  -H "X-API-Key: $TGAPI_API_KEY" -H 'Content-Type: application/json' \
  -d '{
    "account": "test",
    "file_path": "/tmp/kucuk_dosya.txt",
    "target": "me",
    "caption": "TGAPI test <token>",
    "as": "auto",
    "concurrency": 8,
    "part_size_kb": 512,
    "idempotency_key": "yukleme-2026-12-16-kucuk-001"
  }'
```

Yanıt **202** ve `data` = job (`status: "queued"` veya `"running"`). `target`
`dry_run=false` iken zorunludur; `topic` yalnızca forum hedeflerinde `target`
ile birlikte verilir. `as`: `auto` (varsayılan; video uzantısı + `ffprobe`
başarılıysa video + kapak, değilse doküman), `video` (zorunlu ffprobe),
`document`. `thumbnail`: `auto` (varsayılan; otomatik kapak **yalnızca video için**),
`none` veya izinli kök altında JPG (açık yol video olmayan öğede de doğrulanır ve
Telethon medyasına eklenir; yok sayılmaz).

MCP: `tg_upload_file {"file_path": "/tmp/kucuk_dosya.txt", "target": "me",
"caption": "TGAPI test", "idempotency_key": "...", "wait_seconds": 180}`.

### 4) Job'ı bekle

```bash
# terminal (done/failed/canceled) olana kadar en fazla 180 sn bekle
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/jobs/job_.../wait?timeout_seconds=180" | jq .
# → data: {"job": {...}, "timed_out": false}
```

- `timed_out: true` **hata değildir**; süre dolmuştur, job hâlâ çalışıyor
  olabilir. `GET /v1/jobs/{id}` ile durumu okuyun ve gerekirse tekrar bekleyin
  (veya `python -m clients.tgapi_client wait <id> --timeout 60`).
- `POST /v1/jobs/{id}/cancel`: `queued` ise anında `canceled`; çalışıyorsa
  parça bitince durur, mesaj gönderilmez.
- `POST /v1/jobs/{id}/retry`: yalnızca `failed`/`canceled` için yeni job
  oluşturur (aynı istek; `idempotency_key` verilmezse `retry:<kaynak_id>`).

MCP: `tg_wait_job {"job_id": "job_...", "timeout_seconds": 180}` veya
`tg_get_job {"job_id": "job_..."}`.

### 5) Sonucu doğrula

Başarılı upload (`status == "done"`, `dry_run=false`) `result` örneği:

```json
{"message_id": 444, "chat_id": -100..., "topic": null,
 "document": {"id": 123, "size": 1048576, "mime_type": "text/plain", "name": "kucuk_dosya.txt",
              "has_video_attribute": false, "has_thumbnail": false},
 "local_size": 1048576,
 "verification": {"size_ok": true, "remote_size": 1048576, "topic_ok": null, "reply_to": null},
 "upload_seconds": 0.2, "send_seconds": 0.1, "total_seconds": 0.3, "avg_mb_s": 5.1,
 "flood_waits": 0, "retries": 0}
```

Kontrol listesi:
- `status == "done"`, `result.message_id` dolu, `verification.size_ok == true`
  (ve `local_size == document.size`).
- `topic` verildiyse `verification.topic_ok == true` olmalı; `false` ise
  `verification.topic_warning` alanına bakın (iş yine `done` olabilir).
- Mesaj gerçekten gitti mi? `GET /v1/messages?chat=me&limit=5` (MCP:
  `tg_get_messages {"chat": "me", "limit": 5}`) ile `message_id`/caption'ı
  kontrol edin. **Doğrulama için mesaj silmeyin.** (HTTP `DELETE` yok; mesaj
  silme yalnız açık kullanıcı isteğiyle `POST /v1/messages/delete`, geri alınamaz.)
- `send_message` sonucu: `{"message_id": ..., "chat_id": ..., "topic": null,
  "date": "ISO", "reply_to": ...}`.

`status == "failed"` ise `error.code` + `error.retryable` + `request_id`'yi
raporlayın; `retryable=true` ise yeni deneme yapın (§7).

---

## 4. Idempotency (`idempotency_key`)

- Kapsam: `(account, kind, key)` — `kind` `upload` veya `send_message`.
- **Aynı anahtar + aynı normalize edilmiş istek gövdesi** → mevcut job döner
  (**HTTP 200**, yanıt başlığı `X-Idempotent-Replay: true`). Yeni iş
  oluşmaz; ağ hatası sonrası güvenle tekrar deneyebilirsiniz.
- **Aynı anahtar + farklı gövde** → **409 `IDEMPOTENCY_CONFLICT`**. Aynı
  anahtarı farklı içerik için kullanmayın; yeni içerik = yeni anahtar.
- Anahtar 1..128 karakterdir. Öneri: `f"{kind}-{içerik_hash}-{tarih}"` veya
  `f"yukleme-{uuid4()}"`. Geri dönüşü olmayan gönderimlerde (gerçek upload,
  `send_message`) mutlaka anahtar kullanın.
- `POST /v1/jobs/{id}/retry` yeni job üretir; gövdede `idempotency_key`
  verilmediyse `retry:<kaynak_job_id>` kullanılır.
- Aynı anahtarı **aynı** istekle tekrar denemek güvenlidir; farklı istekle
  denemek 409 üretir.

```bash
KEY="yukleme-$(date +%s)-001"
# 1. istek → 202 + job_id
curl -s -X POST http://127.0.0.1:8099/v1/uploads -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d "{\"file_path\":\"/tmp/kucuk.txt\",\"target\":\"me\",\"caption\":\"test\",\"idempotency_key\":\"$KEY\"}"
# Ağ hatası oldu → aynı gövdeyle tekrar → 200 + X-Idempotent-Replay: true + aynı job
```

MCP: `tg_upload_file` / `tg_send_message` araçlarında `idempotency_key` parametresi.

---

## 5. Job modeli ve durumlar

```
          ┌─────────┐  worker alır   ┌─────────┐  upload (dry_run değil)  ┌───────────┐
POST ───► │ queued  │ ─────────────► │ running │ ────────────────────────► │ uploading │
          └─────────┘                └─────────┘                           └───────────┘
               │                          │                                     │ parça bitti
               │ cancel (anında)          │ hata                                ▼
               ▼                          ▼                              ┌───────────┐
          ┌─────────┐                ┌────────┐  (dry_run değilse)      │ sending   │
          │ canceled│◄───────────────│ failed │◄────────────────────────└───────────┘
          └─────────┘   cancel       └────────┘                                │
               ▲         (parça bitince, mesaj yok)                            ▼
               │                                                          ┌────────┐
               └───────────────────────────────────────────────────────── │  done  │
                                                                          └────────┘
```

- `send_message`: `queued → running → done | failed` (upload/sending yok).
- Terminal durumlar: `done`, `failed`, `canceled`. Diğerleri (`queued`,
  `running`, `uploading`, `sending`) geçicidir; `wait`/`poll` ile izleyin.
- `progress` her job'da bulunur: `bytes_done`, `bytes_total`, `percent`,
  `speed_mb_s`, `parts_done`, `parts_total`, `in_flight`, `elapsed_s`,
  `flood_waits`, `retries`. Upload sırasında en az 500 ms'de bir güncellenir.
- `error` yalnızca terminal `failed`/`canceled` durumda doludur:
  `{code, message, retryable}`. `canceled` için `code: "CANCELED"`.
- `result` yalnızca `done` durumda doludur (upload / dry_run / send_message
  biçimleri §3'te).
- Sunucu yeniden başlarsa yarıda kalan `running/uploading/sending` job'lar
  `failed` + `SERVER_RESTARTED` (`retryable=true`) olur; `queued` job'lar
  yeniden planlanır. Job'lar SQLite'ta kalıcıdır (`data/tgapi.sqlite3`).

---

## 6. Hata kodları ve `retryable`

| Kod | HTTP | `retryable` | Anlam / ne yapmalı |
|---|---|---|---|
| `UNAUTHORIZED` | 401 | false | Anahtar yok/yanlış. `TGAPI_API_KEY` ve `X-API-Key` başlığını kontrol edin. |
| `FORBIDDEN` | 403 | false | Erişim reddedildi (ör. izin verilmeyen işlem). |
| `NOT_FOUND` | 404 | false | Kayıt/uç bulunamadı (job, sohbet, mesaj). ID'yi kontrol edin. |
| `VALIDATION_ERROR` | 422 | false | Alan/format hatası. `details` alanına bakın; şemayı düzeltin. |
| `PATH_NOT_ALLOWED` | 400/403 | false | `file_path`/`thumbnail` izinli köklerin dışında. Dosyayı `/tmp` veya ev dizini altına koyun; mutlak yol verin. |
| `FILE_NOT_FOUND` | 400 | false | Yol yok. Dosyanın var olduğunu ve sunucuyla aynı makinede olduğunu doğrulayın. |
| `ACCOUNT_UNKNOWN` | 404 | false | Hesap ID'si tanımlı değil. `GET /v1/accounts` ile kontrol edin. |
| `ACCOUNT_NOT_AUTHORIZED` | 409/401 | false | Session geçersiz/yetkisiz. Yapılandırma sorunu; kullanıcıya bildirin. |
| `ACCOUNT_EXISTS` | 409 | false | Aynı hesap id'si zaten var (`POST /v1/accounts`). |
| `ACCOUNT_DEFAULT` | 409 | false | Default hesap kaldırılamaz; önce `default_account` değiştirin. |
| `ACCOUNT_BUSY` | 409 | **true** | Hesap kaldırma temizliği sürerken aynı id ile yeniden **ekleme**; kısa süre sonra tekrar deneyin (aynı hesabı tekrar kaldırma `404 ACCOUNT_UNKNOWN`). |
| `SESSION_LOCKED` | 409 | false | Aynı session başka süreçte açık. |
| `LOGIN_FAILED` | 400 | false | Login/2FA başarısız; `details.reason` (`code_expired`/`too_many_attempts`). |
| `PASSWORD_REQUIRED` | 400 | false | 2FA hesabı; `verify` gövdesine `password` ekleyin. |
| `RATE_LIMITED` | 429 | **true** | Login cooldown/backoff; `details.retry_after_s` kadar bekleyin. |
| `CHAT_NOT_FOUND` | 404 | false | Admin uçlarında sohbet/kanal bulunamadı. |
| `CHAT_WRITE_FORBIDDEN` | 403 | false | Sohbete yazma/işlem izni yok. |
| `MESSAGE_ID_INVALID` | 400 | false | Telegram mesaj ID'sini reddetti (edit/delete). |
| `MESSAGE_ACTION_FAILED` | 502 | **true** | Mesaj eyleminde sınıflandırılmamış RPC/bağlantı hatası. |
| `FILE_TOO_LARGE` | 400 | false | `part_count > max_parts` (2 GiB / 4 GiB). Dosyayı bölün; `dry_run` ile sınırı aşmayın. |
| `IDEMPOTENCY_CONFLICT` | 409 | false | Aynı anahtar farklı gövdeyle kullanılmış. Yeni anahtar üretin veya isteği aynen tekrarlayın. |
| `JOB_NOT_CANCELABLE` | 409 | false | Job zaten terminal. Güncel durumu `GET /v1/jobs/{id}` ile okuyun. |
| `JOB_NOT_RETRYABLE` | 409 | false | Yalnızca `failed`/`canceled` job'lar retry edilebilir. |
| `TARGET_INVALID` | 400 | false | Hedef çözümlenemedi. `me`, sayısal ID veya `@kullanıcıadı`; testte `me`. |
| `NOT_A_FORUM` | 400 | false | Topic ucu forum grubu olmayan sohbete uygulandı (`me`, normal grup/kanal). `GET /v1/chats/{chat}` → `is_forum` olan forum grubu seçin; ayrıntı §8. |
| `TOPIC_NOT_FOUND` | 404 | false | Forum konusu bulunamadı (`topics/{topic_id}`). `topics` listesindeki `id` ile karşılaştırın; ayrıntı §8. |
| `VIDEO_METADATA_FAILED` | 400 | false | `as=video` için `ffprobe` başarısız. `as=auto`/`document` deneyin. |
| `FLOOD_WAIT` | 429 | **true** | Telegram flood beklemesi (`TGAPI_MAX_FLOOD_WAIT_S` üstü). Bir süre bekleyip tekrar deneyin; aynı `idempotency_key` ile `retry` veya yeni istek. |
| `UPLOAD_FAILED` | 502 | **true** | Yükleme/bağlantı hatası. Backoff ile tekrar deneyin (`retry` ucu). |
| `INTERNAL` | 500 | **true** | Sunucu iç hatası. `request_id` ile loglara bakın; kısa bekleme sonrası tekrar. |
| `SERVER_RESTARTED` | job error | **true** | Sunucu yeniden başlarken iş kesildi. `retry` ucu ile yeniden deneyin. |

İstemci/MCP tarafında üretilen ek kodlar (API zarfı değil, taşıma hatası):

| Kod | `retryable` | Anlam |
|---|---|---|
| `CONNECTION_ERROR` | true | Sunucuya ulaşılamıyor. `bash run.sh` ile başlatın; `TGAPI_URL`'i kontrol edin. |
| `TIMEOUT` | true | İstek zaman aşımı. Job'ı `tg_get_job`/`GET /v1/jobs/{id}` ile kontrol edin; `--wait` için daha uzun bütçe kullanın. |
| `CONFIG_ERROR` | false | `TGAPI_API_KEY` yok. Ortam değişkeni veya `.env` ayarlayın. |
| `INVALID_RESPONSE` | true | Sunucu JSON olmayan/boş yanıt döndürdü (yanlış port/URL olabilir). |
| `UNKNOWN_TOOL` / `INVALID_ARGUMENTS` | false | MCP: araç adı/argümanları hatalı; `tools/list` şemasına bakın. |

> Not: `retryable=true` olsa bile **sınırsız** denemeyin: 2, 4, 8… sn artan
> backoff, en fazla 6 deneme. `retryable=false` hatalarda önce isteği/veriyi
> düzeltin. `FLOOD_WAIT` sonrası hemen tekrar denemek flood'u uzatabilir.

---

## 7. Örnek tam akış (küçük dosya → `me`)

```bash
BASE=http://127.0.0.1:8099
KEY_HDR="X-API-Key: $TGAPI_API_KEY"
TOKEN="$(python3 -c 'import secrets;print(secrets.token_hex(4))')"
FILE="/tmp/tgapi_ai_ornek_${TOKEN}.txt"
printf 'TGAPI AI ornegi %s\n' "$TOKEN" > "$FILE"

# 1) health
curl -s "$BASE/v1/health" | jq -e '.data.status == "ok"'

# 2) gerçek küçük yükleme (idempotency anahtarıyla)
JOB_JSON="$(curl -s -X POST "$BASE/v1/uploads" \
  -H "$KEY_HDR" -H 'Content-Type: application/json' \
  -d "{\"account\":\"test\",\"file_path\":\"$FILE\",\"target\":\"me\",\"caption\":\"TGAPI AI test $TOKEN\",\"idempotency_key\":\"ai-ornek-$TOKEN\"}")"
JOB_ID="$(printf '%s' "$JOB_JSON" | jq -r '.data.id')"

# 3) bekle
curl -s -H "$KEY_HDR" "$BASE/v1/jobs/$JOB_ID/wait?timeout_seconds=120" \
  | jq -e '.data.timed_out == false'

# 4) sonucu oku ve doğrula
curl -s -H "$KEY_HDR" "$BASE/v1/jobs/$JOB_ID" \
  | jq '{status: .data.status, message_id: .data.result.message_id, size_ok: .data.result.verification.size_ok}'
curl -s -H "$KEY_HDR" "$BASE/v1/messages?chat=me&limit=5" \
  | jq --argjson mid "$(curl -s -H "$KEY_HDR" "$BASE/v1/jobs/$JOB_ID" | jq '.data.result.message_id')" \
      '.data.items | map(select(.id == $mid)) | length'   # 1 beklenir

# 5) metin mesajı (hedef me)
curl -s -X POST "$BASE/v1/messages" -H "$KEY_HDR" -H 'Content-Type: application/json' \
  -d "{\"account\":\"test\",\"target\":\"me\",\"text\":\"TGAPI AI mesaj $TOKEN\",\"idempotency_key\":\"ai-mesaj-$TOKEN\"}" | jq .
```

Dosyayı işiniz bitince `rm -f "$FILE"` ile silebilirsiniz (yerel geçici dosya
temizliği sizin sorumluluğunuzdur; Telegram mesaj silme yalnız bilinçli
`POST /v1/messages/delete` ile ve geri alınamaz).

### Python (`clients.tgapi_client`)

```python
import sys
sys.path.insert(0, "/home/claudecodexsever/Projeler/3/telegram-api")
from clients.tgapi_client import TGAPIClient, wait_for_job, ApiError

client = TGAPIClient()                      # TGAPI_URL + TGAPI_API_KEY (env/.env)
health = client.health()
assert health["status"] == "ok"

job = client.create_upload({
    "account": "test",
    "file_path": "/tmp/tgapi_ai_ornek.txt",
    "target": "me",
    "caption": "TGAPI AI test",
    "idempotency_key": "ai-ornek-001",
})
final_job, timed_out, _ = wait_for_job(client, job["id"], total_timeout=180)
if final_job["status"] == "done":
    print("message_id:", final_job["result"]["message_id"],
          "size_ok:", final_job["result"]["verification"]["size_ok"])
else:
    print("hata:", final_job["error"])      # örn. FLOOD_WAIT / UPLOAD_FAILED
```

CLI karşılığı: `python -m clients.tgapi_client upload --path /tmp/kucuk.txt --target me
--caption "TGAPI AI test" --idempotency-key ai-ornek-001 --wait --json`.

---

## 8. Forum konuları (topics) akışı

Forum gruplarında **konu listeleme**, **tek konu** ve **konuya göre mesaj
okuma** salt okunurdur. **Topic ID = mesajlardaki `reply_to`** (`reply_to_msg_id`
/ `reply_to_top_id`) = `topics` listesindeki `id`. Akış:

```
chat çöz (GET /v1/chats/{chat} → is_forum) ──► topics listele/ara
  (GET /v1/chats/{chat}/topics?limit=&q=)
        ──► topic seç (id; gerekirse GET /v1/chats/{chat}/topics/{topic_id})
              ──► oku: GET /v1/messages?chat={chat}&topic={id}&limit=...
                  (mesajların reply_to alanı konuya işaret eder)
              ──► (yalnızca bilinçliyse) gönder: POST /v1/uploads |
                  POST /v1/messages gövdesinde "topic": id
```

> **Test kuralı:** Topic testleri salt okunurdur; gruplara mesaj
> **GÖNDERİLMEZ**. Test forum grupları: `-1003930719892` (Regular Show;
> 9 öğe = General + 8 sezon, `count=8`) ve `-1004499591562` (Adventure Time;
> 13 öğe, `count=12`). `-1004394009245` forum değildir → `NOT_A_FORUM`.
> `a` hesabı kullanılmaz; HTTP `DELETE` yoktur ve bu testler mesaj silmez
> (silme yalnız bilinçli `POST /v1/messages/delete`, geri alınamaz).

### 1) Sohbeti çöz ve forum olduğunu doğrula

```bash
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  http://127.0.0.1:8099/v1/chats/-1003930719892 | jq '{id:.data.id, title:.data.title, is_forum:.data.is_forum}'
# → {"id":-1003930719892,"title":"Regular Show ...","is_forum":true}
```

`me` veya normal grup/kanal forum değildir; `topics` uçları **400
`NOT_A_FORUM`** döner. `GET /v1/chats/{chat}` yanıtındaki `is_forum` alanı
forum grubunu gösterir (alan yoksa/`false` ise topic uçlarını denemeyin).

### 2) Konuları listele / ara

```bash
# İlk 10 konu (sıra Telegram'dan gelir; General id=1 sonda olabilir)
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/chats/-1003930719892/topics?limit=10" | jq '.data | {count, items: [.items[] | {id,title,top_message,unread_count,closed,pinned}]}'
# Başlıkta arama (q boşsa yok sayılır)
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/chats/-1003930719892/topics?q=Sezon%2007" | jq '.data.items'
```

- `data`: `{chat:{id,title,type,username,is_forum}, items:[TopicItem], count}`.
- `TopicItem`: `{id, title, top_message, unread_count, closed, pinned, hidden,
  date, icon_color}`; `ForumTopicDeleted` öğeleri atlanır.
- `count` Telegram'ın toplam sayısıdır; **General (id=1)** listede olabilir →
  `len(items) != count` olabilir (ör. 9 öğe, `count=8`). `limit` 1..100
  (vars. 50).
- CLI: `.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --limit 3`
  (okunaklı tablo) veya `--json` (tek satır zarf).
- MCP: `tg_list_topics {"chat": "-1003930719892", "limit": 10}` (isteğe bağlı
  `q`, `account`).

### 3) Tek konu (detay)

```bash
# id=180 → "🎬 Sezon 07", top_message=256
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  http://127.0.0.1:8099/v1/chats/-1003930719892/topics/180 | jq '.data.topic'
# Olmayan konu → 404 TOPIC_NOT_FOUND (retryable=false)
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  http://127.0.0.1:8099/v1/chats/-1003930719892/topics/999999
```

`data`: `{chat, topic}`. CLI:
`.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --topic-id 180`.

### 4) Konunun mesajlarını oku

```bash
# Sezon 06 (topic=154): yalnız o konunun mesajları; reply_to 154'e işaret eder
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/messages?chat=-1003930719892&topic=154&limit=3" \
  | jq '.data | {count, items: [.items[] | {id, reply_to, text: (.text|.[0:40])}]}'
```

- Yanıt şekli değişmez: `{items, count}`; mesajlarda `reply_to` artık konuyu
  gösterir (`{"reply_to_msg_id": 154, "reply_to_top_id": null}`).
- `topic` yoksa davranış eskisi gibidir. Forum olmayan sohbette `topic`
  verilirse **400 `NOT_A_FORUM`**; `topic=0`/metin → 422 `VALIDATION_ERROR`.
- CLI: `.venv/bin/python -m clients.tgapi_client messages --chat -1003930719892
  --topic 154 --limit 3`.
- MCP: `tg_get_messages {"chat": "-1003930719892", "topic": 154, "limit": 3}`.

### 5) Konuya gönderim (isteğe bağlı — yalnızca bilinçli kullanımda)

`POST /v1/messages` ve `POST /v1/uploads` gövdesinde `topic` alanı
`reply_to=topic` olarak kullanılır. `topic` verilirse `target` zorunludur;
`dry_run=true` iken `topic` yok sayılır. **Bu gerçek mesaj gönderir; testte
gruplara GÖNDERMEYİN** (test gönderimi yalnızca `me` hedefine).

```bash
# Yalnızca gerçek kullanımda (örnek): forum grubundaki konuya metin
curl -s -X POST http://127.0.0.1:8099/v1/messages \
  -H "X-API-Key: $TGAPI_API_KEY" -H 'Content-Type: application/json' \
  -d '{"target":"-1003930719892","text":"Konuya mesaj","topic":180,"idempotency_key":"forum-001"}'
# Upload: aynı gövdeye "topic": 180 + "target": "-100..."; dry_run=true ise topic yok sayılır
# MCP: tg_send_message {"target":"-1003930719892","text":"...","topic":180,"idempotency_key":"..."}
#      tg_upload_file {"file_path":"/tmp/dosya.bin","target":"-1003930719892","topic":180,"wait_seconds":300}
```

Sonuç doğrulaması: `result.topic` verilen ID, `result.verification.topic_ok`
`true` (değilse `verification.topic_warning`), `result.reply_to` dolu.

### Topic hata kodları

| Kod | HTTP | `retryable` | Anlam / ne yapmalı |
|---|---|---|---|
| `NOT_A_FORUM` | 400 | false | Sohbet forum grubu değil (`me`, normal grup/kanal). `GET /v1/chats/{chat}` → `is_forum` veya `tg_list_topics` ile forum grubu seçin. |
| `TOPIC_NOT_FOUND` | 404 | false | Konu bulunamadı (`topics/{topic_id}`). ID'yi `topics` listesindeki `id` ile karşılaştırın. |
| `VALIDATION_ERROR` | 422 | false | `topic` int ≥ 1 olmalı; `limit` 1..100. `details` alanına bakın. |
| `UNAUTHORIZED` | 401 | false | Topic uçları da API anahtarı ister (`X-API-Key` / Bearer). |

### Yasaklar ve sınırlar (topic)

- **Gruplara test mesajı göndermeyin**; gerçek gönderim yalnızca `me` hedefine.
  `topic` gönderim örnekleri sadece gerçek kullanım içindir.
- **HTTP `DELETE` yok; bu topic GET akışı silme yapmaz.** Mesaj silme yalnız
  bilinçli `POST /v1/messages/delete` (geri alınamaz). Wave 1'de konu oluşturma
  (`POST .../topics`) ve güncelleme (`PATCH .../topics/{id}` — başlık/kapalı)
  vardır; konu silme ucu yoktur. Ayrıntı: §8c.
- **`a` hesabı yok**: topic testleri yalnızca `test` hesabıyla salt okunurdur.
- Konu listesi **üyeliğe/izne bağlıdır**; erişilemeyen grupta uygun hata döner.
- Topic GET uçları **salt okunurdur**: `GET .../topics`, `GET .../topics/{id}`,
  `GET /v1/messages?topic=` mesaj göndermez/silmez (yazma uçları §8c).

---

## 8b. Yeni akışlar (bu batch): arama, precheck, indirme, iletme (forward), albüm/çoklu dosya, webhook/SSE, yanıt, medya

Bu bölümdeki tüm uçlar v0.1.0 içinde geriye dönük uyumludur (yeni alanlar +
yeni uçlar). Kural aynı: **HTTP `DELETE` yok (mesaj silme yalnız bilinçli
`POST /v1/messages/delete`, geri alınamaz; bu akışlar kendi kendine silmez),
gruplara test mesajı yok, `a` hesabı yok, testte `test` hesabı + `me` hedefi,
web arayüzü yok.** Yeni hata kodları:
`DUPLICATE_UPLOAD` (409), `NO_MEDIA`, `LINK_INVALID`, `DEST_INVALID`
(400/ job failed), `DOWNLOAD_FAILED` (502, retryable), `FORWARD_FAILED` (502,
retryable), `FORWARD_NOT_ALLOWED` (403, retryable=false; genelde job `failed`).
Albüm (`POST /v1/albums`) **yeni hata kodu getirmez**; mevcut upload/yanıt
kodları geçerlidir (`UPLOAD_FAILED`, `FLOOD_WAIT`, `FILE_NOT_FOUND`,
`FILE_TOO_LARGE`, `VIDEO_METADATA_FAILED`, `MESSAGE_NOT_FOUND`,
`TARGET_INVALID`, `VALIDATION_ERROR`).

### 1) Arama ile bölüm bul → mesaja yanıt (`/v1/search` + `reply_to_message_id`)

```bash
# 1) Forum konusunda bölümü ara (salt okunur; Regular Show / Sezon 07 → msg 256)
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "$B/v1/search?q=Eileen&chat=-1003930719892&topic=180&limit=5" | python3 -m json.tool
# 2) Bulunan mesaj ID'sini al (msg.id = 256); Caption/text'i de alabilirsin.
# 3) O mesaja yanıt ver — canlı testte hedef YALNIZCA me; grup örneği gerçek kullanım içindir:
curl -s -X POST "$B/v1/messages" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"target":"me","text":"TGAPI yanıt testi","reply_to_message_id":450}'
# 4) Job'ı bekle: GET /v1/jobs/{id}/wait?timeout_seconds=60
#    → result.reply_to.reply_to_msg_id == 450, result.reply_to_message_id == 450
```

- CLI: `python -m clients.tgapi_client search --q Eileen --chat -1003930719892 --topic 180`
  → `python -m clients.tgapi_client send --target me --text "yanıt" --reply-to 450 --wait`
  (veya `upload ... --reply-to 450 --precheck --wait`; dosya yanıtı
  `verification.reply_to_ok=true` döner).
- MCP: `tg_search {"q":"Eileen","chat":"-1003930719892","topic":180,"limit":5}`
  → `tg_send_message {"target":"me","text":"yanıt","reply_to_message_id":450,"wait_seconds":60}`.
- Not: `reply_to_message_id` verildiğinde `target` zorunludur; geçersiz mesaj
  ID'si job **`failed` + `MESSAGE_NOT_FOUND`** (404 eşdeğeri) olur ve mesaj
  gönderilmez; forum'da `topic` + `reply_to_message_id` birlikte `top_msg_id`
  ile kurulur (canlı test yok).
- **Yapmayın:** gruplara test yanıtı göndermeyin; `search` sonuçlarını
  `reply-to` ile yalnızca gerçek kullanımda hedefleyin.

### 2) Precheck → upload (`/v1/uploads/precheck` + `precheck:true`)

```bash
# 1) Salt okunur ön kontrol (dosya farklı; caption msg 256 ile aynı → exists=true, reasons=[caption])
CAP="$(curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "$B/v1/messages?chat=-1003930719892&topic=180&limit=1" | \
  python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["items"][0]["text"])')"
printf 'kucuk dosya\n' > /tmp/tgapi_precheck.bin
python3 - "$CAP" <<'PY' > /tmp/tgapi_precheck_body.json
import json,sys
print(json.dumps({"target":"-1003930719892","topic":180,"caption":sys.argv[1],
                  "file_path":"/tmp/tgapi_precheck.bin","scan_limit":100}, ensure_ascii=False))
PY
curl -s -X POST "$B/v1/uploads/precheck" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' --data-binary @/tmp/tgapi_precheck_body.json | python3 -m json.tool
# 2) Gerçek gönderimden önce upload gövdesine "precheck": true ekleyin:
#    eşleşme varsa 409 DUPLICATE_UPLOAD (job OLUŞMAZ); yoksa normal 202 job.
curl -s -X POST "$B/v1/uploads" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"file_path":"/tmp/kucuk.bin","target":"me","caption":"…","precheck":true}'
```

- CLI: `python -m clients.tgapi_client precheck --path /tmp/tgapi_precheck.bin --target -1003930719892 --topic 180 --caption "$CAP"`
  → `exists`, `matches` (msg/job, nedenler, belge), `scanned`. Eşleşme varsa
  upload komutunda `--precheck` **çıkış 1 + `DUPLICATE_UPLOAD`** zarfı verir
  (job yok); `--json` ile makine okunur.
- MCP: `tg_precheck_upload {"file_path": "...", "target": "-1003930719892", "topic": 180, "caption": "..."}`
  → `isError:false`, `data.exists/matches` (salt okunur). `tg_upload_file
  {"precheck":true, ...}` eşleşmede **`isError:true` + `DUPLICATE_UPLOAD` +
  `details.matches` + `hint`** döner; job oluşmaz. Farklı dosya/caption ile
  202 job → `done`.
- Eşleşme nedenleri: `caption` (normalize birebir), `size`, `name` (boyutla
  birlikte), `hash` (aynı `account+target+topic` kapsamında API'den geçmiş
  upload'lar; `source:"uploads"`, `job_id` dolu). Yerel hash defteri yalnız
  API upload'larını kapsar; eski mesajlar caption/size/name ile yakalanır.
- **Yapmayın:** eşleşme varken yeni kopya göndermeyi otomatik tekrarlamayın;
  kullanıcıya `matches` özetini gösterin. `scan_limit` en çok 200; tarama son
  N mesajla sınırlıdır.

### 3) Upload/indirme sonrası otomasyon: webhook + SSE (Stremio örneği)

Webhook'lar REST iledir; MCP webhook araçları da vardır (`tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`, `tg_update_webhook`, `tg_test_webhook`, `tg_list_webhook_deliveries`). CLI: `python -m clients.tgapi_client webhook ...`; SSE için MCP `tg_job_events`.

```bash
# 0) Yerel alıcı (HMAC doğrular; job.done'da Stremio indeks tetikleme örneği basar)
.venv/bin/python examples/webhook/webhook_receiver.py --register --events job.done --timeout 120
#    --register: webhook'u oluşturur (http://127.0.0.1:8765/hook, secret üretir),
#    çıkışta PATCH enabled:false yapar (silme yok). Test: --self-test (14 kontrol).

# 1) Elle kayıt (secret yalnız create yanıtında düz metin döner; saklayın):
curl -s -X POST "$B/v1/webhooks" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"url":"http://127.0.0.1:8765/hook","events":["job.done","job.failed"],"secret":"en-az-8-karakter","enabled":true}'
# 2) Test teslimatı (tek deneme; alıcı yoksa delivered:false, HTTP 200):
curl -s -X POST "$B/v1/webhooks/wh_.../test" -H "X-API-Key: $TGAPI_API_KEY" | python3 -m json.tool
# 3) Bir job tetikleyin (dry-run job da job.done üretir; mesaj GÖNDERİLMEZ):
curl -s -X POST "$B/v1/uploads" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"file_path":"/tmp/tgapi_dry.bin","dry_run":true}'
# 4) Teslimat kayıtları + devre dışı bırakma:
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/webhooks/wh_.../deliveries?limit=5" | python3 -m json.tool
curl -s -X PATCH "$B/v1/webhooks/wh_..." -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"enabled":false}' | python3 -m json.tool
```

Alıcı tarafında doğrulama (ham gövde!):

```python
import hashlib, hmac, json

def verify(secret: str, raw_body: bytes, header: str) -> bool:
    value = header.strip()
    if value.lower().startswith("sha256="):
        value = value[len("sha256="):]
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, value.lower())

# raw_body = istek gövdesinin HAM baytları (json.loads/dumps ile yeniden üretmeyin!)
# header = headers["X-TGAI-Signature"];  geçersizse 401 dönün (API 3 denemeye kadar tekrar dener)
payload = json.loads(raw_body)
# {"event":"job.done","delivery_id":"dl_...","created_at":"...","job":{...public job...}}
# job.result: dosya adı/boyut/süre/çözünürlük/sha256/message_id → Stremio indeks kaydı
# Aynı delivery_id iki kez gelebilir → idempotent yazın.
```

- Başlıklar: `X-TGAI-Event`, `X-TGAI-Delivery`, `X-TGAI-Signature: sha256=<hex>`,
  `User-Agent: TG-AI-Panel-Webhook/0.1`. Gövde: `{event, delivery_id,
  created_at, job}`; `webhook.test` → `job:null`.
- Eşleşme: `enabled=true`, `account is null or account == job.account`,
  `event in events` (`job.done`/`job.failed`/`job.canceled`). Terminal her job
  (dry-run dahil) olay üretir.
- Teslimat: **en fazla 3 deneme** (1 sn ve 5 sn arayla), her deneme 5 sn
  timeout; `2xx` başarı; at-least-once; worker'ı bloklamaz; `test` tek deneme.
  `GET /v1/webhooks/{id}/deliveries` → `{items:[{id,event,job_id,status,
  attempts,last_status_code,last_error,created_at,delivered_at}], count}`.
- **Secret:** yalnız create'te düz metin; GET/PATCH/liste gizli
  (`secret_set:true`). **DELETE yok** → `PATCH {"enabled":false}`.
- **SSE (pull/akış):** `GET /v1/jobs/{job_id}/events?timeout_seconds=60`
  (`curl -N -H "X-API-Key: ..." -H 'Accept: text/event-stream' ...` veya
  `python -m clients.tgapi_client events JOB_ID`). `event: job` (public job JSON; her
  değişimde/~1 sn), terminalde son `event: job` + `event: end`
  (`{"job_id","status"}`), süre dolarsa `event: timeout`, ~10 sn'de bir
  `: ping`. Auth zorunlu; `EventSource` başlık gönderemez (anahtarı query'ye
  koymayın); job yoksa stream başlamadan 404 JSON zarfı.
- **Yapmayın:** webhook URL'sini bilmediğiniz dış adrese çevirmeyin; secret'ı
  loglamayın; imzayı doğrulamadan gövdeyi işlemeyin; `delivery_id` olmadan
  tekrar gelen olayı ikinci kez indekslemeyin; `test` ucunu alıcı yokken
  "başarısız" sayıp panik yapmayın (`delivered:false` normaldir; HTTP 200).

### 4) İndirme (`POST /v1/downloads`, `kind=download`)

```bash
# me'deki mevcut küçük dosya mesajını bul (ör. 444–479 aralığı; media.document dolu)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/messages?chat=me&limit=100" | python3 -m json.tool
# İndirme job'ı (chat+message_id) — salt okuma; /tmp'ye yazar:
curl -s -X POST "$B/v1/downloads" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"chat":"me","message_id":444,"dest_dir":"/tmp/tgapi_indirilenler"}'
# bekle → result: path, file_name, size, sha256, media_type, duration, width, height, verification.size_ok
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/jobs/JOB_ID/wait?timeout_seconds=180" | python3 -m json.tool
# link biçimiyle (t.me/c/<internal>/<msg> → chat=-100<internal>; topic'li biçim de kabul):
curl -s -X POST "$B/v1/downloads" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"message_link":"https://t.me/c/3930719892/256","dest_dir":"/tmp/tgapi_indirilenler"}'
```

- CLI: `python -m clients.tgapi_client download --chat me --message-id 444 --dest-dir /tmp/tgapi_indirilenler --wait`
  (insan çıktısı path/size/sha256/doğrulama; `--json` zarf); `--message-link URL`
  veya `--chat`+`--message-id` (ikisi birlikte → çıkış 2); `--wait-timeout 1800`.
  İzleme: `jobs --kind download`, `wait JOB_ID`, `cancel JOB_ID`, `retry JOB_ID`.
- MCP: `tg_download {"chat":"me","message_id":444,"dest_dir":"/tmp/tgapi_indirilenler","wait_seconds":120}`
  → `{job, timed_out}`; `isError:false`. Medya yoksa job `failed` + `NO_MEDIA`
  (`isError:false` + `job.status="failed"`); geçersiz link → `isError:true` +
  `LINK_INVALID`.
- Kurallar: `dest_dir` mutlak + izinli kök (`/tmp`, `~`); hedef dosya varsa
  otomatik sonek (`ad (1).ext`), mevcut dosya ezilmez; geçici `.part` hata/
  iptalde silinir; `message_link` yalnız `t.me/c/...` veya `t.me/<kullanıcıadı>/...`
  (http/https/şemasız, `www.` kabul) → aksi `400 LINK_INVALID`; kaynak
  yok/çift → 422; `dest_dir` mevcut dosya → `400 DEST_INVALID`, izin dışı →
  `403 PATH_NOT_ALLOWED`; güvenli olmayan `filename` → `422 VALIDATION_ERROR`;
  mesaj yoksa job `failed` + `MESSAGE_NOT_FOUND` (404 eşdeğeri).
- **Yapmayın:** indirme için Telegram'dan silme çağırmayın (indirme silmez;
  mesaj silme yalnız bilinçli `POST /v1/messages/delete` ve geri alınamaz);
  indirilen dosyayı hedef dışına taşıyıp mevcut dosyaları ezmeyin; büyük grup
  videosunu test için indiriyorsanız `/tmp`'de tutup işiniz bitince yerel olarak
  silin; gruplara mesaj göndermeyin.

### 4b) İletme / forward (`POST /v1/forward`, `kind=forward`)

İçerik indirilip yeniden yüklenmez; Telegram'ın kendi forward'ı hedefe
iletilir. Sonuç mesajı **senin hesabından** forward olarak görünür; Telegram'dan
silme yapılmaz. Testte hedef yalnızca `me`'dir; gruplara test iletmesi yapılmaz.

```bash
# me'deki mevcut bir mesajı me'ye forward et (chat+message_id)
curl -s -X POST "$B/v1/forward" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"chat":"me","message_id":480,"target":"me"}'
# → 202 job (kind=forward); bekle:
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/jobs/JOB_ID/wait?timeout_seconds=120" | python3 -m json.tool
# → result: {message_id, chat_id, topic, date, source:{chat,message_id,...},
#            hide_author, drop_media_captions, forwarded_from, verification:{author_hidden,caption_dropped}}
# message_link ile + orijinal göndereni gizle (drop_author):
curl -s -X POST "$B/v1/forward" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"message_link":"https://t.me/c/3930719892/256","target":"me","hide_author":true}'
# caption'ı at — hide_author=true ŞART (yoksa 422 VALIDATION_ERROR, details.field=drop_media_captions):
curl -s -X POST "$B/v1/forward" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"chat":"me","message_id":480,"target":"me","hide_author":true,"drop_media_captions":true}'
```

- Kaynak: **ya** `message_link` **ya** `chat`+`message_id` (ikisi birlikte →
  422; ikisi de yok / yalnız biri → 422). Link biçimleri indirmeyle aynı;
  geçersiz link → `400 LINK_INVALID`. `target` zorunlu; çözülemezse
  `400 TARGET_INVALID`. `topic` opsiyonel (`>=1`) hedef forum konusudur
  (`top_msg_id`). Bilinmeyen alan (`extra="forbid"`) → 422.
- `hide_author` → `drop_author`; `drop_media_captions` → `drop_media_captions`
  (yalnız `hide_author=true` ile). `forwarded_from`: sonuç mesajının
  `fwd_from` özeti (yoksa `null`). `verification.author_hidden`: `hide_author`
  ise orijinal gönderenin görünmemesi (`true`/`false`), değilse `null`;
  `verification.caption_dropped`: `drop_media_captions` ise caption/metnin boş
  olması, değilse `null`.
- Job: `kind="forward"`, `queued → running → done|failed|canceled` (tek RPC;
  `sending` yok). `idempotency_key` → `(account,"forward",key)` kapsamında
  replay 200 / farklı gövde 409 `IDEMPOTENCY_CONFLICT`. `/wait`, `/cancel`,
  `/retry`, `GET /v1/jobs?kind=forward`, SSE ve webhook çalışır.
- Hatalar: kaynak mesaj yok → job `failed` + `MESSAGE_NOT_FOUND` (404
  eşdeğeri); korunan içerik (`noforwards`, `ChatForwardsRestrictedError`) →
  job `failed` + `FORWARD_NOT_ALLOWED` (403, `retryable=false`, yeniden
  denemeyin); diğer RPC → job `failed` + `FORWARD_FAILED` (502,
  `retryable=true`); flood → `FLOOD_WAIT` (429, retryable).
- CLI: `python -m clients.tgapi_client forward --chat me --message-id 480 --target me --wait`
  (insan çıktısı: kaynak/hedef/gönderen/doğrulama; `--json` zarf);
  `--message-link URL` veya `--chat`+`--message-id` (ikisi birlikte / eksik →
  çıkış 2); `--hide-author`, `--drop-media-captions` (`--hide-author`'sız →
  çıkış 2); `--topic N`, `--idempotency-key K`, `--wait-timeout 600`. İzleme:
  `jobs --kind forward`, `wait JOB_ID`, `cancel JOB_ID`, `retry JOB_ID`.
  `--wait` sonucu `done` → çıkış 0; `failed`/`canceled`/zaman aşımı → çıkış 1.
- MCP: `tg_forward {"chat":"me","message_id":480,"target":"me","wait_seconds":120}`
  → `{job, timed_out}`; `isError:false`. `drop_media_captions=true` +
  `hide_author=true`; `drop_media_captions=true` yalnız başına →
  `isError:true` + `VALIDATION_ERROR` (HTTP'ye gitmez). Job `failed` olsa bile
  `isError:false` döner (`job.status`/`job.error` bakın).
- **Yapmayın:** `me` dışına test iletmesi yapmayın; `drop_media_captions`'ı
  `hide_author`'sız göndermeyin; `FORWARD_NOT_ALLOWED` sonrası aynı isteği
  tekrar tekrar denemeyin; `hide_author`'ın göndereni tamamen yok edeceğini
  sanmayın (mesaj senin hesabından forward olarak görünür); albüm/çoklu mesaj
  beklemeyin (`POST /v1/forward` tek mesaj, `POST /v1/forward/bulk` 1..50 öğe;
  albüm medya grubu forward'ı yok; çoklu dosya için `POST /v1/albums` — 4c).

### 4c) Albüm / çoklu dosya (`POST /v1/albums`, `kind=album`)

1..10 dosyayı **tek job** içinde gönderir. Telegram `messages.sendMultiMedia`
**farklı medya sınıflarını aynı grupta kabul etmez** (`400 MEDIA_INVALID`;
TDLib'de `Document` homojen gruptur, video ile karıştırılamaz). Backend öğeleri
`media_class` (`video` | `document`) başına **ardışık koşulara** böler ve her
koşuyu ayrı `sendMultiMedia` çağrısıyla gönderir (tek job, tek `sending` adımı,
öğe sırası ve öğe başına caption korunur):

- **Tüm öğeler aynı sınıf** (ör. 2 video veya 2 belge / `.srt`+`.srt`) → tek
  Telegram medya grubu → `grouped=true`, ortak `grouped_id`.
- **Karışık sınıf** (ör. video + `.srt`/`.vtt` altyazı) → ayrı ardışık
  koşular (video mesajı + belge mesajı) → `grouped=false`, `grouped_id=null`,
  `result.groups` iki tek-öğeli koşu; ikisi de **aynı job** içinde gönderilir
  (ikinci upload job'ı/kuyruk beklemesi yok).
- Video `as=document` + `.srt` tek grupta birleşir (`grouped=true`) ama video
  oynatımı/attribute'u kaybolur; **önerilmez**.
- Altyazının Telegram istemcisinde videoya otomatik bağlanması **doğrulanamadı**;
  bu API tek grup içinde garanti edemez ve ürün vaadi değildir. Bu akıştaki
  kazanç: tek job, tek hata/retry birimi, ikinci kuyruk beklemesinin olmaması,
  öğe sırası/caption korunmasıdır.

Öğeler sırayla yüklenir; **dry_run yoktur**; foto öğesi ayrı gönderim türü
değildir (doküman olarak gider). Testte hedef yalnızca `me`'dir; gruplara test
albümü yapılmaz.

```bash
# /tmp/bolum.mp4 + /tmp/bolum.srt dosyalarının var olduğunu doğrulayın.
# Video + altyazıyı TEK albüm job'ında gönder (1..10 öğe).
# Karışık sınıf (video + .srt) → ayrı ardışık mesajlar: grouped=false, grouped_id=null,
# result.groups iki tek-öğeli koşu (tek job; ikinci kuyruk beklemesi yok).
curl -s -X POST "$B/v1/albums" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"target":"me","items":[
        {"file_path":"/tmp/bolum.mp4","caption":"🎬 Bölüm 1","parse_mode":"md",
         "as":"video","supports_streaming":true,"thumbnail":"auto"},
        {"file_path":"/tmp/bolum.srt","caption":"","as":"auto","thumbnail":"none"}]}'
# → 202 job (kind=album); bekle:
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/jobs/JOB_ID/wait?timeout_seconds=180" | python3 -m json.tool
# → result: {chat_id, topic, date, count, message_ids, grouped, grouped_id,
#            reply_to, reply_to_message_id, silent,
#            groups:[{indexes, message_ids, grouped_id, grouped}],
#            items:[{index, message_id, file_name, size, sha256, media_type,
#                    subtitle, grouped_id, document, verification}],
#            verification:{count, all_size_ok, grouped},
#            upload_seconds, send_seconds, total_seconds, avg_mb_s, flood_waits, retries}
# Homojen örnek: tümü video veya tümü belge (ör. .srt + .srt) → tek grup,
# grouped=true, ortak grouped_id (groups tek koşu).
```

- Gövde (`extra="forbid"`; **`dry_run` alanı yok**): `items` zorunlu **1..10**
  öğe (boş `items` → 422 `VALIDATION_ERROR`; >10 öğe → 422 `VALIDATION_ERROR`);
  her öğede `file_path` zorunlu (mutlak, izinli kök; yoksa `400
  FILE_NOT_FOUND`, kök dışı `403 PATH_NOT_ALLOWED`, boyut `400 FILE_TOO_LARGE`)
  + opsiyonel `caption` (vars. `""`, <=1024), `parse_mode` (`html`/`md`/null),
  `as` (`auto`/`video`/`document`; vars. `auto`; **`.srt`/`.vtt`/`.ass`/`.ssa`
  `auto`'da dokümandır**; `as=video` ffprobe ister, başarısızsa
  `VIDEO_METADATA_FAILED`), `supports_streaming` (vars. `true`), `thumbnail`
  (`auto`/`none`/JPG yolu; vars. `auto`); `auto` yalnızca video için otomatik
  kapak üretir (`none`: kapak yok); açık JPG yolu öğe türünden bağımsız doğrulanır
  (olmayan yol → `400 FILE_NOT_FOUND`) ve Telethon medyasına eklenir (video
  olmayan öğede de yok sayılmaz).
  Üst düzey: `account?`; `target` **zorunlu** (`me` | sayısal ID |
  `@kullanıcıadı`; çözülemezse `400 TARGET_INVALID`, hesap yetkisiz `409
  ACCOUNT_NOT_AUTHORIZED`); `topic?` (int ≥ 1; forum konusu);
  `reply_to_message_id?` (int ≥ 1; job oluşturulur; worker'da hedef sohbette
  yoksa `ensure_message_exists` başarısız olur → job `failed` +
  `MESSAGE_NOT_FOUND` (404 eşdeğeri), mesaj gönderilmez); `silent` (vars. `false`); `part_size_kb` (128/256/512; vars.
  512); `concurrency` (1..32); `idempotency_key?` (1..128;
  `(account,"album",key)` kapsamı).
- Job: `kind="album"`, `queued → running → uploading → sending → done |
  failed | canceled` (upload ile aynı; dry-run yok). Öğeler sırayla yüklenir;
  tümü yüklendikten sonra tek `sending` adımı: `manager.send_album` öğeleri
  `media_class` (`video` | `document`) başına **ardışık koşulara** böler; her
  koşu tek `messages.sendMultiMedia` çağrısıdır (öğe başına önce
  `messages.uploadMedia` → `InputMediaDocument`; ham
  `InputMediaUploadedDocument` Telegram'da kabul edilmez). `reply_to_message_id`
  (verildiyse) yalnız **ilk** koşuya uygulanır; `topic` tüm koşularda forum
  konusuna gider; `silent` tüm koşulara uygulanır. `idempotency_key`: aynı
  istek → 200 replay (`X-Idempotent-Replay: true`); farklı gövde → 409
  `IDEMPOTENCY_CONFLICT`. `/wait`, `/cancel`, `/retry`,
  `GET /v1/jobs?kind=album`, SSE ve webhook çalışır.
- Sonuç: `chat_id`, `topic`, `date`, `count`, `message_ids`, `grouped`,
  `grouped_id`, `reply_to`, `reply_to_message_id`, `silent`, `groups[]`
  (`indexes`, `message_ids`, `grouped_id`, `grouped`), `items[]`
  (`index`, `message_id`, `file_name`, `size`, `sha256`, `media_type`
  (`video`|`document`), `subtitle` (`.srt/.vtt/.ass/.ssa` ise `true`),
  `grouped_id` (o mesajın), `document`, `verification.size_ok`/`remote_size`),
  `verification:{count, all_size_ok, grouped}`, ek üst düzey `upload_seconds`,
  `send_seconds`, `total_seconds`, `avg_mb_s`, `flood_waits`, `retries`.
  `message_ids` öğe sırasıyladır; `count == len(message_ids) == len(items)`.
  `grouped`: **tüm** `message_ids` (>=2) aynı ve dolu bir `grouped_id`'ye
  sahipse `true`; aksi halde `false` (tek öğe ya da karışık sınıf nedeniyle
  birden fazla koşu); `grouped_id` tüm mesajlar aynıysa o değer, aksi halde
  `null`; `verification.grouped` aynı değerdir. Karışık sınıfta `groups` iki
  tek-öğeli koşu raporlar (`grouped=false` — normaldir); homojen 2 öğede tek
  koşu ve ortak `grouped_id` olur. 1 öğeli albüm gruplanmaz (`grouped:false`).
- Hatalar: mevcut upload kodları; `sendMultiMedia` RPC → `UPLOAD_FAILED` (502,
  `retryable=true`); flood → `FLOOD_WAIT` (429, retryable); yanıt hedefi yok →
  job `failed` + `MESSAGE_NOT_FOUND` (404 eşdeğeri, `retryable=false`; mesaj
  gönderilmez); restart `SERVER_RESTARTED`. **Yeni hata kodu yoktur.**
- **Retry / iptal (çok koşullu albüm):** Çok koşullu albümde (ör. video + `.srt`)
  ilk koşu gönderildikten sonra sonraki koşu hata verirse job `failed` olur; ilk
  koşunun mesajları geri alınamaz. `POST /v1/jobs/{id}/retry` aynı isteği **yeni
  job** olarak çalıştırır: **tüm öğeler yeniden yüklenir ve ilk koşu dahil tüm
  koşular yeniden gönderilir → çift mesaj riski (dedupe yok).** `result.groups`
  yalnızca başarılı (`done`) job'da vardır; `failed`/`canceled` job'da `result`
  yoktur (`null`). Retry öncesi kısmi gönderimde hangi mesajların gittiğini
  `GET /v1/messages?chat=me` ile kontrol edin. `cancel_event` koşular arasında
  tetiklenirse önceki koşuların gönderilmiş mesajları da geri alınamaz
  (iptal mesaj silmez; mesaj silme yalnız bilinçli `POST /v1/messages/delete`).
- CLI: `python -m clients.tgapi_client album --file "/tmp/bolum.mp4::🎬 Bölüm 1" --file
  /tmp/bolum.srt --target me --wait` (`--file` tekrarlı; değer `yol` veya
  `yol::caption`, caption içinde `::` yok; `--topic`, `--reply-to`, `--silent`,
  `--part-size-kb`, `--concurrency`, `--account`, `--idempotency-key`, `--wait`,
  `--wait-timeout 1800`, `--json`). İnsan çıktısı: chat, count, message_ids,
  grouped_id, koşular (`groups`), öğe tablosu (dosya/message_id/boyut/tür/sha256),
  doğrulama ve hata
  özeti (`--json` zarf). `--wait` sonucu `done` → çıkış 0;
  `failed`/`canceled`/zaman aşımı → çıkış 1; `--file`/`--target` eksik, >10
  öğe, birden fazla `::` → çıkış 2 (HTTP isteği yok). İzleme:
  `jobs --kind album`, `wait JOB_ID`, `cancel JOB_ID`, `retry JOB_ID`.
- MCP: `tg_send_album {"target":"me","items":[{"file_path":"/tmp/bolum.mp4",
  "caption":"🎬 Bölüm 1","as":"video"},{"file_path":"/tmp/bolum.srt"}],
  "wait_seconds":180}` → `{job, timed_out}`; `isError:false`. İstemci
  doğrulaması: `items` yok/boş/>10, öğede `file_path` yok/boş, `target` yok/boş
  → `isError:true` + `VALIDATION_ERROR` (HTTP'ye gitmez). Job `failed` olsa
  bile `isError:false` döner (`job.status`/`job.error` bakın). Karışık sınıfta
  `grouped=false`, `grouped_id=null`, `result.groups` 2 tek-öğeli koşu
  beklenir; aynı sınıf (tümü video/belge) tek grupta birleşir (`grouped=true`).
- **Yapmayın:** `me` dışına test albümü göndermeyin; 10 öğeden fazlasını tek
  istekte göndermeyin (>10 → 422); albümde `dry_run` beklemeyin (yoktur; hız
  testi upload `dry_run=true`); video + `.srt`/`.vtt`'nin tek Telegram medya
  grubunda birleşmesini beklemeyin (Telegram karışık sınıfı kabul etmez; ayrı
  ardışık mesajlar olur, `grouped=false`, `result.groups` iki koşu — yine tek
  job); `.srt`/`.vtt` altyazının Telegram istemcisinde videoya otomatik
  bağlanmasını garanti sanmayın (doğrulanmadı, ürün vaadi değil); tek grup
  istiyorsanız tüm öğeler aynı sınıf olmalıdır (video `as=document` oynatımı
  kaybeder, önerilmez); foto öğesinin ayrı gönderim türü olmasını beklemeyin
  (doküman olur).

### 5) Medya doğrulaması (`duration` / `width` / `height` / `file_sha256`)

- `GET /v1/messages` → `items[].media.document.duration/width/height`
  (video: `DocumentAttributeVideo`; ses: süre; yoksa `null`); `GET /v1/search`
  aynı `message` şekli; upload sonucu `result.document` + `result.verification`
  aynı alanlar; `result.file_sha256` = `verification.local_sha256` (64 hex,
  yüklenecek yerel dosyanın SHA-256'sı; `upload_hashes` defterine yazılır);
  indirme sonucu `result.duration/width/height` + `sha256` + `verification.size_ok`.
- Örnek doğrulama: `GET /v1/messages?chat=-1003930719892&topic=180&limit=1` →
  msg 256: `duration=677.0`, `width=1600`, `height=900` (bu ortamda Telethon
  attribute'unun ham değeri; "E55 55:56 720p" tarzı doğrulamayı ffprobe'suz
  yapmak için `duration`/`width`/`height` alanlarını okuyun).
- Upload'da `verification.size_ok` (uzak boyut = yerel boyut), `topic_ok`,
  `reply_to_ok` (reply verildiyse), `duration`/`width`/`height` alanlarını
  kontrol edin; `file_sha256`'yı yerel `sha256sum` ile karşılaştırın.
- **Yapmayın:** `duration`/`width`/`height` `null` ise (ör. `as=document` veya
  non-video belge) bunu hata saymayın; değerler Telegram attribute'undan
  gelir, yeniden ffprobe çalıştırılmaz.

### 6) Yeni hata kodları (özet)

| Kod | HTTP / yer | `retryable` | Ne yapmalı |
|---|---|:---:|---|
| `DUPLICATE_UPLOAD` | 409 | false | `details.matches`/`scanned` incele; yeni kopya isteniyorsa `precheck` olmadan veya yeni `idempotency_key` ile gönder |
| `NO_MEDIA` | job failed (400 eşdeğeri) | false | Medyası olan mesaj seç (`media.document` dolu); metin mesajı indirilemez |
| `LINK_INVALID` | 400 | false | `t.me/c/<internal>/<msg>`, `t.me/c/<internal>/<topic>/<msg>`, `t.me/<kullanıcıadı>/<msg>`, `t.me/<kullanıcıadı>/<topic>/<msg>` biçimlerinden birini kullan |
| `DEST_INVALID` | 400 | false | `dest_dir` var olan bir dosya (dizin değil); `filename` güvenli tek ad değilse → `422 VALIDATION_ERROR`; kök dışı → `403 PATH_NOT_ALLOWED` |
| `DOWNLOAD_FAILED` | 502 | **true** | Geçici ağ/medya hatası; `retry` veya yeni `POST /v1/downloads` |
| `FORWARD_FAILED` | 502 | **true** | İletme sırasında RPC/bağlantı hatası; `retry` veya yeni `POST /v1/forward`; kaynak/hedef erişimini doğrula |
| `FORWARD_NOT_ALLOWED` | 403 (job failed) | false | Kaynak korumalı (`noforwards`); yeniden denemek işe yaramaz — `tg_download` + `tg_upload_file` ile ayrı gönder |
| `MESSAGE_NOT_FOUND` / `NOT_FOUND` | job failed (404 eşdeğeri) / 404 | false | Kaynak mesaj yok (indirmede job `failed` + `MESSAGE_NOT_FOUND`; yanıtta/albümde geçersiz `reply_to_message_id` → job `failed` + `MESSAGE_NOT_FOUND`, mesaj gitmez; doğrudan kayıt yokluğunda 404 zarfı); `chat`/`message_id`/linki `messages`/`search` ile doğrula |
| `VALIDATION_ERROR` | 422 | false | `q` boş/uzun, `topic` `chat`'siz, kaynak yok/çift, `drop_media_captions` `hide_author`'sız, geçersiz `hash`/`scan_limit`, albümde boş `items`/ >10 öğe/öğede `file_path` yok, bilinmeyen alan (`extra="forbid"`, örneğin albümde `dry_run`); `details`'e bak |
| `NOT_A_FORUM` | 400 | false | `chat` forum grubu değil (`me`, normal grup); `GET /v1/chats/{chat}` → `is_forum` |

Albüm (`POST /v1/albums`) **yeni hata kodu getirmez**; yukarıdaki mevcut kodlar
geçerlidir: `UPLOAD_FAILED` (502, retryable — `sendMultiMedia` RPC),
`FLOOD_WAIT`, `FILE_NOT_FOUND`, `PATH_NOT_ALLOWED`, `FILE_TOO_LARGE`,
`VIDEO_METADATA_FAILED`, `MESSAGE_NOT_FOUND` (job `failed`; yanıt hedefi yok,
mesaj gitmez), `TARGET_INVALID`,
`ACCOUNT_UNKNOWN`, `IDEMPOTENCY_CONFLICT`, `VALIDATION_ERROR`.

---

## 8c. Wave 1 akışları: hesap oturumu, mesaj eylemleri, sohbet yönetimi, toplu forward

Ayrıntılı sözleşme: [CONTRACT.md §20–§24](../CONTRACT.md). Tümü mevcut auth
(`X-API-Key`/Bearer) ve ortak zarf ile çalışır. **HTTP `DELETE` yoktur**;
mesaj silme `POST /v1/messages/delete` ile istemli ve geri alınamaz.

### 1) Hesap ekleme / kaldırma / durum

```bash
# Yeni hesap ekle (201): session verilmezse <data_dir>/sessions/<id> kullanılır
curl -s -X POST "$B/v1/accounts" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"id":"yedek","label":"Yedek hesap"}' | jq .
# Canlı durum (bilinmeyen hesapta da 200; 500 üretmez)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/accounts/yedek/status" | jq .
# Kaldır (default hesap 409 ACCOUNT_DEFAULT; delete_session yalnız yönetilen .session dosyasını siler)
curl -s -X POST "$B/v1/accounts/yedek/remove" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"delete_session":false}' | jq .
```

- `POST /v1/accounts` gövdesi: `id` (1..64, `^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$`),
  `label?`, `session?` (mutlak, yalnız `<data_dir>/sessions` altında; symlink/
  kök dışı `PATH_NOT_ALLOWED`), `api_id?`, `api_hash?` (**yanıtta dönmez**).
  Var olan id `409 ACCOUNT_EXISTS`; kaldırma temizliği sürerken aynı id ile
  yeniden ekleme `409 ACCOUNT_BUSY` (aynı hesabı temizlik sırasında tekrar
  kaldırma `404 ACCOUNT_UNKNOWN`). `accounts.json` kilitle + atomik yazılır.
- **Default hesap kaldırılamaz** (`409 ACCOUNT_DEFAULT`).
- `status` yanıtı: `{account,configured,default,session_exists,authorized,connected?,reason?,locked?,retry_after_s?}`.

### 2) Kod / 2FA login ve QR login

```bash
# 1) Kod gönder: yanıt yalnız {account}; phone_code_hash ve telefon DÖNMEZ
curl -s -X POST "$B/v1/accounts/yedek/login/send-code" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"phone":"+90555..."}' | jq .
# 2) Kodu doğrula (2FA gerekiyorsa password ekleyin)
curl -s -X POST "$B/v1/accounts/yedek/login/verify" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"code":"12345","password":"..."}' | jq .
# QR alternatifi: başlat → login_id ile durum sorgula
curl -s -X POST "$B/v1/accounts/yedek/login/qr/start" -H "X-API-Key: $TGAPI_API_KEY" | jq .
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/accounts/yedek/login/qr/qr_..." | jq .
# Logout: log_out + pending QR/kod temizliği + client/session kilidi kapanışı
curl -s -X POST "$B/v1/accounts/yedek/logout" -H "X-API-Key: $TGAPI_API_KEY" | jq .
```

- `send-code`: 30 sn cooldown (`429 RATE_LIMITED`, `details.retry_after_s`);
  başarısız deneme de cooldown başlatır; telefon yoksa 422.
- `verify`: pending TTL **600 sn**, en çok **5** deneme (+ üstel backoff 1..8 sn,
  erken deneme `429 RATE_LIMITED`), 2FA için `password` yoksa
  `400 PASSWORD_REQUIRED`; başarı `{account,authorized:true,user}` (telefon/
  şifre/hash dönmez). Telegram flood/slow-mode beklemeden `429 FLOOD_WAIT`.
- QR: pending TTL **300 sn**, global en çok **16** pending; aynı hesabın yeni
  `qr/start`'ı önceki pending'i iptal eder; durum `pending|authorized|expired|error`;
  `url` yalnız pending, `user` yalnız authorized; bilinmeyen `login_id`
  `404 NOT_FOUND`; 2FA gerektiren QR `error`.
- `logout`: `log_out()` + bekleyen QR/kod/cooldown temizliği + session kilidi
  bırakma; `AuthKeyUnregistered` idempotent başarı → `{account,logged_out:true}`.
- Kilitler: aynı `data_dir` için ikinci süreç `SERVER_ALREADY_RUNNING`; aynı
  session başka süreçte `SESSION_LOCKED`; hesap yaşam döngüsü hesap bazlı
  `asyncio.Lock` ile serileştirilir.

### 3) Mesaj eylemleri (senkron 200)

```bash
# Düzenle (aynı metin idempotent başarı; parse_mode html|md|null)
curl -s -X POST "$B/v1/messages/edit" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"target":"me","message_id":483,"text":"Güncellenmiş metin"}' | jq .
# Reaction ekle (RGI emoji) veya temizle (emoji:null / "")
curl -s -X POST "$B/v1/messages/react" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"target":"me","message_id":483,"emoji":"👍"}' | jq .
curl -s -X POST "$B/v1/messages/react" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"target":"me","message_id":483,"emoji":null}' | jq .
# Sil: DİKKAT — geri alınamaz; yalnız kendi test mesajınızda ve açık istekle
curl -s -X POST "$B/v1/messages/delete" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"target":"me","message_id":483,"revoke":true}' | jq .
```

- `edit`: `text` 1..4096; aynı metin (`MessageNotModifiedError`) başarı;
  geçersiz HTML/Markdown 422; yazar değilseniz 403 `FORBIDDEN`; yazma izni yok
  403 `CHAT_WRITE_FORBIDDEN`; yanıt `{account,chat,message_id,edited:true}`.
- `delete`: `revoke` varsayılan `true` (tüm katılımcılardan), `false` yalnız
  kendi tarafından; kanal/süper grupta Telethon `revoke` semantiği; **geri
  alınamaz**; yanıt `{account,chat,message_id,deleted:true,revoke}`.
- `react`: emoji RGI doğrulaması (tek emoji, keycap, bayrak veya UTS #51 RGI
  fully-qualified ZWJ; en çok 16 kod noktası; boşluk/kontrol yok); geçersizse
  RPC'siz 422 `VALIDATION_ERROR` (`details.field="emoji"`); `emoji:null`/boş
  reaction'ı temizler (`reacted:false`); yanıt `{account,chat,message_id,reacted,emoji}`.
- `message_id` 1..2147483647 dışı tüm eylemlerde RPC'siz 404
  `MESSAGE_NOT_FOUND`; HTTP `DELETE` metodu yoktur.

### 4) Sohbet yönetimi

```bash
# Davet linkiyle / @kullanıcıadı ile katıl
curl -s -X POST "$B/v1/chats/join" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"chat":"https://t.me/+InviteHash"}' | jq .
# Katılımcılar (limit 1..200 vars. 50; search başlık/kullanıcıadı)
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "$B/v1/chats/-1003930719892/participants?limit=50&search=ali" | jq .
# Davet linki / pin / ayrıl / forum konu oluştur-güncelle
curl -s -X POST "$B/v1/chats/-1003930719892/invite" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"expire_seconds":86400,"usage_limit":10}' | jq .
curl -s -X POST "$B/v1/chats/-1003930719892/pin" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"message_id":180,"unpin":false}' | jq .
curl -s -X POST "$B/v1/chats/-1003930719892/topics" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"title":"Duyurular"}' | jq .
curl -s -X PATCH "$B/v1/chats/-1003930719892/topics/180" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"closed":true}' | jq .
```

- `join`: davet linki (`t.me/+hash`, `telegram.me/joinchat/hash`,
  `tg://join?invite=hash`, `+hash`) → `ImportChatInvite` (zaten üyeyse
  `joined:true, chat:null`); diğer hedefler yalnız kanal/süper grup →
  `JoinChannel`; legacy `Chat`/kullanıcı → `400 TARGET_INVALID`; geçersiz/
  süresi dolmuş davet `400 TARGET_INVALID`.
- `leave`: legacy `Chat` → `DeleteChatUser(InputUserSelf)`; `Channel` →
  `LeaveChannel`; yanıt `{left:true,chat}`.
- `participants`: `limit` 1..200 (vars. 50; aralık dışı → 422 `VALIDATION_ERROR`), `search?`;
  kanal/süper grup `GetParticipantsRequest` + `ChannelParticipantsSearch`;
  legacy grup `GetFullChat` + yerel `casefold` filtre/dilim; yanıt
  `{participants:[{id,username,first_name,last_name,bot,admin}],count,total}`.
- `invite`: `expire_seconds?` 1..31536000, `usage_limit?` 1..1000000,
  `request_needed?` false; yanıt `{invite_link,expire_date?,usage_limit?,request_needed}`
  (varsayılan süresiz).
- `topics` POST: `title` 1..128 (trim sonrası boş olamaz), `icon_color?`
  0..16777215, `icon_emoji_id?` >=1; forum değilse `400 NOT_A_FORUM`; yanıt
  `TopicAdminItem` (`TopicItem` + `icon_emoji_id`). PATCH: `title?`/`closed?`
  en az biri zorunlu (yoksa 422), `topic_id>=1`, bulunamazsa 404
  `TOPIC_NOT_FOUND`.
- `pin`: `message_id` 1..2147483647 dışı 404 `MESSAGE_NOT_FOUND`;
  `UpdatePinnedMessageRequest(silent=True, unpin=…)`; yanıt `{chat,message_id,pinned}`.
- **`me`/`self` hedefi admin uçlarında desteklenmez → `400 TARGET_INVALID`**
  (RPC'siz); kullanıcı hedefi join/leave/participants için de `400 TARGET_INVALID`.
  Hata eşlemesi: yazma izni yok 403 `CHAT_WRITE_FORBIDDEN`; admin/izin 403
  `FORBIDDEN`; peer yok 404 `CHAT_NOT_FOUND`.

### 5) Toplu forward (`POST /v1/forward/bulk`)

```bash
curl -s -X POST "$B/v1/forward/bulk" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"target":"me","messages":[
        {"message_link":"https://t.me/c/3930719892/256","idempotency_key":"batch-1"},
        {"chat":"me","message_id":480,"hide_author":true,"drop_media_captions":true,"topic":5}
      ]}' | jq .
```

- `messages` **1..50** öğe; her öğe `message_link?` VEYA `chat?` + `message_id?`
  (tekil forward kaynak kuralları), öğe `idempotency_key?` (1..128) ve öğe
  override'ları `hide_author?`, `drop_media_captions?`, `topic?` (yoksa batch
  değeri). Etkin `drop_media_captions=true` için etkin `hide_author=true` şart
  (yoksa 422).
- **Atomik preflight:** hesap, hedef normalize, tüm kaynaklar, mevcut DB
  replay/çatışmaları ve batch içi aynı key farklı istek (`409 IDEMPOTENCY_CONFLICT`)
  job oluşturulmadan denetlenir; hata → hiç job oluşmaz.
- Tümü replay ise hedef çözülmez, **200** + `X-Idempotent-Replay: true`; aksi
  hedef bir kez çözülür (geçersiz `400 TARGET_INVALID`) ve job'lar tek
  transaction'da yazılır → **202** `data:{jobs:[Job...],count}` (her job
  `kind="forward"`, tekil forward ile aynı request özeti/hash'i).
- Testte hedef yalnız `me`; gruplara test iletmesi yapılmaz.

---

## 9. MCP araçları (stdio; 46 araç)

`clients.tgapi_mcp` bir MCP istemcisi tarafından alt süreç olarak başlatılır
(`python3 -m clients.tgapi_mcp`); stdout'a yalnızca JSON-RPC yazar. Kurulum örnekleri
README'de "MCP kurulumu" bölümündedir.

| Araç | Zorunlu | Opsiyonel | Dönen `data` |
|---|---|---|---|
| `tg_health` | — | — | health verisi |
| `tg_list_accounts` | — | `account` | hesap listesi veya profil |
| `tg_upload_file` | `file_path` | `target`, `topic`, `caption`, `account`, `as`, `concurrency`, `part_size_kb`, `thumbnail`, `parse_mode`, `supports_streaming`, `dry_run`, `idempotency_key`, `precheck`, `reply_to_message_id`, `wait_seconds` | job; `wait_seconds>0` ise `{job, timed_out}`; `precheck=true` + eşleşme → `isError:true` + `DUPLICATE_UPLOAD` + `details.matches` |
| `tg_send_message` | `target`, `text` | `topic`, `account`, `parse_mode`, `silent`, `idempotency_key`, `reply_to_message_id`, `wait_seconds` | job; `wait_seconds>0` ise `{job, timed_out}`; `result.reply_to` / `reply_to_message_id` |
| `tg_get_job` | `job_id` | — | job |
| `tg_wait_job` | `job_id` | `timeout_seconds` (vars. 60; 0 = anında durum) | `{job, timed_out}` |
| `tg_list_chats` | — | `account`, `limit`, `query` | `{items, count}` |
| `tg_list_topics` | `chat` | `account`, `limit` (1..100; vars. 50), `q` | `{chat, items:[TopicItem], count}`; forum değilse `NOT_A_FORUM` |
| `tg_get_messages` | `chat` | `account`, `limit`, `offset_id`, `topic` (forum konu ID'si) | `{items, count}`; `topic` verilirse yalnız o konu; `media.document.duration/width/height` |
| `tg_search` | `q` (1..200) | `chat`, `topic`, `limit` (1..100), `offset_id`, `account` | `{query, scope:{global,chat,topic}, items:[{chat,message}], count}` (salt okunur; `NOT_A_FORUM`/`VALIDATION_ERROR`) |
| `tg_precheck_upload` | `file_path`, `target` | `topic`, `caption`, `hash`, `scan_limit` (1..200), `account` | `{exists, matches:[{source,message_id,job_id,date,caption,reasons,document}], scanned, target, topic, file:{path,name,size,sha256}, query}` (salt okunur; job oluşturmaz) |
| `tg_download` | `dest_dir` (`message_link` VEYA `chat`+`message_id`) | `message_link`, `chat`, `message_id`, `filename`, `account`, `idempotency_key`, `wait_seconds` | job (`kind=download`); `wait_seconds>0` ise `{job, timed_out}`; `result:{source,path,file_name,size,sha256,media_type,duration,width,height,dest_dir,verification}`; medya yoksa `isError:false` + job `failed` + `NO_MEDIA` |
| `tg_forward` | `target` (`message_link` VEYA `chat`+`message_id`) | `message_link`, `chat`, `message_id`, `topic`, `hide_author`, `drop_media_captions`, `account`, `idempotency_key`, `wait_seconds` | job (`kind=forward`); `wait_seconds>0` ise `{job, timed_out}`; `result:{message_id,chat_id,topic,date,source,hide_author,drop_media_captions,forwarded_from,verification}`; kısıtlı içerikte `isError:false` + job `failed` + `FORWARD_NOT_ALLOWED` |
| `tg_send_album` | `items` (1..10 öğe; her öğede `file_path`), `target` | `items[].caption`, `items[].parse_mode`, `items[].as`, `items[].supports_streaming`, `items[].thumbnail`, `topic`, `reply_to_message_id`, `silent`, `part_size_kb`, `concurrency`, `account`, `idempotency_key`, `wait_seconds` | job (`kind=album`); `wait_seconds>0` ise `{job, timed_out}`; `result:{chat_id,topic,date,count,message_ids,grouped,grouped_id,reply_to,reply_to_message_id,silent,groups:[{indexes,message_ids,grouped_id,grouped}],items:[{index,message_id,file_name,size,sha256,media_type,subtitle,grouped_id,document,verification}],verification:{count,all_size_ok,grouped},...}`; aynı sınıf tek grup, karışık sınıf (video + `.srt`) ayrı ardışık mesajlar (`grouped=false`, `groups` 2 tek-öğeli koşu, yine tek job); job `failed` olsa bile `isError:false` |

**Yeni 32 MCP aracı (mevcut 14 ile toplam 46):**
- **Hesap (9):** `tg_get_account`, `tg_add_account`, `tg_remove_account`,
  `tg_account_status`, `tg_login_send_code`, `tg_login_verify`,
  `tg_login_qr_start`, `tg_login_qr_status`, `tg_logout`
- **Mesaj (3):** `tg_edit_message`, `tg_delete_message`, `tg_react_message`
- **Forward (1):** `tg_bulk_forward`
- **Chat admin (9):** `tg_get_chat`, `tg_join_chat`, `tg_leave_chat`,
  `tg_list_participants`, `tg_create_invite`, `tg_create_topic`,
  `tg_get_topic`, `tg_update_topic`, `tg_pin_message`
- **Job (4):** `tg_list_jobs`, `tg_cancel_job`, `tg_retry_job`,
  `tg_job_events`
- **Webhook (6):** `tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`,
  `tg_update_webhook`, `tg_test_webhook`, `tg_list_webhook_deliveries`

`tg_delete_message` mesajı siler (HTTP `DELETE` yoktur; geri alınamaz, `revoke`
semantiği); `tg_job_events` SSE akışını tüketir; webhook araçları REST
karşılıklarını sarar.

**Yanıt biçimi:** `{"content": [{"type": "text", "text": "<JSON>"}], "isError": false}`.
`text` içindeki JSON başarıda `{"ok": true, "data": <sonuç>, "request_id": ...}`,
hatada `{"ok": false, "error": {...}, "request_id": ..., "hint": "..."}` olur.

**`isError` yorumu:** `isError: true` yalnızca API/istek/doğrulama/ağ hatasını
gösterir (ör. 401, `FILE_NOT_FOUND`, `PATH_NOT_ALLOWED`, `target` eksik).
Job'ın kendisi `failed`/`canceled` olduysa çağrı `isError: false` döner; job
verisindeki `status` ve `error` alanlarını kontrol edin. `timed_out: true` da
hata değildir; `tg_wait_job` ile tekrar bekleyin.

`wait_seconds` kullanımı: gerçek gönderimde `tg_upload_file(..., wait_seconds=180)`
çağrısı işi terminal olana kadar bekler ve `{job, timed_out}` döndürür; böylece
ayrı bir `tg_wait_job` çağrısına gerek kalmaz. Küçük dosyalarda 60–120 sn,
büyük dosyalarda 300–600 sn makul bir bütçedir; süre dolarsa `timed_out: true`
ile job'ın son durumu döner.

**Örnek `tools/call` (JSON-RPC):**

```json
{"jsonrpc":"2.0","id":7,"method":"tools/call",
 "params":{"name":"tg_upload_file",
           "arguments":{"file_path":"/tmp/kucuk.txt","target":"me",
                        "caption":"TGAPI MCP test","dry_run":false,
                        "idempotency_key":"mcp-ornek-001","wait_seconds":120}}}
```

**Hata örneği (hedef yok, dry_run=false):** `isError: true`, `text` içinde
`{"ok": false, "error": {"code": "VALIDATION_ERROR", "message": "target zorunlu
(dry_run=false iken)...", ...}, "hint": ...}`.

**Topic araçları:** `tg_list_topics` salt okunur konu listesidir (`chat`
zorunlu; `q` başlık araması, `limit` 1..100). `chat=me` gibi forum olmayan
sohbette `isError: true` + `NOT_A_FORUM` döner. `tg_get_messages`'a `topic`
verilirse yalnız o konunun mesajları döner; sohbet forum değilse yine
`isError: true` + `NOT_A_FORUM`. Gönderim araçlarındaki (`tg_send_message`,
`tg_upload_file`) `topic` gerçek gönderim içindir; testte gruplara
göndermeyin, hedef `me` olsun. Ayrıntı: §8.

**Önceki batch yeni araçları (14; güncel toplam 46):** `tg_search` (salt okunur arama; `q` zorunlu,
`chat` yoksa global, `chat`+`topic` forum konusu), `tg_precheck_upload` (salt
okunur mükerrer kontrol; `file_path` + `target` zorunlu; job oluşturmaz),
`tg_download` (`dest_dir` zorunlu; `message_link` veya `chat`+`message_id`;
`wait_seconds>0` → `/wait` gibi `{job, timed_out}`; job `failed` olsa bile
`isError:false`), `tg_forward` (Telegram forward; `target` zorunlu;
`message_link` veya `chat`+`message_id`; `hide_author` orijinal göndereni
gizler; `drop_media_captions` `hide_author=true` ister — yoksa istemci
doğrulaması `isError:true` + `VALIDATION_ERROR` döner; `wait_seconds>0` →
`{job, timed_out}`; job `failed` olsa bile `isError:false`), `tg_send_album`
(1..10 dosyayı TEK job'da gönderir; `items` zorunlu dizi 1..10, her öğede
`file_path` zorunlu + `caption`/`parse_mode`/`as`/`supports_streaming`/
`thumbnail`, `target` zorunlu; Telegram farklı medya sınıflarını aynı grupta
kabul etmez: aynı sınıf öğeler (tümü video/belge; ör. 2 `.srt`) tek Telegram
medya grubunda birleşir (`grouped=true`), karışık sınıf (video + `.srt`/`.vtt`
altyazı) ayrı ardışık mesajlarda gider (`grouped=false`, `grouped_id=null`,
`result.groups`) — yine tek job/tek hata-retry birimi, ikinci kuyruk yok;
video `as=document` + `.srt` aynı grupta birleşir ama oynatım/attribute
kaybolur (önerilmez); `dry_run` yok; öğeler sırayla yüklenir;
`.srt`/`.vtt`/`.ass`/`.ssa` auto'da doküman; altyazının istemcide videoya
otomatik bağlanması doğrulanmadı (ürün vaadi değil); istemci doğrulaması: `items`
yok/boş/>10, öğede `file_path` yok/boş, `target` yok/boş → `isError:true` +
`VALIDATION_ERROR`; `wait_seconds>0` → `{job, timed_out}`; job `failed` olsa
bile `isError:false`).
`tg_upload_file(precheck=true)` eşleşmede `isError:true` +
`DUPLICATE_UPLOAD` + `details.matches` + `hint` döner; `tg_send_message` ve
`tg_upload_file` `reply_to_message_id` alır. Webhook MCP araçları
(`tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`, `tg_update_webhook`,
`tg_test_webhook`, `tg_list_webhook_deliveries`) ve SSE için `tg_job_events`
mevcuttur; CLI alternatifi `python -m clients.tgapi_client webhook/events` /
`curl -N` kullanılır. Ayrıntı: §8b.

---

## 10. Örnek AI prompt'ları ve beklenen araç çağrıları

Sistem talimatı olarak kullanabileceğiniz kısa metin:

> Sen TG AI Panel (yerel Telegram hesabı) araçlarını kullanan bir ajansın.
> Önce `tg_health` ile sunucuyu doğrula. Testlerde yalnızca `test` hesabı ve
> `me` (Kaydedilenler) hedefi kullan; başka sohbete mesaj gönderme. HTTP
> `DELETE` yok; mesaj silme yalnız açık kullanıcı isteğiyle
> `POST /v1/messages/delete` (geri alınamaz); kendi başına silme yapma. Büyük
> dosyalarda önce `tg_upload_file(dry_run=true)`
> ile hızı ölç, sonra `target="me"` ve `idempotency_key` ile gerçek yüklemeyi
> başlat ve `wait_seconds` ile bekle. Sonuçta `status`, `message_id`,
> `verification.size_ok` ve `error` alanlarını kontrol et. Hata `retryable=true`
> ise backoff ile tekrar dene; `retryable=false` ise isteği düzelt veya
> kullanıcıya bildir. `PATH_NOT_ALLOWED`/`FILE_NOT_FOUND`/`FILE_TOO_LARGE`
> durumlarında dosyayı zorlamayıp açıkça raporla. Forum gruplarında konuları
> `tg_list_topics` ile listele, seçtiğin konunun mesajlarını
> `tg_get_messages(topic=ID)` ile oku; `topic` uçları salt okunurdur ve
> gruplara test mesajı gönderilmez. Birden fazla dosyayı (ör. video + `.srt`
> altyazı) TEK albüm job'ında göndermek için `tg_send_album` kullan (`items`
> 1..10 öğe; `dry_run` yok; öğeler sırayla yüklenir). Telegram farklı medya
> sınıflarını aynı grupta kabul etmez: aynı sınıf öğeler tek grupta birleşir,
> karışık sınıf (video + `.srt`) ayrı ardışık mesajlarda gider (yine tek job;
> `grouped=false`, `result.groups`); altyazının istemcide videoya otomatik
> bağlanmasını vaat etme.

| Kullanıcı isteği | Araç çağrısı | Not |
|---|---|---|
| "API ayakta mı, hız durumu ne?" | `tg_health` | `data.status == "ok"`, `aes_backend == "cryptg"` |
| "Hesaplarım neler?" | `tg_list_accounts` (gerekirse `{"account":"test"}`) | `a` hesabını testte kullanma |
| "Şu dosyayı Kaydedilenler'e yükle: /tmp/bolum.mkv" | `tg_upload_file {"file_path":"/tmp/bolum.mkv","dry_run":true,"wait_seconds":180}` → `avg_mb_s` kontrol → `tg_upload_file {"file_path":..., "target":"me", "caption":"...", "idempotency_key":"...", "wait_seconds":600}` → gerekirse `tg_get_job` | Büyük dosyada önce dry_run; `size > max_file_bytes` ise gönderme |
| "Kaydedilenler'e 'test tamam' yaz" | `tg_send_message {"target":"me","text":"test tamam","idempotency_key":"...","wait_seconds":60}` | `result.message_id` döner |
| "Kaydedilenler'deki son mesajları göster" | `tg_get_messages {"chat":"me","limit":5}` | Salt okunur |
| "Şu iş ne durumda: job_...?" | `tg_get_job {"job_id":"job_..."}` | `status`/`progress`/`error` |
| "Şu iş bitene kadar bekle" | `tg_wait_job {"job_id":"job_...","timeout_seconds":120}` | `timed_out:true` ise tekrar çağır |
| "Hangi sohbetler var?" | `tg_list_chats {"limit":10}` | Hedef doğrulamak için; testte hedef `me` |
| "Regular Show'un forum konularını göster" | `tg_list_topics {"chat":"-1003930719892","limit":10}` | Salt okunur; `items[].id` konu ID'si (General id=1 sonda olabilir; `count` toplam) |
| "Sezon 06 konusundaki mesajları göster" | `tg_get_messages {"chat":"-1003930719892","topic":154,"limit":5}` | Salt okunur; mesajların `reply_to` alanı 154'e işaret eder |
| "Forum grubunda konuya mesaj at" | `tg_send_message {"target":"<forum-grubu>","text":"...","topic":180,"idempotency_key":"...","wait_seconds":60}` | **Gerçek gönderim**; yalnızca kullanıcı açıkça isterse ve hedef forum grubuysa. Testte gruplara gönderme; `topic` uçları salt okunur |
| "Hızı ölç: /tmp/test.bin" | `tg_upload_file {"file_path":"/tmp/test.bin","dry_run":true,"concurrency":8,"wait_seconds":180}` | Mesaj gönderilmez |
| "Başarısız yüklemeyi tekrar dene" | `tg_get_job` → `status in (failed,canceled)` ve `error.retryable` ise `tg_upload_file` aynı istekle **aynı `idempotency_key`** veya `retry` ucu (`POST /v1/jobs/{id}/retry`) | Yeni anahtar üretme; aynı işi tekrar dene |
| "Regular Show'da Eileen bölümünü bul" | `tg_search {"q":"Eileen","chat":"-1003930719892","topic":180,"limit":5}` | Salt okunur; `message.id` (256) ve `message.text` döner; `scope` chat/topic |
| "Tüm sohbetlerde 'Sezon' geçen mesajları ara" | `tg_search {"q":"Sezon","limit":10}` | Global arama (`scope.global=true`); `chat` verilmez |
| "Bu bölüm zaten grupta var mı?" | `tg_precheck_upload {"file_path":"/tmp/bolum.mp4","target":"-1003930719892","topic":180,"caption":"…"}` | Salt okunur; `exists=true` + `matches[].reasons` (caption/size/name/hash); job oluşmaz |
| "Aynı bölümü tekrar yükleme; varsa uyar" | `tg_upload_file {"file_path":"…","target":"…","topic":180,"caption":"…","precheck":true,"wait_seconds":600}` | Eşleşmede `isError:true` + `DUPLICATE_UPLOAD` + `details.matches`; job oluşmaz; kullanıcıya matches özeti göster |
| "Bulduğum 256 numaralı mesaja yanıt yaz" | `tg_send_message {"target":"me","text":"…","reply_to_message_id":256,"wait_seconds":60}` | Canlı testte hedef `me`; `result.reply_to.reply_to_message_id == 256` |
| "Şu bölümü /tmp'ye indir" | `tg_download {"chat":"me","message_id":444,"dest_dir":"/tmp/tgapi_indirilenler","wait_seconds":120}` | `isError:false`; `result.path/size/sha256/verification.size_ok`; medya yoksa job `failed` + `NO_MEDIA`; Telegram'dan silme yok |
| "İndirme linkiyle kaydet: https://t.me/c/3930719892/256" | `tg_download {"message_link":"https://t.me/c/3930719892/256","dest_dir":"/tmp/tgapi_indirilenler","wait_seconds":300}` | Geçersiz link → `isError:true` + `LINK_INVALID`; büyük dosya için `wait_seconds` 300–600 |
| "Şu mesajı Kaydedilenler'e forward et (gönderen görünmesin)" | `tg_forward {"chat":"me","message_id":480,"target":"me","hide_author":true,"wait_seconds":120}` | `isError:false`; `result.forwarded_from` + `verification.author_hidden`; mesaj senin hesabından forward görünür; kısıtlı içerikte job `failed` + `FORWARD_NOT_ALLOWED` |
| "Bu videoyu caption'ı olmadan ilet" | `tg_forward {"chat":"me","message_id":480,"target":"me","hide_author":true,"drop_media_captions":true,"wait_seconds":120}` | `drop_media_captions` `hide_author=true` ister; yoksa `isError:true` + `VALIDATION_ERROR`; `verification.caption_dropped` bakın |
| "Bu videoyu altyazısıyla birlikte Kaydedilenler'e gönder: /tmp/bolum.mp4 + /tmp/bolum.srt" | `tg_send_album {"target":"me","items":[{"file_path":"/tmp/bolum.mp4","caption":"🎬 Bölüm 1","as":"video"},{"file_path":"/tmp/bolum.srt"}],"wait_seconds":180}` | `isError:false`; video + `.srt` aynı job'da (`kind=album`); karışık sınıf → ayrı ardışık mesajlar: `grouped=false`, `grouped_id=null`, `result.groups` 2 tek-öğeli koşu (ikinci kuyruk yok); `result.count`, `message_ids`, `items[].media_type`/`subtitle`/`grouped_id`, öğe başına `verification.size_ok`; `.srt` auto'da doküman; `dry_run` yok; `items` yok/boş/>10 → `isError:true` + `VALIDATION_ERROR` |
| "Bölüm yüklenince Stremio indeksime ekle" | Webhook: `tg_create_webhook {"url":"http://127.0.0.1:8765/hook","events":["job.done"],"secret":"…"}` (REST: `POST /v1/webhooks`); alıcı `X-TGAI-Signature` doğrular (ham gövde + HMAC-SHA256); `job.done` + `kind=upload` → `result` alanlarını indeksle | Webhook MCP araçları var (`tg_list_webhooks`/`tg_create_webhook`/`tg_get_webhook`/`tg_update_webhook`/`tg_test_webhook`/`tg_list_webhook_deliveries`); at-least-once → `delivery_id` ile idempotent; 3 deneme (1 sn/5 sn); secret yalnız create'te |
| "Yükleme bitince bana haber ver / akışı izle" | Webhook (`job.done`/`job.failed`; MCP `tg_create_webhook`) veya MCP `tg_job_events {"job_id":"..."}` / `python -m clients.tgapi_client events JOB_ID` / `curl -N .../events` | SSE auth başlığı ister; `EventSource` başlık gönderemez; `event: end` `status=done` → başarı |
| "Bu videonun süresi/çözünürlüğü ne? (ffprobe'suz)" | `tg_get_messages {"chat":"-1003930719892","topic":180,"limit":1}` → `media.document.duration/width/height` | 256: `duration=677.0`, `width=1600`, `height=900`; `null` ise belge/video attribute'u yok |

---

## 11. Sık sorunlar ve hızlı çözümler

| Belirti | Neden / çözüm |
|---|---|
| `CONNECTION_ERROR` | Sunucu kapalı. `bash run.sh`; `curl -s http://127.0.0.1:8099/v1/health`. |
| `UNAUTHORIZED` (401) | `TGAPI_API_KEY` yok/yanlış; `.env`'den okuyun; `X-API-Key` veya `Authorization: Bearer` başlığını kontrol edin. |
| `PATH_NOT_ALLOWED` | Dosya izinli kök dışında (`TGAPI_ALLOWED_ROOTS`: örn. `~`, `/tmp`). Dosyayı `/tmp` altına kopyalayın veya kullanıcıdan izinli yol isteyin. |
| `FILE_TOO_LARGE` | 2 GiB (non-premium) / 4 GiB (premium) veya 4000/8000 parça sınırı. Dosyayı bölün; `GET /v1/accounts/test` ile `max_file_bytes`'ı okuyun. |
| `FLOOD_WAIT` (429, retryable) | Telegram yavaşlatma; bir süre bekleyin. `TGAPI_MAX_FLOOD_WAIT_S` (vars. 120 sn) altındaki flood'lar sunucu tarafından otomatik beklenir. |
| `VIDEO_METADATA_FAILED` | `as=video` + `ffprobe` başarısız. `as=auto` veya `as=document` kullanın. |
| Job `queued`'da bekliyor | Aynı hesapta başka iş çalışıyor olabilir (hesap başına 1 eşzamanlı iş). Önceki işin bitmesini bekleyin veya `cancel` edin. |
| `IDEMPOTENCY_CONFLICT` (409) | Aynı anahtar farklı gövdeyle kullanılmış. Yeni anahtar üretin. |
| `timed_out: true` | Hata değil; süre doldu. `tg_get_job` + `tg_wait_job` ile devam edin. |
| `NOT_A_FORUM` (400) | Topic ucu forum grubu olmayan sohbete (`me`, normal grup/kanal) uygulandı. `GET /v1/chats/{chat}` → `is_forum: true` olan bir forum grubu seçin; `tg_list_topics`/`messages?topic=` yalnız forumda çalışır. |
| `TOPIC_NOT_FOUND` (404) | Konu ID'si yok. `GET /v1/chats/{chat}/topics` (veya `tg_list_topics`) listesindeki `id` ile karşılaştırın; `999999` örneği 404 döner. |
| MCP yanıt vermiyor | `python3 -m clients.tgapi_mcp`'yi elle test edin; stdout'a log karışmamalı (loglar stderr). `.env`/`TGAPI_API_KEY` erişilebilir mi? `python examples/mcp/mcp_test.py` (68 kontrol; 46 araç). |
| `DUPLICATE_UPLOAD` (409) | `precheck:true` eşleşme buldu; job oluşmadı. `details.matches`/`scanned` inceleyin; kullanıcıya gösterin. Gerçekten yeni kopya isteniyorsa `precheck` olmadan veya yeni `idempotency_key` ile gönderin. |
| `NO_MEDIA` (job failed) | Mesajda medya/belge yok; `media.document` dolu bir mesaj seçin (`GET /v1/messages`). MCP'de `isError:false` + `job.status:"failed"` beklenir. |
| `LINK_INVALID` / `DEST_INVALID` | Link `t.me/c/...` veya `t.me/<kullanıcıadı>/...` biçiminde değil; ya da `dest_dir` dosya/izi dışı veya `filename` güvenli tek ad değil. `/tmp` altında mutlak dizin kullanın. |
| `DOWNLOAD_FAILED` (502, retryable) | İndirme sırasında ağ/medya hatası; `.part` temizlendi. `retry` veya yeni `POST /v1/downloads`; bağlantıyı kontrol edin. |
| `FORWARD_FAILED` (502, retryable) | İletme sırasında RPC/bağlantı hatası; `retry` veya yeni `POST /v1/forward`; kaynak/hedef erişimini kontrol edin. |
| `FORWARD_NOT_ALLOWED` (403 / job failed, retryable=false) | Kaynak korumalı (`noforwards`); iletilemez. Yeniden denemeyin; `tg_download` + `tg_upload_file` ile ayrı gönderin. MCP'de `isError:false` + `job.status:"failed"` beklenir. |
| `UPLOAD_FAILED` (albüm, 502, retryable=true) | Albüm `sendMultiMedia` RPC/bağlantı hatası; job `failed`. `retry` veya yeni `POST /v1/albums` (aynı `items` sırası, aynı `idempotency_key`); hedef/dosyaları doğrulayın. MCP'de `isError:false` + `job.status:"failed"`. |
| Albümde retry sonrası çift mesaj / kısmi gönderim | Çok koşullu albümde (ör. video + `.srt`) ilk koşu gönderildikten sonra sonraki koşu hata verirse job `failed` olur; ilk koşunun mesajları kalır. `retry` aynı isteği yeni job olarak çalıştırır: tüm öğeler yeniden yüklenir ve ilk koşu dahil tüm koşular yeniden gönderilir → **çift mesaj riski (dedupe yok)**. `result.groups` yalnızca başarılı (`done`) job'da vardır; `failed`/`canceled` job'da `result` yoktur (`null`). Retry öncesi kısmi gönderimde hangi mesajların gittiğini `GET /v1/messages?chat=me` ile kontrol edin. `cancel_event` koşular arasında tetiklenirse önceki koşuların mesajları da geri alınamaz. |
| Albümde video + `.srt` tek grupta / altyazı videoya bağlanmıyor | Telegram farklı medya sınıflarını aynı grupta kabul etmez (`400 MEDIA_INVALID`); backend `media_class` başına ardışık koşulara böler. Video + `.srt` → `grouped=false`, `grouped_id=null`, `result.groups` 2 tek-öğeli koşu; yine tek job'dur (ikinci kuyruk yok). Altyazının Telegram istemcisinde videoya otomatik bağlanması **doğrulanmadı**; bu API tek grup içinde garanti edemez ve ürün vaadi değildir. Tek grup istiyorsanız tüm öğeler aynı sınıf olmalıdır (tümü belge; video `as=document` + `.srt` grupta birleşir ama video oynatımı/attribute'u kaybolur — önerilmez). `result.groups`/`grouped`/`items[].media_type`/`items[].subtitle` alanlarına bakın. |
| Albüm `422 VALIDATION_ERROR` | `items` 1..10 öğe olmalı, her öğede `file_path` bulunmalı, `dry_run` yoktur (bilinmeyen alan 422), `target` zorunlu; `--file`/`--target` eksik veya >10 öğe CLI'da çıkış 2'dir (HTTP isteği yok). |
| Webhook `delivered:false` | Alıcı çalışmıyor/2xx dönmüyor olabilir. `examples/webhook/webhook_receiver.py --self-test`; `GET /v1/webhooks/{id}/deliveries` → `last_status_code`/`last_error`; `test` tek deneme atar, job olayları 3 deneme. |
| Webhook imzası doğrulanmıyor | Ham gövde + secret ile `HMAC-SHA256`; `X-TGAI-Signature: sha256=<hex>`. JSON'u yeniden serialize etmeyin; secret yalnız create'te düz metin (kayıpsa `PATCH {"secret":"yeni-en-az-8-karakter"}`). |
| `ACCOUNT_DEFAULT` / `ACCOUNT_BUSY` / `ACCOUNT_EXISTS` | Default hesap kaldırılamaz (`ACCOUNT_DEFAULT`); kaldırma temizliği sürerken aynı id ile **yeniden ekleme** `ACCOUNT_BUSY` (retryable, kısa süre sonra tekrar deneyin; aynı hesabı tekrar kaldırma `ACCOUNT_UNKNOWN`); var olan id `ACCOUNT_EXISTS`. |
| Login `RATE_LIMITED` / `PASSWORD_REQUIRED` / `LOGIN_FAILED` | `send-code` 30 sn cooldown (`details.retry_after_s`); `verify` hatalı denemede 1..8 sn backoff, 5 denemeden sonra pending temizlenir (`too_many_attempts`), 600 sn TTL (`code_expired`); 2FA hesabında `password` gönderin. `phone_code_hash` yanıtta dönmez. |
| QR login `expired` / `error` | Pending TTL 300 sn, global 16; 2FA gerektiren hesapta QR `error` döner; `logout` bekleyen QR'ları iptal eder. |
| `CHAT_NOT_FOUND` / `TARGET_INVALID` (admin) | Hedef çözülemedi → `CHAT_NOT_FOUND`; `me`/`self` veya kullanıcı hedefi join/leave/participants/admin uçlarında desteklenmez → `TARGET_INVALID` (RPC'siz); yazma izni yoksa `CHAT_WRITE_FORBIDDEN`/`FORBIDDEN`. |
| `SERVER_ALREADY_RUNNING` / `SESSION_LOCKED` | Aynı `data_dir` için ikinci API süreci (`server.lock`) veya aynı session başka süreçte (`session-<sha>.lock`). Tek süreç bırakın; eski süreçleri kapatın. |
| Webhook silinmiyor / DELETE 405 | Tasarım: webhook silme ucu yok; `PATCH {"enabled":false}` (kayıt listede kalır, teslimat gitmez). Mesaj silme ise `POST /v1/messages/delete` vardır (HTTP `DELETE` yok). |
| SSE 401 / EventSource bağlanmıyor | SSE auth zorunlu; `EventSource` başlık gönderemez. `curl -N -H "X-API-Key: ..." -H 'Accept: text/event-stream'` veya `python -m clients.tgapi_client events JOB_ID`; anahtarı query'ye koymayın. |
| SSE hemen kapanıyor / `event: timeout` | Job zaten terminal olabilir (hemen `job` + `end`) veya `timeout_seconds` doldu (`event: timeout`); job yoksa 404 JSON. `job_id`'yi `jobs`/`upload --json` ile doğrulayın. |
| Arama boş/eksik | Global arama Telegram aramasına bağlı; forum konusu araması son 200 konu mesajında yerel filtre (eskiler görünmeyebilir); `chat`+`topic` ve `is_forum` doğru mu? |
| `aes_backend` `pyaes`/`libssl` | `cryptg` yüklenmemiş; yavaş yol. Kurulum notu README'de. |

**Yapmayın:** HTTP `DELETE` denemesi (yok); kullanıcı açıkça istemeden
`POST /v1/messages/delete` çağrısı (geri alınamaz); `a` hesabını testte
kullanma; `me` dışına test mesajı gönderme (forum gruplarına/`topic`'e dahil);
`me`/`self` hedefini admin uçlarında kullanma; 2 GiB üstü dosyayı zorlama;
aynı `idempotency_key`'i farklı içerikle kullanma; login `send-code` yanıtında
`phone_code_hash` bekleme (dönmez); API anahtarını paylaşma; sunucuyu
`0.0.0.0`'a açma.

---

## 12. Dosya bağlantıları

- [README.md](../README.md) — kurulum, API tablosu, MCP kurulumu, sorun giderme
- [llms.txt](../llms.txt) — AI için kısa özet + uç listesi
- [docs/openapi.json](openapi.json) — OpenAPI 3.1 şeması (güncel **40 yol / 46 işlem**; canlı `GET /openapi.json` ile birebir)
- [examples/curl/curl_examples.sh](../examples/curl/curl_examples.sh) — güvenli + `--send`/`--download`/`--forward`/`--album`/`--sse`/`--webhook` örnekleri
- [examples/python/python_client_demo.py](../examples/python/python_client_demo.py) — Python istemci demosu
- [examples/webhook/webhook_receiver.py](../examples/webhook/webhook_receiver.py) — yerel webhook alıcısı (HMAC, retry, Stremio tetikleme örneği)
- [examples/mcp/mcp_test.py](../examples/mcp/mcp_test.py) — MCP stdio duman testi (68 kontrol; 46 araç)
- [clients/tgapi_client/](../clients/tgapi_client/) — Python istemcisi + CLI
- [clients/tgapi_mcp/](../clients/tgapi_mcp/) — MCP stdio sunucusu
- [CONTRACT.md](../CONTRACT.md) — ürün sözleşmesi (tek doğruluk kaynağı)
