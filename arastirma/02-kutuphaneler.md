# 02 — Telegram Upload: Kütüphaneler, Araçlar ve Uygulamalı Kod

> **Soru:** "Telegram'daki bir hesapta maksimum upload hızına nasıl ulaşırız — en detayına kadar araştır."
> **Bu dosyanın kapsamı:** Kütüphane/araç ayağı — Telethon, Pyrogram ve çatalları, GramJS/teleproto, TDLib, gotd/td, tdl, telegram-upload, Teldrive; "en yüksek hıza çıkarma" tarifleri, çalıştırılabilir kod ve darboğaz analizi.

**Etiketler:** ✅ = kaynak kodla doğrulandı · 📄 = resmî dokümandan doğrulandı · 🧪 = bu makinede ölçüldü (sınırlı benchmark) · ⚠️ = doğrulanamadı / canlı test edilmedi / yorum.

**İnceleme tarihi:** 16 Aralık 2026. Sürümler ve commit'ler Kaynaklar'da.
**Kısıt:** Bu ortamda gerçek Telegram hesabı yok; hiçbir hız ölçümü Telegram sunucularına karşı yapılmadı. Hız iddiaları ya resmî dokümandan ya kaynak koddaki yorumlardan ya da yerel CPU benchmark'ından geliyor; hepsi etiketlendi.

---

## 0. Yönetici özeti (TL;DR)

