# Telegram Upload Araştırması ve TG AI Panel

> Ürün adı: **TG AI Panel** (önceki çalışma adı: TG Upload API). Teknik klasör `telegram-api/` / paket `tgapi`.
> **Kalıcı panel yoktur / kapsam dışıdır** (ürün API + CLI + MCP + doküman olarak çalışır); yalnızca ilk kurulum için tek seferlik, yerel bir `/setup` web ekranı vardır.

Bu çalışma alanı iki ana çıktı içerir:

## 1. Araştırma + HTML rapor

| Dosya | Ne? |
|---|---|
| [`rapor/telegram-upload-raporu.html`](rapor/telegram-upload-raporu.html) | **İnsan dostu HTML rapor** — tek dosya, çevrimdışı açılır; özet, test sonuçları, grafikler, limitler, SSS, sözlük, öneriler |
| [`arastirma/00-sentez-raporu.md`](arastirma/00-sentez-raporu.md) | Markdown sentez raporu (kaynaklar, ayrıntılar) |
| [`arastirma/01-protokol-ve-tdlib.md`](arastirma/01-protokol-ve-tdlib.md) | MTProto upload protokolü, TDLib, resmî istemciler |
| [`arastirma/02-kutuphaneler.md`](arastirma/02-kutuphaneler.md) | Telethon/Pyrogram/GramJS/teleproto/tdl/gotd/TDLib/Teldrive |
| [`arastirma/03-ag-dc-limitler.md`](arastirma/03-ag-dc-limitler.md) | DC'ler, ağ, limitler, ToS |
| [`arastirma/04-saha-benchmark.md`](arastirma/04-saha-benchmark.md) | Saha benchmark'ları, ölçüm protokolü, alternatifler |
| [`arastirma/test-sonuclari.md`](arastirma/test-sonuclari.md) | Canlı test sonuçları (test hesabı, DC4, 256 MiB) + ham loglar |

**Özet sonuç:** Bu sunucudaki test hesabında mevcut kurulum (Telethon seri + `cryptg` yok) **2,4 MB/s**; `cryptg` + 512 KiB parçalarda 8–16 paralel parça ile **~19,8 MB/s** (8,2×). Tek bağlantı yeterli; çok bağlantı bu kurulumda kazanç getirmiyor. 700 MB bölüm ~5 dk yerine ~35–40 s.

## 2. TG AI Panel (ürün)

AI ajanlarının ve insanların Telegram hesabıyla **yüksek hızlı dosya yükleyip mesaj/sohbet yönetebilmesi** için FastAPI + Telethon tabanlı yerel REST API.

- Dizin: [`telegram-api/`](telegram-api/) · Sözleşme: [`CONTRACT.md`](telegram-api/CONTRACT.md) · Açık uçlar: [`docs/openapi.json`](telegram-api/docs/openapi.json)
- Doküman: [`README.md`](telegram-api/README.md) · AI kullanımı: [`docs/AI_KULLANIM.md`](telegram-api/docs/AI_KULLANIM.md) · [`llms.txt`](telegram-api/llms.txt)
- QA raporları: [`QA-RAPORU.md`](telegram-api/tests/reports/QA-RAPORU.md) (çekirdek), [`QA-TOPICS-RAPORU.md`](telegram-api/tests/reports/QA-TOPICS-RAPORU.md), [`QA-FEATURES-RAPORU.md`](telegram-api/tests/reports/QA-FEATURES-RAPORU.md)
- Notlar: [`FEATURES_NOTES.md`](telegram-api/docs/notes/FEATURES_NOTES.md) · [`TOPICS_NOTES.md`](telegram-api/docs/notes/TOPICS_NOTES.md) · [`ROOT_DOGRULAMA.md`](telegram-api/docs/notes/ROOT_DOGRULAMA.md)

### Neler var? (40 path / 46 işlem, 46 MCP aracı)

