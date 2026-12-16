# Root Doğrulama — TG AI Panel v0.1.0 (16.12.2026, ~02:22)

Sunucu: `http://127.0.0.1:8099` — ayakta (PID `data/server.pid`), `aes_backend=cryptg`, `accounts=[test, a]`, default `test`, tek uvicorn worker. API anahtarı `telegram-api/.env` (`TGAPI_API_KEY`).

## Root'un bağımsız kontrolleri

| Kontrol | Sonuç |
|---|---|
| `GET /v1/health` (anahtarsız) | 200, `ok:true`, `cryptg:true`, zarf + `request_id` |
| `GET /v1/accounts` anahtarsız | 401 |
| `GET /v1/accounts/test` | `user_id=8880571411`, `premium=false`, `dc_id=4`, `max_parts=4000`, `max_file_bytes=2097152000` |
| `POST /v1/uploads` dry-run 128 MiB, c=8 | `done`; 7,496 s; **17,08 MB/s**; 5 flood (2 sn'lik) |
| `POST /v1/uploads` dry-run 128 MiB, c=16 | `done`; 8,248 s; **15,52 MB/s**; 0 flood |
| `GET /openapi.json` | 12 `/v1/*` path; canlı şema `docs/openapi.json` ile **birebir aynı** |
| DELETE uçları | **yok** (v0.1'de silme yok) |
| `tgapi_client.py health` | çalışıyor |
| `examples/mcp_test.py` | **21/21 PASS** (stdio JSON-RPC; stdio temiz; araçlar; hata durumları) |
| `GET /v1/chats?limit=5` | 5 sohbet döndü (read-only) |
| `GET /v1/jobs?limit=3` | `count=3`, `total=196`; job geçmişi kalıcı |
| QA final koşusu (`tests/logs/final_run4.log`) | **241 passed, 1 skipped, 0 failed** (60,7 s) |
| Backend smoke (`scripts/smoke_test.py`) | 211 geçti / 0 başarısız (21,6 s) |
| HTML rapor | `rapor/telegram-upload-raporu.html`; 13 bölüm; PII yok (telefon/hesap id/username yok); harici asset yok; desktop + mobil ekran görüntüleri kontrol edildi |

## Notlar / bilinen sınırlar

- Testlerde yalnızca `test` hesabı kullanıldı; `a` hesabı hiç kullanılmadı. Gerçek gönderimler sadece `me` (Kaydedilenler) hedefine yapıldı; **hiçbir silme çağrısı yapılmadı** (kodda da yok).
- Kaydedilenler'de kalan küçük test mesajları: backend 444–451, 461–464; QA'nın `TGAPI QA ...` caption'lı test mesajları (silinmedi; kural gereği). İstenirse kullanıcı kendisi silebilir.
- Gerçek forum topic / kanal E2E testi yapılmadı (yalnızca `me`'ye gönderim; topic mantığı `reply_to` alanı ve doğrulama koduyla uygulanıyor). `a` hesabı session'ı `~/kes/kes_send_session` dışarıda olduğu için bu sandbox'ta yazılabilirlik doğrulanmadı; ürünü normal ortamda çalıştırırken session'ın API sürecinden yazılabilir olması gerekir.
- `as=document` + mp4'te Telegram sunucu tarafı önizleme kapağı oluşturabilir (`has_thumbnail=true`); backend thumb göndermez (P3/ortam notu).
- c=8'de ara sıra 2 sn'lik `FLOOD_WAIT` görülebilir; engine bekleyip tekrar dener (`flood_waits` alanına yazar).
- Ölçümler bu VPS + test hesabı (DC4, non-premium) içindir; 128 MiB'da c=8 ~17 MB/s, c=16 ~15,5 MB/s; 256 MiB'lık ilk test serisinde c=8 17,5 / c=16 19,8 MB/s idi. Ortam/rota değişkenliği nedeniyle 15–20 MB/s bandı beklenir.
- Server root tarafından ayakta bırakıldı; yeniden başlatma: `cd telegram-api && bash run.sh` (`.env` yüklenir). Oturum dosyasını aynı anda başka süreç kullanmamalıdır.

## Rebrand: TG AI Panel (16.12.2026, ~11:49)

- Ürün adı **TG AI Panel** olarak güncellendi (önceki çalışma adı: TG Upload API). Teknik dizin/paket `telegram-api/` / `tgapi` olarak kaldı.
- `GET /v1/health` artık `name: "TG AI Panel"` döndürür; OpenAPI `info.title = "TG AI Panel"`; MCP `serverInfo.name = "tg-ai-panel"`.
- Sunucu yeniden başlatıldı: PID `1612407`, `http://127.0.0.1:8099`, health 200, `aes_backend=cryptg`.
- `docs/openapi.json` canlıdan yeniden üretildi (12 path, title `TG AI Panel`).
- Rebrand sonrası gönderim yapmayan test alt kümesi: **196 passed, 1 skipped** (`health_auth`, `errors`, `reads`, `mcp`, `resilience`, `unit_*`); `examples/mcp_test.py` **21/21**; `tgapi_client.py health` yeni adı gösteriyor.
- Tam QA koşusu (rebrand öncesi aynı kod + isim): 241 passed, 1 skipped (`tests/logs/final_run4.log`); rebrand yalnızca isim/health alanı/OpenAPI/MCP adı değiştirdi.
- Eski marka referansı kalan yerler: yalnızca "önceki ad" notları ve geçmiş loglar (`tests/logs/`, `data/server.log`).

## Feature eki — root doğrulaması (16.12.2026, ~12:53)

- **Canlı:** `http://127.0.0.1:8099`, PID `1664075`, health `ok`, `version 0.1.0`, `aes_backend=cryptg`.
- **OpenAPI:** canlı `/openapi.json` == `docs/openapi.json` (**22 path / 25 işlem**); `DELETE` metodu **yok**; 8 yeni feature path'i (search, precheck, downloads, webhooks, webhook test/deliveries, SSE) mevcut.
- **QA final (feature eki):** `tests/logs/features_final.log` → **358 passed, 1 skipped, 0 failed** (49.86 s); tek skip = bilinen restart testi. Topic eki: 260 passed, 1 skipped. Açık P0/P1/P2 yok.
- **Root testleri:** `examples/mcp_test.py` **47/47**; `examples/webhook_receiver.py --self-test` **14/14**.
- **Web arayüzü kapalı:** `panel/` yok, `main.py`'de panel route'u yok, `/panel` → 404, `/` → 404; `task-12` panodan silindi.
- **Silme yok:** Telegram'da hiçbir mesaj silinmedi; kodda `delete_messages` çağrısı yok; webhook DELETE ucu yok (disable `PATCH enabled:false`).
- **`me` test mesajları:** eski 444–479 + yeni **480–484** (480/481 backend upload+reply, 482 backend ara sürüm kazası, 483/484 QA reply+mp4); hepsi küçük, kalıcı. Gruplara (RS 256 / AT 321) yazılmadı; `a` hesabı kullanılmadı.
- **DB'de test webhook kayıtları:** 58 kayıt, tamamı `enabled:false` (DELETE ucu olmadığı için silinmedi).
- **Bilinen sınırlar:** `data/FEATURES_NOTES.md`, `data/TOPICS_NOTES.md`, `tests/QA-FEATURES-RAPORU.md`, `tests/QA-TOPICS-RAPORU.md`; özet: `a` hesabı test edilmedi, forum reply grup yazmadan doğrulanamadı, topic araması son 200 mesaj, 130 MB indirme başlat+iptal, foto indirme test edilmedi, webhook secret düz metin + SSRF engeli yok, web arayüzü yok.
