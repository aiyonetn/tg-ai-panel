# Örnekler

Bu dizin, TG AI Panel'yi güvenli biçimde denemek için çalıştırılabilir
örnekler içerir. **Varsayılan çalıştırmalar hiçbir mesaj göndermez ve hiçbir
şey silmez**; gerçek gönderim/indirme yapan adımlar açıkça işaretlidir ve
yalnızca `me` (Kaydedilenler) hedefine yöneliktir. Web arayüzü (panel) yoktur;
kullanım REST/curl, CLI (`tgapi_client.py`), MCP (`mcp_server.py`) ve bu
örnekler üzerindendir.

| Dosya | Ne yapar | Gerçek gönderim? |
|---|---|---|
| [`curl_examples.sh`](curl_examples.sh) | Sağlık, hesaplar, dry-run upload, job bekleme, idempotency, job listesi, sohbet/mesaj okuma, **forum konuları (topics)**, **arama (search)**, **medya bilgisi (duration/width/height)**, **mükerrer ön kontrol (precheck)**, **webhook kaydı/liste/patch (enabled:false; test ATILMAZ)**, hata zarfı örnekleri | Varsayılan: **hayır** (yeni bölümler salt okunur). Opt-in: `--download` (me'deki mevcut küçük dosyayı `/tmp`'ye indirir; salt okuma, Telegram'dan silme yok), `--sse` (dry-run job + `curl -N`), `--webhook` (webhook `test` + dry-run tetikleme; gerçek POST atar, alıcı gerekir), `--send` (küçük dosya + metin → `me`) |
| [`python_client_demo.py`](python_client_demo.py) | `tgapi_client.py` kullanımı: health, accounts, chats, messages, topics, **search**, **medya bilgisi**, **precheck**, **webhook listesi** (hepsi salt okunur); `--dry-run-mb N` ile hız ölçümü | Varsayılan: **hayır**. `--download-small` mevcut küçük dosyayı `/tmp`'ye indirir (salt okuma; çıkışta siler); `--send-small` küçük dosya + mesaj → `me` |
| [`mcp_test.py`](mcp_test.py) | `mcp_server.py`'yi stdio alt süreci olarak başlatıp MCP protokolünü test eder: `initialize` → `notifications/initialized` → `ping` → `tools/list` (**12 araç**) → `tg_health` → salt okunur topic okuma → **`tg_search`** (global + chat+topic; boş `q` hatası) → **`tg_precheck_upload`** (caption eşleşmesi + yanlış caption; `/tmp`'de geçici dosya) → **`tg_download` yalnız şema/istemci doğrulaması (çağrı YOK)** → hata yolları → varsayılan `protocolVersion` (**47 kontrol**) | **hayır** (salt okunur; gerçek upload/send/download çağrısı yapmaz; `me`'ye/gruba mesaj göndermez) |
| [`webhook_receiver.py`](webhook_receiver.py) | Yerel webhook alıcısı (`127.0.0.1:8765`): `X-TGAI-Signature: sha256=…` HMAC-SHA256 doğrulama (geçersizse 401), `job.done`/`job.failed`/`job.canceled`/`webhook.test` işleme, `--fail-first N` ile yeniden deneme demosu (1 sn/5 sn; 3 deneme), **Stremio indeks tetikleme örneği**, `--register` (webhook oluşturur, çıkışta `enabled:false`), `--self-test` (14 kontrol) | **hayır** (yalnızca alıcı; Telegram'a yazmaz/silmez). `--register` API'de webhook kaydı oluşturur/devre dışı bırakır (silme yok) |

## Ön koşullar

- API sunucusu ayakta: `bash run.sh` (veya arka planda; health:
  `curl -s http://127.0.0.1:8099/v1/health`).
- `telegram-api/.env` içinde `TGAPI_API_KEY` tanımlı (betikler `.env`'i kendisi
  okur; anahtar ekrana yazılmaz).
- `curl`, `python3` (JSON biçimlendirme); `jq` opsiyonel.

## Güvenli çalıştırmalar (önerilen ilk adım)

```bash
cd ~/tg-ai-panel/telegram-api

# 1) curl örnekleri — dry-run + salt okunur + yeni bölümler (search, medya,
#    precheck, webhook kaydı enabled:false) + hata örnekleri
bash examples/curl_examples.sh
# daha büyük dry-run dosyası:  bash examples/curl_examples.sh --dry-mb 64

# 2) Python istemci demosu — salt okunur (search/medya/precheck/webhook listesi dahil)
.venv/bin/python examples/python_client_demo.py
.venv/bin/python examples/python_client_demo.py --dry-run-mb 32

# 3) MCP stdio duman testi (47 kontrol; 12 araç + topic/arama/precheck okuma/hata)
.venv/bin/python examples/mcp_test.py
TGAPI_MCP_TEST_VERBOSE=1 .venv/bin/python examples/mcp_test.py   # sunucu stderr'i ile

# 4) Webhook alıcısı kendi kendini test et (sunucu/API gerekmez; 14 kontrol)
.venv/bin/python examples/webhook_receiver.py --self-test
```

Geçici dosyalar `/tmp` altında (`mktemp -d` / `/tmp/tgapi_demo_*`) üretilir ve
betik çıkışında `rm` ile silinir. `curl_examples.sh` varsayılan çalıştırmada
`enabled:false` bir webhook kaydı oluşturur (silme ucu yok; listede devre dışı
kalır); `--webhook` verilmedikçe `test` ucu çağrılmaz.

## Yeni özellikler — salt okunur bölümler

Aşağıdaki komutlar yalnızca **okur** (mesaj göndermez/silmez); test forum
grupları `-1001234567001` (Regular Show) ve `-1001234567003` (Adventure Time);
`me` forum değildir.

```bash
cd ~/tg-ai-panel/telegram-api
P=.venv/bin/python

# Arama: global + forum konusu (+ sohbet) — msg 256 "Eileen" sonucu
$P tgapi_client.py search --q "Regular Show" --limit 3
$P tgapi_client.py search --q Eileen --chat -1001234567001 --topic 180 --json
$P tgapi_client.py search --q "Regular Show" --chat -1001234567001 --limit 5 --offset-id 256
# Hatalar: boş q → çıkış 2; forum olmayan sohbet + topic → API 400 NOT_A_FORUM (çıkış 1)
$P tgapi_client.py search --q ""
curl -s -H "X-API-Key: $TGAPI_API_KEY" "http://127.0.0.1:8099/v1/search?q=test&chat=-1001234567002&topic=5"

# Medya bilgisi: msg 256 → duration=677.0, width=1600, height=900
$P tgapi_client.py messages --chat -1001234567001 --topic 180 --limit 1 --json

# Mükerrer ön kontrol (salt okunur; job oluşturmaz)
CAP="$(curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/messages?chat=-1001234567001&topic=180&limit=1" | \
  $P -c 'import json,sys; print(json.load(sys.stdin)["data"]["items"][0]["text"])')"
printf 'ornek precheck dosyasi\n' > /tmp/tgapi_precheck_ornek.bin
$P tgapi_client.py precheck --path /tmp/tgapi_precheck_ornek.bin \
  --target -1001234567001 --topic 180 --caption "$CAP"
# yanlış caption → exists=false; me + olmayan caption → false; dosya /tmp'den silinir
$P tgapi_client.py precheck --path /tmp/tgapi_precheck_ornek.bin --target me --caption "olmayan"
rm -f /tmp/tgapi_precheck_ornek.bin

# Webhook listesi (salt okunur; secret gizli)
$P tgapi_client.py webhook list
```

Topic (forum konusu) salt okunur okuma:

```bash
$P tgapi_client.py topics --chat -1001234567001 --limit 3       # tablo
$P tgapi_client.py topics --chat -1001234567001 --topic-id 180  # tek konu
$P tgapi_client.py topics --chat -1001234567001 --q "Sezon 07" --json
$P tgapi_client.py messages --chat -1001234567001 --topic 154 --limit 3
bash examples/curl_examples.sh     # 9b) topic bölümleri + 10b/10c hata örnekleri dahil
```

Topic ID = mesajlardaki `reply_to` = `topics` listesindeki `id`. **Gruplara
test mesajı GÖNDERİLMEZ**; `topic` ile gönderim yalnızca gerçek kullanımda ve
bilinçli olarak yapılır (bkz. [../README.md](../README.md#forum-konuları-topics)).

## Webhook + SSE (uçtan uca, dry-run job ile; mesaj göndermez)

`examples/webhook_receiver.py` yerel alıcıyı başlatır; `--register` ile
`http://127.0.0.1:8765/hook` adresine `job.done` aboneliği oluşturur ve
çıkışta `PATCH {"enabled":false}` yapar (silme yok). Bir dry-run upload job'ı
`job.done` üretir → alıcı HMAC'i doğrular, Stremio tetikleme örneğini basar.

```bash
cd ~/tg-ai-panel/telegram-api
P=.venv/bin/python

# Terminal 1: alıcı + kayıt (ör. 60 sn dinle; Ctrl-C ile de kapanabilir)
$P examples/webhook_receiver.py --register --events job.done --timeout 60

# Terminal 2: bir dry-run job tetikle (mesaj GÖNDERİLMEZ) ve job'ı bekle
truncate -s 8M /tmp/tgapi_dry_8.bin
curl -s -X POST http://127.0.0.1:8099/v1/uploads \
  -H "X-API-Key: $TGAPI_API_KEY" -H 'Content-Type: application/json' \
  -d '{"file_path":"/tmp/tgapi_dry_8.bin","dry_run":true,"concurrency":8}' | python3 -m json.tool
# → job id; GET /v1/jobs/JOB_ID/wait?timeout_seconds=60
rm -f /tmp/tgapi_dry_8.bin

# İsteğe bağlı: test teslimatı (tek deneme; alıcı çalışıyorsa delivered:true)
$P tgapi_client.py webhook test WH_ID
$P tgapi_client.py webhook deliveries WH_ID --limit 5
# Kayıt/liste/patch elle:
$P tgapi_client.py webhook create --hook-url http://127.0.0.1:8765/hook \
  --events job.done --secret 'en-az-8-karakter' --disabled
$P tgapi_client.py webhook patch WH_ID --disabled        # silme yok; devre dışı
```

SSE (`curl -N` opt-in; dry-run job, mesaj göndermez):

```bash
$P tgapi_client.py upload --path /tmp/tgapi_dry_8.bin --dry-run --json   # JOB_ID
curl -N -s -H "X-API-Key: $TGAPI_API_KEY" -H 'Accept: text/event-stream' \
  "http://127.0.0.1:8099/v1/jobs/JOB_ID/events?timeout_seconds=60"
$P tgapi_client.py events JOB_ID --timeout-seconds 60   # aynı akış, CLI ile
# veya toplu: bash examples/curl_examples.sh --sse
```

Webhook ayrıntıları (Stremio örneği, HMAC doğrulama kodu, hata kodları,
sınırlar): [../README.md](../README.md#olaylar-webhook--sse). SSE'de
`EventSource` başlık gönderemez; `curl -N -H`/`fetch`/`events` kullanın.

## İndirme ve gerçek gönderim (yalnızca `me` — bilinçli olarak)

> **Dikkat:** Aşağıdaki `--send` / `--send-small` adımları Kaydedilenler'e
> (`me`) gerçekten küçük bir dosya ve kısa bir mesaj gönderir; `--download` /
> `--download-small` ise `me`'deki **mevcut** küçük dosyayı `/tmp`'ye indirir
> (Telegram'dan silme yok; geçici dizin çıkışta silinir). v0.1'de **silme
> yoktur**; test mesajları Kaydedilenler'de kalır. Başka sohbete/kanala
> göndermeyin; yalnızca `test` hesabı kullanılır; gruplara test mesajı yok.

```bash
cd ~/tg-ai-panel/telegram-api
P=.venv/bin/python

# İndirme (salt okuma): me'deki mevcut küçük dosya → /tmp; çıkışta silinir
bash examples/curl_examples.sh --download
$P examples/python_client_demo.py --download-small
$P tgapi_client.py download --chat me --message-id 444 --dest-dir /tmp/tgapi_indirilenler --wait
#   not: 444 yerine `messages --chat me --limit 100` ile bulduğunuz küçük dosya mesaj ID'si
$P tgapi_client.py download --message-link https://t.me/c/1234567001/256 \
  --dest-dir /tmp/tgapi_indirilenler --wait   # 130 MB grup videosu; istemezseniz çalıştırmayın

# Gerçek gönderim (yalnızca me): küçük dosya + metin mesajı
bash examples/curl_examples.sh --send
$P examples/python_client_demo.py --send-small --skip-readonly
# Yanıt (reply) örneği — önce me'deki bir mesaj ID'sini bulun:
$P tgapi_client.py messages --chat me --limit 5
$P tgapi_client.py send --target me --text "TGAPI yanıt testi" --reply-to 450 --wait
$P tgapi_client.py upload --path /tmp/kucuk.txt --target me --caption "yanıtlı dosya" \
  --reply-to 450 --precheck --wait
```

`--send` / `--send-small` verilmediğinde bu adımlar atlanır ve betikler
"Gerçek gönderim yapılmadı" / "atlandı" notu yazar. `download` örneği büyük
dosyayı indirirse `/tmp/tgapi_indirilenler` altındaki dosyayı işiniz bitince
yerel olarak silin (Telegram'dan silme yok).

## Sonrasında doğrulama

```bash
.venv/bin/python tgapi_client.py messages --chat me --limit 5
.venv/bin/python tgapi_client.py jobs --limit 5
.venv/bin/python tgapi_client.py jobs --kind download --limit 5
.venv/bin/python tgapi_client.py webhook list
```

- `curl_examples.sh --send` çıktısında `message_id`, `verification.size_ok: true`
  ve `send_message` sonucu `message_id` görünmelidir.
- Doğrulama için **silme yapılmaz**; Kaydedilenler'deki mesajlar kalır.

## Sık sorunlar

- `HATA: http://127.0.0.1:8099 adresine ulaşılamıyor` → sunucuyu başlatın:
  `bash run.sh` (arka plan için README "Çalıştırma").
- `UNAUTHORIZED` → `.env` içindeki `TGAPI_API_KEY` ile sunucunun kullandığı
  anahtar aynı mı? (Gerçek ortam değişkeni `.env`'i ezer.)
- `PATH_NOT_ALLOWED` → dosya/`dest_dir` `/tmp` veya ev dizini altında olmalı
  (`TGAPI_ALLOWED_ROOTS`).
- `mcp_test.py` `CONNECTION_ERROR` → API sunucusu kapalı; test `tg_health`
  çağrısı için sunucu ayakta olmalıdır (MCP protokol kontrolleri sunucusuz da
  geçer).
- `NOT_A_FORUM` → topic/arama ucu forum grubu olmayan sohbete çağrıldı (`me`
  forum değildir); `-1001234567001` / `-1001234567003` gibi forum gruplarını
  kullanın; `--q` ile `chat`+`topic` uyumunu kontrol edin.
- `TOPIC_NOT_FOUND` → konu ID'si yok (`999999`); `topics` listesindeki `id`'yi
  kullanın (örn. 180 = Sezon 07, 154 = Sezon 06).
- `DUPLICATE_UPLOAD` (409) → `precheck:true` eşleşme buldu; `details.matches`
  inceleyin; yeni kopya gerçekten isteniyorsa `precheck` olmadan gönderin.
- `NO_MEDIA` → mesajda medya yok; `messages --chat me` içinde
  `media.document` dolu mesaj seçin.
- `LINK_INVALID` / `DEST_INVALID` → `t.me/c/<internal>/<msg>` (veya
  `t.me/<kullanıcıadı>/<msg>`) biçimi ve `/tmp` altında mutlak `dest_dir`
  kullanın.
- Webhook `delivered:false` → alıcı çalışmıyor/2xx dönmüyor; önce
  `webhook_receiver.py --self-test`, sonra `webhook deliveries WH_ID --limit 5`.
- SSE 401 → `EventSource` değil `curl -N -H "X-API-Key: ..."` veya
  `tgapi_client.py events` kullanın.
- Ayrıntılı sorun giderme: [../README.md#sorun-giderme](../README.md#sorun-giderme)
  ve [../docs/AI_KULLANIM.md](../docs/AI_KULLANIM.md).
