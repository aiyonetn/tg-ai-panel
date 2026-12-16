"""CLI: çıktı yardımcıları ve insan dostu biçimlendiriciler."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, List, Mapping

from ..errors import ApiError
from ..http import TGAPIClient
from ..settings import EXIT_API_ERROR, EXIT_OK, TERMINAL_STATUSES


def _emit_success(args: argparse.Namespace, client: TGAPIClient, data: Any) -> None:
    """Başarılı `data`'yı `--json` moduna göre yazdırır."""
    if args.json:
        envelope = {"ok": True, "data": data, "request_id": client.last_request_id}
        print(json.dumps(envelope, ensure_ascii=False))
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _emit_error(args: argparse.Namespace, error: ApiError) -> None:
    """Hata zarfını `--json` moduna göre yazdırır (stdout: JSON, stderr: metin)."""
    if args.json:
        print(json.dumps(error.envelope(), ensure_ascii=False))
    else:
        print(error.format_human(), file=sys.stderr)


def _note(message: str) -> None:
    print(message, file=sys.stderr)


def _job_outcome_exit(job: Mapping[str, Any], *, timed_out: bool = False) -> int:
    """Job sonucuna göre çıkış kodu: `done` → 0, diğerleri → 1."""
    if timed_out:
        return EXIT_API_ERROR
    return EXIT_OK if job.get("status") == "done" else EXIT_API_ERROR


def _describe_job_failure(job: Mapping[str, Any], *, timed_out: bool) -> str:
    """İnsan modunda iş başarısız/zaman aşımı notu üretir."""
    if timed_out:
        return (
            f"İş terminal duruma ulaşmadı; bekleme süresi doldu "
            f"(job={job.get('id')}, status={job.get('status')})."
        )
    error = job.get("error") if isinstance(job.get("error"), Mapping) else {}
    code = error.get("code") or "UNKNOWN"
    message = error.get("message") or "iş başarısız"
    retryable = " (retryable=true; `retry` ile yeniden denenebilir)" if error.get("retryable") else ""
    return f"İş tamamlanamadı: {job.get('status')} — {code}: {message}{retryable}"


# ---------------------------------------------------------------------------
# CLI: forum konuları (topics) insan çıktısı
# ---------------------------------------------------------------------------


def _fit(value: Any, width: int) -> str:
    """Metni sütun genişliğine sığdırır (uzunsa `…` ile kısaltır)."""
    text = "-" if value is None or value == "" else str(value)
    if len(text) > width:
        return text[: max(0, width - 1)] + "…"
    return text


def _print_topics_list(data: Any) -> None:
    """`GET /v1/chats/{chat}/topics` verisini okunaklı tablo olarak yazdırır."""
    if not isinstance(data, Mapping):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    chat = data.get("chat") if isinstance(data.get("chat"), Mapping) else {}
    items = data.get("items") if isinstance(data.get("items"), list) else []

    if chat:
        forum = "forum grubu" if chat.get("is_forum") else "forum değil"
        print(
            f"Sohbet: {chat.get('title') or '(başlıksız)'} "
            f"(id={chat.get('id')}, {forum})"
        )

    title_width = min(
        48,
        max([6] + [len(str(item.get("title") or "-")) for item in items if isinstance(item, Mapping)]),
    )
    header = (
        f"{'ID':>8}  {'BAŞLIK':<{title_width}}  {'TOP_MSG':>8}  "
        f"{'OKUNMAMIŞ':>9}  DURUM"
    )
    print(header)
    print("-" * len(header))
    for item in items:
        if not isinstance(item, Mapping):
            continue
        flags: List[str] = []
        if item.get("closed"):
            flags.append("kapalı")
        if item.get("pinned"):
            flags.append("sabit")
        if item.get("hidden"):
            flags.append("gizli")
        print(
            f"{str(item.get('id', '-')):>8}  "
            f"{_fit(item.get('title'), title_width):<{title_width}}  "
            f"{str(item.get('top_message', '-')):>8}  "
            f"{str(item.get('unread_count', 0)):>9}  "
            f"{', '.join(flags) if flags else '-'}"
        )
    if not items:
        print("(konu yok)")
    print(
        f"Toplam: {len(items)} öğe listelendi"
        + (f"; count={data.get('count')}" if data.get("count") is not None else "")
    )
    print(
        "İpucu: `--json` tek satır JSON zarf; `--topic-id ID` tek konu; "
        "`messages --chat CHAT --topic ID` o konunun mesajları."
    )


