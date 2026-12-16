# TG AI Panel

> **Ürün adı:** TG AI Panel (önceki çalışma adı: TG Upload API). Teknik paket/dizin adı `telegram-api` / `tgapi` olarak kaldı.

**Telegram kullanıcı hesabınız için yüksek hızlı dosya yükleme + mesaj/sohbet
yönetimi + arama + indirme + iletme (forward/toplu forward) + albüm/çoklu dosya
+ hesap oturumu (ekle/çıkar/login/QR/logout) + mesaj eylemleri (düzenle/sil/react)
+ sohbet yönetimi + olay (webhook/SSE) sunan, AI ajanlarının ve insanların
kolayca kullanabileceği yerel bir REST/JSON API.** v0.1.0

> Çekirdek fark: `cryptg` + 512 KiB parçalar + **tek bağlantıda paralel parça**
> (ölçülen en iyi yöntem), async **job** modeli, **idempotency**, adil **hata
> zarfı**, `dry_run` hız testi ve **doğrulama**; üstüne OpenAPI, bağımlılıksız
> Python istemcisi/CLI ve MCP stdio sunucusu.

- **Kime:** AI ajanları/otomasyon (REST + OpenAPI + MCP araçları), CLI kullanan
  geliştiriciler ve Telegram'a büyük dosya yükleyen operatörler.
