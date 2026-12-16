# 03 — Ağ Yolu, Veri Merkezi Seçimi, Sunucu Limitleri ve Hesap Güvenliği

**Araştırma tarihi:** 16 Aralık 2026  
**Kapsam:** Telegram'da bir hesabın ulaşabileceği maksimum upload hızının ağ/DC/sunucu limitleri ve hesap güvenliği ayağı.  
**Birincil kaynaklar:** `core.telegram.org` API dokümanları (canlı `errors.json` layer 227, `config.json` layer 225), Telegram Desktop (`tdesktop`, `dev`), TDLib (`master`), Telegram Android (`Telegram-FOSS-Team` aynası) kaynak kodu, Telegram ToS/FAQ, MTProxy README.  
**İkincil kaynaklar:** Coxxs'un DC analizi (`dev.moe/en/3025`, 2022-05-10, güncelleme 2025-12-29), `check-host.net` ölçüm düğümleri, `ipinfo.io`, GitHub issue/PR raporları (Teldrive, TelegramFileManager, gotd vb.).  
**Ölçüm ortamı notu:** Bu dokümandaki doğrudan ölçümler, ajanın çalıştığı **Sofya, Bulgaristan (AS203380)** makinesinden alınmıştır. "Türkiye'den" ölçümleri `check-host.net`'in **İstanbul** düğümleriyle (tr1: AS211557, tr2: AS44620) yapılmıştır. Tarih/saat: 16 Aralık 2026, ~00:35–00:50 (Europe/Istanbul).

---

## 0. Yönetici özeti (kritik sayılar)

| Bulgu | Değer | Kaynak |
|---|---|---|
| Non-Premium maksimum dosya | **4.000 parça × 512 KiB = 2.097.152.000 bayt** (2.000 MiB ≈ 2,10 GB ondalık; "2 GB") | `api/config` + `api/files` |
| Premium maksimum dosya | **8.000 parça × 512 KiB = 4.194.304.000 bayt** (4.000 MiB ≈ 4,19 GB ondalık; "4 GB") | `api/config`, TDLib `PartsManager.h` |
| Premium upload hız çarpanı | **`upload_premium_speedup_upload = 10`** (x10); download da x10; Premium modalı en fazla **3600 sn**'de bir | `api/config` varsayılanları |
| Türkiye (+90) home DC | **DC4 — Amsterdam** (2022 tablosu); İstanbul'dan en yakın DC'ler DC2/DC4 (~45–57 ms) | dev.moe + kendi ölçümüm |
| En yakın DC RTT'leri (İstanbul) | DC2 **46–52 ms**, DC4 **48–55 ms**, DC1 **139–142 ms**, DC3 **145–200 ms**, DC5 **168–180 ms** | check-host.net |
| `FLOOD_PREMIUM_WAIT_X` eşiği | Resmî doküman: yalnızca **"tens of gigabytes or more"** yüklendikten sonra; kesin eşik yayınlanmıyor | `api/files`, `api/errors` |
| `allow_paid_floodskip` | **Bot yayıncılığı** için: 1000 mesaj/sn'ye kadar, mesaj başına **0,1 Stars**; **dosya upload'ını etkilemez** | `messages.sendMessage/sendMedia` parametre açıklaması, `starsTransaction.floodskip_number` |
| Bot API upload | Bulut: **50 MB** (foto 10 MB); URL ile **5 MB foto / 20 MB diğer**; yerel Bot API sunucusu: **2000 MB** upload, sınırsız download | `core.telegram.org/bots/api`, `bots/faq` |

---

## 1. Telegram veri merkezleri

### 1.1 DC1–DC5: konum, IP, ASN

Telegram'ın resmî API'sinde "5 mantıksal DC" vardır (DC1–DC5); production IP'leri istemci kaynaklarına gömülüdür ve `help.getConfig` → `dc_options` ile sunucudan da gelir. Kaynak koddaki gömülü liste (tdesktop `mtproto/mtproto_dc_options.cpp`; Android `ConnectionsManager.cpp`) ile coğrafi doğrulama (`ipinfo.io`) ve gecikme ölçümleri şu tabloyu verir:

| DC | Şehir / Ülke | ASN | Gömülü IPv4 (port 443) | Gömülü IPv6 (port 443) | Not |
|---|---|---|---|---|---|
| **DC1** | Miami, Florida, ABD | AS59930 Telegram Messenger Inc | `149.154.175.50` | `2001:b28:f23d:f001::a` | Miami'den 0–1 ms |
| **DC2** | Amsterdam, Hollanda | AS62041 Telegram Messenger Inc | `149.154.167.51`, `95.161.76.100` | `2001:67c:4e8:f002::a` | Amsterdam'dan 2–3 ms |
| **DC3** | Miami, Florida, ABD | AS59930 Telegram Messenger Inc | `149.154.175.100` | `2001:b28:f23d:f003::a` | 2022 analizine göre yeni kullanıcı almıyor; eski kullanıcılar DC1'e taşınmış olabilir |
| **DC4** | Amsterdam, Hollanda | AS62041 Telegram Messenger Inc | `149.154.167.91` | `2001:67c:4e8:f004::a` | **+90 Türkiye hesapları burada** (2022 tablosu) |
| **DC5** | Singapur | AS62014 Telegram Messenger Inc | `149.154.171.5` | `2001:b28:f23f:f005::a` | Topluluk kütüphanelerinde ayrıca `91.108.56.100` / `91.108.56.130` de kullanılır; üçü de 443'te yanıt verdi |

