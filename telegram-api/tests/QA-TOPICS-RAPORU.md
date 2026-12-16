# QA — Topic (forum konusu) eki raporu

**Görev:** `task-11` — TG AI Panel Topic QA (CONTRACT §10; salt okunur topic/mesaj testleri, MCP 9 araç, regresyon).
**Tarih:** 16.12.2026 (TSİ ~12:00–12:13) · **Sunucu:** `http://127.0.0.1:8099` (topics-backend, PID 1630257) · **Hesap:** yalnız `test`
**Kapsam dosyaları:** `tests/test_api_topics.py` (yeni, 55 test), `tests/test_mcp.py` (16 → 25 test), `tests/logs/topics_final.log`, bu rapor.
**Dokunulmayanlar:** `tgapi/**`, `docs/**`, `README.md`, `llms.txt`, `examples/**`, `tgapi_client.py`, `mcp_server.py`, `data/**`, `tests/QA-RAPORU.md` (yalnız sonuna "Topic eki" eklendi).

> **Kural uyumu:** Topic testlerinin tamamı **salt okunur GET**'tir. Bu ek boyunca gruplara (veya `me`'ye) **mesaj gönderilmedi**, **silme yapılmadı**, `a` hesabı kullanılmadı, sunucu QA tarafından durdurulmadı/başlatılmadı, büyük dosya oluşturulmadı. Gönderim yapan `test_api_uploads.py` / `test_api_media.py` kural gereği koşulmadı.

---

## 1. Özet

| Ölçüt | Sonuç |
|---|---|
| Koşulan komut | `TGAPI_QA_TOKEN=topics-qa .venv/bin/python -m pytest tests/test_api_topics.py tests/test_mcp.py tests/test_api_health_auth.py tests/test_api_errors.py tests/test_api_reads.py tests/test_api_resilience.py tests/test_unit_*.py -q` |
| Sonuç | **260 passed, 1 skipped, 0 failed** (13.07 s) — log: `tests/logs/topics_final.log` |
| Yeni test | `tests/test_api_topics.py`: **55** test (35 fonksiyon + parametreler) |
| Güncellenen test | `tests/test_mcp.py`: 16 → **25** test (+9: 8 yeni test + 1 yeni eksik-parametre vakası; `tools/list` 8 → 9 araç) |
| Regresyon | `test_api_health_auth` 27, `test_api_errors` 27, `test_api_reads` 14, `test_api_resilience` 3 (2 geçti + 1 bilinen skip), unit 110 (21+37+52) — hepsi yeşil |
| Tek skip | `test_api_resilience.py::test_restart_persistence` — sunucuyu durdurmak backend/root koordinasyonu gerektirir (bilinen skip; CONTRACT §7) |
| P0 / P1 / P2 | **0 / 0 / 0** (açık bulgu yok; aşağıdaki "gözlemler" sözleşmeye uygun davranışlardır) |
| Kalan mesaj | **Bu ek için yeni mesaj yok**: `me` son mesaj id **479** (QA mesajları 452–479, 24 adet) değişmedi; gruplarda son mesaj RS **256**, AT **321**; silme 0 |

**Kısa değerlendirme:** CONTRACT §10'un üç ucu (`GET /v1/chats/{chat}/topics`, `.../topics/{topic_id}`, `GET /v1/messages?...&topic=`), hata kodları (`NOT_A_FORUM`, `TOPIC_NOT_FOUND`, `VALIDATION_ERROR`, `TARGET_INVALID`, `ACCOUNT_UNKNOWN`, `UNAUTHORIZED`), OpenAPI genişlemesi (14 path, 5 yeni şema, `topic` parametresi) ve MCP yüzeyi (9 araç) canlıda doğrulandı; tümü sözleşmeye uygun.

---

## 2. Eklenen / güncellenen testler

### 2.1 `tests/test_api_topics.py` — 55 test (yeni, tamamı GET)

