"""Yüklenmiş dosyayı `client.send_file` ile gönderen yardımcılar."""
from __future__ import annotations

from pathlib import Path
from typing import Any


async def send_uploaded(
    client: Any,
    entity: Any,
    input_file: Any,
    *,
    caption: str = "",
    parse_mode: str | None = None,
    topic: int | None = None,
    reply_to: Any = None,
    attributes: list[Any] | None = None,
    thumb: str | Path | None = None,
    supports_streaming: bool = True,
    force_document: bool = False,
    silent: bool = False,
) -> Any:
    """Yüklenmiş `InputFile`/`InputFileBig` nesnesini `client.send_file` ile gönderir."""
    kwargs: dict[str, Any] = {
        "caption": caption or "",
        "attributes": list(attributes or []),
        "supports_streaming": bool(supports_streaming),
        "force_document": bool(force_document),
    }
    if parse_mode:
        kwargs["parse_mode"] = parse_mode
    if reply_to is not None:
        kwargs["reply_to"] = reply_to
    elif topic is not None:
        kwargs["reply_to"] = int(topic)
    if thumb is not None:
        kwargs["thumb"] = str(thumb)
    if silent:
        kwargs["silent"] = True
    return await client.send_file(entity, input_file, **kwargs)