def _print_topic_detail(data: Any) -> None:
    """`GET /v1/chats/{chat}/topics/{topic_id}` verisini okunaklı yazdırır."""
    if not isinstance(data, Mapping):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    chat = data.get("chat") if isinstance(data.get("chat"), Mapping) else {}
    topic = data.get("topic") if isinstance(data.get("topic"), Mapping) else {}
    if not topic:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(f"Forum konusu: id={topic.get('id')}")
    rows = [
        ("Başlık", topic.get("title")),
        ("top_message", topic.get("top_message")),
        ("okunmamış", topic.get("unread_count", 0)),
        ("kapalı", topic.get("closed")),
        ("sabit", topic.get("pinned")),
        ("gizli", topic.get("hidden")),
        ("tarih", topic.get("date")),
        ("icon_color", topic.get("icon_color")),
    ]
    if chat:
        rows.append(
            ("sohbet", f"{chat.get('title') or '(başlıksız)'} (id={chat.get('id')})")
        )
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        shown = "-" if value is None or value == "" else value
        print(f"  {label:<{width}} : {shown}")
    print(
        "İpucu: `messages --chat CHAT --topic ID` bu konunun mesajlarını listeler; "
        "`--json` tek satır JSON zarf."
    )


def _shorten(value: Any, limit: int = 96) -> str:
    """Tek satır metni kısaltır (boşlukları normalize eder)."""
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        return text[: max(0, limit - 1)] + "…"
    return text


def _human_size(size: Any) -> str:
    """Bayt sayısını okunaklı biçime çevirir."""
    if not isinstance(size, (int, float)) or isinstance(size, bool):
        return "-"
    size = float(size)
    if size < 1024:
        return f"{int(size)} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KiB"
    if size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MiB"
    return f"{size / (1024 * 1024 * 1024):.2f} GiB"


def _print_search_results(data: Any) -> None:
    """`GET /v1/search` verisini okunaklı listeler (sohbet + mesaj özeti)."""
    if not isinstance(data, Mapping):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    items = data.get("items") if isinstance(data.get("items"), list) else []
    scope = data.get("scope") if isinstance(data.get("scope"), Mapping) else {}
    print(f"Arama: {data.get('query')!r}")
    if scope.get("global"):
        print("Kapsam: tüm sohbetler (global)")
    elif isinstance(scope.get("chat"), Mapping):
        chat = scope["chat"]
        forum = "forum grubu" if chat.get("is_forum") else "forum değil"
        print(
            f"Kapsam: {chat.get('title') or '(başlıksız)'} "
            f"(id={chat.get('id')}, {forum})"
            + (f" · topic={scope.get('topic')}" if scope.get("topic") is not None else "")
        )
    else:
        print("Kapsam: -")
    print("-" * 78)
    for index, item in enumerate(items, 1):
        if not isinstance(item, Mapping):
            continue
        chat = item.get("chat") if isinstance(item.get("chat"), Mapping) else {}
        message = item.get("message") if isinstance(item.get("message"), Mapping) else {}
        media = message.get("media") if isinstance(message.get("media"), Mapping) else {}
        document = media.get("document") if isinstance(media.get("document"), Mapping) else {}
        extras: List[str] = []
        if message.get("reply_to") is not None:
            extras.append(f"reply_to={message.get('reply_to')}")
        if document:
            if document.get("name"):
                extras.append(f"dosya={document.get('name')}")
            if document.get("size") is not None:
                extras.append(f"size={_human_size(document.get('size'))}")
            if document.get("duration") is not None:
                extras.append(f"süre={document.get('duration')} sn")
            if document.get("width") and document.get("height"):
                extras.append(f"{document.get('width')}x{document.get('height')}")
        print(
            f"{index:>2}) [{chat.get('id', '-')}] {chat.get('title') or '(başlıksız)'} "
            f"· msg {message.get('id', '-')} · {message.get('date') or '-'}"
        )
        text = _shorten(message.get("text"), 120) or "(metin yok)"
        print(f"    {text}" + (f"  [{'; '.join(extras)}]" if extras else ""))
    print("-" * 78)
    print(
        f"Toplam: {len(items)} öğe"
        + (f" (count={data.get('count')})" if data.get("count") is not None else "")
    )
    print(
        "İpucu: `--json` tek satır JSON zarf; bir mesajı yanıtlamak için "
        "`send --target ... --text ... --reply-to MSG_ID` veya "
        "`upload ... --reply-to MSG_ID` kullanın."
    )