- **Nerede:** `http://127.0.0.1:8099` (yalnızca yerel arayüz; dışarıya açmayın).
- **Durum:** v0.1 — HTTP `DELETE` metodu yok, **mesaj silme yalnız istemli
  `POST /v1/messages/delete`** (geri alınamaz; varsayılan `revoke:true`), yerel
  dosya yolu, tek süreç/global `server.lock`, hesap başına tek eşzamanlı iş,
  2 GiB / 4 GiB sınırları. Ayrıntı: [Sınırlar](#sınırlar-v01).
- **Web arayüzü:** kalıcı panel **yoktur / kapsam dışıdır**; yalnızca ilk kurulum
  için tek seferlik yerel `/setup` ekranı vardır (aşağıda "İlk kurulum web ekranı").
  Ürün adı TG AI Panel kalır, günlük kullanım REST/OpenAPI + CLI + MCP üzerindendir.
  Tarayıcıdan dosya yükleme yoktur (dosyalar sunucudaki yerel yoldan verilir).
- **Bu sürümdeki yeni yetenekler:** [arama](#arama-search) (`GET /v1/search`),
  [mükerrer ön kontrol](#mükerrer-ön-kontrol-precheck) (`/v1/uploads/precheck`
  + `precheck:true`), [indirme](#indirme-downloads) (`POST /v1/downloads`),
  [iletme](#iletme-forward) (`POST /v1/forward`, `POST /v1/forward/bulk`),
  [albüm/çoklu dosya](#albüm-albums) (`POST /v1/albums`),
  [olaylar: webhook & SSE](#olaylar-webhook--sse), [yanıt](#yanıt-reply)
  (`reply_to_message_id`), [medya meta verisi](#medya-meta-verisi-durationwidthheight)
  (`duration`/`width`/`height`) ve **Wave 1**: [hesap/oturum](#wave-1-hesap-oturumu-mesaj-eylemleri-sohbet-yönetimi-toplu-forward)
  (ekle/kaldır/status/login/QR/logout), mesaj düzenle/sil/react, sohbet
  join/leave/participants/invite/pin + forum konu create/edit. Uçlar son
  durumda **40 yol / 46 HTTP işlemi** (önceki batch 24/27), MCP araçları **46**.

İçindekiler: [Özellikler](#özellikler) · [Mimari](#mimari) · [Kurulum](#kurulum) ·
[Yapılandırma](#yapılandırma) · [Çalıştırma](#çalıştırma) · [Güvenlik](#güvenlik) ·
[Hızlı başlangıç](#hızlı-başlangıç) · [API](#api) ·
[Wave 1: hesap oturumu, mesaj eylemleri, sohbet yönetimi, toplu forward](#wave-1-hesap-oturumu-mesaj-eylemleri-sohbet-yönetimi-toplu-forward) ·
[Forum konuları (topics)](#forum-konuları-topics) ·
[Arama (search)](#arama-search) · [Mükerrer ön kontrol (precheck)](#mükerrer-ön-kontrol-precheck) ·
[İndirme (downloads)](#indirme-downloads) · [İletme (forward)](#iletme-forward) ·
[Albüm (albums)](#albüm-albums) ·
[Olaylar: Webhook & SSE](#olaylar-webhook--sse) ·
[Yanıt (reply)](#yanıt-reply) · [Medya meta verisi](#medya-meta-verisi-durationwidthheight) ·
[Job yaşam döngüsü](#job-yaşam-döngüsü) ·
[Hata kodları](#hata-kodları) · [AI kullanımı](#ai-kullanımı) · [MCP](#mcp-kurulumu) ·
[Python istemcisi](#python-istemcisi-clientstgapi_client) · [Sınırlar](#sınırlar-v01) ·
[Yol haritası](#yol-haritası-v02) · [Sorun giderme](#sorun-giderme) · [Dosya haritası](#dosya-haritası)

İlgili belgeler: [CONTRACT.md](CONTRACT.md) (tek doğruluk kaynağı) ·
[docs/AI_KULLANIM.md](docs/AI_KULLANIM.md) (AI ajanı rehberi) ·
[llms.txt](llms.txt) (kısa özet) · [docs/openapi.json](docs/openapi.json) (OpenAPI 3.1).

---

## Özellikler

- **Hızlı yükleme motoru:** `cryptg` AES arka ucu (varsa; yoksa `libssl`/`pyaes`
  uyarısıyla yavaş yol), 512 KiB parça (128/256/512 seçilebilir), tek TCP
  bağlantısında 1–32 paralel parça (en iyi 8–16). Bu ortamda `dry_run` ölçümü
  ~10–50 MB/s (dosya boyutuna ve eşzamanlı yüke göre; 32 MiB'de ~11–46 MB/s); kabul eşiği ≥ 5 MB/s.
- **Async job modeli:** `POST /v1/uploads`, `POST /v1/messages` ve
  `POST /v1/downloads` / `POST /v1/forward` / `POST /v1/albums` hemen `202` + job döner; durum
  `queued → running → uploading|downloading → sending → done` (veya
  `failed`/`canceled`). Job türleri: `upload`, `send_message`, `download`,
  `forward`, `album`.
  Job'lar SQLite'ta kalıcıdır; sunucu yeniden başlarsa yarıda kalan işler
  `SERVER_RESTARTED` (`retryable=true`) olur.
- **İlerleme:** `progress` (bayt, yüzde, hız, parça, in-flight, flood/retry
  sayaçları) upload sırasında en az 500 ms'de bir güncellenir.
- **Idempotency:** `(account, kind, idempotency_key)` kapsamında aynı istek →
  aynı job (`200`, `X-Idempotent-Replay: true`); farklı gövde →
  `409 IDEMPOTENCY_CONFLICT`.
- **Dry-run:** `dry_run=true` ile yükleme yapılır, **mesaj gönderilmez**;
  hız ölçümü ve büyük dosya provası için.
- **Doğrulama:** gerçek gönderim sonrası `message_id`, `verification.size_ok`
  (`remote_size == local_size`), `topic_ok`, `reply_to`, süreler ve ortalama hız
  sonuçta döner.
- **Gönderim türü:** `as`: `auto` (video uzantısı + `ffprobe` başarılıysa video
  attribute + kapak; değilse doküman), `video`, `document`; `thumbnail`:
  `auto`/`none`/JPG yolu; `caption`, `parse_mode` (`html`/`md`), `topic`
  (forum), `supports_streaming`.
- **Mesaj ve sohbet:** metin mesajı gönderimi (`send_message` job'ı), diyalog
  listesi, sohbet çözümleme, mesaj listesi (salt okunur).
- **Mesaj eylemleri (senkron, 200):** `POST /v1/messages/edit` (metin düzenle;
  aynı metin idempotent başarı), `POST /v1/messages/delete` (`revoke` varsayılan
  `true`; geri alınamaz; HTTP `DELETE` ucu yok), `POST /v1/messages/react`
  (RGI emoji doğrulaması; `emoji:null`/boş → reaction temizleme). Ayrıntı:
  [Wave 1](#wave-1-hesap-oturumu-mesaj-eylemleri-sohbet-yönetimi-toplu-forward).
- **Hesap / oturum yönetimi:** `POST /v1/accounts` (201; `api_hash` dönmez),
  `POST /v1/accounts/{account}/remove` (default hesap 409 `ACCOUNT_DEFAULT`),
  `GET .../status`, kod login (`.../login/send-code` — `phone_code_hash` yanıtta
  dönmez; `.../login/verify` — 2FA `password`), QR login
  (`.../login/qr/start` + `GET .../login/qr/{login_id}`), `POST .../logout`.
  Yeni session'lar `<data_dir>/sessions/` altında; login cooldown/TTL; kaldırma
  temizliği sürerken aynı id ile yeniden ekleme `ACCOUNT_BUSY` (aynı hesabı
  tekrar kaldırma `ACCOUNT_UNKNOWN`); global `server.lock` + session bazlı kilit.
- **Sohbet yönetimi:** `POST /v1/chats/join` (davet linki/ID/kullanıcıadı),
  `POST /v1/chats/leave` (kanal/süper grup + legacy grup),
  `GET /v1/chats/{chat}/participants` (limit 1..200, search),
  `POST /v1/chats/{chat}/invite`, `POST /v1/chats/{chat}/pin` (`unpin`),
  forum `POST .../topics` + `PATCH .../topics/{topic_id}`. `me` hedefi admin
  uçlarında 400 `TARGET_INVALID` döner.
- **Forum konuları (topics):** forum gruplarında konu listeleme
  (`GET /v1/chats/{chat}/topics`), tek konu (`GET /v1/chats/{chat}/topics/{topic_id}`)
  ve konuya göre mesaj okuma (`GET /v1/messages?topic=ID`); `POST /v1/messages`
  ve `POST /v1/uploads` gövdesinde `topic` ile konuya gönderim. GET topic
  uçları salt okunurdur; konu oluşturma/güncelleme Wave 1 sohbet yönetimi
  uçlarıyla yapılır. Ayrıntı:
  [Forum konuları (topics)](#forum-konuları-topics).
- **Arama:** `GET /v1/search` — tüm sohbetlerde (global), bir sohbette veya bir
  forum konusunda salt okunur mesaj arama. Ayrıntı: [Arama](#arama-search).
- **Mükerrer ön kontrol:** `POST /v1/uploads/precheck` (senkron, salt okunur,
  job oluşturmaz) caption/size/name + yerel SHA-256 defteriyle eşleşmeleri
  raporlar; `POST /v1/uploads` gövdesinde `precheck:true` eşleşmede job
  oluşturmadan **409 `DUPLICATE_UPLOAD`** döner. Ayrıntı:
  [Mükerrer ön kontrol](#mükerrer-ön-kontrol-precheck).
- **İndirme:** `POST /v1/downloads` — `message_link` veya `chat`+`message_id`
  ile medya/dosyayı sunucudaki `dest_dir`'e indirir (`kind=download`,
  `downloading` durumu; `.part` + atomik `os.replace`; çakışmada otomatik
  sonek; iptal/retry; sha256 doğrulama). Ayrıntı: [İndirme](#indirme-downloads).
- **İletme (forward):** `POST /v1/forward` — bir mesajı (metin/medya) kaynak
  sohbetten hedef sohbete **Telegram forward** olarak iletir (`kind=forward`;
  içerik yeniden yüklenmez; `hide_author` → `drop_author`,
  `drop_media_captions`; `topic` → `top_msg_id`; `verification.author_hidden`
  / `caption_dropped`). `POST /v1/forward/bulk` tek istekte **1..50 öğe**
  iletir (öğe override'ları `hide_author`/`drop_media_captions`/`topic`, öğe
  bazlı idempotency, atomik preflight; yanıt `{jobs,count}`, tümü replay ise
  200 + `X-Idempotent-Replay`, aksi 202). Korunan içerik `FORWARD_NOT_ALLOWED`.
  Ayrıntı: [İletme (forward)](#iletme-forward).
- **Albüm (çoklu dosya):** `POST /v1/albums` — **1..10 dosyayı tek job** içinde
  gönderir (`kind=album`; ilk durum `queued`). Telegram `sendMultiMedia` farklı
  medya sınıflarını aynı grupta kabul etmez: aynı sınıf öğeler (tümü video veya
  tümü belge; ör. 2 `.srt`) tek Telegram medya grubunda birleşir
  (`grouped=true`, ortak `grouped_id`); karışık sınıf (ör. video +
  `.srt`/`.vtt` altyazı) ayrı ardışık mesajlarda gider (`grouped=false`,
  `grouped_id=null`, `result.groups`) — yine tek job'dur (ikinci job/kuyruk
  yok; öğe sırası/caption korunur). `.srt`/`.vtt`/`.ass`/`.ssa` `as=auto`'da
  doküman olur; `dry_run` yoktur; öğeler sırayla yüklenir; altyazının
  Telegram istemcisinde videoya otomatik bağlanması doğrulanmadı (ürün vaadi
  değil). Sonuçta `message_ids`, `grouped`/`grouped_id`, `groups`, öğe başına
  `media_type`/`subtitle`/`verification.size_ok`.
  Ayrıntı: [Albüm (albums)](#albüm-albums).
- **Olaylar (webhook & SSE):** job terminal duruma geçince (`done`/`failed`/
  `canceled`, dry-run dahil) eşleşen webhook'lara HMAC-SHA256 imzalı POST
  (en fazla 3 deneme, at-least-once); `GET /v1/jobs/{id}/events` ile SSE akışı
  (`event: job`, `event: end`). Webhook'lar REST iledir; MCP araçları da vardır
  (`tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`, `tg_update_webhook`,
  `tg_test_webhook`, `tg_list_webhook_deliveries`) ve SSE için `tg_job_events`;
  HTTP `DELETE` ucu yoktur; devre dışı bırakma `enabled:false`. Ayrıntı:
  [Olaylar: Webhook & SSE](#olaylar-webhook--sse).
- **Yanıt (reply):** `POST /v1/messages` ve `POST /v1/uploads` gövdesine
  `reply_to_message_id` ile belirli mesaja yanıt (forum'da `topic` ile birlikte
  `top_msg_id`); sonuçta `reply_to`/`reply_to_message_id`/`reply_to_ok`.
  Ayrıntı: [Yanıt (reply)](#yanıt-reply).
- **Medya meta verisi:** mesaj/upload/job/search/webhook `document` alanlarında
  `duration` (sn), `width`, `height`; upload sonucunda `file_sha256` +
  `verification.duration/width/height`. Ayrıntı:
  [Medya meta verisi](#medya-meta-verisi-durationwidthheight).
- **Adil hata zarfı:** her yanıtta `request_id`; hata gövdesi
  `{ok:false, error:{code,message,retryable,details}, request_id}`; FastAPI'nin
  varsayılan `{"detail": ...}` gövdesi kullanılmaz.
- **İptal / yeniden deneme:** `cancel` (kuyrukta anında; çalışırken parça
  bitince, mesaj gönderilmez) ve `retry` (failed/canceled → yeni job).
- **AI dostu:** `/openapi.json` (OpenAPI 3.1.0, güvenlik şemalarıyla), `llms.txt`,
  `docs/AI_KULLANIM.md`, stdlib Python istemcisi + CLI (`clients.tgapi_client`;
  `python -m clients.tgapi_client`, `search`, `precheck`, `download`, `forward`,
  `album`, `webhook`, `events` dahil), MCP stdio
  sunucusu (`clients.tgapi_mcp`; `python -m clients.tgapi_mcp`, **46 araç**;
  hesap/oturum, mesaj eylemleri, toplu forward, chat admin, job ve webhook
  kategorileriyle).
- **Güvenlik:** yalnızca `127.0.0.1`; API anahtarı (`X-API-Key` / Bearer,
  `compare_digest`); izinli kök dizinleri (`TGAPI_ALLOWED_ROOTS`) + path
  çözümleme; API anahtarı/session/telefon/`phone_code_hash`/şifre sırrı
  loglanmaz ve yanıtlarda dönmez; HTTP `DELETE` ucu yoktur (mesaj silme yalnız
  istemli `POST /v1/messages/delete`, geri alınamaz); global `server.lock` +
  session bazlı kilit + atomik `accounts.json` güncellemesi.
- **Bağımlılıksız istemciler:** `clients.tgapi_client` ve `clients.tgapi_mcp` yalnızca
  Python standart kütüphanesi kullanır (API tarafı: fastapi, uvicorn, telethon,
  cryptg, httpx, pytest).

---

## Mimari

```
                         ┌───────────────────────────────────────────────┐
  AI ajanı / MCP istemci │  clients.tgapi_mcp  (python -m clients.tgapi_mcp)│
  (DSH, Claude, Cursor)  │  stdio, JSON-RPC 2.0, stdlib; 46 araç          │
                         │  tg_health · tg_list_accounts · tg_upload_file │
                         │  tg_send_message · tg_get_job · tg_wait_job    │
                         │  tg_list_chats · tg_get_messages · tg_list_topics │
                         │  tg_search · tg_precheck_upload · tg_download · tg_forward │
                         │  tg_send_album                                  │
                         └───────────────────────┬───────────────────────┘
                                                 │ urllib (HTTP/JSON)
  İnsan / betik          ┌───────────────────────┴───────────────────────┐
  curl, CLI              │  clients.tgapi_client (python -m clients.tgapi_client) │
                         │  stdlib urllib + CLI                          │
                         └───────────────────────┬───────────────────────┘
                                                 │  http://127.0.0.1:8099
┌────────────────────────────────────────────────▼───────────────────────────────────────┐
│                              FastAPI uygulaması (tek süreç, 1 worker)                   │
│  tgapi/main.py  ── ince entrypoint (`create_app`, `app`; import yan etkisi yok)         │
│   └─ tgapi/app/factory.py ── create_app + lifespan (config lazy, DB, worker, dispatcher)│
│      ├─ tgapi/app/dependencies.py   ── DB/auth/path bağımlılıkları                      │
│      └─ tgapi/app/error_handlers.py ── adil hata zarfı (+ security/request_ids.py)      │
│  tgapi/api/router.py                                                                    │
│   ├─ api/routes/health.py      /v1/health (anahtarsız)                                  │
│   ├─ api/routes/accounts.py    /v1/accounts (GET+POST), /{account}, remove, status      │
│   ├─ api/routes/account_auth.py /accounts/{account}/login/{send-code,verify,qr/*}, logout│
│   ├─ api/routes/uploads.py     /v1/uploads[/precheck]                                   │
│   ├─ api/routes/albums.py      /v1/albums                                               │
│   ├─ api/routes/jobs.py        /v1/jobs[/{id}[/wait|/cancel|/retry]]                    │
│   ├─ api/routes/events.py      /v1/jobs/{id}/events (SSE)                               │
│   ├─ api/routes/chats.py       /v1/chats[/{chat}[/topics[/{topic_id}]]]                 │
│   ├─ api/routes/chat_admin.py  /chats/{join,leave}, participants, invite, pin, topics   │
│   ├─ api/routes/messages.py    /v1/messages (GET salt okunur; POST job)                 │
│   ├─ api/routes/message_actions.py /messages/{edit,delete,react} (senkron 200)          │
│   ├─ api/routes/search.py      /v1/search (salt okunur)                                 │
│   ├─ api/routes/downloads.py   /v1/downloads                                            │
│   ├─ api/routes/forwards.py    /v1/forward + /v1/forward/bulk                           │
│   ├─ api/routes/webhooks.py    /v1/webhooks*                                            │
│   └─ api/schemas/*             Pydantic istek/yanıt şemaları (account, message_actions, │
│                                chat_admin, rgi_emoji, forward, ...)                    │
│                                                                                         │
│  tgapi/services/*        ── iş kuralları (upload, album, forward, download, message,    │
│                             message_actions, chat_admin, search, precheck, webhook,    │
│                             health, account, job)                                      │
│  tgapi/workers/worker.py ── hesap başına kuyruk (max 1 eşzamanlı iş; fazlası queued)   │
│  tgapi/workers/state_machine.py · runners/* · results/*                                 │
│  tgapi/persistence/database.py ── SQLite (data/tgapi.sqlite3)                           │
│  tgapi/persistence/repositories/* ── jobs, webhooks, deliveries, upload_hashes          │
│  tgapi/uploads/engine.py ── paralel parça yükleme (os.pread + executor, cryptg, flood)  │
│  tgapi/uploads/media.py · sender.py                                                     │
│  tgapi/telegram/manager.py ── hesap başına tek TelethonClient (lazy, asyncio.Lock)      │
│  tgapi/telegram/account_auth.py · message_actions.py · chat_admin.py                    │
│  tgapi/telegram/sending.py · reading.py · mapping.py                                    │
│  tgapi/events/signing.py · payloads.py · dispatcher.py · sse.py                         │
│  tgapi/config/settings.py · env.py ── ortam/.env yapılandırması                         │
│  tgapi/security/auth.py · paths.py · request_ids.py · locks.py (FileLock/flock)         │
│  tgapi/domain/* ── errors, envelopes, constants, filenames, hashing, ids, links,       │
│                    targets, time, urls                                                  │
└───────────────────────────────────────────────┬─────────────────────────────────────────┘
                                                │ MTProto (tek TCP bağlantı; paralel parçalar)
                                                ▼
                          Telegram DC (test hesabı: DC4)  ←→  hedef sohbet / "me" (Kaydedilenler)
```

- **Tek süreç, tek Telegram oturumu:** `uvicorn --workers 1`. Aynı `data_dir`
  için ikinci süreç global `server.lock` nedeniyle başlamaz
  (`SERVER_ALREADY_RUNNING`); aynı session dosyası başka bir süreçte açılmaya
  çalışılırsa `SESSION_LOCKED` döner. `accounts.json` güncellemeleri
  `locks/accounts.lock` + atomik yazma ile korunur.
- **Import yan etkisi yok / lazy config:** `tgapi.main` yalnızca `create_app`
  çağırır; dosya sistemi/DB/config yan etkisi import anında oluşmaz.
  Yapılandırma (`tgapi.config.settings.load_config`) ilk kullanımda/lifespan
  başında yüklenir (testlerde özel `Config` ile `create_app(config)` verilebilir);
  `python -m tgapi` ve `run.sh` davranışı aynıdır (uvicorn tek worker).
- **Job akışı:** API isteği → `services/*` doğrulaması → SQLite'a `queued` job
  → worker (hesap başına kuyruk) → `workers/runners/*` → `uploads/engine`
  → `telegram/sending` → `done`. Worker her hesap için tek `TelegramClient`
  kullanır; tüm yazma işlemleri o istemciden geçer.
- **Veri dizini (`data/`):** `tgapi.sqlite3` (job'lar, idempotency),
  `server.log`, `server.pid`, `server.lock`, `locks/` (accounts/session
  kilitleri), `sessions/` (API ile eklenen hesapların Telethon session'ları),
  `tmp/`. Kalıcı değildir; `data/` git'e girmez.

**Olay akışı (webhook/SSE):** worker bir job'ı terminal duruma geçirdiğinde
(`done`/`failed`/`canceled`, dry-run dahil) eşleşen webhook'lara arka plan
görevinde imzalı POST gider (`X-TGAI-Signature: sha256=<HMAC-SHA256(secret, raw_body)>`);
teslimatlar `webhook_deliveries` tablosunda tutulur (en fazla 3 deneme).
SSE ucu (`GET /v1/jobs/{id}/events`) aynı job durumunu `text/event-stream`
olarak akıtır; webhook ve SSE worker'ı bloklamaz.

---

## Kurulum

### Kolay kurulum (önerilen)

Repo kökünden (`install.sh` root gerektirmez):

```bash
bash install.sh            # --dry-run: önizleme, --help: seçenekler
```

`install.sh`:

- `telegram-api/.venv` yoksa Python >= 3.10 ile oluşturur; pip'i güncelleyip
  `requirements.txt`'i kurar (bağımlılıklar zaten kuruluysa tekrar kurulumu atlar;
  pip/ağ hatasında açık mesajla nonzero çıkar). `PYTHON=/yol/python3` ile
  yorumlayıcı seçilebilir.
- `telegram-api/.env` yoksa `.env.example`'dan kopyalar (`chmod 600`); varsa
  dokunmaz. Kopyalandıysa `TGAPI_API_KEY` alanını düzenlemeniz gerektiğini
  yazdırır (değerleri basmaz). `TG_API_ID`/`TG_API_HASH` `.env` alanı değildir;
  `TGAPI_ENV_FILE` (varsayılan `~/telegram-user/.env`) yolundaki dosyadan veya
  gerçek ortam değişkenlerinden okunur.
- `.env.example` taşınabilir değerler içerir (`TGAPI_DATA_DIR=data`,
  `TGAPI_ACCOUNTS_FILE=config/accounts.json`, `TGAPI_ENV_FILE=~/telegram-user/.env`,
  `TGAPI_ALLOWED_ROOTS=~:/tmp`); göreli yollar `telegram-api/` köküne göre
  çözülür.
- `telegram-api/data/` ve `telegram-api/data/tmp/` dizinlerini oluşturur
  (`data/` çalışma zamanı verisidir; kalıcı değildir, git'e eklenmez).
- `config/accounts.json` **oluşturmaz**; `config/accounts.example.json` örneğine
  göre gerçek session yollarıyla sizin oluşturmanız gerekir. Çalışan API'de
  `POST /v1/accounts` ile hesap ekleyip `POST /v1/accounts/{account}/remove`
  ile kaldırabilirsiniz (yeni session'lar `<data_dir>/sessions/` altında;
  default hesap kaldırılamaz).
- `ffmpeg`/`ffprobe` yoksa uyarır (video attribute/kapak için gerekir; kurulum
  başarılı sayılır).

Kök `Makefile` kısayolları: `make install`, `make run`, `make unit`,
`make snapshot` (`test` = `unit` + `snapshot`). `docs/openapi.json`'u değiştiren
veya canlı Telegram'a mesaj gönderen hedef yoktur.

Kurulumdan sonra: `telegram-api/.env` (API anahtarı `TGAPI_API_KEY`; gerekirse
göreli yollar) ve `telegram-api/config/accounts.json` dosyalarını düzenleyin.
`TG_API_ID`/`TG_API_HASH` için `telegram-api/.env` içindeki `TGAPI_ENV_FILE`
yolundaki dosyayı (varsayılan `~/telegram-user/.env`) veya gerçek ortam
değişkenlerini kullanın. Ardından `bash telegram-api/run.sh` ile başlatın.
Doküman `http://127.0.0.1:8099/docs`, API anahtarı `.env`'deki `TGAPI_API_KEY`
(boşsa `data/api_key`), CLI kontrolü
`cd telegram-api && .venv/bin/python -m clients.tgapi_client --help`.

### İlk kurulum web ekranı (`/setup`)

Hesap yoksa (`accounts.json` boş/eksik) veya `data/setup_token` varsa sunucu
lifespan başında tek seferlik bir token üretir ve loga **bir kez**
`http://127.0.0.1:8099/setup?token=<token>` yazar; linki tarayıcıda açın.
Ekran sırasıyla Telegram API ID/API Hash (ve isteğe bağlı API anahtarı),
hesap + telefon, kod/2FA veya QR ile giriş ve başarı ekranını (API anahtarı
kopyalama, `/docs`) gösterir. Kurulum tamamlanınca `data/setup_token` silinir ve
`/setup` kapanır; yeniden başlatmada da kapalı kalır (hesaplar artık tanımlıdır).
Mevcut hesaplar varken token dosyası yoksa setup kapalıdır (`/setup` `/docs`'a
yönlendirir) ve `/docs` etkilenmez. Token yalnızca bu linkte/log satırında
görünür; health/OpenAPI'ye sızmaz. Docker'da linki `bash docker.sh logs -f api`
çıktısında bulabilirsiniz.

### Bu makinede (hazır)

`telegram-api/.venv` zaten kurulu (Python 3.10; fastapi, uvicorn, telethon
1.46, cryptg, httpx, pytest). Doğrulayın:

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
.venv/bin/python --version
.venv/bin/python -c "import fastapi, uvicorn, telethon, cryptg; print('ok')"
```

### Sıfırdan kurulum

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
python3 -m venv .venv
.venv/bin/python -m pip install -U pip
.venv/bin/pip install -r requirements.txt
```

`requirements.txt`: `fastapi`, `uvicorn`, `telethon>=1.46,<2`, `cryptg>=0.5`,
`httpx`, `pytest`.

> **pyaes / setuptools tuzağı (önemli):** Telethon'un bağımlılığı olan `pyaes`,
> yeni `setuptools` sürümleriyle derlenirken hata verebilir
> (`AttributeError: ... use_2to3` / `setup.py` hatası). Çözümler:
>
> 1. **Önerilen:** bağımlılıkları tek tek, `--no-deps` ile kurup `pyaes`'i
>    hazır bir ortamdan kopyalayın:
>    ```bash
>    .venv/bin/pip install --no-deps telethon cryptg rsa pyasn1
>    # pyaes gerekliyse (~/venvs/tg gibi çalışan bir venv'den kopyalayın):
>    cp -r ~/venvs/tg/lib/python3.*/site-packages/pyaes .venv/lib/python3.*/site-packages/
>    ```
>    Not: `cryptg` kurulu olduğunda AES için `pyaes`'e ihtiyaç duyulmaz; yine de
>    Telethon import zinciri `pyaes` isteyebilir.
> 2. **Alternatif:** `pyaes`'i eski setuptools ile derleyin:
>    ```bash
>    .venv/bin/pip install "setuptools<58" wheel
>    .venv/bin/pip install pyaes
>    .venv/bin/pip install -r requirements.txt
>    ```
>
> Kurulum sonrası `GET /v1/health` yanıtında `"aes_backend": "cryptg"` ve
> `"cryptg": true` görünmelidir. `pyaes`/`libssl` görünüyorsa `cryptg`
> yüklenmemiştir; yükleme belirgin şekilde yavaş olur (hata değil, uyarı).

Sistem araçları (opsiyonel ama önerilir): `ffmpeg` + `ffprobe` (video attribute
ve otomatik kapak için; yoksa `as=video` `VIDEO_METADATA_FAILED` verir, `auto`
doküman olarak devam eder), `curl`, `jq` (örneklerde `python3 -m json.tool` da
kullanılabilir).

---

## Yapılandırma

Öncelik: **gerçek ortam değişkeni > `.env` > varsayılan**. Örnek dosya:
[`.env.example`](.env.example). Gerçek `.env` gizlidir (`.gitignore`'da);
paylaşmayın, git'e eklemeyin.

| Değişken | Varsayılan | Anlam |
|---|---|---|
| `TGAPI_API_KEY` | yok (zorunlu; yoksa `data/api_key`; o da yoksa üretilir) | API anahtarı; `/v1/*` (health hariç) ister |
| `TGAPI_HOST` / `TGAPI_PORT` | `127.0.0.1` / `8099` | dinleme adresi |
| `TGAPI_DATA_DIR` | `telegram-api/data` | SQLite, log, PID, tmp |
| `TGAPI_ACCOUNTS_FILE` | `config/accounts.json` | hesap tanımları |
| `TGAPI_ENV_FILE` | `~/telegram-user/.env` | `TG_API_ID`/`TG_API_HASH` kaynağı |
| `TGAPI_ALLOWED_ROOTS` | `~` | `:` ile ayrılmış izinli kök dizinler |
| `TGAPI_DEFAULT_CONCURRENCY` | `8` | varsayılan paralel parça (1..32) |
| `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT` | `1` | hesap başına eşzamanlı iş |
| `TGAPI_MAX_FLOOD_WAIT_S` | `120` | bu süreden uzun flood'da iş `FLOOD_WAIT` (retryable) ile biter |
| `TGAPI_URL` | `http://127.0.0.1:8099` | istemci/MCP için taban adres (isteğe bağlı) |

### API anahtarı: bulma ve değiştirme

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api

# Bul (değeri ekrana yazdırmadan): anahtarın varlığını kontrol et
grep -q '^TGAPI_API_KEY=.' .env && echo "TGAPI_API_KEY tanımlı"
# Değeri kullanmak için (ekrana basmayın; örnek):
#   export TGAPI_API_KEY="$(grep '^TGAPI_API_KEY=' .env | cut -d= -f2-)"
#   curl -s -H "X-API-Key: $TGAPI_API_KEY" http://127.0.0.1:8099/v1/accounts
```

**Değiştirmek için:** yeni bir anahtar üretin, `.env` içindeki satırı güncelleyin
ve sunucuyu yeniden başlatın (çalışan istemcilerin/MCP süreçlerinin de yeni
anahtarı kullanması gerekir; MCP sürecini yeniden başlatın):

```bash
NEW_KEY="$(python3 -c "import secrets; print('tgapi_' + secrets.token_hex(24))")"
# .env'deki TGAPI_API_KEY satırını $NEW_KEY ile değiştirin (editörle; anahtarı komut geçmişine yazmayın)
# sunucuyu yeniden başlatın:
kill "$(cat data/server.pid)" 2>/dev/null; sleep 1
nohup bash run.sh > data/server.log 2>&1 & echo $! > data/server.pid
curl -s http://127.0.0.1:8099/v1/health | jq -r .data.status   # ok
```

`.env`'de `TGAPI_API_KEY` boş bırakılırsa sunucu sırayla `data/api_key`
dosyasını kullanır, o da yoksa üretir. Gerçek ortam değişkeni `.env`'i ezer;
istemciler (`clients.tgapi_client`, `clients.tgapi_mcp`) da anahtarı ortamdan, yoksa
`.env`'den okur — **istemci ile sunucunun aynı anahtarı kullandığından emin
olun** (aksi halde 401).

### Hesaplar: `config/accounts.json`

Örnek: [`config/accounts.example.json`](config/accounts.example.json)
(gerçek session yolları içermez). Gerçek dosya `config/accounts.json`'dur:

```json
{
  "default_account": "test",
  "accounts": {
    "test": {"label": "Test hesabı", "session": "/home/KULLANICI/telegram-sessions/test-hesabi"},
    "a":    {"label": "A hesabı (ana hesap — testlerde kullanmayın)", "session": "/home/KULLANICI/telegram-sessions/ana-hesap"}
  }
}
```

- `session`: Telethon SQLite session yolu (`.session` uzantısız veya uzantılı).
  Dosya süreç tarafından yazılabilir olmalıdır; **aynı session'ı başka bir
  süreç kullanmamalıdır** (session bazlı `locks/session-<sha>.lock`; çakışmada
  `SESSION_LOCKED`, bkz. [Sorun giderme](#sorun-giderme)).
- `config/accounts.json` çalışan API ile de güncellenebilir: `POST /v1/accounts`
  (201; `id`, `label?`, `session?`, `api_id?`, `api_hash?`; `api_hash` yanıtta
  dönmez) ve `POST /v1/accounts/{account}/remove` (`delete_session?`; default
  hesap **409 `ACCOUNT_DEFAULT`**). Yeni session yolu verilmezse
  `<data_dir>/sessions/<id>` kullanılır; yalnız yönetilen `sessions` kökü altına
  yazılabilir, symlink/kök dışı `PATH_NOT_ALLOWED` döner. Yazımlar
  `locks/accounts.lock` + atomik `write`/`replace` ile yapılır; temizlik
  sürerken aynı id ile ekleme **409 `ACCOUNT_BUSY`** döner.
- **Default hesap kaldırılamaz**; önce `default_account` değerini değiştirin.
- Hesap başına `api_id`/`api_hash` opsiyoneldir; yoksa `TGAPI_ENV_FILE`
  (`~/telegram-user/.env`) içindeki `TG_API_ID`/`TG_API_HASH` kullanılır.
- Login/QR/logout uçları için ayrıntı: [Wave 1](#wave-1-hesap-oturumu-mesaj-eylemleri-sohbet-yönetimi-toplu-forward).
- **`test` hesabı:** test hesabı (DC4, non-premium); tüm testler ve örnekler
  yalnızca bunu kullanır. **`a` hesabı:** ana hesap; testlerde/otomatik
  gönderimlerde **kullanılmaz** — yalnızca kullanıcı bilinçli olarak
  `"account": "a"` verirse devreye girer.
- `config/accounts.json` gerçek session yolları içerir; repoya/paylaşıma
  eklemeyin (`.env` gibi yerel kalmalıdır).

---

## Çalıştırma

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
bash run.sh
```

`run.sh`: `.env`'i yükler (ortamda tanımlı değişkenleri ezmez), `data/`
dizininini oluşturur ve uvicorn'u **tek worker** ile başlatır
(`--host $TGAPI_HOST --port $TGAPI_PORT --workers 1 --log-level info --access-log`).
Alternatif olarak `.venv/bin/python -m tgapi` (`tgapi/__main__.py`) aynı
yapılandırma/uvicorn ayarlarıyla başlatır; davranış aynıdır (tek worker).
`tgapi.main` import anında config/DB/ağ yan etkisi oluşturmaz; `load_config()`
uygulama lifespan'inde çağrılır.

Arka planda çalıştırmak (bu makinedeki düzen):

```bash
nohup bash run.sh > data/server.log 2>&1 & echo $! > data/server.pid
sleep 2
curl -s http://127.0.0.1:8099/v1/health | jq '{status: .data.status, aes: .data.aes_backend}'
```

- Sağlık: `GET http://127.0.0.1:8099/v1/health` (anahtarsız).
- Dokümantasyon: `http://127.0.0.1:8099/docs` · `/redoc` · `/openapi.json`.
- Loglar: `data/server.log` (API anahtarı/session sırrı loglanmaz).
- Durdurma: `kill "$(cat data/server.pid)"` (ya da ön plandaysa `Ctrl-C`).
  **Aynı anda tek API süreci** çalıştırın; aynı `data_dir` için global
  `server.lock` ikinci süreci `SERVER_ALREADY_RUNNING` ile engeller. Aynı
  session'ı başka bir istemci/araç açarsa `SESSION_LOCKED` görülür.

---

## Docker ile çalıştırma (opsiyonel alternatif)

Yerel kurulum (`install.sh` + `run.sh`) aynen geçerlidir. Docker, aynı
uygulamayı `ffmpeg`/`ffprobe` dahil ayrı bir image içinde, host'ta Python/venv
gerekmeden çalıştırır. Dosyalar repo kökündedir: `Dockerfile`, `compose.yaml`,
`.dockerignore`, `docker.sh` (Compose sarmalayıcısı).

**Ön koşullar:** Docker Engine + Compose v2 (`docker compose version`).

`bash docker.sh <compose args...>` repo kökünden çalışır, volume dizinlerini
oluşturur, Docker'ın rootless olup olmadığını algılar (`docker info --format
'{{json .SecurityOptions}}'` içinde `rootless`) ve container kullanıcısını
ayarlar:

- **Rootless Docker:** `TGAPI_UID=0 TGAPI_GID=0` (container root host
  kullanıcısına map olur; host bind-mount dizinlerine yazabilir).
- **Rootful Docker:** `TGAPI_UID=$(id -u) TGAPI_GID=$(id -g)`.
- Önceden set edilmiş `TGAPI_UID` / `TGAPI_GID` değerleri korunur.
- Doğrudan `docker compose` kullanacaksanız bu değişkenleri kendiniz export
  edin (rootless: `TGAPI_UID=0 TGAPI_GID=0`; rootful:
  `TGAPI_UID=$(id -u) TGAPI_GID=$(id -g)`); compose varsayılanı non-root
  `1000:1000`'dir (image `USER`'ı ile aynı).

### 1) Hazırlık (repo kökünden)

```bash
# .env yoksa: install.sh oluşturur ya da elle kopyalayın; TGAPI_API_KEY'i düzenleyin
cp -n telegram-api/.env.example telegram-api/.env

# Volume dizinleri: docker.sh otomatik mkdir -p yapar (data/sessions, config, files, downloads);
# elle de oluşturabilirsiniz. Host'ta rootful Docker + uid 1000 dışı kullanıcı varsa
# dizinlerin container kullanıcısına yazılabilir olması gerekir (docker.sh rootful'da
# sizin uid/gid'inizi kullanır).
```

- **Telegram API bilgileri:** `telegram-api/config/telegram.env` (container'da
  `/config/telegram.env`) `TG_API_ID` / `TG_API_HASH` içermelidir; örn.
  `cp ~/telegram-user/.env telegram-api/config/telegram.env` + `chmod 600`.
  Alternatif: aynı değerleri `telegram-api/.env`'e ekleyin (gerçek ortam
  değişkeni dosyayı ezer).
- **Hesaplar:** `telegram-api/config/accounts.json` (örnek:
  `config/accounts.example.json`). `session` yolları **container yolları**
  olmalıdır: `/data/sessions/<ad>` (host'ta `telegram-api/data/sessions/<ad>`).
  Mevcut session dosyasını oraya kopyalayın (`chmod 600`); aynı session'ı host
  `run.sh` süreciyle aynı anda açmayın. `accounts.json` artık yalnız elle
  düzenlenmez: çalışan API'de `POST /v1/accounts` ile hesap eklenip
  `POST /v1/accounts/{account}/remove` ile kaldırılabilir; API'nin eklediği
  session'lar `data_dir/sessions` (`/data/sessions/...`) altında oluşur ve
  default hesap kaldırılamaz.
- `.env`, `config/telegram.env`, session dosyaları ve `config/accounts.json`
  image'a **girmez** (`.dockerignore` dışlar; compose bunları volume olarak
  bağlar). `config/telegram.env` git'e de girmez (`.gitignore`).

### 2) Başlatma, izleme, durdurma

```bash
bash docker.sh up -d --build
bash docker.sh logs -f api             # ilk kurulumda /setup?token=... linki burada bir kez yazılır
bash docker.sh ps                      # healthcheck: healthy
curl -s http://127.0.0.1:8099/v1/health | python3 -m json.tool
# Doküman: http://127.0.0.1:8099/docs  (/openapi.json)
bash docker.sh down                    # SIGTERM ile temiz kapanış (stop_grace_period: 30s)
```

`bash docker.sh --help` kısa kullanımı yazar. Doğrudan `docker compose`
kullanıyorsanız rootless'ta `TGAPI_UID=0 TGAPI_GID=0 docker compose up -d
--build`, rootful'da `TGAPI_UID=$(id -u) TGAPI_GID=$(id -g) docker compose
up -d --build` (rootless olmayan, uid 1000 kullanıcıda varsayılan yeterlidir).
Image `USER`'ı her durumda non-root uid/gid 1000'dir; rootless Docker'da
container uid 0 host kullanıcısına map olduğundan bu hosttaki bind-mount
yazma izniyle uyumludur.

Image: `python:3.10-slim` + `ffmpeg`, non-root uid/gid 1000 (`tgapi`),
`uvicorn tgapi.main:app --host 0.0.0.0 --port 8099 --workers 1` (tek worker
zorunlu). Compose ayarları: host portu yalnız `127.0.0.1:8099`, container içi
`0.0.0.0`; `init: true`, `restart: unless-stopped`, `cap_drop: ALL`,
`no-new-privileges:true`; healthcheck Python stdlib `urllib` ile
`http://127.0.0.1:8099/v1/health`. Container içi ortam değerleri:
`TGAPI_HOST=0.0.0.0`, `TGAPI_PORT=8099`, `TGAPI_DATA_DIR=/data`,
`TGAPI_ACCOUNTS_FILE=/config/accounts.json`,
`TGAPI_ALLOWED_ROOTS=/files:/downloads`, `TGAPI_ENV_FILE=/config/telegram.env`.

### 3) Volume'lar ve path sözleşmesi

| Host (repo kökü) | Container | İçerik |
|---|---|---|
| `./telegram-api/data` | `/data` | SQLite (`/data/tgapi.sqlite3`), log, tmp; session'lar `/data/sessions/...` |
| `./telegram-api/config` | `/config` | `accounts.json` (manuel düzenlenir veya API ile `POST /v1/accounts` / `POST /v1/accounts/{account}/remove` güncellenir), `telegram.env` |
| `./telegram-api/files` | `/files` | yüklenecek dosyalar (izinli kök) |
| `./telegram-api/downloads` | `/downloads` | indirilen dosyalar (izinli kök) |

- API'ye gelen `file_path`, `thumbnail` ve `dest_dir` değerleri **container
  yollarıdır**: `/files/...`, `/downloads/...` (izinli kökler
  `/files:/downloads`). Host'taki `telegram-api/files/bolum.mp4` karşılığı
  `/files/bolum.mp4`'tür; `/downloads` altına inen dosya host'ta
  `telegram-api/downloads` altında görünür. Host yolları (`/home/...`) API'ye
  gönderilmez; `PATH_NOT_ALLOWED` döner.
- `accounts.json` `session` yolları container yolları olmalıdır:
  `/data/sessions/<ad>`. Başka bir host dizinini izinli kök yapmak için ek
  volume bağlayıp `TGAPI_ALLOWED_ROOTS`'u güncelleyin.
- Host'taki CLI/MCP `http://127.0.0.1:8099`'a bağlanır; dosya argümanlarında
  yine container yollarını (`/files/...`, `/downloads/...`) gönderir.
- CLI/MCP'yi container içinde çalıştırmak (`.env`'deki `TGAPI_API_KEY`
  compose `env_file` ile gelir; `TGAPI_URL` varsayılanı container içinde de
  `http://127.0.0.1:8099`):

```bash
bash docker.sh exec -T api python -m clients.tgapi_client health
bash docker.sh exec -T api python -m clients.tgapi_client upload --path /files/bolum.mp4 --target me
bash docker.sh exec -T api python -m clients.tgapi_mcp --help
```

---

## Güvenlik

- **Yalnızca localhost:** varsayılan `TGAPI_HOST=127.0.0.1`. Sunucuyu
  `0.0.0.0`'a açmayın; uzaktan erişim gerekiyorsa güvenilir bir tünel/reverse
  proxy + TLS + güçlü anahtar kullanın (v0.1'de TLS yoktur).
- **API anahtarı:** `/v1/*` uçlarının tamamı (health, docs, openapi hariç)
  `X-API-Key: <anahtar>` veya `Authorization: Bearer <anahtar>` ister;
  karşılaştırma sabit zamanlıdır (`compare_digest`). Anahtarı loglara,
  ekran görüntülerine, sohbetlere yazmayın; `.env` ve `config/accounts.json`
  gizli/yerel dosyalardır.
- **İzinli kökler:** `file_path` ve `thumbnail` yolları `Path.resolve()` ile
  çözülür ve `TGAPI_ALLOWED_ROOTS` altındaki köklerden birinin altında değilse
  `PATH_NOT_ALLOWED` döner (sembolik bağlantı/`..` kaçışları çözümlemeden sonra
  değerlendirilir). Varsayılan `~`; bu kurulumda `~` ve `/tmp`.
- **Mesaj silme (bilinçli ve geri alınamaz):** HTTP `DELETE` metodu/uçları
  yoktur; Telegram mesaj silme yalnızca açık `POST /v1/messages/delete`
  çağrısıyla yapılır (`{account?, target, message_id, revoke?}`; `revoke`
  varsayılan `true`). Kanal/süper grupta Telethon `delete_messages(..., revoke=...)`
  semantiği uygulanır; silme geri alınamaz. Webhook silme ucu yoktur
  (`PATCH {"enabled":false}`). Test/örnek akışları kullanıcı istemeden mesaj
  silmez; test mesajları Kaydedilenler'de kalır.
- **Kilitler:** aynı `data_dir` için global `server.lock` (`SERVER_ALREADY_RUNNING`),
  session başına `locks/session-<sha>.lock` (`SESSION_LOCKED`) ve
  `locks/accounts.lock` + süreç içi lock (`accounts.lock` çekişmesinde 503 `INTERNAL`;
  `ACCOUNT_BUSY` yalnız kaldırma temizliği sürerken aynı id ile yeniden eklemede). Kilit dosyaları
  `0600`, dizin `0700`; symlink/non-regular hedefler reddedilir.
- **Login güvenliği:** kod/QR login hesap bazlı `asyncio.Lock` ile serileştirilir;
  kod gönderimi 30 sn cooldown, pending TTL 600 sn, en çok 5 deneme + üstel
  backoff (1..8 sn), QR pending TTL 300 sn + global 16 sınırı; `phone_code_hash`,
  telefon, şifre ve session içeriği yanıtlara/loglara yazılmaz.
- **En az yetki:** yalnızca `test` hesabı ve `me` hedefiyle çalışın; `a`
  hesabını otomasyona açmayın. Telefon numarası yanıtlarda dönmez.
- **Session dosyaları:** Telegram oturumunuzu temsil eder; izinlerini kısıtlayın
  (`chmod 600`), kopyalarını paylaşmayın, aynı session'ı iki süreçte açmayın.
- **Yerel dosya sistemi:** API yalnızca izinli köklerdeki dosyaları okur ve
  `file_path`'i istemciden alır; sunucuyu güvenilmeyen kullanıcılarla
  paylaşmayın.

---

## Hızlı başlangıç

Tam curl örneği (güvenli + `--send` ile gerçek `me` gönderimi):
[`examples/curl/curl_examples.sh`](examples/curl/curl_examples.sh).

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
APP=http://127.0.0.1:8099
# API anahtarını .env'den al (ekrana basmayın)
KEY="$(grep '^TGAPI_API_KEY=' .env | cut -d= -f2-)"
AUTH="X-API-Key: $KEY"
```

### 1) Sağlık ve hesaplar

```bash
curl -s "$APP/v1/health" | jq '{status: .data.status, aes: .data.aes_backend, accounts: .data.accounts}'
curl -s -H "$AUTH" "$APP/v1/accounts" | jq '.data.items[] | {id, label, default}'
curl -s -H "$AUTH" "$APP/v1/accounts/test" | jq '.data | {user_id, premium, dc_id, max_parts, max_file_bytes}'
```

### 2) dry-run hız testi (mesaj GÖNDERİLMEZ)

```bash
truncate -s 32M /tmp/tgapi_dry.bin
JOB="$(curl -s -X POST "$APP/v1/uploads" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"file_path":"/tmp/tgapi_dry.bin","dry_run":true,"concurrency":8,"part_size_kb":512}' | jq -r .data.id)"
curl -s -H "$AUTH" "$APP/v1/jobs/$JOB/wait?timeout_seconds=180" \
  | jq '.data.job.result | {dry_run, bytes, parts, upload_seconds, avg_mb_s}'
rm -f /tmp/tgapi_dry.bin
```

Örnek çıktı: `{"dry_run": true, "bytes": 33554432, "parts": 64, "upload_seconds": 0.7, "avg_mb_s": 46.0}`
(ortam yüküne göre ~10–50 MB/s; kabul eşiği ≥ 5 MB/s).

### 3) Gerçek küçük dosya → `me` (Kaydedilenler)

```bash
printf 'TGAPI hizli baslangic %s\n' "$(date +%s)" > /tmp/tgapi_kucuk.txt
JOB="$(curl -s -X POST "$APP/v1/uploads" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"account":"test","file_path":"/tmp/tgapi_kucuk.txt","target":"me","caption":"TGAPI hizli baslangic","idempotency_key":"hizli-baslangic-001"}' | jq -r .data.id)"
curl -s -H "$AUTH" "$APP/v1/jobs/$JOB/wait?timeout_seconds=120" \
  | jq '.data | {timed_out, status: .job.status, message_id: .job.result.message_id, size_ok: .job.result.verification.size_ok}'
rm -f /tmp/tgapi_kucuk.txt
```

### 4) Metin mesajı → `me`

```bash
JOB="$(curl -s -X POST "$APP/v1/messages" -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"account":"test","target":"me","text":"TGAPI hizli baslangic mesaji","idempotency_key":"hizli-mesaj-001"}' | jq -r .data.id)"
curl -s -H "$AUTH" "$APP/v1/jobs/$JOB/wait?timeout_seconds=60" \
  | jq '.data | {timed_out, status: .job.status, result: .job.result}'
```

### 5) Doğrulama: Kaydedilenler'deki son mesajlar

```bash
curl -s -H "$AUTH" "$APP/v1/messages?chat=me&limit=5" | jq '.data.items[] | {id, text, media: (.media.type)}'
```

### 6) Python istemcisi ile aynı işler

```bash
.venv/bin/python -m clients.tgapi_client health
.venv/bin/python -m clients.tgapi_client accounts
.venv/bin/python -m clients.tgapi_client upload --path /tmp/tgapi_dry.bin --dry-run --wait
.venv/bin/python -m clients.tgapi_client upload --path /tmp/tgapi_kucuk.txt --target me \
    --caption "TGAPI istemci testi" --idempotency-key istemci-001 --wait --json
.venv/bin/python -m clients.tgapi_client send --target me --text "TGAPI istemci mesaji" --wait
.venv/bin/python -m clients.tgapi_client jobs --limit 5
.venv/bin/python -m clients.tgapi_client chats --limit 5
.venv/bin/python -m clients.tgapi_client messages --chat me --limit 5
```

### 7) Örnek betikler

```bash
bash examples/curl/curl_examples.sh                  # güvenli: dry_run + salt okunur + hata örnekleri
bash examples/curl/curl_examples.sh --send           # + `me` hedefine küçük gerçek dosya ve mesaj
.venv/bin/python examples/python/python_client_demo.py
.venv/bin/python examples/python/python_client_demo.py --dry-run-mb 32
.venv/bin/python examples/python/python_client_demo.py --send-small   # GERÇEK: hedef me
.venv/bin/python examples/mcp/mcp_test.py           # MCP stdio duman testi
```

> **Test kuralı:** yalnızca `test` hesabı; gerçek gönderim yalnızca `me`
> (Kaydedilenler); HTTP `DELETE` yoktur ve test akışları bilinçli olarak mesaj
> silmez (mesaj silme yalnızca özel test/onaylı çağrıda `POST /v1/messages/delete`
> ile, geri alınamaz); test dosyaları `/tmp`'de üretilip `rm` ile silinir.
> `--send` / `--send-small` bayrakları gerçek gönderim yapar.

---

## API

Base: `http://127.0.0.1:8099`. Tam şema: [docs/openapi.json](docs/openapi.json)
(sunucudan alınmış; `GET /openapi.json` her zaman güncel sürümü verir;
`/docs` interaktif Swagger UI, "Authorize" ile anahtar girilebilir).

### Zarf

Başarılı (`200`/`201`/`202`):

```json
{"ok": true, "data": { }, "request_id": "req_ab12cd34"}
```

Hata (`4xx`/`5xx`):

```json
{"ok": false,
 "error": {"code": "FILE_NOT_FOUND", "message": "İnsan okur açıklama",
           "retryable": false, "details": {}},
 "request_id": "req_ab12cd34"}
```

`request_id`: `X-Request-ID` isteğinden (güvenli karakterler) veya `req_<8 hex>`
olarak üretilir; yanıt başlığında da döner. Hata ayıklamada bu değeri
`data/server.log` içinde arayın.

### Uçlar

| Metot | Yol | Auth | Açıklama |
|---|---|:---:|---|
| GET | `/v1/health` | — | Sağlık: `status`, `version`, `time`, `uptime_s`, `aes_backend`, `cryptg`, `default_account`, `accounts`, `jobs:{queued,running,done,failed,canceled}` |
| GET | `/v1/accounts` | ✓ | Hesap listesi: `{items:[{id,label,default,session}], count}` |
| POST | `/v1/accounts` | ✓ | **Yeni hesap ekle** (**201**): `{id,label?,session?,api_id?,api_hash?}` → `{id,label,default,session}`; `api_hash` dönmez; session `<data_dir>/sessions` altında; atomik config yazımı |
| GET | `/v1/accounts/{account}` | ✓ | Profil (Telegram'a bağlanır): `{id,label,user_id,first_name,username,premium,dc_id,server,max_parts,max_file_bytes}`; telefon dönmez |
| POST | `/v1/accounts/{account}/remove` | ✓ | **Hesabı kaldır**: `{delete_session?:false}` → `{account,removed,session_deleted}`; default hesap `409 ACCOUNT_DEFAULT`; temizlik sürerken aynı id ile yeniden ekleme `409 ACCOUNT_BUSY`, aynı hesabı tekrar kaldırma `404 ACCOUNT_UNKNOWN` |
| GET | `/v1/accounts/{account}/status` | ✓ | **Canlı durum** (500 üretmez): `{account,configured,default,session_exists,authorized,connected?,reason?,locked?,retry_after_s?}` |
| POST | `/v1/accounts/{account}/login/send-code` | ✓ | Login kodu gönder: `{phone?}` → `{account}` (`phone_code_hash`/telefon **dönmez**); 30 sn cooldown → `429 RATE_LIMITED` |
| POST | `/v1/accounts/{account}/login/verify` | ✓ | Kodu doğrula: `{code,password?}` (2FA) → `{account,authorized:true,user}`; pending TTL 600 sn, ≤5 deneme + backoff |
| POST | `/v1/accounts/{account}/login/qr/start` | ✓ | QR login başlat → `{login_id,url,expires_at?}`; pending TTL 300 sn, global 16 |
| GET | `/v1/accounts/{account}/login/qr/{login_id}` | ✓ | QR durumu: `{login_id,account,status:"pending"|"authorized"|"expired"|"error",url?,user?,error?}` |
| POST | `/v1/accounts/{account}/logout` | ✓ | Telegram `log_out`; pending QR/kod temizlenir, client/session kilidi kapanır → `{account,logged_out:true}` |
| POST | `/v1/uploads` | ✓ | Upload job'ı: yeni iş **202**, idempotent replay **200** (`X-Idempotent-Replay: true`); `data` = job |
| GET | `/v1/jobs` | ✓ | Filtre: `account`, `status`, `kind`, `limit` (1..100, vars. 20), `offset` → `{items, count, total, limit, offset}` (`count`=bu sayfa, `total`=filtre toplamı) |
| GET | `/v1/jobs/{job_id}` | ✓ | Job durumu: `data` = job (`status`, `progress`, `result`, `error`, …) |
| GET | `/v1/jobs/{job_id}/wait` | ✓ | `timeout_seconds` 0..600 (vars. 60); terminal olana kadar bekler → `{job, timed_out}`; süre dolarsa `timed_out:true`, HTTP 200 |
| POST | `/v1/jobs/{job_id}/cancel` | ✓ | `queued` → anında `canceled`; çalışan → uçuştaki parçalar tamamlanır, yeni parça başlamaz, mesaj gönderilmez; terminalse `409 JOB_NOT_CANCELABLE`; `data` = güncel job |
| POST | `/v1/jobs/{job_id}/retry` | ✓ | Yalnızca `failed`/`canceled` → yeni job (**202**, replay **200**); aksi `409 JOB_NOT_RETRYABLE`; `data` = yeni job |
| GET | `/v1/chats` | ✓ | Diyalog listesi: `account`, `limit` (vars. 30), `query` → `{items:[{id,title,type,username,unread,last_message_date}], count}` |
| GET | `/v1/chats/{chat}` | ✓ | Sohbet çözümle: `{id,title,type,username,is_forum?}` |
| POST | `/v1/chats/join` | ✓ | **Sohbete katıl**: `{account?,chat}` (davet linki/`+hash`/`@kullanıcıadı`/ID) → `{joined:true,chat}`; `me` hedefi `400 TARGET_INVALID` |
| POST | `/v1/chats/leave` | ✓ | **Sohbetten ayrıl**: `{account?,chat}` (kanal/süper grup veya legacy grup) → `{left:true,chat}` |
| GET | `/v1/chats/{chat}/participants` | ✓ | **Katılımcılar**: `account`, `limit` 1..200 (vars. 50), `search` → `{participants:[{id,username,first_name,last_name,bot,admin}], count, total}`; legacy grup desteği |
| POST | `/v1/chats/{chat}/invite` | ✓ | **Davet linki**: `{account?,expire_seconds?,usage_limit?,request_needed?}` → `{invite_link,expire_date?,usage_limit?,request_needed}` |
| POST | `/v1/chats/{chat}/topics` | ✓ | **Forum konusu oluştur**: `{account?,title (1..128),icon_color?,icon_emoji_id?}` → `TopicAdminItem`; forum değilse `400 NOT_A_FORUM` |
| PATCH | `/v1/chats/{chat}/topics/{topic_id}` | ✓ | **Forum konusu güncelle**: `{account?,title?,closed?}` (en az biri) → `TopicAdminItem`; yoksa `404 TOPIC_NOT_FOUND` |
| POST | `/v1/chats/{chat}/pin` | ✓ | **Mesaj sabitle/kaldır**: `{account?,message_id,unpin?:false}` → `{chat,message_id,pinned}`; ID aralığı dışı `404 MESSAGE_NOT_FOUND` |
| GET | `/v1/chats/{chat}/topics` | ✓ | **Forum konuları** (salt okunur): `account`, `limit` (1..100, vars. 50), `q` → `{chat:{id,title,type,username,is_forum}, items:[TopicItem], count}`; sohbet forum değilse `400 NOT_A_FORUM` |
| GET | `/v1/chats/{chat}/topics/{topic_id}` | ✓ | **Tek forum konusu** (salt okunur): `topic_id` int ≥ 1, `account` → `{chat, topic: TopicItem}`; yoksa `404 TOPIC_NOT_FOUND` |
| GET | `/v1/messages` | ✓ | Mesaj listesi (salt okunur): **`chat` zorunlu** (`me`/ID/`@kullanıcıadı`), `account`, `limit` (vars. 20), `offset_id`, **`topic`** (forum konu ID'si; yalnız o konunun mesajları, sohbet forum değilse `400 NOT_A_FORUM`) → `{items:[{id,date,sender_id,text,reply_to,media:{type,document:{id,size,name,mime,mime_type,duration,width,height}|null,has_photo}}], count}` |
| POST | `/v1/messages` | ✓ | Metin mesajı job'ı: `{account?, target, text, topic?, parse_mode?:"html"|"md"|null, silent?:false, reply_to_message_id?, idempotency_key?}` → yeni iş **202**, replay **200**; `data` = job |
| POST | `/v1/messages/edit` | ✓ | **Mesaj düzenle** (senkron 200): `{account?,target,message_id,text (1..4096),parse_mode?}` → `{account,chat,message_id,edited:true}`; aynı metin idempotent başarı |
| POST | `/v1/messages/delete` | ✓ | **Mesaj sil** (senkron 200; HTTP `DELETE` yok): `{account?,target,message_id,revoke?:true}` → `{account,chat,message_id,deleted:true,revoke}`; geri alınamaz; `revoke` kanal/süper grupta Telethon semantiği |
| POST | `/v1/messages/react` | ✓ | **Reaction ekle/temizle** (senkron 200): `{account?,target,message_id,emoji?:str|null,big?:false}` → `{account,chat,message_id,reacted,emoji}`; RGI emoji doğrulaması, `null`/boş → temizle |
| GET | `/v1/search` | ✓ | **Mesaj arama** (salt okunur): `q` (zorunlu, 1..200), `account?`, `chat?`, `topic?` (yalnız `chat` ile; forum değilse `400 NOT_A_FORUM`), `limit` 1..100 (vars. 20), `offset_id?` → `{query, scope:{global,chat,topic}, items:[{chat, message}], count}` |
| POST | `/v1/uploads/precheck` | ✓ | **Mükerrer ön kontrol** (senkron, salt okunur, job oluşturmaz): `{account?, target, topic?, caption?, file_path?, hash?, scan_limit?}` → `{exists, matches:[{source,message_id,job_id,date,caption,reasons,document}], scanned, target, topic, file, query}` |
| POST | `/v1/downloads` | ✓ | **İndirme job'ı**: `{account?, message_link? | chat+message_id, dest_dir, filename?, idempotency_key?}` → **202** job (`kind=download`), replay **200**; `dest_dir` izinli kök altında; kaynak yok/çift → 422; geçersiz link `400 LINK_INVALID` |
| POST | `/v1/forward` | ✓ | **İletme (Telegram forward) job'ı**: `{account?, message_link? \| chat+message_id, target, topic?, hide_author?, drop_media_captions?, idempotency_key?}` → **202** job (`kind=forward`), replay **200**; kaynak yok/çift → 422; geçersiz link `400 LINK_INVALID`; `drop_media_captions=true` `hide_author=true` ister (→ 422); hedef çözülemezse `400 TARGET_INVALID` |
| POST | `/v1/forward/bulk` | ✓ | **Toplu forward**: `{account?, target, topic?, hide_author?, drop_media_captions?, messages:[{message_link?\|chat+message_id, idempotency_key?, hide_author?, drop_media_captions?, topic?}] (1..50)}` → **202** `{jobs,count}`; tümü replay ise **200** + `X-Idempotent-Replay: true`; atomik preflight (hata → hiç job yok); öğe override'ları batch'i ezer; etkin `drop_media_captions` için `hide_author` şart |
| POST | `/v1/albums` | ✓ | **Albüm/çoklu dosya job'ı**: `{account?, target, items:[{file_path, caption?, parse_mode?, as?, supports_streaming?, thumbnail?}], topic?, reply_to_message_id?, silent?, part_size_kb?, concurrency?, idempotency_key?}` (1..10 öğe) → **202** job (`kind=album`), replay **200**; aynı sınıf öğeler (tümü video/belge) tek Telegram medya grubu (`grouped=true`), karışık sınıf (video + `.srt`) ayrı ardışık mesajlar (`grouped=false`, `result.groups`; yine tek job); boş `items` / >10 öğe → 422 `VALIDATION_ERROR`; hedef çözülemezse `400 TARGET_INVALID`; yanıt hedefi yoksa job `failed` + `MESSAGE_NOT_FOUND` (404 eşdeğeri, mesaj gönderilmez); **dry-run yok** |
| GET | `/v1/jobs/{job_id}/events` | ✓ | **SSE** (`text/event-stream`): `timeout_seconds` 1..300 (vars. 120); `event: job` (public job JSON), terminalde `event: end` + `{job_id,status}`, süre dolarsa `event: timeout`, `: ping`; job yoksa 404 JSON zarfı |
| GET | `/v1/webhooks` | ✓ | **Webhook listesi** (secret gizli): `{items:[{id,url,events,account,enabled,secret_set:true,created_at,updated_at}], count}` |
| POST | `/v1/webhooks` | ✓ | **Webhook kaydı** (**201**): `{url (http/https), events? (job.done/job.failed/job.canceled; vars. üçü), secret? (>=8; yoksa üretilir), account?, enabled?}` → `data` = webhook + **`secret` düz metin yalnız bu yanıtta** |
| GET | `/v1/webhooks/{webhook_id}` | ✓ | Tek webhook (secret gizli); yoksa `404 NOT_FOUND` |
| PATCH | `/v1/webhooks/{webhook_id}` | ✓ | Güncelle: `{url?, events?, secret?, account?, enabled?}` (en az bir alan; **`enabled:false` = devre dışı**; DELETE ucu yok) |
| POST | `/v1/webhooks/{webhook_id}/test` | ✓ | `webhook.test` olayı ile kayıtlı URL'ye **tek deneme POST** (5 sn timeout); teslim başarısız olsa da **200** `{delivered, status_code, error, duration_ms, event:"webhook.test", delivery_id}` |
| GET | `/v1/webhooks/{webhook_id}/deliveries` | ✓ | Son teslimat kayıtları: `limit` 1..100 (vars. 20) → `{items:[{id,event,job_id,status,attempts,last_status_code,last_error,created_at,delivered_at}], count}` (yeni önce) |

Güncel OpenAPI şemasında **40 yol / 46 HTTP işlemi** vardır (önceki batch
tarihsel olarak 24 yol / 27 işlemdi; Wave 1 +16 yol ekledi: accounts/session 7,
mesaj eylemleri 3, sohbet yönetimi 5, toplu forward 1; ayrıca `/v1/accounts`
POST, topic listesine POST ve topic detayına PATCH eklendi). `/v1/messages`
GET+POST; `/v1/webhooks` GET+POST; `/v1/webhooks/{webhook_id}` GET+PATCH;
`/docs`, `/redoc`, `/openapi.json` doküman uçları ayrıca bulunur. HTTP `DELETE`
metodu yoktur; mesaj silme `POST /v1/messages/delete` ile vardır. Eski uçların
veri şekilleri geriye dönük uyumludur. Toplam yol/işlem sayısı canlı
`GET /openapi.json` ve `docs/openapi.json` ile doğrulanır
(bkz. [Katkı ve test](#katkı-ve-test)).

### Wave 1: hesap oturumu, mesaj eylemleri, sohbet yönetimi, toplu forward

Ayrıntılı sözleşme: [CONTRACT.md §20–§24](CONTRACT.md). Özet:

- **Hesap ekleme/kaldırma:** `POST /v1/accounts` (201; `id` 1..64, `session`
  mutlak ve yalnız `<data_dir>/sessions` altında, yoksa `<data_dir>/sessions/<id>`;
  `api_hash` yanıtta dönmez; `accounts.json` dosya kilidi + atomik yazma).
  `POST /v1/accounts/{account}/remove` (`{delete_session?:false}`; **default
  hesap kaldırılamaz → 409 `ACCOUNT_DEFAULT`**; temizlik sürerken aynı id ile
  ekleme `409 ACCOUNT_BUSY`; `delete_session=true` yalnız gerçek `.session`
  dosyasını siler). `GET /v1/accounts/{account}/status` canlı durum döner
  (bilinmeyen hesapta bile 200: `configured:false`, `reason:"ACCOUNT_UNKNOWN"`;
  500 üretmez).
- **Kod / 2FA login:** `POST .../login/send-code` `{phone?}` → `{account}`;
  **`phone_code_hash` ve telefon yanıtta dönmez**. Hesap bazlı `asyncio.Lock`
  + 30 sn cooldown (`429 RATE_LIMITED`, `retry_after_s`); başarısız deneme de
  cooldown başlatır. `POST .../login/verify` `{code,password?}`: pending TTL
  600 sn, en çok 5 deneme (sonrası `LOGIN_FAILED`, `reason:"too_many_attempts"`),
  hatalı denemede üstel backoff 1..8 sn (`429 RATE_LIMITED`). 2FA gerekiyorsa
  `password` yoksa `400 PASSWORD_REQUIRED`; başarı `{account,authorized:true,user}`.
  Telegram flood/slow-mode beklemeden `429 FLOOD_WAIT` döner.
- **QR login:** `POST .../login/qr/start` → `{login_id:"qr_...",url,expires_at?}`
  (aynı hesabın önceki pending QR'ı iptal; pending TTL 300 sn; global en fazla 16
  pending). `GET .../login/qr/{login_id}` durum: `pending|authorized|expired|error`;
  `url` yalnız pending, `user` yalnız authorized döner; bilinmeyen `login_id`
  `404 NOT_FOUND`. 2FA gerektiren QR `status:"error"`.
- **Logout:** `POST .../logout` → `log_out()`; pending QR/kod/cooldown temizlenir,
  client kapatılır, session kilidi bırakılır → `{account,logged_out:true}`.
- **Mesaj eylemleri (senkron 200):** `POST /v1/messages/edit` (aynı metin
  idempotent başarı; geçersiz parse → 422), `POST /v1/messages/delete` (`revoke`
  varsayılan true; **geri alınamaz**; HTTP `DELETE` yok; kanal/süper grupta
  Telethon revoke semantiği), `POST /v1/messages/react` (RGI emoji doğrulaması:
  tek emoji/keycap/bayrak/UTS #51 RGI ZWJ; `emoji:null`/boş → reaction temizleme;
  geçersiz emoji RPC'siz 422). `message_id` 1..2147483647 dışı RPC'siz
  `404 MESSAGE_NOT_FOUND`.
- **Sohbet yönetimi:** `POST /v1/chats/join` (davet linki/`+hash` → ImportChatInvite;
  diğerleri yalnız kanal/süper grup → JoinChannel; zaten üye idempotent),
  `POST /v1/chats/leave` (legacy grupta DeleteChatUser, kanalda LeaveChannel),
  `GET /v1/chats/{chat}/participants` (`limit` 1..200 vars. 50, `search?`;
  legacy grupta yerel filtre), `POST /v1/chats/{chat}/invite`
  (`expire_seconds?`/`usage_limit?`/`request_needed?`), `POST .../pin`
  (`unpin`), forum `POST .../topics` + `PATCH .../topics/{topic_id}`
  (`title?`/`closed?` en az biri). **`me`/`self` hedefi admin uçlarında
  desteklenmez → `400 TARGET_INVALID`**; kullanıcı hedefi join/leave/participants
  için `400 TARGET_INVALID`.
- **Toplu forward:** `POST /v1/forward/bulk` 1..50 öğe; her öğe tekil forward
  ile aynı `kind=forward` job'ı/hash'i üretir (`idempotency_key` öğe bazlı,
  kapsam `(account,"forward",key)`); öğe override'ları `hide_author`,
  `drop_media_captions`, `topic` batch değerini ezer; etkin
  `drop_media_captions=true` için etkin `hide_author=true` şart. **Atomik
  preflight** tüm kaynak/hedef/idempotency doğrulamasını job oluşturmadan yapar
  (hata → hiç job yok; batch içi aynı key farklı istek → 409
  `IDEMPOTENCY_CONFLICT`). Tümü replay ise hedef çözülmez ve **200** +
  `X-Idempotent-Replay: true`; aksi **202** `data:{jobs,count}`; job'lar tek
  transaction'da yazılır, yalnız yeniler worker'a teslim edilir.
- **Kilitler / `ACCOUNT_BUSY`:** global `server.lock` (aynı `data_dir`'da ikinci
  süreç `SERVER_ALREADY_RUNNING`), session başına `session-<sha>.lock`
  (`SESSION_LOCKED`), `accounts.lock`; hesap kaldırma temizliği sürerken aynı id
  ile ekleme `409 ACCOUNT_BUSY`.

### `POST /v1/uploads` gövdesi

```json
{
  "account": "test",                 // opsiyonel; varsayılan hesap
  "file_path": "/tmp/bolum.mkv",     // zorunlu; mutlak; izinli kök altında
  "target": "me",                    // dry_run=true değilse ZORUNLU; "me" | sayısal ID | "@kullaniciadi"
  "topic": 513,                      // opsiyonel int (forum konusu; target ile birlikte)
  "caption": "başlık",               // opsiyonel string (varsayılan "")
  "parse_mode": null,                // "html" | "md" | null
  "as": "auto",                      // "auto" | "video" | "document"
  "supports_streaming": true,
  "thumbnail": "auto",               // "auto" | "none" | "/abs/kapak.jpg"
  "concurrency": 8,                  // 1..32; yoksa TGAPI_DEFAULT_CONCURRENCY (8)
  "part_size_kb": 512,               // 128 | 256 | 512
  "dry_run": false,                  // true ise mesaj gönderilmez; target/topic yok sayılır
  "idempotency_key": "abc123",       // opsiyonel 1..128 karakter
  "reply_to_message_id": 450,        // opsiyonel: dosyayı bu mesaja yanıt olarak gönder
  "precheck": true                   // opsiyonel: eşleşme varsa 409 DUPLICATE_UPLOAD (job yok)
}
```

- `as=auto`: video uzantısı (`.mp4 .mkv .mov .webm .m4v .avi`) **ve** `ffprobe`
  başarılıysa video attribute + kapak; değilse doküman. `as=video`: `ffprobe`
  zorunlu, başarısızsa senkron `400 VIDEO_METADATA_FAILED`. `as=document`:
  video attribute yok.
- `thumbnail=auto`: **yalnızca video için** 1. sn'den 320px JPG (`ffmpeg`), başarısızsa
  kapaksız devam. `none`: kapak yok. Açık JPG yolu: izinli kök altında olmalı; **video
  olmayan öğede de doğrulanır ve Telethon medyasına eklenir (yok sayılmaz).** Otomatik
  kapak üretimi yalnız video içindir.
- `topic` verilirse `target` zorunludur; `reply_to=topic` kullanılır.
- `file_path` doğrulama: `resolve()` sonrası izinli kök dışındaysa
  `PATH_NOT_ALLOWED` (403); yoksa `FILE_NOT_FOUND` (400); dizin/boş dosya →
  `VALIDATION_ERROR` (422).
- Boyut: `part_count = ceil(size / (part_size_kb*1024))`; `part_count > max_parts`
  → `FILE_TOO_LARGE` (400; mesajda hesap tipi, maksimum bayt ve parça sayısı).
- `idempotency_key`: kapsam `(account, kind, key)`; aynı anahtar + aynı normalize
  gövde → mevcut job (200 + `X-Idempotent-Replay: true`); farklı gövde → 409
  `IDEMPOTENCY_CONFLICT`. `request_hash`: varsayılanlar doldurulduktan sonraki
  normalize gövdenin SHA-256'sı. `reply_to_message_id` ve `precheck` hash'e
  dahildir.
- `precheck:true`: `dry_run=false` iken job oluşturulmadan önce
  `POST /v1/uploads/precheck` kontrolü çalışır; eşleşme varsa **409
  `DUPLICATE_UPLOAD`** (`details.matches`, `details.scanned`) döner, job
  oluşmaz. `dry_run=true` iken `precheck` yok sayılır. Ayrıntı:
  [Mükerrer ön kontrol](#mükerrer-ön-kontrol-precheck).
- `reply_to_message_id`: verilirse dosya o mesaja yanıt olarak gönderilir
  (`target` zorunlu; forum'da `topic` ile birlikte `top_msg_id` kurulur).
  Ayrıntı: [Yanıt (reply)](#yanıt-reply).

### Job nesnesi

```json
{
  "id": "job_1a2b3c4d5e6f",
  "kind": "upload",                  // "upload" | "send_message" | "download" | "forward" | "album"
  "account": "test",
  "status": "running",               // queued | running | uploading | downloading | sending | done | failed | canceled
  "created_at": "2026-12-16T01:00:00Z",
  "started_at": "2026-12-16T01:00:01Z",
  "finished_at": null,
  "idempotency_key": "abc123",
  "request": { "file_path": "/tmp/...", "target": "me", "dry_run": false, "...": "..." },
  "progress": {
    "bytes_done": 0, "bytes_total": 67108864, "percent": 0.0,
    "speed_mb_s": 0.0, "parts_done": 0, "parts_total": 128,
    "in_flight": 8, "elapsed_s": 0.0, "flood_waits": 0, "retries": 0
  },
  "result": null,
  "error": null
}
```

`progress` upload dışı işlerde de bulunur (sıfır/`null` alanlarla). `error`
terminal `failed`/`canceled` durumda `{code, message, retryable}`; `result`
terminal `done` durumda doludur.

**Upload sonucu** (`done`, `dry_run=false`):

```json
{"message_id": 444, "chat_id": -1003910636325, "topic": 513,
 "document": {"id": 123, "size": 67108864, "mime_type": "video/x-matroska", "name": "bolum.mkv",
              "has_video_attribute": true, "has_thumbnail": true,
              "duration": 3356.0, "width": 1280, "height": 720},
 "local_size": 67108864,
 "file_sha256": "64-hex-sha256",
 "reply_to": {"reply_to_msg_id": 450, "reply_to_top_id": null},
 "reply_to_message_id": 450,
 "verification": {"size_ok": true, "remote_size": 67108864, "topic_ok": null,
                  "reply_to": {"reply_to_msg_id": 450, "reply_to_top_id": null},
                  "reply_to_ok": true,
                  "duration": 3356.0, "width": 1280, "height": 720,
                  "local_sha256": "64-hex-sha256"},
 "upload_seconds": 3.4, "send_seconds": 0.2, "total_seconds": 3.6, "avg_mb_s": 18.5,
 "flood_waits": 0, "retries": 0}
```

`file_sha256` / `verification.local_sha256`: yüklenen yerel dosyanın SHA-256'sı
(64 hex); `upload_hashes` defterine yazılır → sonraki `precheck` hash eşleşmesi.
`duration`/`width`/`height`: video/ses attribute'undan (yoksa `null`); `verification`
içinde de aynı değerler döner. `reply_to_ok`: yalnız `reply_to_message_id`
verildiyse `true`/`false`, verilmediyse `null` (eklenmeyebilir).

`topic` verilmediyse `topic:null`, `topic_ok:null`. `topic_ok`: `reply_to_top_id ==
topic` veya `reply_to_msg_id == topic` ise `true`; alanlar yoksa `null`;
uyuşmuyorsa `false` (iş yine `done`; `verification.topic_warning` eklenebilir).

**Dry-run sonucu:** `{"dry_run": true, "file_id": ..., "parts": 128, "bytes": 67108864,
"upload_seconds": ..., "avg_mb_s": ..., "flood_waits": ..., "retries": ...}` —
mesaj gönderilmez.

**`send_message` sonucu:** `{"message_id": 445, "chat_id": ..., "topic": null,
"date": "ISO", "reply_to": {...}|null, "reply_to_message_id": 450}` —
`reply_to_message_id` yalnız istekte verildiyse echo edilir; `reply_to`
`{reply_to_msg_id, reply_to_top_id}` biçimindedir.

### Örnek: hata zarfı

```json
{"ok": false,
 "error": {"code": "PATH_NOT_ALLOWED",
           "message": "file_path izinli kök dizinlerin dışında: /etc/passwd",
           "retryable": false,
           "details": {"allowed_roots": ["/home/claudecodexsever", "/tmp"]}},
 "request_id": "req_a20ccac7"}
```

---

## Forum konuları (topics)

Telegram **forum gruplarında** konuları listelemek, tek bir konuyu görmek ve
yalnızca bir konunun mesajlarını okumak için salt okunur GET uçları. Sürüm
`0.1.0` kalır; mevcut GET uçlarının veri şekilleri değişmez. Wave 1'de ayrıca
konu oluşturma (`POST /v1/chats/{chat}/topics`) ve güncelleme
(`PATCH /v1/chats/{chat}/topics/{topic_id}` — başlık/kapalı durumu) eklendi;
bunlar sohbet yönetimi uçlarıdır (bkz. [Wave 1](#wave-1-hesap-oturumu-mesaj-eylemleri-sohbet-yönetimi-toplu-forward)).

### Ne işe yarar?

- **Konu listesi:** `GET /v1/chats/{chat}/topics` — forum grubunun konuları
  (`id`, `title`, `top_message`, `unread_count`, `closed`, `pinned`, `hidden`,
  `date`, `icon_color`). `q` ile konu başlığında arama, `limit` (1..100,
  vars. 50) ile sayfa boyutu.
- **Tek konu:** `GET /v1/chats/{chat}/topics/{topic_id}` — `{chat, topic}`.
- **Konuya göre mesaj:** `GET /v1/messages?chat=...&topic=ID&limit=...` —
  yalnız o konunun mesajları; `topic` yoksa davranış eskisi gibi.
- **Konuya gönderim (mevcut yazma uçları):** `POST /v1/messages` ve
  `POST /v1/uploads` gövdesinde `topic` alanı `reply_to=topic` olarak
  kullanılır (`topic` verildiğinde `target` zorunlu; `dry_run=true` iken yok
  sayılır). **Test kuralı:** gruplara mesaj GÖNDERMEYİN; gerçek gönderim
  yalnızca `me` hedefine. `GET .../topics` ve `GET .../topics/{id}` salt
  okunurdur, mesaj göndermez/silmez; `POST .../topics` ve `PATCH
  .../topics/{topic_id}` forum yönetimi içindir (HTTP `DELETE` yoktur).

**Topic ID = mesajlardaki `reply_to`:** bir konuya ait mesajların `reply_to`
alanı konuyu gösterir (`{"reply_to_msg_id": 154, "reply_to_top_id": null}`
veya `reply_to_top_id`). Konu ID'si konu listesindeki `id`'dir (örn. Sezon 06
→ 154, Sezon 07 → 180). Akış: **listele → bir konu seç → `messages?topic=`
ile oku** (veya bilinçliyse gönderimde `topic` ver).

### Uçlar ve veri şekilleri

`GET /v1/chats/{chat}/topics?account=&limit=50&q=`

```json
{"ok": true,
 "data": {"chat": {"id": -1003930719892,
                   "title": "Regular Show (Sürekli Dizi) | Türkçe Dublaj",
                   "type": "supergroup", "username": null, "is_forum": true},
          "items": [{"id": 180, "title": "🎬 Sezon 07", "top_message": 256,
                     "unread_count": 0, "closed": false, "pinned": false,
                     "hidden": false, "date": "2026-10-01T05:44:36Z",
                     "icon_color": 9367192}],
          "count": 8},
 "request_id": "req_..."}
```

- `chat` mevcut kuralla çözümlenir (sayısal ID, `@kullanıcıadı`, `me`).
  Forum grubu değilse **400 `NOT_A_FORUM`** (`retryable=false`).
- `items`: Telegram'ın döndürdüğü sıra; `ForumTopicDeleted` öğeleri atlanır.
  **General (id=1)** listede yer alabilir (Telegram sırasında sonda);
  `count` Telegram'ın toplam sayısıdır → `len(items) != count` olabilir
  (ör. 9 öğe, `count=8`).
- `GET /v1/chats/{chat}/topics/{topic_id}` → `data: {chat, topic}`; konu
  bulunamazsa **404 `TOPIC_NOT_FOUND`** (`retryable=false`).
- `GET /v1/messages?chat=...&topic=ID` → mevcut `{items, count}` şekli aynen;
  sohbet forum değilse **400 `NOT_A_FORUM`**; `topic` verilmezse eski davranış.
- **Sınırlar:** topic listesi Telegram üyeliğine/iznine bağlıdır; erişilemeyen
  grupta uygun hata döner. `a` hesabıyla test EDİLMEMİŞTİR (testler yalnızca
  `test` hesabı); `me` forum grubu değildir (`NOT_A_FORUM`). HTTP `DELETE`
  metodu yoktur; test akışları bilinçli mesaj silmez (mesaj silme yalnız
  `POST /v1/messages/delete`, geri alınamaz).

### curl (salt okunur)

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
export TGAPI_API_KEY="$(grep '^TGAPI_API_KEY=' .env | cut -d= -f2-)"
B=http://127.0.0.1:8099

# Konu listesi (Regular Show; 9 öğe: General + 8 sezon; count=8)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/chats/-1003930719892/topics?limit=10" | python3 -m json.tool
# Başlıkta arama
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/chats/-1003930719892/topics?q=Sezon%2007" | python3 -m json.tool
# Tek konu (id=180 → "🎬 Sezon 07", top_message=256)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/chats/-1003930719892/topics/180" | python3 -m json.tool
# O konunun mesajları (Sezon 06 → topic=154; id'ler 255, 254, 179…)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/messages?chat=-1003930719892&topic=154&limit=3" | python3 -m json.tool
# İkinci forum grubu (Adventure Time; 13 öğe, count=12)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/chats/-1004499591562/topics?limit=100" | python3 -m json.tool
# Hata örnekleri: me forum değil → 400 NOT_A_FORUM; olmayan konu → 404 TOPIC_NOT_FOUND
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/chats/me/topics"
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/chats/-1003930719892/topics/999999"
```

### CLI (`python -m clients.tgapi_client`)

```bash
# İnsan çıktısı: tablo (ID, BAŞLIK, TOP_MSG, OKUNMAMIŞ, DURUM: kapalı/sabit/gizli)
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --limit 3
# Tek konu detayı
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --topic-id 180
# Başlıkta arama + tek satır JSON zarf (stdout temiz; betik/ajan için)
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --q "Sezon 07" --json
# Adventure Time tüm konular (limit 100)
.venv/bin/python -m clients.tgapi_client topics --chat -1004499591562 --limit 100 --json
# O konunun mesajları
.venv/bin/python -m clients.tgapi_client messages --chat -1003930719892 --topic 154 --limit 3
# Hatalar: me → NOT_A_FORUM (çıkış 1); 999999 → TOPIC_NOT_FOUND (çıkış 1)
.venv/bin/python -m clients.tgapi_client topics --chat me
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --topic-id 999999 --json
```

- `topics --json` (ve `--topic-id` ile) diğer komutlarla aynı zarfı yazar:
  başarı `{"ok":true,"data":...,"request_id":...}`, hata
  `{"ok":false,"error":{...},"request_id":...}` — stdout yalnızca JSON.
- `--json` yokken `topics` okunaklı tablo/detay yazar; `--topic-id` tek konu
  detayı. Çıkış kodları: 0 başarılı, 1 API/ağ hatası, 2 kullanım hatası.

### MCP (`python -m clients.tgapi_mcp`)

| Araç | Örnek girdi | Dönen `data` |
|---|---|---|
| `tg_list_topics` | `{"chat": "-1003930719892", "limit": 3}` | `{chat, items, count}` |
| `tg_get_messages` | `{"chat": "-1003930719892", "topic": 154, "limit": 3}` | `{items, count}` (yalnız o konu) |

- `tg_list_topics` (`chat` zorunlu; `account?`, `limit?` 1..100, `q?`):
  salt okunur konu listesi. `chat=me` → `isError:true` + `NOT_A_FORUM`;
  `chat` eksik/geçersiz → `isError:true` + `VALIDATION_ERROR`.
- `tg_get_messages`'a `topic?` (int) eklendi; verilirse yalnız o konunun
  mesajları döner; sohbet forum değilse `isError:true` + `NOT_A_FORUM`.
  Gönderim araçlarında (`tg_send_message`, `tg_upload_file`) `topic` zaten
  vardı; **testlerde gruplara göndermeyin**, hedef `me` olsun.
- Hata semantiği aynı: API/doğrulama hatası `isError:true`; `tg_list_topics`
  başarılı → `isError:false` + içerik JSON zarfı (`ok:true, data, request_id`).

### Test kuralları (topic)

- Yalnızca **salt okunur** çağrılar: `topics`, `topics/{id}`, `messages?topic=`.
- Test forum grupları: `-1003930719892` (Regular Show) ve `-1004499591562`
  (Adventure Time); `-1004394009245` forum değil (`NOT_A_FORUM` örneği).
- Gruplara mesaj **GÖNDERİLMEZ**; `me` forum değildir; `a` hesabı kullanılmaz;
  HTTP `DELETE` yoktur ve bu testler mesaj silmez (silme yalnız bilinçli
  `POST /v1/messages/delete`).
- Doğrulama: `.venv/bin/python examples/mcp/mcp_test.py` (**68 kontrol**; 46 araç +
  topic/arama/precheck okuma + `NOT_A_FORUM`/`VALIDATION_ERROR` hata yolları)
  ve `examples/curl/curl_examples.sh` (salt okunur topic/arama/precheck bölümleri).

---

## Arama (search)

`GET /v1/search` — tüm sohbetlerde, tek bir sohbette veya bir forum konusunda
**salt okunur** mesaj arar; mesaj göndermez/silmez. Bulunan mesajın `id`'si
[yanıt](#yanıt-reply) (`reply_to_message_id`), [indirme](#indirme-downloads) veya
[precheck](#mükerrer-ön-kontrol-precheck) için kullanılabilir.

| Parametre | Zorunlu | Açıklama |
|---|:---:|---|
| `q` | ✓ | Arama metni, 1..200 karakter; boş → `422 VALIDATION_ERROR` |
| `account` | — | Hesap ID'si (varsayılan hesap) |
| `chat` | — | `me`, sayısal ID veya `@kullanıcıadı`; **verilmezse tüm sohbetlerde** (global) arar |
| `topic` | — | Forum konu ID'si (int ≥ 1); **yalnız `chat` ile**; `chat` forum grubu değilse `400 NOT_A_FORUM`; `chat` yokken → `422` |
| `limit` | — | 1..100 (varsayılan 20) |
| `offset_id` | — | int ≥ 0; yalnız `chat` aramasında anlamlı (bu mesaj ID'sinden daha eski sonuçlar) |

Yanıt `data`:

```json
{"query": "Eileen",
 "scope": {"global": false,
           "chat": {"id": -1003930719892, "title": "Regular Show", "type": "supergroup",
                    "username": null, "is_forum": true},
           "topic": 180},
 "items": [{"chat": {"id": -1003930719892, "title": "Regular Show", "type": "supergroup",
                     "username": null},
            "message": {"id": 256, "date": "2026-10-01T15:04:28Z", "sender_id": 123,
                        "text": "🎬 Regular Show - S07E14: The Eileen Plan\n🇹🇷 Türkçe Dublaj | 1080p/720p",
                        "reply_to": {"reply_to_msg_id": 180, "reply_to_top_id": 180},
                        "media": {"type": "video", "document": {"id": 590, "name": "…",
                                  "size": 130249653, "mime": "video/mp4",
                                  "duration": 3356.0, "width": 1280, "height": 720}}}}],
 "count": 1}
```

- **Global arama** (`chat` yok): Telegram global araması; her öğe için sohbet
  bilgisi çözülür (`scope.global=true`, `scope.chat=null`, `scope.topic=null`).
- **Sohbet araması** (`chat` var): `scope.global=false`, `scope.chat` = sohbet
  özeti; `message` öğeleri `GET /v1/messages` ile aynı `MessageItem` şeklindedir.
- **Forum konusu araması** (`chat`+`topic`): forum grubunda o konuya daraltılır.
  Bu kurulumda konu araması, konunun **son 200 mesajı** üzerinde yerel `q`
  filtresiyle yapılır (sözleşme §13'ün izin verdiği geri düşüş); bu nedenle
  konunun en eski (200'den fazla gerideki) mesajları sonuçta görünmeyebilir.
- Hatalar: `q` boş/uzun → `422 VALIDATION_ERROR`; `topic` `chat`'siz → `422`;
  forum olmayan sohbet + `topic` → `400 NOT_A_FORUM`; bilinmeyen hesap →
  `404 ACCOUNT_UNKNOWN`; anahtarsız → `401 UNAUTHORIZED`.
- **Sınırlar:** salt okunur; `q` 1..200 karakter; `limit` 1..100; sonuç sırası
  Telegram'ın döndürdüğü sıradır; `a` hesabı test edilmedi; gruplara mesaj
  gönderilmez.

```bash
# curl — global arama (tüm sohbetler)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/search?q=Regular%20Show&limit=3" | python3 -m json.tool
# Forum konusunda arama (Regular Show / Sezon 07; msg 256 beklenir)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/search?q=Eileen&chat=-1003930719892&topic=180&limit=5" | python3 -m json.tool
# Sohbette arama
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/search?q=TGAPI&chat=me&limit=3" | python3 -m json.tool
```

```bash
# CLI — insan çıktısı (sohbet + mesaj özeti) veya --json zarf
.venv/bin/python -m clients.tgapi_client search --q "Regular Show" --limit 3
.venv/bin/python -m clients.tgapi_client search --q Eileen --chat -1003930719892 --topic 180 --json
.venv/bin/python -m clients.tgapi_client search --q "Regular Show" --chat -1003930719892 --limit 5 --offset-id 256
# Hatalar: boş q / topic'siz chat → çıkış 2 (kullanım); API 422/400 → çıkış 1
.venv/bin/python -m clients.tgapi_client search --q ""
```

```jsonc
// MCP — tg_search (salt okunur; 46 araçtan biri)
{"name": "tg_search", "arguments": {"q": "Regular Show", "limit": 2}}
{"name": "tg_search", "arguments": {"q": "Eileen", "chat": "-1003930719892", "topic": 180, "limit": 5}}
// → isError:false, data: {query, scope, items:[{chat, message}], count}
// q boş → isError:true + VALIDATION_ERROR
```

**Örnek akış — arama ile bölüm bul → mesaja yanıt:** `tg_search`/`search` ile
bölüm mesajını bulun (`message.id`), sonra `tg_send_message`/`send --reply-to ID`
veya `tg_upload_file`/`upload --reply-to ID` ile o mesaja yanıt verin
([Yanıt (reply)](#yanıt-reply)).

---

## Mükerrer ön kontrol (precheck)

Aynı bölümün/dosyanın gruba ikinci kez yüklenmesini önlemek için **salt okunur**
ön kontrol. İki kullanım:

1. `POST /v1/uploads/precheck` — senkron, salt okunur, **job oluşturmaz**;
   eşleşmeleri ve nedenlerini raporlar.
2. `POST /v1/uploads` gövdesinde `precheck:true` — `dry_run=false` iken job
   oluşturulmadan önce aynı kontrol çalışır; eşleşme varsa **409
   `DUPLICATE_UPLOAD`** döner, **job oluşmaz**. `dry_run=true` iken yok sayılır.

İstek gövdesi (`POST /v1/uploads/precheck`):

```json
{"account": "test", "target": "-1003930719892", "topic": 180,
 "caption": "🎬 Regular Show - S07E14: The Eileen Plan\n🇹🇷 Türkçe Dublaj | 1080p/720p",
 "file_path": "/tmp/bolum.mp4", "hash": null, "scan_limit": 100}
```

- `target` zorunlu (`me` / sayısal ID / `@kullanıcıadı`); `topic?` (forum
  grubu değilse `400 NOT_A_FORUM`); `caption?`; `file_path?` (mutlak, izinli
  kök; varsa `name`/`size`/`sha256` hesaplanır; yoksa `400 FILE_NOT_FOUND`);
  `hash?` (SHA-256 hex; `file_path` ile birlikteyse **dosyanın hash'i** esas
  alınır; geçersiz biçim → `422 VALIDATION_ERROR`); `scan_limit` 1..200
  (vars. 100).
- **Telegram taraması:** hedefte (topic varsa o konuda) son `scan_limit` mesaj
  taranır. Eşleşme nedenleri:
  - `caption`: caption (trim + satır sonu/çoklu boşluk normalize) mesaj
    metniyle birebir eşleşir;
  - `size`: `file_path` boyutu, mesajdaki belge boyutuna eşit;
  - `name`: `file_path` dosya adı, belge adına eşit (boyut da eşitse
    `name`+`size` birlikte).
- **Yerel hash defteri:** API üzerinden tamamlanan upload job'ları
  `upload_hashes` tablosuna yazılır (`sha256, account, target, topic, job_id,
  message_id, file_name, size, caption, created_at`). `file_path`/`hash`
  verildiyse aynı `account+target+topic` kapsamında SHA-256 eşleşmesi
  `reasons:["hash"]`, `source:"uploads"` ile raporlanır (eski, hash'i kayıtlı
  olmayan mesajlar yalnız caption/size/name ile yakalanır).

Yanıt `data`:

```json
{"exists": true,
 "matches": [{"source": "telegram", "message_id": 256, "job_id": null,
              "date": "2026-10-01T15:04:28Z",
              "caption": "🎬 Regular Show - S07E14: The Eileen Plan\n🇹🇷 Türkçe Dublaj | 1080p/720p",
              "reasons": ["caption"],
              "document": {"id": 590, "name": "…", "size": 130249653, "mime": "video/mp4",
                           "duration": 3356.0, "width": 1280, "height": 720}}],
 "scanned": {"telegram_messages": 100, "local_uploads": 12},
 "target": {"id": -1003930719892, "title": "Regular Show", "type": "supergroup", "is_forum": true},
 "topic": 180,
 "file": {"path": "/tmp/bolum.mp4", "name": "bolum.mp4", "size": 123, "sha256": "…"},
 "query": {"caption": "…", "hash": null}}
```

`matches` en yeni önce sıralanır; `exists = len(matches) > 0`; `file` yoksa
`null`. Salt okunur; mesaj göndermez; `me` ve gruplar taranabilir.

**`precheck:true` + 409 örneği:**

```bash
# Aynı caption + aynı dosyayla upload (job oluşmaz; 409 DUPLICATE_UPLOAD)
curl -s -X POST "$B/v1/uploads" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"file_path":"/tmp/bolum.mp4","target":"-1003930719892","topic":180,
       "caption":"🎬 Regular Show - S07E14: The Eileen Plan\n🇹🇷 Türkçe Dublaj | 1080p/720p",
       "precheck":true}'
# → HTTP 409:
# {"ok":false,"error":{"code":"DUPLICATE_UPLOAD","message":"…","retryable":false,
#   "details":{"matches":[…],"scanned":{"telegram_messages":100,"local_uploads":12}}},
#  "request_id":"req_…"}
```

- Hatalar: `DUPLICATE_UPLOAD` (409, `retryable=false`; `details.matches`,
  `details.scanned`); `FILE_NOT_FOUND` (400); `NOT_A_FORUM` (400); geçersiz
  `hash`/`scan_limit`/`target` yok → `422 VALIDATION_ERROR`; `PATH_NOT_ALLOWED`
  (403). `precheck:true` + `target` yok → `TARGET_INVALID`/`422` (dry_run
  değilse `target` zaten zorunlu).
- **Sınırlar:** tarama yalnız son `scan_limit` (en çok 200) mesaj; `file_path`
  verilmezse yalnız caption/hash ile bakılır; hash eşleşmesi yalnız API'den
  geçmiş upload'ları kapsar; `caption` normalize edilir (birebir eşleşme,
  bulanık eşleşme yok); salt okunur, `a` hesabı yok; testte gruplara mesaj
  gönderilmez. `file_path`/`hash` yoksa eşleşme yalnız caption/size/name'e
  dayanır.

```bash
# curl — önce msg 256 caption'ını al, sonra precheck (dosya farklı → caption eşleşmesi)
CAP="$(curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "$B/v1/messages?chat=-1003930719892&topic=180&limit=1" | \
  python3 -c 'import json,sys; d=json.load(sys.stdin)["data"]; print(d["items"][0]["text"])')"
printf 'ornek dosya\n' > /tmp/tgapi_precheck_ornek.bin
python3 - "$CAP" <<'PY' > /tmp/tgapi_precheck_body.json
import json,sys
print(json.dumps({"target":"-1003930719892","topic":180,"caption":sys.argv[1],
                  "file_path":"/tmp/tgapi_precheck_ornek.bin","scan_limit":100}, ensure_ascii=False))
PY
curl -s -X POST "$B/v1/uploads/precheck" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' --data-binary @/tmp/tgapi_precheck_body.json | python3 -m json.tool
```

```bash
# CLI — okunaklı eşleşme raporu veya --json zarf
.venv/bin/python -m clients.tgapi_client precheck \
  --path /tmp/tgapi_precheck_ornek.bin --target -1003930719892 --topic 180 \
  --caption "🎬 Regular Show - S07E14: The Eileen Plan
🇹🇷 Türkçe Dublaj | 1080p/720p"
# yanlış caption → exists=false; me + olmayan caption → false
.venv/bin/python -m clients.tgapi_client precheck --path /tmp/tgapi_precheck_ornek.bin --target me --caption "olmayan"
# upload: precheck + reply birlikte (eşleşmede 409 → çıkış 1, hata zarfı)
.venv/bin/python -m clients.tgapi_client upload --path /tmp/kucuk.bin --target me --precheck --wait
```

```jsonc
// MCP — tg_precheck_upload (salt okunur) ve tg_upload_file(precheck=true)
{"name": "tg_precheck_upload", "arguments": {
  "file_path": "/tmp/tgapi_precheck_ornek.bin", "target": "-1003930719892",
  "topic": 180, "caption": "…", "scan_limit": 100}}
// → isError:false, data: {exists:true, matches:[…], scanned:{…}, file:{…sha256}, …}
{"name": "tg_upload_file", "arguments": {
  "file_path": "/tmp/kucuk.bin", "target": "me", "precheck": true}}
// Eşleşme varsa API 409 DUPLICATE_UPLOAD → isError:true + details.matches + hint
```

---

## İndirme (downloads)

`POST /v1/downloads` — bir Telegram mesajındaki medya/dosyayı sunucudaki
`dest_dir` dizinine **indirir** (async job, `kind="download"`, yeni durum
`downloading`). Telegram'dan **silme yapmaz**; yalnız okur ve yerel diske yazar.

İstek gövdesi:

```json
{"account": "test",
 "message_link": "https://t.me/c/3930719892/256",
 "chat": null, "message_id": null,
 "dest_dir": "/tmp/indirilenler", "filename": null,
 "idempotency_key": null}
```

- Kaynak: **ya** `message_link` **ya** `chat` + `message_id` (ikisi birlikte →
  `422`; ikisi de yok → `422`). `message_link` biçimleri:
  `https://t.me/c/<internal_id>/<msg_id>` → `chat=-100<internal_id>`;
  `https://t.me/c/<internal_id>/<topic_id>/<msg_id>` → aynı sohbet, `msg_id`
  son sayı; `https://t.me/<username>/<msg_id>` → `@username`;
  `https://t.me/<username>/<topic_id>/<msg_id>` → `msg_id` son sayı. `http://`
  ve şemasız `t.me/...` kabul; diğerleri **`400 LINK_INVALID`**.
  `chat`+`message_id` mevcut `resolve_entity` + `get_messages(ids=[message_id])`
  ile çözülür.
- `dest_dir` zorunlu, mutlak, izinli kök altında; yoksa oluşturulur; dosya
  ise `400 DEST_INVALID`; izin dışıysa `403 PATH_NOT_ALLOWED`.
- `filename?` güvenli tek dosya adı (yol ayırıcı/`..` yok; güvenli değilse
  `422 VALIDATION_ERROR`; yoksa belge adı veya `telegram_<chat>_<msg>.<uzantı>`).
- Job: **`kind="download"`**, durumlar `queued → running → downloading →
  done|failed|canceled`; hesap başına aynı kuyruk (upload/mesaj ile sıralı).
  `POST /v1/downloads` → **202** + job (idempotent replay **200** +
  `X-Idempotent-Replay: true`; request hash kaynak+dest+filename içerir).
  `GET /v1/jobs?kind=download`, `/wait`, `/cancel`, `/retry` aynı şekilde
  çalışır (`cancel`: indirme durur, geçici `.part` temizlenir; `retry`: yeni job).
- İndirme: `iter_download(media, request_size=512*1024)` ile parça parça;
  geçici dosya `dest_dir/.<name>.part-<job_id>`; tamamlanınca atomik
  `os.replace`; hedef ad varsa **otomatik sonek** (`ad (1).ext`, `ad (2).ext`…)
  — mevcut dosya ezilmez/silinmez. İlerleme: `progress.bytes_done/
  bytes_total/percent/speed_mb_s`; `flood_waits`/`retry_count` uygun.
- Sonuç `result`:

```json
{"source": {"chat": {"id": -1003930719892, "title": "Regular Show", "type": "supergroup"},
            "message_id": 256, "message_link": null, "topic": null},
 "path": "/tmp/indirilenler/foo.mp4", "file_name": "foo.mp4",
 "size": 130249653, "bytes": 130249653, "sha256": "64-hex",
 "media_type": "video", "duration": 3356.0, "width": 1280, "height": 720,
 "dest_dir": "/tmp/indirilenler",
 "verification": {"size_ok": true, "expected_size": 130249653, "sha256": "64-hex"}}
```

`message_link` verildiyse `source.message_link` echo edilir; `source.chat` tam
sohbet profilidir (`{id,title,type,username,is_forum}`) ve link topic'liyse
`source.topic` dolar. `chat`+`message_id` ise `source.chat`/`source.message_id`
döner. Medya yoksa (metin/servis mesajı) job **`failed`** + `NO_MEDIA` (400
eşdeğeri, `retryable=false`); mesaj bulunamazsa job **`failed`** +
`MESSAGE_NOT_FOUND` (404 eşdeğeri, `retryable=false`; doğrudan HTTP 404
zarfı değil, 202 job → failed); indirme hatası → `DOWNLOAD_FAILED` (502,
`retryable=true`). Geçici `.part` dosya hata/iptalde silinir; hedef dosya
yalnız tamamlanınca oluşur.

> **Not:** `me`'deki mevcut küçük dosya mesajları (2048 B `.bin`; ör. 444–479
> aralığı) indirme testi için uygundur. `NO_MEDIA` için `me`'deki bir metin
> mesajı kullanılabilir. Büyük grup videosu (130 MB) indirmek isterseniz
> `/tmp` altına indirin ve işiniz bitince dosyayı silin; **Telegram'dan silme
> yoktur**.

- Hatalar: `LINK_INVALID` (400), `DEST_INVALID` (400; `dest_dir` dosya),
  `PATH_NOT_ALLOWED` (403), `NO_MEDIA` (job failed; 400 eşdeğeri),
  `MESSAGE_NOT_FOUND` (job failed; 404 eşdeğeri), `DOWNLOAD_FAILED` (502,
  `retryable=true`), güvenli olmayan `filename`/kaynak yok/çift → `422
  VALIDATION_ERROR`. `/v1/downloads` anahtarsız → `401`.
- **Sınırlar:** yalnız medya/belge içeren mesajlar; metin/servis mesajı
  indirilemez; `dest_dir` izinli kökler altında olmalı (`~`, `/tmp`); hedef
  dosya asla ezilmez (sonek); indirme `me` veya erişilebilir gruplardan salt
  okumadır; indirme Telegram'dan silme yapmaz (API'de mesaj silme yalnız
  bilinçli `POST /v1/messages/delete`; HTTP `DELETE` yok); `a` hesabı yoktur;
  testte gruplara mesaj gönderilmez.

```bash
# curl — me'deki mevcut küçük dosya mesajını /tmp'ye indir (kaynak: chat+message_id)
curl -s -X POST "$B/v1/downloads" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"chat":"me","message_id":444,"dest_dir":"/tmp/tgapi_indirilenler"}'
# → 202 job (kind=download); bekle:
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/jobs/JOB_ID/wait?timeout_seconds=180" | python3 -m json.tool
# message_link biçimi (t.me/c/<internal>/<msg> → chat=-100<internal>):
curl -s -X POST "$B/v1/downloads" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"message_link":"https://t.me/c/3930719892/256","dest_dir":"/tmp/tgapi_indirilenler"}'
# Hatalar: geçersiz link → 400 LINK_INVALID; kaynak yok → 422; izin dışı dizin → 403/400
grep -n '9h\|10q\|10r\|10s' examples/curl/curl_examples.sh   # curl_examples.sh --download / hata örnekleri
```

```bash
# CLI — job oluştur + bekle; insan çıktısı path/size/sha256/doğrulama yazar
.venv/bin/python -m clients.tgapi_client download --chat me --message-id 444 \
  --dest-dir /tmp/tgapi_indirilenler --wait
.venv/bin/python -m clients.tgapi_client download --message-link https://t.me/c/3930719892/256 \
  --dest-dir /tmp/tgapi_indirilenler --wait --json
# kaynak yok / ikisi birlikte → çıkış 2; API hatası → çıkış 1; job failed → çıkış 1
.venv/bin/python -m clients.tgapi_client download --dest-dir /tmp/tgapi_indirilenler
# durum/izleme: jobs --kind download, wait JOB_ID, cancel JOB_ID, retry JOB_ID
.venv/bin/python -m clients.tgapi_client jobs --kind download --limit 5
```

```jsonc
// MCP — tg_download (dest_dir zorunlu; message_link VEYA chat+message_id)
{"name": "tg_download", "arguments": {
  "chat": "me", "message_id": 444, "dest_dir": "/tmp/tgapi_indirilenler",
  "wait_seconds": 120}}
// → isError:false, data: {job: {status:"done", result:{path,size,sha256,…}}, timed_out:false}
// Mesajda medya yoksa job failed NO_MEDIA → isError:false + job.status="failed" + job.error.code="NO_MEDIA"
// Geçersiz link → API 400 LINK_INVALID → isError:true + hint
```

---

## İletme (forward)

`POST /v1/forward` — bir Telegram mesajını (metin/medya) kaynak sohbetten başka
bir sohbete **Telegram forward** olarak iletir (async job, `kind="forward"`,
ilk durum `queued`). İçerik **indirilip yeniden yüklenmez**; Telegram'ın kendi
forward mekanizması kullanılır. Sonuç mesajı senin hesabından "forward" olarak
görünür; Telegram'dan **silme yapmaz**.

İstek gövdesi (`extra="forbid"` — bilinmeyen alan 422):

```json
{"account": "test",
 "message_link": "https://t.me/c/3930719892/256",
 "chat": null, "message_id": null,
 "target": "me",
 "topic": null,
 "hide_author": false,
 "drop_media_captions": false,
 "idempotency_key": null}
```

- Kaynak: **ya** `message_link` **ya** `chat` + `message_id` (ikisi birlikte →
  `422 VALIDATION_ERROR`; ikisi de yok / yalnız biri → `422`).
  `message_link` biçimleri [indirme](#indirme-downloads) ile aynıdır
  (`https://t.me/c/<internal_id>/<msg_id>`, topic'li
  `.../<topic_id>/<msg_id>`, `https://t.me/<kullanıcıadı>/<msg_id>`; `http://`
  ve şemasız `t.me/...` kabul); geçersiz link **`400 LINK_INVALID`**.
- `target` zorunlu (`me` | sayısal ID | `@kullanıcıadı`); istek oluşturulurken
  çözülür: çözülemezse **`400 TARGET_INVALID`**, hesap yetkisiz
  **`409 ACCOUNT_NOT_AUTHORIZED`**, bilinmeyen hesap **`404 ACCOUNT_UNKNOWN`**.
- `topic?` (`int >= 1`): hedef forum konu ID'si; Telegram forward isteğine
  `top_msg_id` olarak geçirilir.
- `hide_author` (vars. `false`): `true` → Telegram `drop_author=true`; forward
  başlığında orijinal gönderen gösterilmez.
- `drop_media_captions` (vars. `false`): `true` → `drop_media_captions=true`;
  **`hide_author=true` olmadan kullanılamaz** → `422 VALIDATION_ERROR`
  (`details.field="drop_media_captions"`).
- `idempotency_key` (opsiyonel 1..128): `(account, "forward", key)` kapsamında
  idempotent; request hash normalize kaynak + target + topic + hide_author +
  drop_media_captions içerir. Aynı istek → **200** replay +
  `X-Idempotent-Replay: true`; farklı istek → `409 IDEMPOTENCY_CONFLICT`.
- Job: **`kind="forward"`**, durum makinesi `queued → running → done | failed |
  canceled` (tek RPC; `sending` kullanılmaz). `POST /v1/forward` → **202** +
  job; `GET /v1/jobs?kind=forward`, `/wait`, `/cancel`, `/retry`, SSE ve
  webhook (`job.done/failed/canceled`) mevcut altyapıyla çalışır.
- Worker kaynağı doğrular: mesaj yoksa job **`failed`** + `MESSAGE_NOT_FOUND`
  (404 eşdeğeri, `retryable=false`). Flood/bağlantı mevcut `_run_telegram`
  politikasına uyar (`FLOOD_WAIT` 429, `retryable=true`).
  `ChatForwardsRestrictedError` → **`FORWARD_NOT_ALLOWED`** (403,
  `retryable=false`, job `failed`); diğer RPC → **`FORWARD_FAILED`** (502,
  `retryable=true`, job `failed`).
- Sonuç `result` (`done`):

```json
{"message_id": 540,
 "chat_id": 8880571411,
 "topic": null,
 "date": "2026-12-16T12:00:00Z",
 "source": {
   "chat": {"id": 8880571411, "title": "...", "type": "user", "username": "..."},
   "message_id": 480,
   "message_link": null,
   "topic": null
 },
 "hide_author": false,
 "drop_media_captions": false,
 "forwarded_from": {"from_id": 8880571411, "from_name": null, "date": "...",
                    "channel_post": null, "post_author": null},
 "verification": {"author_hidden": null, "caption_dropped": null}}
```

  - `forwarded_from`: sonuç mesajının `fwd_from` başlığından güvenli özet;
    başlık yoksa `null` (alanlar: `from_id`, `from_name`, `date`,
    `channel_post`, `post_author`; yoksa `null`).
  - `verification.author_hidden`: `hide_author=true` ise sonuç mesajında
    orijinal gönderenin görünmemesi (`fwd_from` yoksa veya `from_id`/`from_name`/
    `channel_post`/`post_author` yoksa `true`, aksi halde `false`);
    `hide_author=false` ise `null`.
  - `verification.caption_dropped`: `drop_media_captions=true` ise sonuç
    mesajının caption/metninin boş olması (`true`/`false`); aksi halde `null`.

> **Bilinen sınırlar (forward):** `POST /v1/forward` tek mesaj iletir
> (`POST /v1/forward/bulk` 1..50 öğeyi ayrı `kind=forward` job'ları olarak
> iletir; albüm medya grubu forward'ı desteklenmez); korunan içerik
> (`noforwards` / kanal kısıtı) iletilemez →
> `FORWARD_NOT_ALLOWED` (yeniden denemek işe yaramaz; gerekirse indirip ayrı
> yükleyin); `drop_author=true` (`hide_author`) orijinal göndereni gizler ama
> mesaj yine **senin hesabından forward** olarak görünür (gönderen sen
> görünürsün, orijinal kaynak başlığı gizlenir); `me` dışına test iletmesi
> yapılmaz; `a` hesabı yoktur; forward Telegram'dan silme yapmaz (silme yalnız
> bilinçli `POST /v1/messages/delete`, geri alınamaz).

```bash
# curl — me'deki mevcut bir mesajı me'ye forward et (kaynak: chat+message_id)
curl -s -X POST "$B/v1/forward" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"chat":"me","message_id":480,"target":"me"}'
# → 202 job (kind=forward); bekle:
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/jobs/JOB_ID/wait?timeout_seconds=120" | python3 -m json.tool
# message_link + göndereni gizle:
curl -s -X POST "$B/v1/forward" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"message_link":"https://t.me/c/3930719892/256","target":"me","hide_author":true}'
# caption'ı at (hide_author şart):
curl -s -X POST "$B/v1/forward" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"chat":"me","message_id":480,"target":"me","hide_author":true,"drop_media_captions":true}'
# Hatalar: geçersiz link → 400 LINK_INVALID; kaynak yok/çift → 422; hedef yok →
# 400 TARGET_INVALID; drop_media_captions hide_author'sız → 422 VALIDATION_ERROR
```

```bash
# CLI — job oluştur + bekle; insan çıktısı kaynak/hedef/doğrulama yazar
.venv/bin/python -m clients.tgapi_client forward --chat me --message-id 480 --target me --wait
.venv/bin/python -m clients.tgapi_client forward --chat me --message-id 480 --target me \
  --hide-author --drop-media-captions --wait --json
# kaynak yok/çift veya --drop-media-captions --hide-author'sız → çıkış 2;
# API hatası → çıkış 1; job failed (FORWARD_NOT_ALLOWED/FORWARD_FAILED) → çıkış 1
.venv/bin/python -m clients.tgapi_client forward --target me --chat me
# durum/izleme: jobs --kind forward, wait JOB_ID, cancel JOB_ID, retry JOB_ID
.venv/bin/python -m clients.tgapi_client jobs --kind forward --limit 5
```

```jsonc
// MCP — tg_forward (target zorunlu; message_link VEYA chat+message_id)
{"name": "tg_forward", "arguments": {
  "chat": "me", "message_id": 480, "target": "me",
  "hide_author": true, "wait_seconds": 120}}
// → isError:false, data: {job:{status:"done", result:{message_id, chat_id, forwarded_from,
//   verification:{author_hidden, caption_dropped}}}, timed_out:false}
// Korunan içerik → job failed FORWARD_NOT_ALLOWED (isError:false + job.status="failed")
// Geçersiz link → API 400 LINK_INVALID → isError:true + hint
```

---

## Albüm (albums)

`POST /v1/albums` — **tek job içinde 1..10 dosyayı** gönderir (async job,
`kind="album"`, ilk durum `queued`). Motivasyon: video + altyazı akışında iki
ayrı upload job'ı hesap başına tek eşzamanlı iş nedeniyle altyazıyı kuyrukta
bekletiyordu; albüm ucu **tek job** ile bunu ortadan kaldırır (ikinci upload
job'ı/kuyruk beklemesi yok, tek hata/retry birimi, öğe sırası ve öğe başına
caption korunur).

> **Telegram medya grubu homojenlik kuralı (canlı doğrulandı):** Telegram
> `messages.sendMultiMedia` **farklı medya sınıflarını aynı grupta kabul etmez**
> (`400 MEDIA_INVALID`; TDLib'de `Document` homojen gruptur, video ile
> karıştırılamaz). Backend öğeleri `media_class` (`video` | `document`) başına
> **ardışık koşulara** böler ve her koşuyu ayrı `sendMultiMedia` çağrısıyla
> gönderir (tek job, tek `sending` adımı):
>
> - **Tüm öğeler aynı sınıf** (ör. 2 video veya 2 belge / `.srt`+`.srt`) → tek
>   Telegram medya grubu → `grouped=true`, ortak `grouped_id`.
> - **Karışık sınıf** (ör. video + `.srt`/`.vtt` altyazı) → ayrı ardışık
>   koşular (video mesajı + belge mesajı) → `grouped=false`,
>   `grouped_id=null`; `result.groups` iki tek-öğeli koşuyu raporlar; ikisi de
>   **aynı job** içinde gönderilir.
> - Video `as=document` + `.srt` aynı grupta birleşir (`grouped=true`) ama
>   video oynatımı/attribute'u kaybolur; **önerilmez**.
> - Altyazının Telegram istemcisinde videoya otomatik bağlanması
>   **doğrulanamadı**; bu API tek grup içinde garanti edemez ve ürün vaadi
>   değildir. Bu akıştaki kazanç: tek job, tek hata/retry birimi, ikinci kuyruk
>   beklemesinin olmaması, öğe sırası/caption korunmasıdır.

İstek gövdesi (`extra="forbid"` — bilinmeyen alan 422; **`dry_run` alanı
yoktur**):

```json
{"account": "test",
 "target": "me",
 "topic": null,
 "reply_to_message_id": null,
 "silent": false,
 "part_size_kb": 512,
 "concurrency": null,
 "idempotency_key": null,
 "items": [
   {"file_path": "/tmp/bolum.mp4", "caption": "🎬 Bölüm 1", "parse_mode": null,
    "as": "auto", "supports_streaming": true, "thumbnail": "auto"},
   {"file_path": "/tmp/bolum.srt", "caption": "", "parse_mode": null,
    "as": "auto", "supports_streaming": false, "thumbnail": "none"}
 ]}
```

- `items`: **1..10** öğe (Telegram medya grubu sınırı 10; boş `items` → **422
  `VALIDATION_ERROR`**, >10 öğe → **422 `VALIDATION_ERROR`**). Her öğe:
  - `file_path` (zorunlu; mutlak, `TGAPI_ALLOWED_ROOTS` altında; upload
    kuralları: yoksa `400 FILE_NOT_FOUND`, kök dışıysa `403 PATH_NOT_ALLOWED`,
    2 GiB/4 GiB sınırı `400 FILE_TOO_LARGE`);
  - `caption` (opsiyonel; vars. `""`, <=1024);
  - `parse_mode` (`html`/`md`/null);
  - `as` (`auto`/`video`/`document`; vars. `auto`; **`.srt`/`.vtt`/`.ass`/`.ssa`
    `auto`'da doküman olur**; `as=video` ffprobe ister, başarısızsa
    `VIDEO_METADATA_FAILED`);
  - `supports_streaming` (vars. `true`; video öğeleri için);
  - `thumbnail` (`auto`/`none`/mutlak JPG; vars. `auto`); `auto` yalnızca video için
    otomatik kapak üretir (`none`: kapak yok); açık JPG yolu öğe türünden bağımsız
    doğrulanır (olmayan yol → `400 FILE_NOT_FOUND`) ve Telethon medyasına eklenir
    (video olmayan öğede de yok sayılmaz).
- Üst düzey: `account?`; `target` **zorunlu** (`me` | sayısal ID |
  `@kullanıcıadı`; istekte eager `resolve_entity` → geçersizse `400
  TARGET_INVALID`, hesap yetkisizse `409 ACCOUNT_NOT_AUTHORIZED`, bilinmeyen
  hesap `404 ACCOUNT_UNKNOWN`); `topic?` (`int >= 1`; forum konusu);
  `reply_to_message_id?` (`int >= 1`; job oluşturulur; worker'da hedef sohbette
  yoksa `ensure_message_exists` başarısız olur → job `failed` +
  `MESSAGE_NOT_FOUND` (404 eşdeğeri), mesaj gönderilmez); `silent` (vars. `false`);
  `part_size_kb` (`128`/`256`/`512`; vars. `512`); `concurrency` (`1..32`;
  vars. `TGAPI_DEFAULT_CONCURRENCY`); `idempotency_key?` (1..128;
  `(account, "album", key)` kapsamında).
- **Job:** `kind="album"`, durum makinesi `queued → running → uploading →
  sending → done | failed | canceled` (upload ile aynı; **dry-run yok**). Her
  öğe için [upload motoru](#api) kuralları uygulanır (parça boyutu, paralel
  parça, cryptg, flood/retry, hata kodları). **Öğeler sırayla yüklenir** (v1;
  sıra `items` sırasıyla korunur; paralel dosya yükleme yok). Tümü yüklendikten
  sonra tek `sending` adımı: `manager.send_album` öğeleri `media_class` (`video`
  | `document`) başına **ardışık koşulara** böler; her koşu tek
  `messages.sendMultiMedia` çağrısıdır (öğe başına önce `messages.uploadMedia`
  → `InputMediaDocument` dönüşümü; ham `InputMediaUploadedDocument` Telegram
  tarafında kabul edilmez; foto ayrımı yok — her öğe doküman, video öğeleri
  `DocumentAttributeVideo` + kapak). Koşu sırası: `reply_to_message_id`
  (verildiyse) yalnız **ilk** koşuya uygulanır ([Yanıt (reply)](#yanıt-reply));
  `topic` tüm koşularda forum konusuna gider; `silent` tüm koşulara uygulanır.
  Yanıttaki mesajlar `InputSingleMedia` sırasıyla birleştirilir; `result.items`
  sırası istek `items` sırasıyla aynıdır.
- **Progress:** toplam bayt/parça üzerinden toplanır (`bytes_done`,
  `bytes_total`, `percent`, `speed_mb_s`, `parts_done`, `parts_total`,
  `in_flight`, `elapsed_s`, `flood_waits`, `retries`).
- **İptal:** `cancel_event` öğeler arasında ve parça döngüsünde kontrol edilir;
  iptalde o ana kadar Telegram'a yüklenmiş parçalar geri alınamaz, **mesaj
  gönderilmez** ve job `canceled` olur. Çok koşullu albümde (ör. video + `.srt`)
  `cancel_event` koşular arasında tetiklenirse **önceki koşuların gönderilmiş
  mesajları geri alınamaz**; job `canceled` olsa bile o mesajlar hedefte kalır.
- **Retry / çift mesaj riski:** Çok koşullu albümde ilk koşu gönderildikten sonra
  sonraki koşu hata verirse job `failed` olur; ilk koşunun mesajları geri
  alınamaz. `POST /v1/jobs/{id}/retry` aynı isteği **yeni job** olarak çalıştırır:
  **tüm öğeler yeniden yüklenir ve ilk koşu dahil tüm koşular yeniden gönderilir
  → çift mesaj riski (dedupe yok).** `result.groups` yalnızca başarılı (`done`)
  job'da vardır; `failed`/`canceled` job'da `result` yoktur (`null`). Kısmi
  gönderimde hangi mesajların gittiğini `GET /v1/messages?chat=me` ile kontrol edin.
- **Hata eşleme:** mevcut upload hata kodları; `sendMultiMedia` RPC hatası
  **`UPLOAD_FAILED`** (502, `retryable=true`), flood **`FLOOD_WAIT`** (429,
  `retryable=true`), yanıt hedefi yoksa job **`failed`** + **`MESSAGE_NOT_FOUND`**
  (404 eşdeğeri, `retryable=false`; mesaj gönderilmez), restart
  `SERVER_RESTARTED`. **Yeni hata kodu yoktur.** (`FILE_NOT_FOUND`,
  `PATH_NOT_ALLOWED`, `FILE_TOO_LARGE`, `VIDEO_METADATA_FAILED`,
  `VALIDATION_ERROR`, `TARGET_INVALID`, `IDEMPOTENCY_CONFLICT` vb. aynen
  geçerlidir.)
- `idempotency_key`: `(account, "album", key)` kapsamında; istek hash'i
  normalize öğeler (`file_path`/`caption`/`parse_mode`/`as`/
  `supports_streaming`/`thumbnail`) + `target`/`topic`/`reply_to`/`silent`/
  `part_size_kb`/`concurrency` içerir (dosya içeriği hash'e girmez). Aynı istek →
  **200** replay + `X-Idempotent-Replay: true`; farklı gövde → `409
  IDEMPOTENCY_CONFLICT`.
- Sonuç `result` (`done`) — karışık sınıf (video + `.srt`) örneği:

```json
{"chat_id": 8880571411, "topic": null, "date": "2026-12-16T11:01:16Z",
 "count": 2, "message_ids": [499, 500], "grouped": false,
 "grouped_id": null,
 "reply_to": null, "reply_to_message_id": null, "silent": false,
 "items": [
   {"index": 0, "message_id": 499, "file_name": "bolum.mp4", "size": 31285,
    "sha256": "64-hex-sha256", "media_type": "video", "subtitle": false,
    "grouped_id": null,
    "document": {"id": 5841380780709781734, "size": 31285, "mime_type": "video/mp4", "name": "bolum.mp4", "has_video_attribute": true, "has_thumbnail": true, "duration": 2.0, "width": 320, "height": 240},
    "verification": {"size_ok": true, "remote_size": 31285}},
   {"index": 1, "message_id": 500, "file_name": "bolum.srt", "size": 57,
    "sha256": "64-hex-sha256", "media_type": "document", "subtitle": true,
    "grouped_id": null,
    "document": {"id": 5841380780709781735, "size": 57, "mime_type": "text/plain", "name": "bolum.srt", "has_video_attribute": false, "has_thumbnail": false},
    "verification": {"size_ok": true, "remote_size": 57}}
 ],
 "verification": {"count": 2, "all_size_ok": true, "grouped": false},
 "groups": [
   {"indexes": [0], "message_ids": [499], "grouped_id": null, "grouped": false},
   {"indexes": [1], "message_ids": [500], "grouped_id": null, "grouped": false}
 ],
 "upload_seconds": 0.155, "send_seconds": 0.451, "total_seconds": 0.606,
 "avg_mb_s": 0.19, "flood_waits": 0, "retries": 0}
```

  - `message_ids`: öğe sırasıyla mesaj ID'leri; `count == len(message_ids) ==
    len(items)`.
  - `items[i]`: `index`, `message_id`, `file_name`, `size`, `sha256`,
    `media_type` (`video` | `document`), `subtitle` (`.srt`/`.vtt`/`.ass`/`.ssa`
    ise `true`), `grouped_id` (o mesajın Telegram `grouped_id`'si; yoksa
    `null`), `document` (`document_info` şeması) ve
    `verification.size_ok`/`remote_size`.
  - `grouped`: **tüm** `message_ids` (>=2) aynı ve dolu bir `grouped_id`'ye
    sahipse `true`; aksi halde `false` (tek öğe ya da karışık sınıf nedeniyle
    birden fazla koşu). `grouped_id`: tüm mesajlar aynı dolu `grouped_id`'ye
    sahipse o değer, aksi halde `null`. `verification.grouped` aynı değerdir.
  - `groups`: gerçek medya gruplarını/koşuları `{indexes, message_ids,
    grouped_id, grouped}` olarak raporlar (çoklu koşuyu açıklar). Homojen 2 öğe
    (ör. `.srt` + `.srt` veya 2 video) → tek koşu, `grouped=true`, ortak
    `grouped_id`; karışık (video + `.srt`) → iki tek-öğeli koşu,
    `grouped=false`, `grouped_id=null`. **1 öğeli albüm de gruplanmaz**
    (`grouped=false`, `grouped_id=null`).
  - `reply_to`: ilk mesajın `reply_to` alanı (`{reply_to_msg_id,
    reply_to_top_id}` veya `null`); `reply_to_message_id`/`topic`/`silent`:
    istekteki değerler (echo); `date`: ilk mesajın tarihi (ISO UTC). Ek üst
    düzey: `upload_seconds`, `send_seconds`, `total_seconds`, `avg_mb_s`,
    `flood_waits`, `retries`.

> **Bilinen sınırlar (albüm):** tek albümde en fazla **10 öğe**; **farklı medya
> sınıfları (video + belge/`.srt`) aynı Telegram medya grubunda gruplanamaz**
> (Telegram `400 MEDIA_INVALID`); aynı sınıf öğeler (tümü video veya tümü
> belge) tek grupta birleşir, karışık sınıf ayrı ardışık mesajlarda gider
> (`grouped=false`, `grouped_id=null`, `result.groups`) — yine tek job'dur,
> ikinci kuyruk beklemesi yoktur; video `as=document` + `.srt` tek grupta
> birleşir ama video oynatımı/attribute'u kaybolur (önerilmez); **foto öğesi
> ayrı gönderim türü değildir** (video olmayan her öğe doküman gider; `.jpg`
> vb. dahil); **öğeler sırayla yüklenir** (parça içi `concurrency` öğe başına
> uygulanır; dosyalar arası paralel yükleme yok); **dry-run yoktur**;
> **altyazının Telegram istemcisinde videoya otomatik bağlanması
> doğrulanmadı** — bu API tek grup içinde garanti edemez, ürün vaadi değildir;
> albüm caption davranışı istemciye bağlıdır (doküman/videolarda öğe başına
> caption); 1 öğeli albüm Telegram tarafından gruplanmaz; albüm medya grubu
> forward'ı yoktur (`POST /v1/forward` tek mesaj, `POST /v1/forward/bulk` 1..50
> ayrı forward); `me` dışına test albümü gönderilmez; `a` hesabı test edilmez;
> albüm akışı Telegram'dan silme yapmaz (silme yalnız bilinçli
> `POST /v1/messages/delete`, geri alınamaz).

```bash
# curl — video + altyazıyı TEK albüm job'ında gönder (1..10 öğe).
# Karışık sınıf (video + .srt) → ayrı ardışık mesajlar: grouped=false, grouped_id=null,
# result.groups iki tek-öğeli koşu (tek job; ikinci kuyruk beklemesi yok).
curl -s -X POST "$B/v1/albums" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"target":"me","items":[
        {"file_path":"/tmp/bolum.mp4","caption":"🎬 Bölüm 1","as":"video"},
        {"file_path":"/tmp/bolum.srt","caption":"","as":"auto"}]}'
# → 202 job (kind=album); bekle:
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/jobs/JOB_ID/wait?timeout_seconds=120" | python3 -m json.tool
# → result: {chat_id, topic, date, count, message_ids, grouped, grouped_id,
#            reply_to, reply_to_message_id, silent,
#            groups:[{indexes, message_ids, grouped_id, grouped}],
#            items:[{index, message_id, file_name, size, sha256, media_type, subtitle,
#                    grouped_id, document, verification}],
#            verification:{count, all_size_ok, grouped},
#            upload_seconds, send_seconds, total_seconds, avg_mb_s, flood_waits, retries}
# Homojen örnek: tümü video veya tümü belge (ör. .srt + .srt) → tek grup,
# grouped=true, ortak grouped_id (groups tek koşu).
# Hatalar: boş items → 422 VALIDATION_ERROR; >10 öğe → 422 VALIDATION_ERROR;
# target yok → 422; hedef çözülemez → 400 TARGET_INVALID; yanıt hedefi yok → job failed + MESSAGE_NOT_FOUND (404 eşdeğeri; mesaj gönderilmez)
```

```bash
# CLI — --file tekrarlıdır; her değer 'yol' veya 'yol::caption' (caption'da '::' yok)
.venv/bin/python -m clients.tgapi_client album \
  --file "/tmp/bolum.mp4::🎬 Bölüm 1" --file /tmp/bolum.srt --target me --wait
# seçenekler: --topic N, --reply-to MSG_ID, --silent, --part-size-kb 128|256|512,
# --concurrency 1-32, --account HESAP, --idempotency-key K, --wait, --wait-timeout 1800, --json
# 11 öğe / '::' birden fazla / --file veya --target eksik → çıkış 2 (HTTP isteği yok)
# API hatası → çıkış 1; job failed (UPLOAD_FAILED/FLOOD_WAIT/VIDEO_METADATA_FAILED…) → çıkış 1
# insan çıktısı: chat, count, message_ids, grouped_id, koşular (groups), öğe tablosu
# (dosya/message_id/boyut/tür/sha256), doğrulama; karışık sınıfta grouped=false normaldir
# izleme: jobs --kind album, wait JOB_ID, cancel JOB_ID, retry JOB_ID
.venv/bin/python -m clients.tgapi_client jobs --kind album --limit 5
```

```jsonc
// MCP — tg_send_album (items 1..10 zorunlu dizi + target zorunlu; her öğede file_path)
{"name": "tg_send_album", "arguments": {
  "target": "me",
  "items": [
    {"file_path": "/tmp/bolum.mp4", "caption": "🎬 Bölüm 1", "as": "video"},
    {"file_path": "/tmp/bolum.srt"}
  ],
  "wait_seconds": 180}}
// → isError:false, data: {job:{status:"done", result:{count, message_ids, grouped, grouped_id,
//   groups:[{indexes,message_ids,grouped_id,grouped}],
//   items:[{index,message_id,file_name,size,sha256,media_type,subtitle,grouped_id,document,verification}],
//   verification}}, timed_out:false}
// Karışık sınıf (video + .srt) → grouped=false, grouped_id=null, groups 2 tek-öğeli koşu (tek job)
// Homojen (tümü video/belge) → grouped=true, ortak grouped_id
// items yok/boş/11+, öğede file_path yok/boş, target yok/boş → isError:true + VALIDATION_ERROR (HTTP'ye gitmez)
// Job failed (ör. UPLOAD_FAILED) → isError:false + job.status="failed" + job.error
```

---

## Olaylar: Webhook & SSE

Job'lar terminal duruma geçtiğinde (`done`, `failed`, `canceled`; **dry-run
dahil**, `kind=upload|send_message|download|forward|album`) olay üretilir. İki tüketim yolu
vardır: **webhook** (push; REST uçları) ve **SSE** (pull/akış). Webhook'lar
için MCP webhook araçları vardır (`tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`, `tg_update_webhook`, `tg_test_webhook`, `tg_list_webhook_deliveries`); SSE için `tg_job_events` veya `python -m clients.tgapi_client events`
ve `curl -N` kullanılabilir.

### Webhook uçları (REST; DELETE yok)

| Metot | Yol | Açıklama |
|---|---|---|
| `POST` | `/v1/webhooks` | Kayıt (**201**): `{url, events?, secret?, account?, enabled?}`; `secret` yalnız bu yanıtta düz metin döner |
| `GET` | `/v1/webhooks` | Liste (`secret` gizli; `secret_set:true`) |
| `GET` | `/v1/webhooks/{id}` | Tek webhook; yoksa `404 NOT_FOUND` |
| `PATCH` | `/v1/webhooks/{id}` | `{url?, events?, secret?, account?, enabled?}`; `enabled:false` = devre dışı |
| `POST` | `/v1/webhooks/{id}/test` | `webhook.test` olayı ile **tek deneme** POST (5 sn timeout); başarısız olsa da HTTP 200 + `delivered:false` |
| `GET` | `/v1/webhooks/{id}/deliveries` | Son teslimatlar (`limit` 1..100, vars. 20); yeni önce |

- **Kayıt doğrulama:** `url` zorunlu, `http://`/`https://` + host, ≤ 2048;
  `events` alt kümesi `["job.done","job.failed","job.canceled"]` (varsayılan
  üçü; bilinmeyen ad → `422`); `secret` ≥ 8 karakter (yoksa 24 byte hex
  üretilir; < 8 → `422`); `account?` hesap ID'si veya `null` = tüm hesaplar
  (bilinmeyen hesap → `404 ACCOUNT_UNKNOWN`); `enabled?` (vars. `true`).
- **Eşleşme:** `enabled=true`, `account is null or account == job.account` ve
  `event in events`. Terminal olmayan job'lar olay üretmez.
- **Teslimat gövdesi** (JSON; **ham gövde** imzalanır):

```json
{"event": "job.done", "delivery_id": "dl_ab12cd34ef56", "created_at": "2026-12-16T12:40:00Z",
 "job": { /* GET /v1/jobs/{id} data'sı (public job) */ }}
```

`webhook.test` gövdesi: `{"event":"webhook.test","delivery_id":"dl_…","created_at":"…","job":null}`.

- **Başlıklar:** `Content-Type: application/json`,
  `User-Agent: TG-AI-Panel-Webhook/0.1`, `X-TGAI-Event: <event>`,
  `X-TGAI-Delivery: <delivery_id>`,
  `X-TGAI-Signature: sha256=<hex>` — `hex = HMAC-SHA256(secret, ham_gövde)`.
- **Teslimat:** **en fazla 3 deneme** (ilk + 2 tekrar; tekrar araları **1 sn**
  ve **5 sn**; her deneme **5 sn** timeout). `2xx` = başarı; diğer durum/timeout
  = başarısız. Kayıtlar `webhook_deliveries` tablosundadır; sunucu yeniden
  başlarsa `pending` kalanlar devam eder (mümkünse). Teslimat job worker'ını
  **bloklamaz** (arka plan). **At-least-once:** aynı olay için birden fazla
  teslimat gelebilir; alıcı `X-TGAI-Delivery` (`delivery_id`) ile **idempotent**
  davranmalıdır.
- **Secret yalnız create yanıtında** düz metin döner; `GET`/`PATCH`/list
  yanıtlarında gizlidir (`secret_set:true`). **Silme ucu yoktur**; devre dışı
  bırakmak için `PATCH {"enabled":false}` kullanın (kayıt listede kalır;
  devre dışı webhook'a job olayları teslim edilmez). `test` ucu `enabled`
  durumundan bağımsız olarak kayıtlı URL'ye **tek deneme** POST atar
  (`delivered:false` olsa da HTTP 200; doğrulanmış örnek: alıcı yokken
  `delivered:false`, `status_code:null`, `error:"ConnectError: …"`).
- Hatalar: `422 VALIDATION_ERROR` (url/events/secret), `404 NOT_FOUND`
  (webhook yok), `404 ACCOUNT_UNKNOWN`, `405 METHOD_NOT_ALLOWED` (DELETE
  denenirse), `401` anahtarsız.

```bash
# curl — kayıt (secret create'te düz metin döner; kaydedin)
curl -s -X POST "$B/v1/webhooks" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"url":"http://127.0.0.1:8765/hook","events":["job.done","job.failed"],
       "secret":"en-az-8-karakterlik-sir","enabled":false}'
# liste / tek kayıt / teslimatlar (secret gizli)
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/webhooks" | python3 -m json.tool
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/webhooks/wh_..." | python3 -m json.tool
curl -s -H "X-API-Key: $TGAPI_API_KEY" "$B/v1/webhooks/wh_.../deliveries?limit=5" | python3 -m json.tool
# güncelle (en az bir alan) ve devre dışı bırak (silme yok)
curl -s -X PATCH "$B/v1/webhooks/wh_..." -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' -d '{"events":["job.done"],"enabled":false}' | python3 -m json.tool
# test teslimatı (gerçek POST atar; alıcı yoksa delivered:false, HTTP yine 200)
curl -s -X POST "$B/v1/webhooks/wh_.../test" -H "X-API-Key: $TGAPI_API_KEY" | python3 -m json.tool
```

```bash
# CLI — webhook REST komutları (MCP webhook araçları da var)
.venv/bin/python -m clients.tgapi_client webhook list
.venv/bin/python -m clients.tgapi_client webhook create --hook-url http://127.0.0.1:8765/hook \
  --events job.done --events job.failed --secret 'en-az-8-karakterlik-sir' --disabled
.venv/bin/python -m clients.tgapi_client webhook get wh_...
.venv/bin/python -m clients.tgapi_client webhook patch wh_... --events job.done --disabled
.venv/bin/python -m clients.tgapi_client webhook test wh_...          # gerçek POST (opt-in)
.venv/bin/python -m clients.tgapi_client webhook deliveries wh_... --limit 5
# Not: genel `--url` API taban adresidir; webhook hedefi `--hook-url` ile verilir.
```

### Stremio indeks tetikleme örneği (webhook + HMAC doğrulama)

Amaç: bir bölüm `me`'ye veya bir gruba yüklendiğinde (veya indirildiğinde)
`job.done` olayını alıp Stremio/indeks kütüphanesine eklemek. Akış:

1. Yerel alıcıyı başlatın (bu depodaki örnek; HMAC doğrular, `job.done` +
   `kind=upload|download` için Stremio tetikleme satırlarını basar):
   `.venv/bin/python examples/webhook/webhook_receiver.py --register --events job.done --timeout 120`
   (`--register` webhook'u oluşturur, URL `http://127.0.0.1:8765/hook`, secret
   üretir; çıkışta `PATCH enabled:false` yapar — silme yok).
2. Bir upload job'ı tamamlanınca (gerçek kullanıcı akışı; testte dry-run da
   `job.done` üretir) API alıcıya POST atar; alıcı imzayı doğrular, gövdeyi
   işler ve `200 {"ok":true}` döner. İlk denemeler 500/401 dönerse API 1 sn ve
   5 sn sonra tekrar dener (toplam 3 deneme).
3. Kendi alıcınızda doğrulama (stdlib; **ham gövde** üzerinden):

```python
import hashlib, hmac, json

def verify_tgai_signature(secret: str, raw_body: bytes, signature_header: str) -> bool:
    """X-TGAI-Signature: sha256=<hex> → HMAC-SHA256(secret, raw_body)."""
    value = signature_header.strip()
    if value.lower().startswith("sha256="):
        value = value[len("sha256="):]
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, value.lower())

# Örnek alıcı (http.server / FastAPI / Flask fark etmez):
# raw_body = istek gövdesinin HAM baytları (JSON'u yeniden serialize ETMEYİN!)
# if not verify_tgai_signature(SECRET, raw_body, headers["X-TGAI-Signature"]):
#     return 401  # sahte/değiştirilmiş istek; API yeniden dener
payload = json.loads(raw_body)               # {"event","delivery_id","created_at","job"}
if payload.get("event") == "job.done" and payload["job"].get("kind") in ("upload", "download"):
    result = payload["job"].get("result") or {}
    item = {                                  # Stremio/indeks kaydı için örnek alanlar
        "id": payload["job"]["id"],
        "file_name": result.get("file_name") or (result.get("document") or {}).get("name"),
        "size": result.get("size") or result.get("bytes"),
        "duration": result.get("duration"),
        "width": result.get("width"), "height": result.get("height"),
        "message_id": result.get("message_id") or (result.get("source") or {}).get("message_id"),
        "chat_id": result.get("chat_id") or ((result.get("source") or {}).get("chat") or {}).get("id"),
        "sha256": result.get("file_sha256") or result.get("sha256"),
    }
    # TODO: kendi indeks/kütüphane çağrınız (ör. Stremio addon kataloğunuza ekleme).
    # Aynı delivery_id iki kez gelebilir → idempotent yazın (delivery_id'yi anahtar yapın).
```

Örnek `job.done` gövdesi (upload; alanlar `result` şekline göre değişir):

```json
{"event": "job.done", "delivery_id": "dl_ab12cd34ef56", "created_at": "2026-12-16T12:40:00Z",
 "job": {"id": "job_1a2b3c4d5e6f", "kind": "upload", "account": "test", "status": "done",
         "request": {"file_path": "/tmp/bolum.mp4", "target": "me", "caption": "…"},
         "result": {"message_id": 450, "chat_id": "me", "target": "me",
                    "document": {"id": 590, "name": "bolum.mp4", "size": 130249653,
                                 "mime": "video/mp4", "duration": 3356.0,
                                 "width": 1280, "height": 720},
                    "file_sha256": "64-hex", "local_size": 130249653,
                    "verification": {"size_ok": true, "duration": 3356.0,
                                     "width": 1280, "height": 720},
                    "upload_seconds": 3.4, "avg_mb_s": 18.5}}}
```

- **Sınırlar:** at-least-once (idempotent alıcı); en fazla 3 deneme (1 sn, 5 sn
  arayla), 5 sn timeout; secret yalnız create'te düz metin; GET/PATCH gizli;
  silme ucu yok; `test` yalnız tek deneme atar (retry yok); webhook'lar
  `127.0.0.1` yerel alıcıyla test edilir; dış ağa çıkmak kullanıcının URL'sine
  bağlıdır; `a` hesabı webhook'ları test edilmedi (hesap eşleşmesi `test`
  job'larıyla doğrulanır); testte gruplara mesaj gönderilmez.

### SSE — `GET /v1/jobs/{job_id}/events`

- **Auth zorunlu** (`X-API-Key` / Bearer). Tarayıcı `EventSource` API'si özel
  başlık gönderemez; bu nedenle `curl -N -H`, `fetch` (stream) veya
  `python -m clients.tgapi_client events` kullanın (EventSource ile doğrudan kullanılamaz;
  API anahtarını query'ye koymayın).
- Query: `timeout_seconds` 1..300 (vars. 120). Job yoksa stream başlamadan
  **404 JSON zarfı** döner; anahtarsız **401**.
- Yanıt `text/event-stream`: hemen `event: job` + `data: <public job JSON>`;
  her değişimde (veya en geç ~1 sn'de bir) `event: job`; terminal durumda son
  `event: job` + `event: end` + `data: {"job_id":"…","status":"done|failed|canceled"}`
  ve akış kapanır. Süre dolarsa `event: timeout` +
  `data: {"job_id":"…","status":"…"}`. Bağlantı açıkken ~10 sn'de bir
  `: ping` yorumu. İstemci bağlantıyı kesince görev sonlanır.
- Job şekli `GET /v1/jobs/{id}` ile aynıdır (public job). SSE ile webhook
  birlikte kullanılabilir; ikisi de job worker'ını bloklamaz.

```bash
# curl -N — dry-run job başlat, sonra SSE akışını canlı izle (mesaj GÖNDERİLMEZ)
.venv/bin/python -m clients.tgapi_client upload --path /tmp/tgapi_dry32.bin --dry-run --json   # job id
curl -N -s -H "X-API-Key: $TGAPI_API_KEY" -H 'Accept: text/event-stream' \
  "$B/v1/jobs/JOB_ID/events?timeout_seconds=60"
# örnek akış:
# event: job
# data: {"id":"job_…","kind":"upload","status":"running",…}
#
# event: job
# data: {"id":"job_…","status":"done","result":{…}}
#
# event: end
# data: {"job_id":"job_…","status":"done"}
```

```bash
# CLI — SSE akışını ham satırlar halinde yazar (curl -N gibi); çıkış 0 yalnız end=done
.venv/bin/python -m clients.tgapi_client events job_1a2b3c4d5e6f --timeout-seconds 60
# opt-in curl örneği (dry-run job + curl -N): bash examples/curl/curl_examples.sh --sse
```

---

## Yanıt (reply)

`POST /v1/messages` ve `POST /v1/uploads` gövdesine **`reply_to_message_id`**
(int ≥ 1) eklenir; mesaj/dosya o mesaja yanıt olarak gönderilir.

- Davranış: `reply_to = InputReplyToMessage(reply_to_msg_id=reply_to_message_id,
  top_msg_id=topic)` (forum + topic birlikteyse); yalnız `reply_to_message_id`
  varsa `reply_to=reply_to_message_id`; yalnız `topic` varsa mevcut davranış
  (`reply_to=topic`). `reply_to_message_id` idempotency hash'ine ve job
  `request`'ine dahildir.
- `POST /v1/messages` job sonucu: `result.reply_to`
  (`{reply_to_msg_id, reply_to_top_id}` | `null`) ve `result.reply_to_message_id`
  (echo). `POST /v1/uploads` sonucu: `result.reply_to`, `result.reply_to_message_id`
  ve `reply_to_message_id` verildiyse `verification.reply_to_ok` (bool;
  `reply_to_msg_id == reply_to_message_id` veya `reply_to_top_id ==
  reply_to_message_id`); verilmediyse `reply_to_ok: null`.
- `me` hedefinde yanıt canlı test edilir; forum'da `topic` + `reply_to_message_id`
  kombinasyonu `top_msg_id` ile kurulur (canlı gönderim testi yapılmaz; gruplara
  test mesajı gönderilmez; birim/şema doğrulanır). Geçersiz mesaj ID'si job
  **`failed`** + `MESSAGE_NOT_FOUND` (404 eşdeğeri) olur; mesaj gönderilmez.
  `a` hesabı yoktur.
- Yanıtlanacak mesaj ID'sini `GET /v1/messages`, `GET /v1/search` veya
  `tg_get_messages`/`tg_search` ile bulabilirsiniz.

```bash
# curl — me'deki bir mesaja yanıt (önce mesaj ID'sini bul: GET /v1/messages?chat=me&limit=5)
curl -s -X POST "$B/v1/messages" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"target":"me","text":"TGAPI yanıt testi","reply_to_message_id":450}'
# → 202 job; wait sonrası result.reply_to.reply_to_msg_id == 450, result.reply_to_message_id == 450
curl -s -X POST "$B/v1/uploads" -H "X-API-Key: $TGAPI_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"file_path":"/tmp/kucuk.txt","target":"me","caption":"yanıtlı dosya","reply_to_message_id":450}'
# → result.reply_to + result.reply_to_message_id=450 + verification.reply_to_ok=true
```

```bash
# CLI
.venv/bin/python -m clients.tgapi_client send --target me --text "TGAPI yanıt testi" --reply-to 450 --wait
.venv/bin/python -m clients.tgapi_client upload --path /tmp/kucuk.txt --target me --caption "yanıtlı dosya" \
  --reply-to 450 --precheck --wait
# Not: --reply-to verildiğinde --target zorunludur (yoksa çıkış 2).
```

```jsonc
// MCP — tg_send_message / tg_upload_file reply_to_message_id alanı
{"name": "tg_send_message", "arguments": {"target": "me", "text": "yanıt", "reply_to_message_id": 450, "wait_seconds": 60}}
{"name": "tg_upload_file", "arguments": {"file_path": "/tmp/kucuk.txt", "target": "me",
  "reply_to_message_id": 450, "precheck": true, "wait_seconds": 120}}
// → isError:false; job.result.reply_to / reply_to_message_id / verification.reply_to_ok
```

**Sınırlar:** canlı yanıt testi yalnızca `me` hedefinde; forum `topic` +
`reply_to_message_id` kombinasyonu canlı test edilmedi (gruplara test mesajı
yok); `reply_to_message_id` ≥ 1; geçersiz ID → job `failed`; yanıt akışı
Telegram'dan silme yapmaz (silme yalnız bilinçli `POST /v1/messages/delete`).

---

## Medya meta verisi (duration/width/height)

ffprobe'a gitmeden video/ses doğrulaması için `document` alanlarına
**`duration`** (float|null, saniye), **`width`** (int|null), **`height`**
(int|null) eklenir. Yeni uç yoktur; mevcut yanıtlar zenginleştirilir:

- `GET /v1/messages` → `media.document.duration/width/height` (video:
  `DocumentAttributeVideo`; ses: `DocumentAttributeAudio.duration`; yoksa
  `null`). Mevcut `has_video_attribute`/`id`/`size`/`name`/`mime` korunur.
- `POST /v1/uploads` sonucu: `result.document` aynı alanları içerir;
  `result.verification` alanlarına `duration`, `width`, `height` eklenir;
  `result.file_sha256` (64 hex) ve `result.verification.local_sha256` eklenir.
- `GET /v1/jobs/{id}`, `GET /v1/search`, webhook job payload'ı aynı `document`
  alanlarını taşır; `GET /v1/downloads` sonucu `result.duration/width/height`
  (indirilen medyanın meta verisi) içerir.

```bash
# curl — topic 180'deki msg 256 (video): duration/width/height
curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "$B/v1/messages?chat=-1003930719892&topic=180&limit=1" | python3 -m json.tool
```

```json
{"items": [{"id": 256, "date": "…", "sender_id": 123, "text": "🎬 Regular Show …",
  "reply_to": {"reply_to_msg_id": 180, "reply_to_top_id": 180},
  "media": {"type": "video",
            "document": {"id": 590, "name": "…", "size": 130249653, "mime": "video/mp4",
                         "has_video_attribute": true,
                         "duration": 3356.0, "width": 1280, "height": 720}}}],
 "count": 1}
```

- `duration`: video süresi (saniye, ondalıklı olabilir); ses dosyasında süre;
  yoksa `null`. `width`/`height`: video çözünürlüğü; yoksa `null`. Metin/servis
  mesajlarında `media`/`document` yoktur; video olmayan belgede bu alanlar
  `null` olabilir.
- **Sınırlar:** değerler Telegram'ın belge attribute'undan gelir (yeniden
  ffprobe çalıştırılmaz); `as=document` ile gönderilen videoda attribute
  olmayabilir → `null`; alanlar geriye dönük uyumludur.

```bash
# CLI — messages/search çıktısında document alanları görünür
.venv/bin/python -m clients.tgapi_client messages --chat -1003930719892 --topic 180 --limit 1 --json
.venv/bin/python -m clients.tgapi_client search --q Eileen --chat -1003930719892 --topic 180 --json
# MCP: tg_get_messages / tg_search → data.items[].media.document.duration/width/height
```

---

## Job yaşam döngüsü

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

  download: queued → running → downloading → done | failed | canceled
  (send_message/forward: queued → running → done | failed | canceled;
   album: queued → running → uploading → sending → done | failed | canceled;
   dry-run: queued → running → done)
```

- Job türleri: `upload`, `send_message`, `download`, `forward`, `album`. `download`
  job'ı `downloading` durumundan geçer ([İndirme](#indirme-downloads)); upload
  `uploading`, mesaj `sending` durumundan geçer; `forward` tek RPC'dir
  (`sending` kullanılmaz; [İletme](#iletme-forward)). Terminal durumlar
  (`done`/`failed`/`canceled`) eşleşen webhook'lara olay üretir
  ([Olaylar: Webhook & SSE](#olaylar-webhook--sse)); dry-run job'lar da
  `done` olayı üretir.
- `send_message`: `queued → running → done | failed`.
- `forward`: `queued → running → done | failed | canceled` (tek RPC; `sending`
  durumu yoktur).
- `album`: `queued → running → uploading → sending → done | failed | canceled`
  (upload ile aynı; dry-run yok; öğeler sırayla yüklenir; tek `sending` adımında
  `media_class` başına ardışık koşular — aynı sınıf tek grup, karışık sınıf
  [Albüm](#albüm-albums)'deki gibi ayrı mesajlar).
- **Hesap başına eşzamanlı iş:** `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT` (vars.
  1). Fazlası `queued` bekler. Farklı hesaplar birbirini bekletmez.
- **Kalıcılık:** job'lar SQLite'ta (`data/tgapi.sqlite3`, tablo `jobs`).
  Süreç yeniden başlarsa `running`/`uploading`/`sending` job'lar `failed` +
  `SERVER_RESTARTED` (`retryable=true`) yapılır; `queued` job'lar yeniden
  planlanır.
- **İptal:** worker parça döngüsünde cancel bayrağını kontrol eder; uçuştaki
  parçalar tamamlanır, yeni parça başlatılmaz; mesaj gönderilmez; `status=canceled`,
  `error={code:"CANCELED", ...}`.
- **Retry:** kaynak job'ın `request`'ini kullanır; yeni job `kind`/`account`/
  `request` aynıdır; `idempotency_key` verilmezse `retry:<kaynak_job_id>` olur.
- **Bekleme:** `GET /v1/jobs/{id}/wait?timeout_seconds=N` (0..600). `timed_out:true`
  hata değildir; `job.status` geçici olabilir. `python -m clients.tgapi_client wait <id>` tek
  çağrı yapar; `upload --wait` / `send --wait` terminal olana kadar döngüde
  bekler (her çağrı en çok 60 sn; toplam `--wait-timeout`, vars. 1800/300 sn).
- **Flood/retry:** `FloodWaitError`/`FloodPremiumWaitError` → `seconds <=
  TGAPI_MAX_FLOOD_WAIT_S` (vars. 120) ise beklenip aynı parça tekrar denenir
  (en fazla 6 deneme); daha uzunsa iş `FLOOD_WAIT` (`retryable=true`) ile biter.
  Bağlantı hatalarında 2, 4, 8… sn backoff (6 deneme). `saveFilePart` `False`
  dönerse parça tekrar gönderilir. `progress.flood_waits` / `retries` bu
  olayları sayar.

---

## Hata kodları

| Kod | HTTP | `retryable` | Anlam / çözüm |
|---|---|:---:|---|
| `UNAUTHORIZED` | 401 | false | Anahtar yok/yanlış. `TGAPI_API_KEY` ve `X-API-Key`/Bearer başlığını kontrol edin. |
| `FORBIDDEN` | 403 | false | Erişim reddedildi. |
| `NOT_FOUND` | 404 | false | Kayıt/uç bulunamadı (job, sohbet, mesaj). |
| `VALIDATION_ERROR` | 422 | false | Alan/format hatası; `details.errors` / `details` alanına bakın. |
| `PATH_NOT_ALLOWED` | 403 | false | `file_path`/`thumbnail` izinli kökler dışında. Dosyayı `/tmp` veya ev dizini altına koyun; mutlak yol verin. |
| `FILE_NOT_FOUND` | 400 | false | Dosya yok (veya dizin). Yolun sunucuyla aynı makinede var olduğunu doğrulayın. |
| `ACCOUNT_UNKNOWN` | 404 | false | Hesap ID'si tanımlı değil; `GET /v1/accounts` ile kontrol edin. |
| `ACCOUNT_NOT_AUTHORIZED` | 409/401 | false | Session geçersiz/yetkisiz; yapılandırma sorunu. |
| `ACCOUNT_EXISTS` | 409 | false | Aynı hesap id'si zaten tanımlı (`POST /v1/accounts`). |
| `ACCOUNT_DEFAULT` | 409 | false | Varsayılan hesap kaldırılamaz (`POST /v1/accounts/{account}/remove`); önce `default_account` değiştirin. |
| `ACCOUNT_BUSY` | 409 | true | Hesap kaldırma temizliği sürerken aynı id ile yeniden **ekleme**; kısa süre sonra tekrar deneyin (aynı hesabı tekrar kaldırma `404 ACCOUNT_UNKNOWN`). |
| `SESSION_LOCKED` | 409 | false | Aynı Telegram session dosyası başka bir süreç tarafından kullanılıyor. |
| `SERVER_ALREADY_RUNNING` | 409 / başlangıç | false | Aynı `data_dir` için ikinci API süreci global `server.lock` nedeniyle başlamaz. |
| `LOGIN_FAILED` | 400 | false | Login/2FA doğrulaması başarısız; `details.reason` (`code_expired`, `too_many_attempts`) veya hatalı kod/şifre. |
| `PASSWORD_REQUIRED` | 400 | false | Hesap 2FA kullanıyor; `login/verify` gövdesine `password` ekleyin. |
| `RATE_LIMITED` | 429 | **true** | Login kod gönderimi cooldown'da veya doğrulama backoff'unda; `details.retry_after_s` kadar bekleyin. |
| `CHAT_NOT_FOUND` | 404 | false | Sohbet/kanal hedefi bulunamadı veya erişilemiyor (chat admin uçları). |
| `CHAT_WRITE_FORBIDDEN` | 403 | false | Sohbete yazma/işlem izni yok (mesaj eylemleri/chat admin). |
| `MESSAGE_ID_INVALID` | 400 | false | Telegram mesaj ID'sini reddetti (mesaj düzenle/sil). |
| `MESSAGE_ACTION_FAILED` | 502 | **true** | Mesaj eylemi sırasında sınıflandırılmamış RPC/bağlantı hatası. |
| `FILE_TOO_LARGE` | 400 | false | `part_count > max_parts`. Non-premium 2 GiB/4000 parça, premium 4 GiB/8000 parça. Dosyayı bölün. |
| `IDEMPOTENCY_CONFLICT` | 409 | false | Aynı anahtar farklı gövdeyle kullanılmış. Yeni anahtar üretin veya aynı isteği tekrarlayın. |
| `JOB_NOT_CANCELABLE` | 409 | false | Job zaten terminal; güncel durumu okuyun. |
| `JOB_NOT_RETRYABLE` | 409 | false | Yalnızca `failed`/`canceled` job'lar retry edilebilir. |
| `TARGET_INVALID` | 400 | false | Hedef çözümlenemedi (`me` | sayısal ID | `@kullanıcıadı`). |
| `NOT_A_FORUM` | 400 | false | Topic ucu/işlemi forum grubu olmayan sohbete uygulandı (`me`, normal grup/kanal). `tg_list_topics` ve `topic` yalnızca forum gruplarında; `topic` listesini `GET /v1/chats/{chat}` → `is_forum` veya `topics` ile doğrulayın. |
| `TOPIC_NOT_FOUND` | 404 | false | Forum konusu bulunamadı (`GET /v1/chats/{chat}/topics/{topic_id}`). Konu ID'sini `topics` listesiyle karşılaştırın. |
| `DUPLICATE_UPLOAD` | 409 | false | `POST /v1/uploads` `precheck:true` iken hedefte eşleşme bulundu; **job oluşmadı**. `details.matches` (nedenler: caption/size/name/hash) ve `details.scanned` alanlarına bakın; yeni kopya gerçekten isteniyorsa `precheck` olmadan (veya yeni `idempotency_key` ile) tekrar deneyin. Ayrıntı: [Mükerrer ön kontrol](#mükerrer-ön-kontrol-precheck). |
| `NO_MEDIA` | job error (400 eşdeğeri) | false | İndirme kaynağı mesajda medya/belge yok (metin/servis mesajı). `media` alanı dolu bir mesaj seçin (`GET /v1/messages`). Job `failed` olur (`isError:false` MCP'de). |
| `LINK_INVALID` | 400 | false | `message_link` desteklenen biçimde değil. Kabul: `https://t.me/c/<internal>/<msg>`, `https://t.me/c/<internal>/<topic>/<msg>`, `https://t.me/<kullanıcıadı>/<msg>`, `https://t.me/<kullanıcıadı>/<topic>/<msg>` (http/https veya şemasız). |
| `DEST_INVALID` | 400 | false | `dest_dir` var olan bir **dosya** (dizin değil). `filename` güvenli tek ad değilse (yol ayırıcı/`..`) → `422 VALIDATION_ERROR`; kök dışı `dest_dir` → `403 PATH_NOT_ALLOWED`. |
| `MESSAGE_NOT_FOUND` / `NOT_FOUND` | job failed (404 eşdeğeri) / 404 | false | Kaynak mesaj bulunamadı: indirmede `chat`/`message_id` veya link (`POST /v1/downloads` job `failed` + `MESSAGE_NOT_FOUND`, 404 eşdeğeri); yanıtta geçersiz `reply_to_message_id` (job `failed` + `MESSAGE_NOT_FOUND`, mesaj gitmez); albümde hedef sohbette olmayan `reply_to_message_id` (job `failed` + `MESSAGE_NOT_FOUND`, 404 eşdeğeri, mesaj gitmez); mesaj düzenle/sil/react/pin'de `message_id` 1..2147483647 dışı veya yok (doğrudan 404 `MESSAGE_NOT_FOUND`); webhook/QR gibi doğrudan kayıt yokluğunda 404 zarfı (`NOT_FOUND`). |
| `DOWNLOAD_FAILED` | 502 | **true** | İndirme sırasında ağ/medya hatası; `.part` temizlenir. `retry` veya yeni `POST /v1/downloads` ile tekrar deneyin. |
| `FORWARD_FAILED` | 502 | **true** | İletme (Telegram forward) sırasında RPC/bağlantı hatası (job `failed`). `retry` veya yeni `POST /v1/forward` ile tekrar deneyin; kaynak/hedef erişimini doğrulayın. |
| `FORWARD_NOT_ALLOWED` | 403 | false | Kaynak sohbet/mesaj iletmeyi yasaklıyor (`ChatForwardsRestrictedError`; korunan içerik `noforwards`; job `failed`). Yeniden denemek işe yaramaz; içeriği `tg_download` + `tg_upload_file` ile ayrı gönderin. |
| `METHOD_NOT_ALLOWED` | 405 | false | Bu yolda o metot yok: HTTP `DELETE` hiçbir yolda yoktur (webhook silme için `PATCH {"enabled":false}`; mesaj silme için `POST /v1/messages/delete`). |
| `VIDEO_METADATA_FAILED` | 400 | false | `as=video` için `ffprobe` başarısız; `as=auto`/`document` deneyin. |
| `FLOOD_WAIT` | 429 | **true** | Telegram flood beklemesi (`TGAPI_MAX_FLOOD_WAIT_S` üstü). Bekleyip `retry` veya yeni istekle deneyin. |
| `UPLOAD_FAILED` | 502 | **true** | Yükleme/bağlantı hatası (albümde `sendMultiMedia` RPC hatası dahil); backoff ile tekrar deneyin. |
| `INTERNAL` | 500 | **true** | Sunucu iç hatası; `request_id` ile loglara bakın. |
| `SERVER_RESTARTED` | job error | **true** | Sunucu yeniden başladı; `retry` ile yeniden deneyin. |
| `CANCELED` | job error | false | İş iptal edildi (`cancel`). |

İstemci/MCP tarafı ek kodlar: `CONNECTION_ERROR` (retryable=true — sunucu kapalı),
`TIMEOUT` (true), `CONFIG_ERROR` (false — API anahtarı yok), `INVALID_RESPONSE`
(true — yanlış port/URL), `USAGE_ERROR` (false — CLI kullanım hatası),
`UNKNOWN_TOOL` / `INVALID_ARGUMENTS` / `VALIDATION_ERROR` (false — MCP; son
ikisi araç argümanı doğrulaması HTTP'ye gitmeden döner). Webhook `test` ucu
teslim başarısız olsa da HTTP 200 + `delivered:false` döner (hata zarfı değil);
webhook silme ucu yoktur (DELETE → 405).

> **Önceki batch hata kodları (tarihsel):** `DUPLICATE_UPLOAD`, `NO_MEDIA`,
> `LINK_INVALID`, `DEST_INVALID`, `DOWNLOAD_FAILED`, `FORWARD_FAILED`,
> `FORWARD_NOT_ALLOWED` (+ `MESSAGE_NOT_FOUND`).
> `NO_MEDIA`/`MESSAGE_NOT_FOUND`/`FORWARD_FAILED`/`FORWARD_NOT_ALLOWED`
> çoğunlukla **job `failed`** olarak gelir (`isError:false`); `LINK_INVALID`/
> `DEST_INVALID`/`DUPLICATE_UPLOAD` ise doğrudan 4xx zarfıdır (`isError:true`).
> **Wave 1 hata kodları:** `ACCOUNT_EXISTS`, `ACCOUNT_DEFAULT`, `ACCOUNT_BUSY`,
> `SESSION_LOCKED`, `SERVER_ALREADY_RUNNING`, `LOGIN_FAILED`,
> `PASSWORD_REQUIRED`, `RATE_LIMITED`, `CHAT_NOT_FOUND`,
> `CHAT_WRITE_FORBIDDEN`, `MESSAGE_ID_INVALID`, `MESSAGE_ACTION_FAILED`
> (ayrıntı: [CONTRACT.md §20–§23](CONTRACT.md)).

> **AI/otomasyon için:** yalnızca `retryable=true` hatalarda artan backoff (2, 4,
> 8… sn, en fazla 6 deneme) uygulayın; `retryable=false` ise isteği düzeltin.
> Ayrıntı: [docs/AI_KULLANIM.md](docs/AI_KULLANIM.md).

---

## AI kullanımı

- **[llms.txt](llms.txt)** — AI/LLM için kısa özet, uç listesi, hata kodları,
  MCP araçları ve dosya bağlantıları (tek dosyada).
- **[docs/AI_KULLANIM.md](docs/AI_KULLANIM.md)** — adım adım akış (health →
  dry_run → upload → wait → doğrulama), **arama ile bölüm bulma → yanıt**,
  **precheck → upload**, **webhook/SSE ile otomasyon (Stremio)**, **indirme**,
  medya doğrulaması, idempotency, hata/retry tablosu, yasaklar, örnek
  curl/Python/MCP çağrıları, örnek prompt'lar.
- **[docs/openapi.json](docs/openapi.json)** — OpenAPI 3.1.0; LLM'ler veya
  kod üreticileri doğrudan okuyabilir (güvenlik şemaları: `ApiKeyAuth`,
  `BearerAuth`).
- **[clients/tgapi_mcp/](clients/tgapi_mcp/)** — AI istemcilerinin araç olarak
  kullanabileceği MCP stdio sunucusu (aşağıda).
- **[clients/tgapi_client/](clients/tgapi_client/)** — AI ajanlarının alt süreç olarak
  çağırabileceği CLI (`--json` ile makine okunur çıktı, çıkış kodları 0/1/2).

**Altın kurallar (özet):** HTTP `DELETE` yok; mesaj silme yalnız açık kullanıcı
isteğiyle `POST /v1/messages/delete` (geri alınamaz) — testler/otomasyon kendi
kendine silmez; testte yalnızca `test` hesabı; gerçek gönderim yalnızca `me`;
gruplara test mesajı gönderme (search/topics/precheck salt okunur); büyük
dosyada önce `dry_run`; mükerrer kontrol için `precheck`; 2 GiB/4 GiB sınırı;
aynı hesapta tek iş; yalnızca `retryable=true` hatalarda tekrar; webhook'ta
`X-TGAI-Delivery` ile idempotent ol; API anahtarını sızdırma. Tam liste:
[AI_KULLANIM.md §2](docs/AI_KULLANIM.md#2-altın-kurallar-ihlal-etmeyin).

---

## MCP kurulumu

`clients.tgapi_mcp` (`python -m clients.tgapi_mcp`), **MCP (Model Context Protocol) stdio** sunucusudur: JSON-RPC
2.0, satır başına JSON (MCP standardı; `Content-Length` çerçeveleme de kabul
edilir). Yalnızca Python standart kütüphanesi + yerel `clients.tgapi_client` kullanır.
stdout'a **yalnızca JSON-RPC** yazar; loglar stderr'e gider.

### Elle çalıştırma / hızlı kontrol

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api

# ping → {"jsonrpc":"2.0","id":1,"result":{}}
echo '{"jsonrpc":"2.0","id":1,"method":"ping"}' | .venv/bin/python -m clients.tgapi_mcp

# Duman testi: initialize → notifications/initialized → ping → tools/list →
# tg_health → hata yolları → varsayılan protocolVersion
.venv/bin/python examples/mcp/mcp_test.py
```

MCP istemcisi süreci kendisi başlatır; `telegram-api/` dizininde
`python3 -m clients.tgapi_mcp` komutu (stdio) yeterlidir. API anahtarı ve URL ortamdan, yoksa `telegram-api/.env`'den okunur;
ek ortam değişkeni vermek zorunlu değildir:

```bash
# İsteğe bağlı: farklı sunucu/anahtar ile
TGAPI_URL=http://127.0.0.1:8099 TGAPI_API_KEY="$(grep '^TGAPI_API_KEY=' .env | cut -d= -f2-)" \
  .venv/bin/python -m clients.tgapi_mcp
# veya: .venv/bin/python -m clients.tgapi_mcp --url http://127.0.0.1:8099
```

### Desteklenen MCP metotları

| Metot | Davranış |
|---|---|
| `initialize` | İstemcinin `protocolVersion` değerini **yankılar**; yoksa `"2024-11-05"`. `capabilities.tools`, `serverInfo {name:"tg-ai-panel", version:"0.1.0"}`, `instructions` döner. |
| `notifications/initialized` | Bildirim; **yanıt yok**. (Tüm bildirimler yanıtsızdır.) |
| `ping` | `{}` döner. |
| `tools/list` | 46 araç + JSON Schema girdileri. |
| `tools/call` | `{content:[{type:"text", text:"<JSON>"}], isError: bool}`. Bilinmeyen araç/eksik argüman → `isError:true` + açıklayıcı JSON. |
| `resources/list`, `resources/templates/list`, `prompts/list` | Boş listeler (istemci uyumluluğu). |
| Bilinmeyen metot | JSON-RPC `-32601`; geçersiz JSON `-32700`; geçersiz istek `-32600`. |

### Araçlar

| Araç | Zorunlu | Opsiyonel | Dönen `data` |
|---|---|---|---|
| `tg_health` | — | — | health verisi (`status`, `aes_backend`, `accounts`, `jobs`…) |
| `tg_list_accounts` | — | `account` | hesap listesi; `account` verilirse profil (bağlanır) |
| `tg_upload_file` | `file_path` | `target`, `topic`, `caption`, `account`, `as`, `concurrency`, `part_size_kb`, `thumbnail`, `parse_mode`, `supports_streaming`, `dry_run`, `idempotency_key`, `precheck`, `reply_to_message_id`, `wait_seconds` | job; `wait_seconds>0` ise `{job, timed_out}`; `precheck=true` + eşleşme → `isError:true` + `DUPLICATE_UPLOAD` |
| `tg_send_message` | `target`, `text` | `topic`, `account`, `parse_mode`, `silent`, `idempotency_key`, `reply_to_message_id`, `wait_seconds` | job; `wait_seconds>0` ise `{job, timed_out}` |
| `tg_get_job` | `job_id` | — | job |
| `tg_wait_job` | `job_id` | `timeout_seconds` (vars. 60; 0 = anında durum; 0..3600) | `{job, timed_out}` |
| `tg_list_chats` | — | `account`, `limit` (1..100), `query` | `{items, count}` |
| `tg_list_topics` | `chat` | `account`, `limit` (1..100; vars. 50), `q` | `{chat, items:[TopicItem], count}` (forum değilse `NOT_A_FORUM`) |
| `tg_get_messages` | `chat` | `account`, `limit` (1..100), `offset_id`, `topic` (forum konu ID'si) | `{items, count}`; `topic` verilirse yalnız o konu; `media.document.duration/width/height` |
| `tg_search` | `q` (1..200) | `chat`, `topic`, `limit` (1..100), `offset_id`, `account` | `{query, scope:{global,chat,topic}, items:[{chat,message}], count}` (salt okunur; `NOT_A_FORUM`, `VALIDATION_ERROR`) |
| `tg_precheck_upload` | `file_path`, `target` | `topic`, `caption`, `hash`, `scan_limit` (1..200), `account` | `{exists, matches:[{source,message_id,job_id,date,caption,reasons,document}], scanned, target, topic, file:{path,name,size,sha256}, query}` (salt okunur; job oluşturmaz) |
| `tg_download` | `dest_dir` (`message_link` VEYA `chat`+`message_id`) | `message_link`, `chat`, `message_id`, `filename`, `account`, `idempotency_key`, `wait_seconds` | job (`kind=download`); `wait_seconds>0` ise `{job, timed_out}`; `result:{source,path,file_name,size,sha256,media_type,duration,width,height,dest_dir,verification}`; medya yoksa job `failed` + `NO_MEDIA` (`isError:false`) |
| `tg_forward` | `target` (`message_link` VEYA `chat`+`message_id`) | `message_link`, `chat`, `message_id`, `target`, `topic`, `hide_author`, `drop_media_captions`, `account`, `idempotency_key`, `wait_seconds` | job (`kind=forward`); `wait_seconds>0` ise `{job, timed_out}`; `result:{message_id,chat_id,topic,date,source,hide_author,drop_media_captions,forwarded_from,verification}`; kısıtlı içerikte job `failed` + `FORWARD_NOT_ALLOWED` (`isError:false`) |
| `tg_send_album` | `items` (1..10 öğe; her öğede `file_path`), `target` | `items[].caption`, `items[].parse_mode`, `items[].as`, `items[].supports_streaming`, `items[].thumbnail`, `topic`, `reply_to_message_id`, `silent`, `part_size_kb`, `concurrency`, `account`, `idempotency_key`, `wait_seconds` | job (`kind=album`); `wait_seconds>0` ise `{job, timed_out}`; `result:{chat_id,topic,date,count,message_ids,grouped,grouped_id,reply_to,reply_to_message_id,silent,groups:[{indexes,message_ids,grouped_id,grouped}],items:[{index,message_id,file_name,size,sha256,media_type,subtitle,grouped_id,document,verification}],verification:{count,all_size_ok,grouped},...}`; aynı sınıf tek grup, karışık sınıf (video + `.srt`) ayrı ardışık mesajlar (`grouped=false`, `groups` 2 tek-öğeli koşu, yine tek job); job `failed` olsa bile `isError:false` |

`tg_upload_file` `file_path` için mutlak yol önerilir; göreli yollar MCP
sürecinin çalışma dizinine göre mutlaklaştırılır. `dry_run=false` iken `target`
zorunludur (yoksa `isError:true` + `VALIDATION_ERROR` döner; istek HTTP'ye
gitmez). `wait_seconds` 0..3600 arasıdır; 0/yoksa yalnızca job oluşturulur.
`tg_list_topics` salt okunur konu listesidir; `tg_get_messages`'a `topic`
verilirse sohbet forum grubu olmalıdır (`NOT_A_FORUM`), dönen mesajların
`reply_to` alanı konuya işaret eder. `tg_search` salt okunur aramadır
(`q` zorunlu; `chat` yoksa global, `chat`+`topic` forum konusu); `tg_precheck_upload`
salt okunur mükerrer kontroldür (job oluşturmaz); `tg_download` yalnız medya
indirir (mesaj göndermez/silmez); `tg_forward` Telegram forward olarak iletir
(içerik yeniden yüklenmez; `hide_author` orijinal göndereni gizler;
`drop_media_captions` `hide_author=true` ister; `wait_seconds>0` iken job
`failed` olsa bile `isError:false` döner). `tg_upload_file(precheck=true)` eşleşmede
`isError:true` + `DUPLICATE_UPLOAD` + `details.matches` + `hint` döner.
`tg_send_album` 1..10 dosyayı tek job'da gönderir; aynı sınıf öğeler (tümü video
veya tümü belge) tek Telegram medya grubunda birleşir (`grouped=true`), karışık
sınıf (video + `.srt`/`.vtt` altyazı) ayrı ardışık mesajlarda gider
(`grouped=false`, `result.groups`) ama yine tek job'dur (ikinci kuyruk yok;
`dry_run` yok; öğeler sırayla yüklenir; `.srt`/`.vtt`/`.ass`/`.ssa` auto'da
doküman; altyazının istemcide videoya otomatik bağlanması doğrulanmadı). İstemci
doğrulaması: `items` yok/boş/>10, öğede `file_path` yok/boş, `target` boş →
`isError:true` + `VALIDATION_ERROR` (HTTP'ye gitmez); `wait_seconds>0` iken job
`failed` olsa bile `isError:false` döner.
**MCP araçları (toplam 46):** mevcut 14 (`tg_health`, `tg_list_accounts`,
`tg_upload_file`, `tg_send_message`, `tg_get_job`, `tg_wait_job`,
`tg_list_chats`, `tg_get_messages`, `tg_list_topics`, `tg_search`,
`tg_precheck_upload`, `tg_download`, `tg_forward`, `tg_send_album`) + yeni 32:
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

Webhook MCP araçları (`tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`,
`tg_update_webhook`, `tg_test_webhook`, `tg_list_webhook_deliveries`) ve SSE
için `tg_job_events` mevcuttur; CLI alternatifi `python -m clients.tgapi_client webhook/events`
veya `curl -N` kullanılır. Topic ayrıntıları:
[Forum konuları (topics)](#forum-konuları-topics); yeni akışlar:
[Arama](#arama-search), [Mükerrer ön kontrol](#mükerrer-ön-kontrol-precheck),
[İndirme](#indirme-downloads), [İletme](#iletme-forward), [Albüm](#albüm-albums),
[Yanıt](#yanıt-reply).

**`tools/call` yanıtı:** `text` içindeki JSON başarıda
`{"ok":true,"data":<sonuç>,"request_id":"req_..."}`, hatada
`{"ok":false,"error":{"code","message","retryable","details"},"request_id":...,
"hint":"..."}` olur. `isError:true` yalnızca API/doğrulama/taşıma hatasıdır;
job'ın kendisi `failed`/`canceled` olduysa `isError:false` döner — job
verisindeki `status`/`error` alanlarına bakın. `timed_out:true` da hata değildir.

### Claude Desktop / Claude Code

`claude_desktop_config.json` (Claude Desktop) veya proje `.mcp.json`:

```json
{
  "mcpServers": {
    "tg-ai-panel": {
      "command": "/home/claudecodexsever/Projeler/3/telegram-api/.venv/bin/python",
      "args": ["-m", "clients.tgapi_mcp"],
      "env": {"PYTHONPATH": "/home/claudecodexsever/Projeler/3/telegram-api"},
      "cwd": "/home/claudecodexsever/Projeler/3/telegram-api"
    }
  }
}
```

`TGAPI_API_KEY` yazmak zorunlu değildir: `clients.tgapi_mcp` proje dizinindeki
`.env`'i kendisi okur. Farklı bir sunucu/anahtar için `"env"` bloğu ekleyin:

```json
"env": {"TGAPI_URL": "http://127.0.0.1:8099"}
```

### Cursor

`.cursor/mcp.json` (proje) veya global Cursor MCP ayarları:

```json
{
  "mcpServers": {
    "tg-ai-panel": {
      "command": "/home/claudecodexsever/Projeler/3/telegram-api/.venv/bin/python",
      "args": ["-m", "clients.tgapi_mcp"],
      "env": {"PYTHONPATH": "/home/claudecodexsever/Projeler/3/telegram-api"},
      "cwd": "/home/claudecodexsever/Projeler/3/telegram-api"
    }
  }
}
```

### DSH ve diğer MCP istemcileri

Herhangi bir MCP stdio istemcisi için tek gereken: **komut** olarak
`/home/claudecodexsever/Projeler/3/telegram-api/.venv/bin/python` (veya sistem
`python3`), **argüman** olarak
`-m clients.tgapi_mcp`; `cwd` olarak
`/home/claudecodexsever/Projeler/3/telegram-api` (modül çözümü için), ortamda `TGAPI_URL`/`TGAPI_API_KEY` opsiyonel
(yoksa `.env`). DSH'de MCP sunucu tanımı, kullandığınız DSH sürümünün
profil/oturum MCP ayarlarına aynı stdio komutu olarak eklenir (arayüzde MCP
ekleme alanı sürüme göre değişebilir; stdio komutu yukarıdakiyle aynıdır).
MCP'yi desteklemeyen bir istemci için alternatifler: REST (`/openapi.json`),
CLI (`python -m clients.tgapi_client --json`) veya `llms.txt`.

**Test:** `TGAPI_MCP_TEST_VERBOSE=1 .venv/bin/python examples/mcp/mcp_test.py`
(**68 kontrol**: initialize/protocolVersion yankısı, bildirime yanıt olmaması,
ping, tools/list **46 araç** şeması (`tg_search`, `tg_precheck_upload`,
`tg_download`, `tg_forward`, `tg_send_album`, `precheck`/`reply_to_message_id` dahil), tg_health, salt okunur
topic okuma (`tg_list_topics` + `tg_get_messages(topic=...)`), salt okunur
arama (global + chat+topic, msg 256; boş `q` → `VALIDATION_ERROR`),
salt okunur precheck (msg 256 caption eşleşmesi + yanlış caption; `file.sha256`),
`tg_download` yalnız şema/istemci doğrulaması (gerçek indirme çağrısı YOK),
`tg_forward` yalnız şema/istemci doğrulaması (gerçek iletme çağrısı YOK;
target/kaynak doğrulama, `hide_author`sız `drop_media_captions` hatası),
`tg_send_album` yalnız şema/istemci doğrulaması (gerçek albüm gönderimi YOK;
items yok/boş/11+, öğede `file_path` yok/boş, `target` yok/boş),
hata yolları (`NOT_A_FORUM` ve `VALIDATION_ERROR` dahil), bilinmeyen metot,
stdout/stderr ayrımı, varsayılan `2024-11-05`). Arama/precheck/topic çağrıları
için `.env`'deki API anahtarı kullanılır; sunucu ayakta olmalıdır. Test
`/tmp`'de küçük bir dosya üretir ve siler; mesaj göndermez.

---

## Python istemcisi (`clients.tgapi_client`)

Stdlib `urllib.request` tabanlı, bağımlılıksız istemci + CLI. Hem kütüphane
(`TGAPIClient`, `wait_for_job`, `ApiError`) hem komut satırı aracıdır.

**Yapılandırma:** `TGAPI_URL` (vars. `http://127.0.0.1:8099`) ve
`TGAPI_API_KEY` (ortam değişkeni; yoksa `telegram-api/.env`). `--url` ile de
verilebilir. `/v1/health` anahtarsız çalışır.

```bash
.venv/bin/python -m clients.tgapi_client --help
.venv/bin/python -m clients.tgapi_client <komut> --help
```

| Komut | Ne yapar |
|---|---|
| `health` | `GET /v1/health` (anahtarsız) |
| `accounts [--account ID]` | Hesap listesi; `--account` ile profil (`GET /v1/accounts/{id}`) |
| `upload --path DOSYA [--target HEDEF] [--topic N] [--caption M] [--as auto\|video\|document] [--account H] [--concurrency N] [--part-size-kb 128\|256\|512] [--thumbnail auto\|none\|YOL] [--no-streaming] [--parse-mode html\|md] [--dry-run] [--precheck] [--reply-to MSG_ID] [--idempotency-key K] [--wait [--wait-timeout SN]]` | Upload job'ı; `--dry-run` mesaj göndermez; `--precheck` eşleşmede 409 `DUPLICATE_UPLOAD` (job yok; `--wait` gerekmez); `--reply-to` mesaja yanıt; `--wait` terminal olana kadar `/wait` döngüsü |
| `send --target HEDEF --text METİN [--topic N] [--account H] [--parse-mode html\|md] [--silent] [--reply-to MSG_ID] [--idempotency-key K] [--wait [--wait-timeout SN]]` | Metin mesajı job'ı; `--reply-to` mesaja yanıt |
| `job JOB_ID` | Job durumu (`GET /v1/jobs/{id}`) |
| `wait JOB_ID [--timeout 60]` | `GET /v1/jobs/{id}/wait?timeout_seconds=N` (tek çağrı, 0..600); `data:{job,timed_out}` yazdırır |
| `jobs [--account H] [--status D] [--kind upload\|send_message\|download\|forward\|album] [--limit N] [--offset N]` | Job listesi (`--status` `downloading` dahil; `--kind` `forward`/`album` dahil) |
| `cancel JOB_ID` / `retry JOB_ID` | İptal / yeniden deneme |
| `chats [--account H] [--limit N] [--query M] [--chat SOHBET]` | Diyalog listesi; `--chat` ile tek sohbet çözümleme |
| `messages --chat SOHBET [--account H] [--limit N] [--offset-id ID] [--topic ID]` | Mesaj listesi (salt okunur; `--chat` zorunlu); `--topic` verilirse yalnız o forum konusunun mesajları |
| `topics --chat SOHBET [--account H] [--limit N] [--q METİN] [--topic-id ID]` | Forum konuları (salt okunur; `--chat` zorunlu). `--topic-id` yoksa liste (varsayılan insan çıktısı: tablo; `--json` ile tek satır zarf); `--topic-id` ile tek konu detayı |
| `search --q METİN [--chat SOHBET] [--topic ID] [--limit N] [--offset-id ID] [--account H]` | Mesaj arama (salt okunur; `GET /v1/search`). İnsan çıktısı: kapsam + her sonuç için sohbet/mesaj özeti (medya/süre/çözünürlük); `--json` zarf. `--q ""` → çıkış 2; `--topic` `--chat`'siz → çıkış 2; API `NOT_A_FORUM`/`422` → çıkış 1 |
| `precheck --path DOSYA --target HEDEF [--topic N] [--caption METİN] [--hash SHA256] [--scan-limit N] [--account H]` | Mükerrer ön kontrol (salt okunur; `POST /v1/uploads/precheck`, job oluşturmaz). İnsan çıktısı: `exists`, eşleşmeler (msg/job, nedenler, caption, belge), tarama sayıları; `--json` zarf. `--target` yok → çıkış 2 |
| `download (--message-link URL \| --chat SOHBET --message-id N) --dest-dir DIZIN [--filename AD] [--account H] [--idempotency-key K] [--wait [--wait-timeout SN]]` | İndirme job'ı (`POST /v1/downloads`; `kind=download`). Kaynak yok/çift → çıkış 2. `--wait` insan çıktısı: kaynak, dosya yolu, boyut, sha256, medya bilgisi, `size_ok`; `--json` zarf. `--wait-timeout` vars. 1800 sn |
| `forward (--message-link URL \| --chat SOHBET --message-id N) --target HEDEF [--topic N] [--hide-author] [--drop-media-captions] [--account H] [--idempotency-key K] [--wait [--wait-timeout SN]]` | İletme job'ı (`POST /v1/forward`; `kind=forward`). Kaynak yok/çift, `--chat`/`--message-id` eksik veya `--drop-media-captions` `--hide-author`'sız → çıkış 2. `--wait` insan çıktısı: kaynak, hedef, gönderen, `hide_author`/`drop_media_captions`, doğrulama (`author_hidden`/`caption_dropped`) ve hata özeti; `--json` zarf. `--wait-timeout` vars. 600 sn |
| `album --file YOL[::CAPTION] [--file ...] --target HEDEF [--topic N] [--reply-to MSG_ID] [--silent] [--part-size-kb 128\|256\|512] [--concurrency 1-32] [--account H] [--idempotency-key K] [--wait [--wait-timeout SN]]` | Albüm/çoklu dosya job'ı (`POST /v1/albums`; `kind=album`; 1..10 öğe tek job; aynı sınıf öğeler tek Telegram medya grubu, karışık sınıf video + `.srt` ayrı ardışık mesajlar `grouped=false`; `dry_run` yok). `--file` tekrarlıdır; değer `yol` veya `yol::caption` (caption içinde `::` yok). `--file`/`--target` eksik, >10 öğe, birden fazla `::` veya geçersiz `--concurrency`/`--topic`/`--reply-to` → çıkış 2 (HTTP isteği yok). `--wait` insan çıktısı: chat, `count`, `message_ids`, `grouped_id`, koşular (`groups`) ve öğe tablosu (dosya/message_id/boyut/tür/sha256) + hata özeti; `--json` zarf. `--wait-timeout` vars. 1800 sn |
| `webhook list\|create\|get\|patch\|test\|deliveries ...` | Webhook REST uçları (MCP webhook araçları da var; DELETE yok). `create --hook-url URL [--events OLAY]... [--secret SIR] [--account H] [--disabled]`; `patch ID [--hook-url URL] [--events OLAY]... [--secret SIR] [--account H] [--enabled\|--disabled]`; `test ID` gerçek POST atar; `deliveries ID [--limit N]`. `--url` API taban adresidir; webhook hedefi `--hook-url`'dur |
| `events JOB_ID [--timeout-seconds 1-300]` | SSE akışı (`GET /v1/jobs/{id}/events`): `event:`/`data:` satırlarını ham yazar (`curl -N` gibi); `event: end` `status=done` ise çıkış 0, aksi 1; job yok/401 → API hatası (çıkış 1) |

**Genel bayraklar:** `--json` (komuttan önce veya sonra), `--url URL`,
`--version`, `-h/--help`.

**Çıktı ve çıkış kodları:**

- Varsayılan: başarılı yanıtın `data` alanı okunaklı JSON olarak stdout'a;
  hatalar insan dostu çok satırlı metin olarak stderr'e (`API hatası: KOD (HTTP N)`,
  mesaj, `retryable`, `request_id`, `details`). **İstisna:** `topics` komutu
  `--json` yokken tablo (ID, BAŞLIK, TOP_MSG, OKUNMAMIŞ, DURUM) veya
  `--topic-id` ile okunaklı detay yazar.
- `--json`: başarılı ve hatalı yanıtların **tümü** tek satır JSON zarf olarak
  stdout'a (hata: `{"ok":false,"error":{...},"request_id":...}`; `topics
  --json` dahil). Betikler/ajanlar için önerilir; JSON modunda stdout temizdir.
- Çıkış kodları: **0** başarılı; **1** API/ağ hatası, ya da `wait`/`--wait`
  sonunda iş `failed`/`canceled` veya bekleme zaman aşımı; **2** kullanım /
  yapılandırma hatası (geçersiz argüman, eksik `--target`, eksik API anahtarı).
- `job`/`jobs`/`chats`/`messages`/`search`/`precheck`: sorgu başarılıysa iş
  durumu ne olursa olsun 0 (`precheck` `exists=false` de başarıdır → 0).
- `upload --wait` / `send --wait`: son job'ı yazdırır (böylece `.result.message_id`
  doğrudan okunur); `done` → 0, `failed`/`canceled`/zaman aşımı → 1.
- `download --wait`: `--json` yokken insan dostu özet (path/size/sha256/medya/
  doğrulama) yazar; `done` → 0, `failed`/`canceled`/zaman aşımı → 1
  (`NO_MEDIA`/`LINK_INVALID` gibi iş hatalarında `failed` → 1). `--wait` yoksa
  job'ı JSON yazar → 0.
- `forward --wait`: `--json` yokken kaynak/hedef/gönderen/doğrulama özetini ve
  `failed` ise hata satırını yazar; `done` → 0, `failed`/`canceled`/zaman
  aşımı → 1 (`FORWARD_NOT_ALLOWED`/`FORWARD_FAILED` dahil). `--wait` yoksa
  job'ı JSON yazar → 0.
- `album --wait`: `--json` yokken hedef, `count`, `message_ids`, `grouped`/
  `grouped_id`, koşular (`groups`), öğe tablosu (dosya/message_id/boyut/tür/sha256) ve doğrulama
  özetini yazar; `done` → 0, `failed`/`canceled`/zaman aşımı → 1
  (`UPLOAD_FAILED`/`FLOOD_WAIT`/`VIDEO_METADATA_FAILED` dahil). `--wait` yoksa
  job'ı JSON yazar → 0.
- `webhook`: başarılı REST yanıtı → 0; API hatası (409/404/422/405…) → 1;
  `test` teslim başarısız olsa da HTTP 200 → 0 (`delivered:false` veride).
- `events`: yalnız `event: end` + `status=done` → 0; `failed`/`canceled`/
  `timeout`/bağlantı kopması → 1.
- `wait`: `{job, timed_out}` yazdırır; `done` → 0, aksi (failed/canceled/timed_out) → 1.

```bash
# Güvenli dry-run + bekle (JSON zarf)
.venv/bin/python -m clients.tgapi_client upload --path /tmp/tgapi_dry.bin --dry-run --wait --json

# Gerçek: `me` hedefine küçük dosya; idempotency + otomatik bekleme
.venv/bin/python -m clients.tgapi_client upload --path /tmp/tgapi_kucuk.txt --target me \
  --caption "TGAPI istemci testi" --idempotency-key istemci-001 --wait --json

# Metin mesajı `me` hedefine
.venv/bin/python -m clients.tgapi_client send --target me --text "TGAPI test mesajı" --wait --json

# Job bekleme (tek çağrı) ve durum
.venv/bin/python -m clients.tgapi_client wait job_1a2b3c4d5e6f --timeout 60
.venv/bin/python -m clients.tgapi_client job job_1a2b3c4d5e6f --json

# Hata durumunda: stderr'de güzel zarf, çıkış 1
.venv/bin/python -m clients.tgapi_client upload --path /etc/passwd --dry-run

# Forum konuları (salt okunur): tablo, tek konu, arama, JSON zarf, konu mesajları
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --limit 3
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --topic-id 180
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --q "Sezon 07" --json
.venv/bin/python -m clients.tgapi_client messages --chat -1003930719892 --topic 154 --limit 3

# Topic hataları: me → NOT_A_FORUM; olmayan konu → TOPIC_NOT_FOUND (çıkış 1)
.venv/bin/python -m clients.tgapi_client topics --chat me --json
.venv/bin/python -m clients.tgapi_client topics --chat -1003930719892 --topic-id 999999

# Yeni komutlar: arama, precheck, indirme, webhook, SSE (ayrıntı: ilgili bölümler)
.venv/bin/python -m clients.tgapi_client search --q "Regular Show" --limit 3
.venv/bin/python -m clients.tgapi_client search --q Eileen --chat -1003930719892 --topic 180 --json
.venv/bin/python -m clients.tgapi_client precheck --path /tmp/kucuk.bin --target me --caption "olmayan"
.venv/bin/python -m clients.tgapi_client send --target me --text "yanıt" --reply-to 450 --wait
.venv/bin/python -m clients.tgapi_client download --chat me --message-id 444 --dest-dir /tmp/tgapi_indirilenler --wait
.venv/bin/python -m clients.tgapi_client forward --chat me --message-id 480 --target me --wait
.venv/bin/python -m clients.tgapi_client album --file "/tmp/bolum.mp4::🎬 Bölüm 1" --file /tmp/bolum.srt --target me --wait
.venv/bin/python -m clients.tgapi_client album --file /tmp/a.txt --file "/tmp/b.txt::ikinci" --target me --silent --wait --json
.venv/bin/python -m clients.tgapi_client jobs --kind album --limit 5
.venv/bin/python -m clients.tgapi_client webhook list
.venv/bin/python -m clients.tgapi_client webhook patch wh_... --disabled
.venv/bin/python -m clients.tgapi_client events job_1a2b3c4d5e6f --timeout-seconds 60
```

**Kütüphane metotları (yeni):** `client.search(q, chat=..., topic=..., limit=..., offset_id=..., account=...)`,
`client.precheck_upload(body)`, `client.create_download(body)`, `client.create_forward(body)`,
`client.create_album(body)`,
`client.webhooks()`, `client.create_webhook(body)`, `client.webhook(id)`,
`client.update_webhook(id, body)`, `client.test_webhook(id)`,
`client.webhook_deliveries(id, limit=...)` ve SSE için
`client.job_events(job_id, timeout_seconds=...)` (satır satır üreteç; `list()` ile
tüketilebilir). Ham akış örneği: `for line in client.job_events(job_id): print(line)`.

**Kütüphane olarak:**

```python
import sys
sys.path.insert(0, "/home/claudecodexsever/Projeler/3/telegram-api")
from clients.tgapi_client import TGAPIClient, wait_for_job, ApiError

client = TGAPIClient()                      # TGAPI_URL + TGAPI_API_KEY (env/.env)
print(client.health()["status"])            # "ok"
job = client.create_upload({"file_path": "/tmp/test.bin", "dry_run": True})
final_job, timed_out, _ = wait_for_job(client, job["id"], total_timeout=180)
print(final_job["status"], final_job.get("result"))

# Forum konuları (salt okunur): listele → seç → konu mesajlarını oku
topics = client.topics("-1003930719892", limit=5)       # {chat, items, count}
print(topics["chat"]["is_forum"], len(topics["items"]))
topic = client.topic("-1003930719892", 180)             # {chat, topic}
sezon06 = client.messages(chat="-1003930719892", topic=154, limit=3)
print(topic["topic"]["title"], sezon06["count"])

# Arama + precheck (salt okunur)
found = client.search("Eileen", chat="-1003930719892", topic=180, limit=5)
msg_id = found["items"][0]["message"]["id"]              # 256
pre = client.precheck_upload({"target": "-1003930719892", "topic": 180,
                              "caption": found["items"][0]["message"]["text"],
                              "file_path": "/tmp/kucuk.bin"})
print(pre["exists"], pre["matches"][0]["reasons"])

# İndirme job'ı (salt okuma; /tmp'ye yazar) — gerçek indirme çağrısı yapar
# dl = client.create_download({"chat": "me", "message_id": 444,
#                              "dest_dir": "/tmp/tgapi_indirilenler"})
# final, timed_out, _ = wait_for_job(client, dl["id"], total_timeout=300)
# print(final["status"], (final.get("result") or {}).get("path"))

# Webhook'lar (REST; MCP webhook araçları da var)
print(client.webhooks()["count"])
# hook = client.create_webhook({"url": "http://127.0.0.1:8765/hook",
#                               "events": ["job.done"], "secret": "en-az-8-karakter"})
# client.update_webhook(hook["id"], {"enabled": False})   # silme yok; devre dışı
```

`client.last_request_id` son çağrının `request_id`'sini tutar. Tam örnek:
[`examples/python/python_client_demo.py`](examples/python/python_client_demo.py) (varsayılan
salt okunur: search, medya bilgisi, precheck, webhook listesi dahil;
`--dry-run-mb 32` hız testi; `--download-small` me'deki mevcut küçük dosyayı
indirir; `--send-small` gerçek `me` gönderimi). Webhook alıcısı örneği:
[`examples/webhook/webhook_receiver.py`](examples/webhook/webhook_receiver.py)
(`--self-test` 14 kontrol; `--register` ile uçtan uca).

---

## Sınırlar (v0.1)

- **Mesaj silme sınırlı/istemlidir.** HTTP `DELETE` metodu/uçları yoktur;
  Telegram mesaj silme yalnız `POST /v1/messages/delete` ile yapılır ve **geri
  alınamaz** (`revoke` varsayılan `true`; kanal/süper grupta Telethon `revoke`
  semantiği). Webhook silme ucu yoktur (`enabled:false` ile devre dışı).
  Test/örnek akışları kendi kendine mesaj silmez; gönderilen test mesajları
  Kaydedilenler'de kalır. İndirilen/üretilen geçici `/tmp` dosyaları yalnız
  yerel diskten silinir.
- **Web arayüzü (panel) yoktur / kapsam dışıdır.** Kullanım REST/OpenAPI, CLI
  (`clients.tgapi_client`) ve MCP (`clients.tgapi_mcp`) üzerindendir; tarayıcıdan dosya
  yükleme yoktur, dosyalar sunucudaki yerel yoldan verilir.
- **Yalnızca yerel dosya yolu:** `POST /v1/uploads` `file_path` (ve `thumbnail`)
  ve `POST /v1/uploads/precheck` `file_path`, `POST /v1/downloads` `dest_dir`
  sunucunun gördüğü yerel dosya sistemini kullanır; multipart/uzak URL ile
  yükleme yoktur. Yollar izinli kökler altında olmalıdır (`TGAPI_ALLOWED_ROOTS`).
- **Tek süreç / tek worker:** aynı anda tek API süreci ve tek Telegram oturumu;
  aynı session'ı başka süreçle açmayın. Ölçek için yatay çoğaltma yoktur.
- **Hesap başına tek eşzamanlı iş:** `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT=1`;
  ikinci iş `queued` bekler. Çoklu hesap paralel yürütme yoktur. Upload, mesaj
  ve indirme aynı hesap kuyruğunu paylaşır.
- **Boyut:** non-premium **2 GiB** (2.097.152.000 bayt, 4000 parça), premium
  **4 GiB** (4.194.304.000 bayt, 8000 parça); 512 KiB parçayla. Daha büyük
  dosyalar bölünmelidir. `max_file_bytes` hesap profilinden okunur.
- **Yetenek kapsamı:** yükleme, metin mesajı, **yanıt (reply)**, sohbet/mesaj
  okuma, **arama**, **mükerrer ön kontrol**, **indirme**, **iletme (forward)**
  + **toplu forward (`POST /v1/forward/bulk`, 1..50)**, **albüm/çoklu dosya
  (`POST /v1/albums`)**, **webhook/SSE**, **hesap ekleme/kaldırma + login/2FA/QR/
  logout + status**, **mesaj düzenleme/silme/reaction**, **sohbet yönetimi
  (join/leave/participants/invite/pin + forum konu create/edit)**, forum
  konuları (topics) ve medya meta verisi vardır. Medya (dosya/caption) düzenleme,
  multipart tarayıcı yükleme, albüm forward'ı (tek job içinde medya grubu
  forward'ı), konu silme yoktur.
- **Forum konuları (topics):** salt okunur konu listeleme/tek konu ve konuya
  göre mesaj filtresi (`GET .../topics`, `.../topics/{id}`, `messages?topic=`)
  vardır; konu listesi Telegram üyeliğine/iznine bağlıdır. Konuya gönderim
  mevcut `POST /v1/uploads` / `POST /v1/messages` gövdesindeki `topic` ile
  yapılır (testlerde gruplara gönderim yasak; `me` hedefi). `a` hesabıyla
  topic testi yapılmamıştır; testler yalnızca `test` hesabıyla salt okunurdur.
  Konu oluşturma (`POST .../topics`) ve güncelleme (`PATCH .../topics/{id}` —
  başlık/kapalı durumu) vardır; konu silme ucu yoktur.
- **Hesap / oturum sınırları:** yeni session'lar yalnız `<data_dir>/sessions`
  altında oluşturulabilir; default hesap kaldırılamaz (`ACCOUNT_DEFAULT`);
  kaldırma temizliği sürerken aynı id ile yeniden ekleme `ACCOUNT_BUSY` (aynı hesabı tekrar kaldırma `ACCOUNT_UNKNOWN`); login kod cooldown 30 sn,
  pending TTL 600 sn, en çok 5 deneme; QR pending TTL 300 sn + global 16;
  `phone_code_hash`/telefon/şifre session içeriği yanıtlarda/loglarda dönmez.
  Aynı `data_dir` için tek süreç (`server.lock`), session başına tek süreç
  (`SESSION_LOCKED`).
- **Mesaj eylemleri sınırları:** edit metin 1..4096 karakter; `message_id`
  1..2147483647 dışı RPC'siz 404; reaction tek RGI emoji (ZWJ yalnız UTS #51
  tam nitelikli RGI kümesi, en çok 16 kod noktası), `null`/boş temizler;
  silme geri alınamaz.
- **Sohbet yönetimi sınırları:** `me`/`self` hedefi admin uçlarında yok
  (`400 TARGET_INVALID`); katılımcı `limit` 1..200 (vars. 50), legacy grupta
  yerel filtre/sayfalama; davet `expire_seconds` 1..31536000, `usage_limit`
  1..1000000; topic güncellemede `title`/`closed` en az biri zorunlu; pin
  `message_id` 32-bit.
- **Arama sınırları:** `q` 1..200 karakter; `limit` 1..100; global arama
  Telegram global aramasına, sohbet araması ilgili sohbete bağlıdır; forum
  konusu araması bu kurulumda konunun **son 200 mesajı** üzerinde yerel
  filtreyle yapılır (daha eski mesajlar görünmeyebilir); `offset_id` yalnız
  `chat` aramasında anlamlıdır.
- **Precheck sınırları:** yalnız son `scan_limit` (1..200) mesaj taranır; hash
  eşleşmesi yalnız API'den geçmiş upload'ları kapsar (eski mesajlar
  caption/size/name ile yakalanır); caption birebir (normalize) eşleşir,
  bulanık eşleşme yoktur; salt okunurdur.
- **İndirme sınırları:** yalnız medya/belge içeren mesajlar indirilebilir
  (metin/servis → `NO_MEDIA`); `dest_dir` izinli kök altında mutlak dizin;
  hedef dosya asla ezilmez (otomatik ` (1)`, ` (2)` soneki); geçici `.part`
  hata/iptalde temizlenir; `message_link` yalnız `t.me/c/...` ve
  `t.me/<kullanıcıadı>/...` biçimlerinde (http/https veya şemasız); Telegram'dan
  silme yapılmaz.
- **İletme (forward) sınırları:** `POST /v1/forward` tek mesaj, `POST
  /v1/forward/bulk` tek istekte 1..50 öğe iletir (öğe başına job; atomik
  preflight; öğe override'ları; albüm medya grubu forward'ı kapsam dışı);
  içerik yeniden yüklenmez, Telegram forward'ıdır; korunan
  içerik (`noforwards` / `ChatForwardsRestrictedError`) iletilemez →
  `FORWARD_NOT_ALLOWED` (`retryable=false`, job `failed`; yeniden denemek işe
  yaramaz); diğer RPC hatası `FORWARD_FAILED` (`retryable=true`); `hide_author`
  (`drop_author`) orijinal göndereni gizler ama mesaj **senin hesabından
  forward** olarak görünür; `drop_media_captions` yalnız `hide_author=true` ile
  (aksi halde 422); kaynak mesaj yoksa job `failed` + `MESSAGE_NOT_FOUND`;
  `message_link` biçimleri indirmeyle aynı; hedef `target` zorunlu; testlerde
  yalnız `me`; `a` hesabı yoktur; Telegram'dan silme yapılmaz.
- **Albüm sınırları:** tek albümde en fazla **10 öğe** (boş `items` / >10 öğe →
  422 `VALIDATION_ERROR`); **farklı medya sınıfları (video + belge/`.srt`) aynı
  Telegram medya grubunda gruplanamaz** (Telegram `400 MEDIA_INVALID`); aynı
  sınıf öğeler (tümü video veya tümü belge) tek grupta birleşir
  (`grouped=true`, ortak `grouped_id`), karışık sınıf ayrı ardışık mesajlarda
  gider (`grouped=false`, `grouped_id=null`, `result.groups`) — yine tek
  job'dur, ikinci kuyruk beklemesi yoktur; video `as=document` + `.srt` tek
  grupta birleşir ama video oynatımı/attribute'u kaybolur (önerilmez);
  **foto öğesi ayrı gönderim türü değildir** (video olmayan her öğe doküman
  gider; `.jpg` vb. dahil); **öğeler sırayla yüklenir** (parça içi `concurrency`
  öğe başına uygulanır; dosyalar arası paralel yükleme yok); **dry-run yoktur**
  (hız testi için `upload --dry-run`); **altyazının Telegram istemcisinde
  videoya otomatik bağlanması doğrulanmadı** — bu API tek grup içinde garanti
  edemez, ürün vaadi değildir; albüm caption davranışı istemciye bağlıdır
  (doküman/videolarda öğe başına caption); 1 öğeli albüm Telegram tarafından
  gruplanmaz (`grouped:false`); **çok koşullu albümde retry aynı isteği yeni job
  olarak çalıştırır; tüm öğeleri yeniden yükler ve ilk koşuyu tekrar gönderir →
  çift mesaj riski (dedupe yok); koşular arasında iptal önceki koşuların
  mesajlarını geri alamaz** — `result.groups` yalnızca başarılı (`done`) job'da
  vardır; `failed`/`canceled` job'da `result` yoktur (`null`), kısmi gönderimde
  hangi mesajların gittiğini `GET /v1/messages?chat=me` ile kontrol edin; `target` zorunlu, testlerde
  yalnız `me`; `a` hesabı yoktur; Telegram'dan silme yapılmaz.
- **Webhook sınırları:** teslimat **at-least-once** (alıcı `X-TGAI-Delivery`
  ile idempotent olmalı); en fazla **3 deneme** (1 sn ve 5 sn arayla), her
  deneme 5 sn timeout; `2xx` dışı/timeout başarısız; `secret` **yalnız create**
  yanıtında düz metin, sonra gizli; **silme ucu yok** (`enabled:false`);
  `test` yalnız tek deneme atar; webhook teslimatı worker'ı bloklamaz;
  URL kullanıcı tarafından verilir (dış ağa çıkabilir); `a` hesabıyla test
  edilmedi; test alıcısı `127.0.0.1` yereldir.
- **SSE sınırları:** `X-API-Key`/Bearer zorunlu; tarayıcı `EventSource` özel
  başlık gönderemez → `curl -N -H`, `fetch` veya `python -m clients.tgapi_client events`
  kullanın (anahtarı query'ye koymayın); `timeout_seconds` 1..300 (vars. 120);
  job yoksa stream başlamadan 404 JSON zarfı; terminalde `event: end`, süre
  dolarsa `event: timeout`; ~10 sn'de bir `: ping`; istemci bağlantıyı kesince
  görev sonlanır.
- **Kimlik doğrulama:** tek paylaşılan API anahtarı; kullanıcı/rol ayrımı,
  rate limit, audit log yoktur. Yalnızca localhost içindir.
- **Tek bağlantı:** yükleme tek TCP bağlantısında paralel parçalarla yapılır
  (ölçüm: 8–16 parça en iyi; çoklu bağlantı bu ortamda kazanç sağlamadı).
- **Dry-run:** yükleme yapılır, mesaj gönderilmez; video attribute/kapak
  üretimi dry_run'da uygulanmaz. Dry-run job `done` olunca da webhook
  `job.done` olayı üretir; `precheck:true` dry_run'da yok sayılır.
- **Test kuralı:** `test` hesabı + `me` hedefi; `a` hesabı testlerde
  kullanılmaz; **gruplara test mesajı GÖNDERİLMEZ** (arama, topics, precheck
  ve indirme grup okumaları salt okunurdur); HTTP `DELETE` yoktur ve test
  akışları bilinçli mesaj silmez (silme yalnız onaylı/özel testte
  `POST /v1/messages/delete`, geri alınamaz).

---

## Yol haritası (v0.2)

**Tamamlananlar (v0.1.0 içinde geriye dönük uyumlu):** arama
(`GET /v1/search`), mükerrer ön kontrol (`/v1/uploads/precheck` +
`precheck:true`), indirme (`POST /v1/downloads`, `kind=download`,
`downloading`), iletme (`POST /v1/forward`, `kind=forward`), albüm/çoklu dosya
(`POST /v1/albums`, `kind=album`), olaylar
(webhook'lar + `GET /v1/jobs/{id}/events` SSE), yanıt
(`reply_to_message_id`), medya meta verisi (`duration`/`width`/`height`,
`file_sha256`); **Wave 1**: hesap ekleme/kaldırma + login/2FA/QR/logout +
canlı durum, mesaj düzenleme/silme/reaction (`POST /v1/messages/{edit,delete,react}`),
sohbet yönetimi (join/leave/participants/invite/pin + forum konu create/edit),
toplu forward (`POST /v1/forward/bulk`, 1..50), global server/session/accounts
kilitleri + temizlik sırasında yeniden ekleme için `ACCOUNT_BUSY`. Uçlar **14 → 24 → 40 yol** (46 HTTP işlemi),
MCP araçları **46**.

Kalan plan (öncelik sırasına göre adaylar):

- **Multipart / uzak yükleme:** `file_path` yanında `multipart/form-data` veya
  izinli URL'den indirip yükleme (SSRF korumalı, boyut sınırlı).
- **Silme yetkilendirmesi:** mevcut istemli `POST /v1/messages/delete` için
  ayrı yetki/anahtar veya onay başlığı; kazara veri kaybını azaltma.
- **Çoklu hesap paralel:** hesap başına kuyruk + hesaplar arası paralel iş;
  hesap seçimi/otomatik dengeleme.
- **Web arayüzü (panel):** tarayıcıdan yükleme + iş/topic görünümü; şu an
  **yok / kapsam dışı** (ürün adı TG AI Panel kalıyor; kullanım REST/CLI/MCP).
- **Ek yetenekler:** medya (dosya/caption) düzenleme, albüm medya grubu
  forward'ı, konu silme, iletim zamanlaması, rate limit/kota, çoklu anahtar/rol,
  TLS'li uzak erişim profili, daha fazla parça boyutu, resumable upload; webhook
  teslimatları için secret rotasyonu (mevcut PATCH `--secret`) ve toplu yeniden
  deneme.

---

## Sorun giderme

| Sorun | Olası neden / çözüm |
|---|---|
| **401 `UNAUTHORIZED`** | Anahtar yok/yanlış. `TGAPI_API_KEY`'in `.env`'de tanımlı olduğunu ve istemcinin aynı anahtarı kullandığını doğrulayın (`#` yorumları, boşluk, tırnak). `X-API-Key: <key>` veya `Authorization: Bearer <key>`. `/v1/health` anahtarsız çalışır — 401 alırsanız yanlış uca/porta gidiyor olabilirsiniz. |
| **`CONNECTION_ERROR` / connection refused** | Sunucu kapalı veya yanlış port. `bash run.sh` (veya `nohup bash run.sh > data/server.log 2>&1 &`); `curl -s http://127.0.0.1:8099/v1/health`; `TGAPI_URL`/`TGAPI_PORT`'u kontrol edin. |
| **`SERVER_ALREADY_RUNNING` / `SESSION_LOCKED` / `database is locked`** | Aynı `data_dir` için ikinci API süreci global `server.lock` nedeniyle başlamaz (`SERVER_ALREADY_RUNNING`); aynı Telegram session dosyası başka bir süreç/istemci/araç tarafından kullanılıyorsa `SESSION_LOCKED` (409) alınır. Tek API süreci bırakın: `cat data/server.pid`, `ps aux | grep uvicorn`; eski süreci durdurun. Aynı session'ı iki farklı istemciyle açmayın. |
| **`ACCOUNT_DEFAULT` / `ACCOUNT_BUSY` / `ACCOUNT_EXISTS`** | Default hesap kaldırılamaz (`ACCOUNT_DEFAULT`; önce `default_account` değiştirin). Hesap kaldırma temizliği sürerken aynı id ile **yeniden ekleme** `ACCOUNT_BUSY` (retryable; kısa süre sonra tekrar deneyin); aynı hesabı temizlik sırasında tekrar kaldırma `404 ACCOUNT_UNKNOWN`. Var olan id `ACCOUNT_EXISTS`. |
| **Login `RATE_LIMITED` / `PASSWORD_REQUIRED` / `LOGIN_FAILED`** | `send-code` 30 sn cooldown (`details.retry_after_s`), `verify` hatalı denemelerde 1..8 sn backoff; 5 hatalı denemeden sonra pending temizlenir (`reason:"too_many_attempts"`), 600 sn TTL aşımı `reason:"code_expired"`. 2FA hesabında `verify` gövdesine `password` ekleyin (`PASSWORD_REQUIRED`). `phone_code_hash` yanıtta dönmez. |
| **QR login `expired` / `error`** | Pending TTL 300 sn; global en çok 16 pending QR. 2FA gerektiren hesaplarda QR `error` döner (QR akışı 2FA şifresini desteklemez); `logout` bekleyen QR'ları iptal eder. |
| **`CHAT_NOT_FOUND` / `CHAT_WRITE_FORBIDDEN` / `TARGET_INVALID` (admin)** | Hedef ID/username çözülemedi → `CHAT_NOT_FOUND`; yazma/admin izni yok → `CHAT_WRITE_FORBIDDEN`/`FORBIDDEN`; `me`/`self` veya kullanıcı hedefi admin uçlarında desteklenmez → `TARGET_INVALID` (RPC'siz). |
| **`FLOOD_WAIT` (429, retryable=true)** | Telegram flood beklemesi; `TGAPI_MAX_FLOOD_WAIT_S` (vars. 120 sn) üstündeki flood'lar işi bitirir. Bir süre bekleyin; `retry` veya aynı `idempotency_key` ile yeni istek. Aynı anda çok iş başlatmayın; `concurrency`'yi 8–16'da tutun. Uzun flood'larda hesabı bir süre dinlendirin. |
| **`FILE_TOO_LARGE`** | 2 GiB (non-premium) / 4 GiB (premium) veya 4000/8000 parça sınırı. `GET /v1/accounts/test` → `max_file_bytes`, `max_parts`. Dosyayı bölün veya daha büyük `part_size_kb` (512) kullanın (büyük parça = daha az parça; 512 zaten varsayılan). |
| **`PATH_NOT_ALLOWED`** | Dosya izinli kök dışında (`/etc`, `/root`, sembolik bağlantı hedefi). `TGAPI_ALLOWED_ROOTS`'u kontrol edin (bu kurulumda `~` ve `/tmp`); dosyayı `/tmp` altına kopyalayın veya `.env`'de izinli kökü güncelleyip sunucuyu yeniden başlatın. |
| **`FILE_NOT_FOUND` / `VALIDATION_ERROR`** | Yol yanlış, dosya yok, dizin/boş dosya veya `file_path` mutlak değil. `ls -l` ile doğrulayın; mutlak yol verin. |
| **`VIDEO_METADATA_FAILED`** | `as=video` için `ffprobe` başarısız (geçersiz video veya `ffmpeg/ffprobe` yok). `as=auto` (dokümana düşer) veya `as=document` kullanın; `ffmpeg` kurun. |
| **`IDEMPOTENCY_CONFLICT` (409)** | Aynı `idempotency_key` farklı gövdeyle kullanılmış. Yeni anahtar üretin veya isteği aynen tekrarlayın. `details.existing_job_id` eski job'ı gösterir. |
| **`TARGET_INVALID` (400)** | Hedef çözümlenemedi. `me`, sayısal sohbet ID'si veya `@kullanıcıadı`; önce `GET /v1/chats?query=...` ile doğrulayın. Testlerde `me`. |
| **Job `queued`'da takıldı** | Aynı hesapta başka bir iş çalışıyor (hesap başına 1). Önceki job'ı bekleyin/iptal edin; `GET /v1/jobs?status=running&account=test`. Sunucu yeni başladıysa birkaç saniye sürebilir. |
| **`SERVER_RESTARTED`** | Sunucu iş sırasında yeniden başladı. `POST /v1/jobs/{id}/retry` ile yeni job oluşturun (`retryable=true`). |
| **Yükleme yavaş (ör. < 5 MB/s)** | `GET /v1/health` → `aes_backend`: `cryptg` olmalı. `pyaes`/`libssl` ise `cryptg` kurun (Kurulum notu). `concurrency` 8–16 deneyin; `part_size_kb=512`; `flood_waits`/`retries` yüksekse flood veya ağ sorunu; CPU/disk yükünü kontrol edin. |
| **`aes_backend` `pyaes`/`libssl`** | `cryptg` yüklenmemiş; çalışır ama yavaş. `.venv/bin/pip install --no-deps cryptg` (veya `requirements.txt`); sunucuyu yeniden başlatın. |
| **Port 8099 kullanımda** | Eski sunucu süreci çalışıyor olabilir: `data/server.pid` / `ps aux | grep uvicorn`. Tek süreç bırakın; veya `TGAPI_PORT=8100 bash run.sh` (istemcide `TGAPI_URL=http://127.0.0.1:8100`). |
| **MCP yanıt vermiyor / istemci bağlanamıyor** | `examples/mcp/mcp_test.py` çalıştırın. stdout'a log karışmamalı (loglar stderr); `python -m clients.tgapi_mcp` için `cwd` (`telegram-api/`) veya `PYTHONPATH` doğru olmalı (komut yolu mutlak olabilir); `.venv/bin/python` mevcut olmalı; sunucu ayakta olmalı. MCP sürecini anahtar değişikliğinden sonra yeniden başlatın. |
| **MCP'de `isError:false` ama iş başarısız** | Beklenen davranış: `isError` yalnızca API/doğrulama/taşıma hatası içindir. `job.status` (`failed`/`canceled`), `job.error.code`, `job.error.retryable` alanlarına bakın. |
| **`timed_out: true`** | Hata değil; bekleme süresi doldu. `tg_get_job`/`GET /v1/jobs/{id}` ile durumu okuyup tekrar bekleyin. |
| **`DUPLICATE_UPLOAD` (409)** | `precheck:true` eşleşme buldu; job oluşmadı. `details.matches` nedenlerini (caption/size/name/hash) inceleyin; gerçekten yeni kopya isteniyorsa `precheck` olmadan veya yeni `idempotency_key` ile gönderin. Önce `precheck` CLI/MCP ile salt okunur bakabilirsiniz. |
| **`NO_MEDIA` (job failed)** | Seçilen mesajda medya/belge yok (metin/servis). `GET /v1/messages` çıktısında `media.document` dolu bir mesaj seçin. MCP'de `isError:false` + `job.status:"failed"` + `job.error.code:"NO_MEDIA"` beklenir. |
| **`LINK_INVALID` / `DEST_INVALID`** | `message_link` desteklenen `t.me/c/...` veya `t.me/<kullanıcıadı>/...` biçiminde değil; ya da `dest_dir` dosya/izin dışı veya `filename` güvenli tek ad değil. `https://`/`http://`/şemasız `t.me/...` kullanın; `dest_dir` mutlak ve `/tmp`/ev altında olsun. |
| **`DOWNLOAD_FAILED` (502)** | İndirme sırasında ağ/medya hatası; `.part` temizlendi. `retryable=true` → `retry` veya yeni `POST /v1/downloads`; büyük dosyada bağlantıyı kontrol edin. |
| **`FORWARD_FAILED` (502)** | İletme sırasında RPC/bağlantı hatası; `retryable=true` → `retry` veya yeni `POST /v1/forward`; kaynak/hedef erişimini doğrulayın. |
| **`FORWARD_NOT_ALLOWED` (403 / job failed)** | Kaynak sohbet/mesaj korumalı (`noforwards`); iletme yapılamaz, `retryable=false` — yeniden denemeyin. İçeriği `tg_download` + `tg_upload_file` ile ayrı gönderin. MCP'de `isError:false` + `job.status:"failed"` beklenir. |
| **Albümde video + `.srt` tek grupta / altyazı videoya bağlanmıyor** | Telegram farklı medya sınıflarını aynı grupta kabul etmez (`400 MEDIA_INVALID`); backend bunları `media_class` başına ardışık koşulara böler. Video + `.srt` → `grouped=false`, `grouped_id=null`, `result.groups` 2 tek-öğeli koşu; yine tek job'dur (ikinci kuyruk yok). Altyazının Telegram istemcisinde videoya otomatik bağlanması **doğrulanmadı**; bu API tek grup içinde garanti edemez ve ürün vaadi değildir. Tek grup istiyorsanız tüm öğeler aynı sınıf olmalı (tümü belge; video `as=document` + `.srt` grupta birleşir ama video oynatımı/attribute'u kaybolur — önerilmez). `result.groups`/`grouped`/`items[].media_type`/`items[].subtitle` alanlarını kontrol edin. |
| **Albüm 422 `VALIDATION_ERROR` / `UPLOAD_FAILED`** | `items` 1..10 öğe olmalı, her öğede `file_path` bulunmalı, bilinmeyen alan (ör. `dry_run`) gönderilmemelidir; `target` zorunludur. Karışık sınıf `grouped=false` vermesi normaldir (hata değil). Her öğe kendi boyut sınırına tabidir (`FILE_TOO_LARGE`); `UPLOAD_FAILED` (502, `retryable=true`, `sendMultiMedia` RPC) → `retry` veya yeni `POST /v1/albums`; `FLOOD_WAIT` → bekleyip tekrar; `MESSAGE_NOT_FOUND` (job `failed`, 404 eşdeğeri; mesaj gitmez) → geçerli `reply_to_message_id`; `VIDEO_METADATA_FAILED` → `as=auto`/`document`. Albümde dry-run yoktur. |
| **Albümde retry sonrası çift mesaj / kısmi gönderim** | Çok koşullu albümde (ör. video + `.srt`) ilk koşu gönderildikten sonra sonraki koşu hata verirse job `failed` olur; ilk koşunun mesajları geri alınamaz. `retry` aynı isteği yeni job olarak çalıştırır: tüm öğeler yeniden yüklenir ve ilk koşu dahil tüm koşular yeniden gönderilir → **çift mesaj riski (dedupe yok)**. `result.groups` yalnızca başarılı (`done`) job'da vardır; `failed`/`canceled` job'da `result` yoktur (`null`). Retry öncesi kısmi gönderimde hangi mesajların gittiğini `GET /v1/messages?chat=me` ile kontrol edin. `cancel_event` koşular arasında tetiklenirse önceki koşuların mesajları da geri alınamaz. |
| **`PATH_NOT_ALLOWED` (indirme)** | `dest_dir` izinli kök dışında (ör. `/etc/...`). `/tmp/...` veya ev dizini altında bir dizin verin; izinli kökler `TGAPI_ALLOWED_ROOTS`. |
| **Webhook `delivered:false`** | `test` ucu tek deneme atar; alıcı çalışmıyor, yol/port yanlış veya 2xx dışı yanıt veriyor olabilir. Alıcıyı `examples/webhook/webhook_receiver.py --self-test` ile doğrulayın; `GET /v1/webhooks/{id}/deliveries` → `last_status_code`/`last_error` bakın. `job` olayları en fazla 3 kez denenir (1 sn, 5 sn). |
| **Webhook imzası doğrulanmıyor** | Ham gövdeyi (JSON'u yeniden serialize etmeden) `HMAC-SHA256(secret, raw_body)` ile hesaplayın; başlık `X-TGAI-Signature: sha256=<hex>`. Secret yalnız create yanıtında düz metin döner; kaybettiyseniz `PATCH {"secret":"yeni-en-az-8-karakter"}` ile yenileyin. |
| **Webhook silinmiyor / DELETE 405** | Tasarım gereği silme ucu yoktur; `PATCH {"enabled":false}` ile devre dışı bırakın (kayıt listede kalır). |
| **SSE 401 / `EventSource` bağlanmıyor** | SSE auth zorunludur; `EventSource` özel başlık gönderemez. `curl -N -H "X-API-Key: ..." -H 'Accept: text/event-stream' ...` veya `python -m clients.tgapi_client events JOB_ID` / `fetch` kullanın. Anahtarı URL query'sine koymayın. |
| **SSE hemen kapanıyor / `event: timeout`** | Job zaten terminal olabilir (hemen `job` + `end` gelir) veya `timeout_seconds` doldu (`event: timeout`). Job yoksa stream başlamadan 404 JSON zarfı döner; `job_id`'yi `jobs`/`upload --json` ile doğrulayın. |
| **Precheck `exists:true` ama mesaj bana ait değil** | `matches` içindeki `source`/`message_id`/`reasons` alanlarına bakın; `hash` eşleşmesi `uploads` kaynaklıdır (`job_id` dolu), `caption/size/name` eşleşmeleri `telegram` kaynaklıdır. `scan_limit` yalnız son N mesajı tarar; eski eşleşmeler görünmeyebilir. |
| **Arama sonucu boş / eksik** | Global arama Telegram'ın kendi aramasına bağlıdır; forum konusu araması bu kurulumda son 200 konu mesajında yerel filtredir (daha eskiler görünmeyebilir). `chat`+`topic` doğru mu, `is_forum` true mu kontrol edin. |
| **Test mesajları Kaydedilenler'de birikti** | HTTP `DELETE` yoktur; mesaj silme yalnız bilinçli `POST /v1/messages/delete` (`{target:"me",message_id,revoke?:true}`) ile yapılır ve **geri alınamaz**. Test/örnek akışları kendi kendine silmez; küçük ve az sayıda test mesajı bırakın; silme gerekiyorsa yalnız kendi test mesajlarınız için hedef ID'yi doğrulayarak çağırın. |
| **`/openapi.json` 401 döndürüyor** | `/openapi.json`, `/docs`, `/redoc`, `/v1/health` anahtarsız olmalıdır. Dönerse yanlış URL/port veya farklı bir sunucu (proxy) olabilir; `data/server.log` ve çalışan süreçleri kontrol edin. |

---

## Dosya haritası

```
telegram-api/
├── README.md                  # Bu dosya: ürün, kurulum, API, MCP, sorun giderme
├── CONTRACT.md                # Ürün sözleşmesi (tek doğruluk kaynağı)
├── llms.txt                   # AI/LLM için kısa özet + uçlar + dosya linkleri
├── clients/
│   ├── tgapi_client/          # Stdlib Python istemcisi + CLI (`python -m clients.tgapi_client`; health, accounts, upload, send, job, wait, jobs, cancel, retry, chats, messages, topics, search, precheck, download, forward, album, webhook, events)
│   └── tgapi_mcp/             # MCP stdio JSON-RPC 2.0 sunucusu (`python -m clients.tgapi_mcp`; 46 araç; stdlib; webhook/SSE dahil)
├── docs/
│   ├── AI_KULLANIM.md         # AI ajanı rehberi (akış, hata/retry, örnekler, prompt'lar)
│   ├── openapi.json           # OpenAPI 3.1.0 şeması (GET /openapi.json'dan alınmış)
│   └── notes/                 # ALBUM_NOTES.md, BACKEND_NOTES.md, FEATURES_NOTES.md, FORWARD_NOTES.md, TOPICS_NOTES.md, ROOT_DOGRULAMA.md
├── examples/
│   ├── README.md              # Örneklerin özeti ve güvenli çalıştırma notları
│   ├── curl/curl_examples.sh  # curl örnekleri (güvenli varsayılan; --download, --forward, --sse, --webhook, --send, --album opt-in)
│   ├── python/python_client_demo.py  # İstemci kullanım demosu (salt okunur; --download-small, --dry-run-mb, --send-small)
│   ├── webhook/webhook_receiver.py   # Yerel webhook alıcısı (HMAC-SHA256, retry, Stremio, --register, --self-test 14 kontrol)
│   └── mcp/mcp_test.py        # MCP stdio duman testi (68 kontrol; initialize → tools/list 46 araç → tg_health → okuma → hata/şema)
├── .env.example               # Tüm ortam değişkenleri (örnek değerler; gerçek anahtar yok)
├── config/
│   ├── accounts.example.json  # Örnek hesap yapılandırması (gerçek session yolu yok)
│   └── accounts.json          # Gerçek hesap tanımları (yerel; repoya eklemeyin)
├── .env                       # Gerçek yapılandırma (gizli; repoya eklemeyin)
├── requirements.txt           # fastapi, uvicorn, telethon, cryptg, httpx, pytest
├── run.sh                     # Sunucuyu başlatır (tek worker, 127.0.0.1:8099)
├── Dockerfile                 # ffmpeg dahil non-root image, tek worker
├── compose.yaml               # rootless/rootful uyumlu Compose (127.0.0.1:8099)
├── .dockerignore              # sır/session/config image dışı
├── docker.sh                  # Compose sarmalayıcı (rootless algılama, volume/UID/GID)
├── install.sh                 # venv + bağımlılıklar + .env (yoksa) + data/ dizinleri
├── tgapi/                     # Backend paketi (modüler yapı)
│   ├── main.py                # İnce entrypoint: create_app + app
│   ├── __main__.py            # `python -m tgapi` → uvicorn (tek worker)
│   ├── app/                   # factory.py (global server.lock, lifespan), dependencies.py, error_handlers.py
│   ├── api/                   # router.py, routes/* (account_auth, accounts, message_actions, chat_admin, forwards, ...), schemas/*
│   ├── services/              # iş kuralları (upload, album, forward + bulk, download, message, message actions, chat admin, chat, search, precheck, webhook, health, account, job)
│   ├── workers/               # worker.py, state_machine.py, runners/*, results/*
│   ├── persistence/           # database.py, repositories/*
│   ├── uploads/               # engine.py, media.py, sender.py
│   ├── telegram/              # manager.py, account_auth.py, message_actions.py, chat_admin.py, sending.py, reading.py, mapping.py
│   ├── events/                # signing.py, payloads.py, dispatcher.py, sse.py
│   ├── config/                # settings.py, env.py
│   ├── security/              # auth.py, paths.py, request_ids.py, locks.py (FileLock/flock)
│   └── domain/                # errors, envelopes, constants, filenames, hashing, ids, links, targets, time, urls
├── scripts/smoke_test.py      # Backend smoke testi
├── tests/                     # QA test paketi (tests/reports/QA-*.md raporları)
│   ├── conftest.py
│   ├── unit/test_unit_*.py
│   ├── integration/api/test_api_*.py
│   ├── integration/mcp/test_mcp.py
│   ├── helpers/qa_helpers.py · features_helpers.py
│   ├── reports/QA-*.md
│   └── logs/
├── data/                      # Runtime: tgapi.sqlite3, server.log, server.pid, server.lock, locks/, sessions/, tmp/ (kalıcı değil)
└── .venv/                     # Python 3.10 sanal ortamı (kurulu)
```

İlgili çalışma alanı dosyaları: `../rapor/` (HTML araştırma/test raporu),
`../arastirma/` (araştırma notları ve benchmark logları), `../CONTRACT.md` kopyası
bu dizindeki [CONTRACT.md](CONTRACT.md)'dir.

---

## Katkı ve test

- Sözleşme: [CONTRACT.md](CONTRACT.md) — çelişkide bu dosya ve sözleşme esastır.
- Testler (api-qa): `tests/unit/test_unit_*.py` (`-m unit`, **561 birim test**),
  `tests/integration/api/test_api_*.py`, `tests/integration/mcp/test_mcp.py`
  (toplam **955 collected** = **561 unit** + **394 integration**); komut:
  `.venv/bin/python -m pytest -q` veya yalnız birim:
  `.venv/bin/python -m pytest -q -m unit` (**561 passed, 394 deselected, 0 skip**).
  Testler canlı sunucu (`127.0.0.1:8099`) bekler; `test` hesabı + `me` hedefi;
  HTTP `DELETE` yoktur ve test akışları bilinçli mesaj silmez (mesaj silme
  yalnız açık `POST /v1/messages/delete` çağrısı; geri alınamaz). Tam
  integration suite bu doğrulama turunda **yeniden koşulmadı** (canlı Telegram
  gerektiren testler çalıştırılmadı). Önceki tarihsel anlık görüntüler: **816
  collected = 452 unit + 364 integration** (Wave 1 + setup-web turu) ve **565
  collected = 200 unit + 365 integration** (albüm turu; `QA-ALBUM-RAPORU.md`).
- Doküman/istemci doğrulaması: `bash examples/curl/curl_examples.sh` (güvenli
  varsayılan; `--download`, `--forward`, `--sse`, `--webhook`, `--send`, `--album` opt-in),
  `.venv/bin/python examples/python/python_client_demo.py`,
  `.venv/bin/python examples/mcp/mcp_test.py` (68 kontrol),
  `.venv/bin/python examples/webhook/webhook_receiver.py --self-test` (14 kontrol),
  `curl -s .../openapi.json | jq .`, `python -m clients.tgapi_client --help` / `health` /
  `accounts` / dry-run upload, `python -m clients.tgapi_client search ...`,
  `python -m clients.tgapi_client precheck ...`, `python -m clients.tgapi_client topics ...`,
  `python -m clients.tgapi_client forward --help` / kaynak doğrulama hataları (salt okunur),
  `python -m clients.tgapi_client album --help` / `--file`/`--target`/öğe limiti doğrulama
  hataları (salt okunur, HTTP isteği yok).
- `docs/openapi.json` güncel kodla (`create_app().openapi()`) ve canlı
  `GET /openapi.json` ile birebir uyumludur (izole snapshot testi
  `tests/integration/api/test_api_openapi_snapshot.py`); API değişince
  yenileyin (çalışan sunucu varsa `curl -s http://127.0.0.1:8099/openapi.json -o docs/openapi.json`,
  yoksa lifespan çalıştırmadan `create_app().openapi()`).
  Bu sürümde **40 yol / 46 HTTP işlemi** vardır (tarihsel 14→24→40; Wave 1:
  accounts/session 7, mesaj eylemleri 3, sohbet yönetimi 5, toplu forward 1
  + `/v1/accounts` POST + topic POST/PATCH). HTTP `DELETE` operasyonu yoktur;
  `POST /v1/messages/delete` vardır. Belirleyici olan canlı `GET /openapi.json`
  ve `docs/openapi.json`'dur (40 yol / 46 işlem).
- **Test/örnek güvenliği:** testlerde ve örneklerde kendi kendine mesaj silme
  çağrısı yapılmaz; HTTP `DELETE` zaten yoktur, mesaj silme yalnız açık
  `POST /v1/messages/delete` ile ve geri alınamaz. Yalnızca `test` hesabı ve
  gerçek gönderimde `me` hedefi kullanılır.