- **Test DC'leri** (yalnızca 1–3): tdesktop'ta DC1 `149.154.175.10`, DC2 `149.154.167.40`, DC3 `149.154.175.117`; Android'de DC1 `149.154.175.40`, DC2 `149.154.167.40`, DC3 `149.154.175.117`. Test IPv6: `…:000e`. Test DC4/DC5 gömülü değil. Production ile karıştırılmamalı.
- **Yeni DC / DC6+:** Resmî doküman, istemci kaynakları ve şema 5 mantıksal DC'den söz eder; DC6/DC7 yoktur. (Temmuz 2026 tarihli bir HN yorumu da "5 mantıksal DC" der; bağımsız doğrulama değeri düşük, not olarak burada.) Yeni eklenen şeyler **CDN DC'leri** ve **media-only uçlardır**: `dcOption` bayrakları `ipv6`, `media_only`, `tcpo_only`, `cdn`, `static`, `this_port_only`, `secret`. CDN ayrı bir mekanizmadır (`upload.fileCdnRedirect`, CDN public key'leri) ve upload'ı hızlandırmaz; indirmelerde devreye girer.
- **Portlar:** Gömülü production uçları 443'tür. Sunucu `dc_options` içinde farklı port/secret/`media_only`/`cdn` varyantları döndürebilir; istemci bunları `help.getConfig`'ten almalıdır. Bu yüzden sabit IP listesine değil, runtime `dc_options`'a güvenmek gerekir.
- **"DC3 öldü mü?"** Coxxs'un 2022 analizi (10.000+ numara ile `PHONE_MIGRATE_X` testi) DC3'ün yeni kullanıcı almadığını, mevcut kullanıcıların DC1'e taşındığını öne sürer. Bu **resmî değildir** ve 2026'da durum değişmiş olabilir; DC3 hâlâ gömülü listede ve 443'te yanıt veriyor. Kesin bilgi için `help.getConfig` + `help.getNearestDc` ve `auth.sendCode` denenmelidir.

### 1.2 Home DC nasıl atanır?

Resmî doküman (`api/datacenter`) üç migrasyon hatası tanımlar:

- **`PHONE_MIGRATE_X`**: Numara zaten kayıtlıysa, hesabın bağlı olduğu DC X'tir. İstemci X'e bağlanıp sorguyu tekrarlar. **Mevcut hesabın DC'si esasen telefon numarasının kayıt sırasındaki ülke koduna göre belirlenmiştir.**
- **`NETWORK_MIGRATE_X`**: Numara kayıtlı değilse (yeni kayıt), sunucu **istemcinin IP adresine bakıp en yakın DC'yi** seçer; gerekirse X'e yönlendirir.
- **`USER_MIGRATE_X`**: "Uzun süre alışılmadık bir konumdan iletişim" sonrası sunucu hesabın verisini başka DC'ye taşımaya karar verebilir; eski DC'ye giden sorgular `USER_MIGRATE_X` döner. Yani "DC hiç değişmez" mutlak değildir; ancak **istemci seçemez**, karar sunucudadır.
- Ayrıca `auth.sendCode` dışında `USER_MIGRATE_X` / `NETWORK_MIGRATE_X` örnekleri `api/errors` 303 bölümünde listelenir.

**Telefon kodu → DC tablosu (Coxxs, Mayıs 2022; görsel tablo):** Tabloya göre atama telefon numarasının ülke koduna göredir:

- **DC1 (Miami):** `+1` (ABD, Kanada, Karayipler), Latin Amerika (`+52` Meksika, `+55` Brezilya, `+54` Arjantin, `+56` Şili, `+57` Kolombiya, `+51` Peru vb.), `+64` Yeni Zelanda ve Pasifik adaları.
- **DC2 (Amsterdam):** `+49` Almanya, `+7` Rusya, `+380` Ukrayna, `+375` Belarus, `+373` Moldova, `+374` Ermenistan, `+994` Azerbaycan, `+995` Gürcistan, `+996` Kırgızistan, `+992` Tacikistan, `+993` Türkmenistan, `+964` Irak, `+970` Filistin.
- **DC4 (Amsterdam):** Avrupa'nın büyük kısmı (`+30` Yunanistan, `+31` Hollanda, `+32` Belçika, `+33` Fransa, `+34` İspanya, `+39` İtalya, `+40` Romanya, `+41` İsviçre, `+43` Avusturya, `+44` Birleşik Krallık, `+45` Danimarka, `+46` İsveç, `+47` Norveç, `+48` Polonya, `+358` Finlandiya, `+36` Macaristan, `+420/421` Çekya/Slovakya, `+385/386/387/381/382/389` Balkanlar vb.), **`+90` Türkiye**, `+92` Pakistan, Orta Doğu (`+961` Lübnan, `+962` Ürdün, `+963` Suriye, `+965` Kuveyt, `+966` Suudi Arabistan, `+967` Yemen, `+968` Umman, `+971` BAE, `+972` İsrail, `+973` Bahreyn, `+974` Katar, `+98` İran) ve Afrika (`+20` Mısır, `+212/213/216/218` Kuzey Afrika, `+27` Güney Afrika, `+234` Nijerya, `+254` Kenya vb.).
- **DC5 (Singapur):** `+60` Malezya, `+61` Avustralya, `+62` Endonezya, `+63` Filipinler, `+65` Singapur, `+66` Tayland, `+81` Japonya, `+82` Güney Kore, `+84` Vietnam, `+852` Hong Kong, `+853` Makao, `+855/856` Kamboçya/Laos, `+86` Çin, `+886` Tayvan, `+91` Hindistan, `+93` Afganistan, `+94` Sri Lanka, `+95` Myanmar, `+960` Maldivler, `+975` Bhutan, `+976` Moğolistan, `+977` Nepal.
- **DC3:** Tabloda hiçbir ülke yok; 2022 analizinde yeni kayıt almıyor.

**Türkiye net cevabı:** `+90` → **DC4 (Amsterdam)**. Yani Türkiye'deki normal bir kullanıcının home DC'si hem telefon kodu hem de "en yakın DC" kuralı açısından **DC4**'tür. (Resmî doküman yeni/kayıtsız numarada IP'ye göre en yakın DC'yi, Coxxs'un testleri ise numara ülke koduna göre atamayı gösteriyor; muhtemelen yeni kayıtta IP, mevcut numarada numara belirleyici. Türkiye'den her iki kural da DC4'e çıkar.) Bu tablo 2022'de oluşturulmuş, 2025-12-29'da güncellenmiştir; atama değişmiş olabilir. **Doğrulama yöntemi:** `auth.sendCode` çağrısını bilerek yanlış DC'ye (ör. DC2'ye) gönderip dönen `PHONE_MIGRATE_X`'e bakmak (veya hesabın `help.getNearestDc` cevabındaki `this_dc`). Numara değiştirmek DC'yi değiştirmez (Topluluk: StackOverflow #45896120; Coxxs; `api/datacenter` "user cannot be associated with a different DC by means of the client").

### 1.3 Dosya yükleme hangi DC'ye gider? `FILE_MIGRATE_X` ve media DC'ler

- **Kural:** `upload.saveFilePart`/`saveBigFilePart` hangi DC'ye gönderilirse dosya parçaları orada saklanır. `api/datacenter` (File Access): *"A file saved by a user with upload.saveFilePart will be available for direct download only from the DC where the query was executed."* Dosyanın `dc_id` alanı bunu gösterir; başka DC'den indirilmeye çalışılırsa **`FILE_MIGRATE_X`** (303) döner ve istemci X'e bağlanır.
- **Resmî istemciler yüklemeyi nereye yapar?**
  - **tdesktop:** `storage/file_upload.cpp` yükleme parçalarını `MTP::uploadDcId(index)` ile gönderir; `mtproto/facade.h` yorumu: *"uploading always to the main dc so BareDcId(result) == 0"*. Yani **home DC**. `kBaseUploadDcShift = 0x20`, `kMaxSessionsCount = 8`; aynı ana DC'ye 8 paralel yükleme oturumu açılır.
  - **TDLib:** `FileUploader.cpp` parçaları `DcId::main()` ile, `NetQuery::Type::Upload` olarak yollar; `NetQueryDispatcher` bunu home DC'nin `upload_session_`'ına verir. Bu oturumlar `allow_media_only=false` ile oluşturulur; `DcOptionsSet::find_all_connections` `media_only` uçları `allow_media_only=false` iken atlar. **İndirme** oturumları (`allow_media_only=true`) media-only uçları kullanır.
  - **Android:** `ConnectionsManager.cpp` her DC için `addressesIpv4/Ipv6` (normal) ile `addressesIpv4Download/Ipv6Download` (`media_only` bayraklı `dcOption`'lar) listelerini ayrı tutar.
- **Media DC nedir?** Üretim `dc_options`'ında aynı DC ID için `media_only` bayraklı ek uçlar bulunabilir; bunlar büyük dosya trafiği için ayrılmış uçlardır. `api/files` "General Considerations": büyük sorgular (`upload.getFile`, `upload.saveFilePart`, `upload.getWebFile`) için ayrı oturum/bağlantı kullanılması ve media DC varsa ona gidilmesi önerilir. **Ancak resmî istemci kodunda upload ana DC'ye (media_only olmayan uçlara), download ise media-only uçlara gider.** Yani "upload'ı media DC'ye vererek hızlanma" resmî istemcide yoktur; sunucunun `dc_options`'ına ve istemcinin tercihine bağlı bir ayrıntıdır.
- **Dosya yükleme DC'si seçilebilir mi?** **Hayır.** API'de "şu DC'ye yükle" parametresi yoktur. Yükleme, hesabın home DC'sine gider; dosyanın `dc_id`'si de orası olur. Teorik olarak başka bir DC'ye `auth.exportAuthorization` + `auth.importAuthorization` ile yetkili oturum açıp oraya `saveFilePart` göndermek mümkündür; ancak resmî istemciler bunu yapmaz, `sendMedia` yine home DC üzerinden yürür ve bu desteklenen bir "DC seçme" yolu değildir. **Hesap taşıma** ancak sunucunun `USER_MIGRATE_X` kararıyla olur.
- **Tek dosya birden çok DC'ye paralel dağıtılabilir mi?** Resmî istemcilerde **hayır**: bir dosyanın tüm parçaları aynı DC'ye (home DC) gider; paralellik **aynı DC'ye açılan Y adet ayrı TCP bağlantısı/MTProto oturumu** ve X adet uçuşta parça ile sağlanır (`api/files` "multiple parallel call queues ... Y queues ... separate TCP connections"). Farklı DC'lere dağıtım ancak **farklı hesaplarla** (her hesap kendi home DC'sinde) veya farklı dosyalarla olur. `api/files`'daki "datacenters" ifadesi çoğul olsa da istemci kodu tek DC'ye yükler.
- **Yeniden yüklemeden çoğaltma:** `messages.uploadMedia` ile dosyayı göndermeden yükleyip dönen `MessageMedia`'yı birçok sohbette kullanmak; `inputMediaDocument`/`inputMediaPhoto` ile mevcut medyayı yeniden göndermek (yükleme yok); `noforwards` olmayan medyayı iletmek. Parça ömrü "birkaç dakika – birkaç saat" olduğundan yükleme sonrası `sendMedia`'yı geciktirmemek gerekir.

---

## 2. Ağ yolu: RTT, IPv4/IPv6, proxy, VPS relay, ölçüm

### 2.1 Ölçülen RTT'ler (ICMP ping, ms, 16 Aralık 2026)

| DC | İstanbul tr1 (AS211557) | İstanbul tr2 (AS44620) | Sofya (bg1 / bu makine) | Amsterdam (nl1) | Singapur (sg1) | Miami (us4) |
|---|---|---|---|---|---|---|
| DC1 `149.154.175.50` | 139 | 141–142 | 130–134 | 115–116 | 236 | 0–1 |
| DC2 `149.154.167.51` | 55 | 45–46 | 32–33 | 2–3 | 251–252 | 115 |
| DC3 `149.154.175.100` | 139 | 209–210 | 132–133 | 305–404* | 246–247 | 0–1 |
| DC4 `149.154.167.91` | 57 | 45–48 | 29–33 | 2–3 | 160 | 121–122 |
| DC5 `149.154.171.5` | 170 | 178 | 172–180 | 158 | 2 | 234 |
| `91.108.56.100` (DC5) | 169 | 180 | — | — | — | — |
| `91.108.56.130` (DC5) | 168 | 178 | — | — | — | — |

\* Amsterdam düğümünden DC3'e giden yol anormal (muhtemelen rota/paket kaybı); Miami düğümü DC3'e 0–1 ms veriyor, bu yüzden DC3'ün Miami'de olduğu net. `tr2`'nin DC3'e 210 ms'si de rota kaynaklı görünüyor; `tr1` 139 ms.

**Yorum:**
- **İstanbul'dan en yakın DC: DC2 ve DC4 (Amsterdam), ~45–57 ms.** İkisi aynı şehirdedir; DC4 Türkiye hesaplarının home DC'sidir.
- DC1/DC3 (Miami) ~139–145 ms; DC5 (Singapur) ~168–180 ms. Türkiye'den Singapur'a 170 ms, Miami'ye 140 ms: yani yanlış DC'deyseniz (ör. +86 numaralı DC5 hesabı veya eski bir DC1 hesabı) ağ gecikmesi 3–4 kat artar.
- **ICMP ping DC IP'lerine çalışıyor:** Test edilen tüm production IP'leri (`149.154.175.50`, `.100`, `149.154.167.51`, `.91`, `149.154.171.5`, `91.108.56.100/.130`) ping'e yanıt verdi. Yani `ping`/`mtr`/`traceroute` ile RTT ve kayıp ölçülebilir. TCP 443 connect süreleri de ping ile tutarlı (ör. bu makineden TCP 443: DC2 33 ms, DC4 33 ms, DC1 134 ms, DC3 132 ms, DC5 180 ms).
- **IPv6:** Beş DC'nin de IPv6 ucu vardır ve bu makineden **hepsi 443'te bağlanabildi**. Sofya'dan TCP RTT: DC1 v4 131 / v6 122–132; DC2 v4 33 / v6 30–31; DC3 v4 132 / v6 121–127; DC4 v4 33–35 / v6 30–31; DC5 v4 180 / v6 164–165. IPv6 çoğu yolda 2–15 ms daha iyi. `force_try_ipv6` config bayrağı ve TDLib `prefer_ipv6` seçeneği vardır. Türkiye'deki ISS'nizde IPv6 varsa **hem v4 hem v6 ölçülmeli**; DPI/throttling davranışı aileye göre değişebilir.
- **Nasıl ölçülür (metodoloji):**
  1. `help.getNearestDc` → `country`, `this_dc`, `nearest_dc`; `help.getConfig` → `this_dc`, `dc_options` (gerçek IP/port/`media_only`/`cdn`/`secret` listesi), `force_try_ipv6`.
  2. `ping -c 20 <dc-ip>` ve `mtr -rwzc 50 <dc-ip>`: min/ort/95p RTT, kayıp. ICMP engelli değil (yukarıda); engellenirse TCP 443'e `nc -vz`/`curl --connect-timeout` veya `hping3`/`tcpping` kullanılabilir.
  3. Aynı ölçümü **IPv4 ve IPv6** için ayrı yapmak.
  4. VPS adayına `iperf3 -c <vps>` (TCP ve UDP) ve `iperf3 -R` (indirme); DC'ye doğrudan yüklemeyi VPS üzerinden test etmek: VPS'te TDLib/Telethon/gotd ile bilinen bir test dosyasını `saveBigFilePart` ile 1–5 GB yükleyip MB/s ve `FLOOD_WAIT/FLOOD_PREMIUM_WAIT` sayısını ölçmek.
  5. `ss -tin` ile cwnd/rtt/retrans; `tc qdisc`, `tcp_congestion_control` (BBR), `tcp_rmem/tcp_wmem`; MTU/PMTU (`tracepath`).
  6. `traceroute`/`mtr` ile Türkiye→Amsterdam ve Türkiye→Singapur yollarını kıyaslamak.
- **Veri merkezi IP'leri neden DNS'te değil?** DC IP'leri `help.getConfig`'ten gelir; normal DNS çözümlemesi yoktur. TDLib'in `ConfigManager.cpp`'si, ana DC'ye ulaşılamadığında (`blocked_mode`/`expect_blocking`) **yedek "simple config"** mekanizmasını kullanır: `dc_txt_domain_name` (TDLib'de bu config alanı boşsa varsayılan prod **`apv3.stel.com`**, test `tapv3.stel.com`) için DNS TXT kaydını **DoH** ile (`dns.google/resolve`, `mozilla.cloudflare-dns.com/dns-query`), ayrıca Azure (`tcdnb.azureedge.net/prodv2/config.txt`) ve Firebase uçlarından çeker. Yani "IP'ler engellendi/değişti" durumunda istemci DNS TXT/HTTPS üzerinden taze config alabilir. Bu, ağ engellemelerinde DC IP'lerini sabit ezberlemek yerine config tazelemeyi gerektirir.

### 2.2 Doğrudan bağlantı vs MTProxy vs SOCKS5 vs VPS relay

- **Doğrudan (DC IP:443):** En düşük ek yük. DC'ler `obfuscated` MTProto (ve `tcpo_only`/`secret` uçlar) dinler; tdesktop `ValidateSecret`'e göre secret: 16 bayt (düz), `0xDD`+16 bayt (17 bayt, obfuscated2) veya `0xEE`+16+domain (21+ bayt, Fake-TLS). Doğrudan bağlantıda ISP DPI'ı MTProto'yu tanıyıp throttle edebilir (Türkiye'de operatöre/plana göre değişir; bu araştırmada İstanbul düğümlerinden doğrudan 443 bağlantıları çalıştı ve düşük RTT verdi).
- **MTProxy:** Telegram'ın kendi proxy protokolüdür (`TelegramMessenger/MTProxy` README): `-S <secret>` ile çalışır, `core.telegram.org/getProxySecret` ve `getProxyConfig` ile DC listesini/anahtarı alır, `@MTProxybot` ile kayıt ve `-P` tag'i vardır. Fake-TLS (`ee` secret) DPI'ı atlatmak için yaygındır. **Ek bir hop** ve CPU yükü getirir; tek başına DC'ye giden yolu kısaltmaz. Faydası: ISP Telegram'ı throttle/engelliyorsa veya proxy, DC'ye iyi peering'i olan bir VPS'teyse.
- **SOCKS5 / HTTP proxy:** İstemci tüm TCP'yi proxy üzerinden geçirir; tdesktop proxy tipleri: `Socks5`, `Http`, `Mtproto`, `Web` (WebSocket tabanlı Web proxy bridge). TDLib SOCKS5/HTTP/MTProxy destekler. SOCKS5 şifreleme/DPI gizleme sağlamaz (yalnızca TCP tüneli); TLS/SSH/WireGuard içine sarılırsa DPI atlatır.
- **VPS'i DC'ye yakın koymak (relay / uploader VPS):** Ölçümler bunu doğruluyor: Amsterdam VPS'ten DC2/DC4 **2–3 ms**, Singapur'dan DC5 **2 ms**, Miami'den DC1/DC3 **0–1 ms**, Sofya'dan DC2/DC4 ~30 ms, İstanbul'dan ~45–57 ms. Yani DC'ye 2–3 ms mesafedeki bir VPS, Istanbul'dan giden uzun ve DPI'lı yoldan kurtarır. Üç mimari:
  1. **Uploader VPS (en kontrollü):** Dosya istemciden VPS'e HTTPS/SFTP/rsync ile gider; VPS'te TDLib/Telethon/gotd tabanlı bir yükleyici (home DC'ye 8+ paralel oturum, 512 KiB parça, retry/backoff) upload eder. Müşteri tarafındaki yavaş TCP/DPI ve tek bağlantı sınırı devre dışı kalır; VPS'in DC'ye RTT'si 2–3 ms olduğu için tek akış bile yüksek BDP'de hızlıdır.
  2. **TCP relay (SOCKS5/WireGuard/TLS tünel):** İstemcinin tüm MTProto trafiği VPS üzerinden DC'ye gider. İstemci→VPS arası yine Türkiye çıkışını kullanır; fayda, VPS→DC yolunun kısa ve temiz olması ve DPI'ın tünelli trafiği görmemesidir.
  3. **MTProxy (Fake-TLS) VPS'te:** birden çok istemciyi tek proxy'de toplar; DPI atlatma ve peering avantajı. Proxy'nin kendisi darboğaz olmamalı (worker sayısı, NIC, CPU).
  4. **Sunucu-taraflı URL medya:** `inputMediaDocumentExternal`/`inputMediaPhotoExternal` ile dosyayı halka açık bir URL'de barındırıp Telegram sunucularının indirmesini sağlamak — istemci upload'ı sıfırdır; ancak 2–4 GB için destek/limit belgelenmemiştir (aşağıda §3.6).
- **VPS nerede olmalı?** Home DC'niz DC4/DC2 ise **Amsterdam**; DC5 ise **Singapur**; DC1/DC3 ise **Miami**. Türkiye'deki +90 hesabı için doğru yer Amsterdam'dır. VPS seçerken DC'ye `ping`/`mtr` (2–3 ms hedef), uplink (1 Gbps+), trafik kotası ve `FLOOD` riski değerlendirilmelidir.
- **TCP pencere/BBR:** Tek TCP akışının hızı `cwnd/RTT` ile sınırlıdır; 50 ms RTT'de 1 MB/s için ~50 KB cwnd gerekir. Sunucu tarafı (iletim) ve istemci tarafı `tcp_congestion_control=bbr` + `fq`, yeterli `tcp_rmem/tcp_wmem` ve `SO_SNDBUF` ayarı, paralel bağlantılarla birlikte anlamlıdır. Ölçümde `ss -tin` ile cwnd/retrans izlenmeli; kayıp varsa BBR + daha fazla bağlantı, kayıp yoksa pencere/part pipeline artırılabilir.
- **"Bağlantı başına throughput limiti" iddiası:** Resmî doküman böyle bir limit tanımlamaz; ancak `TelegramFileManager#100` (21 Tem 2026) topluluk raporu, Telegram'ın hızı **MTProto oturumu/bağlantı başına** sınırladığını, tek bağlantıda chunk pipeline artırmanın işe yaramadığını, resmî istemcilerin dosyayı birden çok oturuma bölerek 50–60 MB/s'ye ulaştığını bildirir. Bu, `api/files`'ın "Y paralel kuyruk / ayrı TCP bağlantıları" tavsiyesiyle uyumludur. **Sonuç:** hız için birden çok bağlantı + her bağlantıda makul pipeline (tdesktop 8 oturum × 1 MB uçuşta; TDLib 8 upload oturumu, toplam 4 MB uçuşta) esastır.
- **Türkiye'de ISP throttling/DPI:** Operatöre göre değişir; ölçüm yapmadan genelleme yapılmamalı. Ölçüm: doğrudan DC 443 ile aynı DC'ye VPS üzerinden tünelin hızını karşılaştırın; `mtr`'de kayıp/gecikme sıçraması, `curl`/`iperf3`'te akşam saatlerinde düşüş, DPI şüphesini gösterir. Şüphe varsa: WireGuard/SSH/TLS tüneli, Fake-TLS MTProxy veya doğrudan VPS uploader.

---

## 3. Sunucu tarafı limitler

### 3.1 Maksimum dosya boyutu ve parça sayısı

`core.telegram.org/api/files` ve `api/config` (canlı `config.json` varsayılanları, 16 Ara 2026):

| Parametre | Değer | Anlamı |
|---|---|---|
| `upload_max_fileparts_default` | **4000** | Non-Premium maksimum parça |
| `upload_max_fileparts_premium` | **8000** | Premium maksimum parça |
| Maksimum `part_size` | **524.288 bayt (512 KiB)** | `part_size % 1024 = 0` ve `524288 % part_size = 0` |
| Non-Premium maks. dosya | **2.097.152.000 bayt** (2.000 MiB; ≈2,10 GB ondalık; ≈1,95 GiB) | 4000 × 524288 |
| Premium maks. dosya | **4.194.304.000 bayt** (4.000 MiB; ≈4,19 GB ondalık; ≈3,91 GiB) | 8000 × 524288; TDLib `MAX_FILE_SIZE` ile birebir |

**"2 GB / 4 GB" aslında 2.000 MiB / 4.000 MiB'dir.** Yani 2 GB'lık ondalık bir dosya (2.000.000.000 B) sığar; 2 GiB'lık (2.147.483.648 B) dosya **sığmaz**. Aynı şekilde 4 GiB (4.294.967.296 B) değil, 4.194.304.000 B'ye kadar. TDLib `PartsManager.h`: `MAX_PART_COUNT=4000`, `MAX_PART_COUNT_PREMIUM=8000`, `MAX_PART_SIZE=512 KiB`. tdesktop `file_upload.cpp`: `kDocumentMaxPartsCountDefault = 4000`; parça boyutu dosya boyutuna göre 32 KiB→512 KiB'e çıkar (≤1 MiB: 32K; ≤32 MiB: 64K; ≤375 MiB: 128K; ≤750 MiB: 256K; >: 512K). **En yüksek boyut için 512 KiB parça kullanın** — `api/files` da bunu öneriyor: toplam boyut ancak en büyük parçayla (512 KiB) limite ulaşır.

- **`upload.saveFilePart` vs `upload.saveBigFilePart`:** 10 MB'ın üzerindeki dosyalar için `saveBigFilePart` (doküman); `api/files` eşiği 10 MB; tdesktop'ta `kUseBigFilesFrom = 30 MB` (daha temkinli). `saveBigFilePart` `file_total_parts` ister; `file_id` benzersiz 64-bit; `inputFileBig` kullanılır (MD5 yok). 10 MB altında `saveFilePart` + `inputFile` + `md5_checksum`.
- **`FILE_PART` hataları:** `FILE_PARTS_INVALID` (parça sayısı 1..max dışı), `FILE_PART_INVALID`, `FILE_PART_TOO_BIG` (>512 KiB), `FILE_PART_EMPTY`, `FILE_PART_SIZE_INVALID`, `FILE_PART_SIZE_CHANGED`, `FILE_PART_X_MISSING` (parça kaybolmuş, yeniden gönder), `MD5_CHECKSUM_INVALID`, `FILE_MIGRATE_X`. Parçaların ömrü "birkaç dakika–birkaç saat"; bu yüzden yükleme sonrası `sendMedia` geciktirilmemeli.
- **Streamed upload:** Uzunluk önceden bilinmiyorsa `saveBigFilePart` her zaman kullanılır; son parça dışında `file_total_parts = -1`; akış bitince `ceil(total/part_size)`; gerekirse son boş parça. Sadece video/encoder gibi akışlarda; `inputMediaUploadedPhoto` için kullanılmaz.
- **Paralel pipeline:** `api/files`: "X parça aynı anda uçuşta" (local queue, `invokeAfterMsgs` **değil**) ve "Y ayrı kuyruk, ayrı TCP bağlantısı". **X ve Y ayarlanabilir**; ama `FLOOD_WAIT`/`FLOOD_PREMIUM_WAIT`'e takılmamak için sunucu geri bildirimine göre uyarlanmalı. Resmî istemci değerleri: tdesktop 8 oturum, oturum başına 1 MB uçuşta (`kMaxUploadPerSession=1 MiB`, 250 ms tick); TDLib 8 upload oturumu (DC2/DC4'te non-premium ve `tmp_sessions≤1` ise 4), toplam `MAX_UPLOAD_RESOURCE_LIMIT = 4 MiB` uçuşta. `gotd/td#1904` benzeri uyarlanabilir pencere: başlangıç 4, maksimum 16 uçuşta parça; `FLOOD_WAIT/PREMIUM_WAIT`'te yarıya iner.

### 3.2 Premium hız çarpanı ve `FLOOD_PREMIUM_WAIT_X`

- `upload_premium_speedup_upload = 10`, `upload_premium_speedup_download = 10`; `upload_premium_speedup_notify_period = 3600` sn (varsayılanlar, `api/config`). Açıklama: Premium kullanıcının dosya yükleme hızı **10 kat** artar; modal en fazla saatte bir gösterilir.
- **`FLOOD_PREMIUM_WAIT_X`** (420): `upload.saveFilePart/saveBigFilePart` veya `upload.getFile` sırasında döner; "Hız sınırlandı çünkü hesapta Premium yok; sorguyu X saniye sonra tekrar et." İstemci Premium modalını gösterir; dosya görünürse; `upload_premium_speedup_notify_period`'dan sık göstermez. **Resmî eşik ifadesi: "This error can only be received when the user has uploaded tens of gigabytes or more."** Yani normal kullanımda (birkaç GB) görülmez; onlarca GB yükledikten sonra non-premium hesaplarda devreye girer.
- **Kesin eşik yayınlanmamıştır** (kaç GB, kaç saat, hesap başına mı günlük mü belirsiz). `api/errors.json` açıklaması: "Please wait %d seconds before repeating the action, or purchase a Telegram Premium subscription to remove this rate limit." Uygulama mekanizması: sunucu ilgili parça isteğine `FLOOD_PREMIUM_WAIT_X` döner; istemci X saniye bekleyip **aynı parçayı** tekrar gönderir. tdesktop (`mtp_instance.cpp`) `^FLOOD_PREMIUM_WAIT_(\d+)$` yakalar, isteği `secs*1000+10` ms erteleyip yeniden dener, `nonPremiumDelayed` işaretler ve uploader'ın hız sınıflandırmasında flood gecikmesini saymaz. Telethon gibi kütüphaneler kısa (`≤60 sn`) flood'ları sessizce uyur; `yume-script/bookoasis_assistant#26` gibi projeler bunu ayrıca loglayıp hesap bazlı tespit eder.
- **Topluluk raporları (resmî eşik değil):**
  - `caamer20/Telegram-Drive#154` (29 Tem 2026): ~1,95 GB'lık dosya yüklemesi birkaç dakika sonra `FLOOD_PREMIUM_WAIT caused by upload.saveBigFilePart (value: 15)` ile düşüyor; tek dosya (concurrency=1) ve 3 eşzamanlıda da görülüyor. Bu, eşiğin "tens of GB"tan daha düşük olabildiğini veya hesabın önceki kullanımının etkili olduğunu gösterir; dokümanla çelişkiyi not ediyorum.
  - `xelema/Telegram-Drive-Unlimited#13`: ücretsiz hesaplarda `saveBigFilePart`'ı sırayla (bir önceki onaylanmadan sonrakini göndermeden) yapmanın `FLOOD_PREMIUM_WAIT`'i önlediği; agresif paralel yüklemenin tetiklediği belirtilir.
  - `FallAnge1/DuneMedia#4`: non-premium hesaplarda parça başına `FLOOD_WAIT` 1–2 sn; `FLOOD_PREMIUM_WAIT` ayrı hız limiti. Doğru davranış: dosyayı sıfırdan başlatmamak, aynı parçayı bekleyip tekrar göndermek.
  - `yume-script/bookoasis_assistant#26`: bir hesapta normal ~9,5 MB/s iken `FLOOD_PREMIUM_WAIT` sonrası ~0,8 MB/s; son 10 dakikada 45 sn bekleme.
  - `speech115/telex#132` (31 Tem 2026): çok uzun (77.586 sn ≈ 21,5 saat) `FLOOD_WAIT` gözlemi; bunun method-bazlı limitten çok davranışsal anti-abuse limitine işaret edebileceği tartışması. Uzun flood'lar hesap güvenliği açısından ciddiye alınmalı.
- **Özet:** `FLOOD_PREMIUM_WAIT` bir "saniyede X MB" tavanı değil, **istek bazlı geciktirme**dir. Pratikte hızı 10x düşürebilir; Premium'da bu limit kalkar (x10 çarpan). Non-premium'da agresif X/Y, eşiğe ulaşmayı ve flood'u tetikler; geri çekilme (X'i düşürme, bağlantı sayısını azaltma, global cooldown) gerekir.

### 3.3 Mesaj/medya rate limitleri

- **Kullanıcı hesapları için resmî sayısal mesaj/saniye limiti yayınlanmamıştır.** Belgelendirilen mekanizmalar: `FLOOD_WAIT_X` (420), `SLOWMODE_WAIT_X` (grup yavaş modu), `PEER_FLOOD` (spam raporu), `PHONE_NUMBER_FLOOD` (çok fazla kod isteği), `PHONE_PASSWORD_FLOOD`, `AUTH_KEY_DUPLICATED`, `FLOOD_PREMIUM_WAIT_X`. Hesaplar arası fark, hesap yaşı/geçmişi ve davranışa göre sunucu tarafından belirlenir.
- **Bot API (resmî sayılar, `bots/faq`):** tek sohbette saniyede **1 mesaj** (kısa burst'lere tolerans, sonra 429); grupta dakikada **20 mesaj**; toplu yayında ücretsiz **~30 mesaj/sn**; **ücretli yayın (paid broadcasts)** ile **1000 mesaj/sn**'ye kadar, ücretsiz 30/sn üstündeki her mesaj için **0,1 Stars**. `allow_paid_floodskip` tam olarak budur (aşağıda).
- **Bot API medya limitleri:** bulut API'de multipart upload: foto **10 MB**, diğer **50 MB**; URL ile gönderme: foto **5 MB**, diğer **20 MB**; `getFile` ile indirme **20 MB**. Yerel Bot API sunucusu (`telegram-bot-api`): upload **2000 MB**, download **sınırsız**, yerel dosya yolu/`file://` ve HTTP URL, webhook için 100000 bağlantıya kadar. Yani "50 MB vs 2000 MB" farkı bulut Bot API vs **yerel Bot API sunucusu** farkıdır; yerel sunucu da arka planda MTProto/TDLib kullanır ve dosyayı 2 GB'a kadar alır (4 GB değil).
- **`allow_paid_floodskip` (yeni mekanizma):** `messages.sendMessage`, `messages.sendMedia`, `messages.sendMultiMedia`, `messages.forwardMessages` üzerinde `flags.19` bayrağıdır. Parametre açıklaması (resmî): *"Bots only: if set, allows sending up to 1000 messages per second, ignoring broadcasting limits for a fee of 0.1 Telegram Stars per message. The relevant Stars will be withdrawn from the bot's balance."* `starsTransaction.floodskip_number` alanı: *"This transaction is payment for paid bot broadcasts. Paid broadcasts are only allowed if the allow_paid_floodskip parameter ... is set while trying to broadcast more than 30 messages per second to bot users. The integer value ... indicates the number of billed API calls."* **Dosya yükleme hızıyla hiçbir ilgisi yoktur**; yalnızca botların metin/medya yayıncılığındaki 30/sn sınırını aşmasını sağlar. Karıştırılmaması gereken ayrı bir bayrak olan `allow_paid_stars` ise ücretli mesaj/ücretli medya içindir. `allow_paid_floodskip` mevcut şemada (layer 227) vardır; `layers.md`'de en azından layer 198 sonrası şema dökümlerinde görünür (bu sayfadaki changelog'da eklenme satırı yakalanamadı).
- **Dosya yükleme tarafındaki "rate limit":** resmî olarak mesaj/sn değil, `FLOOD_WAIT_X` / `FLOOD_PREMIUM_WAIT_X` ve parça hatalarıdır. Teldrive kullanıcı raporu (`tgdrive/teldrive#561`): rclone ile 4 transfer, 1 GB chunk, toplam ~5 MB/s, saniyede ~10 `saveBigFilePart` isteği sorunsuz; "günlük 50–100 GB" ve "5 botla 500 GB'a kadar sorun yok" gibi topluluk deneyimleri var (aşağıda §4).

### 3.4 `upload_premium_speedup_upload` ne kadar gerçek?

Resmî config varsayılanı **10**'dur ve dosya upload hızının Premium'da 10 kat arttığı açıkça yazılıdır (`api/config#upload-premium-speedup-upload`, `api/files`). Ancak:
- Telegram Premium **SSS**'inde (`telegram.org/faq_premium`) öne çıkan hız maddesi **"Faster Download Speed"**'dir; "4 GB File Uploads" vardır, "faster upload" diye ayrı bir madde yoktur. API dokümanı ise upload için de `FLOOD_PREMIUM_WAIT_X` ve x10 çarpanı tanımlar.
- Uygulamada bu, "her zaman 10 kat hızlı upload" değil, **non-premium hesap throttle edildiğinde** (onlarca GB sonrası) Premium'un o throttle'ı kaldırması/x10 avantaj sağlaması olarak okunmalıdır. Eşiğin altındayken Premium'un size ek bir hız çarpanı sağladığına dair resmî kanıt yoktur; tersine SSS yalnızca **indirme** hızından söz eder. "Premium alınca upload 10x olur" iddiası **abartılıdır**; doğrusu "Premium, upload hız limitini kaldırır (limit devreye girdiğinde x10'a kadar)".
- Premium'un kesin etkileri: 4 GB dosya (8000 parça), hız limitlerinin kalkması (upload/download), iki katına çıkan limitler (kanal 500→1000, klasör 10→30, hızlı yanıt 100, pin 5→10, biyografi 70→140, caption 1024→4096 vb.; `api/config` + `api/premium`), reklamsız deneyim, story limitleri 10/3 → 3000/700 vb. Premium **DC'yi değiştirmez**, ToS muafiyeti getirmez, bot limitlerini değiştirmez.
- Premium satın alma: resmî istemciler, `@PremiumBot` (`premium_bot_username`), `premium_invoice_slug`, hediye (`payments.getPremiumGiftCodeOptions`), Fragment/Stars; `premium_purchase_blocked` bölgesel kapalıysa alınamaz.

### 3.5 Büyük kanallarda video işleme kuyruğu (`video_processing_pending`)

`api/files` "Video qualities": büyük kanallara gönderilen videolar sunucuda otomatik olarak birden çok kalite/formatta dönüştürülür ve `messageMediaDocument.alt_documents` vektörüne konur (`video_ignore_alt_documents=true` ise istemci yok sayar). Dönüşüm zaman aldığı için `sendMedia/sendMultiMedia` hemen mesaj üretmez; mesaj **zamanlanmış kuyruğa** girer:
- Hemen `updateNewScheduledMessage` gelir; mesajın `video_processing_pending` bayrağı set'tir, `date` = **tahmini dönüşüm tarihi** (planlanan gönderim tarihi değil).
- Yaklaşık o `date`'te `updateNewMessage`/`updateNewChannelMessage` (`from_scheduled` set) ve `updateDeleteScheduledMessages` (scheduled ID ↔ gerçek mesaj ID eşleşmesi `messages`/`sent_messages` aynı indekste) gelir.
- Yani **upload tamamlanmış olsa bile** büyük kanalda video postu gecikebilir; hız ölçümünde "dosya yüklendi" ile "mesaj yayınlandı" ayrılmalıdır. Hangi kanalların "büyük" sayıldığı ve dönüşüm süresi resmî olarak sayısallaştırılmamıştır. Bu, upload hızını doğrudan düşürmez ama uçtan uca "yükleme tamamlanma" süresini uzatır; toplu video arşivlerinde kuyruk/gecikme hesaba katılmalıdır. Küçük/özel sohbetlerde bu kuyruk tetiklenmez.

### 3.6 External URL medya (`inputMediaDocumentExternal` / `inputMediaPhotoExternal`)

- MTProto'da `inputMediaDocumentExternal` / `inputMediaPhotoExternal` "Telegram sunucuları tarafından indirilecek" medyayı URL ile tanımlar (constructor açıklaması: *"Document that will be downloaded by the telegram servers"*). İstemci tarafında upload trafiği yoktur; sunucu URL'yi kendisi çeker. **Ancak `core.telegram.org` dokümanlarında bu yapılar için boyut limiti yazılı değildir (doğrulanamadı).** 2–4 GB dosyalar için güvenilir bir yol olarak sunulmamalıdır; hata olarak `EXTERNAL_URL_INVALID` vardır.
- Bot API'de URL ile gönderme limiti nettir: **foto 5 MB, diğer içerik 20 MB**; multipart'ta 10 MB/50 MB. Yani "URL ile gönder, hiç upload etme" ancak bu küçük limitler içinde çalışır. Büyük dosyada tek gerçek "sıfır upload" yolu, dosyayı DC'ye yakın bir VPS'e yükleyip oradan MTProto ile göndermektir (§2.2), ya da yerel Bot API sunucusuyla 2000 MB'a kadar.

### 3.7 Hızlı yükleme için özet ayar tablosu

| Katman | Öneri |
|---|---|
| Hesap/DC | +90 → DC4 (Amsterdam); farklı DC'deysen yeni hesap (DC4) veya sunucu migrasyonu bekle; DC5/DC1/DC3'te 140–180 ms'e katlan |
| Premium | 4 GB (8000 parça), upload hız limitinin kalkması, indirmede x10; threshold altında ek hız beklemeyin |
| Dosya | 512 KiB parça; >10 MB'da `saveBigFilePart`; son parça küçük olabilir; `file_total_parts` doğru; streamed'da `-1` |
| Paralellik | 6–8 ayrı TCP/MTProto oturumu (home DC); oturum başına 1–4 MB uçuşta parça (X); toplam uçuşta ~4–8 MB; `FLOOD`'ta X'i yarıya indir, bağlantı azalt, global cooldown |
| Ağ | İstanbul→Amsterdam ~45–57 ms; IPv6 varsa dene; BBR+fq; `mtr` ile kayıp kontrolü; VPS Amsterdam'da 2–3 ms |
| VPS relay | Amsterdam VPS + TDLib/gotd uploader; istemci→VPS HTTPS/SFTP; veya WireGuard/TLS tüneli; DPI varsa Fake-TLS MTProxy |
| İzleme | `ss -tin`, `FLOOD_WAIT/PREMIUM_WAIT` sayacı, MB/s, retrans, günlük GB; `help.getConfig`'i tazele |

---

## 4. Hesap güvenliği, ToS ve çoklu hesap

### 4.1 ToS ve spam kuralları

- **ToS (`telegram.org/tos`):** Kayıt olan kullanıcı; spam/scam yapmamayı, şiddeti/illegal pornoyu yaymamayı, çoğu ülkede yasadışı faaliyetleri, **veri kazımayı (scraping)** (Content Licensing & AI Scraping Terms) kabul eder. ToS ayrıca ücretsiz hizmetin "unlimited cloud storage, **2 GB file uploads**, multiple devices" içerdiğini, Premium'un ek hizmetler sunduğunu belirtir. **ToS'ta "birden fazla hesap açamazsınız" diye bir madde yoktur**; yasak, spam/abuse davranışına ve yasadışı içeriğe yöneliktir.
- **Spam FAQ (`telegram.org/faq_spam`):** Kullanıcılar "Report spam" derse mesajlar moderasyona gider; spam kararı verilirse hesap **geçici olarak kısıtlanır** (limited): yalnızca rehberindeki kişilere yazabilir, kendisine yazanlara cevap verebilir. İlk seferde genellikle **birkaç gün**; tekrarında daha uzun, ısrar edilirse **kalıcı** kısıt. Yeni açılan hesaplar, **önceki sahiplerinin faaliyetleri veya sanal/VoIP numara** olmaları nedeniyle hemen kısıtlanabilir. İtiraz: `@SpamBot`.
- **`PEER_FLOOD`** (errors.json): "The current account is spamreported, you cannot execute this action, check @spambot for more info." Bu, hesabın spam raporları nedeniyle eylem yapamaz hale gelmesidir; yükleme yapmak bile engellenebilir.
- **Diğer flood hataları:** `PHONE_NUMBER_FLOOD` (çok fazla doğrulama kodu), `PHONE_PASSWORD_FLOOD` (çok fazla giriş denemesi), `FLOOD_WAIT_X`, `SLOWMODE_WAIT_X`. **`AUTH_KEY_DUPLICATED` (406):** aynı yetkilendirme anahtarıyla ana (non-media) DC'ye paralel birden çok TCP bağlantısı/oturumu açmak bu hatayı tetikler, tüm oturumları sonlandırır ve **yeniden giriş** gerektirir. Media DC'lerdeki dosya transfer oturumları bu kuraldan muaftır. `tmp_sessions` (config / `auth.authorization`) > 1 ise en fazla o kadar paralel ana oturum açılabilir; `≤1` veya yoksa tek ana oturum zorunludur. **Uygulama:** aynı hesapta 8 paralel yükleme yaparken bunlar **media/upload oturumu** olmalı; ana oturumu çoğaltmak hesabı düşürür.

### 4.2 Çoklu oturum (aynı hesap) sınırı

- **Aktif oturum/cihaz sayısı için resmî bir üst sınır belgelenmemiştir.** `account.getAuthorizations` ile oturumlar listelenir, `auth.resetAuthorizations` ile hepsi kapatılabilir. `authorization_autoconfirm_period = 604800` sn (7 gün): onaylanmamış oturum bu süre sonra otomatik onaylanır. `tmp_sessions` geçici oturum sayısıdır; `future_auth_token` ve PFS ayrıntıları `api/auth`/`api/pfs`'tedir.
- MTProto tarafında sınır, "oturum sayısı"ndan çok **aynı auth key ile ana DC'ye paralel bağlantı**dır (`AUTH_KEY_DUPLICATED`). Media DC oturumları (`upload.getFile`/`upload.saveFilePart`) sınırsızca paralelleştirilebilir; `api/datacenter#parallel-sessions` bunu açıkça söyler. `tmp_sessions` > 1 ise PFS zorunludur.
- Yani "aynı hesapta 10 cihaz/oturum" teknik olarak mümkündür ama pratikte flood/anti-spam davranışı ve `PEER_FLOOD` riski belirleyicidir; güvenlik için oturumları `account.getAuthorizations`'dan düzenli kontrol edin, tanımadığınız oturumları kapatın, 2FA açın.

### 4.3 Çoklu hesap ve Teldrive tarzı paralel yükleme

- **Teknik olarak:** Her hesabın kendi home DC'si, kendi flood/rate bütçesi ve kendi `FLOOD_PREMIUM_WAIT` durumu vardır. Aynı anda birden çok hesap (özellikle farklı DC'lerdeki hesaplar) kullanmak, tek hesabın rate limitini aşmadan toplam throughput'u artırır. Teldrive gibi araçlar bunu **bot hesapları** (BotFather ile oluşturulan botlar) ve/veya kullanıcı hesaplarıyla yapar; botun DC'si oluşturan kullanıcınınkiyle aynıdır (topluluk gözlemi). Yüklenen dosyalar bot/hesap adına kanala gönderilir; dosyanın `dc_id`'si o hesabın DC'sidir.
- **ToS açısından:** Çoklu hesap açmak başlı başına yasaklanmamıştır; resmî uygulamalar zaten çoklu hesap destekler. Ancak: (a) hesapları **spam/abuse** için kullanmak yasaktır; (b) her hesap için telefon numarası gerekir; sanal/VoIP numaraları spam filtresine takılabilir; (c) çok sayıda hesap/bot ile flood limitlerini aşmaya çalışmak anti-abuse sistemini tetikleyebilir; (d) **Telegram, üçüncü taraf "depolama" kullanımına resmî destek/garanti vermez**; dosyalar/hesaplar erişilemez hale gelebilir.
- **Teldrive topluluk kanıtları (resmî değil):** `tgdrive/teldrive#561` (Nis 2026): kullanıcı ~1 haftada 120 GB, günlük 10–50 GB, ~5 MB/s, ~10 `saveBigFilePart`/sn; bakımcı (`aZuiZui`): "günde çok yüklersen botların banlanır"; "5 botla 500 GB'a kadar sorun yaşamadım, daha fazlasında flag/block gördüm"; başka kullanıcı 6 botla 50–100 GB/gün soruyor; 13 bot kullanan raporlar var (`#645`). `#645`: Singapur'dan 13 botla upload ~10 MB/s "normal", indirmede timeout sorunları; bakımcı "bot yoksa Premium olmadan hız berbat" diyor. `tgdrive/teldrive` README (Data safety): *"Follow Telegram's terms and API limits. Accounts and stored files can become unavailable; keep independent backups."* Yani Teldrive tarzı kullanım **yaygın ama toleranslı**; ban/erişim kaybı riski gerçek ve yedek şart.
- **Pratik güvenli aralık (topluluk deneyimi, garanti değil):** 3–6 bot/hesap; günlük 50–100 GB muhafazakâr; 500 GB/gün'e kadar 5 botla sorun bildirilmiş; 400–500 GB/gün raporları var; ani sıçramalar, tek IP'den çok sayıda yeni hesap, agresif paralel (32 thread) flood/ban riskini artırır. Yeni hesapları doğrudan büyük yüklemeye sokmak yerine kademeli kullanmak (aşağıda) mantıklıdır ama resmî değildir.

