"""CLI: istek gövdesi/parametre kurucuları."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List

from ..errors import UsageError


def build_upload_body(args: argparse.Namespace) -> Dict[str, Any]:
    """`upload` komutunun argümanlarından `POST /v1/uploads` gövdesini kurar."""
    file_path = str(Path(args.path).expanduser().resolve())
    dry_run = bool(args.dry_run)
    target = args.target
    if not dry_run and not target:
        raise UsageError(
            "--target zorunlu (dry_run=true değilken). Test için: --target me"
        )
    if args.topic is not None and not target:
        raise UsageError("--topic verildiğinde --target de zorunludur")

    body: Dict[str, Any] = {"file_path": file_path}
    if args.account:
        body["account"] = args.account
    if target:
        body["target"] = target
    if args.topic is not None:
        body["topic"] = int(args.topic)
    if args.caption is not None:
        body["caption"] = args.caption
    if args.parse_mode:
        body["parse_mode"] = args.parse_mode
    if args.upload_as:
        body["as"] = args.upload_as
    if args.no_streaming:
        body["supports_streaming"] = False
    if args.thumbnail is not None:
        body["thumbnail"] = args.thumbnail
    if args.concurrency is not None:
        body["concurrency"] = int(args.concurrency)
    if args.part_size_kb is not None:
        body["part_size_kb"] = int(args.part_size_kb)
    if dry_run:
        body["dry_run"] = True
    if args.idempotency_key:
        body["idempotency_key"] = args.idempotency_key
    if getattr(args, "precheck", False):
        body["precheck"] = True
    if getattr(args, "reply_to", None) is not None:
        body["reply_to_message_id"] = int(args.reply_to)
    return body


def build_message_body(args: argparse.Namespace) -> Dict[str, Any]:
    """`send` komutunun argümanlarından `POST /v1/messages` gövdesini kurar."""
    body: Dict[str, Any] = {"target": args.target, "text": args.text}
    if args.account:
        body["account"] = args.account
    if args.topic is not None:
        body["topic"] = int(args.topic)
    if args.parse_mode:
        body["parse_mode"] = args.parse_mode
    if args.silent:
        body["silent"] = True
    if args.idempotency_key:
        body["idempotency_key"] = args.idempotency_key
    if getattr(args, "reply_to", None) is not None:
        body["reply_to_message_id"] = int(args.reply_to)
    return body


def build_precheck_body(args: argparse.Namespace) -> Dict[str, Any]:
    """`precheck` komutunun argümanlarından `POST /v1/uploads/precheck` gövdesini kurar."""
    if not str(args.target or "").strip():
        raise UsageError("--target zorunlu ve boş olamaz (örn. --target me)")
    if not str(args.path or "").strip():
        raise UsageError("--path zorunlu ve boş olamaz")
    body: Dict[str, Any] = {
        "target": str(args.target).strip(),
        "file_path": str(Path(args.path).expanduser().resolve()),
    }
    if args.account:
        body["account"] = args.account
    if args.topic is not None:
        body["topic"] = int(args.topic)
    if args.caption is not None:
        body["caption"] = args.caption
    if getattr(args, "hash_value", None) is not None:
        body["hash"] = args.hash_value
    if args.scan_limit is not None:
        body["scan_limit"] = int(args.scan_limit)
    return body


def build_download_body(args: argparse.Namespace) -> Dict[str, Any]:
    """`download` komutunun argümanlarından `POST /v1/downloads` gövdesini kurar."""
    message_link = getattr(args, "message_link", None)
    chat = getattr(args, "chat", None)
    message_id = getattr(args, "message_id", None)
    if message_link is not None and (chat is not None or message_id is not None):
        raise UsageError(
            "--message-link ile --chat/--message-id birlikte kullanılamaz; "
            "kaynağı tek biçimde verin"
        )
    if message_link is None and not (chat is not None and message_id is not None):
        raise UsageError(
            "İndirme kaynağı gerekli: --message-link URL veya "
            "--chat CHAT --message-id N (ikisi birlikte değil)"
        )
    if not str(args.dest_dir or "").strip():
        raise UsageError("--dest-dir zorunlu ve boş olamaz")
    dest_dir = str(Path(args.dest_dir).expanduser().resolve())
    body: Dict[str, Any] = {"dest_dir": dest_dir}
    if args.account:
        body["account"] = args.account
    if message_link is not None:
        body["message_link"] = message_link
    else:
        body["chat"] = str(chat)
        body["message_id"] = int(message_id)
    if getattr(args, "filename", None) is not None:
        body["filename"] = args.filename
    if getattr(args, "idempotency_key", None):
        body["idempotency_key"] = args.idempotency_key
    return body


def build_forward_body(args: argparse.Namespace) -> Dict[str, Any]:
    """`forward` komutunun argümanlarından `POST /v1/forward` gövdesini kurar."""
    message_link = getattr(args, "message_link", None)
    chat = getattr(args, "chat", None)
    message_id = getattr(args, "message_id", None)
    if message_link is not None and (chat is not None or message_id is not None):
        raise UsageError(
            "--message-link ile --chat/--message-id birlikte kullanılamaz; "
            "kaynağı tek biçimde verin"
        )
    if message_link is None:
        if chat is None and message_id is None:
            raise UsageError(
                "İletme kaynağı gerekli: --message-link URL veya "
                "--chat CHAT --message-id N (ikisi birlikte değil)"
            )
        if chat is not None and message_id is None:
            raise UsageError("--chat verildiğinde --message-id de zorunludur")
        if message_id is not None and chat is None:
            raise UsageError("--message-id verildiğinde --chat de zorunludur")
    target = args.target
    if not str(target or "").strip():
        raise UsageError("--target zorunlu ve boş olamaz (örn. --target me)")
    hide_author = bool(getattr(args, "hide_author", False))
    drop_media_captions = bool(getattr(args, "drop_media_captions", False))
    if drop_media_captions and not hide_author:
        raise UsageError(
            "--drop-media-captions için --hide-author da verilmelidir"
        )
    topic = getattr(args, "topic", None)
    if topic is not None and int(topic) < 1:
        raise UsageError("--topic en az 1 olmalıdır")
    body: Dict[str, Any] = {"target": str(target).strip()}
    if args.account:
        body["account"] = args.account
    if message_link is not None:
        body["message_link"] = message_link
    else:
        body["chat"] = str(chat)
        body["message_id"] = int(message_id)
    if topic is not None:
        body["topic"] = int(topic)
    if hide_author:
        body["hide_author"] = True
    if drop_media_captions:
        body["drop_media_captions"] = True
    if getattr(args, "idempotency_key", None):
        body["idempotency_key"] = args.idempotency_key
    return body


def build_album_body(args: argparse.Namespace) -> Dict[str, Any]:
    """`album` komutunun argümanlarından `POST /v1/albums` gövdesini kurar.

    `--file` tekrarlıdır; her değer `yol` veya `yol::caption` biçimindedir
    (`::` ayırıcıdır; caption içinde `::` kullanılamaz). Öğe dosya yolları
    mutlaklaştırılır; öğe sırası korunur.
    """
    target = args.target
    if not str(target or "").strip():
        raise UsageError("--target zorunlu ve boş olamaz (örn. --target me)")
    raw_files = [str(value) for value in (getattr(args, "files", None) or [])]
    if not raw_files:
        raise UsageError(
            "En az bir --file gerekli (1..10 öğe; örn. --file /tmp/bolum.mp4 "
            "--file /tmp/bolum.srt)"
        )
    if len(raw_files) > 10:
        raise UsageError(
            f"Tek albümde en fazla 10 öğe olabilir (verilen: {len(raw_files)})"
        )
    items: List[Dict[str, Any]] = []
    for index, value in enumerate(raw_files):
        parts = value.split("::")
        if len(parts) > 2:
            raise UsageError(
                f"--file değerinde birden fazla '::' var (öğe {index + 1}): "
                "'yol' veya 'yol::caption' biçiminde verin; caption içinde '::' "
                "kullanılamaz"
            )
        path = parts[0]
        if not path.strip():
            raise UsageError(f"--file yol kısmı boş olamaz (öğe {index + 1})")
        item: Dict[str, Any] = {
            "file_path": str(Path(path).expanduser().resolve())
        }
        if len(parts) == 2 and parts[1] != "":
            item["caption"] = parts[1]
        items.append(item)
    topic = getattr(args, "topic", None)
    if topic is not None and int(topic) < 1:
        raise UsageError("--topic en az 1 olmalıdır")
    reply_to = getattr(args, "reply_to", None)
    if reply_to is not None and int(reply_to) < 1:
        raise UsageError("--reply-to en az 1 olmalıdır")
    concurrency = getattr(args, "concurrency", None)
    if concurrency is not None and not (1 <= int(concurrency) <= 32):
        raise UsageError("--concurrency 1..32 arasında olmalıdır")
    body: Dict[str, Any] = {"target": str(target).strip(), "items": items}
    if args.account:
        body["account"] = args.account
    if topic is not None:
        body["topic"] = int(topic)
    if reply_to is not None:
        body["reply_to_message_id"] = int(reply_to)
    if getattr(args, "silent", False):
        body["silent"] = True
    if getattr(args, "part_size_kb", None) is not None:
        body["part_size_kb"] = int(args.part_size_kb)
    if concurrency is not None:
        body["concurrency"] = int(concurrency)
    if getattr(args, "idempotency_key", None):
        body["idempotency_key"] = args.idempotency_key
    return body


def build_search_params(args: argparse.Namespace) -> Dict[str, Any]:
    """`search` komutunun argümanlarından `GET /v1/search` sorgu parametrelerini kurar."""
    q = args.q if isinstance(args.q, str) else ""
    if not q.strip():
        raise UsageError("--q zorunlu ve boş olamaz (1..200 karakter arama metni)")
    if args.topic is not None and not args.chat:
        raise UsageError("--topic yalnızca --chat ile kullanılabilir")
    params: Dict[str, Any] = {"q": q}
    if args.account:
        params["account"] = args.account
    if args.chat:
        params["chat"] = args.chat
    if args.topic is not None:
        params["topic"] = int(args.topic)
    if args.limit is not None:
        params["limit"] = int(args.limit)
    if getattr(args, "offset_id", None) is not None:
        params["offset_id"] = int(args.offset_id)
    return params
