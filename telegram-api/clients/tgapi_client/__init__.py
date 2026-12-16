"""TG AI Panel — bağımlılıksız Python istemcisi ve komut satırı aracı.

Yalnızca Python standart kütüphanesini kullanır (`urllib.request`). Hem bir
kütüphane (`TGAPIClient`) hem de CLI olarak kullanılabilir:

    python -m clients.tgapi_client health
    python -m clients.tgapi_client accounts
    python -m clients.tgapi_client upload --path /tmp/test.bin --dry-run --wait

Yapılandırma (öncelik: gerçek ortam değişkeni > `.env` > varsayılan):
    TGAPI_URL       API taban adresi (varsayılan: http://127.0.0.1:8099)
    TGAPI_API_KEY   API anahtarı (health dışındaki tüm uçlar için gerekli)
`.env` dosyası önce betiğin bulunduğu dizinde, sonra çalışma dizininde aranır.

Çıkış kodları:
    0  başarılı
    1  API / ağ hatası (veya `wait`/`--wait` sonunda iş `failed`/`canceled`
       ya da bekleme zaman aşımına uğradı)
    2  kullanım / yapılandırma hatası (geçersiz argüman, eksik API anahtarı)

`--json` verildiğinde başarılı ve hatalı yanıtların tümü (hata zarfı dahil)
tek satırlık JSON olarak stdout'a yazılır; aksi halde başarılı yanıtın `data`
alanı okunaklı JSON, hatalar ise insan dostu metin olarak stderr'e yazılır.
"""

from __future__ import annotations

from .cli.main import COMMANDS, build_parser, main
from .errors import ApiError, UsageError
from .http import TGAPIClient
from .settings import (
    CLIENT_NAME,
    DEFAULT_BASE_URL,
    DEFAULT_WAIT_CHUNK_S,
    EXIT_API_ERROR,
    EXIT_OK,
    EXIT_USAGE,
    MAX_WAIT_CHUNK_S,
    TERMINAL_STATUSES,
    __version__,
    dotenv_values,
    get_setting,
)
from .wait import wait_for_job

__all__ = [
    "ApiError",
    "CLIENT_NAME",
    "COMMANDS",
    "DEFAULT_BASE_URL",
    "DEFAULT_WAIT_CHUNK_S",
    "EXIT_API_ERROR",
    "EXIT_OK",
    "EXIT_USAGE",
    "MAX_WAIT_CHUNK_S",
    "TERMINAL_STATUSES",
    "TGAPIClient",
    "UsageError",
    "__version__",
    "build_parser",
    "dotenv_values",
    "get_setting",
    "main",
    "wait_for_job",
]