### 4.4 "Hesap ısıtma" (account warming) gerçek mi?

- **Resmî bir "ısıtma" protokolü, eşiği veya dokümantasyonu yoktur.** Telegram Spam FAQ yalnızca numara geçmişi/sanal numara riskine ve spam raporlarına dikkat çeker. "Şu kadar gün şu kadar mesaj atarsan hesap ısınır, sınırsız hız/ban kalkar" iddiaları **abartılı/folklordur**.
- Yine de dolaylı olarak anlamlı olan şeyler: (1) numara itibarı (yeni/sanal numaralar riskli); (2) hesabın yaşı ve düzenli, insani kullanımı; (3) spam raporu almamak (yabancılara toplu mesaj atmamak); (4) tutarlı cihaz/IP/oturum davranışı; (5) ani hacim sıçramalarından kaçınmak. Bunlar "ısıtma" değil, **düşük riskli kullanım**dır ve başarı garantisi yoktur. Yoğun yükleme öncesi birkaç gün normal kullanım, botları kademeli devreye alma ve günlük hacmi artırarak ilerleme toplulukta yaygın bir pratik olsa da bilimsel/resmî dayanağı yoktur.
- **Yanlış güvenlik hissi:** "Isıtılmış hesap" bile `PEER_FLOOD`, `FLOOD_WAIT`, 21 saatlik flood veya `AUTH_KEY_DUPLICATED`'dan muaf değildir. En iyi savunma: düşük eşzamanlılık, geri çekilmeli pipeline, günlük limit, yedek ve ToS'a uygun içerik.

