# 04 — Saha Verileri, Topluluk Raporları ve Alternatif Yükleme Yöntemleri

**Araştırma tarihi:** 16 Aralık 2026 (veri toplama: 15 Aralık 2026 ~21:30 UTC – 16 Aralık 2026 ~00:50 UTC / İstanbul).
**Kapsam:** Gerçek ölçümler, kullanıcı/geliştirici raporları, resmi istemci gözlemleri, pratik yükleme hilelerinin gerçeklik testi ve ölçüm protokolü.
**Kanıt seviyeleri:** `[ÖLÇÜM]` kontrollü/ölçülebilir veri; `[RAPOR]` kullanıcı, geliştirici veya topluluk beyanı; `[TAHMİN]` kaynaklardan çıkarım; `[DOĞRULANAMADI]` erişilemeyen/teyit edilemeyen iddia.

> **Erişim kısıtı ve yöntem notu.** Bu sunucudan Google, DuckDuckGo (HTML/lite/POST), Brave, Bing (HTML/RSS), Yandex, Startpage, Qwant ve denenen SearXNG örnekleri captcha/429/boş sonuç döndürdü; Reddit'in doğrudan JSON/HTML uçları 403 verdi. Bu yüzden birincil kaynaklar doğrudan çekildi: (1) Reddit içeriği **PullPush API** üzerinden (gönderi + yorum; yorumlarda kısmi zaman aşımı/429), (2) GitHub issue/PR'lar **GitHub HTML sayfaları** ve Search API üzerinden (core API kotası paylaşımlı IP'de doldu), (3) **Sourcegraph** akış API'si, (4) **Hacker News Algolia**, (5) **StackExchange API**, (6) **core.telegram.org**, TDLib/tdl/Teldrive/tlgr/telegram-bot-api depoları. HN'de "telegram upload speed" için konuyla ilgili somut ölçüm bulunamadı; StackExchange'te yalnızca alakasız 1 sonuç çıktı. Aşağıdaki Reddit bağlantıları `reddit.com` üzerinden verilmiştir; içerik PullPush arşivinden okunmuştur.

---

## 1. Yönetici özeti: hangi kaldıraç ne kadar işe yarıyor?

| Yöntem | Hız kazancı | Kanıt | Kısa hüküm |
|---|---|---|---|
| Tek dosyada birden çok parçayı paralel gönderme (aynı bağlantı, in-flight X) | **Çok yüksek**: 2 GiB'ta 4,6 → 48,4 MiB/s (1→10 parça) | `[ÖLÇÜM]` Nekmo; `[ÖLÇÜM]` gotd | En güvenilir, en düşük riskli kaldıraç; Telegram resmi dokümanı da öneriyor |
| Birden çok TCP bağlantısı (Y ayrı kuyruk) | **Yüksek**: 3 MiB/s → 12–14 MiB/s (16 parça/16 bağlantı) | `[ÖLÇÜM]` gotd, `[RAPOR]` Nekmo/Telethon | Aynı hesapta ek kazanç; tavan hesap/sunucu limiti; flood riski artar |
| Kotatogram "Upload speed boost" / çoklu oturum | **Orta–yüksek**: 5 → 20 Mbps; 7 → 42 Mbps | `[RAPOR]` tdesktop #17272 | 4x'e kadar rapor; mekanizma kodda doğrulanamadı |
| Aynı anda birden çok dosya yüklemek | **Karışık**: 2 dosya 10→20 Mbps (2019); albümde 26→5–6 Mbps (2022) | `[RAPOR]` tdesktop #6583, #17272 | Tek bağlantı/tek kuyruk darboğazı varsa artar; sunucu tarafı kısıt ve dosya başına rekabet azaltabilir |
| Tek dosyayı parçalara bölüp ayrı mesajlar | **Yok (doğrudan hız kazancı yok)** | `[TAHMİN]` + `[ÖLÇÜM]` paralel parça mantığı | Yalnızca tek dosya 2/4 GB sınırını aşmak veya farklı istemcilere dağıtmak için; birleştirme yükü ve metadata sorunu |
| `messages.uploadMedia` ile bir kez yükleyip çok sohbete gönderme | **Hız değil, tekrar yüklemeyi önler** | `[RAPOR]` resmi docs; `[RAPOR]` tdl #1316 | Çok hedefli dağıtımda toplam süreyi büyük ölçüde kısaltır |
| Forwarding / kopyalama | **Yükleme trafiği yok** | `[RAPOR]` tdl #941 | Sunucu tarafı; hız mesaj/limitlere bağlı; zamanla 10–20 MB/s → 1–2 MB/s düşebiliyor |
| `messages.getDocumentByHash` (upload by hash) | **Yalnızca dosya sunucuda zaten varsa**: yükleme tamamen atlanır | `[RAPOR]` docs "GIF vb."; `[RAPOR]` tlgr `--dedupe` | Garantisi yok; "hız kazancı" değil, "yükleme atlama" optimizasyonu |
| Harici URL ile gönderme (`inputMediaDocumentExternal` / `inputMediaPhotoExternal`) | **Kullanıcı bandı hiç kullanılmaz; Telegram sunucusu indirir** | `[RAPOR]` docs + RSStT kodu + exteraGram | En büyük pratik hile; URL'nin Telegram tarafından erişilebilir ve doğrudan olması şart; resmi istemci desteği `[DOĞRULANAMADI]` |
| Local Bot API (`--local`) | 2000 MB'a kadar yükleme; standart Bot API sınırlarını aşar | `[RAPOR]` resmi README | Bot hesabıyla; hız artışı garanti değil, sınır avantajı var |
| Teldrive tarzı çoklu hesap/bot havuzu | Ölçülmüş hız verisi yok; istek/limit kapasitesi hesap başına ayrı | `[RAPOR]` Teldrive docs; `[TAHMİN]` | Ölçek için mimari; ban/limit riski ve bakım yükü yüksek |

**Tek cümlelik sonuç:** Tek bir TCP bağlantısında "in-flight bayt / RTT" tavanına takılıyorsanız en büyük ve en güvenli kazanç **paralel parça + birden çok bağlantı**; yüklenen dosya zaten Telegram'da varsa **hash ile atlama**; dosyayı siz değil Telegram indirecekse **harici URL**; çok sohbete dağıtımda **uploadMedia**; çok hesap/bot ise **Teldrive tarzı havuz** (riskli).

---

## 2. Topluluk raporları ve gerçek ölçümler

### 2.1 Kontrollü benchmarklar (en güçlü kanıt)

**Nekmo/telegram-upload resmi benchmark sayfası** `[ÖLÇÜM]` — 600 Mibps sözleşmeli hat, i7-3770K, 20 GiB RAM; chunk boyutu dosya boyutuna göre 128 KiB (<100 MiB), 256 KiB (<750 MiB), 512 KiB (>750 MiB); varsayılan 4 paralel chunk; her dosya için 10 tekrar (2 GiB'da 5 tekrar). Aynı hesap, aynı istemci, yalnızca paralel chunk sayısı değişiyor:

| Dosya | 1 chunk | 2 | 3 | 4 | 8 | 10 |
|---|---|---|---|---|---|---|
| 20 MiB | 2,1 MiB/s | 4,0 | 6,1 | 8,1 | 14,6 | 16,9 |
| 200 MiB | 1,5 MiB/s | 2,8 | 4,4 | 5,7 | 10,9 | 13,4 |
| 2 GiB | 4,6 MiB/s (437,8 sn) | 9,1 | 13,1 | 17,7 | 38,0 | **48,4 MiB/s (42,5 sn)** |

Kaynak: <https://docs.nekmo.org/telegram-upload/upload_benchmark.html> (sayfa başlığı "Telegram Upload 0.1.0 documentation"; benchmark'ın tam tarihi sayfada yok, v0.7.0 sürüm notları Haziran 2023 — `[DOĞRULANAMADI]` tarih). Sonuç: kazanç negatif eksponansiyel; 1→2 parça en büyük sıçrama, 10 parçada hâlâ artıyor. Bu ölçüm **tek bağlantı içinde paralel parça** etkisini gösterir; ayrı TCP bağlantısı değildir (FastTelethon gist'i ayrı sender'lar kullanır).

**gotd/td PR #2008 (2 Aralık 2026)** `[ÖLÇÜM]` — yükleme hızının "in-flight bayt / RTT" olduğunu gösteren en net kaynak. Yazara göre eski varsayılan tek seferde 128 KiB parça gönderiyordu (100 ms RTT'de en fazla ~1 MiB/s) ve küçük dosyalar `WithThreads` olsa bile tek parça gidiyordu. Yeni varsayılan: dosya boyutuna göre paralel parça, 8 MiB'lık in-flight penceresi, 512 KiB parça. Emülasyon (bağlantı başına 8 MiB/s, gecikmeli `tgtest` kümesi):

| Dosya | RTT | Önce (1×128 KiB) | Yeni, 1 bağlantı | Yeni, 4 bağlantı |
|---|---|---|---|---|
| 8 MiB | 30 ms | 2,62 MiB/s | 7,74 | 28,3 |
| 8 MiB | 100 ms | 1,06 | 7,25 | 22,7 |
| 64 MiB | 30 ms | 2,62 | 7,96 | 31,3 |
| 64 MiB | 100 ms | 1,06 | 7,89 | 30,4 |

**Üretim Telegram ölçümü (Avrupa'daki bir sunucudan, tamamlanmayan `saveBigFilePart`, 512 KiB parça):** tek seferde 1 parça ~**3 MiB/s**; tek bağlantı üzerinden 4–16 paralel parça ~**8,5 MiB/s**; 16 parça / 16 bağlantı ~**12–14 MiB/s**; flood wait yok. Yazar "yüklemeleri birkaç multiplexed bağlantıya yaymak ayrı bir değişikliğe bırakıldı" diyor. Ayrıca Android'in `FileUploadOperation` (`maxUploadingKBytes`, `minUploadChunkSizeBig`) davranışına referans veriyor. Kaynak: <https://github.com/gotd/td/pull/2008>.

**gotd/td PR #2011 (3 Aralık 2026)** `[ÖLÇÜM]` — yükleme değil **indirme** ile ilgili ama sınır ayrımı için önemli: yazara göre Telegram, `upload.getFile`'ı hesap başına ~**5 MiB/s** ile sınırlıyor; dosya parçalarını birincil bağlantıdan geçirmek ve tek in-flight tutmak indirmeyi 3,7 MiB/s'te tutuyordu; FileDC + `FilePoolSize` 4/16 ile 40,9/48,1 MiB/s'e çıktı (Premium, 1211 MiB dosya, DC2). Kaynak: <https://github.com/gotd/td/pull/2011>. **Ders:** "hesap başına sınır" yükleme ve indirmede farklı davranır; indirme ölçümlerini yükleme sanmayın.

### 2.2 Reddit raporları (r/Telegram ağırlıklı)

Aşağıdaki sayılar kullanıcı beyanıdır; bağlantı hızı, istemci, konum ve tarih yanında verilmiştir. Çoğu tek seferlik, kontrolsüz gözlemdir `[RAPOR]`.

| Tarih | Başlık / bağlantı | Bildirilen sayı ve koşullar |
|---|---|---|
| 2022-06-21 | [Premium users, what upload speed do you have now?](https://www.reddit.com/r/Telegram/comments/vh7kgj/premium_users_what_upload_speed_do_you_have_now/) | 400 Mbps simetrik, Wi-Fi 5E: "tam hız". 3,8 GB dosya, Desktop 4.0, 150 Mbps uplink: başta **25 Mbps → sonda 55 Mbps**. 1 Gbps uplink'te 3.7.3 Desktop'ta Premium etkisi görülmüyor. 1000/1000 fiber: indirme **20 Mbps**, çoklu dosyada ~100 Mbps, yükleme **maks 120 Mbps** (ortalama daha düşük). 600 Mbps simetrik: Android **30 Mbps**, PC **40 Mbps** |
| 2021-12-12 | [Telegram up/download rates extremelly low](https://www.reddit.com/r/Telegram/comments/rez9g1/telegram_updownload_rates_extremelly_low/) | 8 MB/s beklenen hızda **2 MB/s**; kanala yükleme **~10 Kbps** iken secret chat'te **30–40 Mbps** (şifreli sohbet farklı yol/DC); VPN bölgesi değiştirince "10x" hız iddiası |
| 2017-08-19 | [upload speed very slow](https://www.reddit.com/r/Telegram/comments/6urbj5/upload_speed_very_slow/) | 150 Mbps simetrikte **1 MB/s (8 Mbps)**; kullanıcı sunucu tarafı throttle'a bağlıyor |
| 2026-05-26 | [Any way to fix shitty upload speeds?](https://www.reddit.com/r/Telegram/comments/1to277g/any_way_to_fix_shitty_upload_speeds/) | 1 Gbps bağlantı + Premium ile **8 MB dosya ~3 dakika** (~45 KB/s); Avrupa'daki başka kullanıcı aynı dosyayı saniyelerde yüklüyor |
| 2024-05-14 | [Upload speed limited](https://www.reddit.com/r/Telegram/comments/1crhnab/upload_speed_limited/) | **450 MB için 50 dakika** (~150 KB/s); kullanıcı geçici olduğunu düşünüyor |
| 2022-12-24 | [Telegram Is Slow](https://www.reddit.com/r/Telegram/comments/zudgg7/telegram_is_slow/) | Singapur, Singtel: **1,4 MB fotoğraf 2 dakika**; aynı cihaz başka ağda normal; kullanıcılar ISP'ye özgü sorun diyor |
| 2025-06-25 | [Does Telegram Premium really increased upload speeds 10x?](https://www.reddit.com/r/Telegram/comments/1ljuxhg/does_telegram_premium_really_increased_upload/) | Başlık: Premium'un 10x yükleme hızı vaadinin sorgulanması (yorumlar erişilemedi) `[RAPOR]` |
| 2022-06-23 | [[Meta] Telegram needs to support multi-file-uploads as uploading remains throttled even on premium accounts!](https://www.reddit.com/r/Telegram/comments/vildvl/meta_telegram_needs_to_support_multifileuploads/) | Başlık: Premium'da bile yüklemenin throttle edildiği, çoklu dosya yükleme desteği isteniyor (gövde/yorumlar erişilemedi) `[DOĞRULANAMADI]` |
| 2025-09-04 | [[Meta] Telegram now pause uploads for a few seconds after every 75MB on free accounts](https://www.reddit.com/r/Telegram/comments/1n8isnj/meta_telegram_now_pause_uploads_for_a_few_seconds/) | Başlık: ücretsiz hesaplarda her **75 MB**'ta birkaç saniyelik duraklama iddiası (gövde/yorumlar erişilemedi). Resmi dokümanlarda karşılığı bulunamadı `[DOĞRULANAMADI]` |
| 2022-11-05 | [PRIME SLOW UPLOAD / DOWNLOAD LOL](https://www.reddit.com/r/Telegram/comments/ymxtkg/prime_slow_upload_download_lol/) | Premium'a rağmen yavaşlık şikâyeti `[RAPOR]` |
| 2025-05-20 | [Low upload speed Big video 800mb 720p](https://www.reddit.com/r/Telegram/comments/1kqzhmv/low_upload_speed_big_video_800mb_720p/) | 800 MB video yüklemede düşük hız `[RAPOR]` |

**Yorumlardan çıkan desen:** Aynı ülke/bağlantıda kullanıcıların gördüğü hız 10 KB/s ile 120 Mbps arasında değişiyor; farkın bir kısmı ISP/rota (Singtel örneği), bir kısmı istemci (Desktop vs mobil), bir kısmı da hesap/sunucu tarafı throttle. "Premium aldım, 10x olmadı" en sık şikâyet; buna karşılık 400–1000 Mbps hatta 120 Mbps'e çıkanlar da var `[RAPOR]`.

### 2.3 GitHub issue/PR raporları (geliştirici bağlamıyla)

**Telegram Desktop (tdesktop):**

- **#17272 — "Upload speed boost" (20 Kasım 2021, açık/arşiv):** Kullanıcı, Kotatogram'ın "Upload speed boost" özelliğiyle **20 Mbps** aldığını, TDesktop'ın **5 Mbps**'te kaldığını; 100 Mbps hattı olduğunu gösteriyor. Yorumlarda 80+ Mbps hatta **7 Mbps**; Kotatogram'da **42 Mbps**, TDesktop'ta **26 Mbps**; **5 videosu 100 MB+ albümde ilk video 26 Mbps, ikinci video 5–6 Mbps** raporu var. 2023'te "tdlib'e geçince düzelecek" yorumu. Kaynak: <https://github.com/telegramdesktop/tdesktop/issues/17272> `[RAPOR]`.
- **#6583 — "Network Speed Upload Limitation Removal" (21 Eylül 2019):** 600 Mbps simetrik hatta TDesktop'ta gözlenen maksimum **~20 Mbps**; **2 dosya kuyruğa alınınca 10 Mbps → 20 Mbps** (tek dosyada 10 Mbps). Kaynak: <https://github.com/telegramdesktop/tdesktop/issues/6583> `[RAPOR]`.
- **#5325 — "Switching proxy 'bumps' the upload speed" (30 Ekim 2018, hâlâ açık):** 13,0 MB dosya: normalde **59,90 sn (222,23 KB/s)**, proxy değiştirince **22,54 sn (590,59 KB/s)** — 2,6x. 2024–2026 yorumları: "hâlâ var", "hız bir noktada neredeyse sıfıra düşüyor, proxy değiştirmek düzeltiyor". 2026 tarihli bir yorum (Guidegram adlı araç geliştiricisi) bunu TCP cwnd çöküşü + MTProto oturumunun yeniden kurulmasıyla açıklıyor; bu teknik açıklama bağımsız doğrulanmadı `[RAPOR]`/`[TAHMİN]`. Kaynak: <https://github.com/telegramdesktop/tdesktop/issues/5325>.
- **#24700 — "Download speed is still limited to 10MBps for premium accounts" (24 Haziran 2022, açık):** Premium ile indirme **10 MB/s** (1 Gbps hat); kullanıcılar iOS'un Premium'suz da maksimuma yakın indirdiğini, dosyaların ~80 Mbps, videoların ~25–35 Mbps indiğini bildiriyor. TDesktop geliştiricisi john-preston: farkın sebebi video için kullanılan **StreamedFileDownloader**; dosya indirmeleri video gibi değil. Yorumlarda "API bağlantıları 10 Mbps'te sabit" iddiası (kullanıcı beyanı) ve başka bir kullanıcının TDesktop'ta hattının maksimumuna (~1 Gbps) ulaştığı ekran görüntüsü var. Kasım 2025'te hâlâ "sorun devam ediyor" yorumları. Kaynak: <https://github.com/telegramdesktop/tdesktop/issues/24700> `[RAPOR]`.
- **#30455 — "Upload speed is abysmal" (17 Mart 2026):** İspanya, 500 Mbps hat, Windows 11, TDesktop 6.6.2: **~0,15 MB/s** yükleme/indirme. Mayıs 2026'da Premium kullanıcı da yavaşlığı doğruluyor. Kapatılma gerekçesi: "sunucu tarafı sorunlar ve diğer istemci hataları `bugs.telegram.org`'a aittir". Kaynak: <https://github.com/telegramdesktop/tdesktop/issues/30455> `[RAPOR]`.
- **#27938 — "Uploads randomly halt" (18 Mayıs 2024):** Dosyaların son birkaç MB'ında takılma; retry, VPN, kanal değiştirme fayda etmiyor. Kaynak: <https://github.com/telegramdesktop/tdesktop/issues/27938> `[RAPOR]`.
- **#26557 (23 Temmuz 2023):** TDesktop'un çoklu indirmeleri aynı anda başlattığı, "indirme başına chunk sayısı (sanırım 1)" olduğu notu; eşzamanlılık ayarı isteniyor. Kaynak: <https://github.com/telegramdesktop/tdesktop/issues/26557> `[RAPOR]`.

**TDLib (tdlib/td):**

- **#2073 (1 Ağustos 2022):** 10 MB dosya yüklemede ~200 KB/s ve test DC'sinde sık `FLOOD_WAIT_115`; geliştirici levlam: "FLOOD_WAIT'ler sunucu tarafından döner, kaçınma yolu yok", "test hesapları test DC'de kullanmayın", doğrudan `sendMessage`/`sendMessageAlbum` kullanın, `uploadFile`'ı ayrı çağırmayın. Kaynak: <https://github.com/tdlib/td/issues/2073> `[RAPOR]`.
- **#2863 (27 Nisan 2024):** `upload_max_fileparts_premium` başlığı altında levlam: **"part boyutunu artırmak yükleme hızını düşürür"**; "Telegram dosyaları **4000 MB'a** kadar"; `4194304000 = 4000 × 1024 × 1024`. Yani Premium üst sınırı 8000 parça × 512 KiB = 4000 MiB; ücretsiz 4000 parça × 512 KiB = 2000 MiB. Kaynak: <https://github.com/tdlib/td/issues/2863> `[RAPOR]` + config ile uyumlu `[ÖLÇÜM]`.
- **#3365 (17 Haziran 2025):** TDLib/tdweb (tarayıcı) ile yüklemenin resmi uygulamadan "belirgin şekilde yavaş" olduğu raporu. Kaynak: <https://github.com/tdlib/td/issues/3365> `[RAPOR]`.

**Kütüphaneler ve araçlar:**

- **Telethon #1170 (6 Mayıs 2019):** Paralel parça fikri. `painor`: `create_task` ile indirme "çok çok hızlı" (maks hıza yakın); "çok fazla eşzamanlı görev = flood wait; 4 iyi bir varsayılan; daha çok worker = daha çok hız = daha yüksek flood riski". Lonami: Telethon'un yükleme/indirmesi sade kalacak; çözüm 3. parti **FastTelethon** gist'i. Kaynak: <https://github.com/LonamiWebs/Telethon/issues/1170> ve <https://gist.github.com/painor/7e74de80ae0c819d3e9abcf9989a8dd6> `[RAPOR]`.
- **FastTelethon gist'i (kod):** `ParallelTransferrer`; dosya boyutuna göre bağlantı sayısı (`_get_connection_count`, varsayılan üst sınır 20, 100 MiB üstünde tam sayı), her bağlantı için ayrı `MTProtoSender`, ayrı TCP bağlantısı; yükleme parçaları bağlantılar arasında paylaştırılıyor. `[ÖLÇÜM]` değil, kod incelemesi `[RAPOR]`.
- **telegram-upload #140 (5 Aralık 2021 – 6 Temmuz 2023):** "Kotatogram'ın upload speed boost big'i uygulayın" talebi; Nekmo v0.7.0'da (Haziran 2023) paralel chunk'ları ekliyor; benchmark yukarıda. Kaynak: <https://github.com/Nekmo/telegram-upload/issues/140> `[RAPOR]`.
- **GramJS #517 (9 Nisan 2023):** 10 worker ile 1 GB dosya **40–45 dakika** (~0,4 MB/s); aynı kullanıcı Telethon'da 10 worker ile **en fazla 5 dakika** (~3,3 MB/s). Sebep açıklanmamış. Kaynak: <https://github.com/gram-js/gramjs/issues/517> `[RAPOR]`.
- **tdl #249 (24 Temmuz 2023):** `--pool 4` indirmede çöküyor; tdl ile maks **3,5 MB/s**, TDesktop ile **9–10 MB/s**. Geliştirici iyear: "aşırı büyük thread pool'ları sunucunun bağlantıyı kapatmasına zorlar; Telegram sunucusu istemcinin bağlantı özelliklerine farklı davranıyor olabilir". Kaynak: <https://github.com/iyear/tdl/issues/249> `[RAPOR]`.
- **tdl #1026 (22 Ağustos 2025):** Premium ile önceden **7–8 MB/s** yükleme yaparken güncelleme sonrası "birkaç yüz KB/s"e düşme; başka bir kullanıcı aynı şikâyette. Kaynak: <https://github.com/iyear/tdl/issues/1026> `[RAPOR]`.
- **tdl #941 (8 Mayıs 2025):** Grup mesajlarını JSON'dan başka gruba aktarırken başta **10–20 MB/s**, sonra **1–2 MB/s**'e düşüş. Kaynak: <https://github.com/iyear/tdl/issues/941> `[RAPOR]`.
- **tdl #1316 (22 Temmuz 2026):** Albüm hattı: albümdeki dosyalar **paralel yükleniyor**, her öğe `messages.uploadMedia` ile sunucu referansına çevriliyor, sonra `messages.sendMultiMedia` ile tek grup olarak gönderiliyor; "tek dosya hızını regresyona uğratmadan". Kaynak: <https://github.com/iyear/tdl/pull/1316> `[RAPOR]`.

### 2.4 Resmi istemcilerde pratik gözlem

- **Telegram Desktop:** Tek dosya yüklemede tarihsel olarak yavaş (5–26 Mbps aralığı; #17272, #6583); indirmede video (`StreamedFileDownloader`) dosyadan yavaş (#24700); "proxy değiştirince hız sıçrıyor" (#5325, 2018–2026); 2026'da bazı kullanıcılarda 0,15 MB/s (#30455). Buna karşılık bazı kullanıcılar hattın tamamına yakın hız aldığını bildiriyor (#24700 yorumları). Yani **TDesktop tek başına ne "her zaman 10 Mbps" ne de "her zaman tam hız"**; ağ/rota, sunucu yükü, dosya türü ve sürüme bağlı `[RAPOR]`.
- **Android:** Kullanıcılar "mobil uygulamada hız sınırı yok" diyor; 600 Mbps hatta 30 Mbps (PC 40 Mbps) bildirimi var. gotd PR #2008, Android'in `FileUploadOperation` ile küçük dosyalarda bile paralel parça ve `maxUploadingKBytes`/`minUploadChunkSizeBig` kullandığını belirtiyor — yani Android'in daha hızlı görünmesinin teknik nedeni **paralel yükleme** olabilir `[RAPOR]`/`[TAHMİN]`.
- **iOS:** Kullanıcılar Premium'suz da indirmenin maksimuma yakın olduğunu; TDesktop'un aksine iOS'un hızlı olduğunu bildiriyor (#24700 yorumları). Bağımsız ölçüm yok `[RAPOR]`.
- **Web:** TDLib/tdweb tabanlı tarayıcı istemcilerinde resmi uygulamaya göre belirgin yavaşlık (#3365); WebK/WebA ile ilgili somut hız ölçümü bulunamadı `[DOĞRULANAMADI]`.
- **Premium etkisi:** Resmi config: `upload_max_fileparts_default = 4000`, `upload_max_fileparts_premium = 8000`, `upload_premium_speedup_upload = 10`, `upload_premium_speedup_download = 10` (core.telegram.org/api/config). Yani tasarım gereği Premium, yüklemede **10x hız** ve **2 GB → 4 GB** dosya sınırı vaat ediyor; `FLOOD_PREMIUM_WAIT_X` ise yalnızca "kullanıcı onlarca GB yükledikten sonra" veya Premium'suz hesaplarda görülebiliyor (core.telegram.org/api/files). Reddit'te "Premium 10x getirmedi" şikâyeti yaygın; 120 Mbps'e çıkanlar da var. Premium'un duyuru sayfasında yükleme hızı vaadinin öne çıkmaması kullanıcıları yanıltıyor olabilir `[RAPOR]`.

### 2.5 "Telegram yüklemesi 10 Mbps'de takılıyor" — olası nedenler

Bu şikâyetlerin tek bir nedeni yok; kaynaklara göre ayrım şöyle:

1. **Birim karışıklığı:** 10 MB/s = 80 Mbps. Kullanıcıların "10 Mbps" dediği şey bazen TDesktop'ın gösterdiği 10 MB/s'dir; 10 Mbps = 1,25 MB/s `[TAHMİN]`.
2. **Tek TCP + düşük in-flight / RTT tavanı:** 128 KiB parça, 100 ms RTT'de ~1,3 MiB/s; 512 KiB tek in-flight 100 ms'de ~5,1 MiB/s. gotd PR #2008'in üretim ölçümü tek parçada 3 MiB/s, 4–16 paralel parçada 8,5 MiB/s `[ÖLÇÜM]`.
3. **İstemci/kütüphane varsayılanı:** Telethon'un sade yüklemesi, GramJS'in worker sıkıntısı, TDesktop'ın tek dosya davranışı; API'de "10 Mbps sabit" iddiaları kullanıcı beyanı `[RAPOR]`.
4. **Hesap/sunucu tarafı hız kısıtı:** `FLOOD_PREMIUM_WAIT_X` mekanizması, Premium'suz hesapta hız sınırı; "tens of GB" eşiği resmi dokümanda var; 75 MB'da duraklama iddiası ise doğrulanamadı `[RAPOR]`/`[DOĞRULANAMADI]`.
5. **ISP/rota/DC:** Singapur Singtel vakası, "VPN ile 10x" iddiası, TDesktop #5325'te proxy değiştirince hızın sıçraması; farklı DC'ye farklı RTT/kayıp `[RAPOR]`.
6. **Sunucu yükü / geçici arıza:** Downdetector'a atıfla açılan #30455, 2026 yorumları; bölgesel yavaşlama `[RAPOR]`.
7. **İstemci hatası/tıkanma:** #27938 son MB'larda takılma; #24700 video streamed downloader farkı `[RAPOR]`.
8. **Test DC / flood:** TDLib #2073 test DC'sinde 200 KB/s ve 4 dakikalık flood'lar; üretimle karıştırılmamalı `[RAPOR]`.
9. **Proxy/MTProxy:** Proxy zinciri tek bağlantı/tek çekirdek darboğazı yaratabilir; #5325'te proxy'nin kendisi değil, oturum yenileme tetikleyicisi suçlanıyor `[RAPOR]`/`[TAHMİN]`.

---

## 3. Pratik yöntemlerin gerçeklik testi

### (a) Paralel parça / çoklu TCP bağlantısı — **EVET, en etkili yöntem**
- **Resmi dayanak:** core.telegram.org/api/files, yükleme kuyruğunda "X parça aynı anda kaydedilsin" ve "Y adet paralel çağrı kuyruğu ayrı TCP bağlantılarına bağlansın; X ve Y ayarlanarak maksimum performans elde edilir" diyor. `part_size` 512 KiB öneriliyor `[RAPOR]` (resmi doküman).
- **Ölçüm:** Nekmo 2 GiB: 1→10 paralel parça 4,6→48,4 MiB/s (10,6x). gotd: tek parça 3 MiB/s → 4–16 parça/1 bağlantı 8,5 MiB/s → 16 parça/16 bağlantı 12–14 MiB/s (4–4,7x) `[ÖLÇÜM]`.
- **Maliyet/risk:** Daha fazla bağlantı = daha yüksek flood/429 riski (Telethon #1170, Nekmo notları, tdl #249); CPU ve bellek artar; çok agresif bağlantı sayısı sunucu tarafından kapatılabilir (tdl #249). Aşırıya kaçmadan (4–8 bağlantı, 8–16 in-flight) başlanmalı.
- **Hüküm:** Tek başına en yüksek getirili, en düşük riskli kaldıraç.

### (b) Çoklu istemci / çoklu oturum — **KISMEN; ölçülmemiş, dolaylı kanıt**
- Aynı hesapta aynı anda TDesktop + telefon veya iki API oturumu birden yükleyebilir; her oturum kendi TCP bağlantılarını açar. Bu, (a)'daki paralel bağlantı etkisini istemci değiştirmeden elde etmenin bir yolu olabilir `[TAHMİN]`.
- Dolaylı kanıt: tdesktop #6583'te 2 dosya aynı anda kuyruğa alınınca hız 10→20 Mbps; Kotatogram boost 5→20 Mbps; proxy değiştirme 222→590 KB/s. Ancak bunlar aynı istemcide farklı mekanizmalar `[RAPOR]`.
- **Risk:** Aynı hesapta eşzamanlı çoklu oturum/istek flood limitlerini tetikleyebilir; "hesap başına" rate limitler paylaşılır. Teldrive dokümanı rate limitin "her Telegram hesabı için ayrı" olduğunu, botların ayrı bütçesi olduğunu söylüyor; yani aynı hesapta çok oturum **bütçeyi çoğaltmaz** `[RAPOR]`.
- **Hüküm:** Ölçümle test edilmeli; tek hesapta (a)'nın yerine geçmez, onu tamamlar. Farklı hesaplar (bkz. i) ayrı bütçe demektir.

### (c) Büyük dosyayı bölme / albüm / birden çok mesaj — **HIZ KAZANCI YOK; yalnızca sınır/dağıtım çözümü**
- Tek dosya içinde parçaları paralelleştirmek (a) varken dosyayı parçalara bölmek, her parçayı ayrı dosya yapmak dosya başına ek yükleme/oturum maliyeti ve sonunda birleştirme yükü getirir; indirme tarafında tek dosya kolaylığı kaybolur `[TAHMİN]`.
- **Albüm:** `sendMultiMedia` en fazla 10 öğe (resmi docs). tdl #1316 albümde dosyaları paralel yükleyip `uploadMedia` + `sendMultiMedia` kullanıyor — yani albüm, dosyalar arası paralelliği zaten doğal olarak sağlıyor. Ancak tdesktop #17272'de bir kullanıcı 5 videoluk albümde hızın 26→5–6 Mbps'e düştüğünü bildiriyor → albüm tek başına hız garantisi değil `[RAPOR]`.
- **Birden çok mesaj:** #6583'te 2 dosya aynı anda 2x hız (2019); ama Reddit'te 2022 "multi-file uploads throttled" başlığı ve #17272 albüm gözlemi bunun tutarlı olmadığını gösteriyor. Sunucu/hesap limiti devreye girince ek dosya fayda etmez `[RAPOR]`.
- **Hüküm:** 2 GB/4 GB aşımı veya çok hedefli dağıtım dışında dosya bölmeyin; albümü, dosya başına paralel parça ile birlikte kullanın.

### (d) `messages.uploadMedia` ile yeniden yüklemeden çoklu sohbete gönderme — **EVET (toplam süre için), hız değil**
- Resmi docs: `messages.uploadMedia` medyayı sohbete göndermeden yükler, `MessageMedia` döndürür; bu nesne "dosyayı her seferinde yeniden yüklemeden birden çok sohbete göndermek" için kullanılır. Ayrıca `noforwards` olmayan medya, mevcut photo/document'dan üretilen `inputMediaPhoto`/`inputMediaDocument` ile yeniden yüklenmeden gönderilebilir; `FILE_REFERENCE_EXPIRED`/`INVALID` durumunda `file_reference` yenilenir.
- Uygulama: tdl #1316 albüm öğelerini `uploadMedia` ile sunucu referansına çeviriyor; `tlgr` `--no-send` ile yükleyip yeniden kullanılabilir file id basıyor.
- **Hüküm:** Aynı dosyayı N sohbete dağıtacaksanız zorunlu optimizasyon; tek sohbet için hız kazancı yok. `noforwards` kısıtına dikkat.

### (e) Forwarding — **YÜKLEME YOK; hız "anlık" ama sınırlı**
- `messages.forwardMessages` dosyayı yeniden yükletmez; sunucu mesajı taşır. `noforwards` korumalı içerikte çalışmaz; korumasız içerikte `inputMediaDocument`/`inputMediaPhoto` ile kopyalama da mümkün (resmi docs).
- **Saha:** tdl #941'de grup mesajlarını aktarırken hız 10–20 MB/s'den 1–2 MB/s'e düşüyor; yani "forward hızlıdır" mutlak değil; API rate limitleri ve sunucu işlemleri devreye girer `[RAPOR]`.
- **Hüküm:** Aynı içeriği zaten Telegram'da olan bir yerden başka yere taşımak için en hızlı ve bant-dostu yol; ilk yükleme hızına etkisi yok. Koruma (`noforwards`) ve mesaj linki kısıtları kontrol edilmeli.

### (f) "Upload by hash" (`messages.getDocumentByHash`) — **NİŞ; "bedava hız" değil**
- Resmi docs: "GIF gibi bazı doküman türleri için" SHA-256 + mime + boyut ile sunucuda arama; bulunursa `Document` döner; bulunmazsa yükleme yine gerekir. Sayfa "Uploading by hash" başlığı altında bunu açıkça sınırlı tutuyor: <https://core.telegram.org/api/files>.
- **Uygulama kanıtı:** `tlgr` CLI'da `--dedupe` seçeneği: "Ask the server for the file by hash and skip the upload"; `_dedupe_media()` SHA-256 hesaplayıp `GetDocumentByHashRequest` atıyor, `DocumentEmpty`/hata halinde `None` dönüp normal yüklemeye düşüyor: <https://github.com/tlgrcli/tlgr> (`tlgr/ops/media.py`). Ayrıca `tellomi/Telegram-iOS` fork'unda "Probe getDocumentByHash before uploading GIF, document, and short video" ve "kill switch" issue'ları görüldü (Sourcegraph/GitHub arama) — deneysel, üretim garantisi değil `[RAPOR]`.
- **Sınırlar:** Hash eşleşmesi yalnızca dosya zaten Telegram'a yüklenmişse işe yarar; her dosya türünde çalıştığı doğrulanamadı; dönen `Document`'ın kullanılabilmesi için erişim hakkı/`file_reference` gerekir; sunucu maliyeti düşük olsa da yükleme öncesi ek bir RPC'dir `[DOĞRULANAMADI]`.
- **Hüküm:** Tekrar eden arşivlerde (aynı dosya birden çok kez) yükleme süresini sıfıra indirebilir; genel "maksimum upload hızı" stratejisi değil, dedupe optimizasyonu. Büyük dosyalarda SHA-256 hesaplama maliyeti disk/CPU'ya eklenir.

### (g) Harici URL ile gönderme (`inputMediaDocumentExternal` / `inputMediaPhotoExternal`) — **EN GÜÇLÜ "HİLE"; ama koşullu**
- **Ne yapar:** `inputMediaDocumentExternal` = "Telegram sunucuları tarafından indirilecek doküman"; `url` alanı "dokümanın URL'si". `inputMediaPhotoExternal` = "belirtilen URL kullanılarak sunucu tarafından yüklenecek yeni fotoğraf". Yani baytlar sizin cihazınızdan değil, **Telegram'ın sunucularından** gelir; sizin uplink'iniz kullanılmaz. Kaynak: <https://core.telegram.org/constructor/inputMediaDocumentExternal>, <https://core.telegram.org/constructor/inputMediaPhotoExternal>.
- **Kullanıcı hesabıyla çalışır mı?** `messages.sendMedia` ve `messages.sendMultiMedia` `InputMedia` alır; bu iki constructor da `InputMedia`'dır. Hata listesinde `EXTERNAL_URL_INVALID` ("External URL invalid") var: <https://core.telegram.org/method/messages.sendMedia>. Telethon'da `InputMediaPhotoExternal`/`InputMediaDocumentExternal` doğrudan kullanılabiliyor; albümde kullanımı 2022'de PR #3792 ile düzeltilmiş (`MediaInvalidError` öncesi): <https://github.com/LonamiWebs/Telethon/pull/3792>. 2023'te ise "list of links" `send_file` ile `MediaInvalidError` raporu var: <https://github.com/LonamiWebs/Telethon/issues/4262> — yani her istemci/kullanım biçimi sorunsuz değil.
- **Gerçek kullanım:** RSS-to-Telegram-Bot, 20 MiB üstü medyayı (`MEDIA_MAX_SIZE = 20971520`) `InputMediaDocumentExternal` / `InputMediaPhotoExternal` ile gönderiyor; `ExternalMediaFetchFailedErrors` yakalayıp sunucu değiştirme/fallback yapıyor: <https://github.com/Rongronggg9/RSS-to-Telegram-Bot/issues/191> ve `src/parsing/medium.py`. Bu, Bot API'nin 20 MB indirme sınırını aşmanın saha kanıtı `[RAPOR]`.
- **İstemci desteği:** Sourcegraph'ta `inputMediaDocumentExternal` için bulunan istemci örnekleri: RSS-to-Telegram-Bot (Telethon) ve **exteraGram** (üçüncü parti Android fork; `SendMessagesHelper.java` içinde `TL_inputMediaDocumentExternal` işleniyor). Resmi Telegram Desktop/Android/iOS'un "Send by URL" UI'ı sunduğuna dair kanıt bulunamadı `[DOĞRULANAMADI]`. "Send by URL" özelliği resmi istemcilerde varsa bile belgelenmiş bir API akışı olarak doğrulanamadı.
- **Boyut/sınır:** Constructor sayfalarında açık bir boyut sınırı yazmıyor `[DOĞRULANAMADI]`; pratikte Telegram'ın URL'den indirme süresi, sunucu tarafı fetch hataları, URL'nin doğrudan (redirect/HTML/login olmadan) ve Telegram DC'lerinden erişilebilir olması, içerik türü (fotoğraf vs doküman), albüm kuralları (10 öğe) ve hesap limitleri belirleyici. URL sahibi sizseniz **kendi sunucunuzdan Telegram'a yükleme** yaparsınız; bu, ev/ofis uplink'i darboğazını ortadan kaldırır ama VPS'in bant genişliği ve Telegram'ın indirme hızıyla sınırlıdır `[TAHMİN]`.
- **Riskler:** `EXTERNAL_URL_INVALID`; Telegram'ın URL'yi indirememesi (403, yavaş kaynak, range desteklemeyen sunucu, sertifika); içerik tarayıcı/bot engeli; kötüye kullanım ve yasal/ToS riskleri; URL'nin dışarıya açık olması (gizlilik); kalıcılık için URL'nin yükleme tamamlanana kadar ayakta kalması. Medya `uploadMedia` ile referanslanıp sonra silinebilir mi? `ttl_seconds` alanı var; ayrıntılar `[DOĞRULANAMADI]`.
- **Hüküm:** Dosya zaten hızlı bir sunucuda/URL'de duruyorsa, kullanıcı hattından bağımsız en yüksek "etkin" hız; ancak resmi istemci UI'ı ve genel kullanılabilirlik açısından kırılgan. Kritik üretim için önce küçük testlerle doğrulanmalı.

### (h) Local Bot API server (`telegram-bot-api --local`) — **SINIR AVANTAJI; hız sihri değil**
- Resmi README: `--local` ile: indirme boyut sınırı yok; **2000 MB'a kadar yükleme**; yerel dosya yolu ve `file://` şeması ile yükleme; webhook için HTTP URL/yerel IP/serbest port; `getFile` mutlak yerel yol dönebilir. Kaynak: <https://github.com/tdlib/telegram-bot-api>.
- Standart bulut Bot API: `getFile` ile indirme **20 MB**'a kadar (botapi docs); gönderme tarafında bilinen sınır 50 MB'tır; local mod bunu 2000 MB'a çıkarır `[RAPOR]` (standart 50 MB, pratikte belgelenmiş Bot API davranışı; local README'nin "2000 MB" ifadesiyle tutarlı).
- **Hız:** Local sunucu, bot hesabı adına MTProto konuşur; yükleme yine sizin makinenizin uplink'inden çıkar. Kazanç: (1) 50 MB üstü dosya, (2) `file://` ile diskten okuma, (3) bot API rate limitlerinin bir kısmından kurtulma (yerel sunucu MTProto limitlerine tabidir), (4) büyük dosya indirmede 20 MB sınırının kalkması. Hız artışı garanti değil; bot hesabı yükleme limitleri (flood, 2000 MB) geçerli `[RAPOR]`/`[TAHMİN]`.
- **Hüküm:** Bot tabanlı arşiv/dağıtım için standart Bot API'ye göre belirgin üstün; kullanıcı hesabı senaryosunda doğrudan ilgisi yok.

### (i) Teldrive tarzı çoklu hesap/bot havuzu — **ÖLÇEK MİMARİSİ; hız için dolambaçlı ve riskli**
- **Güncel durum:** `teldrive/teldrive` GitHub adresi artık "Config files for my GitHub profile" deposu; proje `tgdrive/teldrive` ve dokümanlar <https://tgdrive.github.io/teldrive/> altında. README: "Telegram-backed file storage with a web interface, an HTTP API, and rclone integration"; veri güvenliği: "Follow Telegram's terms and API limits. Accounts and stored files can become unavailable; keep independent backups." `[RAPOR]`.
- **Yapılandırma:** `telegram.upload-threads: 8` (geçerli aralık **1–32**; "Yalnızca verim ve Telegram hatalarını ölçtükten sonra artırın"); `rate-limit: true`, `rate-interval: 50ms`, `rate-burst: 10`; "limit her Telegram hesabı için ayrıdır; kullanıcı hesabı ve her bot kendi bütçesine sahiptir, bu yüzden bot eklemek istek kapasitesi ekler". İndirmede `download-bots`, `download-client-pool`, `download-read-parallel: 4`. Ayrıca "Storage channels", "Telegram bots", "Tasks", şifreleme, PostgreSQL metadata. Kaynak: <https://tgdrive.github.io/teldrive/configuration/telegram>, <https://tgdrive.github.io/teldrive/using/uploads> `[RAPOR]`.
- **Hız kazancı:** Teldrive'ın yükleme için ölçülmüş hız verisi bulunamadı `[DOĞRULANAMADI]`. Paralel thread'ler (8) ve çoklu bot/hesap, (a)+(b)'nin ürün ölçeğindeki karşılığıdır; tek hesapta (a) ile alınacak hızın ötesine, **farklı hesaplara bölerek** çıkılabilir. Ancak her hesap kendi 2/4 GB dosya sınırına, flood limitlerine ve ban riskine tabidir; hesap havuzu yönetimi (oturum, token, kota) ciddi operasyon yükü getirir `[TAHMİN]`.
- **Risk:** Çoklu hesap/bot ile yüksek hacimli depolama, Telegram ToS ve anti-abuse sistemleriyle çatışabilir; kurucu dokümanı dahi "hesaplar ve dosyalar kullanılamaz hale gelebilir" uyarısı veriyor; ban durumunda veri kaybı. Ayrıca bot hesaplarının dosya boyutu sınırı kullanıcı hesabıyla aynı mı, ayrıntı `[DOĞRULANAMADI]`.
- **Hüküm:** Kişisel tek hesap maksimum hızı için gereksiz; çok yüksek hacimli arşiv/dağıtım için mimari bir seçenek, fakat hız garantisi değil ve hukuki/operasyonel riski en yüksek yöntem.

---

## 4. Ölçüm / benchmark protokolü (kendi ortamınızda)

Amaç: "Telegram'da maksimum upload hızı"nı **ölçülebilir, tekrarlanabilir ve darboğazı gösteren** bir deneye dönüştürmek. Aşağıdaki protokol, bu araştırmadaki Nekmo/gotd ölçümlerinin mantığını tek hesap için pratiğe çevirir.

### 4.1 Kontrollü değişkenler
- **Ağ:** Kablolu Ethernet; Wi-Fi kapalı; VPN/proxy kapalı (ayrı bir "rota" koşulu olarak sonra test edilir); arka planda indirme/yayın/oyun yok. `speedtest-cli` veya `iperf3` ile ISP uplink'i ölçülür; sonuçlar not edilir.
- **Dosya:** `/dev/urandom` ile üretilmiş **sıkıştırılamaz** veri; boyut matrisi: 8 MiB, 64 MiB, 256 MiB, 1 GiB, 2 GiB (Premium'da 4 GiB sınırı). Aynı dosya her tekrarda yeni `file_id` ile yüklenir (dedupe etkisi yok; `saveBigFilePart` yeni id).
- **İstemci:** Aynı makinede en az 3 istemci: TDesktop (resmi), bir TDLib tabanlı araç (tdl/gotd), bir MTProto kütüphanesi (Telethon + FastTelethon / benzeri paralel yükleyici). Sürüm numaraları kaydedilir.
- **Hesap:** Premium / ücretsiz ayrı ölçülür; hesabın son 24 saatte yüklediği toplam GB not edilir (FLOOD_PREMIUM_WAIT eşiği için).
- **Zaman:** Aynı saat diliminde, en az 3 farklı gün/saat; sunucu yoğunluğu değişebilir.

### 4.2 Ölçüm noktaları ve araçlar
- **Duvarsaati:** İlk `saveFilePart`/`saveBigFilePart` çağrısından önce `date +%s.%N`; son `sendMedia`/`sendMultiMedia` yanıtından sonra bitiş. Hız = dosya baytı / süre; hem **MB/s** (10^6) hem **MiB/s** (2^20) ve **Mbps** (×8) raporlanır; uygulama içi göstergeden bağımsız doğrulanır.
- **Ağ:** `sar -n DEV 1`, `nload -t 1000`, `iftop -i eth0`, `ip -s link`, `tc -s qdisc show dev eth0`; 1 saniyelik örneklerle tepe ve ortalama. `ss -tin` ile bağlantı sayısı, `cwnd`, `rtt`, `retrans`, `bytes_acked`; `ss -tnp` ile hangi IP/port'a kaç TCP bağlantısı açıldığı (DC IP tespiti). `mtr -rwzc 20 <dc-ip>` ve `ping -c 20 <dc-ip>` ile RTT/kayıp. İsteğe bağlı `tcpdump -i eth0 -w test.pcap` (MTProto şifreli; paket boyutu/zamanlama analizi).
- **CPU/disk:** `pidstat -u -d 1`, `iostat -x 1`, `top -b -n 1`; dosya okuma hızı `dd if=test.bin of=/dev/null bs=1M` ile doğrulanır; CPU şifreleme doygunluğu not edilir.
- **Hata günlüğü:** `FLOOD_WAIT_X`, `FLOOD_PREMIUM_WAIT_X`, `429`, `FILE_PART_*`, kopma/yeniden bağlanma sayısı; istemci loglarından zaman damgalarıyla çıkarılır.

### 4.3 Deney matrisi (değişkenler)
| Değişken | Test edilecek değerler |
|---|---|
| Paralel in-flight parça (X) | 1, 2, 4, 8, 16 |
| Part boyutu | 128, 256, 512 KiB (512 önerilen; 512 KiB'ın altı protokol yükünü artırır) |
| Ayrı TCP bağlantısı (Y) | 1, 2, 4, 8 (FastTelethon/tdl/gotd ayarları) |
| Eşzamanlı dosya | 1, 2, 4 |
| İstemci | TDesktop, Android, iOS, TDLib/tdl, gotd, Telethon+paralel |
| Rota | Doğrudan; VPN (Amsterdam/Frankfurt/Miami/Singapur); SOCKS5; MTProxy |
| Dosya türü | Doküman vs video (streamable) vs albüm |
| Hesap | Ücretsiz vs Premium; taze hesap vs yoğun kullanılmış |
| Zaman | Saat/gün; 3 tekrar, ilk tur ısınma |

### 4.4 Analiz ve darboğaz kararı
1. **Beklenen tavan:** `throughput ≈ in-flight bayt / RTT` (gotd PR #2008). Örnek: 512 KiB & 60 ms → ~8,5 MiB/s (tek in-flight); 128 KiB & 100 ms → ~1,28 MiB/s. 4 bağlantıda teorik tavan 4×; pratikte CPU, TCP ve sunucu belirler.
2. **Hız ölçümü ISP'nin altında mı?** Speedtest/iperf3 yavaşsa sorun ağ/ISP; Telegram'a özel değil.
3. **Aynı ağda TDesktop/Android hızlı, kütüphane yavaş mı?** İstemci/kütüphane: tek bağlantı, in-flight=1, 128 KiB parça, seri kuyruk. (a) ve (b) uygulanır.
4. **Bağlantı sayısı artınca hız doğrusal artıyor mu?** Evet → BDP/per-connection tavanı; hayır → hesap/sunucu limiti veya CPU/disk.
5. **FLOOD_WAIT/429 artıyor mu?** Bağlantı/parça sayısını düşür; flood sürelerini logla; Premium ile aynı testi tekrarla.
6. **Farklı rota (VPN/başka şehir) düzeltiyor mu?** ISP/rota/DC yolu; `mtr` ile RTT/kayıp; farklı gün/saat denenir.
7. **Aynı ağda farklı dosya türleri farklı mı?** Video/streamable ise indirme tarafındaki streamed downloader benzeri davranış; albüm/çoklu dosya etkisi test edilir.
8. **Zaman içinde düşüş var mı?** 1 GiB tek dosyada 5–10 saniyelik pencerelerde hız ölçülür; "75 MB'ta duraklama" iddiası bu şekilde sınanır. Düşüş + FLOOD → throttle; düşüş ama FLOOD yok → TCP cwnd çöküşü/rota.
9. **CPU/disk doygun mu?** `pidstat`/`iostat`: %100 CPU (şifreleme) veya disk; yükleme öncesi `dd` ile doğrula.
10. **Raporlama:** Her koşul için en az 5 tekrar; ilk turu at; medyan + min–max; ortalama MB/s, tepe MB/s, süre, FLOOD sayısı, bağlantı/parça sayısı, DC IP, RTT. Ham çıktılar (sar/ss/log) saklanır.

### 4.5 Hızlı ölçüm şablonu
```
Tarih/Saat:            ISP:            Uplink (iperf3):      RTT (DC):      DC IP:
İstemci/Sürüm:         Hesap: ücretsiz/Premium   Son 24s yükleme:      Dosya: ad, boyut, tür
Bağlantı sayısı:       Part boyutu:    In-flight:            Eşzamanlı dosya:
Süre (sn):             Ortalama MB/s:  Tepe MB/s (1 sn):     Mbps:
FLOOD/429:             cwnd/rtt (ss):  CPU %, disk:          Not:
```

---

## 5. Çelişkiler, boşluklar ve doğrulanamayanlar

- **75 MB'da duraklama (r/Telegram, Eylül 2025):** Yalnızca başlık erişilebildi; gövde/yorumlar PullPush 429/zaman aşımı nedeniyle alınamadı. Resmi dokümanlarda böyle bir mekanizma yok; `FLOOD_PREMIUM_WAIT_X` "onlarca GB" sonrası diyor. Doğrulanması için kontrollü 1 GiB testi gerekir `[DOĞRULANAMADI]`.
- **"Çoklu dosya throttle" (r/Telegram, Haziran 2022) vs "2 dosya 2x hız" (tdesktop #6583, 2019):** Aynı olgu farklı tarihlerde zıt raporlanıyor; bağlantı/hesap koşulları farklı olabilir. Net bir yasa yok `[RAPOR]`.
- **"API 10 Mbps'te sabit" iddiası:** Bir kullanıcı yorumu (#24700, Kasım 2025); resmi bir belge bulunamadı. Gotd ölçümleri üretimde 12–14 MiB/s yükleme gösteriyor; yani evrensel bir 10 Mbps tavanı yok `[RAPOR]`/`[DOĞRULANAMADI]`.
- **Kotatogram "Upload speed boost" mekanizması:** Kaynak kodda doğrulanamadı (Sourcegraph sorguları zaman aşımına düştü); etkisi 4x'e kadar rapor edilmiş `[DOĞRULANAMADI]`; muhtemelen ek bağlantı/paralel parça `[TAHMİN]`.
- **Harici URL boyut sınırı:** Constructor sayfalarında sayı yok; Telegram'ın fetch davranışına ve hesap limitlerine bağlı `[DOĞRULANAMADI]`.
- **`getDocumentByHash` kapsamı:** Resmi docs "GIF gibi bazı türler" diyor; tlgr ve fork denemeleri genel dokümanlarda da denendiğini gösteriyor; başarı oranı ve tür kapsamı ölçülmedi `[DOĞRULANAMADI]`.
- **Teldrive hız ölçümü:** Projenin yayınlanmış yükleme benchmark'ı bulunamadı; `upload-threads` varsayılan 8 yalnızca yapılandırma örneği `[RAPOR]`.
- **Resmi istemcilerde "Send by URL":** TDesktop/Android/iOS'ta kullanıcıya açık bir URL ile gönderme özelliği doğrulanamadı; yalnızca üçüncü parti exteraGram ve Telethon tabanlı botlarda kod kanıtı var `[DOĞRULANAMADI]`.
- **Kaynak erişimi:** Arama motorları, Reddit doğrudan erişimi ve GitHub core API'si (paylaşımlı IP kotası) kısıtlıydı; bu nedenle bazı Reddit yorumları ve issue yorumları eksik olabilir. Tüm sayılar yukarıda koşullarıyla verilmiştir; birincil ölçüm için 4. bölümdeki protokol uygulanmalıdır.

---

## 6. Kaynaklar

**Resmi Telegram / TDLib**
- core.telegram.org/api/files — yükleme, part kuralları, X/Y kuyrukları, `FLOOD_PREMIUM_WAIT_X`, `uploadMedia`, resend, upload by hash: <https://core.telegram.org/api/files>
- core.telegram.org/api/config — `upload_max_fileparts_default/premium` (4000/8000), `upload_premium_speedup_upload/download` (10/10), `upload_premium_speedup_notify_period` (3600): <https://core.telegram.org/api/config>
- core.telegram.org/api/premium, /api/errors: <https://core.telegram.org/api/premium>, <https://core.telegram.org/api/errors>
- messages.sendMedia (EXTERNAL_URL_INVALID): <https://core.telegram.org/method/messages.sendMedia>
- inputMediaDocumentExternal / inputMediaPhotoExternal: <https://core.telegram.org/constructor/inputMediaDocumentExternal>, <https://core.telegram.org/constructor/inputMediaPhotoExternal>
- messages.getDocumentByHash: <https://core.telegram.org/method/messages.getDocumentByHash>
- telegram-bot-api (`--local`, 2000 MB): <https://github.com/tdlib/telegram-bot-api>
- Bot API (getFile 20 MB): <https://core.telegram.org/bots/api>

**Ölçümler / benchmarklar**
- Nekmo upload benchmark: <https://docs.nekmo.org/telegram-upload/upload_benchmark.html>
- gotd/td PR #2008 (8 MiB in-flight; üretim 3 → 8,5 → 12–14 MiB/s): <https://github.com/gotd/td/pull/2008>
- gotd/td PR #2011 (indirme; `upload.getFile` ~5 MiB/s/hesap): <https://github.com/gotd/td/pull/2011>

**GitHub issue/PR**
- tdesktop: [#17272](https://github.com/telegramdesktop/tdesktop/issues/17272), [#6583](https://github.com/telegramdesktop/tdesktop/issues/6583), [#5325](https://github.com/telegramdesktop/tdesktop/issues/5325), [#24700](https://github.com/telegramdesktop/tdesktop/issues/24700), [#30455](https://github.com/telegramdesktop/tdesktop/issues/30455), [#27938](https://github.com/telegramdesktop/tdesktop/issues/27938), [#26557](https://github.com/telegramdesktop/tdesktop/issues/26557)
- tdlib/td: [#2073](https://github.com/tdlib/td/issues/2073), [#2863](https://github.com/tdlib/td/issues/2863), [#3365](https://github.com/tdlib/td/issues/3365)
- Telethon: [#1062](https://github.com/LonamiWebs/Telethon/issues/1062), [#1170](https://github.com/LonamiWebs/Telethon/issues/1170), [PR #3792](https://github.com/LonamiWebs/Telethon/pull/3792), [#4262](https://github.com/LonamiWebs/Telethon/issues/4262)
- GramJS: [#517](https://github.com/gram-js/gramjs/issues/517)
- tdl: [#249](https://github.com/iyear/tdl/issues/249), [#1026](https://github.com/iyear/tdl/issues/1026), [#941](https://github.com/iyear/tdl/issues/941), [PR #1316](https://github.com/iyear/tdl/pull/1316)
- telegram-upload: [#140](https://github.com/Nekmo/telegram-upload/issues/140)
- FastTelethon gist: <https://gist.github.com/painor/7e74de80ae0c819d3e9abcf9989a8dd6>

**Alternatif yöntemler / araçlar**
- RSS-to-Telegram-Bot (harici URL ile >20 MiB medya): <https://github.com/Rongronggg9/RSS-to-Telegram-Bot/issues/191>; kod: `src/parsing/medium.py` (ham: <https://raw.githubusercontent.com/Rongronggg9/RSS-to-Telegram-Bot/master/src/parsing/medium.py>)
- tlgr (`--dedupe` / getDocumentByHash; `--connections`, `--part-size`): <https://github.com/tlgrcli/tlgr>
- Sourcegraph çapraz kod araması (`inputMediaDocumentExternal`): <https://sourcegraph.com/search?q=context:global+inputMediaDocumentExternal>
- Teldrive güncel dokümanlar: <https://tgdrive.github.io/teldrive/>; Telegram ayarları: <https://tgdrive.github.io/teldrive/configuration/telegram>; yüklemeler: <https://tgdrive.github.io/teldrive/using/uploads>; README: <https://github.com/divyam234/teldrive>
- Eski `teldrive/teldrive` adresi (artık profil deposu): <https://github.com/teldrive/teldrive>

**Reddit (r/Telegram; içerik PullPush arşivi üzerinden okundu)**
- [Premium users, what upload speed do you have now?](https://www.reddit.com/r/Telegram/comments/vh7kgj/premium_users_what_upload_speed_do_you_have_now/)
- [Telegram up/download rates extremelly low](https://www.reddit.com/r/Telegram/comments/rez9g1/telegram_updownload_rates_extremelly_low/)
- [upload speed very slow](https://www.reddit.com/r/Telegram/comments/6urbj5/upload_speed_very_slow/)
- [Any way to fix shitty upload speeds?](https://www.reddit.com/r/Telegram/comments/1to277g/any_way_to_fix_shitty_upload_speeds/)
- [Upload speed limited](https://www.reddit.com/r/Telegram/comments/1crhnab/upload_speed_limited/)
- [Telegram Is Slow](https://www.reddit.com/r/Telegram/comments/zudgg7/telegram_is_slow/)
- [Does Telegram Premium really increased upload speeds 10x?](https://www.reddit.com/r/Telegram/comments/1ljuxhg/does_telegram_premium_really_increased_upload/)
- [[Meta] Telegram needs to support multi-file-uploads…](https://www.reddit.com/r/Telegram/comments/vildvl/meta_telegram_needs_to_support_multifileuploads/)
- [[Meta] Telegram now pause uploads… every 75MB…](https://www.reddit.com/r/Telegram/comments/1n8isnj/meta_telegram_now_pause_uploads_for_a_few_seconds/)
- [PRIME SLOW UPLOAD / DOWNLOAD LOL](https://www.reddit.com/r/Telegram/comments/ymxtkg/prime_slow_upload_download_lol/)
- [Low upload speed Big video 800mb 720p](https://www.reddit.com/r/Telegram/comments/1kqzhmv/low_upload_speed_big_video_800mb_720p/)
- Arşiv uçları: `https://api.pullpush.io/reddit/search/submission/?...`, `.../comment/?link_id=...`