| Alan | Uçlar / yetenek |
|---|---|
| **Yükleme + job** | `POST /v1/uploads`, `POST /v1/messages`, `GET /v1/jobs`, `/jobs/{id}`, `/wait`, `/cancel`, `/retry`; dry-run, idempotency, doğrulama, video attribute + kapak |
| **Albüm / çoklu dosya** | `POST /v1/albums` — tek job, 1..10 dosya; homojen öğeler tek Telegram medya grubu (`grouped=true`), video + `.srt` aynı job'da ardışık iki mesaj (Telegram heterojen grubu reddeder; `groups` alanı); öğe başına caption/`as`/kapak |
| **İletme (forward)** | `POST /v1/forward` — kaynak `message_link` veya `chat`+`message_id`; `hide_author` (`drop_author`), `drop_media_captions` (+`hide_author` şartı), `topic`; `kind=forward`; `POST /v1/forward/bulk` — 1..50 öğe, öğe override'ları, atomik preflight + idempotency (`{"jobs","count"}`, tümü replay ise 200 + `X-Idempotent-Replay`) |
| **Forum konuları** | `GET /v1/chats/{chat}/topics`, `/topics/{topic_id}`, `GET /v1/messages?topic=...`; `POST /v1/chats/{chat}/topics` (konu oluştur), `PATCH /v1/chats/{chat}/topics/{topic_id}` (başlık/kapalı) |
| **Arama + yanıt** | `GET /v1/search?q=...` (global / sohbet / konu); `reply_to_message_id` (`POST /v1/messages` ve `POST /v1/uploads`) |
| **Mükerrer ön kontrol** | `POST /v1/uploads/precheck` (caption / boyut / ad + SHA-256 defteri); `POST /v1/uploads` `precheck:true` → 409 `DUPLICATE_UPLOAD` |
| **Ham medya bilgisi** | `GET /v1/messages` ve upload sonucu `document` / `verification`: `duration`, `width`, `height`; `file_sha256` |
| **İndirme** | `POST /v1/downloads` (`message_link` veya `chat`+`message_id`, `dest_dir`); `kind=download`, `downloading`; `.part` + atomik taşıma; otomatik sonek; sha256 |
| **Olaylar** | Webhook: `POST/GET /v1/webhooks`, `GET/PATCH /v1/webhooks/{id}`, `POST .../test`, `GET .../deliveries`; `job.done`/`job.failed`/`job.canceled`; HMAC-SHA256; 3 deneme (1 sn, 5 sn); SSE: `GET /v1/jobs/{id}/events` |
| **AI yüzeyi** | `clients.tgapi_client` (CLI: `search`, `precheck`, `download`, `forward`, `album`, `webhook`, `events`, `topics`, ...), `clients.tgapi_mcp` (**46 araç**: mevcut 14 + hesap 9, mesaj 3, toplu forward 1, chat admin 9, job 4, webhook 6), `/docs`, `/openapi.json`, `llms.txt`, `examples/` |
| **Hesap oturumu** | `POST /v1/accounts`, `POST /v1/accounts/{account}/remove`, `GET .../status`, `POST .../login/send-code` (phone_code_hash yanıtta dönmez), `POST .../login/verify` (2FA), `POST .../login/qr/start`, `GET .../login/qr/{login_id}`, `POST .../logout`; yeni session'lar `<data_dir>/sessions/` altında; default hesap kaldırılamaz; login cooldown/TTL; kaldırma temizliği sürerken aynı id ile yeniden ekleme `ACCOUNT_BUSY`; global server/session lock |
| **Mesaj eylemleri** | `POST /v1/messages/edit`, `POST /v1/messages/delete` (`revoke`, varsayılan true), `POST /v1/messages/react` (RGI emoji doğrulaması; `emoji:null`/boş → reaction temizleme) — senkron 200; HTTP `DELETE` metodu yok |
| **Sohbet yönetimi** | `POST /v1/chats/join`, `POST /v1/chats/leave`, `GET /v1/chats/{chat}/participants`, `POST /v1/chats/{chat}/invite`, `POST /v1/chats/{chat}/pin` (`unpin`); forum konu create/edit; `me` hedefi admin uçlarında desteklenmez |
| **Hesaplar / okuma** | `GET /v1/accounts`, `/accounts/{id}`, `/chats`, `/chats/{chat}`, `/messages`; `X-API-Key` / Bearer; hata zarfı |

