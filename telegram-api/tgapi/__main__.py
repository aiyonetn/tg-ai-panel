"""`python -m tgapi` → uvicorn (tek worker)."""
from __future__ import annotations

import uvicorn

from .config.settings import load_config


def main() -> None:
    """Yapılandırmayı yükleyip uvicorn'u tek worker ile başlatır."""
    config = load_config()
    uvicorn.run(
        "tgapi.main:app",
        host=config.host,
        port=config.port,
        workers=1,
        log_level="info",
        access_log=True,
    )


if __name__ == "__main__":
    main()
