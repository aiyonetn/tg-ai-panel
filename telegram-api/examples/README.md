# Örnekler

Bu dizin, TG AI Panel'yi güvenli biçimde denemek için çalıştırılabilir
örnekler içerir. **Varsayılan çalıştırmalar hiçbir mesaj göndermez ve hiçbir
şey silmez**; gerçek gönderim/indirme yapan adımlar açıkça işaretlidir ve
yalnızca `me` (Kaydedilenler) hedefine yöneliktir. API'de HTTP `DELETE` metodu
yoktur; mesaj silme yalnız açık kullanıcı isteğiyle `POST /v1/messages/delete`
(geri alınamaz) ile yapılır ve bu örnekler bilinçli olarak silme çağırmaz.
Web arayüzü (panel) yoktur;
kullanım REST/curl, CLI (`python -m clients.tgapi_client`), MCP (`python -m clients.tgapi_mcp`, paket: `clients/tgapi_mcp`) ve bu
örnekler üzerindendir.

| Dosya | Ne yapar | Gerçek gönderim? |
|---|---|---|
| [`curl_examples.sh`](curl/curl_examples.sh) | Sağlık, hesaplar, dry-run upload, job bekleme, idempotency, job listesi, sohbet/mesaj okuma, **forum konuları (topics)**, **arama (search)**, **medya bilgisi (duration/width/height)**, **mükerrer ön kontrol (precheck)**, **webhook kaydı/liste/patch (enabled:false; test ATILMAZ)**, hata zarfı örnekleri (**forward** ve **albüm** hata örnekleri dahil) | Varsayılan: **hayır** (yeni bölümler salt okunur). Opt-in: `--download` (me'deki mevcut küçük dosyayı `/tmp`'ye indirir; salt okuma, bu örnek Telegram'dan silme yapmaz), `--forward` (me'deki mevcut bir mesajı `me`'ye forward eder; **yeni mesaj oluşur**, bu örnek Telegram'dan silme yapmaz), `--album` (küçük video + `.srt` altyazıyı `me`'ye **tek albüm job'ı** olarak gönderir; video + `.srt` karışık medya sınıfı olduğundan ayrı ardışık mesajlar olur: `grouped=false`, `result.groups` iki tek-öğeli koşu; **yeni mesajlar oluşur**, bu örnek Telegram'dan silme yapmaz), `--sse` (dry-run job + `curl -N`), `--webhook` (webhook `test` + dry-run tetikleme; gerçek POST atar, alıcı gerekir), `--send` (küçük dosya + metin → `me`) |
| [`python_client_demo.py`](python/python_client_demo.py) | `clients.tgapi_client` kullanımı: health, accounts, chats, messages, topics, **search**, **medya bilgisi**, **precheck**, **webhook listesi** (hepsi salt okunur); `--dry-run-mb N` ile hız ölçümü | Varsayılan: **hayır**. `--download-small` mevcut küçük dosyayı `/tmp`'ye indirir (salt okuma; çıkışta siler); `--send-small` küçük dosya + mesaj → `me` |
| [`mcp_test.py`](mcp/mcp_test.py) | `python -m clients.tgapi_mcp` (`clients/tgapi_mcp`) stdio alt sürecini başlatıp MCP protokolünü test eder: `initialize` → `notifications/initialized` → `ping` → `tools/list` (**46 araç**) → `tg_health` → salt okunur topic okuma → **`tg_search`** (global + chat+topic; boş `q` hatası) → **`tg_precheck_upload`** (caption eşleşmesi + yanlış caption; `/tmp`'de geçici dosya) → **`tg_download` yalnız şema/istemci doğrulaması (çağrı YOK)** → **`tg_forward` yalnız şema/istemci doğrulaması (gerçek iletme YOK)** → **`tg_send_album` yalnız şema/istemci doğrulaması (gerçek albüm gönderimi YOK)** → yeni 32 araç (hesap/mesaj/forward/chat admin/job/webhook) yalnız şema/istemci doğrulaması (HTTP çağrısı YOK) → hata yolları → varsayılan `protocolVersion` (**68 kontrol**) | **hayır** (salt okunur; gerçek upload/send/download/forward/album çağrısı yapmaz; `me`'ye/gruba mesaj göndermez) |
| [`webhook_receiver.py`](webhook/webhook_receiver.py) | Yerel webhook alıcısı (`127.0.0.1:8765`): `X-TGAI-Signature: sha256=…` HMAC-SHA256 doğrulama (geçersizse 401), `job.done`/`job.failed`/`job.canceled`/`webhook.test` işleme, `--fail-first N` ile yeniden deneme demosu (1 sn/5 sn; 3 deneme), **Stremio indeks tetikleme örneği**, `--register` (webhook oluşturur, çıkışta `enabled:false`), `--self-test` (14 kontrol) | **hayır** (yalnızca alıcı; Telegram'a yazmaz/silmez). `--register` API'de webhook kaydı oluşturur/devre dışı bırakır (silme yok) |

**MCP araçları (46):** mevcut 14 (`tg_health`, `tg_list_accounts`, `tg_upload_file`, `tg_send_message`, `tg_get_job`, `tg_wait_job`, `tg_list_chats`, `tg_get_messages`, `tg_list_topics`, `tg_search`, `tg_precheck_upload`, `tg_download`, `tg_forward`, `tg_send_album`) + yeni 32:
- **Hesap (9):** `tg_get_account`, `tg_add_account`, `tg_remove_account`, `tg_account_status`, `tg_login_send_code`, `tg_login_verify`, `tg_login_qr_start`, `tg_login_qr_status`, `tg_logout`
- **Mesaj (3):** `tg_edit_message`, `tg_delete_message`, `tg_react_message`
- **Forward (1):** `tg_bulk_forward`
- **Chat admin (9):** `tg_get_chat`, `tg_join_chat`, `tg_leave_chat`, `tg_list_participants`, `tg_create_invite`, `tg_create_topic`, `tg_get_topic`, `tg_update_topic`, `tg_pin_message`
- **Job (4):** `tg_list_jobs`, `tg_cancel_job`, `tg_retry_job`, `tg_job_events`
- **Webhook (6):** `tg_list_webhooks`, `tg_create_webhook`, `tg_get_webhook`, `tg_update_webhook`, `tg_test_webhook`, `tg_list_webhook_deliveries`

## Ön koşullar

- API sunucusu ayakta: `bash run.sh` (veya arka planda; health:
  `curl -s http://127.0.0.1:8099/v1/health`).
- `telegram-api/.env` içinde `TGAPI_API_KEY` tanımlı (betikler `.env`'i kendisi
  okur; anahtar ekrana yazılmaz).
- `curl`, `python3` (JSON biçimlendirme); `jq` opsiyonel.

## Güvenli çalıştırmalar (önerilen ilk adım)

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api

# 1) curl örnekleri — dry-run + salt okunur + yeni bölümler (search, medya,
#    precheck, webhook kaydı enabled:false) + hata örnekleri
bash examples/curl/curl_examples.sh
# daha büyük dry-run dosyası:  bash examples/curl/curl_examples.sh --dry-mb 64

# 2) Python istemci demosu — salt okunur (search/medya/precheck/webhook listesi dahil)
.venv/bin/python examples/python/python_client_demo.py
.venv/bin/python examples/python/python_client_demo.py --dry-run-mb 32

# 3) MCP stdio duman testi (68 kontrol; 46 araç + topic/arama/precheck okuma/hata)
.venv/bin/python examples/mcp/mcp_test.py
TGAPI_MCP_TEST_VERBOSE=1 .venv/bin/python examples/mcp/mcp_test.py   # sunucu stderr'i ile

# 4) Webhook alıcısı kendi kendini test et (sunucu/API gerekmez; 14 kontrol)
.venv/bin/python examples/webhook/webhook_receiver.py --self-test
```

Geçici dosyalar `/tmp` altında (`mktemp -d` / `/tmp/tgapi_demo_*`) üretilir ve
betik çıkışında `rm` ile silinir. `curl_examples.sh` varsayılan çalıştırmada
`enabled:false` bir webhook kaydı oluşturur (silme ucu yok; listede devre dışı
kalır); `--webhook` verilmedikçe `test` ucu çağrılmaz.

## Yeni özellikler — salt okunur bölümler

Aşağıdaki komutlar yalnızca **okur** (mesaj göndermez/silmez; HTTP `DELETE`
yoktur; mesaj silme yalnız bilinçli `POST /v1/messages/delete`, geri alınamaz);
test forum grupları `-1003930719892` (Regular Show) ve `-1004499591562`
(Adventure Time); `me` forum değildir.

**Wave 1:** hesap ekleme/kaldırma/login/2FA/QR/logout/status, mesaj
düzenle/sil/react, sohbet yönetimi (join/leave/participants/invite/pin + forum
konu create/edit) ve toplu forward (`POST /v1/forward/bulk`) uçları da vardır;
sözleşme [CONTRACT.md §20–§24](../CONTRACT.md), kullanım örnekleri
[docs/AI_KULLANIM.md §8c](../docs/AI_KULLANIM.md). Bu betikler yıkıcı mesaj
silme çağırmaz.

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
P=.venv/bin/python

# Arama: global + forum konusu (+ sohbet) — msg 256 "Eileen" sonucu
$P -m clients.tgapi_client search --q "Regular Show" --limit 3
$P -m clients.tgapi_client search --q Eileen --chat -1003930719892 --topic 180 --json
$P -m clients.tgapi_client search --q "Regular Show" --chat -1003930719892 --limit 5 --offset-id 256
# Hatalar: boş q → çıkış 2; forum olmayan sohbet + topic → API 400 NOT_A_FORUM (çıkış 1)
$P -m clients.tgapi_client search --q ""
curl -s -H "X-API-Key: $TGAPI_API_KEY" "http://127.0.0.1:8099/v1/search?q=test&chat=-1004394009245&topic=5"

# Medya bilgisi: msg 256 → duration=677.0, width=1600, height=900
$P -m clients.tgapi_client messages --chat -1003930719892 --topic 180 --limit 1 --json

# Mükerrer ön kontrol (salt okunur; job oluşturmaz)
CAP="$(curl -s -H "X-API-Key: $TGAPI_API_KEY" \
  "http://127.0.0.1:8099/v1/messages?chat=-1003930719892&topic=180&limit=1" | \
  $P -c 'import json,sys; print(json.load(sys.stdin)["data"]["items"][0]["text"])')"
printf 'ornek precheck dosyasi\n' > /tmp/tgapi_precheck_ornek.bin
$P -m clients.tgapi_client precheck --path /tmp/tgapi_precheck_ornek.bin \
  --target -1003930719892 --topic 180 --caption "$CAP"
# yanlış caption → exists=false; me + olmayan caption → false; dosya /tmp'den silinir
$P -m clients.tgapi_client precheck --path /tmp/tgapi_precheck_ornek.bin --target me --caption "olmayan"
rm -f /tmp/tgapi_precheck_ornek.bin

# Webhook listesi (salt okunur; secret gizli)
$P -m clients.tgapi_client webhook list

# İletme (forward) doğrulama örnekleri — kaynak/hedef doğrulaması (gerçek iletme YOK):
$P -m clients.tgapi_client forward --help
$P -m clients.tgapi_client forward --target me --chat me            # --message-id eksik → çıkış 2
$P -m clients.tgapi_client forward --target me --drop-media-captions --chat me --message-id 480  # --hide-author eksik → çıkış 2

# Albüm (çoklu dosya) doğrulama örnekleri — istemci/şema doğrulaması (gerçek albüm YOK):
$P -m clients.tgapi_client album --help
$P -m clients.tgapi_client album --target me                          # --file eksik → çıkış 2
$P -m clients.tgapi_client album --file "/tmp/a.txt::x::y" --target me  # caption'da '::' → çıkış 2
$P -m clients.tgapi_client album --file /tmp/x.bin --target me --concurrency 99  # aralık dışı → çıkış 2
# API hatası örneği (mesaj göndermez; dosya yok → 400 FILE_NOT_FOUND):
$P -m clients.tgapi_client album --file /tmp/tgapi_olmayan_dosya.bin --target me
```

Topic (forum konusu) salt okunur okuma:

```bash
$P -m clients.tgapi_client topics --chat -1003930719892 --limit 3       # tablo
$P -m clients.tgapi_client topics --chat -1003930719892 --topic-id 180  # tek konu
$P -m clients.tgapi_client topics --chat -1003930719892 --q "Sezon 07" --json
$P -m clients.tgapi_client messages --chat -1003930719892 --topic 154 --limit 3
bash examples/curl/curl_examples.sh     # 9b) topic bölümleri + 10b/10c hata örnekleri dahil
```

Topic ID = mesajlardaki `reply_to` = `topics` listesindeki `id`. **Gruplara
test mesajı GÖNDERİLMEZ**; `topic` ile gönderim yalnızca gerçek kullanımda ve
bilinçli olarak yapılır (bkz. [../README.md](../README.md#forum-konuları-topics)).

## Webhook + SSE (uçtan uca, dry-run job ile; mesaj göndermez)

`examples/webhook/webhook_receiver.py` yerel alıcıyı başlatır; `--register` ile
`http://127.0.0.1:8765/hook` adresine `job.done` aboneliği oluşturur ve
çıkışta `PATCH {"enabled":false}` yapar (silme yok). Bir dry-run upload job'ı
`job.done` üretir → alıcı HMAC'i doğrular, Stremio tetikleme örneğini basar.

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
P=.venv/bin/python

# Terminal 1: alıcı + kayıt (ör. 60 sn dinle; Ctrl-C ile de kapanabilir)
$P examples/webhook/webhook_receiver.py --register --events job.done --timeout 60

# Terminal 2: bir dry-run job tetikle (mesaj GÖNDERİLMEZ) ve job'ı bekle
truncate -s 8M /tmp/tgapi_dry_8.bin
curl -s -X POST http://127.0.0.1:8099/v1/uploads \
  -H "X-API-Key: $TGAPI_API_KEY" -H 'Content-Type: application/json' \
  -d '{"file_path":"/tmp/tgapi_dry_8.bin","dry_run":true,"concurrency":8}' | python3 -m json.tool
# → job id; GET /v1/jobs/JOB_ID/wait?timeout_seconds=60
rm -f /tmp/tgapi_dry_8.bin

# İsteğe bağlı: test teslimatı (tek deneme; alıcı çalışıyorsa delivered:true)
$P -m clients.tgapi_client webhook test WH_ID
$P -m clients.tgapi_client webhook deliveries WH_ID --limit 5
# Kayıt/liste/patch elle:
$P -m clients.tgapi_client webhook create --hook-url http://127.0.0.1:8765/hook \
  --events job.done --secret 'en-az-8-karakter' --disabled
$P -m clients.tgapi_client webhook patch WH_ID --disabled        # silme yok; devre dışı
```

SSE (`curl -N` opt-in; dry-run job, mesaj göndermez):

```bash
$P -m clients.tgapi_client upload --path /tmp/tgapi_dry_8.bin --dry-run --json   # JOB_ID
curl -N -s -H "X-API-Key: $TGAPI_API_KEY" -H 'Accept: text/event-stream' \
  "http://127.0.0.1:8099/v1/jobs/JOB_ID/events?timeout_seconds=60"
$P -m clients.tgapi_client events JOB_ID --timeout-seconds 60   # aynı akış, CLI ile
# veya toplu: bash examples/curl/curl_examples.sh --sse
```

Webhook ayrıntıları (Stremio örneği, HMAC doğrulama kodu, hata kodları,
sınırlar): [../README.md](../README.md#olaylar-webhook--sse). SSE'de
`EventSource` başlık gönderemez; `curl -N -H`/`fetch`/`events` kullanın.

## İndirme ve gerçek gönderim (yalnızca `me` — bilinçli olarak)

> **Dikkat:** Aşağıdaki `--send` / `--send-small` adımları Kaydedilenler'e
> (`me`) gerçekten küçük bir dosya ve kısa bir mesaj gönderir; `--download` /
> `--download-small` ise `me`'deki **mevcut** küçük dosyayı `/tmp`'ye indirir
> (Telegram'dan silme yapılmaz; geçici dizin çıkışta silinir). API'de HTTP
> `DELETE` yoktur; mesaj silme yalnız bilinçli `POST /v1/messages/delete` ile
> ve geri alınamaz — bu örnekler silme çağırmaz, test mesajları
> Kaydedilenler'de kalır. Başka sohbete/kanala göndermeyin; yalnızca `test`
> hesabı kullanılır; gruplara test mesajı yok.

```bash
cd /home/claudecodexsever/Projeler/3/telegram-api
P=.venv/bin/python

# İndirme (salt okuma): me'deki mevcut küçük dosya → /tmp; çıkışta silinir
bash examples/curl/curl_examples.sh --download
$P examples/python/python_client_demo.py --download-small
$P -m clients.tgapi_client download --chat me --message-id 444 --dest-dir /tmp/tgapi_indirilenler --wait
#   not: 444 yerine `messages --chat me --limit 100` ile bulduğunuz küçük dosya mesaj ID'si
$P -m clients.tgapi_client download --message-link https://t.me/c/3930719892/256 \
  --dest-dir /tmp/tgapi_indirilenler --wait   # 130 MB grup videosu; istemezseniz çalıştırmayın

# Gerçek gönderim (yalnızca me): küçük dosya + metin mesajı
bash examples/curl/curl_examples.sh --send
$P examples/python/python_client_demo.py --send-small --skip-readonly
# Yanıt (reply) örneği — önce me'deki bir mesaj ID'sini bulun:
$P -m clients.tgapi_client messages --chat me --limit 5
$P -m clients.tgapi_client send --target me --text "TGAPI yanıt testi" --reply-to 450 --wait
$P -m clients.tgapi_client upload --path /tmp/kucuk.txt --target me --caption "yanıtlı dosya" \
  --reply-to 450 --precheck --wait

# İletme (forward) — GERÇEK gönderim: me'deki mevcut mesajı me'ye forward eder
# (içerik yeniden yüklenmez; yeni forward mesajı oluşur; bu örnek Telegram'dan silme yapmaz).
# Kaynak için `messages --chat me --limit 5` ile var olan bir mesaj ID'si seçin.
bash examples/curl/curl_examples.sh --forward
$P -m clients.tgapi_client forward --chat me --message-id 480 --target me --wait
$P -m clients.tgapi_client forward --chat me --message-id 480 --target me \
  --hide-author --drop-media-captions --wait
#   hide_author: orijinal göndereni gizler (drop_author); mesaj senin hesabından
#   forward görünür. drop_media_captions: caption'ı atar; hide_author ŞART.
#   Korunan içerik (noforwards) → job failed FORWARD_NOT_ALLOWED (retryable=false).

# Albüm (çoklu dosya) — GERÇEK gönderim (yalnızca me): video + .srt altyazı TEK job
# (yeni mesajlar oluşur; bu örnek Telegram'dan silme yapmaz; 1..10 öğe; dry-run YOK).
# Telegram farklı medya sınıflarını aynı grupta kabul etmez: video + .srt karışık
# sınıf → ayrı ardışık mesajlar (grouped=false, grouped_id=null, result.groups
# iki tek-öğeli koşu); yine tek job'dur (ikinci kuyruk beklemesi yok). Aynı sınıf
# öğeler (ör. 2 .srt veya 2 video) tek Telegram medya grubunda birleşir (grouped=true).
# /tmp altında küçük bir mp4 (ffmpeg) + .srt üretin (tabloda: curl_examples.sh --album
# bu dosyaları kendisi üretir/siler) ve tek albüm job'ında gönderin:
bash examples/curl/curl_examples.sh --album
$P -m clients.tgapi_client album --file "/tmp/bolum.mp4::🎬 Bölüm 1" --file /tmp/bolum.srt \
  --target me --wait
$P -m clients.tgapi_client album --file /tmp/a.txt --file "/tmp/b.txt::ikinci" --target me \
  --silent --wait --json
#   Video + altyazı tek job'da (ikinci job/kuyruk yok), ancak karışık medya sınıfı
#   ayrı ardışık mesajlarda gider (grouped=false, result.groups); .srt/.vtt auto'da
#   dokümandır; altyazının istemcide videoya otomatik bağlanması doğrulanmadı
#   (ürün vaadi değil); 1 öğeli albüm gruplanmaz. Tek grup isteniyorsa tüm öğeler
#   aynı sınıf olmalı (video as=document oynatımı kaybeder, önerilmez).
#   UPLOAD_FAILED (502, retryable) → retry veya yeni POST /v1/albums.
```

`--send` / `--send-small` verilmediğinde bu adımlar atlanır ve betikler
"Gerçek gönderim yapılmadı" / "atlandı" notu yazar. `download` örneği büyük
dosyayı indirirse `/tmp/tgapi_indirilenler` altındaki dosyayı işiniz bitince
yerel olarak silin (bu örnek Telegram'dan silme yapmaz).

## Sonrasında doğrulama

```bash
.venv/bin/python -m clients.tgapi_client messages --chat me --limit 5
.venv/bin/python -m clients.tgapi_client jobs --limit 5
.venv/bin/python -m clients.tgapi_client jobs --kind download --limit 5
.venv/bin/python -m clients.tgapi_client jobs --kind forward --limit 5
.venv/bin/python -m clients.tgapi_client jobs --kind album --limit 5
.venv/bin/python -m clients.tgapi_client webhook list
```

- `curl_examples.sh --send` çıktısında `message_id`, `verification.size_ok: true`
  ve `send_message` sonucu `message_id` görünmelidir.
- Doğrulama için **silme yapılmaz** (örnekler bilinçli silmez; API'de mesaj
  silme yalnız `POST /v1/messages/delete` ile ve geri alınamaz); Kaydedilenler'deki
  mesajlar kalır.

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
  forum değildir); `-1003930719892` / `-1004499591562` gibi forum gruplarını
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
- `FORWARD_NOT_ALLOWED` (job failed, retryable=false) → kaynak korumalı
  (`noforwards`); iletilemez, yeniden denemeyin (`tg_download` +
  `tg_upload_file` ile ayrı gönderin). `FORWARD_FAILED` (502, retryable=true)
  → geçici RPC/bağlantı hatası; `retry` veya yeni `POST /v1/forward`.
- `forward` istemci doğrulaması: `--target` zorunlu; `--message-link` VEYA
  `--chat`+`--message-id`; `--drop-media-captions` `--hide-author` ister;
  ihlalde çıkış 2 (HTTP isteği yapılmaz).
- `album` istemci doğrulaması: `--target` ve en az bir `--file` zorunlu;
  `--file` değeri `yol` veya `yol::caption` (caption içinde `::` yok); 1..10
  öğe; ihlalde çıkış 2 (HTTP isteği yapılmaz). API'de boş `items`/>10 → 422
  `VALIDATION_ERROR`; altyazı `.srt`/`.vtt` auto'da doküman; `dry_run` yok.
- `UPLOAD_FAILED` (albüm / 502, retryable=true) → `sendMultiMedia` RPC/bağlantı
  hatası; `retry` veya yeni `POST /v1/albums`. MCP'de `isError:false` +
  `job.status:"failed"`. Video + `.srt` → `grouped=false`, `grouped_id=null`,
  `result.groups` 2 tek-öğeli koşu (tek job; ikinci kuyruk yok); bu normaldir,
  hata değildir. Aynı sınıf öğeler (tümü video veya tümü belge) tek grupta
  birleşir (`grouped=true`). Altyazının Telegram istemcisinde videoya otomatik
  bağlanması doğrulanmadı; tek grup isteniyorsa video `as=document` gerekir
  (oynatım/attribute kaybı; önerilmez).
- Webhook `delivered:false` → alıcı çalışmıyor/2xx dönmüyor; önce
  `webhook_receiver.py --self-test`, sonra `webhook deliveries WH_ID --limit 5`.
- SSE 401 → `EventSource` değil `curl -N -H "X-API-Key: ..."` veya
  `python -m clients.tgapi_client events` kullanın.
- Ayrıntılı sorun giderme: [../README.md#sorun-giderme](../README.md#sorun-giderme)
  ve [../docs/AI_KULLANIM.md](../docs/AI_KULLANIM.md).
