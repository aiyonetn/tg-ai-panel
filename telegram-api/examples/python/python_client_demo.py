#!/usr/bin/env python3
"""TG AI Panel — `clients.tgapi_client` kullanım örneği (Python).

Varsayılan çalıştırma SALT OKUNUR ve güvenlidir: sağlık, hesap listesi, sohbet
listesi, `me` (Kaydedilenler) mesajları, forum konuları (topics: Regular Show
konu listesi, tek konu, Sezon 06 mesajları), **arama (search)**, **medya
bilgisi (duration/width/height)**, **mükerrer ön kontrol (precheck)** ve
**webhook listesi** okunur; hiçbir mesaj göndermez, hiçbir şey silmez. Topic,
search, precheck ve webhook listesi salt okunurdur; test gruplarına mesaj
gönderilmez.

Gerçek gönderim/indirme yapan adımlar açıkça isteğe bağlıdır ve yalnızca `me`
hedeflidir:
    --send-small      Küçük bir dosyayı ve kısa bir metin mesajını `me`'ye gönderir.
    --download-small  `me`'deki MEVCUT küçük dosyayı /tmp'ye indirir (salt okuma;
                      Telegram'dan silme yok; geçici dizin çıkışta silinir).
    --dry-run-mb N    /tmp altında N MiB'lik geçici dosya üretip dry_run upload
                      ile yükleme hızını ölçer (mesaj gönderilmez; dosya silinir).

Örnekler:
    .venv/bin/python examples/python/python_client_demo.py
    .venv/bin/python examples/python/python_client_demo.py --search --precheck   # salt okunur (varsayılan)
    .venv/bin/python examples/python/python_client_demo.py --dry-run-mb 32
    .venv/bin/python examples/python/python_client_demo.py --download-small      # mevcut dosyayı indir
    .venv/bin/python examples/python/python_client_demo.py --send-small          # GERÇEK GÖNDERİM
    TGAPI_URL=http://127.0.0.1:8099 .venv/bin/python examples/python/python_client_demo.py

Yapılandırma: TGAPI_URL (vars. http://127.0.0.1:8099), TGAPI_API_KEY (ortam
değişkeni veya telegram-api/.env). Yalnızca `test` hesabı / `me` hedefi kullanılır.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path
from typing import Any, Dict, Optional

PROJECT_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from clients.tgapi_client import ApiError, TGAPIClient, UsageError, wait_for_job  # noqa: E402

TMP_DIR = Path("/tmp")


def banner(title: str) -> None:
    print(f"\n=== {title} ===")


def show(payload: Any, *, limit: int = 1200) -> None:
    """Küçük/orta yanıtları okunaklı yazdırır (çok uzunsa kısaltır)."""
    import json

    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text if len(text) <= limit else text[:limit] + "\n  ... (kısaltıldı)")


def step_health(client: TGAPIClient) -> None:
    banner("1) health — sunucu ayakta mı? (anahtarsız)")
    health = client.health()
    print(
        f"status={health.get('status')} version={health.get('version')} "
        f"aes_backend={health.get('aes_backend')} cryptg={health.get('cryptg')} "
        f"default_account={health.get('default_account')} accounts={health.get('accounts')}"
    )
    print(f"jobs: {health.get('jobs')}")


def step_accounts(client: TGAPIClient, account: Optional[str]) -> None:
    banner("2) accounts — tanımlı hesaplar")
    listing = client.accounts()
    items = listing.get("items") if isinstance(listing, dict) else listing
    for item in items or []:
        print(
            f"  - {item.get('id')}: {item.get('label')}"
            + (" [varsayılan]" if item.get("default") else "")
            + f" (session: {item.get('session')})"
        )
    target_account = account or (items[0].get("id") if items else None)
    if target_account:
        banner(f"3) accounts/{target_account} — profil (Telegram'a bağlanır)")
        try:
            profile = client.account(target_account)
        except ApiError as exc:
            print(f"  UYARI: profil alınamadı ({exc.code}): {exc.message}")
            return
        print(
            f"  id={profile.get('id')} user_id={profile.get('user_id')} "
            f"username={profile.get('username')} premium={profile.get('premium')} "
            f"dc_id={profile.get('dc_id')} max_parts={profile.get('max_parts')} "
            f"max_file_bytes={profile.get('max_file_bytes')}"
        )


def step_readonly(client: TGAPIClient, account: Optional[str]) -> None:
    banner("4) chats — son sohbetler (salt okunur)")
    try:
        chats = client.chats(account=account, limit=5)
        print(f"count={chats.get('count')} (ilk 5)")
        for chat in chats.get("items", []):
            print(
                f"  - id={chat.get('id')} type={chat.get('type')} "
                f"title={chat.get('title')!r} username={chat.get('username')!r}"
            )
    except ApiError as exc:
        print(f"  UYARI: chats alınamadı ({exc.code}): {exc.message}")

    banner("5) messages?chat=me — Kaydedilenler'deki son mesajlar (salt okunur)")
    try:
        messages = client.messages(account=account, chat="me", limit=3)
        items = messages.get("items", [])
        print(f"count={messages.get('count', len(items))} (ilk 3)")
        for msg in items:
            text = (msg.get("text") or "").replace("\n", " ")
            if len(text) > 80:
                text = text[:80] + "…"
            media = msg.get("media") or {}
            print(
                f"  - id={msg.get('id')} date={msg.get('date')} "
                f"media_type={media.get('type')} text={text!r}"
            )
    except ApiError as exc:
        print(f"  UYARI: messages alınamadı ({exc.code}): {exc.message}")


def step_topics(client: TGAPIClient, account: Optional[str]) -> None:
    """Forum konuları (salt okunur): listele → tek konu → konunun mesajları."""
    banner("5b) Forum konuları (topics) — salt okunur")
    forum_chat = "-1003930719892"  # Regular Show (test forum grubu)
    try:
        topics = client.topics(forum_chat, account=account, limit=3)
        chat = topics.get("chat") or {}
        items = topics.get("items") or []
        print(
            f"  {chat.get('title')!r} (id={chat.get('id')}, is_forum={chat.get('is_forum')}): "
            f"{len(items)} öğe listelendi, count={topics.get('count')}"
        )
        for item in items:
            flags = [name for name, key in (("kapalı", "closed"), ("sabit", "pinned"), ("gizli", "hidden")) if item.get(key)]
            print(
                f"  - id={item.get('id')} title={item.get('title')!r} "
                f"top_message={item.get('top_message')} unread={item.get('unread_count')} "
                f"durum={', '.join(flags) if flags else '-'}"
            )
    except ApiError as exc:
        print(f"  UYARI: topics alınamadı ({exc.code}): {exc.message}")
        return

    try:
        detail = client.topic(forum_chat, 180, account=account)
        topic = detail.get("topic") or {}
        print(
            f"  tek konu: id={topic.get('id')} title={topic.get('title')!r} "
            f"top_message={topic.get('top_message')} date={topic.get('date')}"
        )
    except ApiError as exc:
        print(f"  UYARI: topics/180 alınamadı ({exc.code}): {exc.message}")

    try:
        topic_msgs = client.messages(account=account, chat=forum_chat, topic=154, limit=3)
        items = topic_msgs.get("items") or []
        print(f"  topic=154 (Sezon 06) mesajları: count={topic_msgs.get('count', len(items))}")
        for msg in items:
            reply = msg.get("reply_to") or {}
            text = (msg.get("text") or "").replace("\n", " ")
            if len(text) > 60:
                text = text[:60] + "…"
            print(
                f"  - id={msg.get('id')} reply_to={reply.get('reply_to_msg_id') or reply.get('reply_to_top_id')} "
                f"text={text!r}"
            )
    except ApiError as exc:
        print(f"  UYARI: messages?topic=154 alınamadı ({exc.code}): {exc.message}")

    try:
        client.topics("me", account=account)
        print("  UYARI: me için NOT_A_FORUM beklendi ama istek başarılı döndü")
    except ApiError as exc:
        if exc.code == "NOT_A_FORUM":
            print(f"  me (forum değil) → {exc.code} (HTTP {exc.status}) — beklenen hata")
        else:
            print(f"  UYARI: me için beklenmeyen hata: {exc.code}: {exc.message}")


def step_features(client: TGAPIClient, account: Optional[str]) -> None:
    """Yeni salt okunur akışlar: search, medya bilgisi, precheck, webhook listesi."""
    banner("5c) Arama — search (salt okunur; GET /v1/search)")
    try:
        res = client.search("Regular Show", account=account, limit=3)
        scope = res.get("scope") or {}
        print(
            f"  global: q={res.get('query')!r} scope.global={scope.get('global')} "
            f"count={res.get('count')}"
        )
        for item in (res.get("items") or [])[:3]:
            chat = item.get("chat") or {}
            msg = item.get("message") or {}
            text = (msg.get("text") or "").replace("\n", " ")
            print(
                f"  - [{chat.get('id')}] {chat.get('title')!r} "
                f"msg={msg.get('id')} text={text[:60]!r}"
            )
    except ApiError as exc:
        print(f"  UYARI: search alınamadı ({exc.code}): {exc.message}")

    try:
        res = client.search(
            "Eileen", account=account, chat="-1003930719892", topic=180, limit=5
        )
        items = res.get("items") or []
        ids = [((item.get("message") or {}).get("id")) for item in items]
        print(
            f"  forum konusu (Regular Show topic=180): q='Eileen' → "
            f"{len(items)} sonuç, msg id'leri={ids} (msg 256 beklenir)"
        )
    except ApiError as exc:
        print(f"  UYARI: search(chat+topic) alınamadı ({exc.code}): {exc.message}")

    banner("5d) Medya meta verisi — duration/width/height (salt okunur)")
    caption = ""
    try:
        msgs = client.messages(
            account=account, chat="-1003930719892", topic=180, limit=1
        )
        msg = (msgs.get("items") or [{}])[0]
        caption = msg.get("text") or ""
        doc = (msg.get("media") or {}).get("document") or {}
        print(
            f"  msg {msg.get('id')}: name={doc.get('name')!r} size={doc.get('size')} "
            f"mime={doc.get('mime')} duration={doc.get('duration')} "
            f"width={doc.get('width')} height={doc.get('height')}"
        )
    except ApiError as exc:
        print(f"  UYARI: medya mesajı alınamadı ({exc.code}): {exc.message}")

    banner("5e) Mükerrer ön kontrol — precheck (salt okunur; job oluşturmaz)")
    tmp = TMP_DIR / f"tgapi_demo_precheck_{os.getpid()}_{secrets.token_hex(4)}.bin"
    try:
        tmp.write_bytes(b"TGAPI python demo precheck ornegi\n")
        if caption:
            try:
                pre = client.precheck_upload(
                    {
                        "target": "-1003930719892",
                        "topic": 180,
                        "file_path": str(tmp),
                        "caption": caption,
                        "scan_limit": 100,
                    }
                )
                matches = pre.get("matches") or []
                reasons = [m.get("reasons") for m in matches]
                print(
                    f"  caption eşleşmesi: exists={pre.get('exists')} "
                    f"matches={len(matches)} reasons={reasons} "
                    f"scanned={pre.get('scanned')}"
                )
            except ApiError as exc:
                print(f"  UYARI: precheck (grup) alınamadı ({exc.code}): {exc.message}")
        try:
            pre = client.precheck_upload(
                {
                    "target": "me",
                    "file_path": str(tmp),
                    "caption": "olmayan-caption-" + secrets.token_hex(3),
                }
            )
            print(
                f"  me + olmayan caption: exists={pre.get('exists')} "
                f"(false beklenir) matches={len(pre.get('matches') or [])}"
            )
        except ApiError as exc:
            print(f"  UYARI: precheck (me) alınamadı ({exc.code}): {exc.message}")
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass

    banner("5f) Webhook listesi — salt okunur (GET /v1/webhooks; MCP aracı yok)")
    try:
        hooks = client.webhooks()
        items = hooks.get("items") or []
        print(f"  kayıtlı webhook: {hooks.get('count', len(items))} (secret gizli)")
        for hook in items[:3]:
            print(
                f"  - id={hook.get('id')} url={hook.get('url')!r} "
                f"events={hook.get('events')} enabled={hook.get('enabled')} "
                f"secret_set={hook.get('secret_set')}"
            )
    except ApiError as exc:
        print(f"  UYARI: webhook listesi alınamadı ({exc.code}): {exc.message}")


def step_download_small(client: TGAPIClient, account: Optional[str]) -> int:
    """GERÇEK İNDİRME (opt-in, salt okuma): me'deki mevcut küçük dosyayı /tmp'ye indirir."""
    import hashlib
    import shutil

    banner("7b) GERÇEK İNDİRME — me'deki mevcut küçük dosya → /tmp (--download-small)")
    try:
        msgs = client.messages(account=account, chat="me", limit=100)
        cands = []
        for msg in msgs.get("items") or []:
            doc = (msg.get("media") or {}).get("document") or {}
            size = doc.get("size")
            if isinstance(size, int) and 0 < size <= 2 * 1024 * 1024:
                cands.append((size, msg.get("id"), doc.get("name")))
        cands.sort()
        if not cands:
            print("  UYARI: me'de <=2 MiB küçük dosya mesajı yok; indirme atlandı.")
            return 0
        size_expected, msg_id, doc_name = cands[0]
        dest = TMP_DIR / f"tgapi_demo_dl_{os.getpid()}_{secrets.token_hex(4)}"
        print(
            f"  kaynak: me/msg {msg_id} ({doc_name!r}, {size_expected} bayt) → "
            f"hedef dizin: {dest}"
        )
        try:
            body: Dict[str, Any] = {
                "chat": "me",
                "message_id": int(msg_id),
                "dest_dir": str(dest),
            }
            if account:
                body["account"] = account
            job = client.create_download(body)
            print(f"  job: {job.get('id')} kind={job.get('kind')} status={job.get('status')}")
            final_job, timed_out, _ = wait_for_job(
                client, str(job["id"]), total_timeout=300.0
            )
            result = final_job.get("result") or {}
            print(
                f"  status={final_job.get('status')} timed_out={timed_out} "
                f"path={result.get('path')} size={result.get('size')} "
                f"sha256={result.get('sha256')} media_type={result.get('media_type')} "
                f"duration={result.get('duration')} width={result.get('width')} "
                f"height={result.get('height')}"
            )
            if final_job.get("status") != "done":
                print(f"  HATA: {final_job.get('error')}")
                return 1
            path = Path(result.get("path") or "")
            if not path.is_file():
                print(f"  HATA: indirilen dosya diskte yok: {path}")
                return 1
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            ok = (
                len(data) == result.get("size") == size_expected
                and digest == result.get("sha256")
            )
            print(
                f"  doğrulama: diskte {len(data)} bayt, sha256 eşleşiyor={ok} "
                f"(verification.size_ok={(result.get('verification') or {}).get('size_ok')})"
            )
            return 0 if ok else 1
        finally:
            shutil.rmtree(dest, ignore_errors=True)
            print(f"  geçici indirme dizini silindi: {dest} (Telegram'dan silme yok)")
    except ApiError as exc:
        print(exc.format_human(), file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"  HATA: {exc}", file=sys.stderr)
        return 1


def step_dry_run(client: TGAPIClient, size_mb: int, account: Optional[str]) -> int:
    banner(f"6) dry_run upload — {size_mb} MiB geçici dosya (mesaj GÖNDERİLMEZ)")
    size_bytes = int(size_mb) * 1024 * 1024
    token = secrets.token_hex(4)
    path = TMP_DIR / f"tgapi_demo_dry_{os.getpid()}_{token}.bin"
    try:
        with open(path, "wb") as handle:
            handle.truncate(size_bytes)  # seyrek dosya; okuma sırasında sıfır döner
        body: Dict[str, Any] = {
            "file_path": str(path),
            "dry_run": True,
            "concurrency": 8,
            "part_size_kb": 512,
        }
        if account:
            body["account"] = account
        job = client.create_upload(body)
        print(f"job oluşturuldu: {job.get('id')} status={job.get('status')}")
        final_job, timed_out, _ = wait_for_job(client, str(job["id"]), total_timeout=300.0)
        status = final_job.get("status")
        print(f"sonuç: status={status} timed_out={timed_out}")
        if status == "done":
            result = final_job.get("result") or {}
            print(
                f"dry_run={result.get('dry_run')} bytes={result.get('bytes')} "
                f"parts={result.get('parts')} upload_seconds={result.get('upload_seconds')} "
                f"avg_mb_s={result.get('avg_mb_s')} flood_waits={result.get('flood_waits')} "
                f"retries={result.get('retries')}"
            )
            progress = final_job.get("progress") or {}
            print(
                f"progress: bytes_done={progress.get('bytes_done')}/{progress.get('bytes_total')} "
                f"percent={progress.get('percent')} parts_done={progress.get('parts_done')}/"
                f"{progress.get('parts_total')}"
            )
            if (result.get("avg_mb_s") or 0) < 5:
                print("  NOT: avg_mb_s < 5 MB/s; ağ/CPU yüküne veya flood'a bakın.")
            return 0
        banner("dry_run başarısız")
        show(final_job)
        return 1
    except ApiError as exc:
        print(exc.format_human(), file=sys.stderr)
        return 1
    finally:
        try:
            path.unlink()
            print(f"geçici dosya silindi: {path}")
        except OSError:
            pass


def step_send_small(client: TGAPIClient, account: Optional[str]) -> int:
    banner("7) GERÇEK GÖNDERİM — küçük dosya + metin mesajı, hedef: me (Kaydedilenler)")
    token = secrets.token_hex(4)
    path = TMP_DIR / f"tgapi_demo_kucuk_{os.getpid()}_{token}.txt"
    exit_code = 0
    try:
        content = (
            "TGAPI Python istemci demosu\n"
            f"token: {token}\n"
            "Bu dosya `examples/python/python_client_demo.py --send-small` ile gönderildi.\n"
        )
        path.write_text(content, encoding="utf-8")
        body: Dict[str, Any] = {
            "file_path": str(path),
            "target": "me",
            "caption": f"TGAPI demo dosya {token}",
        }
        if account:
            body["account"] = account
        job = client.create_upload(body)
        print(f"dosya job'ı: {job.get('id')}")
        final_job, timed_out, _ = wait_for_job(client, str(job["id"]), total_timeout=300.0)
        result = final_job.get("result") or {}
        verification = result.get("verification") or {}
        print(
            f"  status={final_job.get('status')} message_id={result.get('message_id')} "
            f"chat_id={result.get('chat_id')} size_ok={verification.get('size_ok')} "
            f"total_seconds={result.get('total_seconds')} avg_mb_s={result.get('avg_mb_s')}"
        )
        if final_job.get("status") != "done":
            print(f"  HATA: {final_job.get('error')}")
            exit_code = 1

        message_text = f"TGAPI demo mesajı {token} — bu bir test mesajıdır."
        msg_body: Dict[str, Any] = {"target": "me", "text": message_text}
        if account:
            msg_body["account"] = account
        msg_job = client.create_message(msg_body)
        print(f"mesaj job'ı: {msg_job.get('id')}")
        final_msg_job, timed_out, _ = wait_for_job(
            client, str(msg_job["id"]), total_timeout=120.0
        )
        msg_result = final_msg_job.get("result") or {}
        print(
            f"  status={final_msg_job.get('status')} message_id={msg_result.get('message_id')} "
            f"chat_id={msg_result.get('chat_id')} topic={msg_result.get('topic')}"
        )
        if final_msg_job.get("status") != "done":
            print(f"  HATA: {final_msg_job.get('error')}")
            exit_code = 1
        print(
            "Doğrulama: `python -m clients.tgapi_client messages --chat me --limit 5` ile mesajları "
            "görebilirsiniz. v0.1'de silme yoktur; demo mesajları Kaydedilenler'de kalır."
        )
        return exit_code
    except ApiError as exc:
        print(exc.format_human(), file=sys.stderr)
        return 1
    finally:
        try:
            path.unlink()
            print(f"geçici dosya silindi: {path}")
        except OSError:
            pass


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "clients.tgapi_client kullanım örneği. Varsayılan: salt okunur adımlar "
            "(search, medya bilgisi, precheck, webhook listesi dahil); --dry-run-mb "
            "ile hız ölçümü; --download-small ile me'deki mevcut dosyayı indirme; "
            "--send-small ile `me` hedefine gerçek gönderim."
        )
    )
    parser.add_argument("--url", default=None, help="API taban adresi (vars. TGAPI_URL)")
    parser.add_argument("--account", default=None, help="Hesap ID'si (vars. sunucu varsayılanı)")
    parser.add_argument(
        "--dry-run-mb",
        type=int,
        default=0,
        metavar="N",
        help="N MiB'lik /tmp dosyasıyla dry_run upload yap (örn. 32; mesaj gönderilmez)",
    )
    parser.add_argument(
        "--search",
        action="store_true",
        help="Salt okunur arama adımlarını çalıştır (varsayılan salt okunur adımlara dahildir)",
    )
    parser.add_argument(
        "--precheck",
        action="store_true",
        help="Salt okunur mükerrer ön kontrol adımlarını çalıştır (varsayılan adımlara dahildir)",
    )
    parser.add_argument(
        "--send-small",
        action="store_true",
        help="GERÇEK GÖNDERİM: küçük dosya ve kısa mesajı `me` (Kaydedilenler) hedefine gönder",
    )
    parser.add_argument(
        "--download-small",
        action="store_true",
        help="GERÇEK İNDİRME (salt okuma): me'deki mevcut küçük dosyayı /tmp'ye indir; çıkışta sil",
    )
    parser.add_argument(
        "--skip-readonly",
        action="store_true",
        help="Salt okunur chats/messages/topics/search/precheck adımlarını atla",
    )
    args = parser.parse_args(argv)

    try:
        client = TGAPIClient(base_url=args.url)
    except UsageError as exc:  # pragma: no cover
        print(f"Kullanım hatası: {exc}", file=sys.stderr)
        return 2

    try:
        step_health(client)
        step_accounts(client, args.account)
    except UsageError as exc:
        print(f"Yapılandırma hatası: {exc}", file=sys.stderr)
        return 2
    except ApiError as exc:
        print(exc.format_human(), file=sys.stderr)
        print(
            "Sunucu ayakta değilse `bash run.sh` ile başlatın; "
            "sağlık: curl -s http://127.0.0.1:8099/v1/health",
            file=sys.stderr,
        )
        return 1

    if not args.skip_readonly or args.search or args.precheck:
        step_readonly(client, args.account)
        step_topics(client, args.account)
        step_features(client, args.account)

    exit_code = 0
    if args.dry_run_mb and args.dry_run_mb > 0:
        exit_code = max(exit_code, step_dry_run(client, args.dry_run_mb, args.account))
    if args.download_small:
        exit_code = max(exit_code, step_download_small(client, args.account))
    if args.send_small:
        exit_code = max(exit_code, step_send_small(client, args.account))

    if not args.dry_run_mb and not args.send_small and not args.download_small:
        print(
            "\nİpucu: hız ölçmek için `--dry-run-mb 32`; `me`'deki mevcut küçük dosyayı "
            "indirmek için `--download-small`; `me` hedefine gerçek gönderim için "
            "`--send-small` ekleyin."
        )
    print("\nDemo tamamlandı.")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
