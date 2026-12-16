# TG AI Panel

> **Ürün adı:** TG AI Panel (önceki çalışma adı: TG Upload API). Teknik paket/dizin adı `telegram-api` / `tgapi` olarak kaldı.

**Telegram kullanıcı hesabınız için yüksek hızlı dosya yükleme + mesaj/sohbet
yönetimi sunan, AI ajanlarının ve insanların kolayca kullanabileceği yerel bir
REST/JSON API.** v0.1.0

> Çekirdek fark: `cryptg` + 512 KiB parçalar + **tek bağlantıda paralel parça**
> (ölçülen en iyi yöntem), async **job** modeli, **idempotency**, adil **hata
> zarfı**, `dry_run` hız testi ve **doğrulama**; üstüne OpenAPI, bağımlılıksız
> Python istemcisi/CLI ve MCP stdio sunucusu.

- **Kime:** AI ajanları/otomasyon (REST + OpenAPI + MCP araçları), CLI kullanan
  geliştiriciler ve Telegram'a büyük dosya yükleyen operatörler.
- **Nerede:** `http://127.0.0.1:8099` (yalnızca yerel arayüz; dışarıya açmayın).
- **Durum:** v0.1 — **silme yok**, yerel dosya yolu, tek süreç, hesap başına tek
  eşzamanlı iş, 2 GiB / 4 GiB sınırları. Ayrıntı: [Sınırlar](#sınırlar-v01).

İçindekiler: [Özellikler](#özellikler) · [Mimari](#mimari) · [Kurulum](#kurulum) ·
[Yapılandırma](#yapılandırma) · [Çalıştırma](#çalıştırma) · [Güvenlik](#güvenlik) ·
[Hızlı başlangıç](#hızlı-başlangıç) · [API](#api) · [Job yaşam döngüsü](#job-yaşam-döngüsü) ·
[Hata kodları](#hata-kodları) · [AI kullanımı](#ai-kullanımı) · [MCP](#mcp-kurulumu) ·
[Python istemcisi](#python-istemcisi-tgapi_clientpy) · [Sınırlar](#sınırlar-v01) ·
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
- **Async job modeli:** `POST /v1/uploads` ve `POST /v1/messages` hemen `202` +
  job döner; durum `queued → running → uploading → sending → done` (veya
  `failed`/`canceled`). Job'lar SQLite'ta kalıcıdır; sunucu yeniden başlarsa
  yarıda kalan işler `SERVER_RESTARTED` (`retryable=true`) olur.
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
- **Adil hata zarfı:** her yanıtta `request_id`; hata gövdesi
  `{ok:false, error:{code,message,retryable,details}, request_id}`; FastAPI'nin
  varsayılan `{"detail": ...}` gövdesi kullanılmaz.
- **İptal / yeniden deneme:** `cancel` (kuyrukta anında; çalışırken parça
  bitince, mesaj gönderilmez) ve `retry` (failed/canceled → yeni job).
- **AI dostu:** `/openapi.json` (OpenAPI 3.1.0, güvenlik şemalarıyla), `llms.txt`,
  `docs/AI_KULLANIM.md`, stdlib Python istemcisi + CLI (`tgapi_client.py`),
  MCP stdio sunucusu (`mcp_server.py`; 8 araç).
- **Güvenlik:** yalnızca `127.0.0.1`; API anahtarı (`X-API-Key` / Bearer,
  `compare_digest`); izinli kök dizinleri (`TGAPI_ALLOWED_ROOTS`) + path
  çözümleme; API anahtarı/session sırrı loglanmaz; **silme ucu yoktur**.
- **Bağımlılıksız istemciler:** `tgapi_client.py` ve `mcp_server.py` yalnızca
  Python standart kütüphanesi kullanır (API tarafı: fastapi, uvicorn, telethon,
  cryptg, httpx, pytest).

---

## Mimari

```
                         ┌───────────────────────────────────────────────┐
  AI ajanı / MCP istemci │  mcp_server.py  (stdio, JSON-RPC 2.0, stdlib)  │
  (DSH, Claude, Cursor)  │  tg_health · tg_list_accounts · tg_upload_file │
                         │  tg_send_message · tg_get_job · tg_wait_job    │
                         │  tg_list_chats · tg_get_messages                │
                         └───────────────────────┬───────────────────────┘
                                                 │ urllib (HTTP/JSON)
  İnsan / betik          ┌───────────────────────┴───────────────────────┐
  curl, tgapi_client.py  │  tgapi_client.py  (stdlib urllib + CLI)        │
                         └───────────────────────┬───────────────────────┘
                                                 │  http://127.0.0.1:8099
┌────────────────────────────────────────────────▼───────────────────────────────────────┐
│                              FastAPI uygulaması (tek süreç, 1 worker)                   │
│  tgapi/main.py                                                                          │
│   ├─ request_id middleware + exception handler'lar  → adil hata zarfı                    │
│   ├─ auth: X-API-Key / Authorization: Bearer  (health, docs, openapi muaf)              │
│   ├─ /v1/health  /v1/accounts[/{account}]                                               │
│   ├─ /v1/uploads  /v1/messages (POST)  ──► job kaydı (idempotency + request_hash)        │
│   ├─ /v1/jobs[/{id}[/wait|/cancel|/retry]]                                              │
│   └─ /v1/chats[/{chat}]  /v1/messages (GET, salt okunur)                                │
│                                                                                         │
│  tgapi/worker.py  ── hesap başına kuyruk (max 1 eşzamanlı iş; fazlası queued)           │
│  tgapi/db.py      ── SQLite (data/tgapi.sqlite3, tablo: jobs)  kalıcı job durumu        │
│  tgapi/upload_engine.py ── paralel parça yükleme (os.pread + executor, cryptg, flood)   │
│  tgapi/telegram_manager.py ── hesap başına tek TelethonClient (lazy, asyncio.Lock)      │
│  tgapi/paths.py / config.py / auth.py / errors.py / models.py                           │
└───────────────────────────────────────────────┬─────────────────────────────────────────┘
                                                │ MTProto (tek TCP bağlantı; paralel parçalar)
                                                ▼
                          Telegram DC (test hesabı: DC4)  ←→  hedef sohbet / "me" (Kaydedilenler)
```

- **Tek süreç, tek Telegram oturumu:** `uvicorn --workers 1`. Aynı session
  dosyasını başka bir süreç (başka bir istemci/araç) açmamalıdır.
- **Job akışı:** API isteği → SQLite'a `queued` job → worker (hesap başına
  kuyruk) → `upload_engine.parallel_upload` → `send_uploaded` → `done`.
  Worker her hesap için tek `TelegramClient` kullanır; tüm yazma işlemleri o
  istemciden geçer.
- **Veri dizini (`data/`):** `tgapi.sqlite3` (job'lar, idempotency),
  `server.log`, `server.pid`, `tmp/`. Kalıcı değildir; `data/` git'e girmez.

---

## Kurulum

### Bu makinede (hazır)

`telegram-api/.venv` zaten kurulu (Python 3.10; fastapi, uvicorn, telethon
1.46, cryptg, httpx, pytest). Doğrulayın:

```bash
cd ~/tg-ai-panel/telegram-api
.venv/bin/python --version
.venv/bin/python -c "import fastapi, uvicorn, telethon, cryptg; print('ok')"
```

### Sıfırdan kurulum

```bash
cd ~/tg-ai-panel/telegram-api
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
cd ~/tg-ai-panel/telegram-api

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
istemciler (`tgapi_client.py`, `mcp_server.py`) da anahtarı ortamdan, yoksa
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
  süreç kullanmamalıdır** (bkz. [Sorun giderme](#sorun-giderme)).
- Hesap başına `api_id`/`api_hash` opsiyoneldir; yoksa `TGAPI_ENV_FILE`
  (`~/telegram-user/.env`) içindeki `TG_API_ID`/`TG_API_HASH` kullanılır.
- **`test` hesabı:** test hesabı (DC4, non-premium); tüm testler ve örnekler
  yalnızca bunu kullanır. **`a` hesabı:** ana hesap; testlerde/otomatik
  gönderimlerde **kullanılmaz** — yalnızca kullanıcı bilinçli olarak
  `"account": "a"` verirse devreye girer.
- `config/accounts.json` gerçek session yolları içerir; repoya/paylaşıma
  eklemeyin (`.env` gibi yerel kalmalıdır).

---

## Çalıştırma

```bash
cd ~/tg-ai-panel/telegram-api
bash run.sh
```

`run.sh`: `.env`'i yükler (ortamda tanımlı değişkenleri ezmez), `data/`
dizininini oluşturur ve uvicorn'u **tek worker** ile başlatır
(`--host $TGAPI_HOST --port $TGAPI_PORT --workers 1 --log-level info --access-log`).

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
  **Aynı anda tek API süreci** çalıştırın; ikinci bir süreç aynı session'ı
  açmaya çalışır ve `session lock` / `database is locked` hataları görülür.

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
- **Silme yok:** v0.1'de silme ucu/metodu yoktur; sunucu `delete_messages`
  çağırmaz. Test mesajları Kaydedilenler'de kalır. İleride eklenecek silme
  (v0.2) açık onay + ayrı yetki gerektirecek şekilde tasarlanacaktır.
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
[`examples/curl_examples.sh`](examples/curl_examples.sh).

```bash
cd ~/tg-ai-panel/telegram-api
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
.venv/bin/python tgapi_client.py health
.venv/bin/python tgapi_client.py accounts
.venv/bin/python tgapi_client.py upload --path /tmp/tgapi_dry.bin --dry-run --wait
.venv/bin/python tgapi_client.py upload --path /tmp/tgapi_kucuk.txt --target me \
    --caption "TGAPI istemci testi" --idempotency-key istemci-001 --wait --json
.venv/bin/python tgapi_client.py send --target me --text "TGAPI istemci mesaji" --wait
.venv/bin/python tgapi_client.py jobs --limit 5
.venv/bin/python tgapi_client.py chats --limit 5
.venv/bin/python tgapi_client.py messages --chat me --limit 5
```

### 7) Örnek betikler

```bash
bash examples/curl_examples.sh                  # güvenli: dry_run + salt okunur + hata örnekleri
bash examples/curl_examples.sh --send           # + `me` hedefine küçük gerçek dosya ve mesaj
.venv/bin/python examples/python_client_demo.py
.venv/bin/python examples/python_client_demo.py --dry-run-mb 32
.venv/bin/python examples/python_client_demo.py --send-small   # GERÇEK: hedef me
.venv/bin/python examples/mcp_test.py           # MCP stdio duman testi
```

> **Test kuralı:** yalnızca `test` hesabı; gerçek gönderim yalnızca `me`
> (Kaydedilenler); **silme yok**; test dosyaları `/tmp`'de üretilip `rm` ile
> silinir. `--send` / `--send-small` bayrakları gerçek gönderim yapar.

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
| GET | `/v1/accounts/{account}` | ✓ | Profil (Telegram'a bağlanır): `{id,label,user_id,first_name,username,premium,dc_id,server,max_parts,max_file_bytes}`; telefon dönmez |
| POST | `/v1/uploads` | ✓ | Upload job'ı: yeni iş **202**, idempotent replay **200** (`X-Idempotent-Replay: true`); `data` = job |
| POST | `/v1/messages` | ✓ | Metin mesajı job'ı: yeni iş **202**, replay **200**; `data` = job |
| GET | `/v1/jobs` | ✓ | Filtre: `account`, `status`, `kind`, `limit` (1..100, vars. 20), `offset` → `{items, count, total, limit, offset}` (`count`=bu sayfa, `total`=filtre toplamı) |
| GET | `/v1/jobs/{job_id}` | ✓ | Job durumu: `data` = job (`status`, `progress`, `result`, `error`, …) |
| GET | `/v1/jobs/{job_id}/wait` | ✓ | `timeout_seconds` 0..600 (vars. 60); terminal olana kadar bekler → `{job, timed_out}`; süre dolarsa `timed_out:true`, HTTP 200 |
| POST | `/v1/jobs/{job_id}/cancel` | ✓ | `queued` → anında `canceled`; çalışan → uçuştaki parçalar tamamlanır, yeni parça başlamaz, mesaj gönderilmez; terminalse `409 JOB_NOT_CANCELABLE`; `data` = güncel job |
| POST | `/v1/jobs/{job_id}/retry` | ✓ | Yalnızca `failed`/`canceled` → yeni job (**202**, replay **200**); aksi `409 JOB_NOT_RETRYABLE`; `data` = yeni job |
| GET | `/v1/chats` | ✓ | Diyalog listesi: `account`, `limit` (vars. 30), `query` → `{items:[{id,title,type,username,unread,last_message_date}], count}` |
| GET | `/v1/chats/{chat}` | ✓ | Sohbet çözümle: `{id,title,type,username,is_forum?}` |
| GET | `/v1/messages` | ✓ | Mesaj listesi (salt okunur): **`chat` zorunlu** (`me`/ID/`@kullanıcıadı`), `account`, `limit` (vars. 20), `offset_id` → `{items:[{id,date,sender_id,text,reply_to,media:{type,document:{id,size,name,mime,mime_type}|null,has_photo}}], count}` |
| POST | `/v1/messages` | ✓ | Metin mesajı: `{account?, target, text, topic?, parse_mode?:"html"|"md"|null, silent?:false, idempotency_key?}` → 202 job |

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
  "idempotency_key": "abc123"        // opsiyonel 1..128 karakter
}
```

- `as=auto`: video uzantısı (`.mp4 .mkv .mov .webm .m4v .avi`) **ve** `ffprobe`
  başarılıysa video attribute + kapak; değilse doküman. `as=video`: `ffprobe`
  zorunlu, başarısızsa senkron `400 VIDEO_METADATA_FAILED`. `as=document`:
  video attribute yok.
- `thumbnail=auto`: video için 1. sn'den 320px JPG (`ffmpeg`), başarısızsa
  kapaksız devam. `none`: kapak yok. Yol: izinli kök altında olmalı.
- `topic` verilirse `target` zorunludur; `reply_to=topic` kullanılır.
- `file_path` doğrulama: `resolve()` sonrası izinli kök dışındaysa
  `PATH_NOT_ALLOWED` (403); yoksa `FILE_NOT_FOUND` (400); dizin/boş dosya →
  `VALIDATION_ERROR` (422).
- Boyut: `part_count = ceil(size / (part_size_kb*1024))`; `part_count > max_parts`
  → `FILE_TOO_LARGE` (400; mesajda hesap tipi, maksimum bayt ve parça sayısı).
- `idempotency_key`: kapsam `(account, kind, key)`; aynı anahtar + aynı normalize
  gövde → mevcut job (200 + `X-Idempotent-Replay: true`); farklı gövde → 409
  `IDEMPOTENCY_CONFLICT`. `request_hash`: varsayılanlar doldurulduktan sonraki
  normalize gövdenin SHA-256'sı.

### Job nesnesi

```json
{
  "id": "job_1a2b3c4d5e6f",
  "kind": "upload",                  // "upload" | "send_message"
  "account": "test",
  "status": "running",               // queued | running | uploading | sending | done | failed | canceled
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
{"message_id": 444, "chat_id": -1001234567890, "topic": 513,
 "document": {"id": 123, "size": 67108864, "mime_type": "video/x-matroska", "name": "bolum.mkv",
              "has_video_attribute": true, "has_thumbnail": true},
 "local_size": 67108864,
 "verification": {"size_ok": true, "remote_size": 67108864, "topic_ok": true,
                  "reply_to": {"reply_to_msg_id": 513, "reply_to_top_id": 513}},
 "upload_seconds": 3.4, "send_seconds": 0.2, "total_seconds": 3.6, "avg_mb_s": 18.5,
 "flood_waits": 0, "retries": 0}
```

`topic` verilmediyse `topic:null`, `topic_ok:null`. `topic_ok`: `reply_to_top_id ==
topic` veya `reply_to_msg_id == topic` ise `true`; alanlar yoksa `null`;
uyuşmuyorsa `false` (iş yine `done`; `verification.topic_warning` eklenebilir).

**Dry-run sonucu:** `{"dry_run": true, "file_id": ..., "parts": 128, "bytes": 67108864,
"upload_seconds": ..., "avg_mb_s": ..., "flood_waits": ..., "retries": ...}` —
mesaj gönderilmez.

**`send_message` sonucu:** `{"message_id": 445, "chat_id": ..., "topic": null,
"date": "ISO", "reply_to": {...}|null}`.

### Örnek: hata zarfı

```json
{"ok": false,
 "error": {"code": "PATH_NOT_ALLOWED",
           "message": "file_path izinli kök dizinlerin dışında: /etc/passwd",
           "retryable": false,
           "details": {"allowed_roots": ["/home/kullanici", "/tmp"]}},
 "request_id": "req_a20ccac7"}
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
```

- `send_message`: `queued → running → done | failed`.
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
  hata değildir; `job.status` geçici olabilir. `tgapi_client.py wait <id>` tek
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
| `FILE_TOO_LARGE` | 400 | false | `part_count > max_parts`. Non-premium 2 GiB/4000 parça, premium 4 GiB/8000 parça. Dosyayı bölün. |
| `IDEMPOTENCY_CONFLICT` | 409 | false | Aynı anahtar farklı gövdeyle kullanılmış. Yeni anahtar üretin veya aynı isteği tekrarlayın. |
| `JOB_NOT_CANCELABLE` | 409 | false | Job zaten terminal; güncel durumu okuyun. |
| `JOB_NOT_RETRYABLE` | 409 | false | Yalnızca `failed`/`canceled` job'lar retry edilebilir. |
| `TARGET_INVALID` | 400 | false | Hedef çözümlenemedi (`me` | sayısal ID | `@kullanıcıadı`). |
| `VIDEO_METADATA_FAILED` | 400 | false | `as=video` için `ffprobe` başarısız; `as=auto`/`document` deneyin. |
| `FLOOD_WAIT` | 429 | **true** | Telegram flood beklemesi (`TGAPI_MAX_FLOOD_WAIT_S` üstü). Bekleyip `retry` veya yeni istekle deneyin. |
| `UPLOAD_FAILED` | 502 | **true** | Yükleme/bağlantı hatası; backoff ile tekrar deneyin. |
| `INTERNAL` | 500 | **true** | Sunucu iç hatası; `request_id` ile loglara bakın. |
| `SERVER_RESTARTED` | job error | **true** | Sunucu yeniden başladı; `retry` ile yeniden deneyin. |
| `CANCELED` | job error | false | İş iptal edildi (`cancel`). |

İstemci/MCP tarafı ek kodlar: `CONNECTION_ERROR` (retryable=true — sunucu kapalı),
`TIMEOUT` (true), `CONFIG_ERROR` (false — API anahtarı yok), `INVALID_RESPONSE`
(true — yanlış port/URL), `USAGE_ERROR` (false — CLI kullanım hatası),
`UNKNOWN_TOOL` / `INVALID_ARGUMENTS` (false — MCP).

> **AI/otomasyon için:** yalnızca `retryable=true` hatalarda artan backoff (2, 4,
> 8… sn, en fazla 6 deneme) uygulayın; `retryable=false` ise isteği düzeltin.
> Ayrıntı: [docs/AI_KULLANIM.md](docs/AI_KULLANIM.md).

---

## AI kullanımı

- **[llms.txt](llms.txt)** — AI/LLM için kısa özet, uç listesi, hata kodları,
  MCP araçları ve dosya bağlantıları (tek dosyada).
- **[docs/AI_KULLANIM.md](docs/AI_KULLANIM.md)** — adım adım akış (health →
  dry_run → upload → wait → doğrulama), idempotency, hata/retry tablosu,
  yasaklar, örnek curl/Python/MCP çağrıları, örnek prompt'lar.
- **[docs/openapi.json](docs/openapi.json)** — OpenAPI 3.1.0; LLM'ler veya
  kod üreticileri doğrudan okuyabilir (güvenlik şemaları: `ApiKeyAuth`,
  `BearerAuth`).
- **[mcp_server.py](mcp_server.py)** — AI istemcilerinin araç olarak
  kullanabileceği MCP stdio sunucusu (aşağıda).
- **[tgapi_client.py](tgapi_client.py)** — AI ajanlarının alt süreç olarak
  çağırabileceği CLI (`--json` ile makine okunur çıktı, çıkış kodları 0/1/2).

**Altın kurallar (özet):** silme yok; testte yalnızca `test` hesabı; gerçek
gönderim yalnızca `me`; büyük dosyada önce `dry_run`; 2 GiB/4 GiB sınırı; aynı
hesapta tek iş; yalnızca `retryable=true` hatalarda tekrar; API anahtarını
sızdırma. Tam liste: [AI_KULLANIM.md §2](docs/AI_KULLANIM.md#2-altın-kurallar-ihlal-etmeyin).

---

## MCP kurulumu

`mcp_server.py`, **MCP (Model Context Protocol) stdio** sunucusudur: JSON-RPC
2.0, satır başına JSON (MCP standardı; `Content-Length` çerçeveleme de kabul
edilir). Yalnızca Python standart kütüphanesi + yerel `tgapi_client.py` kullanır.
stdout'a **yalnızca JSON-RPC** yazar; loglar stderr'e gider.

### Elle çalıştırma / hızlı kontrol

```bash
cd ~/tg-ai-panel/telegram-api

# ping → {"jsonrpc":"2.0","id":1,"result":{}}
echo '{"jsonrpc":"2.0","id":1,"method":"ping"}' | .venv/bin/python mcp_server.py

# Duman testi: initialize → notifications/initialized → ping → tools/list →
# tg_health → hata yolları → varsayılan protocolVersion
.venv/bin/python examples/mcp_test.py
```

MCP istemcisi süreci kendisi başlatır; `python3 mcp_server.py` komutu (stdio)
yeterlidir. API anahtarı ve URL ortamdan, yoksa `telegram-api/.env`'den okunur;
ek ortam değişkeni vermek zorunlu değildir:

```bash
# İsteğe bağlı: farklı sunucu/anahtar ile
TGAPI_URL=http://127.0.0.1:8099 TGAPI_API_KEY="$(grep '^TGAPI_API_KEY=' .env | cut -d= -f2-)" \
  .venv/bin/python mcp_server.py
# veya: .venv/bin/python mcp_server.py --url http://127.0.0.1:8099
```

### Desteklenen MCP metotları

| Metot | Davranış |
|---|---|
| `initialize` | İstemcinin `protocolVersion` değerini **yankılar**; yoksa `"2024-11-05"`. `capabilities.tools`, `serverInfo {name:"tg-ai-panel", version:"0.1.0"}`, `instructions` döner. |
| `notifications/initialized` | Bildirim; **yanıt yok**. (Tüm bildirimler yanıtsızdır.) |
| `ping` | `{}` döner. |
| `tools/list` | 8 araç + JSON Schema girdileri. |
| `tools/call` | `{content:[{type:"text", text:"<JSON>"}], isError: bool}`. Bilinmeyen araç/eksik argüman → `isError:true` + açıklayıcı JSON. |
| `resources/list`, `resources/templates/list`, `prompts/list` | Boş listeler (istemci uyumluluğu). |
| Bilinmeyen metot | JSON-RPC `-32601`; geçersiz JSON `-32700`; geçersiz istek `-32600`. |

### Araçlar

| Araç | Zorunlu | Opsiyonel | Dönen `data` |
|---|---|---|---|
| `tg_health` | — | — | health verisi (`status`, `aes_backend`, `accounts`, `jobs`…) |
| `tg_list_accounts` | — | `account` | hesap listesi; `account` verilirse profil (bağlanır) |
| `tg_upload_file` | `file_path` | `target`, `topic`, `caption`, `account`, `as`, `concurrency`, `part_size_kb`, `thumbnail`, `parse_mode`, `supports_streaming`, `dry_run`, `idempotency_key`, `wait_seconds` | job; `wait_seconds>0` ise `{job, timed_out}` |
| `tg_send_message` | `target`, `text` | `topic`, `account`, `parse_mode`, `silent`, `idempotency_key`, `wait_seconds` | job; `wait_seconds>0` ise `{job, timed_out}` |
| `tg_get_job` | `job_id` | — | job |
| `tg_wait_job` | `job_id` | `timeout_seconds` (vars. 60; 0 = anında durum; 0..3600) | `{job, timed_out}` |
| `tg_list_chats` | — | `account`, `limit` (1..100), `query` | `{items, count}` |
| `tg_get_messages` | `chat` | `account`, `limit` (1..100), `offset_id` | `{items, count}` |

`tg_upload_file` `file_path` için mutlak yol önerilir; göreli yollar MCP
sürecinin çalışma dizinine göre mutlaklaştırılır. `dry_run=false` iken `target`
zorunludur (yoksa `isError:true` + `VALIDATION_ERROR` döner; istek HTTP'ye
gitmez). `wait_seconds` 0..3600 arasıdır; 0/yoksa yalnızca job oluşturulur.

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
      "command": "~/tg-ai-panel/telegram-api/.venv/bin/python",
      "args": ["~/tg-ai-panel/telegram-api/mcp_server.py"]
    }
  }
}
```

`TGAPI_API_KEY` yazmak zorunlu değildir: `mcp_server.py` proje dizinindeki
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
      "command": "~/tg-ai-panel/telegram-api/.venv/bin/python",
      "args": ["~/tg-ai-panel/telegram-api/mcp_server.py"]
    }
  }
}
```

### DSH ve diğer MCP istemcileri

Herhangi bir MCP stdio istemcisi için tek gereken: **komut** olarak
`~/tg-ai-panel/telegram-api/.venv/bin/python` (veya sistem
`python3`), **argüman** olarak
`~/tg-ai-panel/telegram-api/mcp_server.py`; `cwd` proje
dizini olabilir (zorunlu değil), ortamda `TGAPI_URL`/`TGAPI_API_KEY` opsiyonel
(yoksa `.env`). DSH'de MCP sunucu tanımı, kullandığınız DSH sürümünün
profil/oturum MCP ayarlarına aynı stdio komutu olarak eklenir (arayüzde MCP
ekleme alanı sürüme göre değişebilir; stdio komutu yukarıdakiyle aynıdır).
MCP'yi desteklemeyen bir istemci için alternatifler: REST (`/openapi.json`),
CLI (`tgapi_client.py --json`) veya `llms.txt`.

**Test:** `TGAPI_MCP_TEST_VERBOSE=1 .venv/bin/python examples/mcp_test.py`
(21 kontrol: initialize/protocolVersion yankısı, bildirime yanıt olmaması, ping,
tools/list şeması, tg_health, hata yolları, bilinmeyen metot, stdout/stderr
ayrımı, varsayılan `2024-11-05`).

---

## Python istemcisi (`tgapi_client.py`)

Stdlib `urllib.request` tabanlı, bağımlılıksız istemci + CLI. Hem kütüphane
(`TGAPIClient`, `wait_for_job`, `ApiError`) hem komut satırı aracıdır.

**Yapılandırma:** `TGAPI_URL` (vars. `http://127.0.0.1:8099`) ve
`TGAPI_API_KEY` (ortam değişkeni; yoksa `telegram-api/.env`). `--url` ile de
verilebilir. `/v1/health` anahtarsız çalışır.

```bash
.venv/bin/python tgapi_client.py --help
.venv/bin/python tgapi_client.py <komut> --help
```

| Komut | Ne yapar |
|---|---|
| `health` | `GET /v1/health` (anahtarsız) |
| `accounts [--account ID]` | Hesap listesi; `--account` ile profil (`GET /v1/accounts/{id}`) |
| `upload --path DOSYA [--target HEDEF] [--topic N] [--caption M] [--as auto\|video\|document] [--account H] [--concurrency N] [--part-size-kb 128\|256\|512] [--thumbnail auto\|none\|YOL] [--no-streaming] [--parse-mode html\|md] [--dry-run] [--idempotency-key K] [--wait [--wait-timeout SN]]` | Upload job'ı; `--dry-run` mesaj göndermez; `--wait` terminal olana kadar `/wait` döngüsü; `--wait` yoksa job'ı hemen yazdırır |
| `send --target HEDEF --text METİN [--topic N] [--account H] [--parse-mode html\|md] [--silent] [--idempotency-key K] [--wait [--wait-timeout SN]]` | Metin mesajı job'ı |
| `job JOB_ID` | Job durumu (`GET /v1/jobs/{id}`) |
| `wait JOB_ID [--timeout 60]` | `GET /v1/jobs/{id}/wait?timeout_seconds=N` (tek çağrı, 0..600); `data:{job,timed_out}` yazdırır |
| `jobs [--account H] [--status D] [--kind upload\|send_message] [--limit N] [--offset N]` | Job listesi |
| `cancel JOB_ID` / `retry JOB_ID` | İptal / yeniden deneme |
| `chats [--account H] [--limit N] [--query M] [--chat SOHBET]` | Diyalog listesi; `--chat` ile tek sohbet çözümleme |
| `messages --chat SOHBET [--account H] [--limit N] [--offset-id ID]` | Mesaj listesi (salt okunur; `--chat` zorunlu) |

**Genel bayraklar:** `--json` (komuttan önce veya sonra), `--url URL`,
`--version`, `-h/--help`.

**Çıktı ve çıkış kodları:**

- Varsayılan: başarılı yanıtın `data` alanı okunaklı JSON olarak stdout'a;
  hatalar insan dostu çok satırlı metin olarak stderr'e (`API hatası: KOD (HTTP N)`,
  mesaj, `retryable`, `request_id`, `details`).
- `--json`: başarılı ve hatalı yanıtların **tümü** tek satır JSON zarf olarak
  stdout'a (hata: `{"ok":false,"error":{...},"request_id":...}`). Betikler/ajanlar
  için önerilir.
- Çıkış kodları: **0** başarılı; **1** API/ağ hatası, ya da `wait`/`--wait`
  sonunda iş `failed`/`canceled` veya bekleme zaman aşımı; **2** kullanım /
  yapılandırma hatası (geçersiz argüman, eksik `--target`, eksik API anahtarı).
- `job`/`jobs`/`chats`/`messages`: sorgu başarılıysa iş durumu ne olursa olsun 0.
- `upload --wait` / `send --wait`: son job'ı yazdırır (böylece `.result.message_id`
  doğrudan okunur); `done` → 0, `failed`/`canceled`/zaman aşımı → 1.
- `wait`: `{job, timed_out}` yazdırır; `done` → 0, aksi (failed/canceled/timed_out) → 1.

```bash
# Güvenli dry-run + bekle (JSON zarf)
.venv/bin/python tgapi_client.py upload --path /tmp/tgapi_dry.bin --dry-run --wait --json

# Gerçek: `me` hedefine küçük dosya; idempotency + otomatik bekleme
.venv/bin/python tgapi_client.py upload --path /tmp/tgapi_kucuk.txt --target me \
  --caption "TGAPI istemci testi" --idempotency-key istemci-001 --wait --json

# Metin mesajı `me` hedefine
.venv/bin/python tgapi_client.py send --target me --text "TGAPI test mesajı" --wait --json

# Job bekleme (tek çağrı) ve durum
.venv/bin/python tgapi_client.py wait job_1a2b3c4d5e6f --timeout 60
.venv/bin/python tgapi_client.py job job_1a2b3c4d5e6f --json

# Hata durumunda: stderr'de güzel zarf, çıkış 1
.venv/bin/python tgapi_client.py upload --path /etc/passwd --dry-run
```

**Kütüphane olarak:**

```python
import sys
sys.path.insert(0, "~/tg-ai-panel/telegram-api")
from tgapi_client import TGAPIClient, wait_for_job, ApiError

client = TGAPIClient()                      # TGAPI_URL + TGAPI_API_KEY (env/.env)
print(client.health()["status"])            # "ok"
job = client.create_upload({"file_path": "/tmp/test.bin", "dry_run": True})
final_job, timed_out, _ = wait_for_job(client, job["id"], total_timeout=180)
print(final_job["status"], final_job.get("result"))
```

`client.last_request_id` son çağrının `request_id`'sini tutar. Tam örnek:
[`examples/python_client_demo.py`](examples/python_client_demo.py) (varsayılan
salt okunur; `--dry-run-mb 32` hız testi; `--send-small` gerçek `me` gönderimi).

---

## Sınırlar (v0.1)

- **Silme yoktur.** Hiçbir silme ucu/metodu yoktur; `delete_messages`
  çağrılmaz. Gönderilen test mesajları Kaydedilenler'de kalır.
- **Yalnızca yerel dosya yolu:** `POST /v1/uploads` `file_path` (ve `thumbnail`)
  sunucunun gördüğü yerel dosya sisteminden okur; multipart/uzak URL ile yükleme
  yoktur. Dosya izinli kökler altında olmalıdır (`TGAPI_ALLOWED_ROOTS`).
- **Tek süreç / tek worker:** aynı anda tek API süreci ve tek Telegram oturumu;
  aynı session'ı başka süreçle açmayın. Ölçek için yatay çoğaltma yoktur.
- **Hesap başına tek eşzamanlı iş:** `TGAPI_MAX_CONCURRENT_JOBS_PER_ACCOUNT=1`;
  ikinci iş `queued` bekler. Çoklu hesap paralel yürütme yoktur.
- **Boyut:** non-premium **2 GiB** (2.097.152.000 bayt, 4000 parça), premium
  **4 GiB** (4.194.304.000 bayt, 8000 parça); 512 KiB parçayla. Daha büyük
  dosyalar bölünmelidir. `max_file_bytes` hesap profilinden okunur.
- **Yükleme yönü:** yalnızca yükleme + metin mesajı + sohbet/mesaj okuma;
  indirme, medya düzenleme, albüm/çoklu dosya, iletme/forward yoktur.
- **Kimlik doğrulama:** tek paylaşılan API anahtarı; kullanıcı/rol ayrımı,
  rate limit, audit log yoktur. Yalnızca localhost içindir.
- **Bildirim yok:** webhook/SSE yoktur; job durumu `poll`/`wait` ile izlenir.
- **Tek bağlantı:** yükleme tek TCP bağlantısında paralel parçalarla yapılır
  (ölçüm: 8–16 parça en iyi; çoklu bağlantı bu ortamda kazanç sağlamadı).
- **Dry-run:** yükleme yapılır, mesaj gönderilmez; video attribute/kapak
  üretimi dry_run'da uygulanmaz.
- **Test kuralı:** `test` hesabı + `me` hedefi; `a` hesabı testlerde kullanılmaz.

---

## Yol haritası (v0.2)

- **Multipart / uzak yükleme:** `file_path` yanında `multipart/form-data` veya
  izinli URL'den indirip yükleme (SSRF korumalı, boyut sınırlı).
- **Onaylı silme:** açık onay bayrağı + ayrı yetki/anahtar ile sınırlı silme
  ucu (v0.1'de bilinçli olarak yok; kazara veri kaybını önlemek için).
- **İndirme:** medya/mesaj indirme ve yerel diske kaydetme (izinli köklere).
- **Çoklu hesap paralel:** hesap başına kuyruk + hesaplar arası paralel iş;
  hesap seçimi/otomatik dengeleme.
- **Webhook / SSE:** job durum olayları için `POST` webhook (imzalı) ve
  `GET /v1/jobs/{id}/events` (SSE) akışı; böylece poll gerekmez.
- **Ek yetenekler:** albüm/çoklu dosya, medya düzenleme, forward, iletim
  zamanlaması, rate limit/kota, çoklu anahtar/rol, TLS'li uzak erişim profili,
  daha fazla parça boyutu, resumable upload.

---

## Sorun giderme

| Sorun | Olası neden / çözüm |
|---|---|
| **401 `UNAUTHORIZED`** | Anahtar yok/yanlış. `TGAPI_API_KEY`'in `.env`'de tanımlı olduğunu ve istemcinin aynı anahtarı kullandığını doğrulayın (`#` yorumları, boşluk, tırnak). `X-API-Key: <key>` veya `Authorization: Bearer <key>`. `/v1/health` anahtarsız çalışır — 401 alırsanız yanlış uca/porta gidiyor olabilirsiniz. |
| **`CONNECTION_ERROR` / connection refused** | Sunucu kapalı veya yanlış port. `bash run.sh` (veya `nohup bash run.sh > data/server.log 2>&1 &`); `curl -s http://127.0.0.1:8099/v1/health`; `TGAPI_URL`/`TGAPI_PORT`'u kontrol edin. |
| **Session lock / `database is locked` / `sqlite3.OperationalError`** | Aynı Telegram session dosyası başka bir süreç tarafından kullanılıyor (ikinci API süreci, başka bir istemci/araç, eski bir uvicorn). Tek API süreci bırakın: `cat data/server.pid`, `ps aux | grep uvicorn`; eski süreci durdurun, `data/` altındaki gereksiz süreçleri kapatın. Aynı session'ı iki farklı istemciyle açmayın. |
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
| **MCP yanıt vermiyor / istemci bağlanamıyor** | `examples/mcp_test.py` çalıştırın. stdout'a log karışmamalı (loglar stderr); komut/argüman yolları mutlak olmalı; `.venv/bin/python` mevcut olmalı; sunucu ayakta olmalı. MCP sürecini anahtar değişikliğinden sonra yeniden başlatın. |
| **MCP'de `isError:false` ama iş başarısız** | Beklenen davranış: `isError` yalnızca API/doğrulama/taşıma hatası içindir. `job.status` (`failed`/`canceled`), `job.error.code`, `job.error.retryable` alanlarına bakın. |
| **`timed_out: true`** | Hata değil; bekleme süresi doldu. `tg_get_job`/`GET /v1/jobs/{id}` ile durumu okuyup tekrar bekleyin. |
| **Test mesajları Kaydedilenler'de birikti** | v0.1'de silme yoktur; küçük ve az sayıda test mesajı bırakın. Silme v0.2 yol haritasındadır (onaylı). |
| **`/openapi.json` 401 döndürüyor** | `/openapi.json`, `/docs`, `/redoc`, `/v1/health` anahtarsız olmalıdır. Dönerse yanlış URL/port veya farklı bir sunucu (proxy) olabilir; `data/server.log` ve çalışan süreçleri kontrol edin. |

---

## Dosya haritası

```
telegram-api/
├── README.md                  # Bu dosya: ürün, kurulum, API, MCP, sorun giderme
├── CONTRACT.md                # Ürün sözleşmesi (tek doğruluk kaynağı)
├── llms.txt                   # AI/LLM için kısa özet + uçlar + dosya linkleri
├── docs/
│   ├── AI_KULLANIM.md         # AI ajanı rehberi (akış, hata/retry, örnekler, prompt'lar)
│   └── openapi.json           # OpenAPI 3.1.0 şeması (GET /openapi.json'dan alınmış)
├── tgapi_client.py            # Stdlib Python istemcisi + CLI (health, accounts, upload, send, job, wait, jobs, cancel, retry, chats, messages)
├── mcp_server.py              # MCP stdio JSON-RPC 2.0 sunucusu (8 araç; stdlib)
├── examples/
│   ├── README.md              # Örneklerin özeti ve güvenli çalıştırma notları
│   ├── curl_examples.sh       # curl örnekleri (güvenli varsayılan; --send ile `me` gönderimi)
│   ├── python_client_demo.py  # tgapi_client kullanım demosu (--dry-run-mb, --send-small)
│   └── mcp_test.py            # MCP stdio duman testi (initialize → tools/list → tg_health)
├── .env.example               # Tüm ortam değişkenleri (örnek değerler; gerçek anahtar yok)
├── config/
│   ├── accounts.example.json  # Örnek hesap yapılandırması (gerçek session yolu yok)
│   └── accounts.json          # Gerçek hesap tanımları (yerel; repoya eklemeyin)
├── .env                       # Gerçek yapılandırma (gizli; repoya eklemeyin)
├── requirements.txt           # fastapi, uvicorn, telethon, cryptg, httpx, pytest
├── run.sh                     # Sunucuyu başlatır (tek worker, 127.0.0.1:8099)
├── tgapi/                     # Backend: main, worker, upload_engine, telegram_manager, db, config, auth, errors, models, paths
├── scripts/smoke_test.py      # Backend smoke testi
├── tests/                     # QA test paketi + QA raporu (tests/QA-RAPORU.md)
├── data/                      # Runtime: tgapi.sqlite3, server.log, server.pid, tmp/ (kalıcı değil)
└── .venv/                     # Python 3.10 sanal ortamı (kurulu)
```

İlgili çalışma alanı dosyaları: `../rapor/` (HTML araştırma/test raporu),
`../arastirma/` (araştırma notları ve benchmark logları), `../CONTRACT.md` kopyası
bu dizindeki [CONTRACT.md](CONTRACT.md)'dir.

---

## Katkı ve test

- Sözleşme: [CONTRACT.md](CONTRACT.md) — çelişkide bu dosya ve sözleşme esastır.
- Testler: `tests/` (api-qa); `.venv/bin/python -m pytest tests -q`. Testler
  canlı sunucu (`127.0.0.1:8099`) bekler; `test` hesabı + `me` hedefi; silme yok.
- Doküman/istemci doğrulaması: `bash examples/curl_examples.sh`,
  `.venv/bin/python examples/python_client_demo.py`,
  `.venv/bin/python examples/mcp_test.py`, `curl -s .../openapi.json | jq .`,
  `tgapi_client.py --help` / `health` / `accounts` / dry-run upload.
- `docs/openapi.json` sunucudan alınmıştır; API değişince yenileyin:
  `curl -s http://127.0.0.1:8099/openapi.json -o docs/openapi.json`.
- **Silme yasağı:** testlerde ve örneklerde hiçbir silme çağrısı yapılmaz;
  yalnızca `test` hesabı ve gerçek gönderimde `me` hedefi kullanılır.
