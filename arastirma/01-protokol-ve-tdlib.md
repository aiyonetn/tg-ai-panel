# Telegram Upload Hızı: MTProto Protokolü, TDLib ve Resmî İstemci İç Yapısı

**Araştırma tarihi:** 16 Aralık 2026
**Kapsam:** `upload.saveFilePart` / `upload.saveBigFilePart`, `appConfig` upload limitleri, `FLOOD_PREMIUM_WAIT_X`, streamed upload, TDLib kaynak kodu ve Telegram Desktop / Android / iOS / WebK / WebA istemcilerinin upload mimarisi.
**Yöntem:** Birincil kaynaklar — `core.telegram.org` dokümanları (16.12.2026 itibarıyla, config.json `layer: 225`), GitHub depolarının `master` dalından alınmış belirli commit'ler ve canlı WebA bundle'ı. Blog/forum iddiası kullanılmadı; her sayısal iddia için dosya/satır veya doküman başlığı verildi. Kod satırları sabit commit'lere göredir:

| Depo | Commit | Tarih |
|---|---|---|
| `tdlib/td` | `ba53e6aefe05047ca11c476bfad519c5d580e7d5` | 2026-12-10 |
| `telegramdesktop/tdesktop` | `dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3` | 2026-12-12 |
| `DrKLO/Telegram` (Android) | `4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7` | 16.12.2026 `master` HEAD |
| `TelegramMessenger/Telegram-iOS` | `4334a025cfdfcbf10ed5d98d5f07914797e7c19f` | 2026-11-30 |
| `morethanwords/tweb` (WebK) | `e37907d1a27e39f07743571e68fbf13aa803f7c7` | 2026-12-14 |
| WebA (`weba.telegram.org`) | Kaynak kodu kapalı; canlı bundle: `worker-CX4WH0Bt.js`, `index-CIsmt3QM.js` | 16.12.2026 |

> **Kısa cevap:** Protokol tarafında tek bir "maksimum hız" sabiti yoktur; tavanı belirleyen şey (a) 512 KiB parça boyutu, (b) 4000/8000 parça limiti (≈2,097 GB / ≈4,194 GB), (c) istemcinin açtığı paralel TCP/WebSocket bağlantı sayısı ve uçuştaki bayt bütçesi, (d) sunucunun hesap bazlı throttle'ı (`FLOOD_PREMIUM_WAIT_X`, dokümana göre ancak "tens of gigabytes" upload sonrası) ve (e) fiziksel ağdır. Resmî istemciler 3–8 upload bağlantısı ve 1,5–28 MiB arasında uçuştaki veri (in-flight) kullanır; TDLib'de bu tavan **4 MiB**'tır (512 KiB parçayla en fazla **8 eşzamanlı parça**).

---

## 1. Protokol: `upload.saveFilePart` ve `upload.saveBigFilePart`

### 1.1 Akış ve TL şemaları

