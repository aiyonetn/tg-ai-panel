# TG AI Panel

AI ajanlarının ve insanların bir Telegram hesabıyla **yüksek hızlı dosya yükleyip mesaj/sohbet yönetebilmesi** için FastAPI + Telethon tabanlı yerel REST API.

> Önceki çalışma adı: TG Upload API.

- Dizin: [`telegram-api/`](telegram-api/)
- Sözleşme: [`telegram-api/CONTRACT.md`](telegram-api/CONTRACT.md)
- Doküman: [`telegram-api/README.md`](telegram-api/README.md) · AI kullanımı: [`telegram-api/docs/AI_KULLANIM.md`](telegram-api/docs/AI_KULLANIM.md) · [`telegram-api/llms.txt`](telegram-api/llms.txt)
- OpenAPI: `http://127.0.0.1:8099/docs` (sunucu çalışırken)

## Hızlı başlangıç

```bash
cd telegram-api
cp .env.example .env          # TGAPI_API_KEY ve yolları doldur
cp config/accounts.example.json config/accounts.json   # hesap + session yolları
bash run.sh                   # http://127.0.0.1:8099
.venv/bin/python tgapi_client.py health
```

Telegram `api_id`/`api_hash` hesap bazında `config/accounts.json` içinde ya da `TGAPI_ENV_FILE` ile gösterilen bir `.env` dosyasında tutulur.

## Özellikler

- Paralel parça yüklemeli hızlı dosya gönderimi (512 KiB parça, 8–16 paralel; `cryptg` ile ~19–20 MB/s'ye kadar)
- İş kuyruğu, hesap başına eşzamanlılık sınırı, FloodWait yönetimi
- Mesaj gönderme, okuma, medya yükleme uçları; API anahtarı (`X-API-Key` / `Bearer`)
- MCP sunucusu (`mcp_server.py`) ve Python istemcisi (`tgapi_client.py`)
- SQLite iş durumu, yapılandırılabilir izinli kök dizinler
- v0.1'de **silme ucu yoktur**; yalnızca yükleme, mesaj gönderme ve okuma vardır

## Testler

```bash
cd telegram-api
.venv/bin/python -m pytest tests/
```

## Güvenlik notları

- `.env`, `config/accounts.json` ve session dosyaları sır içerir; git'e eklenmez (`.gitignore`), paylaşmayın.
- API yalnızca `127.0.0.1`'e bağlanır ve `X-API-Key` ister; dışarı açmayın.
- Session dosyaları (`*.session`) hesap erişimi demektir; asla repoya koymayın.
