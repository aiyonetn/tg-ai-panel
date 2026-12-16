# Telegram'da Bir Hesapta Maksimum Upload Hızı — Kapsamlı Araştırma ve Uygulama Planı

**Tarih:** 16 Aralık 2026
**Kapsam:** Bu sunucudaki (`/home/claudecodexsever`, Sofya/Bulgaristan) mevcut Telethon kurulumu ve DC4'teki bir kullanıcı hesabı için "maksimum upload hızına nasıl ulaşılır?" sorusunun protokol, istemci, kütüphane, ağ ve hesap güvenliği boyutlarıyla araştırması.

**Yöntem ve sınır:** Canlı Telegram yükleme testi **yapılmadı** (hesap kimlik bilgileri kullanılmadı). Aşağıdaki sayılar; (a) bu makinede yapılan RTT/uplink/CPU ölçümleri, (b) resmî Telegram dokümanları, (c) TDLib / Telegram Desktop / Telethon / Pyrogram / GramJS / tdl / gotd kaynak kodu, (d) yayınlanmış saha benchmark'ları ve (e) topluluk raporlarına dayanır. Her iddianın kanıt seviyesi ilgili ek raporda etiketlidir.

**Ek raporlar (bu klasörde):**

| Dosya | İçerik |
|---|---|
| `01-protokol-ve-tdlib.md` | MTProto upload protokolü, TDLib, resmî istemciler (Android, Desktop, iOS, WebK, WebA) |
| `02-kutuphaneler.md` | Telethon, Pyrogram/Kurigram/Pyrofork/Hydrogram, GramJS/teleproto, tdl, gotd, TDBib, Teldrive |
| `03-ag-dc-limitler.md` | DC'ler, home DC, RTT ölçümleri, proxy/VPS relay, sunucu limitleri, ToS/güvenlik |
| `04-saha-benchmark.md` | Gerçek benchmark'lar, topluluk raporları, alternatif yöntemler, ölçüm protokolü |
| `ornek_hizli_yukle.py` | Bu sunucu için hazır, paralel parça yükleyen Telethon betiği |

---

## 0. Yönetici özeti (TL;DR)

1. **Mevcut kurulumunuzda iki bağımsız tavan var:**
   - **Telethon `upload_file`/`send_file` tek dosyada tamamen seridir** (her 512/256/128 KB parça için `await`); yani hız ≈ `parça_boyutu / RTT`. 686 MiB'lık bir bölümde Telethon 256 KB parça seçer; DC4'e ~33 ms RTT ile bu tek başına **~7,8 MB/s** tavan demektir.
   - **Daha kötüsü: `cryptg` kurulu değil.** Telethon her giden MTProto mesajını AES-IGE ile şifreler. Bu makinede ölçtüğüm: `cryptg` yokken `libssl` yolu **~5,9 MB/s**, saf Python `pyaes` ise **~0,22 MB/s**. Yani şu an CPU, ağın izin verdiği hızın çok altında bir tavana takılıyor; seri döngüyle birleşince efektif hız **~3–4 MB/s** civarına düşüyor (tahmin; canlı ölçülmedi).
2. **İlk iki hamle (dakikalar içinde, riski düşük):**
   - `~/venvs/tg/bin/pip install cryptg` → AES-IGE bu makinede **~320–540 MB/s**'ye çıkar (ölçüm: 512 KB'da ~1–1,6 ms).
   - `ornek_hizli_yukle.py` ile **512 KB parçaları paralel** gönderin (tek Telethon bağlantısı üzerinde 4–8–10–16 parça uçuşta). Bu, Nekmo/telegram-upload'ın 2 GiB'lık benchmark'ında 1 parçadan 10 parçaya çıkınca **4,6 → 48,4 MiB/s** (aynı hat, 600 Mbit) sonucunu veren yaklaşımın aynısıdır.
3. **Hedef:** Bu sunucunun internet uplink'i Cloudflare'e **75–86 MB/s**; DC4'e RTT **~33 ms**. Teorik olarak 4–8 MB uçuşta veri bu RTT'de 120–240 MB/s'ye denk gelir; yani ağ/CPU artık ana darboğaz olmaktan çıkar. Pratikte 2026 üretim ölçümleri tek bağlantıda ~8,5 MiB/s, 16 bağlantıda ~12–14 MiB/s de göstermektedir (gotd PR #2008); yani **hedef "hattın tamamı" değil, önce 10–20 MB/s, sonra koşullara göre 20–50 MB/s** olarak düşünülmeli ve **ölçülmelidir**.
4. **Tek bağlantı yetmezse** (hız 8–10 MB/s'de plato yaparsa): aynı hesapta çok bağlantılı bir istemci/referans davranışı (TDLib, `teleproto`, `gotd Client.Uploader()`, `tdl --pool 16`) veya deneysel olarak 2–4 Telethon istemcisi denenebilir. Resmî istemciler 4–8 bağlantı ve 4,5–28 MiB in-flight kullanır; "bağlantı başına 1–2 MiB" güvenli başlangıçtır.
5. **Sunucu limitleri:** Non-Premium **2.097.152.000 B** (4000 × 512 KiB = 2000 MiB, "2 GB"), Premium **4.194.304.000 B** (8000 × 512 KiB = 4000 MiB, "4 GB"). 2 GiB'lık (2.147.483.648 B) dosya non-Premium'a **sığmaz**. 512 KB'tan küçük parça kullanmak aynı parça sayısıyla daha küçük dosya sınırı demektir.
6. **Premium hız etkisi:** `upload_premium_speedup_upload = 10` (indirmede de 10), `FLOOD_PREMIUM_WAIT_X` ise non-Premium hesaba **"onlarca GB" yükleme sonrası** uygulanan istek bazlı geciktirmedir. Normal kullanımda görülmez; ancak topluluk raporları 1,95 GB'lık bir dosyada bile 15 sn bekleme bildirmiştir (resmî "tens of GB" ifadesiyle çelişki). Görürseniz artık darboğaz sunucudur; paralelliği artırmak durumu kötüleştirir.
7. **DC:** Hesabınız **DC4 (Amsterdam)** üzerinde (`cli_session`, `kes_send_session`, `botfather`, `bot_read` hepsi `dc_id=4`, sunucu `149.154.167.92`). +90 numaraları DC4'e atanır; DC4 bu sunucudan en yakın DC'dir (~33 ms). Upload **her zaman home DC'ye** yapılır, dosya orada saklanır; "daha hızlı DC seçme" diye bir şey yoktur. DC5 (Singapur) hesabı buradan ~180 ms olurdu; DC1/DC3 (Miami) ~130 ms.
8. **Hesap güvenliği:** Tek bağlantılı paralel parça yaklaşımı `tmp_sessions` / `AUTH_KEY_DUPLICATED` riskini doğurmaz. Aynı oturumu kopyalayıp çok istemci açmak deneyseldir; aşırı bağlantı/parça `FLOOD_WAIT`, transport `-429` ve kopma getirebilir. Çoklu hesap/bot havuzu (Teldrive tarzı) tek dosya hızı için gereksizdir; ToS/ban riski ve veri kaybı uyarıları vardır.
9. **Alternatif "hileler":** `messages.uploadMedia` aynı dosyayı çok sohbete yeniden yüklemeden göndermeyi sağlar (hız değil, tekrar yüklemeyi önler). Harici URL (`inputMediaDocumentExternal`) Telegram'ın sunucusunun URL'den indirmesini sağlar; **bot hesaplarında daha iyi desteklenir**, kullanıcı hesabında kırılgandır ve sizin VPS'inizdeki dosya için uplink yine sizin VPS'inizden çıkar (HTTP üzerinden); dosya zaten hızlı bir CDN'deyse anlamlıdır. `getDocumentByHash` yalnızca dosya Telegram'da zaten varsa işe yarar.
10. **Somut ilk adım:** `arastirma/ornek_hizli_yukle.py` ile `--test` modunda `--concurrency 1, 4, 8, 10, 16` ölçün; `cryptg` öncesi/sonrası farkı görün; sonuçları tabloya yazın. Tipik beklenen: `cryptg` + 8–10 parça ile seri halin 5–15 katı.

---

## 1. Bu sunucu ve hesap için mevcut durum (ölçümler)

### 1.1 Ölçülen ortam (16.12.2026)

| Ölçüm | Değer | Not |
|---|---|---|
| Sunucu | Sofya, Bulgaristan (82.118.235.6, AS203380) | 4 vCPU Xeon Gold 6140, 11 GiB RAM, 5.15 çekirdek |
| İnternet uplink (Cloudflare) | **75,0 / 86,5 MB/s** (600–690 Mbit) | 25 MB POST, 2 deneme |
| İnternet downlink (Cloudflare) | 187 / 255 MB/s | 50 MB GET |
| TCP RTT → DC4 Amsterdam (`149.154.167.92`) | **32,7–32,9 ms** | hesabın gerçek oturum sunucusu |
| TCP RTT → DC4 `.91` / DC2 `.51` | 32,6–32,7 ms | aynı şehir |
| TCP RTT → DC1/DC3 Miami | 131–134 ms | |
| TCP RTT → DC5 Singapur | 179–180 ms | |
| IPv6 | DC2/DC4'e bağlanabildi (RTT v4'ten ~2–3 ms iyi) | `use_ipv6=True` test edilmeli |