Kaynak: [core.telegram.org/api/files#uploading-files](https://core.telegram.org/api/files#uploading-files).

```
upload.saveFilePart#b304a621 file_id:long file_part:int bytes:bytes = Bool;
upload.saveBigFilePart#de7b673d file_id:long file_part:int file_total_parts:int bytes:bytes = Bool;
```

1. İstemci 64-bit rastgele bir `file_id` üretir (sunucunun dosya kimliğiyle karıştırılmamalı; upload oturumu boyunca istemci tarafından seçilen geçici kimliktir).
2. Dosya, tüm parçalar aynı `part_size` olacak şekilde bölünür.
3. Her parça `file_part = 0 .. N-1` sıra numarasıyla gönderilir.
4. Tüm parçalar kaydedildikten sonra `inputFile` (küçük dosya) veya `inputFileBig` (büyük dosya) ile `messages.sendMedia`, `messages.uploadMedia`, `photos.uploadProfilePhoto` gibi bir metoda verilir.

`part_size` kuralları (doküman, "Uploading files"):

- `part_size % 1024 = 0` (1 KB'a tam bölünmeli),
- `524288 % part_size = 0` (512 KB, `part_size`'a tam bölünmeli),
- Son parça bu koşulları sağlamak zorunda değildir; yalnızca `part_size`'dan küçük olması yeterlidir.

Bu iki koşulun pratik sonucu: `part_size` 512 KiB'ın 1 KiB'a tam bölünen bir böleni olmalıdır; yani 1, 2, 4, 8, 16, 32, 64, 128, 256, 512 KiB (uygulamada görülen değerler 16/32/64/128/256/512 KiB). Doküman **512 KB'ı "recommended part_size"** olarak açıkça önerir ve "excessive protocol overhead"den kaçınmak için bunu gerekçe gösterir. 512 KB üstü parça `FILE_PART_TOO_BIG` döner (doküman: "The size limit (512 KB) for the content of the file part has been exceeded"); boş parça `FILE_PART_EMPTY`, 512 KB'a tam bölünmeyen boyut `FILE_PART_SIZE_INVALID`, parçalar arası boyut değişimi `FILE_PART_SIZE_CHANGED` verir.

### 1.2 `saveFilePart` vs `saveBigFilePart`, 10 MB eşiği

Doküman: "Use `upload.saveBigFilePart` in case the full size of the file is more than **10 MB** and `upload.saveFilePart` for smaller files." Yani eşik **dosya toplam boyutu > 10 MB**; parça sayısı değil.

- `saveBigFilePart`, `file_total_parts` alanını taşır ve `inputFileBig` ile eşleşir; `saveFilePart` ise `inputFile` ile eşleşir ve `md5_checksum` taşıyabilir.
- 10 MB, pratikte 10 MiB (10.485.760 B) olarak uygulanır: TDLib `10 << 20`, Android `10 * 1024 * 1024`, iOS `10 * 1024 * 1024`, WebA `0xa00000`; tweb ise `>= 10485760` (10 MiB dahil) kullanır. Dokümandaki "more than 10 MB" ile tweb'in `>=`'i arasında 1 baytlık sınır farkı vardır.
- **İstisna 1 — tdesktop:** Telegram Desktop `kUseBigFilesFrom = 30 * 1024 * 1024` (30 MiB) kullanır; yani 30 MiB'a kadar `saveFilePart`, üzerinde `saveBigFilePart` gönderir ([file_upload.h:29](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.h#L29), [file_upload.cpp:815-825](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L815-L825)). Bu, dokümanın 10 MB kuralından bilinçli bir sapmadır; sunucunun 30 MiB'a kadar `saveFilePart`'ı kabul ettiğine işaret eder (dokümanda bu genişletme yazılı değil — **belirsiz**).
- **İstisna 2 — TDLib `prefer_small`:** TDLib normalde `> 10 MiB` için big kullanır; ancak `MessageImportManager` (geçmiş içe aktarma) `prefer_small=true` geçtiğinde `10 MiB < boyut < 30 MiB` aralığındaki dosyalar `saveFilePart` ile yüklenir ([FileManager.cpp:3914-3916](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileManager.cpp#L3914-L3916), [MessageImportManager.cpp:354-355](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/MessageImportManager.cpp#L354-L355)). Bu da 30 MiB sınırıyla örtüşür.
- TDLib'de bazı dosya türleri boyuttan bağımsız olarak hep "small" sayılır: fotoğraf sınıfı (`FileTypeClass::Photo`), video note, ringtone, call log, video story, live photo, self-destructing live photo, speech recognition audio ([FileType.cpp:356-376](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileType.cpp#L356-L376)).

### 1.3 `upload_max_fileparts_*`, 2 GB / 4 GB ilişkisi

Doküman: parça sayısı `appConfig` alanlarıyla sınırlıdır:

- `upload_max_fileparts_default` — Premium olmayan kullanıcılar için azami parça sayısı,
- `upload_max_fileparts_premium` — Premium kullanıcılar için azami parça sayısı.

`/api/config` sayfasındaki **varsayılan değerler** (sayfa: "Here's the full list of defaults that must be used", appConfig yanıtında alan yoksa kullanılacak fallback'ler; 16.12.2026, layer 225):

| Anahtar | Varsayılan | Anlamı |
|---|---|---|
| `upload_max_fileparts_default` | **4000** | Premium olmayan azami parça |
| `upload_max_fileparts_premium` | **8000** | Premium azami parça |
| `upload_premium_speedup_upload` | **10** | Premium upload hızlanması (modalda gösterilen çarpan) |
| `upload_premium_speedup_download` | **10** | Premium download hızlanması |
| `upload_premium_speedup_notify_period` | **3600** | Hız limiti modalının en sık gösterilme aralığı (saniye) |

Kaynak: [core.telegram.org/api/config](https://core.telegram.org/api/config) (defaults JSON bloğu; alan açıklamaları `#upload-max-fileparts-default`, `#upload-premium-speedup-upload` vb.), [config.json](https://core.telegram.org/api/config.json) (açıklamalar; değer taşımaz). WebA bundle'ı da bu varsayılanları `uploadMaxFileparts:[4000,8000]` olarak sabitler; premium limit ekranında `8000 → "4 GB"`, `4000 → "2 GB"` metnini üretir. tdesktop `appConfigLimit("upload_max_fileparts_default", 4000)` / `("..._premium", 8000)` ile okur ([data_premium_limits.cpp:168-173](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/data/data_premium_limits.cpp#L168-L173)).

Hesap (doküman: "the limit of uploadable file parts does not account for the part_size: thus the total file size limit can only be reached with the biggest possible part_size of 512KB"):

| Limit | Hesap | Bayt | Decimal GB | GiB |
|---|---|---|---|---|
| 4000 parça × 512 KiB | 4000 × 524.288 | **2.097.152.000** | ≈2,097 GB ("2 GB") | 1,953 GiB |
| 8000 parça × 524 KiB | 8000 × 524.288 | **4.194.304.000** | ≈4,194 GB ("4 GB") | 3,906 GiB |

Yani "2 GB" ve "4 GB" yuvarlanmış etiketlerdir; gerçek sınır 2.097 GB ve 4.194 GB'dır (2000 MiB / 4000 MiB). Android bu değerleri tam olarak kodlar: `DEFAULT_MAX_FILE_SIZE = 1024L*1024L*2000L = 2.097.152.000`, `DEFAULT_MAX_FILE_SIZE_PREMIUM = 2 × bu = 4.194.304.000` ([FileLoader.java:201-202](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileLoader.java#L201-L202)). TDLib'de `MAX_FILE_SIZE = MAX_PART_SIZE * MAX_PART_COUNT_PREMIUM = 524288 × 8000 = 4.194.304.000`; bu üstü "Too big file" hatasıdır ([PartsManager.h:57-60](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.h#L57-L60)).

> **Kritik ayrım:** 512 KiB'tan küçük parça kullanılırsa aynı parça sayısıyla daha küçük dosya sınırına ulaşılır (ör. 256 KiB ile 4000 parça = 1.024.000.000 B ≈ 1 GB). Sınır "parça sayısı"dır, "bayt" değil. Bu yüzden 2 GB'a yaklaşan dosyalarda 512 KiB zorunlu hale gelir.

### 1.4 Hata kodları ve anlamları

`/api/files` ve `/api/errors.json` (16.12.2026):

| Hata | Anlamı / istemci davranışı |
|---|---|
| `FILE_PARTS_INVALID` | Parça sayısı `1..upload_max_fileparts_*` dışında; dosya sınırı aşımı |
| `FILE_PART_INVALID` | `file_part` numarası geçersiz |
| `FILE_PART_TOO_BIG` | Parça içeriği 512 KB sınırını aştı |
| `FILE_PART_TOO_SMALL` | Parça boyutu çok küçük (errors.json açıklaması; allowed sizes) |
| `FILE_PART_EMPTY` | Boş parça gönderildi |
| `FILE_PART_SIZE_INVALID` | 512 KB, `part_size`'a tam bölünmüyor |
| `FILE_PART_SIZE_CHANGED` | Bir parçanın boyutu önceki parçalardan farklı |
| `FILE_PART_X_MISSING` | X numaralı parça depoda yok; aynı çağrı tekrarlanarak yeniden yüklenmeli |
| `MD5_CHECKSUM_INVALID` | `inputFile.md5_checksum` sunucudaki MD5 ile uyuşmuyor |
| `FILE_MIGRATE_X` | Dosya X numaralı DC'de; sorgu o DC'ye gitmeli |
| `FLOOD_WAIT_X` | X saniye bekle (genel flood) |
| `FLOOD_PREMIUM_WAIT_X` | X saniye bekle; hız sınırı Premium olmayan hesap için uygulandı; sorgu otomatik tekrarlanmalı |
| `FILE_UPLOAD_RESTART` (TDLib iç) | Yerel/uzak kısmi durum tutarsız; upload baştan başlatılır |

Parça kaydetme çağrılarının döndürebileceği "data input errors" dokümanda ayrıca listelenir: `FILE_PARTS_INVALID`, `FILE_PART_INVALID`, `FILE_PART_TOO_BIG`, `FILE_PART_EMPTY`, `FILE_PART_SIZE_INVALID`, `FILE_PART_SIZE_CHANGED`; final `sendMedia`/`uploadMedia` aşamasında `FILE_PARTS_INVALID`, `FILE_PART_X_MISSING`, `MD5_CHECKSUM_INVALID`. `errors.json` ek olarak `FILE_PART_TOO_SMALL` ve `FILE_PART_LENGTH_INVALID` içerir; hangi uçlarda döndüğü `errors.json` `errors` haritasında listelidir (`upload.saveBigFilePart` → `FILE_PART_EMPTY`, `FILE_PART_INVALID`, `FILE_PART_SIZE_CHANGED`, `FILE_PART_SIZE_INVALID`, `FILE_PART_TOO_BIG`, `FILE_PART_TOO_SMALL`, `FILE_PARTS_INVALID`).

### 1.5 MD5

Doküman: parçalar yüklenirken dosyanın MD5'i hesaplanabilir ve `inputFile`'ın `md5_checksum` alanına konur; "since it is checked only by the server, for encrypted secret chat files it must be generated from the encrypted file". `inputFileBig` MD5 taşımaz.

Resmî istemcilerde durum (aşağıda ayrıntılı): yalnızca **tdesktop** ≤30 MiB dokümanlarda MD5 hesaplayıp gönderir ([file_upload.cpp:686-692](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L686-L692), [1169-1178](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L1169-L1178)). TDLib `inputFile`'a boş MD5 koyar (`"" /*md5*/`, [FileManager.cpp:4982](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileManager.cpp#L4982)); Android `md5_checksum = ""`; iOS `md5Digest: ""`; tweb `md5_checksum: ''`; WebA `md5Checksum: ''`. Yani MD5 opsiyonel bir bütünlük kontrolüdür, hız için zorunlu değildir; hesaplamak CPU maliyetidir.

### 1.6 Streamed upload

Kaynak: [core.telegram.org/api/files#streamed-uploads](https://core.telegram.org/api/files#streamed-uploads).

- Dosya uzunluğu başlamadan bilinmiyorsa kullanılır (ör. videoyu encode ederken dosyayı diske tamponlamadan parça parça göndermek).
- Her `part_size` dolduğunda (veya akış bittiyse kalan baytlar) parça hemen yüklenir.
- **Her zaman `upload.saveBigFilePart`** kullanılır, akış 10 MB'tan küçük bitse bile.
- `file_total_parts` tüm parçalarda `-1`'dir; son parçada `ceil(total_stream_size / part_size)` verilir. Akış bittiğinde tampon 0 bayt olsa bile bir boş parça daha yüklenir.
- `inputMediaUploadedPhoto` ile streamed upload kullanılamaz.

TDLib bu akışı destekler: dosya boyutu kesin değilse `local_is_ready_ == false` olur, `file_total_parts` olarak `-1` gönderilir ([FileUploader.cpp:279-286](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.cpp#L279-L286)), `PartsManager::init_no_size` 32 KiB'tan başlayıp parça sayısı 4000'i aşmıyorsa boyutu ikiye katlar ([PartsManager.cpp:81-103](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.cpp#L81-L103)). Resmî istemcilerden iOS/Android/TDLib akış/video encode senaryolarında bu yolu kullanır; tdesktop `kUseBigFilesFrom` eşiğiyle ayrı bir "small" yolu izler.

### 1.7 Upload nereye yazılır? DC modeli

Kaynak: [core.telegram.org/api/datacenter#file-access](https://core.telegram.org/api/datacenter#file-access), [api/datacenter#parallel-sessions](https://core.telegram.org/api/datacenter#parallel-sessions).

- `upload.saveFilePart` ile kaydedilen dosya **yalnızca sorgunun çalıştırıldığı DC'den** doğrudan indirilebilir; bu yüzden her dosyanın bir `dc_id`'si vardır.
- Yanlış bağlantıdan indirme `FILE_MIGRATE_X` verir; istemci X numaralı DC'ye bağlanıp `upload.getFile`'ı tekrarlar.
- `help.getConfig` → `dc_options` (her biri `DcOption`: `id`, `ip_address`, `port`, `media_only`, `cdn`, `tcpo_only`, `static`, `ipv6`…), `this_dc`, `webfile_dc_id`, `tmp_sessions`.
- "It is recommended that large queries (`upload.getFile`, `upload.saveFilePart`, `upload.getWebFile`) be handled through **one or more separate sessions and separate connections**, in which no methods other than these should be executed" ([files#general-considerations](https://core.telegram.org/api/files#general-considerations)).
- `tmp_sessions` ana (RPC) oturumları içindir; `tmp_sessions` > 1 ise ana DC'ye o kadar paralel oturum açılabilir ve PFS zorunludur; aşımı `AUTH_KEY_DUPLICATED` ile tüm oturumları öldürür. "Only file transfer sessions on media DCs may always be opened in parallel, regardless of the value of `tmp_sessions`." Dosya transfer oturumları aynı `auth_key_id` üzerinde ek `session_id`'lerdir; yeniden yetkilendirme gerektirmezler, update taşımazlar.

**Gözlem — tüm resmî istemciler upload'ı ev/ana DC'ye yapar:** TDLib `DcId::main()`; tdesktop `uploadDcId(index)` (bare DC = 0 = ana DC); Android `DEFAULT_DATACENTER_ID` (= mevcut ana DC); iOS `.main(datacenterId)` / `network.upload` (`datacenterId: self.datacenterId`); tweb `options.dcId || baseDcId` (base DC); WebA `e.session.dcId` (oturumun ana DC'si). Yani "media DC" uçları ağırlıklı indirme/CDN tarafında devreye girer; upload oturumları ana DC'de ayrı "upload/media" oturumları olarak açılır. Dokümanın "media DC" ifadesiyle bu pratik arasındaki tam ilişki **net değil** (açık nokta); ancak kod davranışı yukarıdaki gibidir.

---

## 2. Hızı belirleyen protokol mekanizmaları

### 2.1 X kuyruk, Y TCP bağlantısı

Dokümanın performans reçetesi ([files#uploading-files](https://core.telegram.org/api/files#uploading-files)):

> "To increase the time efficiency of a file save operation, we recommend using a (**local**, i.e. not with `invokeAfterMsgs`) call queue, so **X pieces** of the file are being saved at any given moment in time. Each successful operation to save a part invokes the method to save the next part. The value of X can be tuned to achieve maximum performance. To further increase performance, **multiple parallel call queues** (i.e. a tunable number **Y** of queues) linked to **separate TCP connections** to the datacenters can be used to upload multiple chunks in parallel."

- **X** = aynı anda uçuşta olan parça sayısı (her kuyrukta), **Y** = ayrı TCP bağlantısına bağlı kuyruk sayısı. Toplam eşzamanlı parça ≈ X·Y.
- Doküman **X ve Y için sayısal bir değer vermez**; "tunable" der. Resmî istemcilerin seçimleri (bölüm 3–4) bu boşluğu doldurur.
- `invokeAfterMsgs` kullanılmaması gerekir; aksi halde parçalar sıraya bağlanır ve paralellik kaybolur.
- Ayrı bağlantı/oturum kullanmanın gerekçesi: büyük transferlerin update ve diğer RPC'leri bloklamaması; ayrıca her TCP bağlantısının kendi congestion window'u ve sunucu tarafı akış kontrolü olması.

### 2.2 FLOOD_PREMIUM_WAIT_X ve Premium

- `/api/errors`: `420 FLOOD` altında `FLOOD_PREMIUM_WAIT_X`: "A wait of X seconds is required; the user may also purchase a Telegram Premium subscription to remove this limitation."
- `/api/files`: "Indicates that upload speed is limited because the current account does not have a Premium subscription, and that the query must be **automatically repeated by the client after X seconds**." İstemci, dosya kullanıcıya görünürse Premium modalını göstermeli; modal en fazla `upload_premium_speedup_notify_period` (varsayılan 3600 sn) aralıkla gösterilmeli; `upload_premium_speedup_upload` çarpanı (varsayılan 10) modalda kullanılır. **"This error can only be received when the user has uploaded tens of gigabytes or more."**
- Premium sayfası ([api/premium](https://core.telegram.org/api/premium)): `more_upload` — Premium daha büyük dosya yükler (`upload_max_fileparts_default` vs `_premium`); `faster_download` — "Premium users have no download speed limits (i.e. they can't receive `FLOOD_PREMIUM_WAIT_X` errors when downloading)". Upload için benzer açık bir "muafiyet" cümlesi premium sayfasında yok; fakat hata tanımı "Premium aboneliği olmayan hesap" içindir ve `upload_premium_speedup_upload` Premium hızlanmasını gösterir. (Bu nedenle "Premium upload'da FLOOD_PREMIUM_WAIT hiç alınmaz" iddiası **dokümanda açıkça yazılı değil**; ima ediliyor.)
- Pratik anlamı: Hesap "tens of gigabytes" upload etmişse, sunucu parça sorgularına `FLOOD_PREMIUM_WAIT_X` dönebilir; istemci X saniye bekleyip aynı parçayı tekrar gönderir. Bu, uçuştaki parça sayısını geçici olarak düşürür; toplam throughput sunucunun belirlediği tempoya iner. Sunucunun bu tempoyu kaç MB/s yaptığı **dokümante edilmemiştir** — ölçülebilir bir resmî üst sınır yok.
- `FLOOD_WAIT_X` genel 420 hatasıdır; parça boyutu/istek sıklığı gibi nedenlerle de gelebilir. Tüm istemciler X saniye bekleyip yeniden dener.

### 2.3 Protokolün hız üzerindeki diğer etkileri

- **Parça boyutu vs. istek sayısı:** 512 KiB parça, 64 KiB'a göre 8× daha az RPC; her RPC'nin TL + MTProto + transport çerçeveleme + sunucu işlem maliyeti var. Doküman 512 KiB'ı bu yüzden öneriyor. Küçük dosyalarda 64–128 KiB seçmek istek sayısını artırır (TDLib ve istemciler bunu dosya boyutuna göre yapar).
- **MTProto transport çerçevesi:** abridged/intermediate/padded/full/obfuscated transportlarda çerçeve başlığı 4–16 bayt + isteğe bağlı quick-ACK; 512 KiB'lık bir parçada ihmal edilebilir (<%0,01). Asıl maliyet TL şeması (≈30–40 B) ve MTProto şifreleme/padding'idir (~12–1024 B). Dolayısıyla transport seçimi hızı parça boyutu/bağlantı sayısı kadar etkilemez; WebSocket/HTTP üzerinden upload (tweb/WebA) TCP'ye kıyasla ek çerçeveleme getirir.
- **Sıkıştırma:** TDLib, 128 bayttan büyük sorguları (upload parçaları dahil) sıkıştırılabilirse gzip'ler: 16 KiB üstü isteklerde ortadaki 1 KiB test edilir, oran < 0,9 ise tüm istek gzip'lenir ([NetQueryCreator.cpp:86-104](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryCreator.cpp#L86-L104)). Video/arşiv gibi zaten sıkıştırılmış veride devre dışı kalır; metin/ağırlıklı dosyalarda CPU yakabilir.
- **Parça başına sabit gecikme:** Her parça ayrı bir RPC'dir; RTT yüksekse ve uçuştaki parça sayısı azsa (ör. iOS'ta 3), tek bağlantılı senaryoda throughput ≈ pencere/RTT ile sınırlanır. Bu yüzden istemcinin in-flight bayt bütçesi ve bağlantı sayısı doğrudan hız tavanıdır.
- **Sunucuya yazma DC'si:** Upload ev DC'ye yapıldığından, farklı coğrafyadaki kullanıcılar için RTT ve yerel ağ kalitesi belirleyicidir; resmî istemciler upload için ayrı bir "en yakın DC" seçmez (dosya, sorgunun çalıştığı DC'de saklanır).
- **`messages.uploadMedia` / "resending existing files":** Bir kez yüklenen dosya `MessageMedia` olarak döner ve farklı sohbetlere yeniden yüklenmeden gönderilebilir; "resending" yolu hızı doğrudan etkilemez ama tekrar upload maliyetini ortadan kaldırır ([files#resending-existing-files](https://core.telegram.org/api/files#resending-existing-files)). `inputFile` ile `inputFileBig` karıştırılmamalıdır.

---

## 3. TDLib iç yapısı

TDLib `td_api`'de doğrudan `uploadFile` diye bir metot **yoktur**; upload'lar `sendMessage`/`sendMedia` gibi işlemlerin içinde örtük olarak veya `preliminaryUploadFile` ile başlatılır ([td_api.tl:16060-16064](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/generate/scheme/td_api.tl#L16060-L16064)). İçeride akış şöyledir:

```
td_api (sendMedia / preliminaryUploadFile)
  → FileManager::run_upload                (FileManager.cpp:3840-3925)
  → FileUploadManager                       (4 MiB ResourceManager, FileUploadManager.cpp:22-25)
  → FileUploader (actor)                    (parçaları üretir, NetQuery::Type::Upload)
  → NetQueryDispatcher::dispatch            (upload_session_ → SessionMultiProxy)
  → Session (main_connection_: TCP)         (Session.cpp)
  → sunucu: upload.saveBigFilePart / saveFilePart
```

### 3.1 TDLib'in sabitleri (kaynaktan)

| Sabit | Değer | Yer |
|---|---|---|
| `MAX_PART_COUNT` | **4000** | [PartsManager.h:57](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.h#L57) |
| `MAX_PART_COUNT_PREMIUM` | **8000** | [PartsManager.h:58](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.h#L58) |
| `MAX_PART_SIZE` | **512 KiB** (`512 << 10`) | [PartsManager.h:59](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.h#L59) |
| `MAX_FILE_SIZE` | **4.194.304.000 B** (8000×512 KiB) | [PartsManager.h:60](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.h#L60) |
| `SMALL_FILE_MAX_SIZE` | **10 MiB** (`10 << 20`); `>` ise big | [FileType.cpp:375-376](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileType.cpp#L375-L376) |
| `MAX_UPLOAD_RESOURCE_LIMIT` | **4 MiB** (`4 << 20`) — tüm upload'ların toplam uçuştaki bayt bütçesi | [FileUploadManager.cpp:22-25](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploadManager.cpp#L22-L25) |
| `MAX_PART_RETRY_COUNT` | 3 (sunucu `false` dönerse parça yeniden denenir) | [FileUploader.h:51](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.h#L51) |
| Upload oturum sayısı | DC 2/4'te Premium değilse **4**, aksi halde **8** | [NetQueryDispatcher.cpp:247-248](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDispatcher.cpp#L247-L248) |
| Download oturum sayısı | Premium ise 8, değilse 2 | [NetQueryDispatcher.cpp:249](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDispatcher.cpp#L249) |

### 3.2 TDLib parça boyutu seçimi

`PartsManager::init` ([PartsManager.cpp:105-143](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.cpp#L105-L143)):

- Bilinen boyut, `part_size == 0` (yeni upload): `part_size = 64 KiB`; `while (part_size < 512 KiB && part_count > 4000) part_size *= 2`.
- Yani TDLib **küçük dosyalarda 64 KiB** ile başlar; dosya büyüdükçe 128 → 256 → 512 KiB'a çıkar. Eşikler (4000 parça sınırıyla):
  - ≤ 250 MiB → 64 KiB
  - ≤ 500 MiB → 128 KiB
  - ≤ 1000 MiB → 256 KiB
  - > 1000 MiB (≤ 4,194 GB) → 512 KiB
- `expected_size > MAX_FILE_SIZE` → "Too big file".
- Bilinmeyen boyut (streamed): 32 KiB'tan başlar, gerekirse ikiye katlar, sonra bir kez daha ikiye katlar (min 64 KiB) ([PartsManager.cpp:81-103](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.cpp#L81-L103)).
- Parça sayısı `MAX_PART_COUNT_PREMIUM` (8000) için `LOG_CHECK` vardır; ancak TDLib `is_premium` durumunu parça boyutu seçiminde **kullanmaz**. 2.097 GB üzeri dosyada 512 KiB ile parça sayısı 4000'i aşar; sunucu Premium değilse `FILE_PARTS_INVALID` döner. Yani premium ayrımı pratikte sunucuya bırakılmıştır. (Ayrıca `upload_max_fileparts_*` appConfig anahtarları TDLib'de **ignore** edilir; `ConfigManager.cpp:1522-1526` "ignored_options" listesindedir. Sınırlar koda gömülüdür.)
- `is_file_big` kararı `expected_size_ > 10 MiB` ve dosya türüne göre verilir ([FileUploader.cpp:68-70](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.cpp#L68-L70)); big ise `saveBigFilePart`, değilse `saveFilePart` ([FileUploader.cpp:278-287](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.cpp#L278-L287)).

### 3.3 TDLib eşzamanlılık: 4 MiB bütçesi = 8 × 512 KiB

- `FileUploadManager::start_up`: `ResourceManager("UploadResourceManager", MAX_UPLOAD_RESOURCE_LIMIT = 4 MiB, mode)`. `mode = !keep_media_order() ? Greedy : Baseline`; `keep_media_order() = use_file_database()` ([Global.h:700-702](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/Global.h#L700-L702)). File DB açıksa Baseline (sırayla adil paylaşım), kapalıysa Greedy (en çok kalanı olan dosyaya öncelik).
- `FileUploader::do_loop` her parça için `resource_state_.unused() >= part_size` şartını arar; `resource_state_.start_use(part.size)` ile bütçeden düşer, parça tamamlanınca `stop_use` ([FileUploader.cpp:388-405](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.cpp#L388-L405), [468-482](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.cpp#L468-L482)).
- Sonuç: **toplam uçuştaki upload verisi 4 MiB'ı geçemez.** 512 KiB parçada bu **en fazla 8 eşzamanlı parça**; 256 KiB'ta 16, 128 KiB'ta 32, 64 KiB'ta 64 parça. Tek dosya yükleniyorsa tüm 4 MiB o dosyaya ayrılabilir; birden çok dosya aynı anda yükleniyorsa 4 MiB paylaşılır (dosya başına düşen eşzamanlı parça azalır).
- Bu, TDLib'in "hız tavanı"nın en somut kaynağıdır: bağlantı sayısı 8 olsa bile uçuştaki veri 4 MiB'ı aşamaz. 512 KiB'lık parçalarla 4 bağlantı (DC 2/4, Premium değil) varsa bağlantı başına ~2 parça; 8 bağlantı varsa ~1 parça/bağlantı düşer.

### 3.4 TDLib bağlantı havuzu ve DC

- `NetQueryDispatcher::wait_dc_init` her DC için dört `SessionMultiProxy` yaratır: `main`, `upload`, `download`, `download_small` ([NetQueryDispatcher.cpp:247-262](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDispatcher.cpp#L247-L262)).
- `upload_session_count = (raw_dc_id != 2 && raw_dc_id != 4) || is_premium ? 8 : 4`; burada `is_premium = option("is_premium") || session_count > 1`.
  - `session_count` seçeneği `help.getConfig.tmp_sessions`'ten gelir; `tmp_sessions <= 1` ise boş/1'dir ([ConfigManager.cpp:1218-1223](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/ConfigManager.cpp#L1218-L1223), [AuthManager.cpp:1547](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/AuthManager.cpp#L1547)).
  - Yani: DC 2 veya 4'te, Premium değil ve `tmp_sessions <= 1` ise **4 upload TCP bağlantısı**; diğer tüm durumlarda **8**. "Diğer DC" (1, 3, 5) ise her zaman 8.
- `SessionMultiProxy`, `session_count_` kadar `SessionProxy` (→ `Session`) yaratır ([SessionMultiProxy.cpp:136-166](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/SessionMultiProxy.cpp#L136-L166)). Her `Session`'ın bir `main_connection_`'ı vardır; TCP modunda tek TCP bağlantısı kullanır; `long_poll_connection_` yalnızca HTTP modunda açılır ([Session.cpp:1183-1295](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/Session.cpp#L1183-L1295), [1520-1580](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/Session.cpp#L1520-L1580)). Dolayısıyla upload bağlantı sayısı = 4 veya 8'dir (HTTP modunda ek long-poll bağlantıları ayrıca sayılabilir).
- Yük dağıtımı: `SessionMultiProxy::send`, `query_count` en az olan oturumu seçer (eşitlikte rastgele) ([SessionMultiProxy.cpp:39-65](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/SessionMultiProxy.cpp#L39-L65)); böylece 8 parça 4/8 bağlantıya dengeli dağılır.
- `FileUploader::start_part` sorguyu `DcId::main()` ve `NetQuery::Type::Upload` ile yaratır ([FileUploader.cpp:278-287](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.cpp#L278-L287)); dispatcher `Type::Upload`'u `upload_session_`e yollar ([NetQueryDispatcher.cpp:183-185](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDispatcher.cpp#L183-L185)).
- `FILE_MIGRATE_X` gelirse `NetQueryDispatcher::try_fix_migrate` sorguyu `DcId::internal(new_dc_id)` ile yeniden gönderir ([NetQueryDispatcher.cpp:395-407](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDispatcher.cpp#L395-L407)).

### 3.5 TDLib hata / flood davranışı

- 420 `FLOOD_WAIT_X` ve `FLOOD_PREMIUM_WAIT_X`: `NetQueryDelayer` X'i 1 saniye–14 gün aralığına kırpar, sorguyu X saniye sonra yeniden dener ([NetQueryDelayer.cpp:37-77](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDelayer.cpp#L37-L77)). `FLOOD_PREMIUM_WAIT_` durumunda `Type::Upload` için `notify_speed_limited(true)` çağrılır; bu, `updateSpeedLimitNotification(is_upload=true)` üretir ve `upload_premium_speedup_notify_period` (varsayılan 3600 sn) ile sınırlanır ([UpdatesManager.cpp:1976-1985](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/UpdatesManager.cpp#L1976-L1985), [OptionManager.cpp:155-157](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/OptionManager.cpp#L155-L157)).
- Toplam gecikme sınırı `total_timeout_limit_` varsayılan 60 s'dir; botlar için 8 s ([NetQueryCreator.cpp:66-75](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryCreator.cpp#L66-L75), [NetQuery.h:313-315](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQuery.h#L313-L315)). Delayer'da toplam bekleme bu sınırı aşarsa sorgu `429 Too Many Requests` ile düşer ([NetQueryDelayer.cpp:96-112](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDelayer.cpp#L96-L112)). Dolayısıyla `FLOOD_PREMIUM_WAIT_X`'te X > ~60 sn ise TDLib upload'ı hata olarak sonlandırabilir; pratikte sunucu daha kısa X gönderiyor olmalı (kodda bu senaryo için özel bir uzatma yok — **gözlem**).
- `FILE_PART_INVALID`: TDLib kısmi upload'ı siler; küçük (`saveFilePart`) ile başlamış dosya aslında big olmalıysa baştan büyük olarak yükler ([FileManager.cpp:5267-5286](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileManager.cpp#L5267-L5286)). `FILE_UPLOAD_RESTART` da baştan başlatır. `FILE_PART_X_MISSING` için `resume_upload(..., bad_parts)` yolu vardır; `get_missing_file_parts` X'i ayrıştırır ([FileManager.cpp:1437-1451](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileManager.cpp#L1437-L1451)).
- TDLib `is_premium` / `session_count` dışında upload bağlantı sayısını değiştiren bir `setOption` anahtarı **görülmedi**; `max_connections` adlı bir TDLib upload seçeneği yok. `premium_upload_speedup` / `premium_download_speedup` (varsayılan 10) ve `upload_premium_speedup_notify_period` (varsayılan 3600) seçenekleri `help.getAppConfig`'ten eşlenir ([ConfigManager.cpp:1497-1499](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/ConfigManager.cpp#L1497-L1499), [OptionManager.cpp:154-156](https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/OptionManager.cpp#L154-L156)).

**TDLib özeti:** 4/8 upload TCP bağlantısı, 4 MiB toplam in-flight bütçe → 512 KiB parçayla en fazla 8 eşzamanlı parça; ana DC'ye yazar; 512 KiB üstü parça yok; 4000/8000 sınırı koda gömülü; `FLOOD_PREMIUM_WAIT_X` otomatik geciktirilir; MD5 gönderilmez.

---

## 4. Resmî istemciler

### 4.1 Android (`DrKLO/Telegram`)

Kaynak: `FileUploadOperation.java`, `ConnectionsManager.java`, `jni/tgnet/Defines.h`, `Datacenter.cpp`, `FileLoader.java`.

| Özellik | Değer | Kanıt |
|---|---|---|
| Upload bağlantısı | **Premium değilse 4, Premium ise 8** (`ConnectionTypeUpload \| (connectionNum << 16)`) | [FileUploadOperation.java:341, 563-579](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java#L341) |
| Native bağlantı havuzu | `UPLOAD_CONNECTIONS_COUNT 8`; her `Datacenter` için `uploadConnection[0..7]` ayrı `Connection` | [Defines.h:27-29](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/jni/tgnet/Defines.h#L27-L29), [Datacenter.cpp:854-858, 1341-1349](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/jni/tgnet/Datacenter.cpp#L854-L858) |
| Eşzamanlı parça | `initialRequestsCount = 8`, sonra `maxRequestsCount = max(1, 8192 / chunkKB)`; 512 KiB parçada **16**; 256 KiB'ta 32; 128 KiB'ta 64 (small min 128 KiB olduğundan upload'da 64 KiB kullanılmaz) | [FileUploadOperation.java:41-47, 339, 138-148](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java#L41-L47) |
| Toplam in-flight bütçe | **8 MiB** (slow network 32 KiB) | [FileUploadOperation.java:47-48](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java#L47-L48) |
| Parça boyutu | Big: min **512 KB**; small: min **128 KB**; slow network 32 KB; ayrıca `ceil(total/(1024*maxParts))` KB'a yükseltilir ve 1024'ü bölen 2'nin kuvvetine yuvarlanır | [FileUploadOperation.java:41-44, 327-338](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java#L327-L338) |
| Big eşiği | `totalFileSize > 10 * 1024 * 1024` (10 MiB) | [FileUploadOperation.java:323-326](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java#L323-L326) |
| DC | `DEFAULT_DATACENTER_ID` = mevcut ana DC; `ConnectionTypeUpload` | [FileUploadOperation.java:708](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java#L708), [ConnectionsManager.java:127](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/tgnet/ConnectionsManager.java#L127) |
| Dosya boyutu sınırı | 2.097.152.000 B (non-premium) / 4.194.304.000 B (premium) | [FileLoader.java:201-202, 1905-1912](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileLoader.java#L201-L202) |
| MD5 | Gönderilmez (`md5_checksum = ""`) | [FileUploadOperation.java:637-640](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java#L637-L640) |
| `FLOOD_PREMIUM_WAIT_X` | Native `minStartTime = now + waitTime` ile isteği geciktirir, `onPremiumFloodWait` ile UI'ya haber verir; upload operation `caughtPremiumFloodWait` bayrağıyla bildirimi tekrar etmez | [native ConnectionsManager.cpp:1293-1306](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/jni/tgnet/ConnectionsManager.cpp#L1293-L1306), [ConnectionsManager.java:1527-1545](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/tgnet/ConnectionsManager.java#L1527-L1545) |

Anahtar nokta: Android **8 MiB in-flight** tutar; 512 KiB parçada 16 eşzamanlı parça, bunları bağlantı başına uçuş sayısı en az olana göre dağıtır ([FileUploadOperation.java:563-579](https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java#L563-L579)). Bu 16 parça 4 bağlantıda 4'er, 8 bağlantıda 2'şer parça/bağlantı demektir. Küçük dosyalarda 128 KB parça kullanır (TDLib'in 64 KB'ına göre daha az RPC).

### 4.2 Telegram Desktop (`telegramdesktop/tdesktop`)

Kaynak: `storage/file_upload.cpp` / `.h`, `mtproto/facade.h`, `mtproto/mtp_instance.cpp`, `mtproto/core_types.h`.

| Özellik | Değer | Kanıt |
|---|---|---|
| Upload oturumu (bağlantı) | **1'den başlar, en fazla 8'e (`kMaxSessionsCount = 8`) çıkar**; her "dcIndex" ayrı `Session` = ayrı TCP bağlantısı | [file_upload.cpp:68, 717-737](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L68) |
| Oturum başına in-flight | **1 MiB** (`kMaxUploadPerSession = 1024*1024`) | [file_upload.cpp:39-40](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L39-L40) |
| Toplam in-flight | 8 oturum × 1 MiB = **8 MiB**; 512 KiB parçada oturum başına 2, toplam 16 parça | [file_upload.cpp:789-797](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L789-L797) |
| Parça boyutu | 32 KiB (<1 MiB), 64 KiB (≤32 MiB), 128 KiB, 256 KiB, 512 KiB; parça sayısı 4000'i aşmayacak en küçük boy seçilir; 512 KiB üst sınır | [file_upload.cpp:42-58, 146-165](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L146-L165) |
| Big eşiği | **30 MiB** (`kUseBigFilesFrom = 30 * 1024 * 1024`) — dokümandaki 10 MB'tan farklı | [file_upload.h:29](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.h#L29) |
| DC | `uploadDcId(index) = ShiftDcId(0, 0x20 + index)` → bare DC **0 = ana DC**; her index ayrı "Upload" oturumu | [facade.h:92-108](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/mtproto/facade.h#L92-L108), [mtp_instance.cpp:1901-1905](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/mtproto/mtp_instance.cpp#L1901-L1905) |
| Oturum ekleme/çıkarma | Yeni oturum, mevcut oturumlar "fast" (istek < 1 sn ve kuyruk+boyut ≥ 512 KiB) ise eklenir; yavaş istek (≥ 8 sn) gelirse ve son kaldırmadan 8 sn geçtiyse oturum kaldırılır | [file_upload.cpp:68-74, 926-1005](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L926-L1005) |
| 250 ms zamanlayıcı | Tüm oturumlar dolduğunda `_nextTimer` 250 ms sonra yeniden dener (`kUploadRequestInterval = 250 ms`) | [file_upload.cpp:60, 885-895](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L885-L895) |
| MD5 | ≤30 MiB dokümanlarda hesaplanır ve `inputFile`'a konur; big dosyada yok | [file_upload.cpp:686-692, 1169-1178](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L1169-L1178) |
| Premium flood | `FLOOD_WAIT_X` ve `FLOOD_PREMIUM_WAIT_X` yakalanır, istek `secs*1000+10 ms` sonraya planlanır, otomatik yeniden dener; `nonPremiumDelayed` event'i UI'ya gider | [mtp_instance.cpp:1562, 1682-1732](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/mtproto/mtp_instance.cpp#L1682-L1732), [file_upload.cpp:224-238, 1063-1065](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp#L1063-L1065) |
| Limit entegrasyonu | `upload_max_fileparts_default/premium` sadece Premium limit ekranı için okunur; uploader'ın parça seçimi `4000` sabitini kullanır (premium ayrımı yapmaz) | [data_premium_limits.cpp:167-174](https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/data/data_premium_limits.cpp#L167-L174) |

tdesktop'un özgün tarafı **adaptif bağlantı ölçekleme**sidir: 1 oturumla başlar; istekler hızlı dönüyorsa ve kuyrukta yeterli bayt varsa yeni "dcIndex" (yeni TCP bağlantısı) ekler; yavaşlıkta oturum azaltır. Böylece 512 KiB parçada 2–16 arası eşzamanlı parçaya, 1–8 bağlantıya çıkabilir; üst sınır 8 MiB in-flight. 250 ms'lik timer, tüm oturumlar dolduğunda yeni parça başlatmayı geciktirebilir (küçük ama gözlenebilir bir pacing etkisi).

### 4.3 iOS (`TelegramMessenger/Telegram-iOS`)

Kaynak: `submodules/TelegramCore/Sources/Network/MultipartUpload.swift`, `MultiplexedRequestManager.swift`, `Download.swift`, `Network.swift`, `MtProtoKitEngine.swift`.

| Özellik | Değer | Kanıt |
|---|---|---|
| Dosya başına paralel parça | **3** (varsayılan); yalnızca History Import `increaseParallelParts: true` ile **30** | [MultipartUpload.swift:156-160](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MultipartUpload.swift#L156-L160), [TelegramEngineHistoryImport.swift:64](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/TelegramEngine/HistoryImport/TelegramEngineHistoryImport.swift#L64) |
| Parça boyutu | >10 MiB veya `hintFileIsLarge`: **512 KiB** (big); aksi halde init'te 128 KiB (useLargerParts ise 256 KiB); veri tamamı hazırsa ve ≤10 MiB ise **16 KiB** (useLargerParts ise 256 KiB) | [MultipartUpload.swift:179-195, 231-250](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MultipartUpload.swift#L179-L195) |
| Big eşiği | `hintFileSize > 10 * 1024 * 1024` veya `hintFileIsLarge` (10 MiB) | [MultipartUpload.swift:179-187](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MultipartUpload.swift#L179-L187) |
| Tek dosya in-flight | 512 KiB × 3 = **1,5 MiB** (büyük dosya); History Import 30 × 512 KiB = 15 MiB | yukarıdaki sabitler |
| Taşıma katmanı | `MultiplexedRequestManager`: `.main` hedefi için **worker başına 3 istek, hedef başına 4 worker** (worker = ayrı `Download` → ayrı `MTProto` session/bağlantı) → en çok 12 eşzamanlı istek | [MultiplexedRequestManager.swift:209-216](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MultiplexedRequestManager.swift#L209-L216), [Network.swift:1137-1155](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/Network.swift#L1137-L1155) |
| DC | `saveFilePart` çağrısı `multiplexedManager.request(to: .main(datacenterId), ...)`; `takeWorker` bu hedef için worker'ı `datacenterId = id`, `isMedia: true`, `isCdn: false` ile yaratır. (Multiplexed olmayan `network.upload` yolu da `self.datacenterId`'yi kullanır.) | [Network.swift:1137-1155, 1382-1390](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/Network.swift#L1137-L1155), [Download.swift:97-112](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/Download.swift#L97-L112) |
| Bağlantı modeli | Her worker `MTProto(context: datacenterId:)` yaratır; MtProtoKit'te her `MTProto` bir `MTTcpTransport`/`MTTcpConnection` kullanır (yani worker = ayrı bağlantı) | [MtProtoKitEngine.swift:542-580](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MtProtoKitEngine.swift#L542-L580) |
| Flood | `FLOOD_PREMIUM_WAIT` görülünce `network.addNetworkSpeedLimitedEvent(event: .upload)`; hata politikası `automaticFloodWait: true` | [MultipartUpload.swift:493-505](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MultipartUpload.swift#L493-L505), [Download.swift:97-112](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/Download.swift#L97-L112) |
| MD5 | Gönderilmez (`md5Digest: ""`) | [MultipartUpload.swift:270-280](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MultipartUpload.swift#L270-L280) |

iOS, tek dosya için en düşük parça paralelliğine sahip resmî istemcidir (3). Bununla birlikte çoklu dosya/albüm senaryosunda her dosya kendi `MultipartUploadManager`'ını 3 paralel parçayla çalıştırır; taşıma katmanı hedef başına 4 bağlantı × 3 istek = 12 eşzamanlı isteğe kadar çıkabilir. Tek büyük dosyada in-flight ≈1,5 MiB; bu, 512 KiB parça ve 3 paralel parça ile RTT'ye duyarlıdır. `hintFileIsLarge` bilinmeyen boyutlu akışlarda (streamed) 512 KiB big yolunu açar.

### 4.4 WebK (`morethanwords/tweb`)

Kaynak: `src/lib/appManagers/apiFileManager.ts`, `apiManager.ts`, `src/lib/mtproto/dcConfigurator.ts`.

| Özellik | Değer | Kanıt |
|---|---|---|
| Upload networker (bağlantı) | **Premium değilse 3, Premium ise 6**; her networker ayrı transport (`reuse=false`); HTTPS transportta 1 | [apiManager.ts:52-53, 793-797](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiManager.ts#L793-L797) |
| In-flight bütçe | `REGULAR_DOWNLOAD_DELTA = 9×512 KiB/64 KiB = 72` birim; `PREMIUM = 56×512 KiB/64 KiB = 448`; upload `activeDelta = partSize/64 KiB` → 512 KiB parçada **9 parça (4,5 MiB)** / **56 parça (28 MiB)** | [apiFileManager.ts:95-96, 244-278, 541-558](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiFileManager.ts#L541-L558), [apiFileManager.ts:244-278](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiFileManager.ts#L244-L278) |
| Parça boyutu | 64 KiB'tan başlar; `size/part > maxParts` iken 512 KiB'a kadar ikiye katlar; max `512 KiB` (`MAX_UPLOAD_FILE_PART_SIZE`) | [apiFileManager.ts:86-89, 544-558](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiFileManager.ts#L544-L558) |
| Big eşiği | `fileSize >= 10485760` (10 MiB) | [apiFileManager.ts:1144, 1180](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiFileManager.ts#L1144) |
| Max parça | `upload_max_fileparts_default` / `_premium` (appConfig'ten, fallback 4000/8000) | [apiFileManager.ts:175-194](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiFileManager.ts#L175-L194) |
| DC | `dcId` verilmez → `baseDcId` (ana DC); `'upload'` sadece yerel kuyruk anahtarıdır, DC değildir | [apiManager.ts:1361-1364](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiManager.ts#L1361-L1364) |
| Flood | 420'de `waitTime` kadar bekler; `FLOOD_PREMIUM_WAIT` ise `upload_premium_speedup_upload` (fallback 10) ile `file_speed_limited` event'i yayar; `waitTime > floodMaxTimeout (varsayılan 60)` ise hatayı yükseltir | [apiManager.ts:1288-1310](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiManager.ts#L1288-L1310) |
| MD5 | Gönderilmez (`md5_checksum: ''`) | [apiFileManager.ts:1150-1157](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiFileManager.ts#L1150-L1157) |

WebK'nın in-flight bütçesi **tek bir "download/upload delta" havuzundan** gelir: non-premium 4,5 MiB, premium 28 MiB. 512 KiB parçada 9/56 eşzamanlı parça, 3/6 WebSocket bağlantısına dağıtılır. Upload, `upload` fonksiyonunda `downloadRequest({dcId: 'upload', ...})` kuyruğuna girer ([apiFileManager.ts:1186-1191](https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiFileManager.ts#L1186-L1191)); bu kuyruk indirme kuyruklarından ayrıdır, ancak limit aynı `downloadLimit` sabitidir. Premium'da 28 MiB'a çıkan bütçe, WebK'yı bu rapordaki en yüksek in-flight bütçeye sahip istemci yapar (WebA premium 24 MiB). Dikkat: tweb 420'de 60 s'yi aşan bekleme süresini hata sayar; `FLOOD_PREMIUM_WAIT_X` X > 60 ise upload başarısız olur (kod davranışı; sunucunun pratikte X ≤ 60 gönderdiği varsayılır — **varsayım**).

### 4.5 WebA (`weba.telegram.org` — kaynak kapalı, canlı bundle)

WebA kaynak kodu halka açık değil (eski `AjaxCat/TelegramWeb` / `zhukov/webogram` depoları artık mevcut değil/Deprecated); aşağıdakiler 16.12.2026'da indirilen canlı bundle'lardan (`worker-CX4WH0Bt.js`, `index-CIsmt3QM.js`) çıkarılmıştır. Bundle tek satır/minified olduğundan satır yerine dosya + bayt ofseti verilmiştir.

| Özellik | Değer | Kanıt (bundle) |
|---|---|---|
| Upload bağlantısı | `maxConnections = isPremium ? 6 : 3`; her "foreman" bir exported sender (ayrı bağlantı, `getSender(dcId, workerIndex)`) | `worker-CX4WH0Bt.js` `Zc` sınıfı (~446.5k), `cl` (~452.8k), `_borrowExportedSender` (~466k) |
| In-flight bütçe | `maxActiveSize = isPremium ? 6×4 MiB : 3×4 MiB` → **12 MiB / 24 MiB**; foreman başına 1 MiB başlangıç, dinamik 4 MiB'a kadar (`foremanHeapSize=1048576`, `maxForemanHeapSize=4194304`) | `worker-CX4WH0Bt.js` `Hc=4194304`, `Wc={maxActiveSize:3*Hc, maxActiveSizePremium:6*Hc,...}` (~446.2k) |
| Eşzamanlı parça | 512 KiB parçada kararlı durumda 12 MiB/512 KiB = **24** (non-premium, 3 bağlantı × 8) / **48** (premium, 6 × 8); başlangıçta foreman başına 1 MiB → 6/12 parça, teslim hızına göre 4 MiB'a çıkar; 128 KiB'ta 96/192 | aynı `reserveForeman` mantığı: `activeRequestSize + partSize <= maxActiveSize`, foreman başına `canAccept`; `Xc.reportDelivery` ile `maxRequestHeapSize` 1 MiB→4 MiB |
| Parça boyutu | 512 KiB sabit değil: `Qi(size)` → ≤100 MiB: **128 KB**; ≤750 MiB: **256 KB**; ≤2 GB veya ≤4 GB: **512 KB**; üstü "File size too large" | `worker-CX4WH0Bt.js` `function Qi` (~394.0k) |
| Big eşiği | `size > 0xA00000` (10.485.760 B = 10 MiB) → `SaveBigFilePart`, aksi `SaveFilePart` | `cl` (~452.8k) |
| DC | `e.session.dcId` = oturumun ana DC'si; exported sender'lar aynı DC'ye | `cl` (`getSender(e.session.dcId, n, ...)`) |
| Flood | 420 yakalanır; `FLOOD_PREMIUM_WAIT` ise `_updateCallback(new Qc(true))` + `seconds*1000` bekleme, sonra aynı parça tekrar; `UPLOAD_TIMEOUT` 60 sn | `cl` catch bloğu (~453.9k), `sl='UPLOAD_TIMEOUT'` |
| MD5 | Gönderilmez (`md5Checksum:''`) | `cl` dönüşü |
| Limit varsayılanları | `uploadMaxFileparts:[4000,8000]`; 8000 → "4 GB", 4000 → "2 GB" | `index-CIsmt3QM.js` (~248.5k), `extra-ytS8lefV.js` (~178.6k) |

WebA'nın tasarımı "bağlantı başına en fazla 4 MiB in-flight" olarak özetlenebilir: 3/6 bağlantı × 4 MiB = 12/24 MiB (başlangıçta bağlantı başına 1 MiB, yani 6/12 parça; `reportDelivery` ile son 3 saniyedeki teslim hızına göre 4 MiB'a çıkar). Parça boyutu dosya boyutuna göre 128/256/512 KB olarak seçilir; 512 KiB'a yalnızca >750 MiB dosyalarda çıkar. Bu, 128 KB–512 KB aralığında "parça sayısı 4000/8000'i aşmasın" mantığıyla tutarlıdır.

---

## 5. Karşılaştırma tablosu

| İstemci | Upload bağlantısı | Eşzamanlı parça (512 KiB) | Toplam in-flight | Bağlantı başına in-flight | Parça boyutu (tipik) | Big eşiği | Upload DC | MD5 |
|---|---|---|---|---|---|---|---|---|
| **TDLib** | 4 (DC2/4, non-premium, tmp_sessions≤1) / 8 | **8** (4 MiB/512K) | **4 MiB** | ~2 / ~1 parça | 64→512 KiB (boyuta göre) | 10 MiB | ana DC | yok |
| **Android** | 4 / 8 (premium) | **16** (8 MiB/512K) | **8 MiB** | 4 / 2 parça | 128 KB (small) / 512 KB (big) | 10 MiB | ana DC | yok |
| **tdesktop** | 1→8 (adaptif) | 2–16 | **8 MiB** (8×1 MiB) | 2 parça | 32/64/128/256/512 KiB | **30 MiB** | ana DC | ≤30 MiB'da var |
| **iOS** | dosya başına ≤3; hedef başına ≤4 worker | **3** (tek dosya) | **1,5 MiB** (tek dosya) | 3 istek/worker, 4 worker | 512 KiB (big); 16/128/256 KiB (small) | 10 MiB | ana DC | yok |
| **WebK (tweb)** | 3 / 6 (premium) | **9 / 56** | **4,5 / 28 MiB** | 3 / ~9 parça | 64→512 KiB | 10 MiB | base DC | yok |
| **WebA** | 3 / 6 (premium) | **24 / 48** (kararlı; başlangıç 6/12) | **12 / 24 MiB** | 8 parça (4 MiB) | 128/256/512 KB | 10 MiB | ana DC | yok |

**Okuma:** En yüksek ham paralellik WebK premium (56 parça, 28 MiB) ve WebA premium (48 parça, 24 MiB); en düşük iOS (3 parça, 1,5 MiB). TDLib ve Android "sabit bütçe" (4/8 MiB) yaklaşımıyla, tdesktop "oturum başına 1 MiB + adaptif oturum" yaklaşımıyla çalışır. Tüm istemciler upload'ı ana DC'ye yapar ve 512 KiB üstü parça kullanmaz. Hiçbirinde "upload hızı" için doğrudan bir Mbps ayarı yoktur; hız, bütçe/bağlantı sayısı/parça boyutu ve ağ tarafından belirlenir.

---

## 6. "Maksimum upload hızına nasıl ulaşılır?" — protokol/istemci tarafı çıkarımlar

1. **Parça boyutunu 512 KiB yapın** (dosya 2 GB'a yaklaşıyorsa zorunlu; küçük dosyalarda RPC maliyetini azaltmak için 64–128 KiB mantıklı). 512 KiB üstü yasak (`FILE_PART_TOO_BIG`).
2. **Paralel parça sayısını (X) ve ayrı TCP/WS bağlantısı sayısını (Y) birlikte artırın.** Doküman "tunable X, tunable Y" der; resmî istemciler 3–8 bağlantı ve 1,5–28 MiB in-flight kullanır. Kendi istemcinizde 512 KiB × 8–16 parça (4–8 MiB) + 4–8 bağlantı, resmî istemcilerin üst yarısına denk gelir; daha fazlası sunucu/servis sağlayıcı tarafından 420/flood ile karşılanabilir.
3. **Kuyrukları `invokeAfterMsgs` ile bağlamayın; her kuyruğu ayrı oturum/bağlantıya verin.** Aksi halde parça sıraya girer, paralellik kaybolur. Büyük sorguları update/ana RPC trafiğinden ayırın (doküman önerisi).
4. **TDLib kullanıyorsanız tavanı bilin:** 4 MiB in-flight (+8 parça) ve DC 2/4'te non-premium 4 upload oturumu. `session_count` (`tmp_sessions`) > 1 veya Premium, oturum sayısını 8'e çıkarır; ancak 4 MiB bütçesi değişmez. TDLib'de bunu aşan bir ayar yok; daha yüksek in-flight için TDLib'i değiştirmek veya farklı istemci kullanmak gerekir.
5. **Premium:** (a) dosya boyutu sınırını 2.097 GB → 4.194 GB'a çıkarır (8000 parça); (b) upload throttle'ında (`FLOOD_PREMIUM_WAIT_X`) hızlanma sağlar (modalda `upload_premium_speedup_upload`, varsayılan 10×); (c) TDLib'de upload oturum sayısını 8'e çıkarır. Hata dokümana göre ancak "tens of gigabytes" upload sonrası görülür; normal kullanımda görülmez.
6. **`FLOOD_PREMIUM_WAIT_X` doğru işlenmeli:** Parçayı hemen tekrar denemek yerine X saniye bekleyip aynı parçayı tekrar gönderin (tüm resmî istemciler böyle yapar; tweb 60 s üstünde hata verir, TDLib 60 s toplam sınırına takılabilir). Bu sırada diğer parçaların da flood alacağını bekleyin; in-flight'i geçici olarak düşürmek gerekebilir.
7. **Ayrı session kullanırken ana oturum sınırına dikkat:** `tmp_sessions` ana (RPC) oturumları içindir; aşımı `AUTH_KEY_DUPLICATED` ile tüm oturumları öldürür. Dosya transfer oturumları aynı `auth_key_id` üzerinde ayrı `session_id`'dir; yeniden yetkilendirme gerektirmez. PFS açıksa her yeni oturum için yeni geçici auth key gerekir.
8. **DC seçimi:** Upload'ı ev/ana DC'ye yapın (tüm resmî istemciler böyle); dosya o DC'de saklanır. Farklı DC'ye yazmak dosyanın indirilebilirliğini/`dc_id`'sini değiştirir; `FILE_MIGRATE_X` indirme tarafında yönlendirir.
9. **Sıkıştırma:** Zaten sıkıştırılmış dosyalarda gzip denemeyin (TDLib otomatik test eder; oran <0,9 değilse kapatır). Metin/ağırlıklı dosyalarda gzip fayda sağlayabilir; video/foto'da ölçülebilir kazanç yok.
10. **Ağ ve sunucu tarafı:** Aynı bölgedeki DC'ye düşük RTT, yeterli bant genişliği ve çoklu TCP bağlantısı (congestion window toplamı) belirleyicidir. Sunucunun per-hesap/per-bağlantı hız tavanı dokümante edilmemiştir; ölçüm yapmadan "şu Mbps alınır" demek doğru olmaz.
11. **Dosya boyutu >4.194.304.000 B ise** protokol sınırı aşılır; `upload_max_fileparts_premium` varsayılanıyla (8000) mümkün değildir. Daha büyük dosyalar için tek dosya yerine bölme/arşiv veya farklı aktarım yolu (ör. harici link) gerekir; resmî istemci sınırları da bunu yansıtır (Android/iOS/WebA "File size too large").
12. **Streamed upload** yalnızca boyut baştan bilinmiyorsa kullanılmalı; her zaman `saveBigFilePart`, `total_parts=-1` (son parça hariç), son parça boş bile olsa gönderilir. Normal dosyada gereksiz yere streamed yola sapmak `file_total_parts` doğrulamasını ve istemci uyumluluğunu riske atar.

---

## 7. Belirsizlikler / doğrulanamayanlar

1. **Sunucu tarafı hız limiti sayısı yok:** `FLOOD_PREMIUM_WAIT_X`'in hangi eşikte (kaç GB sonra, hangi X ile) tetiklendiği ve premium olmayan hesabın tam throttle oranı dokümante edilmemiştir. "10×" (`upload_premium_speedup_upload=10`) modalda gösterilen bir çarpandır; ölçülmüş bir garantinin kanıtı yoktur.
2. **`upload_max_fileparts_*` canlı değerleri:** 4000/8000, `/api/config` sayfasındaki **varsayılan** neslodan alınmıştır. Sunucunun `help.getAppConfig` ile gönderdiği canlı değerler farklı olabilir; hesap bazlı ölçüm yapılmadı. (WebA bundle'ı da 4000/8000 fallback'ini kullanır; Android `config.uploadMaxFileParts` canlı değerini okur.)
3. **10 MB eşiği vs. tdesktop 30 MiB:** Doküman ">10 MB → saveBigFilePart" der; tdesktop 30 MiB'a kadar `saveFilePart` kullanır; TDLib import yolunda 10–30 MiB arasını `saveFilePart` yapar. Sunucunun `saveFilePart`'ı 30 MiB'a kadar kabul ettiği **dokümante değildir**; gözlemlenen istemci davranışıdır.
4. **TDLib'de 2.097 GB üstü non-premium:** TDLib parça boyutunu premium durumuna göre seçmez; 2.097 GB üstünde 512 KiB ile 4000+ parça gönderir ve `FILE_PARTS_INVALID` sunucudan gelir. TDLib'in bu durumu önceden yakalayıp yakalamadığı (ör. `premium` bilgisiyle) kodda görülmedi; hata yolu vardır.
5. **"Media DC" ile upload oturumları ilişkisi:** Doküman dosya transfer oturumlarını "media DC"lere konumlandırır; resmî istemciler ise upload'ı ana DC'ye ayrı "upload/media" oturumlarıyla yapar. Bu iki ifadenin sunucu tarafındaki tam karşılığı (hangi `media_only` uçlarının upload oturumlarına açık olduğu) doğrulanamadı.
6. **TDLib `setOption` tam listesi:** `setOption` doküman sayfası bu ortamda güvenilir biçimde ayrıştırılamadı; TDLib'de `max_connections` benzeri bir upload ayarı **kodda** bulunamadı. `connection` gibi seçeneklerin bu repoda karşılığı olmadığı görüldü; başka sürümlerde eklenmiş olabilir.
7. **iOS bağlantı sayısı:** `MultiplexedRequestManager` hedef başına 4 worker (bağlantı) ve worker başına 3 istek tanımlar; ancak tek dosya yüklemede `parallelParts=3` olduğundan pratikte en fazla 3 parça uçuşta olur ve kaç worker'ın gerçekten açıldığı çalışma zamanına bağlıdır (3 istek tek worker'a da sığabilir). "Tek dosya için 3 bağlantı" kesin değildir; "en fazla 4 bağlantı, 12 istek" üst sınırdır.
8. **iOS küçük dosya parça boyutu (16 KiB):** `checkState` içindeki 16 KiB dalı, veri tamamı hazır ve ≤10 MiB olduğunda devreye girer; yerel dosya resource'unun her zaman `complete` gelip gelmediğine göre 128 KiB ile 16 KiB arasında değişebilir. Kodun okunmasıyla görülen iki ayrı dal vardır; saha davranışı ölçülmedi.
9. **WebA kaynak kodu kapalı:** Tüm WebA sayıları minified canlı bundle'dan çıkarılmıştır; isimlendirme ve sınır yorumları bundle'daki sabitlere dayanır. Kaynak kod olmadığı için `Uc/Wc` havuzlarının hangi işlemlere tam olarak uygulandığı (upload için `Jc`, download için `qc`) fonksiyon çağrılarından çıkarılmıştır.
10. **Android `UPLOAD_CONNECTIONS_COUNT` ve non-premium 4:** Native sabit 8'dir; non-premium istemci yalnızca 0..3 indekslerini kullanır. Native katmanın 8 bağlantıyı da açıp açmadığı (tembel açılış: `getConnectionByType(..., true)` yalnızca kullanılan indeks için) kodda `getUploadConnection(num, create)` üzerinden ilerler; yani pratikte 4/8.
11. **`session_count` / `tmp_sessions`:** TDLib'de `tmp_sessions > 1` upload oturum sayısını 8'e çıkarır; ancak sunucunun hangi hesaplara `tmp_sessions > 1` verdiği çalışma zamanı config'ine bağlıdır ve bu raporda ölçülmedi.

---

## 8. Kaynaklar

**Resmî dokümanlar (core.telegram.org, 16.12.2026):**
- Uploading and Downloading Files — https://core.telegram.org/api/files (özellikle `#uploading-files`, `#streamed-uploads`, `#resending-existing-files`, `#general-considerations`)
- Client configuration — https://core.telegram.org/api/config (defaults JSON; `#upload-max-fileparts-default`, `#upload-max-fileparts-premium`, `#upload-premium-speedup-upload`, `#upload-premium-speedup-download`, `#upload-premium-speedup-notify-period`) ve https://core.telegram.org/api/config.json
- Error handling — https://core.telegram.org/api/errors ve https://core.telegram.org/api/errors.json
- Telegram Premium — https://core.telegram.org/api/premium (`more_upload`, `faster_download`)
- Working with Different Data Centers — https://core.telegram.org/api/datacenter (`#file-access`, `#parallel-sessions`)
- MTProto transports — https://core.telegram.org/mtproto/mtproto-transports
- MTProto ayrıntılı açıklama — https://core.telegram.org/mtproto/description
- Metot sayfaları: https://core.telegram.org/method/upload.saveFilePart , https://core.telegram.org/method/upload.saveBigFilePart , https://core.telegram.org/method/messages.uploadMedia

**TDLib (`tdlib/td` @ `ba53e6aefe05047ca11c476bfad519c5d580e7d5`):**
- `td/telegram/files/FileUploader.cpp` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.cpp
- `td/telegram/files/FileUploader.h` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploader.h
- `td/telegram/files/PartsManager.h` / `.cpp` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/PartsManager.h
- `td/telegram/files/FileUploadManager.cpp` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileUploadManager.cpp
- `td/telegram/files/FileType.cpp` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileType.cpp
- `td/telegram/files/ResourceManager.cpp`, `ResourceState.h` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/ResourceManager.cpp
- `td/telegram/files/FileManager.cpp` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/files/FileManager.cpp
- `td/telegram/net/NetQueryDispatcher.cpp` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDispatcher.cpp
- `td/telegram/net/SessionMultiProxy.cpp`, `Session.cpp` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/SessionMultiProxy.cpp
- `td/telegram/net/NetQueryDelayer.cpp`, `NetQueryCreator.cpp`, `NetQuery.h` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/net/NetQueryDelayer.cpp
- `td/telegram/ConfigManager.cpp`, `OptionManager.cpp`, `UpdatesManager.cpp`, `AuthManager.cpp` — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/telegram/ConfigManager.cpp
- `td/generate/scheme/td_api.tl` (`preliminaryUploadFile`, `cancelPreliminaryUploadFile`) — https://github.com/tdlib/td/blob/ba53e6aefe05047ca11c476bfad519c5d580e7d5/td/generate/scheme/td_api.tl

**Telegram Desktop (`telegramdesktop/tdesktop` @ `dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3`):**
- `Telegram/SourceFiles/storage/file_upload.cpp` — https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.cpp
- `Telegram/SourceFiles/storage/file_upload.h` — https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/storage/file_upload.h
- `Telegram/SourceFiles/mtproto/facade.h`, `core_types.h`, `mtp_instance.cpp` — https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/mtproto/mtp_instance.cpp
- `Telegram/SourceFiles/data/data_premium_limits.cpp` — https://github.com/telegramdesktop/tdesktop/blob/dfb6feeb3d4fcfd7f956c89ab9b2519ae01eeea3/Telegram/SourceFiles/data/data_premium_limits.cpp

**Android (`DrKLO/Telegram` @ `4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7`):**
- `TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java` — https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileUploadOperation.java
- `TMessagesProj/src/main/java/org/telegram/messenger/FileLoader.java` — https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/messenger/FileLoader.java
- `TMessagesProj/src/main/java/org/telegram/tgnet/ConnectionsManager.java` — https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/tgnet/ConnectionsManager.java
- `TMessagesProj/jni/tgnet/Defines.h`, `Datacenter.cpp`, `ConnectionsManager.cpp` — https://github.com/DrKLO/Telegram/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/jni/tgnet/Defines.h

**iOS (`TelegramMessenger/Telegram-iOS` @ `4334a025cfdfcbf10ed5d98d5f07914797e7c19f`):**
- `submodules/TelegramCore/Sources/Network/MultipartUpload.swift` — https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MultipartUpload.swift
- `submodules/TelegramCore/Sources/Network/MultiplexedRequestManager.swift` — https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/MultiplexedRequestManager.swift
- `submodules/TelegramCore/Sources/Network/Download.swift`, `Network.swift`, `MtProtoKitEngine.swift` — https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/Network/Download.swift
- `submodules/TelegramCore/Sources/TelegramEngine/HistoryImport/TelegramEngineHistoryImport.swift` — https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramCore/Sources/TelegramEngine/HistoryImport/TelegramEngineHistoryImport.swift

**WebK (`morethanwords/tweb` @ `e37907d1a27e39f07743571e68fbf13aa803f7c7`):**
- `src/lib/appManagers/apiFileManager.ts` — https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiFileManager.ts
- `src/lib/appManagers/apiManager.ts` — https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/appManagers/apiManager.ts
- `src/lib/mtproto/dcConfigurator.ts` — https://github.com/morethanwords/tweb/blob/e37907d1a27e39f07743571e68fbf13aa803f7c7/src/lib/mtproto/dcConfigurator.ts

**WebA (canlı bundle, 16.12.2026):**
- `https://weba.telegram.org/assets/index-CIsmt3QM.js` (limit fallback'leri, chunk haritası)
- `https://weba.telegram.org/worker-CX4WH0Bt.js` (upload havuzu, `Qi`, `cl`, flood; minified)
- `https://weba.telegram.org/assets/extra-ytS8lefV.js` (4000→"2 GB", 8000→"4 GB" limit ekranı)
- Eski WebA/Webogram kaynağı: https://github.com/zhukov/webogram (README: "DEPRECATED"; WebK = morethanwords/tweb, WebZ = Ajaxy/telegram-tt)