def _print_precheck(data: Any) -> None:
    """`POST /v1/uploads/precheck` verisini okunaklı yazdırır (eşleşmeler + tarama)."""
    if not isinstance(data, Mapping):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    exists = bool(data.get("exists"))
    matches = data.get("matches") if isinstance(data.get("matches"), list) else []
    target = data.get("target") if isinstance(data.get("target"), Mapping) else {}
    file_info = data.get("file") if isinstance(data.get("file"), Mapping) else None
    scanned = data.get("scanned") if isinstance(data.get("scanned"), Mapping) else {}
    query = data.get("query") if isinstance(data.get("query"), Mapping) else {}

    print(
        "Mükerrer ön kontrol: "
        + (
            f"EŞLEŞME VAR — {len(matches)} eşleşme (exists=true); "
            "upload `--precheck` bu hedefte 409 DUPLICATE_UPLOAD döndürür"
            if exists
            else "eşleşme yok (exists=false); yükleme mükerrer görünmüyor"
        )
    )
    forum = "forum grubu" if target.get("is_forum") else "forum değil"
    print(
        f"  hedef   : {target.get('title') or '(başlıksız)'} "
        f"(id={target.get('id', '-')}, {forum})"
        + (f" · topic={data.get('topic')}" if data.get("topic") is not None else "")
    )
    if file_info:
        print(
            f"  dosya   : {file_info.get('path')} — {_human_size(file_info.get('size'))} "
            f"({file_info.get('size')} bayt), sha256={file_info.get('sha256')}"
        )
    else:
        print("  dosya   : (file_path verilmedi; yalnız caption/hash ile bakıldı)")
    print(
        f"  tarama  : telegram={scanned.get('telegram_messages', 0)} mesaj, "
        f"yerel_upload={scanned.get('local_uploads', 0)} kayıt"
    )
    if query.get("caption"):
        print(f"  caption : {_shorten(query.get('caption'), 110)}")
    if query.get("hash"):
        print(f"  hash    : {query.get('hash')}")
    for index, match in enumerate(matches, 1):
        if not isinstance(match, Mapping):
            continue
        doc = match.get("document") if isinstance(match.get("document"), Mapping) else {}
        reasons = ", ".join(str(r) for r in (match.get("reasons") or []))
        print(
            f"  {index}) [{match.get('source')}] msg={match.get('message_id')} "
            f"job={match.get('job_id') or '-'} tarih={match.get('date') or '-'} "
            f"nedenler=[{reasons}]"
        )
        print(f"      caption: {_shorten(match.get('caption'), 110) or '-'}")
        if doc:
            print(
                f"      belge  : name={doc.get('name')} size={doc.get('size')} "
                f"({_human_size(doc.get('size'))}) mime={doc.get('mime')} "
                f"süre={doc.get('duration')} boyut={doc.get('width')}x{doc.get('height')}"
            )
    print(
        "İpucu: `upload --path ... --target ... --precheck --wait` mükerrer varsa "
        "409 DUPLICATE_UPLOAD döner (job oluşmaz); `--json` tek satır JSON zarf."
    )