### 4.5 Premium'un güvenlik/limit etkisi

- **Avantaj:** 4 GB dosya, upload throttle'ının kalkması (x10 çarpan), download hız limitlerinin kalkması, iki kat limitler, reklamsız kullanım, story/kanal limitleri. `FLOOD_PREMIUM_WAIT` non-premium'a özgüdür; Premium'da bu hata görülmez.
- **Etkisiz olduğu şeyler:** DC seçimi/ataması, ToS kuralları, spam/`PEER_FLOOD` riski, bot API limitleri, `FLOOD_WAIT`'in genel davranışı, `AUTH_KEY_DUPLICATED`. Premium almak "sınırsız upload hızı" veya "ban dokunulmazlığı" değildir.
- **Satın alma:** `@PremiumBot` / resmî istemci / hediye / Fragment; `premium_purchase_blocked` ise bölgesel olarak kapalı olabilir. Fiyat/plan (aylık/yıllık) bölgeye ve kampanyaya göre değişir; bu araştırmanın kapsamı dışında.

---

## 5. "Maksimum upload hızı" için karar listesi

1. **Hesabın DC'sini öğren:** `help.getNearestDc` → `this_dc`; `help.getConfig` → `this_dc`, `dc_options`. +90 numaralı hesap DC4 (Amsterdam) olmalı; değilse (eski/foreign numara) yeni DC4 hesabı düşün; mevcut hesabı zorla taşıyamazsın.
2. **Ölç:** İstanbul→DC4/DC2 ping ~45–57 ms, kayıp %0 mı? `mtr -rwzc 50 149.154.167.91`. IPv6 varsa ayrı ölç. Doğrudan 443 hızını VPS tüneliyle karşılaştır.
3. **Premium:** 4 GB dosya ve throttle kalkması için; ancak "10x upload" beklentisini eşik altında kurma.
4. **İstemci:** `saveBigFilePart`, 512 KiB parça, 6–8 paralel oturum (home DC), oturum başına 1–4 MB uçuşta; `FLOOD_*`'ta X'i yarıya indir; dosyayı sıfırdan başlatma, aynı parçayı tekrar et.
5. **Ağ:** BBR+fq, yeterli socket buffer; `ss -tin` ile cwnd/retrans; DPI/throttle varsa Amsterdam VPS'te Fake-TLS MTProxy veya WireGuard/TLS tünel; en iyisi VPS üzerinde TDLib/gotd uploader.
6. **Büyük kanal videoları:** `video_processing_pending` gecikmesini hesaba kat; `alt_documents` kuyruğu.
7. **Güvenlik:** Aynı hesapta ana oturumu çoğaltma (`AUTH_KEY_DUPLICATED`); medya oturumlarını paralelleştir; spam raporu almamak için yabancılara toplu mesaj atma; çoklu hesap/bot kullanacaksan günlük hacmi sınırla, yedek tut, `PEER_FLOOD`/`FLOOD_WAIT` loglarını izle.
8. **Bot API kullanacaksan:** 50 MB bulut limiti yerine yerel Bot API (2000 MB) veya doğrudan MTProto/TDLib; URL ile 5/20 MB sınırını unutma; `allow_paid_floodskip` upload değil, bot yayıncılığı içindir.