| Grup | Testler | Adet |
|---|---|---|
| Topic listesi | `test_topics_list_regular_show`, `..._default_account`, `..._q_filter`, `test_topics_list_q_empty_and_no_match`, `..._limit`, `..._limit_validation[0,101,-1,abc]`, `..._adventure_time`, `..._non_forum_400`, `test_topics_unknown_chat[4 yol]`, `test_topics_unknown_account_404[3 uç]` | 18 |
| Tek konu (detail) | `test_topic_detail_regular_show_180`, `..._154`, `..._general`, `..._not_found_404`, `..._invalid_id_422[abc,0,-5,1.5]`, `..._non_forum_400` | 9 |
| Mesajlar + `topic` | `test_messages_topic_154`, `..._180`, `..._2`, `..._pagination_offset_id`, `test_messages_without_topic_unchanged`, `..._topic_non_forum_400`, `..._topic_validation_422[0,-1,abc]`, `test_messages_topic_errors_request_id` | 10 |
| Auth / salt okunurluk | `test_topics_require_auth_401[3 uç]`, `test_topics_bearer_auth_allowed`, `test_topics_read_only_method_not_allowed[POST/PUT/PATCH/DELETE ×2]` | 10 |
| OpenAPI | `test_openapi_has_14_paths_and_topic_paths`, `test_openapi_has_topic_schemas`, `test_openapi_messages_topic_parameter` | 3 |
| Regresyon | `test_regression_health` (`name="TG AI Panel"`), `..._chats_list`, `..._messages_me`, `..._openapi_200`, `..._auth_401` | 5 |

### 2.2 `tests/test_mcp.py` — 16 → 25 test