def _print_download_result(job: Any) -> None:
    """`download --wait` sonucunu okunaklı yazdırır (path / size / sha256 / doğrulama)."""
    if not isinstance(job, Mapping):
        print(json.dumps(job, ensure_ascii=False, indent=2))
        return
    status = job.get("status")
    print(f"İndirme job'ı: {job.get('id')} — durum: {status}")
    result = job.get("result") if isinstance(job.get("result"), Mapping) else None
    if result:
        source = result.get("source") if isinstance(result.get("source"), Mapping) else {}
        chat = source.get("chat") if isinstance(source.get("chat"), Mapping) else {}
        print(
            f"  kaynak    : {chat.get('title') or '-'} (id={chat.get('id', '-')}) "
            f"· msg {source.get('message_id', '-')}"
            + (
                f" · link={source.get('message_link')}"
                if source.get("message_link")
                else ""
            )
        )
        print(f"  dosya     : {result.get('path')}")
        size = result.get("size")
        print(f"  boyut     : {size} bayt ({_human_size(size)})")
        print(f"  sha256    : {result.get('sha256')}")
        media_line = f"  medya     : {result.get('media_type') or '-'}"
        if result.get("duration") is not None:
            media_line += f" · süre={result.get('duration')} sn"
        if result.get("width") and result.get("height"):
            media_line += f" · {result.get('width')}x{result.get('height')}"
        print(media_line)
        verification = (
            result.get("verification")
            if isinstance(result.get("verification"), Mapping)
            else {}
        )
        print(
            f"  doğrulama : size_ok={verification.get('size_ok')} "
            f"(beklenen={verification.get('expected_size')} bayt) "
            f"dest_dir={result.get('dest_dir')}"
        )
    if status != "done":
        error = job.get("error") if isinstance(job.get("error"), Mapping) else {}
        print(
            f"  hata      : {error.get('code') or 'UNKNOWN'} — "
            f"{error.get('message') or 'indirme tamamlanamadı'}"
            + (" (retryable=true)" if error.get("retryable") else "")
        )
    print(
        "İpucu: `--json` tek satır JSON zarf; `jobs --kind download` ile indirme "
        "işlerini, `wait JOB_ID --timeout 60` ile durumu izleyin."
    )


def _print_forward_result(job: Any) -> None:
    """`forward --wait` sonucunu okunaklı yazdırır (kaynak / hedef / doğrulama)."""
    if not isinstance(job, Mapping):
        print(json.dumps(job, ensure_ascii=False, indent=2))
        return
    status = job.get("status")
    print(f"İletme (forward) job'ı: {job.get('id')} — durum: {status}")
    result = job.get("result") if isinstance(job.get("result"), Mapping) else None
    if result:
        source = result.get("source") if isinstance(result.get("source"), Mapping) else {}
        chat = source.get("chat") if isinstance(source.get("chat"), Mapping) else {}
        print(
            f"  kaynak    : {chat.get('title') or '-'} (id={chat.get('id', '-')}) "
            f"· msg {source.get('message_id', '-')}"
            + (
                f" · topic={source.get('topic')}"
                if source.get("topic") is not None
                else ""
            )
            + (
                f" · link={source.get('message_link')}"
                if source.get("message_link")
                else ""
            )
        )
        print(
            f"  hedef     : chat_id={result.get('chat_id', '-')} "
            f"· msg {result.get('message_id', '-')} "
            f"· topic={result.get('topic') if result.get('topic') is not None else '-'} "
            f"· tarih={result.get('date') or '-'}"
        )
        forwarded_from = (
            result.get("forwarded_from")
            if isinstance(result.get("forwarded_from"), Mapping)
            else None
        )
        if forwarded_from:
            print(
                "  gönderen  : "
                f"from_id={forwarded_from.get('from_id')} "
                f"from_name={forwarded_from.get('from_name')} "
                f"post_author={forwarded_from.get('post_author')} "
                f"channel_post={forwarded_from.get('channel_post')}"
            )
        else:
            print("  gönderen  : (forward başlığı yok)")
        verification = (
            result.get("verification")
            if isinstance(result.get("verification"), Mapping)
            else {}
        )
        print(
            f"  seçenekler: hide_author={result.get('hide_author')} "
            f"drop_media_captions={result.get('drop_media_captions')} "
            f"· doğrulama: author_hidden={verification.get('author_hidden')} "
            f"caption_dropped={verification.get('caption_dropped')}"
        )
    if status != "done":
        error = job.get("error") if isinstance(job.get("error"), Mapping) else {}
        print(
            f"  hata      : {error.get('code') or 'UNKNOWN'} — "
            f"{error.get('message') or 'iletme tamamlanamadı'}"
            + (" (retryable=true)" if error.get("retryable") else "")
        )
    print(
        "İpucu: `--json` tek satır JSON zarf; `jobs --kind forward` ile iletme "
        "işlerini, `wait JOB_ID --timeout 60` ile durumunu izleyin."
    )


