# TOPICS_NOTES — Forum konusu (topic) uçları (task-9)

**Tarih:** 16.12.2026 · **Sürüm:** `0.1.0` (değişmedi) · **Sunucu:** `http://127.0.0.1:8099`
**Doğrulama anındaki PID:** `1630257` (güncel PID her zaman `data/server.pid`; panel route'ları eklenince restart ile değişebilir)
**Kapsam:** `tgapi/telegram_manager.py`, `tgapi/models.py`, `tgapi/errors.py`, `tgapi/main.py`, `docs/openapi.json`, bu not.
**Dokunulmayanlar:** `tgapi_client.py`, `mcp_server.py`, `README.md`, `docs/AI_KULLANIM.md`, `llms.txt`, `examples/`, `tests/`, `CONTRACT.md`, sürüm, mevcut uçlar/veri şekilleri.

---

## 1. Ne eklendi?

### 1.1 Uçlar (CONTRACT §10)

| Metot | Yol | Query | Başarı verisi |
|---|---|---|---|
| GET | `/v1/chats/{chat}/topics` | `account?`, `limit` 1..100 (vars. 50), `q?` | `{chat: ChatProfile, items: [TopicItem], count: int}` |
| GET | `/v1/chats/{chat}/topics/{topic_id}` | `account?`; `topic_id` int >= 1 (path) | `{chat: ChatProfile, topic: TopicItem}` |
| GET | `/v1/messages` | mevcutlar + **`topic?`** int >= 1 | değişmedi: `{items: [MessageItem], count: int}` |

- Tümü **salt okunur**; mesaj gönderme/silme yapmaz. Auth mevcut mekanizma (`X-API-Key` / `Authorization: Bearer`); `/v1/health` muafiyeti ve `security: []` korunur.
- `chat` çözümleme mevcut kuralla aynı (`ID`, `@kullanıcıadı`, `me`). Forum olmayan sohbet (kanal, kullanıcı/`me`, normal grup) → **400 `NOT_A_FORUM`** (`retryable=false`, `details.chat`).
- `GET /v1/messages`: `topic` yoksa davranış **aynen eskisi**; `topic` verilirse sohbet forum grubu olmalı (değilse 400 `NOT_A_FORUM`) ve `client.get_messages(entity, limit=limit, offset_id=offset_id, reply_to=topic)` kullanılır. `offset_id` topic ile birlikte çalışır.
- `GET /v1/chats/{chat}/topics/{topic_id}`: önce `messages.GetForumTopicsByIDRequest(peer, [topic_id])`; bulunamazsa/`ForumTopicDeleted` ise `GetForumTopicsRequest(limit=100)` listesinde ID eşleştirme yedeği; yine yoksa **404 `TOPIC_NOT_FOUND`** (`retryable=false`, `details: {chat, topic_id}`).
- `GetForumTopicsRequest(peer=entity, offset_date=None, offset_id=0, offset_topic=0, limit=limit, q=q or None)`; `offset_date=None` tel üzerinde `0` olarak serileşir.
- `ForumTopicDeleted` öğeleri atlanır; `date` ISO-8601 UTC (`...Z`) veya `null`. Sıra Telegram'dan geldiği gibidir.
- `count` **Telegram'ın toplam konu sayısıdır**; General (`id=1`) `items` içinde yer alır ama `count`'a dahil değildir → `len(items) = 9`, `count = 8`. `limit` yalnız `items`'ı sınırlar; `count` toplam kalır (`limit=3` → 3 öğe, `count=8`).

### 1.2 Yeni hata kodları (`tgapi/errors.py`)

| Kod | HTTP | retryable | Mesaj |
|---|---|---|---|
| `NOT_A_FORUM` | 400 | `false` | "Sohbet forum grubu değil: '...'. Topic uçları yalnızca forum gruplarında kullanılabilir." (mesaj uca göre `topic` filtresini anar) |
| `TOPIC_NOT_FOUND` | 404 | `false` | "Forum konusu bulunamadı: {topic_id}" |

Zarf değişmedi: `{ok:false, error:{code, message, retryable, details?}, request_id}`; `X-Request-ID` yanıt başlığı korunur. Doğrulama hataları (`topic=0`, `topic=abc`, `limit=0/101`, `topic_id=abc/0/-1`) mevcut `VALIDATION_ERROR` (422) zarfıyla döner.

### 1.3 Modeller (`tgapi/models.py`)

- `TopicItem`: `id:int, title:str, top_message:int, unread_count:int, closed:bool, pinned:bool, hidden:bool, date:str|null, icon_color:int`
- `TopicsData`: `chat: ChatProfile, items: list[TopicItem], count: int` · `TopicsEnvelope`
- `TopicDetailData`: `chat: ChatProfile, topic: TopicItem` · `TopicDetailEnvelope`
- `ChatProfile` mevcut alanlarıyla kullanıldı: `{id, title, type, username, is_forum}`; `MessagesData`/`MessageItem` değişmedi.

### 1.4 Manager (`tgapi/telegram_manager.py`)

- `chat_profile(entity)` yardımcısı (mevcut `get_chat` çıktısı birebir aynı kaldı), `is_forum_entity(entity)` → `bool(entity.forum)`.
- `get_forum_topics(account, chat, limit=50, q=None)` → `{chat, items, count}`.
- `get_forum_topic(account, chat, topic_id)` → `{chat, topic}`; getByID + limit=100 listesi yedeği.
- `get_messages(..., topic=None)` → `topic` verilirse forum kontrolü + `reply_to=topic`.
- Hata eşleme: flood/`SlowModeWait`/RPC/bağlantı hataları mevcut `_run_telegram` deseniyle `FLOOD_WAIT`/`UPLOAD_FAILED`'a eşlenir; doğrudan `getByID` RPC hatası verirse liste yedeği denenir, o da bulamazsa 404.

### 1.5 OpenAPI (`docs/openapi.json`)

Canlıdan yenilendi (`curl -s http://127.0.0.1:8099/openapi.json > docs/openapi.json`), canlı ile birebir eşit.

- Path sayısı **12 → 14**: `+/v1/chats/{chat}/topics`, `+/v1/chats/{chat}/topics/{topic_id}`.
- Şemalar **+5**: `TopicItem`, `TopicsData`, `TopicsEnvelope`, `TopicDetailData`, `TopicDetailEnvelope` (mevcut şemalarda değişiklik/silme yok).
- Değişen tek mevcut operasyon: `GET /v1/messages` `parameters` listesine `topic` (query, opsiyonel, `minimum: 1`) eklendi; diğer tüm operasyonlar eski haliyle **birebir aynı**.
- `components.securitySchemes`: `ApiKeyAuth`, `BearerAuth` korunuyor; yeni topic operasyonlarında `security` dolu; `/v1/health` `security: []`; `info.version: 0.1.0`, `title: "TG AI Panel"`.
- `docs/openapi.json` write scope'u bu görevdedir; `topics-ai`/`panel-builder` dosyayı ezmemeli (panel route'ları `include_in_schema=False` olmalı).