- `tools/list`: artık **9 araç** (`EXPECTED_TOOLS`'a `tg_list_topics` eklendi); test `test_mcp_tools_list_has_eight_tools_with_schemas` → `test_mcp_tools_list_has_nine_tools_with_schemas` olarak güncellendi. Yeni şema kontrolleri: `tg_list_topics` (`chat` zorunlu, `account`/`limit` 1..100/`q` opsiyonel), `tg_get_messages.topic` (opsiyonel integer ≥1), mevcut zorunlu alan kontrolleri korundu.
- Yeni testler: `test_mcp_tg_list_topics_call`, `..._q_filter`, `..._non_forum_is_error` (`me`), `..._unknown_chat_is_error`, `test_mcp_tg_get_messages_topic_call` (`topic=154`), `..._topic_non_forum_is_error`, `test_mcp_tg_get_messages_invalid_topic_is_error[0,"abc"]`; eksik parametre listesine `("tg_list_topics", {})` eklendi.
- Mevcut 16 testin tamamı (health, list_accounts, get_messages, job hataları, bilinmeyen araç, eksik parametre, geçersiz tip, olmayan dosya, `examples/mcp_test.py`) değişmeden geçti. `examples/mcp_test.py` (topics-ai kapsamı; 9 araçlı yeni hâliyle) `test_examples_mcp_test_script` içinde alt süreç olarak koştu ve **geçti** (exit 0).

---

## 3. Doğrulanan davranışlar (canlı kanıt)

### 3.1 `GET /v1/chats/{chat}/topics`

| Vaka | Beklenen (CONTRACT §10.1 / task-11) | Canlı sonuç |
|---|---|---|
| Regular Show `-1001234567001`, `account=test` | 200, zarf, chat forum, `count=8`, 9 öğe (General id=1 + 8 sezon) | ✅ `chat={id:-1001234567001, is_forum:true}`, `count:8`, 9 öğe; sıra `[180,154,117,43,14,2,217,81,1]`; başlıklar `🎬 Sezon 07/06/05/03/02/01/08/04` + `General`; `top_message`: 180→256, 154→255, 117→253, 43→251, 14→248, 2→247, 217→245, 81→116, 1→1 |
| Alan tipleri | `id/top_message/unread_count` int, `closed/pinned/hidden` bool, `date` ISO-8601 UTC\|null, `icon_color` int | ✅ 9 öğenin tümü (tarihler `...Z`, `icon_color` int); General `id=1`, `title="General"`, `top_message=1` |
| `q=Sezon 07` (+ `sezon 07`) | yalnız eşleşen(ler) | ✅ 1 öğe: `[180]` `"🎬 Sezon 07"`, `count=1`; küçük harf de aynı |
| `q=""` / eşleşmeyen q | boşsa yok / boş liste | ✅ `q=""` → tam liste (9 öğe, count 8); eşleşmeyen → `items=[]`, `count=0` |
| `limit=3` / `limit=1` | en fazla 3 / 1 öğe; `count` toplam | ✅ `[180,154,117]`, `count=8`; `limit=1` → `[180]`, `count=8` |
| `limit` sınırları | 1..100 | ✅ `0, 101, -1, "abc"` → 422 `VALIDATION_ERROR` zarfı (`retryable=false`) |
| Adventure Time `-1001234567003` | 13 öğe, `count=12`; 316 Extras, 300 Sezon 00, 285 Sezon 10, 2 Sezon 01, 30/58/86/114/168/213/240/269 Sezon 02–09 | ✅ 13 öğe, `count:12`, sıra `[1,316,300,285,269,240,213,168,114,86,58,30,2]`; başlıklar: `General`, `🎬 Ekstralar (Extras)`, `🎬 Sezon 00 (Kısa Bölümler)`, `🎬 Sezon 10`, `🎬 Sezon 09`…`🎬 Sezon 01` (tüm ID→başlık eşlemesi doğrulandı) |
| `account` verilmez | varsayılan hesap (`test`) | ✅ aynı liste (9 öğe, aynı sıra) |

### 3.2 `GET /v1/chats/{chat}/topics/{topic_id}`

| Vaka | Beklenen | Canlı sonuç |
|---|---|---|
| `/topics/180` | 200; `topic.title="🎬 Sezon 07"`, `top_message=256`, chat forum | ✅ `data={chat, topic}`; `topic` 9 alan; liste öğesiyle **alan alan aynı** |
| `/topics/154`, `/topics/1` | — | ✅ 154: `"🎬 Sezon 06"`, `top_message=255`; 1: `"General"`, `top_message=1` |
| `/topics/999999` | 404 `TOPIC_NOT_FOUND` (`retryable=false`) | ✅ mesaj `"Forum konusu bulunamadı: 999999"` (sözleşme ifadesini içerir), `details={chat,topic_id}` |
| `/topics/abc`, `/topics/0`, `/topics/-5`, `/topics/1.5` | 422 zarfı | ✅ 422 `VALIDATION_ERROR` (`details.errors` ile) |
| Forum olmayan `-1001234567002` / `me` | 400 `NOT_A_FORUM` (`retryable=false`) | ✅ list ve detay uçlarında; mesaj `"Sohbet forum grubu değil: '…'…"` |
| Bilinmeyen sohbet `-1009999999999`, `@yok_boyle_kullanici_xyz` | 400/404 zarf (`TARGET_INVALID`/`NOT_FOUND`) | ✅ 400 `TARGET_INVALID` (`retryable=false`), list ve detay |
| Anahtarsız | 401 | ✅ 401 `UNAUTHORIZED` (list, detay, `messages?topic=`) |
| `account=yok` | 404 `ACCOUNT_UNKNOWN` | ✅ list, detay, `messages?topic=` |
| Salt okunurluk | yalnız GET | ✅ `POST/PUT/PATCH/DELETE` topic uçları → 405 zarfı; OpenAPI'de topic path'lerinde yalnız `get`, DELETE operasyonu yok |

### 3.3 `GET /v1/messages` + `topic`

Yanıt şekli her vakada **`{"items":[…], "count":n}`** (ek alan yok; `count == len(items)`), öğeler CONTRACT §4.4 şekli (`id,date,sender_id,text,reply_to,media:{type,document,has_photo}`, `document:{id,size,name,mime}`).

| Vaka | Beklenen | Canlı sonuç |
|---|---|---|
| `chat=-1001234567001&topic=154&limit=3` | [255, 254, 179], her `reply_to` konu 154 | ✅ `[255,254,179]`; her biri `reply_to={reply_to_msg_id:154, reply_to_top_id:null}`; metinler `S06E09`, `S06E06`, `S06E28` |
| `topic=180&limit=3` | Sezon 07 mesajları | ✅ `[256,216,215]`; her `reply_to_msg_id=180`; metinler `S07E14`, `S07E36`, `S07E35` |
| `topic=2&limit=3` | Sezon 01 mesajları | ✅ `[247,13,12]`; her `reply_to_msg_id=2`; metinler `S01E12`, `S01E11`, `S01E10` |
| `topic=154&offset_id=179&limit=3` | sayfalama | ✅ `[178,177,176]`, hepsi reply 154 |
| `topic` yok (`limit=3`) | normal liste (eski davranış) | ✅ `[256,255,254]`; 256→konu 180, 255/254→konu 154 (filtresiz, birden çok konu karışık) |
| Forum olmayan / `me` + `topic` | 400 `NOT_A_FORUM` | ✅ mesaj `"Sohbet forum grubu değil: '…'. \`topic\` filtresi…"`; `retryable=false` |
| `topic=0`, `-1`, `"abc"` | 422 | ✅ 422 `VALIDATION_ERROR` zarfı |
| `account=yok` / bilinmeyen chat | 404 `ACCOUNT_UNKNOWN` / 400 `TARGET_INVALID` | ✅ |

**Not (filtrasyon semantiği):** `topic` filtresi `reply_to_msg_id == topic` (veya `reply_to_top_id == topic`) olan mesajları döndürür; konu kök mesajları (154/180/217) ve başka konuların mesajları dönmez. `topic=180`'de 256'nın (`reply_to_msg_id=180`) en yeni mesaj olması nedeniyle ilk sırada gelmesi beklenen davranıştır.

### 3.4 Hata zarfı / `request_id`

- Hata yanıtlarının tamamı `{ok:false, error:{code,message,retryable,details?}, request_id}` + `X-Request-ID` başlığı; `details` dict; `data` yok.
- `X-Request-ID: qa-topics-err-0001/0002` → gövde `request_id` ve yanıt başlığı aynen yankılandı (404 `TOPIC_NOT_FOUND`, 400 `NOT_A_FORUM`).

### 3.5 OpenAPI (`/openapi.json`)

- **14 path** (eski 12 + `/v1/chats/{chat}/topics` + `/v1/chats/{chat}/topics/{topic_id}`); başka yol eklenmemiş/çıkmamış.
- Topic path'lerinde yalnız `get`; güvenlik gereksinimi var; 200 → `TopicsEnvelope` / `TopicDetailEnvelope`; 400/401/404 → `ErrorEnvelope`.
- List params: `chat` (path, zorunlu), `account` (query), `limit` (query, int, min 1, max 100, default 50), `q` (query); detail params: `chat` (path), `topic_id` (path, int ≥1, zorunlu), `account`.
- **5 yeni şema**: `TopicItem` (9 alan; `id,title,top_message` required; `date` string|null; `icon_color` int), `TopicsData` (`chat→ChatProfile`, `items→TopicItem[]`, `count`; üçü required), `TopicDetailData` (`chat`, `topic→TopicItem`), `TopicsEnvelope` (`data→TopicsData`), `TopicDetailEnvelope` (`data→TopicDetailData`); `ChatProfile.is_forum` boolean.
- `GET /v1/messages`: `topic` query parametresi **opsiyonel integer ≥1** (`anyOf: [{type:integer, minimum:1}, {type:null}]`); eski `chat/account/limit/offset_id` parametreleri korunmuş; 200 yanıtı `MessagesEnvelope`, `MessagesData` şekli değişmemiş (ek alan yok).

### 3.6 MCP (`mcp_server.py`, stdio alt süreç — CONTRACT §10.5)

| Vaka | Sonuç |
|---|---|
| `tools/list` | ✅ **9 araç**: `tg_health`, `tg_list_accounts`, `tg_upload_file`, `tg_send_message`, `tg_get_job`, `tg_wait_job`, `tg_list_chats`, `tg_get_messages`, `tg_list_topics`; adlar benzersiz, tümünde description + object inputSchema |
| `tg_list_topics` şeması | ✅ `chat` required (tek zorunlu); `account`, `limit` (int 1..100), `q` (string) opsiyonel |
| `tg_get_messages` şeması | ✅ `topic` (int, min 1) opsiyonel; `chat` required; eski alanlar korunmuş |
| `tg_list_topics {chat:"-1001234567001", limit:3}` | ✅ `isError=false`, zarf `ok=true`, `chat.is_forum=true`, `items` 3 öğe `[180,154,117]`, `count=8`; öğe alan/tipleri doğru; `180="🎬 Sezon 07"` |
| `tg_list_topics {chat:"-1001234567001", q:"Sezon 07"}` | ✅ `isError=false`, `items=[180]`, `count=1` (q MCP'den API'ye iletilir) |
| `tg_get_messages {chat:"-1001234567001", topic:154, limit:3}` | ✅ `isError=false`, `items=[255,254,179]`, `count=3`; her `reply_to` 154 |
| `tg_list_topics {chat:"me"}` | ✅ `isError=true`, `ok=false`, `error.code="NOT_A_FORUM"`, `retryable=false`, `request_id` var |
| `tg_list_topics {chat:"-1009999999999"}` | ✅ `isError=true`, `error.code="TARGET_INVALID"` |
| `tg_get_messages {chat:"me", topic:1}` | ✅ `isError=true`, `error.code="NOT_A_FORUM"` |
| `tg_get_messages {chat:…, topic:0}` / `topic:"abc"` | ✅ `isError=true`, `error.code="VALIDATION_ERROR"` (MCP argüman doğrulaması) |
| `tg_list_topics {}` (eksik `chat`) | ✅ `isError=true` + hata zarfı (`request_id` dahil) |
| Mevcut MCP testleri | ✅ `tg_health`, `tg_list_accounts`, `tg_get_messages` (`me`), `tg_get_job` bilinmeyen, bilinmeyen araç, eksik parametreler, geçersiz tip, olmayan dosya (job/mesaj oluşmaz), `examples/mcp_test.py` — tümü yeşil |

### 3.7 Regresyon (yeni ek mevcut davranışları bozmadı)

- `GET /v1/health` (anahtarsız): 200, `name="TG AI Panel"`, `status="ok"`, `version="0.1.0"`, `default_account="test"`, `jobs/accounts/time/uptime_s/cryptg/aes_backend` alanları mevcut.
- `GET /v1/chats?account=test&limit=5`: 200, `items` ≤5, `count==len(items)`, eski alanlar.
- `GET /v1/messages?chat=me&account=test&limit=3` (`topic` yok): 200, eski `{items,count}` şekli.
- `GET /openapi.json`: 200, OpenAPI 3.x, `info.version="0.1.0"`.
- `GET /v1/chats` anahtarsız: 401 `UNAUTHORIZED`.
- `tests/test_api_health_auth.py` (27), `test_api_errors.py` (27), `test_api_reads.py` (14), `test_api_resilience.py` (2 + 1 skip), `tests/test_unit_*.py` (110) — **tamamı yeşil**.

---

## 4. Bulgular

**P0: yok · P1: yok · P2: yok.** `topics-backend`'e veya root'a bildirilecek hata bulunmadı.

### Gözlemler (bulgu değil; sözleşmeye uygun / test beklentisini netleştiren notlar)

1. **Liste sırası ve başlıklar:** Task-11 metnindeki örnek listeler bir sıra iddiası taşımıyordu; canlıda sıra **Telegram'ın döndürdüğü `top_message` azalan** sıradır: RS `[180,154,117,43,14,2,217,81,1]` (General son sırada, `top_message=1`), AT `[1,316,300,285,269,240,213,168,114,86,58,30,2]` (General ilk sırada, `top_message=321`). Başlıklar "🎬" önekini içerir (`"🎬 Sezon 06"`, `"🎬 Sezon 00 (Kısa Bölümler)"`, `"🎬 Ekstralar (Extras)"`); `180` başlığı sözleşmedeki gibi tam olarak `"🎬 Sezon 07"`. CONTRACT §10.1 "sıra Telegram'dan geldiği gibidir" dediği için bu uyumludur; testler canlı/sözleşme değerlerini doğrular.
2. **`count` vs `items`:** General (id=1) `items`'a dahil, `count`'a değil → RS 9 öğe / `count=8`, AT 13 öğe / `count=12`. CONTRACT §10.1'de açıkça beklenen davranış.
3. **`q` sayımı:** `q="Sezon 07"` → `count=1`; eşleşmeyen → `count=0`; `limit=3` → `count=8` (Telegram toplamı). Testler bu davranışı doğrular.
4. **Hata mesaj metinleri:** `NOT_A_FORUM` → `"Sohbet forum grubu değil: '…'. Topic uçları…"`, `TOPIC_NOT_FOUND` → `"Forum konusu bulunamadı: 999999"`; CONTRACT §10.4'teki ifadeleri içeren açıklayıcı metinlerdir, uyumludur (testler alt-dize kontrolü yapar).
5. **OpenAPI `TopicItem.required`:** yalnız `id,title,top_message`; çalışma zamanı 9 alanın tamamını döndürür. Uyumlu (ek alanlar opsiyonel/default'lu).
6. **Topic kök mesajları:** `messages?topic=N` yanıtında konu kök mesajı (N) ve başka konuların mesajları dönmez; yalnız `reply_to`'su N olan mesajlar döner. `topic=180`'de 256'nın ilk sırada olması bu semantiğin sonucudur (beklenen).

---

## 5. Sınırlar (QA kapsamı dışında kalanlar)

- **`a` hesabı:** Kural gereği hiç kullanılmadı; topic uçlarının `a` hesabıyla davranışı, üyelik/izin farkları doğrulanmadı.
- **Topic üyeliği/izni:** Topic listesi üyeliğe/izne bağlıdır; test hesabının erişebildiği iki forum grubu (`-1001234567001`, `-1001234567003`) dışında (üye olunmayan/gizli/izinsiz forum) davranış canlıda doğrulanmadı.
- **`me` forum değil:** `me` yalnız 400 `NOT_A_FORUM` vakası olarak doğrulandı; `me`'de topic listesi/detayı başka bir davranış göstermez.
- **`@kullanıcıadı` ile forum çözümleme:** Forum gruplarının `username` alanı `null` olduğundan topic uçlarında `@kullanıcıadı` ile geçerli bir forum grubuna erişim canlı test edilemedi; bilinmeyen `@` hedefi `TARGET_INVALID` olarak doğrulandı (sayısal ID ve `me` kullanıldı).
- **`ForumTopicDeleted` / liste yedeği:** Silinmiş konu olmadığı için `ForumTopicDeleted` atlama ve `getForumTopicsByID` bulunamayınca liste yedeği senaryosu canlıda tetiklenemedi; yalnız `999999 → 404 TOPIC_NOT_FOUND` doğrulandı.
- **`q` araması:** "Sezon 07", "sezon 07", boş ve eşleşmeyen sorgu denendi; özel karakter/unicode/derin arama ve tüm başlık varyasyonları kapsam dışı.
- **Liste sayfalama:** Topic listesinde `offset` parametresi yok (sözleşmede de yok); listeler (9/13 öğe) tek istekte doğrulandı; `limit` 1..100 sınırları doğrulandı.
- **Mesaj sayfalama:** `topic` + `offset_id` bir sayfa ileri (`offset_id=179`) doğrulandı; derin sayfalama yapılmadı.
- **MCP gönderim yolu:** `tg_send_message` / `tg_upload_file` ile topic'li gerçek gönderim MCP üzerinden yapılmadı (bu ek salt okunur; `topic` doğrulaması gönderim tarafında `test_unit_upload_engine.py` + önceki `test_api_uploads.py` kapsamında).
- **CLI / örnek scriptler:** `tgapi_client.py topics` komutu (`topics --chat … --topic-id …`) ve `examples/mcp_test.py` topics-ai kapsamındadır; `examples/mcp_test.py` dolaylı olarak `test_mcp.py` içinde koştu (geçti), CLI komutları ayrıca QA edilmedi.
- **Restart:** `test_restart_persistence` bilinen skip (backend/root koordinasyonu); bu ekte sunucu QA tarafından durdurulmadı/başlatılmadı.

---

## 6. Regresyon notu ve sayılar

| Koşu | Kapsam | Sonuç |
|---|---|---|
| Önceki tam koşu (`tests/logs/final_run4.log`) | Tüm testler (gönderim yapan `test_api_uploads.py` 33 + `test_api_media.py` 12 dahil) | **241 passed, 1 skipped** (60.74 s) |
| Bu ek — non-send koşu (`tests/logs/topics_final.log`) | `test_api_topics.py` 55 + `test_mcp.py` 25 + `health_auth` 27 + `errors` 27 + `reads` 14 + `resilience` 3 + unit 110 | **260 passed, 1 skipped, 0 failed** (13.07 s) |

- Eski non-send taban (önceki tam koşudan uploads+media 45 test çıkarıldığında): **196 passed, 1 skipped** → bu ek **+64 test** ekledi (topics 55 + MCP 9) → **260 passed, 1 skipped**.
- `test_api_uploads.py` / `test_api_media.py` kural gereği koşulmadı; önceki tam koşuda yeşildi.
- Mevcut testlerden hiçbiri kaldırılmadı; yalnız `test_mcp_tools_list_has_eight_tools_with_schemas` → `test_mcp_tools_list_has_nine_tools_with_schemas` (9 araç + yeni şemalar) olarak güncellendi.
- Tek skip: `test_restart_persistence` (bilinen; sunucu restart'ı backend/root koordinasyonu gerektirir).

---

## 7. Kalan mesaj durumu / yan etkiler

- **Bu ek için yeni mesaj: 0.** Topic/mesaj testleri yalnızca GET yaptı; MCP testleri salt okunur araçlar (`tg_health`, `tg_list_accounts`, `tg_get_messages`, `tg_list_topics`) ve hata yolları kullandı; `tg_send_message`/`tg_upload_file` ile gönderim yapılmadı.
- **`me`:** Son mesaj id **479**; QA mesajları 452–479 aralığında **24 adet** (önceki `QA-RAPORU.md` §6 ile aynı) — değişmedi.
- **Gruplar:** Regular Show son mesaj **256**, Adventure Time son mesaj **321** — ek öncesi/sonrası aynı; gruplara mesaj yazılmadı.
- **Silme:** 0 (`delete_messages` çağrısı yok; API'de silme ucu yok).
- **Job kayıtları:** Bu ekte `send_message` job'ı oluşmadı (en son `send_message` job'ı 2026-12-15T23:18Z, önceki QA koşusundan). Non-send regresyon içindeki `test_api_resilience` testleri **dry_run** upload job'ları oluşturur (target yok, mesaj üretmez); health'teki `done/canceled` sayaçlarındaki artış bu dry-run kayıtları ve diğer ajanların koşularını içerir.
- **Kanıt logu:** `tests/logs/topics_final.log` → `260 passed, 1 skipped, 1 warning in 13.07s`.

---

## 8. Sonuç

CONTRACT §10 kapsamındaki topic uçları, hata zarfı/kodları, OpenAPI genişlemesi, MCP 9 araç yüzeyi ve regresyon davranışları canlıda doğrulandı; **açık P0/P1/P2 bulgu yok**. Yeni eklenen 55 topic testi + 9 MCP testi ve tüm non-send regresyon seti yeşil (260 passed / 1 bilinen skip). Bu ek boyunca hiçbir mesaja dokunulmadı; `me` ve gruplardaki mesaj durumu değişmedi.