---

## 6. Belirsizlikler / doğrulanamayanlar

- **Kesin `FLOOD_PREMIUM_WAIT` eşiği** (GB, süre, hesap başına mı günlük mü) resmî değil; "tens of gigabytes or more" ifadesi tek resmî çerçevedir. 1,95 GB'lık dosyada görülmesi (§3.2) dokümanla çelişkiyi gösteriyor; hesap geçmişi/paralellik etkili olabilir.
- **`upload_premium_speedup_upload=10`'un uygulanma biçimi:** "her zaman 10x" mi, "throttle sonrası 10x" mi, yoksa "limit(x10)" mi olduğu sunucu kodunda kapalı; SSS yalnızca indirme hızından söz eder.
- **+90 → DC4 tablosu 2022 tarihlidir**; 2026'da atama değişmiş olabilir. `auth.sendCode` ile `PHONE_MIGRATE_X` testi kesin yöntemdir. `USER_MIGRATE_X` (uzun süreli farklı konum) nedeniyle "DC asla değişmez" de mutlak değil.
- **DC3'ün güncel durumu** (kullanıcı var mı, yeni kayıt alıyor mu) resmî değil; 2022 analizi + 2026 forum yorumu "kullanıcı verisi yok" yönünde, ama doğrulanamadı.
- **Media-only uçların gerçek üretim IP'leri** `help.getConfig`'e bağlı; bu araştırmada auth'lu bir hesap olmadığı için `dc_options` dökümü alınamadı; tdesktop/TDLib kodunun upload'ı ana DC'ye, download'ı media-only uçlara yönlendirdiği kaynak koddan doğrulandı.
- **"Bağlantı başına throughput limiti"** resmî doküman değil, topluluk gözlemi (`TelegramFileManager#100`); resmî tavsiye "Y paralel kuyruk/bağlantı"dır.
- **`inputMediaDocumentExternal` boyut limiti** MTProto dokümanında yok; Bot API URL limiti 5/20 MB'dır. 2–4 GB için URL yöntemi doğrulanamadı.
- **"Hesap ısıtma"** ile ilgili sayısal iddiaların resmî dayanağı yok; topluluk pratiği/folklor olarak işaretlendi.
- **Çoklu hesap sayısı / oturum sayısı üst sınırı** resmî olarak belgelenmemiş; pratikte flood/anti-spam belirler.