**MCP araçları (46):** mevcut 14 (`tg_health`, `tg_list_accounts`, `tg_upload_file`, `tg_send_message`, `tg_get_job`, `tg_wait_job`, `tg_list_chats`, `tg_get_messages`, `tg_list_topics`, `tg_search`, `tg_precheck_upload`, `tg_download`, `tg_forward`, `tg_send_album`) + yeni 32:
- **Hesap (9):** `tg_get_account`, `tg_add_account`, `tg_remove_account`, `tg_account_status`, `tg_login_send_code`, `tg_login_verify`, `tg_login_qr_start`, `tg_login_qr_status`, `tg_logout`
- **Mesaj (3):** `tg_edit_message`, `tg_delete_message`, `tg_react_message`
- **Forward (1):** `tg_bulk_forward`
- **Chat admin (9):** `tg_get_chat`, `tg_join_chat`, `tg_leave_chat`, `tg_list_participants`, `tg_create_invite`, `tg_create_topic`, `tg_get_topic`, `tg_update_topic`, `tg_pin_message`
- **Job (4):** `tg_list_jobs`, `tg_cancel_job`, `tg_retry_job`, `tg_job_events`
- **Webhook (6):** `tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`, `tg_update_webhook`, `tg_test_webhook`, `tg_list_webhook_deliveries`

**Silme:** HTTP `DELETE` metodu/uçları yoktur; ancak Telegram mesaj silme artık istemli olarak `POST /v1/messages/delete` ile vardır (geri alınamaz; varsayılan `revoke:true`, kanal/süper grupta Telethon `revoke` semantiği). Webhook silme ucu yoktur; `PATCH enabled:false` ile kapatılır. Test ve örnek akışları bilinçli olarak mesaj silmez.

### Hızlı başlangıç

```bash
bash install.sh                   # venv + bağımlılıklar + .env (yoksa) + data/ dizinleri
cd telegram-api
bash run.sh                       # http://127.0.0.1:8099  (/docs, /openapi.json)
# API anahtarı: telegram-api/.env içindeki TGAPI_API_KEY
.venv/bin/python -m clients.tgapi_client health
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --limit 3
.venv/bin/python -m clients.tgapi_client search --q "Eileen" --chat -1003930719892 --topic 180
```