> Türkiye'deki bir istemciden (check-host İstanbul düğümleri) RTT: DC2 46–52 ms, DC4 48–55 ms, DC1 139–142 ms, DC3 145–200 ms, DC5 168–180 ms. Bu sunucu Sofya'da olduğu için DC4'e İstanbul'dan ~1,5 kat daha yakın.

### 1.2 Hesap ve mevcut kod

- `~/telegram-user/cli_session.session`, `~/kes/kes_send_session.session`, `~/bot/botfather.session`, `~/telegram-user/bot_read.session` → hepsi **DC4** (`dc_id=4`, `149.154.167.92:443`). `+90` numaraları için beklenen DC de DC4'tür (Coxxs tablosu, 2022; 2025-12-29 güncellemesi) — yani **en yakın DC ile hesap DC'si çakışıyor, şanslısınız**.
- Kullanılan kütüphane: `~/venvs/tg` → **Telethon 1.46.0** (17 Kas 2026), Python 3.10.12. Kurulu ek paketler: `pyaes 1.6.1`, `pyasn1`, `rsa`; **`cryptg` yok, `tgcrypto` yok**.
- Yükleme yolları:
  - `~/telegram-user/tgsend_big.py` → `client.send_file(peer, path, ...)` (Telethon varsayılanı; seri).
  - `~/telegram-user/dexter_e05_yukle.py` → `c.send_file(ent, PATH, reply_to=TOPIC, ...)` (seri; 719.398.164 B dosya).
  - `~/telegram-user/upload_episode.py` → `c.send_file(...)` + 10 sn'de bir hız yazdırır.
  - `~/bot/bot.py` → 45 MB altı Bot API (bulut), üstü `tgsend_big.py` (A hesabı, Telethon).

### 1.3 Telethon şifreleme ölçümü (kritik)

Telethon her giden MTProto mesajını `mtprotostate.py` içinde `AES.encrypt_ige(data + padding, ...)` ile şifreler; bu çağrı **olay döngüsünde senkron** çalışır. `cryptg` yoksa sırasıyla `libssl` (ctypes) ve saf Python `pyaes`'e düşer.