---

## 2. Örnek curl ve yanıtlar

```bash
KEY=$(grep '^TGAPI_API_KEY=' .env | cut -d= -f2-)
BASE=http://127.0.0.1:8099
```

### 2.1 Regular Show topic listesi

```bash
curl -s -H "X-API-Key: $KEY" "$BASE/v1/chats/-1003930719892/topics"
```

```json
{
  "ok": true,
  "data": {
    "chat": {"id": -1003930719892, "title": "Regular Show (Sürekli Dizi) | Türkçe Dublaj", "type": "supergroup", "username": null, "is_forum": true},
    "items": [
      {"id": 180, "title": "🎬 Sezon 07", "top_message": 256, "unread_count": 0, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T05:44:36Z", "icon_color": 9367192},
      {"id": 154, "title": "🎬 Sezon 06", "top_message": 255, "unread_count": 22, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T05:30:55Z", "icon_color": 16749490},
      {"id": 117, "title": "🎬 Sezon 05", "top_message": 253, "unread_count": 0, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T05:20:01Z", "icon_color": 9367192},
      {"id": 43, "title": "🎬 Sezon 03", "top_message": 251, "unread_count": 12, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T04:47:05Z", "icon_color": 9367192},
      {"id": 14, "title": "🎬 Sezon 02", "top_message": 248, "unread_count": 0, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T04:37:15Z", "icon_color": 16766590},
      {"id": 2, "title": "🎬 Sezon 01", "top_message": 247, "unread_count": 0, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T04:32:43Z", "icon_color": 7322096},
      {"id": 217, "title": "🎬 Sezon 08", "top_message": 245, "unread_count": 0, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T06:05:35Z", "icon_color": 7322096},
      {"id": 81, "title": "🎬 Sezon 04", "top_message": 116, "unread_count": 9, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T05:09:26Z", "icon_color": 16749490},
      {"id": 1, "title": "General", "top_message": 1, "unread_count": 0, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T04:32:42Z", "icon_color": 7322096}
    ],
    "count": 8
  },
  "request_id": "req_..."
}
```