def _print_album_result(job: Any) -> None:
    """`album --wait` sonucunu okunaklı yazdırır (chat / count / message_ids / grouped_id / koşular / öğeler)."""
    if not isinstance(job, Mapping):
        print(json.dumps(job, ensure_ascii=False, indent=2))
        return
    status = job.get("status")
    print(f"Albüm job'ı: {job.get('id')} — durum: {status}")
    result = job.get("result") if isinstance(job.get("result"), Mapping) else None
    if result:
        print(
            f"  hedef     : chat_id={result.get('chat_id', '-')} "
            f"· topic={result.get('topic') if result.get('topic') is not None else '-'} "
            f"· tarih={result.get('date') or '-'}"
        )
        message_ids = result.get("message_ids")
        if not isinstance(message_ids, list):
            message_ids = []
        count = result.get("count")
        print(
            f"  albüm     : count={count if count is not None else len(message_ids)} "
            f"· message_ids={', '.join(str(m) for m in message_ids) or '-'} "
            f"· grouped={result.get('grouped')} "
            f"· grouped_id={result.get('grouped_id') if result.get('grouped_id') is not None else '-'}"
        )
        groups = result.get("groups") if isinstance(result.get("groups"), list) else []
        run_parts: List[str] = []
        for group in groups:
            if not isinstance(group, Mapping):
                continue
            grouped_id = group.get("grouped_id")
            run_parts.append(
                f"indexes={list(group.get('indexes') or [])} "
                f"message_ids={list(group.get('message_ids') or [])} "
                f"grouped={group.get('grouped')} "
                f"grouped_id={grouped_id if grouped_id is not None else '-'}"
            )
        if run_parts:
            print("  koşular   : " + " | ".join(run_parts))
        if result.get("reply_to_message_id") is not None:
            print(
                f"  yanıt     : reply_to_message_id={result.get('reply_to_message_id')}"
            )
        items = result.get("items") if isinstance(result.get("items"), list) else []
        if items:
            print("  öğeler    :")
            header = (
                f"    {'#':>2}  {'DOSYA':<28}  {'MSG_ID':>8}  "
                f"{'BOYUT':>10}  {'TÜR':<18}  SHA256"
            )
            print(header)
            print("    " + "-" * (len(header) - 4))
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                name = _fit(item.get("file_name"), 28)
                size = item.get("size")
                sha = item.get("sha256")
                media_kind = str(item.get("media_type") or "-")
                if item.get("subtitle") is True:
                    media_kind += " (altyazı)"
                print(
                    f"    {str(item.get('index', '-')):>2}  {name:<28}  "
                    f"{str(item.get('message_id', '-')):>8}  "
                    f"{_human_size(size):>10}  {_fit(media_kind, 18):<18}  "
                    f"{sha or '-'}"
                )
        verification = (
            result.get("verification")
            if isinstance(result.get("verification"), Mapping)
            else {}
        )
        print(
            f"  doğrulama : count={verification.get('count')} "
            f"all_size_ok={verification.get('all_size_ok')} "
            f"grouped={verification.get('grouped')}"
        )
    if status != "done":
        error = job.get("error") if isinstance(job.get("error"), Mapping) else {}
        print(
            f"  hata      : {error.get('code') or 'UNKNOWN'} — "
            f"{error.get('message') or 'albüm tamamlanamadı'}"
            + (" (retryable=true)" if error.get("retryable") else "")
        )
    print(
        "İpucu: `--json` tek satır JSON zarf; `jobs --kind album` ile albüm "
        "işlerini, `wait JOB_ID --timeout 60` ile durumunu izleyin."
    )