| Arka uç | 512 KiB AES-IGE şifreleme | Not |
|---|---|---|
| `cryptg` (test: 0.5.2, `/tmp/tgcryptg`'ye kurulup `PYTHONPATH` ile) | **~1,0–1,6 ms → 318–485 MB/s** | Telethon `AES.encrypt_ige`; ayrıca `cryptg.encrypt_ige` 1,57 ms / decrypt 1,48 ms |
| `libssl` (mevcut venv'in kullandığı yol) | **84,8 ms → 5,9 MB/s** (decrypt 87,2 ms → 5,7 MB/s) | OpenSSL `AES_ige_encrypt` + ctypes; bu makinede ölçüm |
| saf Python `pyaes` | 2.275,8 ms (ECB 512 KB) → **0,22 MB/s** | libssl bulunamazsa düşülen yol |

**Sonuç:** Mevcut venv'de her 512 KB parça ~85 ms şifreleme + ~33 ms RTT + sunucu işlemi demek. 256 KB parçada ~42 ms + 33 ms → ~3,4 MB/s; 512 KB'ta ~85 ms + 33 ms → ~4,3 MB/s. `cryptg` ile şifreleme 1 ms'e iner ve tavan tamamen ağa/RTT'ye/paralelliğe kalır. **`pip install cryptg` bu kurulumda yapılabilecek en ucuz ve en büyük kazançtır.**
(Diğer makinelerde `libssl` yolu daha hızlı olabilir; `cryptg`'nin kazancı yön olarak güvenilirdir. `cryptg` PyPI'da 0.6.1 olarak güncel; bu venv/Python 3.10 için pip 0.5.2 wheel'ini seçti ve çalıştı.)

---

## 2. Telegram upload mimarisi ve resmî limitler

### 2.1 Parça protokolü

- Dosya 64-bit `file_id` ile parçalara bölünür. `part_size % 1024 == 0` ve `524288 % part_size == 0` olmalıdır; pratikte 1–512 KiB (2'nin kuvvetleri). **Önerilen ve en büyük: 512 KiB**; üstü `FILE_PART_TOO_BIG`.
- **>10 MiB** dosyalar `upload.saveBigFilePart(file_id, file_part, file_total_parts, bytes)` + `inputFileBig`; ≤10 MiB `upload.saveFilePart` + `inputFile` (MD5 opsiyonel). (tDesktop 30 MiB'a kadar `saveFilePart` kullanır; TDLib geçmiş importunda 10–30 MiB arasını `saveFilePart` yapar — belgelenmemiş genişletme.)
- Parçalar aynı boyutta olmalı (son parça hariç); her parça **bağımsız** bir RPC'dir, sıra numarası `file_part` ile belirtilir. Parçalar sunucuda dakikalar–saatler arası tutulur; `FILE_PART_X_MISSING` gelirse o parça yeniden gönderilir.
- **Resmî performans reçetesi** (`core.telegram.org/api/files`): "Yerel bir çağrı kuyruğu kullanın; **X parça** aynı anda kaydedilsin... Daha da hızlandırmak için **Y adet paralel çağrı kuyruğu**, **ayrı TCP bağlantıları** ile kullanılabilir." X ve Y sayısal olarak verilmez; ayarlanabilir denir. `invokeAfterMsgs` kullanılmamalıdır (parçaları sıraya sokar).
- `messages.uploadMedia` ile bir kez yüklenen dosya, `inputMediaDocument`/`inputMediaPhoto` olarak **başka sohbetlere yeniden yüklenmeden** gönderilebilir. Aynı dosyayı birden çok kanala atacaksanız toplam süreyi belirgin kısaltır.

### 2.2 Dosya boyutu limiti: "2 GB / 4 GB" aslında 2000/4000 MiB

| Limit | Hesap | Bayt | Eşdeğer |
|---|---|---|---|
| Non-Premium | `upload_max_fileparts_default = 4000` parça × 512 KiB | **2.097.152.000** | 2000 MiB ≈ 1,95 GiB ≈ 2,10 GB |
| Premium | `upload_max_fileparts_premium = 8000` parça × 512 KiB | **4.194.304.000** | 4000 MiB ≈ 3,91 GiB ≈ 4,19 GB |

Kaynak: `core.telegram.org/api/config` varsayılanları (4000/8000; örnek appConfig'te de bu değerler); TDLib `PartsManager.h` `MAX_FILE_SIZE = 512 KiB × 8000`; Android `DEFAULT_MAX_FILE_SIZE = 1024*1024*2000`. **Sınır bayt değil parça sayısıdır:** 256 KiB parçayla non-Premium sınırı 1000 MiB'a düşer. 2 GB'lık ondalık dosya (2.000.000.000 B) sığar; 2 GiB'lık (2.147.483.648 B) sığmaz. 2 GB üstü dosyada 512 KiB parça zorunludur.

### 2.3 Premium hızı ve `FLOOD_PREMIUM_WAIT_X`

- `upload_premium_speedup_upload = 10`, `upload_premium_speedup_download = 10`, `upload_premium_speedup_notify_period = 3600` (sn) — `/api/config` varsayılanları.
- `FLOOD_PREMIUM_WAIT_X` (420): "upload hızı sınırlandı çünkü hesapta Premium yok; sorgu X saniye sonra otomatik tekrarlanmalı." İstemci Premium modalını gösterir. Doküman: **"This error can only be received when the user has uploaded tens of gigabytes or more."** Yani normal (birkaç GB) kullanımda görülmez; onlarca GB yükledikten sonra non-Premium hesap yavaşlatılır. Premium bu limiti kaldırır; `upload_premium_speedup_upload=10` modalda gösterilen çarpandır (ölçülmüş garanti değil).
- **Önemli nüans:** Telegram Premium SSS'si "Faster Download Speed" der; `faster_download` API maddesi "Premium kullanıcıların indirme hızı limiti yoktur" der. Upload tarafında Premium'un asıl farkı **4 GB dosya** + `FLOOD_PREMIUM_WAIT` limitinin kalkmasıdır. "Premium her zaman 10× upload hızı verir" abartılıdır.
- Topluluk: `caamer20/Telegram-Drive#154` (Tem 2026) 1,95 GB'lık dosyada 15 sn `FLOOD_PREMIUM_WAIT` bildirmiş; `yume-script/bookoasis_assistant#26` bir hesapta 9,5 → 0,8 MB/s düşüş. Resmî "onlarca GB" ifadesiyle çelişen bu raporlar, eşiğin hesabın geçmişine göre değişebileceğini gösterir. **Bu hatayı görürseniz darboğaz sunucudur; paralelliği azaltıp beklemekten başka çare yoktur (Premium hariç).**

### 2.4 Upload nereye gider? DC modeli

- `saveFilePart` ile kaydedilen dosya **yalnızca sorgunun çalıştığı DC'den** doğrudan indirilebilir; bu yüzden her dosyanın `dc_id`'si vardır. Yanlış DC'den indirme `FILE_MIGRATE_X` verir.
- Tüm resmî istemciler upload'ı **home/ana DC'ye** yapar: tDesktop `uploadDcId(index)` ("uploading always to the main dc"), TDLib `DcId::main()`, Android `DEFAULT_DATACENTER_ID`, iOS `.main(datacenterId)`, WebK `baseDcId`, WebA `session.dcId`.
- **Upload DC'si seçilemez;** dosya DC'ler arasında bölünemez. Paralellik aynı DC'ye çok oturum/çok parçadır. Çoklu hesap farklı DC'lere dağılabilir.
- Home DC ataması: kayıtlı numara için `PHONE_MIGRATE_X` (numara ülkesi), yeni/kayıtsız numara için `NETWORK_MIGRATE_X` (IP'ye göre en yakın DC); sunucu uzun süreli farklı konumda `USER_MIGRATE_X` ile taşıyabilir. Numara değiştirmek DC'yi değiştirmez. **+90 → DC4 (Amsterdam)** (Coxxs tablosu; sizin hesabınız da DC4).
- "Media DC" / `media_only` uçlar ağırlıklı **indirme** tarafında devreye girer; upload oturumları ana DC'de ayrı "upload/media" oturumlarıdır. (Dokümanın "media DC" ifadesiyle istemci kodunun tam karşılığı açık değil; ayrıntı `01` §1.7 ve §3.4.)

### 2.5 Oturum sınırı: `tmp_sessions` ve `AUTH_KEY_DUPLICATED`

`core.telegram.org/api/datacenter#parallel-sessions`:
- Ana (RPC) oturum sayısı sunucunun `tmp_sessions` değeriyle sınırlıdır; aşarsanız **`AUTH_KEY_DUPLICATED`** tüm oturumları öldürür ve auth key geçersiz olur (yeniden giriş gerekir).
- **Dosya transfer oturumları** (media DC'lerdeki `upload.getFile`/`upload.saveFilePart` oturumları) `tmp_sessions`'tan bağımsız olarak paralel açılabilir; aynı `auth_key_id` üzerinde yeni `session_id`'lerdir, yeniden yetkilendirme gerektirmez, update taşımaz.
- TDLib ana oturum için `session_count = tmp_sessions` kullanır; upload oturumlarını ayrı açar (4/8). tDesktop da upload için shifted "dcIndex" oturumları açar.
- **Telethon'un tek `TelegramClient`'ı bir ana oturumdur** (`_sender`); upload için ayrı "file session" mekanizması yoktur. Bu yüzden önerimiz: **tek istemci + aynı bağlantı üzerinde paralel parça** (pipeline). Aynı oturumu kopyalayıp N istemci açmak `tmp_sessions`'ı aşma ve "wrong session ID" riski taşır (deneysel; `02` §2.4).

---

## 3. Resmî istemciler ne yapıyor? (referans davranış)

Kaynak: `01-protokol-ve-tdlib.md` §3–5 (kaynak kod satırlarıyla).

| İstemci | Upload bağlantısı | Eşzamanlı parça (512 KiB) | Toplam in-flight | Parça boyutu | Big eşiği |
|---|---|---|---|---|---|
| **TDLib** | 4 (DC2/4, non-Premium, `tmp_sessions≤1`) / 8 | 8 | **4 MiB** | 64→512 KiB (boyuta göre) | 10 MiB |
| **Android** | 4 / 8 (Premium) | 16 | **8 MiB** | 128 KB (small) / 512 KB (big) | 10 MiB |
| **tDesktop** | 1→8 (adaptif) | 2–16 | **8 MiB** (8 × 1 MiB) | 32/64/128/256/512 KiB | 30 MiB |
| **iOS** | ~3 parça; hedef başına ≤4 worker | 3 (tek dosya) | ~1,5 MiB | 512 KiB (big) | 10 MiB |
| **WebK (tweb)** | 3 / 6 (Premium) | 9 / 56 | 4,5 / 28 MiB | 64→512 KiB | 10 MiB |
| **WebA** | 3 / 6 (Premium) | 24 / 48 | 12 / 24 MiB | 128/256/512 KB | 10 MiB |

**Çıkarımlar:**
- Hiçbir istemcide "Mbps ayarı" yoktur; hız = parça boyutu × eşzamanlı parça × bağlantı + ağ + sunucu flood'u.
- 512 KiB parça evrensel üst sınır; tüm istemciler 4–8 MiB civarı in-flight ile çalışır (WebK/WebA Premium'da 24–28 MiB'a çıkar).
- TDLib 4 MiB toplam bütçe ve DC2/4'te non-Premium 4 bağlantı ile "muhafazakâr" kalır; Android 8 MiB/16 parça, WebA 12 MiB/24 parça daha agresiftir.
- TDLib'de `uploadFile` adlı genel bir API metodu yoktur; `sendMessage`/`sendMedia` içinde `InputFile` verilince arka planda yükler (`preliminaryUploadFile` ön yükleme içindir).
- tDesktop adaptif ölçekler: istekler <1 sn dönerse yeni bağlantı ekler, ≥8 sn sürerse azaltır.
- iOS'un tek dosyada 3 paralel parçası, yüksek RTT'de RTT'ye en duyarlı resmî istemcidir.

---

## 4. Kütüphaneler ve araçlar: kim gerçekten paralel?

Ayrıntı ve kod örnekleri: `02-kutuphaneler.md`.

| Araç | Tek dosya varsayılanı | Önemli ayrıntı | Hız potansiyeli |
|---|---|---|---|
| **Telethon** | **Seri** (X=1), 1 TCP conn | `part_size` 128/256/512 KB; `send_file` `part_size_kb` kabul etmez; `cryptg` yoksa CPU tavanı; tek istemcide raw paralel parça mümkün | Varsayılan düşük; `cryptg` + paralel parça ile **yüksek** |
| **Pyrogram** (arşiv) | 4 worker (>10 MB), 1 media conn | Ayrı media bağlantısı (`PROD_MEDIA` IP'leri); `max_concurrent_transmissions=1` dosya semaphore'u; `tgcrypto` gerekir | Orta–yüksek |
| **Kurigram** (aktif) | 4 worker, paylaşılan media conn | Aynı DC'deki tüm dosyalar tek media bağlantısını paylaşır | Orta |
| **Pyrofork** (arşiv) | 4 worker × 3 media session = ~12 parça | `tgcrypto` gerekir | Orta–yüksek |
| **Hydrogram** (aktif) | **Seri** (worker yok), dosya başına conn | Çok dosyada `max_concurrent_transmissions` ile paralel | Tek dosyada düşük |
| **GramJS** (arşiv) | `workers` (varsayılan 1), 1 exported conn | `workers` ≤16 önerilir (kod yorumu) | Orta–yüksek |
| **teleproto** (Node, aktif) | **TDLib benzeri: 8/4 oturum, 4 MiB** | `downloadPool.upload.sessions` ≤16, `inFlight`, `partSize` ayarlanabilir | Yüksek |
| **tdl** (Go, gotd) | `--threads 4`, `--limit 2`, `--pool 8` | Regular DC adresleri; toplam uçuşta ≈ `min(threads×limit, pool)`; `--chat`, `--topic`, `--caption`, `--group` var | Yüksek (`-t 4 -l 4 --pool 16`) |
| **gotd `Client.Uploader()`** | **8 conn × 1 parça**, media-only | `UploadPoolSize` 16; yorumdaki ölçüm: regular ~42 MiB/s, media-only 8 conn ~51, 16 conn ~55 MiB/s (doğrulanmadı) | En yüksek (Go) |
| **TDLib** | 4/8 conn, 4 MiB | Genel `uploadFile` yok; TDLib'i gömen uygulama/binding gerekir | Yüksek (referans) |
| **Teldrive** | Bot başına 8 conn; çok bot havuzu | PostgreSQL + bot kurulumu; yüksek hacim/arşiv için; riskli | Ölçek |
| **telegram-upload** (Nekmo) | **4 paralel chunk** (`PARALLEL_UPLOAD_BLOCKS`) | Telethon tabanlı; `cryptg` zorunlu; benchmark: 1→10 chunk 4,6→48,4 MiB/s | Orta–yüksek |

**Telethon hakkında kritik üç ayrıntı:**
1. `upload_file` içindeki döngü seridir; `asyncio.gather` yoktur. Ama `client(request)` eşzamanlı çağrılara uygundur: aynı bağlantıda birden çok `SaveBigFilePartRequest` uçuşta tutulabilir. Nekmo/telegram-upload bunu yapıyor (`PARALLEL_UPLOAD_BLOCKS`, varsayılan 4).
2. `send_file`'a `part_size_kb` vermek işe yaramaz; 512 KB için ya `upload_file(..., part_size_kb=512)` + dönen `InputFileBig`'i `send_file`'a vermek ya da doğrudan raw `SaveBigFilePartRequest` kullanmak gerekir (bizim betik ikincisini yapar).
3. `cryptg` yoksa `libssl`/`pyaes` yolu; bu makinede 5,9 MB/s / 0,22 MB/s. Pyrogram tarafında karşılığı `tgcrypto`/`kuricrypt`'tir.

---

## 5. Darboğaz analizi: neden yavaş, ne kadar hızlanır?

### 5.1 Temel model

Tek bağlantıda uçuşta `B` bayt ve RTT `R` varsa üst sınır ≈ `B / R`. `Y` bağlantı ve bağlantı başına `b` bayt ile ≈ `Y·b / R` (gotd PR #2008'in "hız ≈ in-flight bayt / RTT" modeli).

| Senaryo (DC4'e 33 ms RTT) | Uçuşta | Teorik tavan | Bu sunucuda pratik beklenti |
|---|---|---|---|
| Telethon seri, 256 KB parça | 0,25 MB | ~7,8 MB/s | Şu an `libssl` ile **~3–4 MB/s** (şifreleme + RTT) |
| Telethon seri, 512 KB parça | 0,5 MB | ~15,5 MB/s | `cryptg` ile ~15 MB/s'ye kadar; `send_file` bunu seçmez |
| Telethon 4 parça (2 MB) | 2 MB | ~60 MB/s | 15–40 MB/s? (ölçün) |
| Telethon 8 parça (4 MB) | 4 MB | ~120 MB/s | 20–50 MB/s? (ölçün; tek conn tavanı olabilir) |
| Telethon 10 parça (5 MB) | 5 MB | ~150 MB/s | Nekmo 2 GiB benchmark'ı: **48,4 MiB/s** (600 Mbit hat) |
| TDLib 8 parça / 4–8 conn | 4 MB | ~120 MB/s | gotd 2026 üretim: 12–14 MiB/s (16 conn); ortam değişken |
| Host uplink tavanı | — | — | **~75–86 MB/s** (Cloudflare ölçümü) |

**Uyarı:** Tablodaki "teorik" değerler hat sınırsız varsayımıyla; gerçekte TCP cwnd, kayıp, sunucu işlem süresi, transport flood (`-429`), hesap bazlı throttle ve sunucu yükü devreye girer. 2026'daki iki gerçek ölçüm birbirinden farklıdır: Nekmo (2023, 600 Mbit, 10 paralel parça, tek bağlantı) **48,4 MiB/s**; gotd PR #2008 (Aralık 2026, Avrupa sunucusu, tamamlanmayan `saveBigFilePart`) tek bağlantıda 4–16 parça **~8,5 MiB/s**, 16 parça/16 bağlantı **12–14 MiB/s**, flood yok. Yani aynı hesap/hat için beklenti **10–50 MB/s aralığı**; canlı ölçüm şart.

### 5.2 Tek bağlantıda kaç parça güvenli?

- gotd kaynak yorumu: "1 MiB, Telegram Desktop'un tek bağlantıdaki limiti; hız ≈ uçuştaki bayt / RTT. Tek bağlantıda daha fazlası transport hatası **-429** riski taşır (bağlantıyı kapatır); daha fazlası için birkaç bağlantı kullanın."
- Nekmo/telegram-upload 10 paralel parçayı (5 MiB) tek bağlantıda sorunsuz ölçmüş ve en yüksek hızı orada almıştır; default'u 4'tür. tweb 9 parça/3 bağlantı, WebA 8 parça/bağlantı (4 MiB) kullanır.
- **Bu yüzden:** 4–8 parça (2–4 MiB) güvenli başlangıç; hata yoksa 10–16 deneyin. Transport `-429`, kopma, `FLOOD_WAIT` artarsa düşürün. Tek bağlantıda 8–10 parça ile plato yaparsanız çok bağlantılı bir istemciye geçin.

### 5.3 "Hız neden 10 Mbps'de takılıyor?" — olası nedenler

`04` §2.5'teki sıralama: (1) birim karışıklığı (10 MB/s = 80 Mbps); (2) tek TCP + düşük in-flight/RTT (128 KiB, 100 ms → ~1,3 MiB/s); (3) istemci/kütüphane varsayılanı; (4) hesap/sunucu throttle'ı (`FLOOD_PREMIUM_WAIT`, "tens of GB" sonrası; 75 MB'da duraklama iddiası doğrulanamadı); (5) ISP/rota/DC (Singapur Singtel vakası; proxy değiştirince 222→590 KB/s sıçrama, tdesktop #5325, 2018'den beri açık); (6) sunucu yükü/geçici arıza; (7) istemci hatası/tıkanma; (8) test DC; (9) proxy/MTProxy zinciri.

Sizin durumunuz için ilk sıradaki şüpheliler: **`cryptg` eksikliği + seri upload + 256 KB parça**. Bunlar ölçümle ayrıştırılabilir.

---

## 6. Uygulama planı: adım adım maksimum hıza

### Adım 0 — Önce ölçün (mevcut hal)

`ornek_hizli_yukle.py`'yi `--test` ile çalıştırmak yalnızca parçaları yükler, mesaj göndermez:

```bash
# (a) cryptg OLMADAN mevcut halin tavanı: seri 1 parça
~/venvs/tg/bin/python arastirma/ornek_hizli_yukle.py /yol/bolum.mkv --test --concurrency 1

# (b) cryptg sonrası aynı test
~/venvs/tg/bin/pip install cryptg
~/venvs/tg/bin/python -c "from telethon.crypto import aes; print('cryptg:', bool(aes.cryptg))"
~/venvs/tg/bin/python arastirma/ornek_hizli_yukle.py /yol/bolum.mkv --test --concurrency 1
```

Notlar:
- `--test` için hedef gerekmez; oturum yetkili olmalıdır. Varsayılan oturum `~/kes/kes_send_session`; mevcut `tgsend_big.py` ile aynı kopya. Aynı `.session` dosyasını aynı anda iki süreç kullanmamalıdır (SQLite kilidi); gerekirse `cp ~/telegram-user/cli_session.session ~/kes/hizli_send_session.session` yapıp `--session ~/kes/hizli_send_session` verin.
- Test dosyası olarak 100–700 MB'lık gerçek bir bölüm kullanın (küçük dosyada startup/sunucu gecikmesi baskın olur). Aynı dosyayı tekrar tekrar yüklemek yeni `file_id` üretir; dedupe yoktur.
- `--test` parçaları sunucuda geçici dosya olarak bırakır; dakikalar–saatler içinde silinir, mesaj oluşmaz.

### Adım 1 — `cryptg`'yi kurun (bir kez)

```bash
~/venvs/tg/bin/pip install cryptg
~/venvs/tg/bin/python -c "from telethon.crypto import aes; print(bool(aes.cryptg), bool(aes.libssl.encrypt_ige))"
```

Beklenen: `True True` (cryptg öncelikli kullanılır). Bu makinede ölçüm: şifreleme 5,9 → ~318–485 MB/s. Tek başına seri upload'ı 256 KB parçada ~3–4 MB/s'den ~7,8 MB/s'ye (RTT tavanı) çıkarabilir; asıl sıçrama Adım 2'de.

### Adım 2 — Paralel parça + 512 KB (tek bağlantı, güvenli)

```bash
# 4-8-10-16 taraması; her koşuyu en az 2 kez tekrarlayın
for c in 1 4 8 10 16; do
  echo "=== concurrency=$c ==="
  ~/venvs/tg/bin/python arastirma/ornek_hizli_yukle.py /yol/bolum.mkv --test --concurrency $c
done
```

- `ornek_hizli_yukle.py`: 512 KB parçalar, tek Telethon bağlantısı, `asyncio.Semaphore(concurrency)` ile aynı anda N `saveBigFilePart`; `InputFileBig` döndürür; `cryptg` yoksa uyarır; `FLOOD_WAIT`/`FLOOD_PREMIUM_WAIT`/bağlantı hatalarında bekleyip tekrar dener; dosya >10 MiB ise `saveBigFilePart`, altındaysa `saveFilePart`+MD5; **Premium durumunu `get_me()` ile okuyup 4000/8000 parça sınırını uygular.**
- **Tek bağlantıda 4–8 parça (2–4 MiB) ile başlayın.** `-429`, `FLOOD_WAIT`, kopma veya "wrong session ID" görürseniz `--concurrency`'yi düşürün. Sorunsuz ve hız artıyorsa 10/12/16 deneyin.
- Neden 512 KB: 256 KB parçada aynı uçuşta bayt için 2× daha fazla RPC; 512 KB hem resmî öneri hem en yüksek dosya sınırı için gerekli. Telethon'un `send_file`'ı 686 MiB dosyada 256 KB seçerdi; bizim betik 512 KB kullanır.
- `DECON` ölçümünde `-test` ile `gönderim` ayrı; gerçek gönderimde `send_file` ek RTT (mesaj) getirir, ihmal edilebilir.

### Adım 3 — Tek bağlantı yetmezse: çok bağlantı / TDLib benzeri yol

Tek bağlantıda 8–10 parçayla hız ~8–10 MB/s'de plato yapıyorsa (gotd 2026 gözlemi) veya transport `-429` yiyorsanız, seçenekler:

1. **`teleproto` (Node) / `gotd Client.Uploader()` (Go) / `tdl` (Go CLI):** TDLib'in 8/4 oturum mimarisini veya 8–16 bağlantılık havuzu kullanır; tek dosya için en yüksek ham paralellik. `tdl up` `--chat`, `--topic`, `--caption`, `--group` destekler; video attribute/thumb kontrolü sınırlı olabilir (kendi kodunuzla `sendMedia` daha esnek). Go aracı için `02` §5.2'de kod var.
2. **Telethon çok istemci (deneysel):** Aynı oturumdan 2–4 `TelegramClient` (her biri ayrı TCP bağlantısı), bağlantı başına 2–4 parça. `02` §2.4'te `conns` parametreli örnek var. Risk: `tmp_sessions`/`AUTH_KEY_DUPLICATED`, "wrong session ID" uyarısı; canlı test edilmedi; **önce tek bağlantıyı deneyin**. Alternatif: farklı dosyalar için ayrı istemci/süreç (her biri kendi oturumu; aynı hesapta rate limit paylaşılır).
3. **TDLib tabanlı bir istemci:** `tdl` TDLib değildir (gotd); TDLib'i gömen bağlama/uygulama gerekir. TDLib'in tavanı 4 MiB/8 parça ve DC4'te non-Premium 4 oturumdur; ham hızda Telethon 10 parça ile yarışır ama daha "resmî" davranır.
4. **Pyrogram/Kurigram/Pyrofork:** Ayrı media bağlantısı kullanır (Telethon'un ana bağlantısından farklı); `tgcrypto`/`kuricrypt` şart. Pyrofork 3 media session × 4 worker = 12 parça; Kurigram 4 worker/tek media conn. Mevcut Telethon kodunuzu yeniden yazmak gerekir; önce Adım 2'yi deneyin.

### Adım 4 — Ağ ve sistem ayarları

- **DC4 zaten en yakın** (33 ms). DC değiştirme yoktur; dosya home DC'de saklanır. VPS'i DC'ye taşımak (Amsterdam'da 2–3 ms) ancak istemci tarafı/ISP yolu darboğazsa anlamlıdır; sizin sunucu zaten Sofya'da ve 33 ms.
- **IPv6:** DC2/DC4'e IPv6 bağlantısı buradan çalışıyor ve RTT 2–3 ms daha iyi. Telethon'da `use_ipv6=True` ile ölçün; `ornek_hizli_yukle.py`'ye eklemek için `TelegramClient(..., use_ipv6=True)` yeterli. (IPv6 yoksa/DPI farklıysa v4'te kalın.)
- **Proxy kullanmayın** (doğrudan bağlantı en düşük ek yük). ISP DPI/throttle varsa MTProxy/SOCKS5 veya Amsterdam VPS relay düşünülebilir; ama önce doğrudan ölçün.
- **TCP/CPU:** `sysctl` BBR+fq, yeterli `tcp_wmem/tcp_rmem`; `ss -tin` ile `cwnd`, `retrans`, `rtt` izleyin. 4 vCPU'da `cryptg` tek çekirdekte ~500 MB/s şifreler; yükleme sırasında ffmpeg transcode/başka ağ işi yapmayın. Disk okuma 512 KB `pread` ile paralel; yavaş diskte `iostat`/`dd` kontrolü.
- **Ölçüm araçları:** `ifstat`/`nload`/`sar -n DEV 1`, `ss -tin`, `tc -s qdisc`, `pidstat -u -d 1`, `iostat -x 1`, `tcpdump` (şifreli; paket boyutu/zamanlama). `--test` çıktısındaki ortalama MB/s'yi duvar saatiyle doğrulayın.

### Adım 5 — Limitler ve doğrulama

- **2 GB sınırı:** Non-Premium'da 512 KB parçayla 4000 parça = 2.097.152.000 B. 2 GiB (2.147.483.648 B) bölüm **sığmaz**; 700 MB–1,9 GB bölümler sorunsuz. 2 GB üstü tek dosya için Premium (4.194.304.000 B) gerekir veya dosyayı bölün (kalite/kullanım kaybı; hız kazancı yok).
- **`FLOOD_PREMIUM_WAIT`:** Loglarda görürseniz hız sınırı sunucudan geliyor; aynı parçayı X sn sonra tekrar gönderin (betik yapıyor), paralelliği düşürün; uzun vadede Premium veya daha düşük hacim. Her `sendBigFilePart` için 10 GB'lık günlük kota gibi resmî bir sayı yok; "tens of GB" ifadesi var.
- **Büyük kanallarda video işleme:** Video büyük bir kanala gönderilirse `alt_documents` dönüşümü nedeniyle mesaj hemen yayınlanmaz; `updateNewScheduledMessage`/`video_processing_pending` gelir. Upload hızıyla karıştırmayın; `--test` ile upload'ı ayrı ölçün.
- **Doğrulama:** Gönderim sonrası `msg.id`, dosya boyutu, `reply_to`/topic ve `document.size` kontrolü (mevcut `dexter_e05_yukle.py`'deki `DOGRULAMA` mantığı). Hız ölçümünü mesaj gönderim süresinden ayrı raporlayın.

### Adım 6 — Çok dosya / çok hesap (gerekiyorsa)

- **Tek dosya için gerekmez.** Aynı anda birden çok dosya yükleyecekseniz: tek istemcide `asyncio.gather` ile paralel `send_media`, veya her dosya için ayrı oturum/süreç (aynı hesapta sunucu bütçesi paylaşılır). Albüm 10 öğe sınırı; albüm tek başına hız garantisi değildir.
- **Çoklu hesap/bot havuzu (Teldrive tarzı):** Yaygın, ölçeklenebilir ama tek dosya hızı için gereksiz. ToS'ta açık "çoklu hesap yasak" maddesi yok; yasak spam/scam/illegal davranış. Topluluk deneyimi: bot başına kendi rate limiti; günde 50–100 GB üstünde/ani sıçramalarda bot banı raporları; README "hesaplar ve dosyalar kullanılamaz hale gelebilir" uyarısı. Muhafazakâr aralık: 3–6 bot, 50–100 GB/gün, yedek; kesin garanti yok.
- "Hesap ısıtma" folkloru: resmî protokol/eşik yok; numara itibarı, hesap yaşı, spam raporu almamak ve tutarlı kullanım anlamlıdır; "ısıtılmış" hesap flood/`PEER_FLOOD`'dan muaf değildir.

---

## 7. Alternatif yöntemlerin gerçeklik testi

| Yöntem | Hız kazancı | Hüküm |
|---|---|---|
| Paralel parça (tek conn) | **Çok yüksek** (4,6→48,4 MiB/s) | En güvenilir, en düşük riskli kaldıraç; resmî doküman da öneriyor |
| Çoklu TCP bağlantısı | Yüksek (3→12–14 MiB/s) | Aynı hesapta ek kazanç; tavan hesap/sunucu; flood riski |
| Aynı anda çok dosya | Karışık | Tek kuyruk darboğazı varsa artar; albümde düşüş raporları var |
| Dosyayı bölüp ayrı mesajlar | **Yok** | Yalnızca 2/4 GB sınırı aşmak için; hız kazancı yok |
| `uploadMedia` + çok sohbete gönderim | Hız değil, tekrar yüklemeyi önler | Aynı dosya çok kanala gidecekse toplam süreyi kısaltır |
| Forwarding | Yükleme yok | Hızlı ama `noforwards` kısıtı; sunucu tarafı limitler |
| `getDocumentByHash` | Yalnızca dosya zaten Telegram'daysa | Dedupe optimizasyonu; genel çözüm değil |
| Harici URL (`inputMediaDocumentExternal`) | Kullanıcı bandı kullanılmaz (URL başka sunucudaysa) | Bot hesaplarında daha iyi destek; kullanıcı hesabında kırılgan; kendi VPS'inizdeki dosya için uplink yine VPS'ten; 2–4 GB güvenilir değil |
| Local Bot API (`--local`) | 2000 MB'a kadar upload | Bot hesabıyla; sınır avantajı, hız sihri değil |
| Teldrive tarzı çok hesap | Ölçek | Yüksek hacim/arşiv; Riskli, bakım yükü yüksek |

Not: `inputMediaDocumentExternal`/`inputMediaPhotoExternal` `messages.sendMedia`'nın `InputMedia` türleridir; Telegram docs "Telegram sunucuları tarafından indirilecek" der. Ancak WTelegramClient (deneyimli topluluk kütüphanesi) bunların **bot hesaplarında yerel**, **kullanıcı hesaplarında** kütüphanenin URL'yi indirip kendisinin yüklediğini söyler; Telethon'da `send_file(url)` doğrudan `InputMediaDocumentExternal` üretir. RSS-to-Telegram-Bot (Telethon) 20 MiB üstü medyada kullanır; exteraGram fork'unda kod var. Yani **çalışabilir ama garantili değil**; kritik iş için küçük testle doğrulayın. Ayrıca Telegram'ın URL'den indirme hızı sizin VPS'inizin HTTP uplink'inizle sınırlıdır; dosya zaten hızlı bir CDN'deyse avantajlıdır.

---

## 8. Riskler, ToS ve hesap güvenliği

- **Tek bağlantılı paralel parça:** `tmp_sessions`/`AUTH_KEY_DUPLICATED` riski yok; "wrong session ID" yok. Aşırı paralellik `-429`/kopma/flood getirebilir; geri çekilme gerekir.
- **Aynı oturumu kopyalayıp çok istemci:** Telethon FAQ "multiple connections ... seems to confuse Telegram" uyarır; `tmp_sessions` aşımı tüm oturumları öldürür. Deneysel; tercih etmeyin.
- **Aynı hesapta çok oturum:** Rate limit/bütçe hesap başına paylaşılır; çok oturum bütçeyi çoğaltmaz (Teldrive dokümanı).
- **Çoklu hesap/bot:** ToS'ta açık yasak yok; spam/scam/illegal yasak. `PEER_FLOOD` (spam raporu) eylem engeli; `PHONE_NUMBER_FLOOD`; spam raporları geçici kısıtlama (ilk sefer birkaç gün, tekrar uzun/kalıcı). Botlarla yüksek hacimli depolama gri alan; veri kaybı/ban raporları var.
- **`allow_paid_floodskip`:** Yalnızca bot yayıncılığı (1000 mesaj/sn'ye kadar, mesaj başına 0,1 Stars); upload hızıyla ilgisi yok.
- **Premium:** 4 GB, upload throttle'ının kalkması, download limiti yok, iki kat limitler; DC/ToS/anti-spam/bot limitlerini değiştirmez.
- **Güvenlik:** Oturum dosyaları (`*.session`) ve `.env` sırlarını paylaşmayın; `cryptg` gibi paketleri resmî PyPI'dan kurun. Bu araştırmada hesap kimlik bilgileri kullanılmadı; yalnızca oturum dosyalarından `dc_id`/sunucu adresi okundu.

---

## 9. Açık noktalar / doğrulanamayanlar

1. **Canlı Telegram upload ölçümü yok:** Bu sunucudan gerçek hesapla 1/4/8/10/16 parça hızları ölçülmedi; Adım 2'deki tarama bunu kapatır.
2. **`FLOOD_PREMIUM_WAIT` eşiği:** "tens of GB" dışında sayı yok; topluluk 1,95 GB'da 15 sn bildiriyor. Hesabınızın bu limite ne kadar yakın olduğu `--test` sırasında görülebilir (loglara bakın).
3. **Server-side per-connection tavan:** gotd 2026'da tek bağlantıda ~8,5 MiB/s, Nekmo 2023'te 10 parçada 48,4 MiB/s; farkın nedeni (sunucu yükü, hesap, bölge, tarih) bilinmiyor. Aynı sunucuda iki test (tek bağlantı 10 parça vs 4 bağlantı×4 parça) karşılaştırılmalı.
4. **`upload_max_fileparts_*` canlı değerleri:** 4000/8000, `/api/config` varsayılanları; sunucunun `help.getAppConfig` ile gönderdiği canlı değerler farklı olabilir. Betik Premium durumunu `get_me()` ile okur; parça sayısı sunucu tarafından `FILE_PARTS_INVALID` ile de reddedilebilir.
5. **"Media DC" ↔ upload oturumları:** Doküman dosya transfer oturumlarını media DC'lere koyar; resmî istemciler upload'ı ana DC'ye ayrı oturumlarla yapar; tam karşılığı net değil. Bizim için pratik sonuç değişmiyor: home DC + ayrı/paralel parçalar.
6. **Harici URL:** Kullanıcı hesabında güvenilirliği ve boyut sınırı belgelenmemiş; bot hesaplarında yerel. Kendi VPS'inizden URL ile göndermek uplink'i HTTP'ye taşır; kazanç garanti değil.
7. **Telethon çok istemci:** Aynı oturumla 2–4 bağlantı canlı test edilmedi; `tmp_sessions` değeri bilinmiyor. Tek bağlantı yetersiz kalırsa `teleproto`/gotd/tdl daha güvenli çok bağlantı yoludur.
8. **+90 → DC4 tablosu:** Coxxs 2022/2025 güncellemesi; sizin hesabınız DC4 ve buradan en yakın DC de DC4; atama değişse bile mevcut hesabınız DC4'te kaldıkça durum aynı.
9. **"75 MB'da duraklama" (Eylül 2025 Reddit):** Doğrulanamadı; resmî mekanizma yok; 1 GiB'lık `--test` ile 5–10 sn'lik pencerelerde izlenebilir.

---

## 10. Kaynaklar (seçilmiş)

**Resmî Telegram:**
- Upload protokolü: <https://core.telegram.org/api/files>
- Config varsayılanları (4000/8000, 10, 3600): <https://core.telegram.org/api/config>
- Hatalar (FLOOD_PREMIUM_WAIT_X): <https://core.telegram.org/api/errors>
- Premium: <https://core.telegram.org/api/premium> · SSS: <https://telegram.org/faq_premium>
- DC'ler/paralel oturumlar: <https://core.telegram.org/api/datacenter>
- Bot API (50 MB / URL 5–20 MB): <https://core.telegram.org/bots/api>
- Local Bot API (2000 MB): <https://github.com/tdlib/telegram-bot-api>

**Kaynak kodu (16.12.2026 master):**
- TDLib: `FileUploadManager.cpp` (4 MiB), `NetQueryDispatcher.cpp` (4/8 oturum), `PartsManager.h/.cpp` (4000/8000, 512 KiB): <https://github.com/tdlib/td>
- tDesktop: `storage/file_upload.cpp` (8 oturum × 1 MiB, part boyutları), `mtproto/facade.h` (uploadDcId): <https://github.com/telegramdesktop/tdesktop>
- Android: `FileUploadOperation.java` (16 parça, 8 MiB), `FileLoader.java` (2.097/4.194 GB): <https://github.com/DrKLO/Telegram>
- iOS: `MultipartUpload.swift` (3 parça): <https://github.com/TelegramMessenger/Telegram-iOS>
- Telethon: `telethon/client/uploads.py`, `telethon/network/mtprotostate.py` (AES-IGE), `telethon/utils.py`: <https://codeberg.org/Lonami/Telethon>
- Pyrogram: `save_file.py`; Kurigram: <https://github.com/kurigram-org/kurigram>
- gotd/td PR #2008 (in-flight/RTT, üretim ölçümü): <https://github.com/gotd/td/pull/2008>
- Nekmo/telegram-upload benchmark (1→10 chunk): <https://docs.nekmo.org/telegram-upload/upload_benchmark.html>
- tdl: <https://github.com/iyear/tdl> · teleproto: npm `teleproto` · Teldrive: <https://tgdrive.github.io/teldrive/>

**Bu çalışmanın ek raporları:** `01-protokol-ve-tdlib.md`, `02-kutuphaneler.md`, `03-ag-dc-limitler.md`, `04-saha-benchmark.md` (her biri kendi kaynak listesini içerir).

---

## Ek A — `ornek_hizli_yukle.py` kullanımı

```bash
# Hız testi (mesaj göndermez):
~/venvs/tg/bin/python arastirma/ornek_hizli_yukle.py /yol/bolum.mkv --test --concurrency 8

# Gerçek gönderim (kanal + forum konusu + başlık):
~/venvs/tg/bin/python arastirma/ornek_hizli_yukle.py /yol/bolum.mkv -1003910636325 \
    --topic 513 --concurrency 8 --caption "🎬 Başlık"

# Farklı oturum kopyası:
~/venvs/tg/bin/python arastirma/ornek_hizli_yukle.py /yol/bolum.mkv --test \
    --session ~/kes/hizli_send_session --concurrency 8
```

Betik özellikleri: 512 KB parça; >10 MiB `saveBigFilePart`/altı `saveFilePart`+MD5; tek Telethon bağlantısı; `asyncio.Semaphore`; `FLOOD_WAIT`/`FLOOD_PREMIUM_WAIT`/bağlantı hatalarında otomatik bekleme+tekrar; `ffprobe` ile video attribute + `ffmpeg` kapak; `--test` modu; `get_me()` ile Premium tespiti ve 4000/8000 parça kontrolü; `cryptg` uyarısı.

## Ek B — Hızlı karar ağacı

```
Yavaş mı? (mevcut: ~3-4 MB/s)
 ├─ cryptg var mı? ── hayır → pip install cryptg (5,9 → ~500 MB/s)
 ├─ seri mi (concurrency=1)? ── evet → --concurrency 8/10 (512 KB)
 ├─ 8-10 parçada hız 8-10 MB/s'de plato mu?
 │    ├─ evet → çok bağlantı: teleproto / gotd Uploader / tdl --pool 16
 │    │          (veya deneysel Telethon 2-4 istemci × 2-4 parça)
 │    └─ hayır → 12/16 parça dene; -429/flood → düşür
 ├─ FLOOD_PREMIUM_WAIT mi? ── evet → sunucu throttle (Premium veya hacim/ bekleme)
 ├─ 2 GB üstü dosya mı? ── evet → Premium (4 GB) veya böl
 └─ hâlâ düşük → --test ile ağ/CPU/disk ölç; isp/rota/proxy dene
```
