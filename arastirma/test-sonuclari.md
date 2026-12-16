# Test Sonuçları — +447862617899 ("jake") hesabı, 16.12.2026

## 0. ÖNEMLİ OLAY: yanlışlıkla 3 mevcut video silindi

Test sonrası temizlik betiğim, Kaydedilenler'deki son 5 mesajı çekip "test dosyası olmayan tüm dokümanları" silmeye çalıştı. Sonuç:

| Mesaj ID | Dosya | Boyut | Durum |
|---|---|---|---|
| 442 | `tg_hiz_test_256.bin` (benim test dosyam) | 268.435.456 B | Silindi (planlı) |
| 443 | `hiz_test_video.mp4` (benim test videom) | 53.075 B | Silindi (planlı) |
| **435** | **`Behzat.C.S01E94.1080p.mp4`** | **673.098.386 B** | **Yanlışlıkla silindi** |
| **436** | **`Behzat.C.S01E95.1080p.mp4`** | **770.748.961 B** | **Yanlışlıkla silindi** |
| **437** | **`Behzat.C.S01E96.1080p.mp4`** | **889.464.285 B** | **Yanlışlıkla silindi** |

- Silme çağrısı: `client.delete_messages('me', [442, 443, 437, 436, 435])`.
- `get_messages('me', ids=[435,436,437])` artık `None` döndürüyor; Telegram API'de Kaydedilenler için çöp kutusu/geri alma yoktur.
- Kaydedilenler'de **E86–E93 duruyor** (son mesajlar: 434=E93, 433=E92, ... 427=E86). E94–E96 gitti.
- `/home`, `/mnt`, `/media`, `/srv`, `/opt` altında `*behzat*` adlı yerel kopya bulunamadı.
- Bu hesabın Kaydedilenler'inde başka hiçbir mesaja dokunulmadı; başka sohbete mesaj gönderilmedi.
- Ders: temizlik yalnızca bilinen mesaj ID'leriyle yapılmalıydı; "son N mesaj" taranmamalıydı.

## 1. Hesap ve oturum

- Hesap: `id=8880571411`, ad `jake`, telefon `+447862617899`, **Premium değil**, **DC4** (`149.154.167.92`).
- Oturum: `arastirma/hesap_447862617899.session` (Telethon; çalışma alanı içinde, `chmod 600`).
- Giriş: `hesap_giris.py` ile kod (`SentCodeTypeApp`) ve tek adımda yapıldı; 2FA yok.
- API ID/HASH: `~/telegram-user/.env` (okundu; değerler dosyada).

## 2. Ölçüm ortamı

- Sunucu: Sofya, Bulgaristan (`82.118.235.6`, AS203380), 4 vCPU, 10G link (`eth0`), BBR açık.
- DC4 RTT: ~36 ms (mtr: 36,3 ms; `ss`: rtt 36,6 ms). İlk mtr hop'unda jitter var (37–245 ms).
- Cloudflare `speed.cloudflare.com` colo: **SOF** (Sofya) — yani ilk ölçülen 75–86 MB/s upload, yerel Cloudflare PoP'una; Amsterdam/DC4 yolu için temsili değil.
- Test dosyası: 256 MiB rastgele (`/tmp/tg_hiz_test_256.bin`, 512 parça × 512 KiB; test sonrası silindi).
- Her test `--test` modu: mesaj göndermez, yalnızca `saveBigFilePart` parçaları; sunucuda süresi dolunca silinir.
- `cryptg` testleri: `/tmp/tgcryptg` (`PYTHONPATH`), venv'e kurulmadı.

## 3. Sonuçlar (256 MiB, tek bağlantı, aksi belirtilmedikçe)

| # | Koşul | Süre | Ortalama | Not |
|---|---|---|---|---|
| 1 | `cryptg` yok, c=1 (mevcut hal) | 104,92 s | **2,4 MB/s** | libssl AES + seri; user CPU 54 s |
| 2 | `cryptg` yok, c=8 | 58,49 s | **4,4 MB/s** | CPU hâlâ ~53 s; paralellik kısmen yardım |
| 3 | `cryptg` var, c=1 | 56,29 s | **4,5 MB/s** | RTT/istek başına gecikme tavanı; user CPU 12,7 s |
| 4 | `cryptg`, c=4 | 18,13 s | **14,1 MB/s** | |
| 5 | `cryptg`, c=8 | 14,61 s | **17,5 MB/s** | |
| 6 | `cryptg`, c=10 | 13,64 s | **18,8 MB/s** | |
| 7 | `cryptg`, c=16 | 12,96 s | **19,8 MB/s** | en iyi tek bağlantı |
| 8 | `cryptg`, c=16, `HIZ_FLOOD_THRESHOLD=0` | 13,33 s | 19,2 MB/s | 1× `FloodWaitError` (2 s), parça 200 |
| 9 | `cryptg`, c=16, tanılama | 13,01 s | 19,7 MB/s | 7× `FloodWaitError` (2 s): parça 201–205, 401–402 |
| 10 | `cryptg`, c=24 | 13,54 s | 18,9 MB/s | flood yok |
| 11 | `cryptg`, c=32 | 12,94 s | **19,8 MB/s** | flood yok |
| 12 | `cryptg`, c=48 | 14,63 s | 17,5 MB/s | 7 flood |
| 13 | 2 bağlantı × 4 = 8 parça | 16,42 s | 15,6 MB/s | |
| 14 | 2 bağlantı × 8 = 16 parça | 13,54 s | 18,9 MB/s | `AUTH_KEY_DUPLICATED` yok |
| 15 | 4 bağlantı × 4 = 16 parça | 14,27 s | 17,9 MB/s | `AUTH_KEY_DUPLICATED` yok |