`bash install.sh` yalnızca eksik parçaları kurar; önizleme için `bash install.sh --dry-run`, seçenekler için `--help`. `telegram-api/.env` yoksa taşınabilir değerlerle `.env.example`'dan kopyalanır (`chmod 600`) ve düzenlenecek alanlar (`TGAPI_API_KEY` vb.) yazdırılır; `TG_API_ID`/`TG_API_HASH` `.env` alanı değildir, `TGAPI_ENV_FILE` yolundaki dosyadan (varsayılan `~/telegram-user/.env`) veya gerçek ortam değişkenlerinden okunur. `telegram-api/config/accounts.json` oluşturulmaz — `config/accounts.example.json` örneğine göre gerçek session yollarıyla siz oluşturun; alternatif olarak çalışan API'de `POST /v1/accounts` ile hesap ekleyip `POST /v1/accounts/{account}/remove` ile kaldırabilirsiniz (yeni session'lar `<data_dir>/sessions/` altında oluşur; default hesap kaldırılamaz). Kök `Makefile` hedefleri: `make install`, `make run`, `make unit`, `make snapshot`.

### İlk kurulum web ekranı (`/setup`)

Hesap yoksa (veya `data/setup_token` varsa) sunucu açılışta tek seferlik bir kurulum token'ı üretir ve loga **bir kez** `http://127.0.0.1:8099/setup?token=<token>` yazar; bu linki tarayıcıda açın. Ekran sırasıyla Telegram API ID/API Hash (ve isteğe bağlı API anahtarı), hesap + telefon, kod/2FA veya QR ile giriş ve başarı ekranını (API anahtarı kopyalama, `/docs`) gösterir. Kurulum tamamlanınca `data/setup_token` silinir ve `/setup` kapanır; mevcut hesaplar varken setup kapalıdır ve `/docs` etkilenmez. Token yalnızca bu tek linkte/logda görünür; health/OpenAPI'ye sızmaz. Docker'da linki `bash docker.sh logs -f api` (veya `bash docker.sh logs api`) çıktısında bulabilirsiniz.

### Docker ile çalıştırma (opsiyonel)

Yerel kurulum (`install.sh` + `run.sh`) aynen geçerlidir; Docker opsiyonel bir alternatiftir (`Dockerfile`, `compose.yaml`, `.dockerignore`). Repo kökünden:

```bash
# .env yoksa: install.sh oluşturur ya da elle kopyalayın; TGAPI_API_KEY'i düzenleyin
cp -n telegram-api/.env.example telegram-api/.env
# telegram-api/config/accounts.json (session: /data/sessions/...) ve isteğe bağlı config/telegram.env hazırlayın
# accounts.json API ile de güncellenebilir: POST /v1/accounts, POST /v1/accounts/{account}/remove
# Volume dizinlerini ve UID/GID seçimini docker.sh otomatik yapar:
bash docker.sh up -d --build
bash docker.sh logs -f api     # ilk kurulumda logdaki /setup?token=... linkini açın
curl -s http://127.0.0.1:8099/v1/health | python3 -m json.tool   # http://127.0.0.1:8099/docs
bash docker.sh down
```

`docker.sh` rootless Docker'ı algılar (`TGAPI_UID=0 TGAPI_GID=0`; container root host kullanıcısına map olur) ya da rootful'da `TGAPI_UID=$(id -u) TGAPI_GID=$(id -g)` kullanır; önceden set edilmiş değerleri korur. Doğrudan `docker compose` kullanıyorsanız bu değişkenleri kendiniz export edin (rootless: `TGAPI_UID=0 TGAPI_GID=0`). Image varsayılanı non-root uid/gid 1000'dir; `ffmpeg`/`ffprobe` dahildir, uvicorn tek worker'dır; host portu yalnız `127.0.0.1:8099`'a bağlanır. `.env`, `config/telegram.env`, session dosyaları ve `config/accounts.json` image'a girmez (volume). Path sözleşmesi: API'de `file_path`/`thumbnail`/`dest_dir` ve `accounts.json` session yolları container yollarıdır (`/files/...`, `/downloads/...`, `/data/sessions/...`). Ayrıntılar, volume tablosu ve `bash docker.sh exec -T api python -m clients.tgapi_client ...` örneği için [`telegram-api/README.md`](telegram-api/README.md#docker-ile-çalıştırma-opsiyonel-alternatif).

**Stremio tetikleme (webhook):** `POST /v1/webhooks` ile alıcı URL'ni `events:["job.done"]` + `secret` ile kaydet; iş bitince `X-TGAI-Signature: sha256=<HMAC(secret, raw body)>` başlıklı POST gider (gövde `{event, delivery_id, created_at, job}`; job içinde `result.document`, `verification`, `file_sha256`). `examples/webhook/webhook_receiver.py` yerel alıcı + HMAC doğrulama + Stremio örneği içerir; ayrıntı ve curl örnekleri `telegram-api/README.md` "Olaylar: Webhook & SSE" bölümünde.

### Doğrulama (16.12.2026)

- **Güncel anlık görüntü (16.12.2026, Wave 1 + setup-web + MCP sonrası):** toplam collected **955** = **561 unit** + **394 integration**; `.venv/bin/python -m pytest -q -m unit` → **561 passed, 394 deselected, 0 skip**. Tam integration suite bu turda **yeniden koşulmadı** (canlı Telegram gerektiren testler çalıştırılmadı); `pytest --collect-only` ile 561 unit + 394 integration doğrulandı. OpenAPI snapshot testi `tests/integration/api/test_api_openapi_snapshot.py` izole alt süreçte `docs/openapi.json` eşitliğini doğrular; MCP `tools/list` **46 araç**.
- **Tarihsel (önceki turlar):** Wave 1 + setup-web anlık görüntüsü **816** = **452 unit** + **364 integration**; albüm turu **565** = **200 unit** + **365 integration** (`tests/reports/QA-ALBUM-RAPORU.md` §7 tarihsel anlık görüntüsü); `task-8` hedefli birleşik koşu **427 passed, 1 skipped** (`tests/logs/album_fixup_final.log`; tam integration değil), feature eki **358 passed, 1 skipped**, topic eki **260 passed, 1 skipped**; tek skip sunucu restart testi (QA sunucuyu durdurmaz; restart kurtarma backend'de ayrı portta doğrulandı).
- `examples/mcp/mcp_test.py`: **68/68** (46 araç); `examples/webhook/webhook_receiver.py --self-test`: **14/14**; root: canlı OpenAPI = `docs/openapi.json` (**40 path / 46 işlem**), HTTP `DELETE` metodu yok (mesaj silme `POST /v1/messages/delete`), `/panel` 404.
- Webhook uçtan uca: HMAC doğrulandı, 500→200 retry (aynı `delivery_id`), `job.failed` olayı, `account`/`events`/`enabled` filtreleri, restart'ta pending devam; SSE `job` → `end` (`done`/`failed`/`canceled`/`timeout`).
- İndirme: `me`'deki 2048 B dosya → 2048 B + sha256; ikinci indirme `(1)` soneki; 130 MB link başlat+iptal → `.part`/hedef kalmadı.
- Test mesajları (silinmedi): `me`'de **444–479** (eski) + **480–484** (feature eki) + forward **485–492** (backend 485–489, QA 490–492) + albüm **493–507** (backend 493–502, QA 503–507) + forward regresyon **508–510**. Gruplara hiç mesaj gönderilmedi; `a` hesabı kullanılmadı. Test webhook kayıtları `enabled:false` olarak DB'de durur (58 kayıt; DELETE ucu yok).

### Bilinen sınırlar

- `a` hesabı hiç test edilmedi (session çalışma alanı dışında; ürün default'u `test`).
- Forum topic + `reply_to_message_id` kombinasyonu gruplara yazmadan canlı test edilemedi (yalnız `me`'de reply + upload reply doğrulandı).
- Topic içi arama son 200 konu mesajında yerel filtredir; 200'den eski mesajlar için `messages?topic=` ile sayfalama gerekir.
- 130 MB indirme tamamlanana kadar değil, başlat+iptal ile doğrulandı; foto indirme canlı test edilmedi.
- Webhook secret DB'de düz metin (HMAC için); SSRF engeli yok (yerel kullanım); at-least-once teslimat.
- `as=document` + mp4'te Telegram kendi kapağını üretebilir; c=8'de ara sıra 2 sn `FLOOD_WAIT`.
- **Kalıcı panel yoktur**; yalnızca ilk kurulum için tek seferlik yerel `/setup` ekranı vardır (tarayıcıdan dosya yükleme/multipart eklenmedi).
- **Forward:** tek mesaj (`POST /v1/forward`) veya 1..50 öğeli toplu forward (`POST /v1/forward/bulk`; atomik preflight + öğe bazlı idempotency); `ChatForwardsRestrictedError` canlı test edilemedi (`FORWARD_NOT_ALLOWED`), forum `topic` ile iletim grup yazmadan doğrulanamadı; `me`→`me` forward'ında Telegram `fwd_from` başlığı döndürmediğinden `author_hidden=false` dalı ancak grup→`me` ile görülebilir; farklı link yazımıyla aynı idempotency anahtarı 409 verir.
- **Albüm:** Telegram `sendMultiMedia` homojen medya grubu ister; video + `.srt` aynı grupta kabul edilmez (`MEDIA_INVALID`) — tek job'da video mesajı + `.srt` belgesi ardışık gider (`grouped=false`, `groups` alanı), ikinci upload job'ı/kuyruk beklemesi yoktur. Homojen öğeler (2 video veya 2 belge) `grouped=true` olur. Altyazının Telegram istemcisinde videoya otomatik bağlandığı doğrulanmadı/vaat edilmez. Çok koşullu albümde retry aynı isteği yeni job olarak çalıştırır (tüm öğeleri yeniden yükler, ilk koşuyu tekrar gönderir → çift mesaj riski, dedupe yok); koşular arasında iptal önceki koşuların mesajlarını geri alamaz; `result.groups` yalnızca başarılı (`done`) job'da vardır, `failed`/`canceled` job'da `result` yoktur (`null`) — kısmi gönderimde hangi mesajların gittiğini `GET /v1/messages` ile kontrol edin. Öğeler sırayla yüklenir, dry-run yoktur, foto öğesi ayrı tip değildir (doküman gider).

## Güvenlik notları

- `telegram-api/.env` ve `config/accounts.json` sır içerir; paylaşmayın, repoya eklemeyin.
- API yalnızca `127.0.0.1`'e bağlanır ve `X-API-Key` ister; dışarı açmayın.
- Test oturumu: `arastirma/hesap_447862617899.session` (chmod 600).
- Wave 1 hesap/oturum güvenliği: aynı `data_dir` için global `server.lock`, session başına `session-<sha>.lock` (ikinci süreç `SERVER_ALREADY_RUNNING`/`SESSION_LOCKED`), `accounts.json` güncellemeleri dosya kilidi + atomik yazma ile; login kod/QR cooldown+TTL, `phone_code_hash` yanıtta dönmez, hesap kaldırma temizliği sürerken aynı id ile yeniden ekleme `ACCOUNT_BUSY` (aynı hesabı tekrar kaldırma `ACCOUNT_UNKNOWN`). Ayrıntı: `telegram-api/CONTRACT.md` §20.
