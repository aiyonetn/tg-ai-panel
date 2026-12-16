"""FastAPI giriş noktası (ASGI: `tgapi.main:app`).

Import anında dosya sistemi yan etkisi yoktur; yapılandırma lifespan başında lazy yüklenir.
"""
from __future__ import annotations

from .app.factory import create_app

app = create_app()

__all__ = ["app", "create_app"]
