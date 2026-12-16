"""CLI: argüman ayrıştırıcı, komut dağıtımı ve giriş noktası."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Optional, Sequence

from ..errors import ApiError, UsageError
from ..http import TGAPIClient
from ..settings import EXIT_API_ERROR, EXIT_USAGE, EXIT_OK, __version__
from .commands.events import cmd_events
from .commands.health import cmd_accounts, cmd_health
from .commands.jobs import cmd_cancel, cmd_job, cmd_jobs, cmd_retry, cmd_wait
from .commands.precheck import cmd_precheck
from .commands.reads import cmd_chats, cmd_messages, cmd_topics
from .commands.search import cmd_search
from .commands.transfers import cmd_album, cmd_download, cmd_forward
from .commands.uploads import cmd_send, cmd_upload
from .commands.webhooks import cmd_webhook
from .output import _emit_error, _note


def _configured_client(args: argparse.Namespace) -> TGAPIClient:
    base_url = getattr(args, "url", None) or None
    return TGAPIClient(base_url=base_url)


COMMANDS = {
    "health": cmd_health,
    "accounts": cmd_accounts,
    "upload": cmd_upload,
    "send": cmd_send,
    "job": cmd_job,
    "wait": cmd_wait,
    "jobs": cmd_jobs,
    "cancel": cmd_cancel,
    "retry": cmd_retry,
    "chats": cmd_chats,
    "messages": cmd_messages,
    "search": cmd_search,
    "precheck": cmd_precheck,
    "download": cmd_download,
    "forward": cmd_forward,
    "album": cmd_album,
    "topics": cmd_topics,
    "webhook": cmd_webhook,
    "events": cmd_events,
}


# ---------------------------------------------------------------------------
# CLI: argüman ayrıştırıcı
# ---------------------------------------------------------------------------


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    """Alt komutlarda da kabul edilen genel bayraklar (`--json`, `--url`).

    `default=argparse.SUPPRESS` sayesinde alt komutta verilmeyen bayrak, üst
    ayrıştırıcıda verilen değeri ezmez.
    """
    parser.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Yanıtı (hata zarfı dahil) tek satır JSON olarak stdout'a yazdır",
    )
    parser.add_argument(
        "--url",
        default=argparse.SUPPRESS,
        metavar="URL",
        help="API taban adresi (varsayılan: TGAPI_URL veya http://127.0.0.1:8099)",
    )


def build_parser() -> argparse.ArgumentParser:
    """CLI argüman ayrıştırıcısını kurar."""
    common = argparse.ArgumentParser(add_help=False)
    _add_common_flags(common)

    parser = argparse.ArgumentParser(
        prog="python -m clients.tgapi_client",
        description=(
            "TG AI Panel için bağımlılıksız Python istemcisi: sağlık, hesap, "
            "yükleme (precheck/reply), mesaj (reply), job, sohbet/mesaj, forum "
            "konusu (topics), arama (search), mükerrer ön kontrol (precheck), "
            "indirme (download), iletme (forward), albüm/çoklu dosya (album), "
            "webhook ve SSE olayları."
        ),
        epilog=(
            "Örnekler:\n"
            "  python -m clients.tgapi_client health\n"
            "  python -m clients.tgapi_client accounts\n"
            "  python -m clients.tgapi_client upload --path /tmp/test.bin --dry-run --wait\n"
            "  python -m clients.tgapi_client upload --path /tmp/kucuk.txt --target me --caption 'merhaba' --wait\n"
            "  python -m clients.tgapi_client send --target me --text 'TGAPI smoke test' --wait\n"
            "  python -m clients.tgapi_client wait job_1a2b3c4d5e6f --timeout 60\n"
            "  python -m clients.tgapi_client jobs --status failed --limit 5\n"
            "  python -m clients.tgapi_client chats --limit 10 --query test\n"
            "  python -m clients.tgapi_client messages --chat me --limit 5\n"
            "  python -m clients.tgapi_client messages --chat -1003930719892 --topic 154 --limit 3\n"
            "  python -m clients.tgapi_client topics --chat -1003930719892 --limit 5\n"
            "  python -m clients.tgapi_client topics --chat -1003930719892 --topic-id 180\n"
            "  python -m clients.tgapi_client search --q 'Regular Show' --limit 3\n"
            "  python -m clients.tgapi_client search --q Eileen --chat -1003930719892 --topic 180\n"
            "  python -m clients.tgapi_client precheck --path /tmp/bolum.mp4 --target -1003930719892 --topic 180 --caption '...'\n"
            "  python -m clients.tgapi_client upload --path /tmp/kucuk.txt --target me --precheck --reply-to 450 --wait\n"
            "  python -m clients.tgapi_client send --target me --text 'yanıt' --reply-to 450 --wait\n"
            "  python -m clients.tgapi_client download --chat me --message-id 450 --dest-dir /tmp/indirilenler --wait\n"
            "  python -m clients.tgapi_client download --message-link https://t.me/c/3930719892/256 --dest-dir /tmp/indirilenler --wait\n"
            "  python -m clients.tgapi_client forward --chat me --message-id 480 --target me --wait\n"
            "  python -m clients.tgapi_client forward --message-link https://t.me/c/3930719892/256 --target me --hide-author --wait\n"
            "  python -m clients.tgapi_client album --file '/tmp/bolum.mp4::🎬 Bölüm 1' --file /tmp/bolum.srt --target me --wait\n"
            "  python -m clients.tgapi_client album --file /tmp/a.txt --file '/tmp/b.txt::ikinci' --target me --silent --wait --json\n"
            "  python -m clients.tgapi_client webhook list\n"
            "  python -m clients.tgapi_client webhook create --url http://127.0.0.1:9000/hook --events job.done --secret 'en-az-8-karakter'\n"
            "  python -m clients.tgapi_client webhook get wh_... | patch wh_... --disabled | test wh_... | deliveries wh_...\n"
            "  python -m clients.tgapi_client events job_1a2b3c4d5e6f --timeout-seconds 60\n"
            "\n"
            "Çıkış kodları: 0 başarılı, 1 API/ağ/iş hatası, 2 kullanım hatası.\n"
            "Ortam: TGAPI_URL (vars. http://127.0.0.1:8099), TGAPI_API_KEY (env veya .env)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Yanıtı (hata zarfı dahil) tek satır JSON olarak stdout'a yazdır",
    )
    parser.add_argument(
        "--url",
        default=None,
        metavar="URL",
        help="API taban adresi (varsayılan: TGAPI_URL veya http://127.0.0.1:8099)",
    )

    subparsers = parser.add_subparsers(
        dest="command", metavar="KOMUT", required=True
    )

    def add_sub(name: str, help_text: str) -> argparse.ArgumentParser:
        return subparsers.add_parser(
            name,
            parents=[common],
            help=help_text,
            description=help_text,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )

    # health
    p_health = add_sub("health", "Sağlık durumu (anahtarsız): GET /v1/health")
    p_health.set_defaults(func=cmd_health)

    # accounts
    p_accounts = add_sub(
        "accounts", "Hesap listesi (GET /v1/accounts) veya --account ile profil"
    )
    p_accounts.add_argument(
        "--account", metavar="HESAP", help="Profilini getir (GET /v1/accounts/{account})"
    )
    p_accounts.set_defaults(func=cmd_accounts)

    # upload
    p_upload = add_sub(
        "upload",
        "Dosya yükleme job'ı oluştur (POST /v1/uploads). Test için --dry-run kullanın.",
    )
    p_upload.add_argument(
        "--path", required=True, metavar="DOSYA",
        help="Yüklenecek yerel dosya (mutlak yol; izinli kök altında olmalı)",
    )
    p_upload.add_argument(
        "--target",
        metavar="HEDEF",
        help="Hedef sohbet: 'me', sayısal ID veya @kullanıcıadı (dry_run değilken zorunlu)",
    )
    p_upload.add_argument("--topic", type=int, metavar="N", help="Forum konu ID'si (target ile)")
    p_upload.add_argument("--caption", metavar="METİN", help="Mesaj başlığı (varsayılan boş)")
    p_upload.add_argument(
        "--as",
        dest="upload_as",
        choices=["auto", "video", "document"],
        metavar="{auto,video,document}",
        help="Gönderim türü (varsayılan: auto)",
    )
    p_upload.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_upload.add_argument(
        "--concurrency", type=int, metavar="1-32", help="Paralel parça sayısı (1..32; vars. 8)"
    )
    p_upload.add_argument(
        "--part-size-kb",
        type=int,
        choices=[128, 256, 512],
        metavar="{128,256,512}",
        help="Parça boyutu KiB (varsayılan 512)",
    )
    p_upload.add_argument(
        "--thumbnail",
        metavar="auto|none|YOL",
        help="Kapak: auto (varsayılan), none veya izinli kök altında JPG yolu",
    )
    p_upload.add_argument(
        "--no-streaming", action="store_true", help="supports_streaming=false gönder"
    )
    p_upload.add_argument(
        "--parse-mode", choices=["html", "md"], metavar="{html,md}", help="Caption ayrıştırma modu"
    )
    p_upload.add_argument(
        "--dry-run",
        action="store_true",
        help="Yükleme hızını ölç, mesaj gönderme (target gerekmez)",
    )
    p_upload.add_argument(
        "--idempotency-key",
        metavar="ANAHTAR",
        help="Tekrar gönderimi önleyen 1..128 karakterlik anahtar",
    )
    p_upload.add_argument(
        "--precheck",
        action="store_true",
        help=(
            "Göndermeden önce mükerrer kontrol (precheck:true); eşleşme varsa "
            "409 DUPLICATE_UPLOAD döner, job oluşmaz (dry_run'da yok sayılır)"
        ),
    )
    p_upload.add_argument(
        "--reply-to",
        type=int,
        metavar="MSG_ID",
        help="Bu mesaj ID'sine yanıt olarak gönder (reply_to_message_id; target zorunlu)",
    )
    p_upload.add_argument(
        "--wait",
        action="store_true",
        help="Job terminal olana kadar /v1/jobs/{id}/wait ile bekle; son job'ı yazdır",
    )
    p_upload.add_argument(
        "--wait-timeout",
        type=float,
        default=1800.0,
        metavar="SN",
        help="--wait için toplam bekleme bütçesi (varsayılan 1800 sn; 0 = sınırsız)",
    )
    p_upload.set_defaults(func=cmd_upload)

    # send
    p_send = add_sub("send", "Metin mesajı gönder (POST /v1/messages)")
    p_send.add_argument(
        "--target", required=True, metavar="HEDEF",
        help="Hedef sohbet: 'me', sayısal ID veya @kullanıcıadı (testlerde: me)",
    )
    p_send.add_argument("--text", required=True, metavar="METİN", help="Mesaj metni")
    p_send.add_argument("--topic", type=int, metavar="N", help="Forum konu ID'si")
    p_send.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_send.add_argument(
        "--parse-mode", choices=["html", "md"], metavar="{html,md}", help="Metin ayrıştırma modu"
    )
    p_send.add_argument("--silent", action="store_true", help="Sessiz gönderim")
    p_send.add_argument(
        "--reply-to",
        type=int,
        metavar="MSG_ID",
        help="Bu mesaj ID'sine yanıt olarak gönder (reply_to_message_id)",
    )
    p_send.add_argument(
        "--idempotency-key", metavar="ANAHTAR", help="Tekrar gönderimi önleyen anahtar"
    )
    p_send.add_argument(
        "--wait",
        action="store_true",
        help="Job terminal olana kadar bekle; son job'ı yazdır",
    )
    p_send.add_argument(
        "--wait-timeout",
        type=float,
        default=300.0,
        metavar="SN",
        help="--wait için toplam bekleme bütçesi (varsayılan 300 sn; 0 = sınırsız)",
    )
    p_send.set_defaults(func=cmd_send)

    # job
    p_job = add_sub("job", "Job durumu: GET /v1/jobs/{job_id}")
    p_job.add_argument("job_id", metavar="JOB_ID", help="Job ID'si (örn. job_1a2b3c4d5e6f)")
    p_job.set_defaults(func=cmd_job)

    # wait
    p_wait = add_sub(
        "wait",
        "Job terminal olana kadar bekle: GET /v1/jobs/{job_id}/wait (tek çağrı)",
    )
    p_wait.add_argument("job_id", metavar="JOB_ID", help="Job ID'si")
    p_wait.add_argument(
        "--timeout",
        type=int,
        default=60,
        metavar="SN",
        help="Sunucuda beklenecek en uzun süre, 0..600 sn (varsayılan 60)",
    )
    p_wait.set_defaults(func=cmd_wait)

    # jobs
    p_jobs = add_sub("jobs", "Job listesi: GET /v1/jobs")
    p_jobs.add_argument("--account", metavar="HESAP", help="Hesap filtresi")
    p_jobs.add_argument(
        "--status",
        choices=[
            "queued", "running", "uploading", "downloading", "sending",
            "done", "failed", "canceled",
        ],
        metavar="DURUM",
        help="Durum filtresi",
    )
    p_jobs.add_argument(
        "--kind",
        choices=["upload", "send_message", "download", "forward", "album"],
        metavar="TÜR",
        help="İş türü filtresi (upload, send_message, download, forward, album)",
    )
    p_jobs.add_argument("--limit", type=int, metavar="1-100", help="Sayfa boyutu (vars. 20)")
    p_jobs.add_argument("--offset", type=int, metavar="N", help="Başlangıç ofseti")
    p_jobs.set_defaults(func=cmd_jobs)

    # cancel
    p_cancel = add_sub("cancel", "Job iptal: POST /v1/jobs/{job_id}/cancel")
    p_cancel.add_argument("job_id", metavar="JOB_ID", help="Job ID'si")
    p_cancel.set_defaults(func=cmd_cancel)

    # retry
    p_retry = add_sub("retry", "Başarısız/iptal job'ı yeniden dene: POST /v1/jobs/{job_id}/retry")
    p_retry.add_argument("job_id", metavar="JOB_ID", help="Job ID'si")
    p_retry.set_defaults(func=cmd_retry)

    # chats
    p_chats = add_sub(
        "chats",
        "Sohbet listesi (GET /v1/chats) veya --chat ile tek sohbet çözümleme",
    )
    p_chats.add_argument("--account", metavar="HESAP", help="Hesap ID'si")
    p_chats.add_argument("--limit", type=int, metavar="N", help="Liste boyutu (vars. 30)")
    p_chats.add_argument("--query", metavar="METİN", help="Başlık/kullanıcı adı araması")
    p_chats.add_argument(
        "--chat", metavar="SOHBET", help="Tek sohbet çözümle (GET /v1/chats/{chat})"
    )
    p_chats.set_defaults(func=cmd_chats)

    # messages
    p_messages = add_sub("messages", "Mesaj listesi (salt okunur): GET /v1/messages")
    p_messages.add_argument(
        "--chat",
        required=True,
        metavar="SOHBET",
        help="Sohbet (zorunlu): 'me', sayısal ID veya @kullanıcıadı",
    )
    p_messages.add_argument("--account", metavar="HESAP", help="Hesap ID'si")
    p_messages.add_argument("--limit", type=int, metavar="N", help="Liste boyutu (vars. 20)")
    p_messages.add_argument("--offset-id", type=int, metavar="ID", help="Bu mesaj ID'sinden öncesi")
    p_messages.add_argument(
        "--topic",
        type=int,
        metavar="ID",
        help="Forum konu ID'si (sohbet forum grubu olmalı; yalnız o konunun mesajları)",
    )
    p_messages.set_defaults(func=cmd_messages)

    # topics
    p_topics = add_sub(
        "topics",
        "Forum konuları (salt okunur): GET /v1/chats/{chat}/topics veya "
        "--topic-id ile GET /v1/chats/{chat}/topics/{topic_id}",
    )
    p_topics.add_argument(
        "--chat",
        required=True,
        metavar="SOHBET",
        help="Forum grubu (zorunlu): sayısal ID, @kullanıcıadı veya 'me'",
    )
    p_topics.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_topics.add_argument(
        "--limit", type=int, metavar="1-100", help="Liste boyutu (1..100; vars. 50)"
    )
    p_topics.add_argument("--q", metavar="METİN", help="Konu başlığında arama metni")
    p_topics.add_argument(
        "--topic-id",
        type=int,
        metavar="ID",
        help="Tek konu detayı (GET /v1/chats/{chat}/topics/{topic_id})",
    )
    p_topics.set_defaults(func=cmd_topics)

    # search
    p_search = add_sub(
        "search",
        "Mesaj arama (salt okunur): GET /v1/search — chat yoksa tüm sohbetler, "
        "chat ile o sohbet, chat+topic ile forum konusu.",
    )
    p_search.add_argument(
        "--q", required=True, metavar="METİN", help="Arama metni (zorunlu, 1..200 karakter)"
    )
    p_search.add_argument(
        "--chat", metavar="SOHBET", help="Sohbet: 'me', sayısal ID veya @kullanıcıadı (opsiyonel)"
    )
    p_search.add_argument(
        "--topic", type=int, metavar="ID", help="Forum konu ID'si (yalnızca --chat ile)"
    )
    p_search.add_argument("--limit", type=int, metavar="1-100", help="Sonuç sayısı (vars. 20)")
    p_search.add_argument(
        "--offset-id", type=int, metavar="ID", help="Bu mesaj ID'sinden öncesi (chat aramasında)"
    )
    p_search.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_search.set_defaults(func=cmd_search)

    # precheck
    p_precheck = add_sub(
        "precheck",
        "Mükerrer yükleme ön kontrolü (salt okunur, job oluşturmaz): "
        "POST /v1/uploads/precheck.",
    )
    p_precheck.add_argument(
        "--path", required=True, metavar="DOSYA",
        help="Yüklenecek yerel dosya (mutlak yol; izinli kök altında)",
    )
    p_precheck.add_argument(
        "--target", required=True, metavar="HEDEF",
        help="Hedef sohbet (zorunlu): 'me', sayısal ID veya @kullanıcıadı",
    )
    p_precheck.add_argument("--topic", type=int, metavar="N", help="Forum konu ID'si (target ile)")
    p_precheck.add_argument(
        "--caption", metavar="METİN", help="Karşılaştırılacak caption (varsayılan boş)"
    )
    p_precheck.add_argument(
        "--hash", dest="hash_value", metavar="SHA256",
        help="Karşılaştırılacak SHA-256 hex (file_path ile birlikteyse dosya hash'i esas alınır)",
    )
    p_precheck.add_argument(
        "--scan-limit", type=int, metavar="1-200",
        help="Hedefte taranacak son mesaj sayısı (vars. 100)",
    )
    p_precheck.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_precheck.set_defaults(func=cmd_precheck)

    # download
    p_download = add_sub(
        "download",
        "Medya/dosya indirme (POST /v1/downloads; job kind=download): "
        "--message-link URL veya --chat CHAT --message-id N + --dest-dir DIR.",
    )
    p_download.add_argument(
        "--message-link", metavar="URL",
        help="Telegram mesaj linki: t.me/c/<internal>/<msg>, t.me/c/<internal>/<topic>/<msg>, "
        "t.me/<kullaniciadi>/<msg> (http/https veya şemasız)",
    )
    p_download.add_argument(
        "--chat", metavar="SOHBET", help="Kaynak sohbet: 'me', sayısal ID veya @kullanıcıadı"
    )
    p_download.add_argument(
        "--message-id", type=int, metavar="N", help="Kaynak mesaj ID'si (--chat ile birlikte)"
    )
    p_download.add_argument(
        "--dest-dir", required=True, metavar="DIZIN",
        help="Hedef dizin (mutlak yol; izinli kök altında; yoksa oluşturulur)",
    )
    p_download.add_argument(
        "--filename", metavar="AD", help="Kaydedilecek dosya adı (güvenli tek ad; opsiyonel)"
    )
    p_download.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_download.add_argument(
        "--idempotency-key", metavar="ANAHTAR", help="Tekrar indirmeyi önleyen anahtar"
    )
    p_download.add_argument(
        "--wait", action="store_true",
        help="Job terminal olana kadar bekle; sonuçta path/size/sha256 yazdır",
    )
    p_download.add_argument(
        "--wait-timeout", type=float, default=1800.0, metavar="SN",
        help="--wait için toplam bekleme bütçesi (varsayılan 1800 sn; 0 = sınırsız)",
    )
    p_download.set_defaults(func=cmd_download)

    # forward
    p_forward = add_sub(
        "forward",
        "Mesajı Telegram forward olarak ilet (POST /v1/forward; job kind=forward): "
        "--message-link URL veya --chat CHAT --message-id N + --target HEDEF.",
    )
    p_forward.add_argument(
        "--message-link", metavar="URL",
        help="Kaynak mesaj linki: t.me/c/<internal>/<msg>, t.me/c/<internal>/<topic>/<msg>, "
        "t.me/<kullaniciadi>/<msg> (http/https veya şemasız)",
    )
    p_forward.add_argument(
        "--chat", metavar="SOHBET", help="Kaynak sohbet: 'me', sayısal ID veya @kullanıcıadı"
    )
    p_forward.add_argument(
        "--message-id", type=int, metavar="N", help="Kaynak mesaj ID'si (--chat ile birlikte)"
    )
    p_forward.add_argument(
        "--target", required=True, metavar="HEDEF",
        help="Hedef sohbet (zorunlu): 'me' (Kaydedilenler), sayısal ID veya @kullanıcıadı",
    )
    p_forward.add_argument(
        "--topic", type=int, metavar="N", help="Hedef forum konu ID'si (opsiyonel; >=1)"
    )
    p_forward.add_argument(
        "--hide-author", action="store_true",
        help="Orijinal göndereni gizle (drop_author=true)",
    )
    p_forward.add_argument(
        "--drop-media-captions", action="store_true",
        help="Medya caption'ını at (drop_media_captions=true; --hide-author ister)",
    )
    p_forward.add_argument("--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)")
    p_forward.add_argument(
        "--idempotency-key", metavar="ANAHTAR",
        help="Tekrar iletmeyi önleyen 1..128 karakterlik anahtar",
    )
    p_forward.add_argument(
        "--wait", action="store_true",
        help="Job terminal olana kadar bekle; kaynak/hedef/doğrulama özetini yazdır",
    )
    p_forward.add_argument(
        "--wait-timeout", type=float, default=600.0, metavar="SN",
        help="--wait için toplam bekleme bütçesi (varsayılan 600 sn; 0 = sınırsız)",
    )
    p_forward.set_defaults(func=cmd_forward)

    # album
    p_album = add_sub(
        "album",
        "Albüm/çoklu dosya gönder (POST /v1/albums; job kind=album): 1..10 öğe "
        "TEK job'da gönderilir. Telegram farklı medya sınıflarını aynı grupta "
        "kabul etmez: aynı sınıf öğeler (tümü video veya tümü belge; ör. 2 "
        "'.srt') tek Telegram medya grubunda birleşir (grouped=true, ortak "
        "grouped_id); karışık sınıf (ör. video + '.srt'/'.vtt' altyazı) ayrı "
        "ardışık mesajlarda gider (grouped=false, grouped_id=null, "
        "result.groups) — yine tek job, ikinci kuyruk yok. Video "
        "'as=document' + '.srt' aynı grupta birleşebilir ama oynatım/attribute "
        "kaybolur (önerilmez). Telegram'ın '.srt'yi videoya otomatik bağlaması "
        "doğrulanmadı. --file tekrarlıdır; her değer 'yol' veya 'yol::caption' "
        "biçimindedir (caption içinde '::' yok). '.srt'/'.vtt'/'.ass'/'.ssa' "
        "auto'da doküman olur; dry_run yok; öğeler sırayla yüklenir; foto ayrı "
        "tür değildir (doküman).",
    )
    p_album.add_argument(
        "--file",
        dest="files",
        action="append",
        required=True,
        metavar="YOL[::CAPTION]",
        help=(
            "Albüm öğesi (tekrarlı; 1..10 öğe). Biçim: 'yol' veya "
            "'yol::caption' (caption içinde '::' kullanılamaz). Örn. "
            "--file '/tmp/bolum.mp4::🎬 Bölüm 1' --file /tmp/bolum.srt"
        ),
    )
    p_album.add_argument(
        "--target",
        required=True,
        metavar="HEDEF",
        help="Hedef sohbet (zorunlu): 'me' (Kaydedilenler), sayısal ID veya @kullanıcıadı",
    )
    p_album.add_argument(
        "--topic", type=int, metavar="N", help="Hedef forum konu ID'si (opsiyonel; >=1)"
    )
    p_album.add_argument(
        "--reply-to",
        type=int,
        metavar="MSG_ID",
        help="Albümü bu mesaj ID'sine yanıt olarak gönder (reply_to_message_id; >=1)",
    )
    p_album.add_argument(
        "--silent", action="store_true", help="Sessiz gönderim (bildirim üretmez)"
    )
    p_album.add_argument(
        "--part-size-kb",
        type=int,
        choices=[128, 256, 512],
        metavar="{128,256,512}",
        help="Parça boyutu KiB (varsayılan 512)",
    )
    p_album.add_argument(
        "--concurrency",
        type=int,
        metavar="1-32",
        help="Paralel parça sayısı (1..32; vars. 8, en iyi 8–16)",
    )
    p_album.add_argument(
        "--account", metavar="HESAP", help="Hesap ID'si (varsayılan hesap)"
    )
    p_album.add_argument(
        "--idempotency-key",
        metavar="ANAHTAR",
        help="Tekrar gönderimi önleyen 1..128 karakterlik anahtar",
    )
    p_album.add_argument(
        "--wait",
        action="store_true",
        help=(
            "Job terminal olana kadar bekle; chat/count/message_ids/grouped_id, "
            "koşular (groups) ve öğe tablosu (dosya/message_id/boyut/tür/sha256) yazdır"
        ),
    )
    p_album.add_argument(
        "--wait-timeout",
        type=float,
        default=1800.0,
        metavar="SN",
        help="--wait için toplam bekleme bütçesi (varsayılan 1800 sn; 0 = sınırsız)",
    )
    p_album.set_defaults(func=cmd_album)

    # webhook (REST; MCP aracı yok)
    p_webhook = add_sub(
        "webhook",
        "Webhook yönetimi (REST; MCP aracı yok): list, create, get, patch, test, "
        "deliveries — /v1/webhooks* uçları. Silme ucu yoktur; devre dışı bırakmak "
        "için `patch ID --disabled` kullanın.",
    )
    wh_sub = p_webhook.add_subparsers(
        dest="webhook_action", metavar="EYLEM", required=True
    )

    def add_wh(name: str, help_text: str) -> argparse.ArgumentParser:
        return wh_sub.add_parser(
            name,
            parents=[common],
            help=help_text,
            description=help_text,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )

    p_wh_list = add_wh("list", "Webhook listesi: GET /v1/webhooks (secret gizli)")
    p_wh_list.set_defaults(func=cmd_webhook)

    p_wh_create = add_wh(
        "create",
        "Webhook kaydı: POST /v1/webhooks (secret yalnız bu yanıtta düz metin döner)",
    )
    p_wh_create.add_argument(
        "--hook-url", dest="hook_url", required=True, metavar="URL",
        help="Teslimat URL'si (http/https, <=2048; genel --url API taban adresidir)"
    )
    p_wh_create.add_argument(
        "--events", action="append", metavar="OLAY",
        help="Olaylar: job.done, job.failed, job.canceled (tekrarlı veya virgüllü; "
        "varsayılan üçü)",
    )
    p_wh_create.add_argument(
        "--secret", metavar="SIR", help="HMAC sırrı (>=8 karakter; yoksa 24 byte hex üretilir)"
    )
    p_wh_create.add_argument(
        "--account", metavar="HESAP", help="Hesap filtresi (varsayılan: tüm hesaplar)"
    )
    p_wh_create.add_argument(
        "--disabled", action="store_true", help="enabled:false ile kaydet (varsayılan true)"
    )
    p_wh_create.set_defaults(func=cmd_webhook)

    p_wh_get = add_wh("get", "Tek webhook: GET /v1/webhooks/{id} (secret gizli)")
    p_wh_get.add_argument("id", metavar="WEBHOOK_ID", help="Webhook ID'si (wh_...)")
    p_wh_get.set_defaults(func=cmd_webhook)

    p_wh_patch = add_wh(
        "patch",
        "Webhook güncelle: PATCH /v1/webhooks/{id} (en az bir alan; DELETE yok — "
        "devre dışı bırakmak için --disabled)",
    )
    p_wh_patch.add_argument("id", metavar="WEBHOOK_ID", help="Webhook ID'si (wh_...)")
    p_wh_patch.add_argument(
        "--hook-url", dest="hook_url", metavar="URL", help="Yeni teslimat URL'si"
    )
    p_wh_patch.add_argument(
        "--events", action="append", metavar="OLAY",
        help="Yeni olay listesi (tekrarlı veya virgüllü)",
    )
    p_wh_patch.add_argument("--secret", metavar="SIR", help="Yeni HMAC sırrı (>=8 karakter)")
    p_wh_patch.add_argument(
        "--account", metavar="HESAP", help="Yeni hesap filtresi (hesap ID'si)"
    )
    p_wh_patch.add_argument(
        "--enabled", action="store_true", help="enabled:true (yeniden etkinleştir)"
    )
    p_wh_patch.add_argument(
        "--disabled", action="store_true", help="enabled:false (devre dışı bırak)"
    )
    p_wh_patch.set_defaults(func=cmd_webhook)

    p_wh_test = add_wh(
        "test",
        "Test teslimatı: POST /v1/webhooks/{id}/test — kayıtlı URL'ye webhook.test "
        "olayı ile tek POST atar (5 sn timeout; delivered:false olsa da HTTP 200)",
    )
    p_wh_test.add_argument("id", metavar="WEBHOOK_ID", help="Webhook ID'si (wh_...)")
    p_wh_test.set_defaults(func=cmd_webhook)

    p_wh_del = add_wh(
        "deliveries",
        "Son teslimatlar: GET /v1/webhooks/{id}/deliveries (yeni önce)",
    )
    p_wh_del.add_argument("id", metavar="WEBHOOK_ID", help="Webhook ID'si (wh_...)")
    p_wh_del.add_argument(
        "--limit", type=int, metavar="1-100", help="Kayıt sayısı (vars. 20)"
    )
    p_wh_del.set_defaults(func=cmd_webhook)

    # events (SSE)
    p_events = add_sub(
        "events",
        "Job olaylarını SSE akışı olarak yaz (GET /v1/jobs/{job_id}/events; "
        "curl -N gibi). terminalde event: end; çıkış 0 yalnız status=done ise.",
    )
    p_events.add_argument("job_id", metavar="JOB_ID", help="Job ID'si (job_...)")
    p_events.add_argument(
        "--timeout-seconds", type=int, default=None, metavar="1-300",
        help="Sunucuda akışın en uzun süresi (1..300; vars. 120)",
    )
    p_events.set_defaults(func=cmd_events)

    return parser


# ---------------------------------------------------------------------------
# Giriş noktası
# ---------------------------------------------------------------------------


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI giriş noktası; çıkış kodunu döndürür."""
    parser = build_parser()
    args = parser.parse_args(argv)
    json_mode = bool(getattr(args, "json", False))
    if not hasattr(args, "func"):
        parser.print_help()
        return EXIT_USAGE

    try:
        client = _configured_client(args)
        return int(args.func(args, client))
    except UsageError as exc:
        if json_mode:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": {
                            "code": "USAGE_ERROR",
                            "message": str(exc),
                            "retryable": False,
                            "details": {},
                        },
                        "request_id": None,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(f"Kullanım hatası: {exc}", file=sys.stderr)
            print(
                "İpucu: `python -m clients.tgapi_client --help` veya "
                "`python -m clients.tgapi_client <komut> --help`",
                file=sys.stderr,
            )
        return EXIT_USAGE
    except ApiError as exc:
        _emit_error(args, exc)
        return EXIT_API_ERROR
    except KeyboardInterrupt:
        _note("İptal edildi (Ctrl-C).")
        return EXIT_API_ERROR
    except BrokenPipeError:  # pragma: no cover - `| head` gibi kullanımlar
        return EXIT_OK
    except Exception as exc:  # pragma: no cover - beklenmeyen hata
        if os.environ.get("TGAPI_DEBUG"):
            import traceback

            traceback.print_exc()
        if json_mode:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": {
                            "code": "CLIENT_ERROR",
                            "message": f"{type(exc).__name__}: {exc}",
                            "retryable": False,
                            "details": {},
                        },
                        "request_id": None,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(f"Beklenmeyen hata: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_API_ERROR