---

## 7. Kaynaklar

**Birincil (Telegram resmî):**
- `core.telegram.org/api/datacenter` — DC seçimi, `PHONE/NETWORK/USER_MIGRATE_X`, dosya erişimi, paralel oturumlar, `tmp_sessions`, `AUTH_KEY_DUPLICATED`. https://core.telegram.org/api/datacenter
- `core.telegram.org/api/files` — parça kuralları, `upload_max_fileparts_*`, `FLOOD_PREMIUM_WAIT_X`, streamed upload, video kaliteleri/`video_processing_pending`, media DC notu. https://core.telegram.org/api/files
- `core.telegram.org/api/config` (+ `config.json`, layer 225) — `upload_max_fileparts_default=4000`, `_premium=8000`, `upload_premium_speedup_upload/download=10`, `notify_period=3600`, `small/large_queue_max_active_operations_count=5/2`, diğer limitler. https://core.telegram.org/api/config
- `core.telegram.org/api/errors` (+ `errors.json`, layer 227) — `FILE_MIGRATE_%d`, `FLOOD_WAIT_%d`, `FLOOD_PREMIUM_WAIT_%d`, `PEER_FLOOD`, `FILE_PART_*`, `AUTH_KEY_DUPLICATED`, `PHONE_MIGRATE_%d`. https://core.telegram.org/api/errors
- `core.telegram.org/api/premium` — `more_upload`, `faster_download`, Premium özellikleri. https://core.telegram.org/api/premium
- `core.telegram.org/api/layers` — layer changelog ve şema dökümleri (`allow_paid_floodskip`, `allow_paid_stars`). https://core.telegram.org/api/layers
- `core.telegram.org/method/messages.sendMessage`, `.../messages.sendMedia`, `.../messages.forwardMessages`, `.../messages.sendMultiMedia` — `allow_paid_floodskip` parametre açıklaması. https://core.telegram.org/method/messages.sendMessage
- `core.telegram.org/constructor/starsTransaction` — `floodskip_number` açıklaması. https://core.telegram.org/constructor/starsTransaction
- `core.telegram.org/constructor/inputMediaDocumentExternal`, `.../inputMediaPhotoExternal` — sunucu tarafından indirilen dış medya. https://core.telegram.org/constructor/inputMediaDocumentExternal
- `core.telegram.org/bots/api` — Bot API upload limitleri (10/50 MB, URL 5/20 MB, indirme 20 MB, yerel Bot API 2000 MB). https://core.telegram.org/bots/api
- `core.telegram.org/bots/faq` — bot rate limitleri (1/sn, 20/dk, ~30/sn, paid broadcast 1000/sn, 0,1 Stars), 50 MB upload. https://core.telegram.org/bots/faq
- `telegram.org/tos` — kullanım kuralları, 2 GB upload, scraping yasağı, çoklu cihaz. https://telegram.org/tos
- `telegram.org/faq_spam` — spam kısıtlaması, sanal/VoIP numara riski, @SpamBot. https://telegram.org/faq_spam
- `telegram.org/faq_premium` — "4 GB File Uploads", "Faster Download Speed", 4 GB indirme. https://telegram.org/faq_premium
- `TelegramMessenger/MTProxy` README — proxy secret, `getProxySecret`/`getProxyConfig`, `-S`, `@MTProxybot`. https://github.com/TelegramMessenger/MTProxy