> Not: Başlıklar emoji/içerik içerir (`"🎬 Sezon 07"`); General `id=1` Telegram sırasında **sonda** gelir. Sıra Telegram'dan geldiği gibidir (oluşturma tarihine göre azalan görünüyor).

### 2.2 Arama ve limit

```bash
curl -s -H "X-API-Key: $KEY" "$BASE/v1/chats/-1003930719892/topics?q=Sezon%2007"
# → 200; items: [{"id":180,"title":"🎬 Sezon 07",...}]; count: 1

curl -s -H "X-API-Key: $KEY" "$BASE/v1/chats/-1003930719892/topics?limit=3"
# → 200; items: [180,154,117] (3 öğe); count: 8 (Telegram toplamı)
```

### 2.3 Tek topic

```bash
curl -s -H "X-API-Key: $KEY" "$BASE/v1/chats/-1003930719892/topics/180"
```

```json
{
  "ok": true,
  "data": {
    "chat": {"id": -1003930719892, "title": "Regular Show (Sürekli Dizi) | Türkçe Dublaj", "type": "supergroup", "username": null, "is_forum": true},
    "topic": {"id": 180, "title": "🎬 Sezon 07", "top_message": 256, "unread_count": 0, "closed": false, "pinned": false, "hidden": false, "date": "2026-10-01T05:44:36Z", "icon_color": 9367192}
  },
  "request_id": "req_..."
}
```

- `.../topics/154` → `"🎬 Sezon 06"`, `top_message=255`
- `.../topics/1` → `"General"`, `top_message=1` (getByID boş dönerse limit=100 listesi yedeğiyle)
- `.../topics/316` (Adventure Time) → `"🎬 Ekstralar (Extras)"`, `top_message=317`
- `.../topics/999999` → 404:

```json
{"ok": false, "error": {"code": "TOPIC_NOT_FOUND", "message": "Forum konusu bulunamadı: 999999", "retryable": false, "details": {"chat": "-1003930719892", "topic_id": 999999}}, "request_id": "req_..."}
```

- `.../topics/abc` → 422 `VALIDATION_ERROR` (zarf; `details.errors[0].loc = ["path","topic_id"]`, mesaj "İstek doğrulaması başarısız: path.topic_id: Input should be a valid integer...")

### 2.4 Forum olmayan sohbetler

```bash
curl -s -H "X-API-Key: $KEY" "$BASE/v1/chats/-1004394009245/topics"
```

```json
{"ok": false, "error": {"code": "NOT_A_FORUM", "message": "Sohbet forum grubu değil: '-1004394009245'. Topic uçları yalnızca forum gruplarında kullanılabilir.", "retryable": false, "details": {"chat": "-1004394009245"}}, "request_id": "req_..."}
```

- `GET /v1/chats/me/topics` → 400 `NOT_A_FORUM` (`details.chat = "me"`)
- `GET /v1/chats/-1004394009245/topics/5` → 400 `NOT_A_FORUM`
- `GET /v1/chats/-1009999999999/topics` (bilinmeyen sohbet) → 400 `TARGET_INVALID` (mevcut hedef çözümleme zarfı)
- `GET /v1/chats/-1003930719892/topics?account=nope` → 404 `ACCOUNT_UNKNOWN` (mevcut hesap zarfı)
- Anahtarsız `GET .../topics` → 401 `UNAUTHORIZED`

