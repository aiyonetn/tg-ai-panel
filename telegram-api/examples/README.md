# Örnekler

Bu dizin, TG AI Panel'yi güvenli biçimde denemek için çalıştırılabilir
örnekler içerir. **Varsayılan çalıştırmalar hiçbir mesaj göndermez ve hiçbir
şey silmez**; gerçek gönderim yapan adımlar açıkça işaretlidir ve yalnızca
`me` (Kaydedilenler) hedefine yöneliktir.

| Dosya | Ne yapar | Gerçek gönderim? |
|---|---|---|
| [`curl_examples.sh`](curl_examples.sh) | Sağlık, hesaplar, dry-run upload, job bekleme, idempotency, job listesi, sohbet/mesaj okuma, hata zarfı örnekleri | Varsayılan: **hayır**. `--send` ile: küçük dosya + metin mesajı → `me` |
| [`python_client_demo.py`](python_client_demo.py) | `tgapi_client.py` kullanımı: health, accounts, chats, messages; `--dry-run-mb N` ile hız ölçümü | Varsayılan: **hayır**. `--send-small` ile: küçük dosya + mesaj → `me` |
| [`mcp_test.py`](mcp_test.py) | `mcp_server.py`'yi stdio alt süreci olarak başlatıp MCP protokolünü test eder: `initialize` → `notifications/initialized` → `ping` → `tools/list` → `tg_health` → hata yolları → varsayılan `protocolVersion` | **hayır** (yalnızca `tg_health` ve hata çağrıları; API anahtarı gerekmez) |

## Ön koşullar

- API sunucusu ayakta: `bash run.sh` (veya arka planda; health:
  `curl -s http://127.0.0.1:8099/v1/health`).
- `telegram-api/.env` içinde `TGAPI_API_KEY` tanımlı (betikler `.env`'i kendisi
  okur; anahtar ekrana yazılmaz).
- `curl`, `python3` (JSON biçimlendirme); `jq` opsiyonel.

## Güvenli çalıştırmalar (önerilen ilk adım)

```bash
cd ~/tg-ai-panel/telegram-api

# 1) curl örnekleri — dry-run 32 MiB + salt okunur + hata örnekleri
bash examples/curl_examples.sh
# daha büyük dry-run dosyası:  bash examples/curl_examples.sh --dry-mb 64

# 2) Python istemci demosu — salt okunur; isteğe bağlı dry-run hız testi
.venv/bin/python examples/python_client_demo.py
.venv/bin/python examples/python_client_demo.py --dry-run-mb 32

# 3) MCP stdio duman testi (21 kontrol)
.venv/bin/python examples/mcp_test.py
TGAPI_MCP_TEST_VERBOSE=1 .venv/bin/python examples/mcp_test.py   # sunucu stderr'i ile
```

Geçici dosyalar `/tmp` altında (`mktemp -d` / `/tmp/tgapi_demo_*`) üretilir ve
betik çıkışında `rm` ile silinir.

## Gerçek gönderim (yalnızca `me` hedefi — bilinçli olarak)

> **Dikkat:** Aşağıdaki komutlar Kaydedilenler'e (`me`) gerçekten küçük bir
> dosya ve kısa bir mesaj gönderir. v0.1'de **silme yoktur**; test mesajları
> Kaydedilenler'de kalır. Başka sohbete/kanala göndermeyin; yalnızca `test`
> hesabı kullanılır.

```bash
cd ~/tg-ai-panel/telegram-api

# curl: küçük dosya → me, ardından metin mesajı → me
bash examples/curl_examples.sh --send
# sadece küçük dosya + mesaj; dry-run bölümlerini de çalıştırır (hepsi güvenli)

# Python istemci: küçük dosya → me + metin mesajı → me (dry-run yok)
.venv/bin/python examples/python_client_demo.py --send-small --skip-readonly
```

`--send` / `--send-small` verilmediğinde bu adımlar atlanır ve betikler
"Gerçek gönderim yapılmadı" / "atlandı" notu yazar.

## Sonrasında doğrulama

```bash
.venv/bin/python tgapi_client.py messages --chat me --limit 5
.venv/bin/python tgapi_client.py jobs --limit 5
```

- `curl_examples.sh --send` çıktısında `message_id`, `verification.size_ok: true`
  ve `send_message` sonucu `message_id` görünmelidir.
- Doğrulama için **silme yapılmaz**; Kaydedilenler'deki mesajlar kalır.

## Sık sorunlar

- `HATA: http://127.0.0.1:8099 adresine ulaşılamıyor` → sunucuyu başlatın:
  `bash run.sh` (arka plan için README "Çalıştırma").
- `UNAUTHORIZED` → `.env` içindeki `TGAPI_API_KEY` ile sunucunun kullandığı
  anahtar aynı mı? (Gerçek ortam değişkeni `.env`'i ezer.)
- `PATH_NOT_ALLOWED` → dosya `/tmp` veya ev dizini altında olmalı
  (`TGAPI_ALLOWED_ROOTS`).
- `mcp_test.py` `CONNECTION_ERROR` → API sunucusu kapalı; test `tg_health`
  çağrısı için sunucu ayakta olmalıdır (MCP protokol kontrolleri sunucusuz da
  geçer).
- Ayrıntılı sorun giderme: [../README.md#sorun-giderme](../README.md#sorun-giderme) ve
  [../docs/AI_KULLANIM.md](../docs/AI_KULLANIM.md).