**İstemci kaynak kodu:**
- tdesktop: `Telegram/SourceFiles/mtproto/mtproto_dc_options.cpp` (gömülü DC IP'leri, test DC'leri, secret doğrulama), `mtproto/facade.h` + `mtproto/core_types.h` (`kMaxMediaDcCount=16`, `kBaseUploadDcShift=0x20`, "uploading always to the main dc"), `storage/file_upload.cpp` (`kMaxSessionsCount=8`, `kMaxUploadPerSession=1 MiB`, `kDocumentMaxPartsCountDefault=4000`, parça boyutları), `mtproto/mtp_instance.cpp` (`FLOOD_PREMIUM_WAIT` retry). https://github.com/telegramdesktop/tdesktop
- TDLib: `td/telegram/files/PartsManager.h` (`MAX_PART_COUNT=4000`, `_PREMIUM=8000`, `MAX_PART_SIZE=512 KiB`, `MAX_FILE_SIZE`), `FileUploadManager.cpp` (`MAX_UPLOAD_RESOURCE_LIMIT = 4 MiB`), `FileUploader.cpp` (`DcId::main()`, `saveBigFilePart`/`saveFilePart`), `td/telegram/net/NetQueryDispatcher.cpp` (upload oturum sayıları: DC2/DC4 4, diğerleri 8; premium/tmp_sessions>1 → 8), `DcOptionsSet.cpp` (`media_only` filtresi), `ConnectionCreator.cpp`, `td/telegram/ConfigManager.cpp` (`dc_txt_domain_name`, `apv3.stel.com`, DoH/Azure/Firebase simple config). https://github.com/tdlib/td
- Telegram Android: `TMessagesProj/jni/tgnet/ConnectionsManager.cpp` (gömülü DC IP'leri, test DC'leri, `addressesIpv4Download` ayrımı). https://github.com/Telegram-FOSS-Team/Telegram-FOSS