### 2.5 `GET /v1/messages?topic=`

```bash
curl -s -H "X-API-Key: $KEY" "$BASE/v1/messages?chat=-1003930719892&topic=154&limit=3"
```

```json
{
  "ok": true,
  "data": {
    "items": [
      {"id": 255, "date": "2026-10-01T15:03:58Z", "sender_id": 8880571411, "text": "🎬 Regular Show - S06E09: White Elephant Gift Exchange\n🇹🇷 Türkçe Dublaj | 1080p/720p", "reply_to": {"reply_to_msg_id": 154, "reply_to_top_id": null}, "media": {"type": "video", "document": {"id": 5904487048722522646, "size": 141470020, "name": "temp_S06E09.mp4", "mime": "video/mp4", "mime_type": "video/mp4"}, "has_photo": false}},
      {"id": 254, "date": "2026-10-01T15:03:26Z", "sender_id": 8880571411, "text": "🎬 Regular Show - S06E06: Lift with Your Back\n🇹🇷 Türkçe Dublaj | 1080p/720p", "reply_to": {"reply_to_msg_id": 154, "reply_to_top_id": null}, "media": {"type": "video", "document": {"id": 5904487048722522645, "size": 143055788, "name": "temp_S06E06.mp4", "mime": "video/mp4", "mime_type": "video/mp4"}, "has_photo": false}},
      {"id": 179, "date": "2026-10-01T05:44:35Z", "sender_id": 8880571411, "text": "🎬 Regular Show - S06E28: Dumped at the Altar\n🇹🇷 Türkçe Dublaj | 1080p/720p", "reply_to": {"reply_to_msg_id": 154, "reply_to_top_id": null}, "media": {"type": "video", "document": {"id": 5904487048722522300, "size": 135419204, "name": "Regular Show - S06E28 - Dumped at the Altar.mp4", "mime": "video/mp4", "mime_type": "video/mp4"}, "has_photo": false}}
    ],
    "count": 3
  },
  "request_id": "req_..."
}
```

- `messages?chat=-1003930719892&topic=180&limit=3` → id `[256, 216, 215]`
- `messages?chat=-1003930719892&limit=3` (topic yok) → `[256, 255, 254]` (normal akış; eski davranış)
- `messages?chat=-1003930719892&topic=154&limit=3&offset_id=254` → `[179, 178, 177]`
- `messages?chat=-1004499591562&topic=316&limit=2` → `[317, 316]`
- `messages?chat=-1004394009245&topic=5` → 400 `NOT_A_FORUM` (`details.chat`); `messages?chat=me&topic=5` → 400 `NOT_A_FORUM`
- `messages?chat=-1003930719892&topic=0` (ve `-2`, `abc`) → 422 `VALIDATION_ERROR` (zarf; `details.errors[0].loc = ["query","topic"]`)

---

## 3. Canlı doğrulama sonuçları (salt okunur)