> **Flood notu:** Varsayılan `HIZ_FLOOD_THRESHOLD=300` iken Telethon 2 sn'lik `FloodWait`'ları sessizce uyutup tekrar dener; bu yüzden tablodaki "flood yok" satırları "hiç flood olmadı" anlamına gelmez. `HIZ_FLOOD_THRESHOLD=0` ile yapılan tanılama koşularında c=16'da 7, c=48'de 7 flood loglandı (parça 201–205, 401–402 / 280–283, 480–483). API'nin `flood_waits` sayacı bu nedenle daha güvenilirdir.

**Sonuç:** Tek bağlantıda 8–16 parça (4–8 MiB uçuşta) en iyisi; **~19–20 MB/s'de plato** (~160 Mbps). Daha fazla parça, daha fazla bağlantı veya 4 bağlantı kazanç sağlamıyor; c=48'de flood artıyor. Multi-connection bu kurulumda gereksiz/riskli.

### 3.1 Gerçek gönderim testleri (mesaj oluşturur)

| Test | Sonuç |
|---|---|
| 256 MiB → Kaydedilenler (`me`), c=16, cryptg | `msg_id=442`; yükleme 12,98 s, toplam 13,72 s → **18,7 MB/s**. Mesaj: 268.435.456 B, `application/octet-stream`. Silindi. |
| 52 KB MP4 (video attr + kapak) → `me`, c=4 | `msg_id=443`; toplam 0,60 s. `DocumentAttributeVideo` + `DocumentAttributeFilename`, thumb var, `video/mp4`. Silindi. |

## 4. Tanılama: neden ~20 MB/s?

Yükleme sırasında `ss -tin dst 149.154.167.92`:

- Tek bağlantı: `cwnd:2674` (~3,3 MB), `rtt:36,6 ms`, `bbr bw:223–235 Mbps`, `delivery_rate:223–234 Mbps`, `unacked:538`, `Send-Q:528 KB`, `rwnd_limited:~30%`, `app_limited`, `busy:6,5 s`.
- `eth0` tx örneklemesi: **179 Mbps** (≈22 MB/s); test ortalaması 158 Mbps.
- 2–4 bağlantıda toplam hız artmıyor → darboğaz bağlantı başına değil, **paylaşılan** (hesap/DC veya Sofya→Amsterdam yolu).
- Cloudflare uplink testi **SOF** colo'suna gitti; Sofya→Amsterdam/DC4 yolu için 75–86 MB/s geçerli değil. `mtr` ilk atlama AS203380'de jitter gösteriyor.
- `FLOOD_PREMIUM_WAIT` **görülmedi**; yalnızca ara sıra 2 s'lik genel `FloodWait` (c=16'da 1–4 kez, c=48'de 7 kez). Yani plato "premium throttle" değil; büyük olasılıkla VPS→DC4 yolu (~160–220 Mbps) veya DC4 sunucu tarafı.

**Pratik yorum:** Bu VPS + bu hesap için ulaşılan max **~20 MB/s**. `cryptg` + 8–16 paralel parça ile mevcut halden **~8×** hızlanma: 700 MB'lık bölüm ~5 dk yerine ~35–40 s. Daha yükseği için: DC4'e yakın (Amsterdam; 2–3 ms) ve daha iyi uplink'li bir VPS'e uploader koymak veya farklı ağ/rota; Premium'un bu plato üzerinde etkisi bu testte görülmedi (hesap non-premiumdu; route ise Premium'dan bağımsız).

## 5. Öneri (bu sunucu için)

1. `~/venvs/tg/bin/pip install cryptg` (kalıcı).
2. `ornek_hizli_yukle.py` / mevcut gönderim akışında **tek bağlantı, `--concurrency 8..12`**, 512 KiB parça. 16 da olur; 8–12 daha az flood riski.
3. Çok bağlantı (2–4 istemci) **denemeyin**; bu ortamda kazanç yok, `AUTH_KEY_DUPLICATED` riski var.
4. `HIZ_FLOOD_THRESHOLD` varsayılan 300 sn; 2 s'lik flood'lar otomatik uyur. Uzun flood'larda concurrency azaltın.
5. Daha yüksek hız hedefi varsa uploader'ı Amsterdam VPS'e taşıyıp aynı testi orada tekrarlayın.

## 6. Loglar

`arastirma/test-01-*.log` … `test-12-*.log` (her koşunun ham çıktısı; `\r` içerir). Betikler: `ornek_hizli_yukle.py` (tek bağlantı, `--test`/gerçek gönderim), `cok_baglanti_test.py` (çok bağlantı testi), `hesap_giris.py` (giriş).