1. **Telethon'un `upload_file`'ı tek dosya için seridir** ✅: `for part_index in range(part_count): ... await self(request)` döngüsü. `asyncio.gather` yoktur. Tek istemci = tek TCP bağlantısı (`_sender`); "exported sender" mekanizması yalnız başka DC'lere gider, upload için kullanılmaz.
2. **Telethon'un varsayılan parça boyutu** dosya boyutuna göre 128/256/512 KB'dir ✅; `part_size_kb=512` ile 512 KB'ye çekilebilir. **`send_file` bu parametreyi kabul etmez**; 512 KB için `upload_file(..., part_size_kb=512)` çağırıp dönen `InputFileBig`'i `send_file`'a vermek gerekir.
3. **Tek dosyada seri `upload_file`'ın tavanı ≈ part_size / RTT'dir** (model). 512 KB parça ve 50 ms RTT ile ~10 MB/s; 100 ms'de ~5 MB/s. Bu, hızlı hatlarda kütüphanenin gerçek darboğazı olabilir.
4. **Pyrogram (arşiv) ve çatalları 512 KB parça + büyük dosyada 4 worker kullanır** ✅; 4 worker aynı media oturumu (tek bağlantı) üzerinde pipeline yapar. Varsayılan `max_concurrent_transmissions=1`; yükseltilirse birden çok `save_file` paralel çalışır.
   - **Kurigram** (aktif): media oturumları DC başına havuzda **tek bağlantıyı paylaşır** (pipeline aynı conn'de).
   - **Pyrogram orijinal** ve **Hydrogram**: her `save_file` kendi media bağlantısını açar; Hydrogram'da dosya içi yükleme **seridir** (worker yok).
   - **Pyrofork arşivlendi** (Tem 2026).
5. **GramJS (arşiv) `workers` parametresini açığa çıkarır** ✅: `uploadFile({workers})`; `sendFile` varsayılanı 1; "16 üstü kararsız" yorumu kodda. Tüm parçalar ana DC'ye açılan **tek bir exported sender** üzerinden gider.
6. **GramJS'in aktif devamı `teleproto`**: upload oturumlarını **DC başına 8 (premium veya DC≠2/4) / 4** varsayılanıyla çoklar, 4 MiB in-flight, 64 KB'dan başlayıp 4000 parça sınırına göre büyüyen parça boyutu. Bu tasarım **TDLib'in birebir aynısıdır** (8/4 oturum, 4 MiB, 64 KB→512 KB, 4000/8000 parça). ✅
7. **TDLib'de genel bir `uploadFile` metodu yoktur** ✅ (API şemasında yalnız `preliminaryUploadFile` var; yükleme medya gönderilirken `InputFile` ile tetiklenir). TDLib upload'ı **8 (premium veya DC≠2/4) / 4 (non-premium DC2/4) ayrı "upload session" bağlantısına** dağıtır; toplam in-flight 4 MiB'dir. `max_connections` gibi bir ayar güncel TDLib seçeneklerinde yoktur.
8. **tdl = gotd/td tabanlıdır, TDLib tabanlı değildir** ✅ (go.mod `gotd/td v0.140.0`). `tdl up` varsayılanları: `--threads 4`, `--limit 2`, `--pool 8`, parça sabit 512 KB. `--reupload` diye bir flag yoktur (yalnız forward içinde reupload mantığı var). `--ns` oturum ad alanıdır; çoklu hesap için ayrı `-n` ile ayrı süreçler çalıştırılır.
9. **gotd/td (`Client.Uploader()`, güncel master/v0.180.0)**: varsayılan **8 bağlantılık upload havuzu**, home DC'nin **media-only** adreslerine, bağlantı başına 1 parça; `--pool`/`UploadPoolSize` 16'ya çıkarılabilir. Koddaki yorumda ölçüm iddiası: regular adresler ~42 MiB/s'de kalıyor; media-only ile 8 bağlantıda ~51, 16 bağlantıda ~55 MiB/s ⚠️ (gotd yorumu; bağımsız doğrulanmadı).
10. **Teldrive v2 (Go, gotd v0.166.1)**: HTTP parçaları (varsayılan 512 MiB, 7 gün resumable) Telegram'a **bot havuzu** üzerinden yükler; en az yüklü bot seçilir, her bot/hesap için `upload-threads` (varsayılan 8, 1–32) kadar gotd bağlantısı açılır, hesap başına 50 ms aralık + 10 burst rate-limit uygulanır. Çok dosyalı/arşiv işleri için en ölçeklenebilir araçtır; tek seferlik CLI değildir (PostgreSQL ister).
11. **telegram-upload (Nekmo)** Telethon tabanlı bir CLI'dır; `TelegramUploadClient` sınıfı `upload_file`'ı **paralel parça** gönderecek şekilde ezer: `PARALLEL_UPLOAD_BLOCKS` (ortam değişkeni `TELEGRAM_UPLOAD_PARALLEL_UPLOAD_BLOCKS`, varsayılan **4**) kadar `saveFilePart`/`saveBigFilePart` aynı anda uçuşta tutulur (tek Telethon bağlantısı). `cryptg` zorunlu bağımlılıktır. Resmî benchmark (600 Mibps hat, 2 GiB): 1→10 paralel chunk **4,6 → 48,4 MiB/s**. Son sürüm 0.7.1 (2023), son commit 2024 → bakımı düşük. *(Düzeltme: ham Telethon gibi seri değildir; kanıt için `04` §2.1 ve `telegram_upload_client.py`.)*
12. **Kripto arka ucu kritik**: Telethon `cryptg` yoksa sırasıyla `libssl` (ctypes) ve saf Python `pyaes`'e düşer. 🧪 Bu makinede 512 KB AES-IGE şifreleme: **cryptg ≈ 541 MB/s, libssl ≈ 5,7 MB/s, saf Python ≈ 0,2 MB/s**. Saf Python ile ağ hızı ne olursa olsun upload ~0,2 MB/s'ye çakılır. Pyrogram tarafında karşılık `tgcrypto` (Kurigram'da `kuricrypt`/`tgcrypto`).
13. **Kütüphane mi ağ mı?** Kısa cevap: tek dosya/tek bağlantıda ve/veya hızlı hat + yüksek RTT'de **kütüphane**; uplink doygunluğunda, flood/`FLOOD_PREMIUM_WAIT` cezalarında veya hesap limitinde **ağ/sunucu**. Ayrıntılı karar rehberi §7'de.
14. **En iyi üç seçenek** (senaryoya göre): (a) **TDLib veya teleproto** — tek dosya, tek hesap, "referans istemci" davranışı ve otomatik 8/4 bağlantı; (b) **gotd/td `Client.Uploader()` ile özel Go aracı** (veya tdl'yi `--pool`/`--limit`/`--threads` ile açmak) — çok dosya, yüksek hacim, tek ikili; (c) **Teldrive** — çok bot/hesap havuzu, resumable, arşiv/dağıtık depolama. Telethon'u tek başına "maksimum hız" için kullanacaksanız `cryptg` + 512 KB parça + çoklu istemci/paralel raw parça veya çoklu dosya şart.
15. **Aynı dosyayı yeniden yüklememek** tüm istemcilerde mümkündür: bir kez `upload`/`save_file`/`uploadFile` ile handle al, birden çok sohbete aynı handle'ı `SendMedia` ile gönder; resmî doküman `messages.uploadMedia`'yı "birden çok sohbete tekrar yüklemeden göndermek için" açıkça önerir 📄.

---

## 1. Protokol çerçevesi: "maksimum hız" tam olarak neye bağlı?

Resmî doküman ([core.telegram.org/api/files](https://core.telegram.org/api/files)) upload'ın çerçevesini net çizer 📄:

- Dosya 64-bit `file_id` ile parçalara bölünür. `part_size % 1024 == 0` ve `524288 % part_size == 0` olmalı; **önerilen parça boyutu 512 KB**'dir ("excessive protocol overhead"den kaçınmak için).
- >10 MB dosyalar `upload.saveBigFilePart` (InputFileBig), ≤10 MB dosyalar `upload.saveFilePart` (InputFile + MD5) kullanır.
- Parça sayısı sınırı `appConfig`'ten gelir: **`upload_max_fileparts_default = 4000`, `upload_max_fileparts_premium = 8000`** ([api/config](https://core.telegram.org/api/config) örnek config'inde bu değerler görünür) 📄. 512 KB × 4000 = **2 GB**, 512 KB × 8000 = **4 GB**; pratikteki 2 GB / 4 GB dosya limitinin kaynağı budur.
- **Kritik cümle:** *"To increase the time efficiency of a file save operation, we recommend using a (local, i.e. not with invokeAfterMsgs) call queue, so X pieces of the file are being saved at any given moment in time... To further increase performance, multiple parallel call queues (i.e. a tunable number Y of queues) linked to separate TCP connections to the datacenters can be used to upload multiple chunks in parallel."* 📄
  → Protokol **X (eşzamanlı parça)** ve **Y (paralel TCP bağlantısı)** olmak üzere iki ayar öneriyor. Kütüphanelerin farkı tam olarak bu ikisini ne kadar açığa çıkardığıdır.
- **Premium hız sınırı:** `FLOOD_PREMIUM_WAIT_X` — "upload speed is limited because the current account does not have a Premium subscription"; istemci X saniye sonra tekrar denemeli; Premium hızı `upload_premium_speedup_upload` (örnek config'te **10**) kat artırır. Bu hata "kullanıcı onlarca GB'dan fazla yükledikten sonra" görülebilir 📄. `FLOOD_PREMIUM_WAIT` non-premium hesapların uzun vadeli hız tavanıdır.
- Parçalar sunucuda "birkaç dakika ile birkaç saat" arasında tutulur 📄; çok uzun süren veya yarıda kalan yüklemelerde `FILE_PART_X_MISSING` alınıp parça yeniden gönderilebilir.

**Kaba performans modeli (⚠️ teorik, ölçüm değil):** Bir bağlantıda aynı anda `B` bayt uçuşuyorsa (in-flight) ve RTT `R` ise o bağlantının üst sınırı ≈ `B / R`'dir. `Y` bağlantı ve bağlantı başına `b` bayt ile toplam ≈ `Y·b / R`.

| Senaryo | In-flight | RTT 20 ms | RTT 50 ms | RTT 100 ms |
|---|---|---|---|---|
| Telethon tek dosya, 512 KB parça, seri (X=1) | 0,5 MB | ~25 MB/s | ~10 MB/s | ~5 MB/s |
| Pyrogram büyük dosya, 4 worker, tek conn (X=4) | 2 MB | ~100 MB/s | ~40 MB/s | ~20 MB/s |
| TDLib / teleproto, 8 conn × 512 KB (X≈8, Y=8) | 4 MB | ~200 MB/s | ~80 MB/s | ~40 MB/s |
| gotd `Client.Uploader()`, 8–16 conn × 512 KB | 4–8 MB | ~200–400 MB/s | ~80–160 MB/s | ~40–80 MB/s |

Bu tablo "hat sınırsızsa" üst sınırdır; gerçekte uplink, proxy, TLS/şifreleme CPU'su, sunucu tarafı hız sınırı, flood cezaları ve paket kaybı devreye girer. Ama şu sezgiyi verir: **RTT yükseldikçe ve bağlantı başına in-flight arttıkça, seri tek bağlantılı kütüphaneler belirgin şekilde geride kalır.** Bu yüzden "aynı internette Telethon 10 MB/s, TDLib 50 MB/s" gibi farklar görülebilir; farkın kaynağı büyük ölçüde X ve Y'dir, "Telegram tarafı" değil.

---

## 2. Telethon

### 2.1 Bakım ve sürüm durumu

- GitHub deposu `LonamiWebs/Telethon` **arşivlendi**; README "Moved to https://codeberg.org/Lonami/Telethon" diyor. Güncel kaynak **Codeberg**'de, varsayılan dal `v1` ✅.
- **PyPI: `telethon 1.46.0`** (yayın: 17 Kas 2026). Codeberg `v1` master'ı 12 Aralık 2026 itibarıyla PyPI'ın önünde: son commit'ler arasında "Update to layer 237" ve **"Add streaming upload support to upload_file (#79)"** (10 Ara 2026) var ✅. Yani `streamed=True` özelliği **1.46.0 wheel'inde yok** (wheel içinde `streamed` kelimesi geçmiyor); yalnızca master'da var.
- İncelenen kod: Codeberg `v1` commit `fe20d3ca8b` (12 Ara 2026) + PyPI `telethon-1.46.0` wheel karşılaştırmalı.

### 2.2 `upload_file`: tek dosya için **seri** döngü ✅

`telethon/client/uploads.py` (Codeberg master, satır ~727–777):

```python
part_count = (file_size + part_size - 1) // part_size
for part_index in range(part_count):
    part = await helpers._maybe_await(stream.read(part_size))
    ...
    if is_big:
        request = functions.upload.SaveBigFilePartRequest(file_id, part_index, part_count, part)
    else:
        request = functions.upload.SaveFilePartRequest(file_id, part_index, part)
    result = await self(request)          # <-- her parça ayrı ayrı await edilir
```

- **`asyncio.gather`/worker/task yoktur**; bir sonraki parça ancak önceki RPC dönünce okunup gönderilir. Bu, X=1 (tek uçuşta parça) demektir.
- `part_size_kb` verilmezse `utils.get_appropriated_part_size(file_size)` kullanılır ✅:
  - `≤ 100 MB` → **128 KB**,
  - `≤ 750 MB` → **256 KB**,
  - `> 750 MB` → **512 KB**.
- 512 KB üzeri reddedilir (`part_size_kb > 512` → `ValueError`); `part_size % 1024 == 0` zorunlu.
- >10 MB (`10 * 1024 * 1024`) → `InputFileBig`, altı → `InputSizedFile` (MD5'li `InputFile`).
- **Dönüş değeri** `InputFileBig(file_id, part_count, file_name)` / `InputFile`: "less than a day" geçerli bir handle'dır; `send_file`'a verilerek yeniden yükleme yapılmaz.
- **`send_file` `part_size_kb` almaz** ✅: `send_file(..., **kwargs)` içinde `_file_to_media` çağrılırken `part_size_kb` iletilmez; `**kwargs` kullanılmaz. Dolayısıyla 512 KB parça için önce `upload_file(path, part_size_kb=512)` sonra `send_file(chat, handle)` yapılmalıdır. (Bu, pratikte gözden kaçan bir ayrıntıdır.)
- Master'daki yeni `streamed=True` yolu da **seridir** (`_upload_file_streamed`): `SaveBigFilePartRequest` döngüsü, dosya boyutu baştan bilinmeden `file_total_parts=-1` ile gönderilir; ilk parça 512 KB varsayılan. ⚠️ 1.46.0'da yok.

### 2.3 Bağlantı modeli: tek istemci = tek TCP bağlantısı ✅

- `TelegramBaseClient.__init__` tam olarak bir `MTProtoSender` yaratır: `self._sender = MTProtoSender(...)` (satır ~435). `self._sender` iki görevle (`_send_loop`, `_recv_loop`) tek bir `Connection` kullanır.
- `client(request)` → `self._call(self._sender, request)` → `sender.send()`; istek `MessagePacker` kuyruğuna girer, `_send_loop` tek bağlantıdan şifreleyip yazar, `_recv_loop` yanıtları `msg_id` üzerinden bekleyen Future'lara dağıtır.
- **`MessagePacker` birden çok bekleyen isteği `MessageContainer` içinde paketler** ✅ (`telethon/extensions/messagepacker.py`): tek mesaj üst sınırı ~1.044.456 bayt, konteyner başına en fazla 100 mesaj. 512 KB'lık iki parça bu sınıra sığmadığından pratikte 512 KB parçalar tek tek paketlenir; küçük istekler (parça dışı) paketlenebilir.
- **"Exported/borrowed sender" mekanizması upload için kullanılmaz** ✅: `_borrow_exported_sender(dc_id)` yalnız şu yerlerde çağrılır: `downloads.py` (medya başka DC'de), `chats.py` (`get_full_channel` benzeri), `messages.py` (alıcı başka DC'de). Upload çağrıları her zaman `self(request)` ile ana `_sender`'a gider. Yani **Tek Telethon istemcisiyle aynı DC'ye paralel ikinci bir TCP bağlantısı açmanın hazır yolu yoktur**; ancak aşağıdaki iki yöntemle mümkündür.
- `mtprotostate.py` satır 78–79: `# Session IDs can be random on every connection; self.id = struct.unpack('q', os.urandom(8))[0]` ✅. Yani aynı `StringSession`'ı (aynı auth key) kullanan **her `TelegramClient` kendi rastgele session_id'siyle ayrı bir bağlantı açar**. Bu, çoklu istemciyle paralel upload'ın teknik temelidir (TDesktop/TDLib de aynı auth key ile çok bağlantı kullanır).
- **Uyarı:** Telethon FAQ "Server replied with a wrong session ID" başlığında "You may be using multiple connections to the Telegram server, which seems to confuse Telegram" der; "Most of the time it should be safe to ignore this warning" diye ekler 📄. Aynı session'ı birden çok yerde kullanmak resmen önerilmez; ancak her bağlantının kendi random session_id'si vardır. Pratikte topluluk aynı `StringSession` ile çoklu istemci kullanır; yine de bunu **deneysel/riskli** kabul edin (⚠️ canlı test edilmedi).

### 2.4 Tek istemciyle çoklu parça ve çoklu bağlantı: iki çalıştırılabilir yol

**(A) Tek istemci + raw paralel parça çağrıları (pipeline, tek TCP bağlantısı).** `client(request)` eşzamanlı çağrılara uygundur; birden çok `SaveBigFilePartRequest` Future'ı aynı sender'da bekleyebilir. Bu, `upload_file`'ın seri döngüsünü aşmanın en basit yoludur (X>1, Y=1):

```python
# pip install telethon cryptg
import asyncio, os
from telethon import TelegramClient, errors, functions, types
from telethon.sessions import StringSession

API_ID = int(os.environ["TG_API_ID"])
API_HASH = os.environ["TG_API_HASH"]
SESSION = os.environ["TG_SESSION"]          # aynı hesabın StringSession'ı (veya .session dosyası yolu)

def new_client() -> TelegramClient:
    return TelegramClient(
        StringSession(SESSION), API_ID, API_HASH,
        flood_sleep_threshold=300,          # <=300 sn FloodWait'te otomatik uyu (varsayılan 60)
        connection_retries=10, retry_delay=1, auto_reconnect=True,
        use_ipv6=False,                     # IPv6 daha hızlıysa True deneyin
    )

async def upload_big_parallel(path: str, *, conns: int = 1, inflight_per_conn: int = 4,
                              part_size_kb: int = 512, progress=None) -> types.InputFileBig:
    """>10 MB dosyayı conns bağlantı ve bağlantı başına inflight_per_conn eşzamanlı parçayla yükler.
    conns=1 -> tek istemci, tek TCP bağlantısı, pipeline (X=inflight_per_conn).
    conns=N -> aynı StringSession'dan N istemci = N TCP bağlantısı (X=inflight_per_conn, Y=N).
    """
    size = os.path.getsize(path)
    assert size > 10 * 1024 * 1024, "küçük dosyalar için tek istemcili seri upload_file yeterli"
    part_size = part_size_kb * 1024
    if part_size_kb > 512 or part_size % 1024:
        raise ValueError("part_size_kb <= 512 ve 1024'e tam bölünmeli")
    part_count = (size + part_size - 1) // part_size
    file_id = int.from_bytes(os.urandom(8), "big", signed=True)   # 64-bit işaretli
    clients = [new_client() for _ in range(conns)]
    await asyncio.gather(*(c.connect() for c in clients))

    next_part = 0
    lock = asyncio.Lock()
    done_bytes = 0
    sems = [asyncio.Semaphore(inflight_per_conn) for _ in range(conns)]

    async def take() -> int | None:
        nonlocal next_part
        async with lock:
            if next_part >= part_count:
                return None
            i, next_part = next_part, next_part + 1
            return i

    async def worker(client, sem):
        nonlocal done_bytes
        with open(path, "rb") as f:
            while (idx := await take()) is not None:
                async with sem:                         # bağlantı başına eşzamanlı parça sınırı
                    f.seek(idx * part_size)
                    chunk = f.read(part_size)
                    for attempt in range(6):
                        try:
                            ok = await client(functions.upload.SaveBigFilePartRequest(
                                file_id, idx, part_count, chunk))   # (file_id, file_part, file_total_parts, bytes)
                            if not ok:
                                raise RuntimeError(f"parça {idx} sunucu tarafından reddedildi")
                            break
                        except errors.FloodWaitError as e:
                            await asyncio.sleep(e.seconds + 1)          # threshold üstü flood
                        except (errors.ServerError, errors.TimedOutError):
                            await asyncio.sleep(1 + attempt)
                    else:
                        raise RuntimeError(f"parça {idx} 6 denemede yüklenemedi")
                    done_bytes += len(chunk)
                    if progress:
                        progress(done_bytes, size)

    try:
        # Her istemci için inflight_per_conn kadar worker; toplam uçuşta = conns * inflight_per_conn parça.
        await asyncio.gather(*(worker(clients[i], sems[i])
                               for i in range(conns) for _ in range(inflight_per_conn)))
    finally:
        await asyncio.gather(*(c.disconnect() for c in clients))

    return types.InputFileBig(file_id, part_count, os.path.basename(path))
```

Kullanım:

```python
async def main():
    handle = await upload_big_parallel(
        "film.mkv",
        conns=4,                 # 4 TCP bağlantısı
        inflight_per_conn=2,     # bağlantı başına 2 parça = 1 MiB in-flight (muhafazakâr)
        part_size_kb=512,
        progress=lambda s, t: print(f"\r{s/1e6:.0f}/{t/1e6:.0f} MB", end=""),
    )
    # Aynı dosyayı birden çok sohbete tekrar yüklemeden gönder:
    for chat in ("@kanal1", "@kanal2", "me"):
        await client.send_file(chat, handle, caption="film.mkv", force_document=True)
```

Notlar:
- `conns=1, inflight_per_conn=4` → **tek istemci, tek bağlantı, 4 parça pipeline**; RTT'yi gizler ama tek bağlantı bant genişliğiyle sınırlıdır.
- `conns=4, inflight_per_conn=2` → 8 parça / 4 bağlantı. gotd kaynak kodu "bir bağlantıda 4 MiB ve üzeri in-flight'te Telegram transport error -429 ile bağlantıyı kapatabilir" uyarısı yapar ✅; bu yüzden **bağlantı başına 1–2 MiB** (512 KB parçayla 2–4 parça) makul başlangıçtır. `-429`/kopma görürseniz `inflight_per_conn`'u düşürün.
- **Aynı `file_id`'nin farklı bağlantılardan parça kabul etmesi** protokolde TDLib'in 8 upload session'ının yaptığı şeydir (aynı hesap, aynı file_id, farklı TCP bağlantıları) ✅; ancak Telethon ile bu desen resmî olarak belgelenmemiş ve burada canlı test edilmemiştir ⚠️. Aynı hesabın aynı DC'de olması gerekir (`StringSession` DC'yi taşır; tüm istemciler aynı DC'ye bağlanır).
- Küçük dosyalar (≤10 MB) `SaveFilePart` + MD5 ister; pratikte zaten hızlıdır, tek istemcili `upload_file` yeterlidir. (İsterseniz `SaveFilePartRequest(file_id, idx, chunk)` ile aynı desen kurulabilir; MD5'i önceden hesaplayıp `types.InputFile(file_id, part_count, name, md5.hexdigest())` döndürmek gerekir.)
- Aynı `StringSession`'ı paralel istemcilerde kullanmak Telethon FAQ'nin uyardığı "multiple connections" durumudur ⚠️; alternatif: farklı hesaplar için ayrı oturumlar (aşağıdaki B) veya farklı dosyalar için tek istemcide `asyncio.gather`.

**(B) N istemci = N farklı dosya (tek dosya bölmeden, en güvenli ölçekleme).**

```python
async def send_one(client: TelegramClient, path: str, chat: str):
    # send_file part_size_kb kabul etmediği için 512 KB parçayı upload_file'da veriyoruz:
    handle = await client.upload_file(path, part_size_kb=512)
    return await client.send_file(chat, handle, force_document=True)

async def main():
    files = ["a.mkv", "b.mkv", "c.mkv", "d.mkv"]
    clients = [new_client() for _ in files]
    await asyncio.gather(*(c.connect() for c in clients))
    try:
        await asyncio.gather(*(send_one(c, p, "@arsiv") for c, p in zip(clients, files)))
    finally:
        await asyncio.gather(*(c.disconnect() for c in clients))
```

- Tek istemcide çoklu dosya da paraleldir: `asyncio.gather(client.send_file(chat, f1), client.send_file(chat, f2))`. Ama hepsi **aynı tek TCP bağlantısını** paylaşır; `MessagePacker` küçük istekleri birleştirse de 512 KB parçalar sıraya girer. Yine de dosya başına 1 parça uçuşta olduğundan N dosya ≈ N parça in-flight demektir; bu, tek bağlantıda X'i N'e çıkarmanın pratik bir yoludur ✅.
- `max_concurrent_transmissions` benzeri bir global semaphore Telethon'da yoktur; eşzamanlılığı `asyncio.gather` / kendi `Semaphore`'unuzla siz sınırlarsınız.

### 2.5 Aynı dosyayı birden çok sohbete yeniden yüklemeden gönderme ✅

Üç yol vardır:

1. **En basit ve sağlam:** `handle = await client.upload_file(path, part_size_kb=512)` → `await client.send_file(chat, handle, ...)` (birden çok kez, farklı sohbetler). `_file_to_media` `InputFile`/`InputFileBig` gördüğünde `InputMediaUploadedDocument`/`InputMediaUploadedPhoto` içine koyar; `SendMediaRequest` sunucuya "zaten yüklenmiş dosya" kimliğini taşır, baytlar tekrar gitmez ✅. Handle <1 gün geçerlidir.
2. **`messages.uploadMedia` + `InputMediaDocument` (resmî öneri):** Resmî doküman `messages.uploadMedia` için *"Uploads a media file to a chat, without sending it, returning only a MessageMedia constructor that can be used to later send the file to multiple chats, without reuploading it every time"* der 📄. Telethon'da:
   ```python
   from telethon import functions, helpers, types, utils
   # 1) bir kez yükle (handle'ı upload_file ile alabilir veya doğrudan InputMediaUploadedDocument kurabilirsiniz)
   handle = await client.upload_file("film.mkv", part_size_kb=512)
   media = types.InputMediaUploadedDocument(
       file=handle, mime_type="video/x-matroska",
       attributes=[types.DocumentAttributeFilename("film.mkv")],
       force_file=True)
   # 2) ilk sohbete uploadMedia (mesaj atmaz) -> MessageMediaDocument (file_reference üretir)
   mm = await client(functions.messages.UploadMediaRequest("@kanal1", media=media))
   # 3) diğer sohbetlere InputMediaDocument ile gönder (bayt tekrar yüklenmez)
   input_doc = utils.get_input_media(mm.document, supports_streaming=False)
   for chat in ("@kanal2", "@kanal3"):
       await client(functions.messages.SendMediaRequest(
           peer=await client.get_input_entity(chat), media=input_doc,
           message="film.mkv", random_id=helpers.generate_random_long()))
   ```
   ⚠️ `file_reference` süresi dolabilir (`FILE_REFERENCE_EXPIRED` / `FILEREF_UPGRADE_NEEDED`); uzun aralıklı çoklu gönderimde handle'ı yeniden `uploadMedia`/`getMessages` ile tazelemek gerekir. 1. yöntemde her yeni `SendMedia` taze referans üretildiği için bu sorun pratikte yaşanmaz. (Kod iskeleti; canlı test edilmedi.)
3. **Albümler:** `_send_album` her dosya için önce `messages.UploadMediaRequest` çağırır, sonra `SendMultiMediaRequest` yapar; albümde dosyalar tek tek yüklenir, paralellik yoktur.

### 2.6 Flood, retry, IPv6 ve kripto

- **Varsayılanlar** ✅ (`telegrambaseclient.py`): `connection=ConnectionTcpFull`, `use_ipv6=False`, `timeout=10`, `request_retries=5`, `connection_retries=5`, `retry_delay=1`, `auto_reconnect=True`, `flood_sleep_threshold=60`.
- **`flood_sleep_threshold`** ✅ (`users.py::_call`): `FloodWaitError.seconds <= threshold` ise otomatik `asyncio.sleep` edip isteği tekrar dener; üstündeyse istisnayı yükseltir. Ayrıca aynı istek türü için `_flood_waited_requests` ile erken flood uyarısı yapılır. Upload sırasında flood'lar parça isteğinde (`SaveBigFilePartRequest`) gelir; threshold'u 300–3600 yapmak geçici beklemeleri sizin kodunuza taşımadan yönetir. **Uzun vadeli asıl sınır FloodWait'tir**; Telethon FAQ: *"the limiting factor in the long run are FloodWaitError, and using parallel download or uploads only makes them occur sooner"* 📄. Paralel parça sayısını artırmak flood'ları erken getirebilir.
- **`retry_delay`/`connection_retries`** yalnız bağlantı yeniden kurulumu içindir; upload mantığına etkisi dolaylıdır.
- **`use_ipv6=True`**: IPv6 rotası daha hızlı/düşük RTT ise fayda verir; DC seçimi `_get_dc` içinde `bool(dc.ipv6) == self._use_ipv6` ile yapılır. Doğrudan upload paralelliği sağlamaz.
- **Kripto 🧪 (bu makinede ölçüm):** Telethon `cryptg` → `libssl` → saf Python `pyaes` sırasıyla dener. 30 × 512 KB AES-IGE şifreleme (yalnız şifreleme, tek süreç, Python 3.10, telethon 1.46.0, cryptg 0.5.2):

  | Arka uç | Ölçülen şifreleme hızı |
  |---|---|
  | `cryptg` | **≈ 541 MB/s** |
  | `libssl` (ctypes) | **≈ 5,7 MB/s** |
  | saf Python `pyaes` | **≈ 0,2 MB/s** |

  Yorum: `pip install cryptg` **neredeyse zorunludur**; yoksa CPU, ağın izin verdiği hızın çok altında bir tavana (hatta 0,2 MB/s!) çakar. Telethon FAQ de *"Encryption requires a lot of math, and doing it in pure Python is very slow. cryptg ... should provide a considerable speed boost"* der 📄. (`pip install telethon` yalnız `pyaes` + `rsa` çeker; `cryptg` opsiyoneldir.) Benchmark yalnız AES-IGE'yi ölçer; gerçek uçtan uca hızda I/O, ağ ve MTProto çerçeveleme de vardır.

### 2.7 Telethon'da "en yüksek hız" tarifi ve darboğaz

**Tarif:**
1. `pip install cryptg` (şart); `use_ipv6`'yı ağınıza göre test edin.
2. Küçük dosya/tek dosya: `upload_file(path, part_size_kb=512)` + `send_file(chat, handle)`.
3. Tek dosya ve yüksek hız: yukarıdaki `upload_big_parallel`: `conns=2–4`, `inflight_per_conn=2`, `part_size_kb=512`. Tek bağlantı yetmiyorsa `conns`'u artırın; `-429`/kopmada `inflight_per_conn`'u düşürün.
4. Çok dosya: aynı `StringSession`'dan `N` istemci + `asyncio.gather` (dosya başına 1 bağlantı) veya tek istemcide `gather` (tek conn, N dosya).
5. `flood_sleep_threshold=300`+; `FloodWaitError`'ı yakalayıp `sleep(e.seconds+1)` ile tekrar deneyin; uzun flood'larda parça sayısını azaltın.
6. Gönderim: handle'ı bir kez yükleyip çok sohbete `send_file`; `uploadMedia` + `InputMediaDocument` alternatifi.

**Darboğazlar:** tek dosyada seri parça (X=1) → `part_size/RTT` tavanı; tek `_sender` → Y=1; `cryptg` yoksa CPU; flood/premium; `send_file`'ın `part_size_kb`'yı yok sayması (yanlışlıkla 128 KB parça kullanmak); aynı session'ı çok istemcide kullanmanın FAQ riski.

---

## 3. Pyrogram ve sürdürülen çatalları

### 3.1 Durum tablosu

| Proje | Depo / sürüm | Bakım | Kripto arka ucu | Not |
|---|---|---|---|---|
| **Pyrogram** | `pyrogram/pyrogram`, `2.0.106` (Nis 2023) | ❌ Arşiv (Ara 2024); README "no longer maintained" | `tgcrypto` (opsiyonel) → `pyaes` | Orijinal kod tabanı |
| **Kurigram** | `kurigram-org/kurigram`, `2.2.28` (Kas 2026; master Ara 2026) | ✅ Aktif | `kuricrypt` → `tgcrypto` → `pyaes` | Pyrogram'ın aktif çatalı; media oturum havuzu |
| **Pyrofork** | `Mayuri-Chan/pyrofork`, PyPI `2.3.69`; tag `v2.4.0` | ❌ Arşiv (Tem 2026) | `tgcrypto` → `pyaes` | Kod Pyrogram'a çok yakın |
| **Hydrogram** | `hydrogram/hydrogram`, PyPI `0.2.0`; master `0.2.1.dev` | ✅ Aktif (Eki 2026) | `tgcrypto` (extra) → `pyaes` | 0.2.x: dosya içi yükleme **seri**; `max_concurrent_transmissions` dosya başına ayrı bağlantı açar |

### 3.2 `save_file`: parça döngüsü, 4 worker, tek media bağlantısı ✅

Pyrogram `pyrogram/methods/advanced/save_file.py` (orijinal; Pyrofork neredeyse aynı):

```python
async with self.save_file_semaphore:                 # varsayılan 1: aynı anda tek save_file
    part_size = 512 * 1024
    file_size_limit_mib = 4000 if self.me.is_premium else 2000
    ...
    is_big = file_size > 10 * 1024 * 1024
    workers_count = 4 if is_big else 1
    session = Session(self, dc_id, auth_key, test_mode, is_media=True)  # ayrı media bağlantısı
    workers = [loop.create_task(worker(session)) for _ in range(workers_count)]
    queue = asyncio.Queue(1)                         # üretici en fazla 1 parça önde
    ...
    while True:
        chunk = fp.read(part_size)
        ...
        rpc = SaveBigFilePart(...) if is_big else SaveFilePart(...)
        await queue.put(rpc)                         # worker'lar aynı session.invoke ile gönderir
```

- **Parça boyutu sabit 512 KB**; `part_size` parametresi yoktur. >10 MB dosyada **4 worker**, ≤10 MB'da 1 worker. 4 worker **aynı `session`** üzerinden `session.invoke` çağırır → tek media TCP bağlantısında 4 parça pipeline (X≈4, Y=1). `asyncio.Queue(1)` geri baskı sağlar.
- **Media oturumu ayrı bir bağlantıdır ve media-only IP'leri kullanır** ✅: `Session(..., is_media=True)` → `Connection(..., media=True)` → `DataCenter.PROD_MEDIA = {2: "149.154.167.151", 4: "149.154.164.250"}` (diğer DC'lerde normal IP), port 443. Yani upload trafiği ana mesajlaşma bağlantısından ayrı bir TCP bağlantısına gider.
- `save_file_semaphore = asyncio.Semaphore(max_concurrent_transmissions)`; **varsayılan `MAX_CONCURRENT_TRANSMISSIONS = 1`** ✅. Bu bir **dosya sayısı** semaphore'udur: `save_file`/`send_document` çağrılarını sıraya sokar. Yükseltilirse birden çok dosya paralel yüklenir.
- `workers=...` parametresi (`Client.__init__`'te varsayılan `min(32, cpu+4)`) **gelen update işleyicileri** içindir; upload worker sayısını etkilemez ✅ (yaygın karışıklık).
- `send_document`/`send_video`/... hepsi `save_file`'ı çağırır; `FilePartMissing` hatasında eksik parçayı `save_file(file_id=..., file_part=...)` ile yeniden yükler.
- **Dosya limiti:** `4000 MiB` premium, `2000 MiB` değilse (2 GB / 4 GiB) ✅.

### 3.3 Çatallardaki fark: bağlantı paylaşımı

- **Kurigram** (`save_file.py` satır ~193–202): `workers_count = 4 if is_big else 1`, aynı `Queue(1)` + 4 worker; fark olarak `session = await self.get_session(dc_id, is_media=True)` kullanır. `get_session` (`client.py` ~1577+) **DC başına media oturumunu `media_sessions` sözlüğünde önbelleğe alır** ✅. Yani aynı DC'deki tüm `save_file` çağrıları **tek bir media TCP bağlantısını paylaşır**; semaphore yükseltilirse N dosya × 4 worker aynı bağlantıda pipeline olur (Y hâlâ 1). Kurigram'da `--fast` extra'sı `kuricrypt` + `uvloop` kurar.
- **Pyrogram orijinal / Pyrofork**: her `save_file` **yeni bir `Session`** açar → `max_concurrent_transmissions=N` ile N dosya = **N ayrı media bağlantısı**, her biri 4 worker (Y=N, X=4N'e kadar). Bağlantı kurulumu her dosyada tekrarlanır (küçük dosyalarda ek overhead).
- **Hydrogram**: `save_file` **seridir**; worker/kuyruk yoktur, her parça `await session.invoke(rpc)` ile sırayla gider; kod yorumu: *"Backpressure: retain only one chunk and wait for its acknowledgement"* ✅. Her `save_file` kendi `Session`'ını açar. `max_concurrent_transmissions` pozitif tam sayı olmalıdır; yükseltilirse N dosya = N bağlantı paralel, ama **tek dosya seri** (Y=1, X=1/dosya). Tek büyük dosyada Hydrogram, Pyrogram/Kurigram'ın 4 worker'ına göre dezavantajlıdır; çok dosyada bağlantı sayısıyla telafi eder.

### 3.4 En yüksek hız tarifi (Pyrogram / Kurigram)

```python
# pip install kurigram tgcrypto        (veya kurigram[fast])
# Pyrogram orijinal: pip install pyrogram tgcrypto
import asyncio
from pyrogram import Client, raw

app = Client(
    "hesap",
    api_id=API_ID, api_hash=API_HASH,
    max_concurrent_transmissions=8,     # aynı anda 8 save_file/send_document (varsayılan 1)
)

async def send_big(chat, path):
    # Büyük dosyada save_file: 512 KB parça + 4 worker (tek media oturumu)
    handle = await app.save_file(path)  # raw.types.InputFileBig
    media = raw.types.InputMediaUploadedDocument(
        file=handle,
        mime_type="application/octet-stream",
        attributes=[raw.types.DocumentAttributeFilename(path.split("/")[-1])],
        force_file=True,
    )
    # Aynı handle'ı birden çok sohbete tekrar yüklemeden gönder:
    for target in chats:
        await app.invoke(raw.functions.messages.SendMedia(
            peer=await app.resolve_peer(target),
            media=media, message="", random_id=app.rnd_id()))

async def main():
    await app.start()
    files = ["a.mkv", "b.mkv", "c.mkv", "d.mkv"]
    # Her dosya ayrı save_file çağrısı; semaphore 8 ise 4'ü paralel, her biri 4 worker.
    await asyncio.gather(*(app.send_document("@arsiv", f, force_document=True) for f in files))
    await app.stop()
```

Notlar:
- **Kurigram'da** yukarıdaki `gather` 4 dosyayı tek media bağlantısında 4×4=16 parça pipeline eder; `-429`/transport kopması görürseniz `max_concurrent_transmissions`'ı 2–4'e çekin.
- **Pyrogram orijinal/Pyrofork'ta** `gather` 4 ayrı media bağlantısı açar; her biri 4 worker. `max_concurrent_transmissions`'ı `-429` alana kadar kademeli artırın (2 → 4 → 8).
- **Hydrogram'da** tek büyük dosya için `save_file` seridir; en iyi hız için `max_concurrent_transmissions`'ı yükseltip dosyaları `gather` ile paralel gönderin.
- **`tgcrypto`/`kuricrypt` yoksa** Pyrogram ailesi `pyaes`'e düşer ve log'a "much slower speed" uyarısı basar ✅; yükleme CPU'ya takılır.
- **Reuse:** Pyrogram'ın yüksek seviyeli `send_document`'ı `InputFileBig` handle'ını kabul etmez (`save_file`'a tekrar verince "Invalid file" olur). Yukarıdaki gibi raw `SendMedia` kullanın ya da `uploadMedia`'yı raw çağırıp `InputMediaDocument` ile çok sohbete gönderin. Kurigram'da `InputFile`/`InputFileBig` geçirme yolu için `_file_to_media`/`send_document` davranışı orijinalle aynıdır.

**Darboğazlar:** sabit 4 worker (tek dosya, tek conn) → 2 MiB in-flight; orijinal Pyrogram'da her dosyada yeni bağlantı el sıkışması; Kurigram'da tüm dosyaların tek media conn'de serileşme riski; `tgcrypto` eksikliği; flood/`FLOOD_PREMIUM_WAIT`; `max_concurrent_transmissions=1` varsayılanını fark etmemek.

---

## 4. GramJS ve teleproto (Node.js / TypeScript)

### 4.1 GramJS (arşiv) — `workers` parametresi ✅

- Depo `gram-js/gramjs` **arşivlendi** (Tem 2026). README: *"This project is archived and no longer maintained. Development continues in teleproto"*. npm `telegram` son sürüm 2.26.22 (Şub 2025).
- `gramjs/client/uploads.ts`: `uploadFile(client, {file, workers, ...})`. Kod yorumu: **"How many workers to use to upload the file. anything above 16 is unstable."** `sendFile`'ın varsayılanı `workers = 1`'dir; `uploadFile`'ı doğrudan çağırırsanız `workers` vermek gerekir.
- Parça boyutu `getAppropriatedPartSize(size)`: ≤100 MB → 128 KB, ≤750 MB → 256 KB, üstü → 512 KB (Telethon ile aynı formül) ✅.
- Döngü: parçalar `workers`'lık gruplar hâlinde `Promise.all(sendingParts)` ile gönderilir; grup bitmeden sonraki gruba geçilmez. Her parça `client.getSender(client.session.dcId)` ile gönderilir. `getSender(dcId)` → `dcId` truthy olduğu için `_borrowExportedSender(currentDC)` → ana `_sender`'dan ayrı, **aynı DC'ye açılan tek bir exported sender bağlantısı** (DC başına tek, release timeout'lu) ✅. Yani Tüm parçalar **tek bir dedicated TCP bağlantısında** pipeline olur (Y=1, X=workers). `-429`/kopmada bağlantıyı yeniden kurup tekrar dener; `FloodWaitError`'da `sleep(seconds)` eder.
- Handle reuse desteklenir: `_fileToMedia` `Api.InputFile`/`InputFileBig` gördüğünde tekrar yüklemez ✅. `uploadFile` bir kez → dönen handle `sendFile(chat, {file: handle})` ile çok sohbete verilebilir.

```js
// npm i telegram        (arşiv; yeni projeler için teleproto)
import { TelegramClient, Api } from "telegram";
import { StringSession } from "telegram/sessions";
import { CustomFile } from "telegram/client/uploads";
import fs from "fs";

const client = new TelegramClient(new StringSession(process.env.TG_SESSION), apiId, apiHash, {
  connectionRetries: 5,
  floodSleepThreshold: 300,
});
await client.connect();

const path = "film.mkv";
const size = fs.statSync(path).size;
const file = new CustomFile("film.mkv", size, path);

// workers: 4-8 dene; 16 üstü kod yorumuna göre kararsız. Tek exported sender üzerinde pipeline.
const uploaded = await client.uploadFile({ file, workers: 8 });

// Aynı dosyayı birden çok sohbete tekrar yüklemeden gönder:
for (const chat of ["@kanal1", "@kanal2"]) {
  await client.sendFile(chat, { file: uploaded, caption: "film.mkv", forceDocument: true });
}
```

### 4.2 teleproto — GramJS'in aktif devamı, **çok bağlantılı upload** ✅

`teleproto` (npm `teleproto 1.237.0`, 13 Ara 2026; depo `sanyok12345/teleproto`, aktif). Mimari TDLib'den esinlenmiş/kopyalanmıştır:

- **Upload oturumları:** `teleproto/client/files/FileTransfers.ts::sessionCount("upload", dcId)`:
  `if (kind === "upload") return this.premium || (dcId !== 2 && dcId !== 4) ? 8 : 4;` — **TDLib'deki `upload_session_count` formülünün aynısı** ✅. `downloadPool.upload.sessions` veya `downloadPool.sessions` ile 1–16 arası ayarlanabilir (`Math.min(configured, 16)`).
- **Bağlantı başına yük:** Her upload parçası `FileTransfers.run("upload", dcId, ...)` ile en az yüklü oturum slotuna gider (`slot.enter/leave`); upload oturumları `uploadDcId(dcId, index)` = `kDcShift* (0x20+index)` ile ayrı slotlarda tutulur, aynı auth key'i paylaşır ✅. `downloadPool.upload.inFlight` / `inflightPerDc` / `downloadPool.sessions` ile sınırlar değiştirilebilir.
- **Kaynak limiti:** `UPLOAD_RESOURCE_LIMIT = 4 * 1024 * 1024` (4 MiB) — TDLib'in `MAX_UPLOAD_RESOURCE_LIMIT = 4 << 20` değerinin aynısı ✅. `workers` verilmezse `maxInflight` sınırsız kalır ve fiilî eşzamanlılığı 4 MiB kaynak limiti belirler.
- **Parça boyutu:** `PartsManager.ts::choosePartSize(size, maxPartSize)`: **64 KB'dan başlar**, parça sayısı `MAX_PART_COUNT=4000`'ü aşarken her adımda ikiye katlar (max 512 KB) ✅. Örn. 100 MB dosya → 1600 parça → **64 KB**; 1 GB → 64K(16384)→128K(8192)→256K(4096)→512K(2048) → **512 KB**. Premium'da limit 8000 parçaya çıkar (`MAX_PART_COUNT_PREMIUM`). TDLib'in `PartsManager` mantığıyla aynıdır. (Bu, Telethon/gotd'un aksine küçük/orta dosyalarda daha küçük parçalar + daha çok RPC demektir.)
- **`workers`:** `uploadFile({file, workers})` → `maxInflight: workers && workers > 0 ? workers : undefined`; doküman: *"Parts to keep in flight. Defaults to a parallel value when omitted; anything above 16 is unstable."* `sendFile`'da `workers` varsayılanı **yok** (undefined) → varsayılan olarak paralel davranır.
- `FLOOD_PREMIUM_WAIT_X` özel olarak ele alınır: `FileTransfers.run` içinde `premiumWait` dalı, `flood` saniye bekleyip tekrar dener; `speedLimitLogged` ile "Telegram limits upload speed for accounts without Premium" logu ✅. Retry bütçesi 60 sn (botlarda 8 sn); `AUTH_KEY_UNREGISTERED`/slot ölümünde oturum yeniden kurulur.
- `PartSize` ayarı: `downloadPool.partSize` **maksimum** parça boyutunu (`maxPartSize`) belirler; `choosePartSize` yine 64 KB'dan başlar. 512 KB'yi zorlamak için `downloadPool.partSize: 512*1024` verilir; ancak formül gereği küçük dosyada yine daha küçük kalabilir (parça sayısı 4000'i aşmadıkça).

```js
// npm i teleproto
import { TelegramClient, Api, client as clientNs } from "teleproto";
import { StringSession } from "teleproto/sessions";   // sessions export'u "teleproto" kökünden de gelir
import fs from "fs";

const { CustomFile } = clientNs.uploads;   // teleproto/client/methods/uploads

const tg = new TelegramClient(new StringSession(process.env.TG_SESSION), apiId, apiHash, {
  connectionRetries: Infinity,
  floodSleepThreshold: 300,
  // Varsayılan: upload için 8 oturum, 4 MiB in-flight. Daha agresif:
  downloadPool: {
    partSize: 512 * 1024,
    upload: { sessions: 8, inFlight: 2 },   // 8 oturum x 2 parça; 16 oturum icin sessions: 16
  },
});
await tg.connect();

const path = "film.mkv";
const file = new CustomFile("film.mkv", fs.statSync(path).size, path);
const uploaded = await tg.uploadFile({ file });      // workers verme -> varsayılan paralel (4 MiB limit)
for (const chat of ["@kanal1", "@kanal2"]) {
  await tg.sendFile(chat, { file: uploaded, forceDocument: true });
}
```

Not: `sessions` 16'ya kadar çıkabilir; `workers`/`inFlight` ile bağlantı başına 1–2 parça (512 KB) tutmak `-429` riskini azaltır. Bu, Node tarafında "tek dosyada gerçek çok bağlantı" isteyenler için en hazır seçenektir ⚠️ (canlı test edilmedi; kod/`v1.237.0`).

---

## 5. Go/CLI ve TDLib tarafı

### 5.1 `tdl` (iyear/tdl) — gotd tabanlı CLI ✅

- **Güncel:** `v0.20.4` (23 Ağu 2026), master 15 Ara 2026'da güncel; `go.mod`: `gotd/td v0.140.0` (26 Şub 2026). Yani **tdl TDLib kullanmaz, gotd/td kullanır**.
- **`tdl up` / `tdl upload`** (`cmd/up.go`): `-p/--path` (zorunlu), `-c/--chat` (boş = Saved Messages), `--topic`, `--to` (router expr), `-i/--include`, `-e/--exclude`, `--rm`, `--photo`, `--group` (10'lu albüm), `--caption`. **`--reupload` yoktur** ✅ (repoda "reupload" yalnız `forwarder.go` içinde foto/doküman klonlama yorumlarında geçer).
- **Küresel flag'ler** (`cmd/root.go`):
  - `-t/--threads` **varsayılan 4** — "max threads for transfer one item"
  - `-l/--limit` **varsayılan 2** — "max number of concurrent tasks" (aynı anda kaç dosya)
  - `--pool` **varsayılan 8** — "size of the DC pool, zero means infinity"
  - `-n/--ns` varsayılan `default` — "namespace for Telegram session" (oturum ad alanı)
  - `--proxy` (`protocol://user:pass@host:port`), `-s/--part-size` **varsayılan 512*1024, deprecated** ("part size has been set to maximum by default")
  - `--delay`, `--ntp`, `--debug`, `--reconnect-timeout`
- **Yükleme mimarisi:** `app/up/up.go`: `uploader.Options{Client: pool.Default(ctx), Threads: threads, ...}`; `up.Upload(ctx, limit)` `errgroup` ile `SetLimit(limit)` (aynı anda `limit` dosya). `core/uploader/uploader.go`: her dosya için `uploader.NewUploader(client).WithPartSize(512*1024).WithThreads(threads)` → gotd uploader. `--pool`: `core/dcpool/dcpool.go` → `p.api.Pool(size)` (mevcut DC) veya `p.api.DC(ctx, dc, size)` → gotd çok-bağlantılı havuz; `primaryPool`'da **bağlantı başına 1 istek** (`perConn=1`) ve round-robin dağıtım. `Pool` regular DC adreslerini kullanır (media-only değil; gotd'nin `Client.Uploader()`'ından farkı budur).
- **Eşzamanlılık matematiği:** toplam uçuşta parça ≈ `min(threads × limit, pool)` (bağlantı başına 1 istek). Varsayılanlar: `4 × 2 = 8` = `--pool 8` → havuz tamamen dolu. `--pool`'u artırmadan `--threads/--limit` artırmak ek bağlantı açmaz, sadece kuyruk oluşturur.
- **Hesap başına sınır:** tdl bir çalıştırmada bir oturum/hesap kullanır (`-n`). Çoklu hesap = farklı `-n` ile `tdl login -n hesap2` ve **paralel ayrı süreçler** (her süreç kendi `--pool` bağlantılarıyla). `--ns` tek süreçte çok hesap paralelliği sağlamaz.
- **En yüksek hız tarifi:**
  ```bash
  # tek hesap, tek büyük dosya / çok dosya:
  tdl -n hesap1 up -p /veri --chat @arsiv \
      --threads 4 --limit 4 --pool 16 \
      --proxy socks5://user:pass@host:port

  # çok hesap: her hesap ayrı süreç, ayrı namespace (kendi flood/rate limiti)
  tdl -n hesap1 up -p /veri/a --to '@arsiv' --threads 4 --limit 4 --pool 16 &
  tdl -n hesap2 up -p /veri/b --to '@arsiv' --threads 4 --limit 4 --pool 16 &
  ```
  `-t 4 -l 4 --pool 16` → 16 parça / 16 bağlantı (bağlantı başına 1×512 KB = 512 KB in-flight; gotd'un "bağlantı başına 1 MiB güvenli" sınırının altında). Daha fazlası için `--pool`'u 24–32'ye çıkarıp `-l`/`-t`'yi buna uygun ayarlayın; `-429`/bağlantı kopması artarsa düşürün.
- **Darboğazlar:** tek hesapta flood/premium sınırı; regular DC adresleri (media-only'a göre gotd yorumunda ~%20 daha yavaş iddiası ⚠️); `--pool` bağlantı başına 1 istek kuralı; `--limit` düşük kalırsa thread'ler boşta; `--part-size` artık yok (512 KB sabit); `tdl` kendi `uploader.NewUploader`'ını kurar, gotd'nin `Client.Uploader()` medya-only havuzunu kullanmaz.

### 5.2 `gotd/td` upload paketi ve `Client.Uploader()` ✅

İki seviye vardır; karıştırmamak gerekir:

**(a) `uploader.NewUploader(rpc)` — tek bağlantı, `WithThreads`.** Güncel master (`v0.180.0`, 13 Ara 2026; `telegram/uploader/`):
- Varsayılan parça boyutu **otomatik**: ≤10 MB → **128 KB**; >10 MB veya boyut bilinmiyorsa → **512 KB** (`computePartSize`). `WithPartSize` otomatik seçimi kapatır.
- `WithThreads(n)` yorumu (kritik): *"By default, as many parts as fit into **1 MiB**, the limit of one connection in Telegram Desktop (`kMaxUploadPerSession`): the speed of an upload is about the **bytes in flight divided by the round-trip time**. More on one connection risks transport error **-429** (transport flood), which closes it: to send more at a time, send through several connections, e.g. `telegram.Client.Uploader`."* 📄/✅ TDLib/gotd kaynağındaki bu cümle, bu raporun §1'deki modelini doğrudan destekler.
- `inFlightBudget = 1 MiB`; `WithThreads` verilmezse thread sayısı = `max(1, 1 MiB / partSize)` (512 KB parçada 2, 128 KB'da 8; parça sayısıyla sınırlanır).
- Her parça `UploadSaveBigFilePart`/`UploadSaveFilePart`; `FloodWait` otomatik beklenir; `false` dönüşte tekrar denenir; retry `MAX_PART_RETRY_COUNT` benzeri yok, `tdsync.NewCancellableGroup` ile iptal edilebilir.
- **`GetConfig`/appConfig'ten parça limiti:** v0.140.0'da `partsLimit = constant.UploadMaxParts` (4000) sabit; 512 KB × 4000 = 2 GB tavan. ⚠️ Premium 8000 parça desteği bu pakette açıkça yok (teleproto/TDLib'de var).

**(b) `telegram.Client.Uploader()` — çok bağlantılı havuz (güncel master; v0.180.0).** `telegram/upload.go`:
- `Options.UploadPoolSize` varsayılan **8** (`defaultUploadPoolSize = 8`, "as the upload sessions of Telegram Desktop").
- `Options.FileDCRegularOnly = false` (varsayılan) ise havuz, home DC'nin `help.getConfig`'te listelenen **media-only adreslerine** bağlanır; `FileDCRegularOnly=true` regular adreslere zorlar.
- Yorum: *"one part per connection at a time, as the upload sessions of Telegram Desktop. ... uploads through the regular addresses stop at about **42 MiB/s**, through the media-only ones they reached **51 MiB/s with 8 connections and 55 with 16**."* ⚠️ Bu gotd yazarının ölçüm iddiasıdır; bağımsız doğrulanmadı ve tdl'nin pinlediği v0.140.0'da bu API yoktur.
- Yorum: *"An uploader over `Client.API()` sends everything over the primary connection, where Telegram may close the connection with transport error -429 ... once a few MiB are in flight; so it keeps 1 MiB in flight by default, and this one `Options.UploadPoolSize` parts."* ✅
- Havuz `pool.DC` ile `MaxConnRequests=1` (bağlantı başına 1 istek) oluşturulur; istekler round-robin dağıtılır. `uploadPools.media = !c.fileRegularOnly`.
- v0.140.0 (tdl'nin sürümü) ile fark: o sürümde `telegram/upload.go`/`Client.Uploader()` **yok**; `uploader.NewUploader` varsayılanları **1 thread, 128 KB parça**; `WithThreads` yorumu yalnız "sets uploading goroutines limit per upload". Yani tdl'nin `WithPartSize(512KB).WithThreads(4)` çağrıları bu eski varsayılanları ezmek için gereklidir ✅.

**En yüksek hız tarifi (özel Go aracı, gotd master):**

```go
package main

import (
    "context"
    "os"

    "github.com/gotd/td/telegram"
    "github.com/gotd/td/telegram/auth"
    "github.com/gotd/td/telegram/uploader"
    "github.com/gotd/td/session"
    "github.com/gotd/td/tg"
)

func main() {
    ctx := context.Background()
    client := telegram.NewClient(appID, appHash, telegram.Options{
        SessionStorage: &session.FileStorage{Path: "session.json"},
        UploadPoolSize: 16,          // 16 baglanti (varsayilan 8); media-only adresler
        // FileDCRegularOnly: true,  // regular adreslere zorlamak isterseniz
    })
    _ = client.Run(ctx, func(ctx context.Context) error {
        // Ilk calistirmada telefon/kod ile giris; sonraki calistirmalarda session.json kullanilir.
        flow := auth.NewFlow(
            auth.Constant(phone, password, auth.CodeAuthenticatorFunc(
                func(ctx context.Context, sentCode *tg.AuthSentCode) (string, error) { return code, nil },
            )),
            auth.SendCodeOptions{},
        )
        if err := client.Auth().IfNecessary(ctx, flow); err != nil {
            return err
        }
        f, err := os.Open("film.mkv")
        if err != nil { return err }
        defer f.Close()
        st, _ := f.Stat()

        up := client.Uploader()      // havuz uzerinden: baglanti basina 1 parca, 16 baglanti
        // Istenirse: up = up.WithThreads(16) — zaten havuz boyutuna esit.
        uploaded, err := up.Upload(ctx, uploader.NewUpload("film.mkv", f, st.Size()))
        if err != nil { return err }

        // uploaded (InputFileBig) tekrar kullanilabilir:
        // client.API().MessagesSendMedia(ctx, &tg.MessagesSendMediaRequest{...})
        _ = uploaded
        return nil
    })
}
```

Tek bağlantıda kalmak isteyenler için güvenli üst sınır: `uploader.NewUploader(client.API()).WithPartSize(512*1024).WithThreads(2)` → 1 MiB in-flight (X=2, Y=1). 4 MiB'ı tek bağlantıda zorlamak `-429` riski taşır.

**Darboğazlar:** tek conn'de 1 MiB güvenli in-flight; `-429`; `Client.Uploader()` media-only adres yoksa regular'a düşer; premium 8000 parça desteği belirsiz; `partsLimit` sabit 4000; her istek havuzda 1 bağlantı işgal eder (thread > conn ise kuyruk).

### 5.3 TDLib (C++ / JSON) — referans istemci davranışı ✅

- **API'de genel `uploadFile` yoktur** ✅: güncel `td_api.tl` şemasında `uploadStickerFile`, `preliminaryUploadFile` var; genel dosya yükleme, `sendMessage`/`sendMediaGroup`/`sendDocument` gibi metotlara `InputFile` (path, id, URL) verilince arka planda `FileUploadManager` tarafından yapılır. `preliminaryUploadFile` yalnız öncelikli/ön yükleme içindir; `uploadFile` adlı bir metot aramak yanlış yola götürür. (`preliminaryUploadFile` açıklaması: "the first one for which preliminaryUploadFile was called will be uploaded first".)
- **Upload oturumları:** `NetQueryDispatcher.cpp`:
  ```cpp
  int32 session_count = get_session_count();
  bool is_premium = G()->get_option_boolean("is_premium") || session_count > 1;
  int32 upload_session_count = (raw_dc_id != 2 && raw_dc_id != 4) || is_premium ? 8 : 4;
  int32 download_session_count = is_premium ? 8 : 2;
  ```
  `upload_session_` bir `SessionMultiProxy`'dir; `FileUploader::start_part` istekleri `NetQuery::Type::Upload` ile `DcId::main()`'e yollar; dispatcher bunları `upload_session_`'a verir; `SessionMultiProxy::send` en az `query_count`'lu oturumu (eşitlikte rastgele) seçer ✅. Yani **TDLib upload'ı 8 (premium veya DC 1/3/5) / 4 (non-premium DC2/DC4) ayrı TCP bağlantısına dağıtır**; kullanıcı bunu `setOption` ile değiştiremez (upload_session_count sabit formül).
- **Kaynak limiti:** `FileUploadManager.cpp`: `constexpr int64 MAX_UPLOAD_RESOURCE_LIMIT = 4 << 20;` → **4 MiB toplam in-flight** (greedy mod; `keep_media_order` ise baseline) ✅. Yani 8 bağlantı varsa bağlantı başına ortalama 512 KB uçuşta; 512 KB parçada 8 parça, 64 KB parçada 64 parça.
- **Parça boyutu:** `PartsManager::init`: `part_size_ = 64 << 10` (64 KB); parça sayısı `MAX_PART_COUNT = 4000`'ü aşarken ikiye katlanır, `MAX_PART_SIZE = 512 << 10`'da durur ✅. Sonuç: `≤~256 MB` → 64 KB; `≤~512 MB` → 128 KB; `≤~1 GB` → 256 KB; üstü → 512 KB. Premium'da `MAX_PART_COUNT_PREMIUM = 8000`, `MAX_FILE_SIZE = 512 KB × 8000 = 4 GB`; non-premium pratikte 2 GB ✅. (teleproto bu formüllerin birebir aynısını JS'te uygular.)
- **`setOption` ile performans:** Güncel TDLib seçenek listesinde (`core.telegram.org/tdlib/options`) `max_connections` **yoktur** ✅; `OptionManager.cpp`'de de yok. Upload oturum sayısı/parça boyutu kullanıcı ayarı değildir. İlgili seçenekler: `is_premium` (true ise 8 oturum + 8000 parça + premium hız; sunucu tarafından yönetilir), `premium_upload_speedup` (salt-okunur; `OptionManager.cpp` varsayılanı **10**), `premium_upload_speedup_notify_period`, `use_pfs`, `connection_parameters` (dahili). `FLOOD_PREMIUM_WAIT_X` TDLib tarafından beklenip tekrar denenir.
- **Pratik sonuç:** TDLib tabanlı bir istemci (Telegram Desktop, TDLib kullanan bot/araçlar) "referans" davranışı sergiler: 8/4 bağlantı, 4 MiB in-flight, 64 KB'dan başlayan parçalar. `tdl` (gotd) ve `telegram-upload` (Telethon + paralel chunk) bu oturum mimarisini **taklit etmez**. Saf TDLib kullanmak isteyenler için hazır CLI yerine TDLib bağlamaları (`tdjson`, `python-tdlib` gibi topluluk sarmalayıcıları) veya TDLib'i gömen uygulamalar gerekir; bu rapor kapsamında TDLib için "hız tarifi" = **hiçbir şey ayarlamadan TDLib kullanmak**; yapılabilecek tek şey premium hesap + iyi ağdır. ⚠️ TDLib'in pratik hızı burada ölçülmedi.

### 5.4 Teldrive (tgdrive/teldrive) — çok hesap/bot havuzu ve yüksek hacim ✅

- **Sürüm:** `v2.0.19` (son commit 13 Ara 2026), Go; `gotd/td v0.166.1`; PostgreSQL zorunlu; HTTP API + web arayüzü + rclone entegrasyonu. Tek seferlik CLI upload aracı değil, kalıcı bir depolama servisidir.
- **Yükleme akışı:** İstemci dosyayı HTTP parçalarına böler (**varsayılan `PartSize = 512 * 1024 * 1024` = 512 MiB**; oturum oluşturulurken değiştirilebilir; 7 gün resumable, `uploads.session-ttl=168h`). Her HTTP parçası Telegram'a **tek bir belge** olarak yüklenir: `telegramstore/gotd.go`:
  ```go
  uploader.NewUploader(api).
      WithThreads(threads).                 // upload-threads, varsayilan 8
      WithPartSize(512 * 1024).             // 512 KB Telegram parcasi
      Upload(runCtx, uploader.NewUpload(...))
  ```
  Yani Telegram'a giden parça boyutu 512 KB; Teldrive'ın 512 MiB'lik "part"ı ayrı bir kavramdır (HTTP yükleme birimi). Botsuz düz kullanımda bir dosya 2 GB sınırına tabidir; 512 MiB'lik parçalarla sorun çıkmaz.
- **Çoklu hesap/bot havuzu:** `botgateway/runner.go`: `UploadAwareRunner`. Upload'lar (`OperationUpload`) için **upload-eligible botlar** listelenir; `botLoad.acquire` **bu süreçte en az Telegram bağlantısı uçuşta olan botu** seçer (eşitlikte rotasyon). Uygun bot yoksa kullanıcının kendi hesabına (`fallback`) düşer. Her bot kendi oturumu, kendi token'ı, kendi rate limiter'ı ile ayrı bir "hesap"tır. Bot oturumları şifreli Telethon `StringSession` değerleri olarak DB'de saklanır; `bot-rotation-backend` = `memory` veya `database` (küme geneli koordinasyon).
- **Bağlantı sayısı:** `runWithConnections(..., OperationUpload, threads, ...)` → `RunPooled` → `Factory.PooledAPI(client, accountID, size)` → gotd `client.Pool(size)` (regular DC adresleri) → `tg.NewClient(pool)`; `uploader.WithThreads(threads)` aynı sayıyı kullanır. `upload-threads` varsayılan **8** (1–32), yani varsayılan **8 bağlantı × bağlantı başına 1 istek = 8 parça uçuşta**, bot başına. `threads` sayısı aynı zamanda seçilen botun "kaç bağlantı" rezerve ettiği anlamına gelir (`botLoad.acquire(..., connections)`).
- **Hesap başına rate-limit:** `telegram.rate-limit=true`, `rate-interval=50ms`, `rate-burst=10` → hesap başına saniyede ~20 istek; tüm bağlantılar/istemciler aynı hesap için aynı limiter'ı paylaşır. Bu, çok botlu havuzun neden değerli olduğunu açıklar: **bot sayısı × 20 istek/s** API bütçesi; ayrıca botlar premium olamayacağı için upload'da `FLOOD_PREMIUM_WAIT`/hız sınırı davranışı hesap türüne göre değişebilir ⚠️ (botlarda premium hız avantajı yoktur; resmî doküman `FLOOD_PREMIUM_WAIT`'i "hesap" için tanımlar).
- **Yüksek hacim neden tercih ediliyor:** (1) çok bot/hesap = paralel bağlantı + paralel rate bütçesi, en az yüklü bota yönlendirme; (2) resumable, ID-yeniden kullanılabilir HTTP parça oturumu, kaldığı yerden devam; (3) 512 MiB'lik parçalar + sunucu tarafı kuyruk/worker'lar (River), kümelenebilir; (4) PostgreSQL katalogu + kanal rollover (`channel-part-limit=500000`); (5) istemci tarafı çoklu HTTP yükleme (web'de "concurrent browser uploads", rclone). Tek seferlik 5 GB'lık bir dosyayı hızlıca atmak için ağır bir kurulumdur; arşiv/dağıtık depolama için tasarlanmıştır.
- **En yüksek hız tarifi:** `telegram.upload-threads: 16` (16 bağlantı/bot; 32'ye kadar), yeterli sayıda upload-eligible bot ekleyin (bot başına ayrı rate limit ve bağlantı havuzu), `rate-interval`'ı düşürmeyin (flood riski), `download-bots` upload'ı etkilemez; HTTP parçalarını istemciden paralel gönderin (rclone `--transfers`). Docs: "Change concurrency only after measuring the bottleneck" 📄.
- **Darboğaz:** bot sayısı ve hesap başına rate limit; regular DC adresleri (media-only havuzu kullanılmıyor); `upload-threads > bot sayısı × sağlıklı bağlantı` olması; PostgreSQL; botların 2 GB Dosya limiti; sunucu CPU'su (BLAKE3 hash, `hashing-enabled`).

### 5.5 `telegram-upload` (Nekmo/telegram-upload) — Telethon tabanlı CLI, paralel chunk

- **Kod:** `telegram_upload/client/telegram_upload_client.py`: `PARALLEL_UPLOAD_BLOCKS = get_environment_integer('TELEGRAM_UPLOAD_PARALLEL_UPLOAD_BLOCKS', 4)`; `class TelegramUploadClient(TelegramClient)` içinde `upload_semaphore = asyncio.Semaphore(parallel_upload_blocks)`; `upload_file` dosyayı 512 KB (veya Telethon'un boyut kuralına göre 128/256 KB) parçalara böler, her parça için `SaveBigFilePartRequest`/`SaveFilePartRequest` üretip `create_task` ile gönderir; görev bitince semaphore bırakılır. Yani **tek Telethon bağlantısı üzerinde X paralel parça** — `ornek_hizli_yukle.py` betiğiyle aynı desen. `cryptg` `requirements.txt`'te zorunludur.
- **Benchmark (resmî docs, 600 Mibps hat, i7-3770K, 20 GiB RAM; 10 tekrar):**
  - 2 GiB: 1 chunk **4,6 MiB/s** → 2: 9,1 → 3: 13,1 → 4: 17,7 → 8: 38,0 → 10: **48,4 MiB/s** (42,5 sn).
  - 200 MiB: 1: 1,5 → 10: 13,4 MiB/s. 20 MiB: 1: 2,1 → 10: 16,9 MiB/s.
  - Kaynak: <https://docs.nekmo.org/telegram-upload/upload_benchmark.html>; paralel chunk'lar v0.7.0'da (Haz 2023) eklenmiş (#140).
- **Hız tarifi:** `TELEGRAM_UPLOAD_PARALLEL_UPLOAD_BLOCKS=8..10 telegram-upload ...`; `cryptg` kurulu olmalı. (Docs'taki eski örnek `PARALLEL_UPLOAD_BLOCKS` yazıyor; güncel kod `TELEGRAM_UPLOAD_PARALLEL_UPLOAD_BLOCKS` okuyor; ikisi de aynı varsayılana düşer.)
- **Sınırlar:** CLI'ın forum topic / özel video attribute / `thumb` desteği bu incelemede doğrulanmadı; `telegram_upload/management.py` ve `send_files` imzasına bakılmalı. Kendi gönderim mantığınız (caption, `reply_to` topic, `DocumentAttributeVideo`, kapak) varsa `TelegramUploadClient`'ı alt sınıflayıp `upload_file`'ı çağırmak veya `ornek_hizli_yukle.py`'yi kullanmak daha esnektir.
- **Bakım:** 0.7.1 (Haz 2023), son commit 2024; bağımlılık `cryptg` + `telethon`.


- **Dosya sırası vs parça paralelliği:** `send_files` dosyaları **seri** işler (`for file in files: send_one_file(...)`); ancak her dosyanın içindeki parçalar, `TelegramUploadClient.upload_file` override'ı sayesinde **paralel** (varsayılan 4 chunk) yüklenir. `--album` modu 10'lu albümleri `upload_file` (paralel) + `UploadMedia` + `SendMultiMedia` ile gönderir. Yani doğru ifade: **"dosya başına seri, dosya içi paralel"**. `FloodWaitError`'da `time.sleep` + tekrar dener; `cryptg` zorunludur. `--caption`, `--thumbnail` gibi seçenekler `management.py`'de; forum topic desteği bu incelemede doğrulanmadı.

---

## 6. Karşılaştırma tablosu

| Araç / kütüphane | Dil | Varsayılan paralellik (tek dosya) | Ayarlanabilir mi? | Max dosya | Kullanım kolaylığı | Hız potansiyeli (tek hesap) | Bakım |
|---|---|---|---|---|---|---|---|
| **Telethon** | Python | **Seri** (X=1), 1 TCP conn; parça 128/256/512 KB | Kısmen: `part_size_kb` (≤512) var; çok bağlantı/paralel parça **kendiniz** (raw + çok istemci) | Sunucu limiti: 2 GB / 4 GB premium | ⭐⭐⭐⭐⭐ | Düşük–Orta (varsayılan); **Yüksek** özel kodla (4 conn × 2 parça) | ✅ Aktif (Codeberg; 1.46.0 Kas 2026, master Ara 2026) |
| **Pyrogram** | Python | 4 worker / 1 media conn (>10 MB); ≤10 MB 1 worker; dosyalar arası 1 | `max_concurrent_transmissions` (dosya); worker sayısı sabit 4; parça sabit 512 KB | 2 GB / 4 GB premium | ⭐⭐⭐⭐ | Orta–Yüksek (4 worker + N dosya = N conn) | ❌ Arşiv (Ara 2024) |
| **Kurigram** | Python | 4 worker / **tek paylaşılan media conn** (>10 MB); dosyalar arası 1 | `max_concurrent_transmissions`; parça sabit 512 KB | 2 GB / 4 GB premium | ⭐⭐⭐⭐ | Orta (tek conn'de 4×N pipeline) | ✅ Aktif (2.2.28; Ara 2026) |
| **Pyrofork** | Python | Pyrogram ile aynı (4 worker, ayrı conn) | `max_concurrent_transmissions` | 2 GB / 4 GB premium | ⭐⭐⭐⭐ | Orta–Yüksek | ❌ Arşiv (Tem 2026) |
| **Hydrogram** | Python | **Seri** (worker yok), 1 conn/dosya; dosyalar arası 1 | `max_concurrent_transmissions` (dosya başına conn) | 2 GB / 4 GB premium | ⭐⭐⭐⭐ | Düşük–Orta (tek dosya); çok dosyada iyi | ✅ Aktif (0.2.x) |
| **GramJS** | Node/TS | `workers` (varsayılan `sendFile`=1, `uploadFile` parametre); tek exported conn | ✅ `workers` (≤16 önerilir); parça boyutu otomatik 128/256/512 KB | 2 GB (4000 parça) | ⭐⭐⭐⭐ | Orta–Yüksek (`workers: 8–16`) | ❌ Arşiv (Tem 2026) → teleproto |
| **teleproto** | Node/TS | **8 oturum (premium/DC≠2,4) veya 4**, 4 MiB in-flight, 64 KB→512 KB parça; `workers` opsiyonel | ✅ `downloadPool.upload.sessions` (≤16), `inFlight`, `partSize` (maks), `workers` (≤16 önerilir) | 2 GB (4000) / 4 GB premium (8000) | ⭐⭐⭐⭐ | **Yüksek** (varsayılan çok bağlantılı) | ✅ Aktif (1.237.0; Ara 2026) |
| **tdl** | Go (gotd) | `--threads 4` × `--limit 2` = 8 parça; `--pool 8` (regular DC), 512 KB sabit | ✅ `-t`, `-l`, `--pool`, `-n` (hesap), `--proxy`, `--delay` | 2 GB (4000 parça; premium 8000 gotd'de belirsiz) | ⭐⭐⭐⭐ (CLI) | **Yüksek** (`-t 4 -l 4 --pool 16`), çok hesapla daha da | ✅ Aktif (v0.20.4; Ara 2026) |
| **gotd `Client.Uploader()`** | Go | **8 conn × 1 parça**, media-only adres, 4 MiB değil 8×512 KB; `NewUploader` tek conn 1 MiB | ✅ `Options.UploadPoolSize` (8→16), `FileDCRegularOnly`, `WithThreads`, `WithPartSize` | 2 GB (4000 parça; 512 KB) | ⭐⭐⭐ (kod) | **En yüksek** (16 conn; yorumda 51–55 MiB/s) | ✅ Aktif (v0.180.0; Ara 2026) |
| **TDLib** | C++ | **8 oturum (premium/DC≠2,4) / 4**, toplam 4 MiB, 64 KB→512 KB | ❌ Upload oturum sayısı ayarı yok; `is_premium`, ağ, proxy | 2 GB / 4 GB premium (8000 parça) | ⭐⭐ (entegrasyon) | **Yüksek** (referans davranış) | ✅ Resmî (Telegram) |
| **Teldrive** | Go (gotd) | Bot başına `upload-threads 8` conn × 1 parça; çok bot havuzu; HTTP 512 MiB parça | ✅ `upload-threads` (1–32), bot sayısı, rate-limit, HTTP parçaları | 2 GB/bot-dosya (512 MiB parça) | ⭐⭐ (servis kurulumu) | **En yüksek ölçek** (çok bot/hesap) | ✅ Aktif (v2.0.19; Ara 2026) |
| **telegram-upload** | Python (Telethon) | **4 paralel chunk** (tek conn; >10 MB'da 512 KB); env ile 1–10+ | ✅ `TELEGRAM_UPLOAD_PARALLEL_UPLOAD_BLOCKS` (varsayılan 4) | 4 GB premium (Telethon) | ⭐⭐⭐⭐⭐ (CLI) | **Orta–Yüksek** (2 GiB'da 10 chunk = 48,4 MiB/s) | ⚠️ Düşük (0.7.1, 2023; commit 2024) |

---

## 7. Kütüphane mi ağ mı? — karar rehberi

**Önce teşhis, sonra kütüphane değiştirin.** Sırayla ölçün:

1. **Uplink doygun mu?** `ifconfig`/`nload`/router arayüzünde upload hızı hattın sözleşme hızına yaklaşıyorsa darboğaz ağdır; kütüphane değiştirmek bir şey kazandırmaz. (Örn. 50 Mbps upload'lı bir hatta 6 MB/s görüyorsanız hedefe ulaştınız.)
2. **CPU/kripto doygun mu?** Tek çekirdek %100 ve hız tuhaf biçimde düşükse: Telethon'da **`cryptg` yok** olabilir (🧪 saf Python ~0,2 MB/s, libssl ~5,7 MB/s); Pyrogram'da **`tgcrypto`/`kuricrypt` yok** olabilir. Bu, "kütüphane değiştirmek" değil "kripto arka ucunu değiştirmek" sorunudur ve **en ucuz büyük kazançtır**.
3. **Tek bağlantı / düşük RTT mi?** Aşağıdaki iki durumda kütüphane/bağlantı sayısı gerçekten fark yaratır:
   - **Tek büyük dosya, tek bağlantı, seri (Telethon `upload_file`, GramJS `workers:1`, Hydrogram):** tavan ≈ `part_size / RTT`. 50 ms RTT'de 512 KB parçayla ~10 MB/s; 100 ms'de ~5 MB/s. Aynı ağda 4–8 bağlantılı bir istemci (teleproto, TDLib, gotd `Client.Uploader()`, Kurigram'da çok dosya/4 worker) 3–8 kat daha yüksek çıkabilir. **Burada kütüphane/paralellik belirleyicidir.**
   - **Çok dosya (binlerce küçük/orta dosya):** Dosya başına 1 RTT + kurulum maliyeti; tek istemci tek bağlantıda `send_file` döngüsü yavaştır. Çok istemci/çok bağlantı veya tdl/Teldrive gibi toplu araçlar kazanır.
4. **Flood / `FLOOD_PREMIUM_WAIT` / hesap limiti mi?** Loglarda `FLOOD_WAIT_X` veya `FLOOD_PREMIUM_WAIT_X` görüyorsanız darboğaz sunucu tarafıdır. **Hiçbir kütüphane bunu aşamaz**; aksine paralelliği artırmak flood'ları erken getirir (Telethon FAQ'nin açık uyarısı). Çare: parça/bağlantı sayısını düşürmek, bekleme sürelerine uymak, birden fazla **hesap/bot** kullanmak (Teldrive/çok namespace tdl) veya premium. Resmî doküman `FLOOD_PREMIUM_WAIT`'i "onlarca GB sonra" ve `upload_premium_speedup_upload=10` ile tanımlar 📄; yani uzun soluklu yüksek hacimde non-premium hesabın tavanı ağ/kütüphaneden bağımsız olarak ~10× düşük olabilir (⚠️ pratikte her hesapta aynı ölçüde görülmeyebilir).
5. **Proxy/DC adres seçimi:** Media-only adresler ile regular adresler arasındaki fark (gotd yorumunda ~42 → ~51–55 MiB/s) ve IPv6/IPv4 rotası da "ağ" tarafındadır; ancak kütüphane bunu kullanıp kullanmamakla ayrışır: **gotd `Client.Uploader()` ve TDLib media-only adresleri kullanır; tdl'nin `--pool`'u regular adresleri kullanır; Telethon/Pyrogram ise kendi media endpoint'lerini kullanır** (Pyrogram `PROD_MEDIA`, Telethon'un `ConnectionTcpFull`/DC IP'si). ⚠️ Bu farkın büyüklüğü ağınıza/DC'nize göre değişir.
6. **Disk I/O:** Tek dosyada seri okuma 512 KB'lık parçalar hâlinde yapılır; HDD'de parça okuma gecikebilir. Çok bağlantılı tasarımlar (TDLib/teleproto) dosyayı `pread`/offset okuma ile paralel okuyabilir; Telethon'da tek dosya seri `seek+read` yapar. Yavaş diskte fark eder.

**Kural:** Aynı ağda, `cryptg`/`tgcrypto` kurulu, flood yemeyen bir hesapta **tek büyük dosya** için sıralama tipik olarak şöyledir: `Telethon seri < Hydrogram/GramJS workers=1 < Pyrogram/Kurigram 4 worker < teleproto/TDLib/gotd Uploader (8–16 conn)` ⚠️ (ölçülmedi; model + kaynak koddaki tasarım/iddialara dayanır). Hattınız 30–50 Mbps ise bu sıralamanın ilk üç basamağı **pratikte aynı hızda** görünebilir; 200 Mbps+ ve/veya yüksek RTT'de fark açılır.

---

## 8. Doğrulanamayanlar, riskler ve düzeltmeler

- **Canlı test yok:** Telegram'a karşı hiçbir upload hızı, flood davranışı veya `FLOOD_PREMIUM_WAIT` tetiklenmesi ölçülmedi. Tüm sayısal hız iddiaları ya resmî dokümandan, ya kaynak koddaki yorumlardan, ya da yerel CPU benchmark'ından geliyor.
- **gotd 42/51/55 MiB/s** rakamları `gotd/td` master (`v0.180.0`) `telegram/upload.go` yorumundaki yazar ölçümüdür; bağımsız doğrulanmadı. tdl'nin pinlediği `v0.140.0`'da bu havuz API'si yoktur.
- **TDLib 8/4 oturum, 4 MiB kaynak, 64 KB→512 KB parça, 4000/8000 parça:** kaynak koddan okundu ✅; gerçek hız etkisi ölçülmedi. `is_premium` hesabın sunucu tarafındaki durumuna göre gelir.
- **Telethon tek dosyayı çok bağlantı/çok istemciyle bölme:** verilen `upload_big_parallel` kodu çalıştırılmadı (hesap yok). Aynı `file_id`'nin farklı bağlantılardan parça kabul etmesi TDLib'in mimarisiyle uyumludur; ancak Telethon'da resmî/dokümante bir desen değildir. Aynı `StringSession`'ı çok istemcide kullanmak FAQ'de "multiple connections ... seems to confuse Telegram" uyarısına tabidir; "wrong session ID" uyarısı görülebilir (genelde zararsız denir). Riskli bulursanız çoklu hesap + ayrı oturum veya tek istemcide paralel dosya kullanın.
- **Telethon `send_file`'a `part_size_kb` vermek etkisizdir** (kodla doğrulandı); bazı örneklerde yanlışlıkla böyle kullanıldığı görülür.
- **Hydrogram:** master `0.2.1.dev`, PyPI `0.2.0`; incelenen davranış master'daki `save_file`'a aittir. Gelecekte worker eklenirse değişebilir.
- **Pyrofork:** repo arşivli (Tem 2026), README'de gerekçe/duyuru yok; PyPI 2.3.69, tag v2.4.0. Yeni projeler için Kurigram veya Telethon daha güvenli.
- **tdl `--reupload`:** kodda yok ✅. Kullanıcı sorusundaki `--reupload`, `--limit`, `--pool`, `--ns` listesinden yalnız `--limit`, `--pool`, `--ns`, `--threads`, `--proxy` mevcut; "reupload" `tdl forward`'ın iç mantığıdır (foto/doküman klonlama).
- **"TDLib tabanlı araçlar: tdl" varsayımı yanlış:** tdl = gotd/td; telegram-upload = Telethon; Teldrive = gotd/td. Saf TDLib kullanan hazır CLI bu incelemede doğrulanmadı; TDLib davranışı TDLib'i gömen uygulamalarda (ör. Telegram Desktop) geçerlidir.
- **Teldrive:** bot token'ları, botların premium olamaması ve `FLOOD_PREMIUM_WAIT`/hız sınırı ilişkisi burada test edilmedi; "bot başına 2 GB dosya" sınırı Telegram'ın non-premium 4000×512 KB kuralından çıkarımdır. `upload-threads` ile `Pool(size)` bağlantısının regular DC adreslerine gittiği `factory.PooledAPI → client.Pool` kodundan okundu ✅; `Client.Uploader()` media-only havuzu kullanılmıyor.
- **CPU benchmark'ı:** 30 × 512 KB AES-IGE, tek süreç, Python 3.10, `cryptg 0.5.2`, `telethon 1.46.0`; CPU modeli bilinmiyor; yalnız şifreleme ölçüldü, uçtan uca hız değil. `libssl` yolunun 5,7 MB/s çıkması bu ortamdaki ctypes sarmalayıcısına özgü olabilir; `cryptg` ile aradaki fark yönünde güvenilir, mutlak sayılar makineye göre değişir.
- **Premium hız çarpanı 10:** `core.telegram.org/api/config` örnek appConfig'indeki `upload_premium_speedup_upload: 10` değeridir; gerçek çarpan/koşullar hesaba ve zamana göre değişebilir.

---

## 9. Kaynaklar

**Resmî Telegram dokümanları**
- Upload protokolü, parça kuralları, X/Y kuyruk önerisi, `FLOOD_PREMIUM_WAIT`: https://core.telegram.org/api/files
- AppConfig örneği (`upload_max_fileparts_default=4000`, `upload_max_fileparts_premium=8000`, `upload_premium_speedup_upload=10`): https://core.telegram.org/api/config
- TDLib seçenekleri: https://core.telegram.org/tdlib/options
- TDLib `setOption`: https://core.telegram.org/tdlib/docs/classtd_1_1td__api_1_1set_option.html

**Telethon**
- Kod (Codeberg `v1`, commit `fe20d3ca8b`, 12 Ara 2026): https://codeberg.org/Lonami/Telethon/src/branch/v1
  - `telethon/client/uploads.py` (seri döngü, part size, streamed): https://codeberg.org/Lonami/Telethon/src/branch/v1/telethon/client/uploads.py
  - `telethon/client/telegrambaseclient.py` (`_sender`, varsayılanlar, exported sender): https://codeberg.org/Lonami/Telethon/src/branch/v1/telethon/client/telegrambaseclient.py
  - `telethon/client/users.py` (`_call`, flood/retry): https://codeberg.org/Lonami/Telethon/src/branch/v1/telethon/client/users.py
  - `telethon/network/mtprotosender.py`, `telethon/extensions/messagepacker.py`, `telethon/network/mtprotostate.py` (session id): https://codeberg.org/Lonami/Telethon/src/branch/v1/telethon/network/mtprotosender.py
  - `telethon/utils.py::get_appropriated_part_size`: https://codeberg.org/Lonami/Telethon/src/branch/v1/telethon/utils.py
  - FAQ (paralel upload yok, FloodWait, cryptg, wrong session ID): https://codeberg.org/Lonami/Telethon/src/branch/v1/readthedocs/quick-references/faq.rst
  - Değişiklik günlüğü: https://codeberg.org/Lonami/Telethon/src/branch/v1/readthedocs/misc/changelog.rst
- PyPI `telethon 1.46.0` (17 Kas 2026; `streamed` yok): https://pypi.org/project/Telethon/1.46.0/
- GitHub arşivi (Codeberg'e taşındı): https://github.com/LonamiWebs/Telethon

**Pyrogram ve çatalları**
- Pyrogram (arşiv, 2.0.106): https://github.com/pyrogram/pyrogram ; `save_file`: https://github.com/pyrogram/pyrogram/blob/master/pyrogram/methods/advanced/save_file.py ; `client.py`: https://github.com/pyrogram/pyrogram/blob/master/pyrogram/client.py ; media DC: https://github.com/pyrogram/pyrogram/blob/master/pyrogram/session/internals/data_center.py
- Kurigram (2.2.28): https://github.com/kurigram-org/kurigram ; `save_file`: https://github.com/kurigram-org/kurigram/blob/main/pyrogram/methods/advanced/save_file.py ; `get_session`: https://github.com/kurigram-org/kurigram/blob/main/pyrogram/client.py
- Hydrogram (0.2.x): https://github.com/hydrogram/hydrogram ; `save_file`: https://github.com/hydrogram/hydrogram/blob/dev/hydrogram/methods/advanced/save_file.py ; crypto: https://github.com/hydrogram/hydrogram/blob/dev/hydrogram/crypto/aes.py
- Pyrofork (arşiv, 2.3.69): https://github.com/Mayuri-Chan/pyrofork

**GramJS / teleproto**
- GramJS (arşiv, npm `telegram 2.26.22`): https://github.com/gram-js/gramjs ; upload: https://github.com/gram-js/gramjs/blob/master/gramjs/client/uploads.ts ; sender: https://github.com/gram-js/gramjs/blob/master/gramjs/client/telegramBaseClient.ts
- teleproto (npm `teleproto 1.237.0`, 13 Ara 2026): https://github.com/sanyok12345/teleproto
  - `FileTransfers.ts`: https://github.com/sanyok12345/teleproto/blob/main/teleproto/client/files/FileTransfers.ts
  - `FileUploader.ts`: https://github.com/sanyok12345/teleproto/blob/main/teleproto/client/files/FileUploader.ts
  - `PartsManager.ts`: https://github.com/sanyok12345/teleproto/blob/main/teleproto/client/files/PartsManager.ts
  - `uploads.ts`: https://github.com/sanyok12345/teleproto/blob/main/teleproto/client/methods/uploads.ts
  - `TelegramBaseClient.ts` (`downloadPool`): https://github.com/sanyok12345/teleproto/blob/main/teleproto/client/TelegramBaseClient.ts

**tdl / gotd**
- tdl (v0.20.4; gotd v0.140.0): https://github.com/iyear/tdl ; `cmd/up.go`: https://github.com/iyear/tdl/blob/master/cmd/up.go ; `cmd/root.go`: https://github.com/iyear/tdl/blob/master/cmd/root.go ; `core/uploader/uploader.go`: https://github.com/iyear/tdl/blob/master/core/uploader/uploader.go ; `core/dcpool/dcpool.go`: https://github.com/iyear/tdl/blob/master/core/dcpool/dcpool.go ; `go.mod`: https://github.com/iyear/tdl/blob/master/go.mod
- gotd/td (v0.180.0; 13 Ara 2026): https://github.com/gotd/td
  - `telegram/upload.go` (`Client.Uploader`, 8 conn, media-only, 42/51/55 MiB/s yorumu): https://github.com/gotd/td/blob/v0.180.0/telegram/upload.go
  - `telegram/uploader/uploader.go` (`WithThreads`, 1 MiB): https://github.com/gotd/td/blob/v0.180.0/telegram/uploader/uploader.go
  - `telegram/uploader/part.go` (parça boyutu, `inFlightBudget`, `-429`): https://github.com/gotd/td/blob/v0.180.0/telegram/uploader/part.go
  - `telegram/options.go` (`UploadPoolSize`, `FileDCRegularOnly`): https://github.com/gotd/td/blob/v0.180.0/telegram/options.go
  - `telegram/pool.go`, `pool/options.go` (`perConn=1`): https://github.com/gotd/td/blob/v0.180.0/telegram/pool.go
  - tdl'nin pinlediği v0.140.0 (Client.Uploader yok; varsayılan 1 thread/128 KB): https://github.com/gotd/td/tree/v0.140.0

**TDLib**
- Depo: https://github.com/tdlib/td
- `td/telegram/net/NetQueryDispatcher.cpp` (upload_session_count 8/4): https://github.com/tdlib/td/blob/master/td/telegram/net/NetQueryDispatcher.cpp
- `td/telegram/net/SessionMultiProxy.cpp` (en az yüklü oturum): https://github.com/tdlib/td/blob/master/td/telegram/net/SessionMultiProxy.cpp
- `td/telegram/files/FileUploadManager.cpp` (4 MiB kaynak limiti): https://github.com/tdlib/td/blob/master/td/telegram/files/FileUploadManager.cpp
- `td/telegram/files/PartsManager.h/.cpp` (4000/8000, 512 KB, 64 KB başlangıç): https://github.com/tdlib/td/blob/master/td/telegram/files/PartsManager.h
- `td/telegram/files/FileUploader.cpp` (`NetQuery::Type::Upload`, `DcId::main()`): https://github.com/tdlib/td/blob/master/td/telegram/files/FileUploader.cpp
- API şeması (`preliminaryUploadFile`; genel `uploadFile` yok): https://github.com/tdlib/td/blob/master/td/generate/scheme/td_api.tl
- `OptionManager.cpp` (`premium_upload_speedup` varsayılan 10): https://github.com/tdlib/td/blob/master/td/telegram/OptionManager.cpp

**Teldrive**
- Depo (v2.0.19): https://github.com/tgdrive/teldrive
- `internal/config/config.go` (`upload-threads=8`, rate-limit 50ms/10): https://github.com/tgdrive/teldrive/blob/main/internal/config/config.go
- `internal/telegramstore/gotd.go` (512 KB parça, `WithThreads`, 512 MiB HTTP part): https://github.com/tgdrive/teldrive/blob/main/internal/telegramstore/gotd.go
- `internal/telegramstore/factory.go` (`PooledAPI`): https://github.com/tgdrive/teldrive/blob/main/internal/telegramstore/factory.go
- `internal/botgateway/runner.go` (en az yüklü bot, bot havuzu): https://github.com/tgdrive/teldrive/blob/main/internal/botgateway/runner.go
- Performans dokümanı: https://github.com/tgdrive/teldrive/blob/main/docs/content/docs/advanced/performance.mdx
- Upload dokümanı: https://github.com/tgdrive/teldrive/blob/main/docs/content/docs/using/uploads.mdx

**telegram-upload**
- Depo: https://github.com/Nekmo/telegram-upload ; `send_files`: https://github.com/Nekmo/telegram-upload/blob/master/telegram_upload/client/telegram_upload_client.py ; `management.py`: https://github.com/Nekmo/telegram-upload/blob/master/telegram_upload/management.py ; PyPI 0.7.1: https://pypi.org/project/telegram-upload/

**Yerel benchmark (🧪)**
- `/tmp/research/whl/telethon146` (PyPI `telethon-1.46.0` wheel) + `pyaes 1.6.1` + `cryptg 0.5.2`; Python 3.10.12; `AES.encrypt_ige`, 30 × 512 KB; süreler: cryptg 0,03 s, libssl 2,63 s, saf Python 82,94 s (bu oturumda ölçüldü; tekrarlanabilir).
