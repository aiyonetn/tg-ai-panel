"""`done` album job'ı sonuç nesnesi üreticisi (CONTRACT §19)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from telethon import utils

from ...domain.time import iso_utc
from ...telegram.mapping import document_info, reply_to_fields

_SUBTITLE_SUFFIXES = frozenset({".srt", ".vtt", ".ass", ".ssa"})


def _is_subtitle_name(name: str) -> bool:
    """`.srt`/`.vtt`/`.ass`/`.ssa` altyazı dosyası mı? (`subtitle` ek alanı için)."""
    return Path(str(name)).suffix.lower() in _SUBTITLE_SUFFIXES


def _message_chat_id(msg: Any) -> int | None:
    """Mesajın güvenli sayısal chat ID'si; yoksa `peer_id`'den türetilir."""
    chat_id = getattr(msg, "chat_id", None)
    if chat_id is not None:
        return int(chat_id)
    peer_id = getattr(msg, "peer_id", None)
    if peer_id is not None:
        try:
            return int(utils.get_peer_id(peer_id))
        except Exception:  # noqa: BLE001
            return None
    return None


def build_album_result(
    *,
    messages: list[Any],
    items_meta: list[dict[str, Any]],
    topic: int | None,
    reply_to_message_id: int | None,
    silent: bool,
    upload_seconds: float,
    send_seconds: float,
    flood_waits: int,
    retries: int,
) -> dict[str, Any]:
    """`done` album job'ı için doğrulamalı `result` nesnesini üretir (§19).

    Zorunlu alanlar: `chat_id`, `topic`, `date`, `count`, `message_ids`, `grouped`,
    `grouped_id`, `reply_to`, `reply_to_message_id`, `silent`, `items`,
    `verification`. Ek alanlar: öğe başına `media_type`/`subtitle`, üst düzey
    `upload_seconds`/`send_seconds`/`total_seconds`/`avg_mb_s`/`flood_waits`/`retries`.

    - `items`: öğe sırası `request.items` ile aynıdır; `document` = `document_info`,
      `verification.size_ok` = uzak belge boyutu == yerel boyut.
    - `grouped`: `message_ids` en az 2 ise tüm mesajların `grouped_id`'si dolu ve aynı mı.
    - `grouped_id`: ortak `grouped_id` değeri (yoksa `null`).
    - `verification.all_size_ok`: tüm öğelerin `size_ok` değeri; `verification.count`: mesaj sayısı.
    """
    first = messages[0] if messages else None
    message_ids = [int(getattr(msg, "id", 0) or 0) for msg in messages]
    result_items: list[dict[str, Any]] = []
    for idx, (msg, meta) in enumerate(zip(messages, items_meta)):
        document = getattr(msg, "document", None)
        remote_size: int | None = int(getattr(document, "size", 0) or 0) if document is not None else None
        local_size = int(meta.get("size", 0) or 0)
        size_ok = bool(remote_size == local_size) if remote_size is not None else False
        file_name = str(meta.get("file_name") or "")
        msg_grouped_id = getattr(msg, "grouped_id", None)
        result_items.append(
            {
                "index": idx,
                "message_id": message_ids[idx],
                "file_name": file_name,
                "size": local_size,
                "sha256": meta.get("sha256"),
                "media_type": "video" if bool(meta.get("is_video")) else "document",
                "subtitle": _is_subtitle_name(file_name),
                "grouped_id": int(msg_grouped_id) if msg_grouped_id is not None else None,
                "document": document_info(document),
                "verification": {"size_ok": size_ok, "remote_size": remote_size},
            }
        )
    grouped_ids = [getattr(msg, "grouped_id", None) for msg in messages]
    common_grouped: int | None = None
    if grouped_ids and all(g is not None for g in grouped_ids):
        unique = {int(g) for g in grouped_ids}
        if len(unique) == 1:
            common_grouped = next(iter(unique))
    grouped = bool(len(message_ids) >= 2 and common_grouped is not None)
    # Ek alan: hangi öğeler Telegram'da aynı medya grubunda (`grouped_id`) oluştu?
    groups: list[dict[str, Any]] = []
    for idx, msg in enumerate(messages):
        gid_raw = getattr(msg, "grouped_id", None)
        gid = int(gid_raw) if gid_raw is not None else None
        if groups and gid is not None and groups[-1]["grouped_id"] == gid and groups[-1]["indexes"][-1] == idx - 1:
            groups[-1]["indexes"].append(idx)
            groups[-1]["message_ids"].append(message_ids[idx])
        else:
            groups.append({"indexes": [idx], "message_ids": [message_ids[idx]], "grouped_id": gid})
    for group in groups:
        group["grouped"] = bool(len(group["message_ids"]) >= 2 and group["grouped_id"] is not None)
    total_bytes = int(sum(int(meta.get("size", 0) or 0) for meta in items_meta))
    upload_secs = float(upload_seconds)
    send_secs = float(send_seconds)
    return {
        "chat_id": _message_chat_id(first) if first is not None else None,
        "topic": topic,
        "date": iso_utc(getattr(first, "date", None)) if first is not None else None,
        "count": len(message_ids),
        "message_ids": message_ids,
        "grouped": grouped,
        "grouped_id": common_grouped,
        "reply_to": reply_to_fields(first) if first is not None else None,
        "reply_to_message_id": int(reply_to_message_id) if reply_to_message_id is not None else None,
        "silent": bool(silent),
        "items": result_items,
        "verification": {
            "count": len(message_ids),
            "all_size_ok": bool(result_items) and all(item["verification"]["size_ok"] for item in result_items),
            "grouped": grouped,
        },
        "groups": groups,
        "upload_seconds": round(upload_secs, 3),
        "send_seconds": round(send_secs, 3),
        "total_seconds": round(upload_secs + send_secs, 3),
        "avg_mb_s": round(total_bytes / 1048576.0 / max(upload_secs, 1e-9), 2) if upload_secs > 0 else 0.0,
        "flood_waits": int(flood_waits),
        "retries": int(retries),
    }