**Yöntem:** `/tmp/topics_verify.py` (stdlib `urllib`, yalnızca `GET`; API anahtarı `.env`'den okunur, loglanmaz). `test` hesabı; `a` hesabı **hiç kullanılmadı**; hiçbir sohbete mesaj gönderilmedi/silinmedi. Toplam **59 kontrol: 59 PASS, 0 FAIL**.

| # | Kontrol | Beklenen | Gözlenen | Sonuç |
|---|---|---|---|---|
| 1 | RS (`-1003930719892`) topics | 9 öğe, `count=8`, `is_forum=true`, `type=supergroup` | 9 öğe, `count=8`; sıra `[180,154,117,43,14,2,217,81,1]` | PASS |
| 2 | RS başlıklar/id'ler | `[1,2,14,43,81,117,154,180,217]`; "🎬 Sezon 07" vb. | birebir; emoji dahil | PASS |
| 3 | `q=Sezon 07` | 1 öğe (180), `count=1` | `[180]`, `count=1` | PASS |
| 4 | `limit=3` | 3 öğe, `count=8` | `[180,154,117]`, `count=8` | PASS |
| 5 | `q=` (boş) | filtre yok → 9 öğe / `count=8` | 9 / 8 | PASS |
| 6 | AT (`-1004499591562`) topics | 13 öğe, `count=12` | 13 öğe, `count=12`; "🎬 Ekstralar (Extras)", "🎬 Sezon 00 (Kısa Bölümler)", "🎬 Sezon 10"…"🎬 Sezon 01", General son | PASS |
| 7 | `topics/180` | "🎬 Sezon 07", `top_message=256` | birebir | PASS |
| 8 | `topics/154` | "🎬 Sezon 06", `top_message=255` | birebir | PASS |
| 9 | `topics/1` (General) | 200 "General", `top_message=1` | birebir (yedek listeyle) | PASS |
| 10 | AT `topics/316` | "🎬 Ekstralar (Extras)", `top_message=317` | birebir | PASS |
| 11 | `topics/999999` | 404 `TOPIC_NOT_FOUND`, `retryable=false`, zarf + `request_id` | birebir | PASS |
| 12 | `topics/abc`, `0`, `-1` | 422 `VALIDATION_ERROR` zarfı | birebir | PASS |
| 13 | Kanal (`-1004394009245`) topics | 400 `NOT_A_FORUM`, `retryable=false` | birebir | PASS |
| 14 | `chats/me/topics` | 400 `NOT_A_FORUM` | birebir | PASS |
| 15 | Kanal `topics/5`, bilinmeyen chat, `account=nope` | 400 `NOT_A_FORUM`; 400 `TARGET_INVALID`; 404 `ACCOUNT_UNKNOWN` | birebir (mevcut zarflar) | PASS |
| 16 | Anahtarsız `/topics`, `/topics/180` | 401 `UNAUTHORIZED` | birebir | PASS |
| 17 | `topics?limit=0`, `limit=101` | 422 `VALIDATION_ERROR` | birebir | PASS |
| 18 | `messages?chat=-1003930719892&topic=154&limit=3` | id `[255,254,179]` | birebir | PASS |
| 19 | `messages?...&topic=180&limit=3` | id `[256,216,215]` | birebir | PASS |
| 20 | `messages?...` (topic yok, limit=3) | eski davranış `[256,255,254]`; `data` yalnız `{items,count}` | birebir | PASS |
| 21 | `messages?chat=-1004394009245&topic=5`, `me&topic=5` | 400 `NOT_A_FORUM` | birebir | PASS |
| 22 | `messages?...&topic=0/-2/abc` | 422 `VALIDATION_ERROR` zarfı | birebir | PASS |
| 23 | `messages?topic=154&limit=3&offset_id=254` | `offset_id` ile `[179,178,177]` | birebir | PASS |
| 24 | `MessageItem` alanları | `{id,date,sender_id,text,reply_to,media}`; `reply_to.reply_to_msg_id=topic` | birebir; `media` değişmedi | PASS |
| 25 | Zarf alanları (hata) | `{ok:false,error:{code,message,retryable,details?},request_id}` | birebir | PASS |
| 26 | Regresyon: `health` | 200, `name="TG AI Panel"`, `version="0.1.0"`, `status="ok"` | birebir | PASS |
| 27 | Regresyon: `accounts`, `chats`, `chats/me`, `messages?chat=me`, `chats/{forum}` | 200, eski şekiller | birebir (`chats/{forum}` `is_forum=true`; `chats/me` `is_forum=false`) | PASS |
| 28 | Bilinmeyen path | 404 `NOT_FOUND` zarfı | birebir | PASS |
| 29 | OpenAPI canlı = `docs/openapi.json` | eşit, 14 path | eşit; 14 path | PASS |
| 30 | `q` ek durumları | `sezon 07` → 1 (180), `count=1`; eşleşmeyen q → `items=[]`, `count=0`; `q=Sezon` → 8; AT `q=Extras` → 316 | birebir | PASS |

**Server log:** doğrulama boyunca `data/server.log`'da hata/warning/exception yok. Server 12:03'te restart edildi; health 200 doğrulandı; süreç ayakta bırakıldı.

### 3.1 QA koşumu (topics-qa)

- `tests/logs/topics_final.log` (12:08): **260 passed, 1 skipped, 1 warning in 13.07s** — `tests/test_api_topics.py` (yeni, salt okunur topic/mesaj testleri) + `tests/test_mcp.py` (`tools/list` 9 araç, `tg_list_topics`, `tg_get_messages(topic=...)`) + regresyon testleri birlikte yeşil. Atlanan 1 test önceki koşullardan devralınan skip; topic testlerinde kalan yok.
- QA'nın ayrıntılı raporu `tests/QA-TOPICS-RAPORU.md` (topics-qa ajanı yazıyor); bu not backend tarafının kendi doğrulamasıdır.

---

## 4. Bilinen sınırlar / notlar

- **`a` hesabı:** Hiç kullanılmadı (kural gereği). Tüm canlı doğrulama `test` hesabıyla, varsayılan hesapla yapıldı; `a` ile topic davranışı test edilmedi.
- **Topic üyeliği/izni:** API ek bir yetki kontrolü yapmaz; Telegram'ın o hesap için döndürdüğü konuları döner. Hesap forum grubuna üye değilse/okuma izni yoksa entity çözümleme mevcut `TARGET_INVALID` (400) veya Telegram RPC hatası `UPLOAD_FAILED` (502) üretebilir; bu durum ayrı bir kodla eşlenmedi.
- **`count` vs `items`:** `count` Telegram'ın toplamı; General (`id=1`) `items`'ta var, `count`'ta yok. `q` verildiğinde `count` arama sonucunu yansıtır (`q=Sezon 07` → 1); `limit` yalnız `items`'ı sınırlar, `count` toplam kalır. İstemciler `len(items)` ile `count`'u karıştırmamalı.
- **Sıra:** Telegram'dan geldiği gibi; General sonda. API sıralama değiştirmez.
- **`q` araması:** Telegram sunucu tarafı arama davranışına bağlı (başlık içi); emoji/diakritik/büyük-küçük harf davranışı Telegram'a aittir, API'de ek normalize yok (yalnız baştaki/sondaki boşluk kırpılır; boş `q` yok sayılır).
- **`topics/{id}` yedeği:** `GetForumTopicsByIDRequest` bazı ID'lerde (ör. General `1`) boş dönebilir; bu durumda `limit=100` listesinde eşleştirme yapılır. İlk 100 dışındaki bir konu getByID ile bulunamazsa 404 dönebilir (pratikte getByID doğrudan bulur; 999999 → 404).
- **`messages?topic=`:** `reply_to=topic` sunucu tarafında filtreler; topic'in var olup olmadığı ayrıca doğrulanmaz (geçerli forum grubunda var olmayan topic → boş liste dönebilir; `topics/{id}` ile 404 alınabilir). `topic` yalnız forum grubunda kabul edilir; normal sohbet/kanal/`me` → 400 `NOT_A_FORUM`.
- **Flood/limitler:** Topic çağrıları `_run_telegram` üzerinden geçer; kısa flood'da bekler, `TGAPI_MAX_FLOOD_WAIT_S` aşılırsa 429 `FLOOD_WAIT` (retryable), diğer RPC hataları 502 `UPLOAD_FAILED` (retryable). Canlı testte flood tetiklenmedi.
- **Kapsam dışı (diğer ajanlar):** `tgapi_client.py` (`topics`, `messages --topic`), `mcp_server.py` (`tg_list_topics`, `tg_get_messages` topic), `README.md`, `docs/AI_KULLANIM.md`, `llms.txt`, `examples/`, `tests/` bu görevin dışında; bu not yalnız backend davranışını belgeler. `CONTRACT.md` §10 referans alındı.
- **Restart:** Doğrulama sırasında PID `1630257` idi. `panel-builder` panel route'larını ekleyip restart ederse PID değişir; güncel PID `data/server.pid`'den okunmalı. Panel route'ları `include_in_schema=False` olduğu sürece OpenAPI 14 path kalır; değişirse `docs/openapi.json` canlıdan yenilenmelidir.