**Ölçüm / ikincil:**
- `check-host.net` ping/TCP düğümleri (tr1, tr2, bg1, nl1, sg1, us4); `ipinfo.io` ASN/şehir sorguları.
- Coxxs, "Mysteries of Telegram DC", `dev.moe/en/3025` (2022-05-10; güncelleme 2025-12-29) — DC1/DC3 Miami, DC2/DC4 Amsterdam, DC5 Singapur; telefon kodu→DC tablosu (görsel: `https://dev.moe/wp-content/uploads/2022/05/image-14-1003x1024.png`); DC3'ün 2020 sonrası kullanıcı almaması; `PHONE_MIGRATE_X` test yöntemi. https://dev.moe/en/3025
- StackOverflow #45896120 "Telegram data center switch" — yeni kayıt, `nearestDC`, numara değişince DC'nin değişmemesi. https://stackoverflow.com/questions/45896120/telegram-data-center-switch
- `tgdrive/teldrive` #561 ("Safe usage limits ~3TB"), #620 ("Slow upload files?"), #645 ("Stream chunk fetches ... Singapore host"); README "Data safety". https://github.com/tgdrive/teldrive/issues/561
- `caamer20/Telegram-Drive` #154 — 1,95 GB dosyada `FLOOD_PREMIUM_WAIT (15)`. https://github.com/caamer20/Telegram-Drive/issues/154
- `mateof/TelegramFileManager` #100 — bağlantı başına throughput gözlemi, çoklu oturum ile 50–60 MB/s. https://github.com/mateof/TelegramFileManager/pull/100
- `gotd/td` #1904 — uyarlanabilir uçuşta parça penceresi (1/4/16; flood'da yarıya iner). https://github.com/gotd/td/pull/1904
- `xelema/Telegram-Drive-Unlimited` #13 — ücretsiz hesapta sıralı `saveBigFilePart` ile `FLOOD_PREMIUM_WAIT`'ten kaçınma. https://github.com/xelema/Telegram-Drive-Unlimited/pull/13
- `yume-script/bookoasis_assistant` #26 — `FLOOD_PREMIUM_WAIT` tespiti; 9,5 → 0,8 MB/s örneği. https://github.com/yume-script/bookoasis_assistant/pull/26
- `FallAnge1/DuneMedia` #4 — non-premium'da parça başına `FLOOD_WAIT` ve `FLOOD_PREMIUM_WAIT` ayrımı. https://github.com/FallAnge1/DuneMedia/pull/4
- `speech115/telex` #132 — 77.586 sn'lik uzun `FLOOD_WAIT` gözlemi. https://github.com/speech115/telex/issues/132

*Not: Tüm URL'ler 16 Aralık 2026'da erişilmiştir. Topluluk raporları resmî değildir; sayılar hesap/DC/zaman/organizasyona göre değişebilir.*
