#!/usr/bin/env python3
"""Telethon ile PARALEL parça yükleyerek yüksek hızlı dosya gönderimi.

Neden: Telethon'un `send_file`/`upload_file` fonksiyonu parçaları SIRAYLA yükler
(her parça için `await`), yani hız ~ parça_boyutu / RTT ile sınırlıdır. Ayrıca
Telethon her giden MTProto mesajını AES-IGE ile şifreler; `cryptg` kurulu
değilse bu, saf Python ya da yavaş bir libssl yolu üzerinden yapılır ve tek
başına ~6 MB/s tavan koyar. Bu betik iki şeyi değiştirir:

  1) AES için `cryptg` (C eklentisi) kullanır (kurulu değilse uyarır).
  2) 512 KB'lık parçaları `upload.saveBigFilePart` ile aynı anda N tane
     uçuşta olacak şekilde (varsayılan 8; 4-8 arası güvenli başlangıç) gönderir;
     sonra `InputFileBig` nesnesini `send_file`'a verir (Telegram'a tekrar
     yükleme yapmaz).

ÖNEMLİ AYAR: Telegram tek bağlantıda ~1-2 MiB'dan fazla uçuşta veriye
transport -429 / bağlantı kopması ile tepki verebilir (gotd kaynağındaki
"one connection: 1 MiB" notu; TDesktop oturum başına 1 MiB kullanır).
Bu yüzden önce `--concurrency 4` ve `--concurrency 10` ölçün; hata/flood
görürseniz düşürün, sorunsuz ve hız artıyorsa 12/16 deneyin. Daha yüksek
toplam in-flight için çok bağlantılı bir istemci (TDLib, teleproto, gotd
Uploader, tdl --pool) kullanın; bu betik bilinçli olarak TEK bağlantı
kullanır (ek oturum/AUTH_KEY_DUPLICATED riski yok).

Kullanım:
    # cryptg kurulumu (bir kez, çok önemli):
    ~/venvs/tg/bin/pip install cryptg

    # Sadece hız testi (mesaj göndermez; parçalar sunucuda süresi dolunca silinir):
    ~/venvs/tg/bin/python arastirma/ornek_hizli_yukle.py /yol/dosya.mkv --test --concurrency 10

    # Gerçek gönderim:
    ~/venvs/tg/bin/python arastirma/ornek_hizli_yukle.py /yol/dosya.mkv -1003910636325 \\
        --topic 513 --concurrency 10 --caption "başlık"

Hedef: sayısal ID, @kullaniciadi veya "me".
Oturum: --session ile verilir (varsayılan ~/kes/kes_send_session; mevcut
`tgsend_big.py` ile aynı kopya). Aynı .session dosyasını aynı anda iki süreç
kullanmamalıdır (SQLite kilidi); gerekirse kopyalayın.
Kimlik bilgileri: ~/telegram-user/.env içindeki TG_API_ID / TG_API_HASH
(veya ortam değişkenleri).

Not: Dosya <= 10 MB ise `saveFilePart` + MD5, > 10 MB ise `saveBigFilePart`
kullanılır (Telegram API kuralı). Part boyutu 512 KB'a sabitlenmiştir
(izin verilen en büyük ve önerilen değer).
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from telethon import TelegramClient, errors, helpers
from telethon.crypto import aes as _aes
from telethon.tl.functions.upload import SaveBigFilePartRequest, SaveFilePartRequest
from telethon.tl.types import (
    DocumentAttributeVideo,
    InputFile,
    InputFileBig,
)

PART_SIZE = 512 * 1024
BIG_FILE_THRESHOLD = 10 * 1024 * 1024
DEFAULT_CONCURRENCY = 10
MAX_PART_RETRIES = 6

HOME = Path.home()
DEFAULT_ENV = HOME / "telegram-user" / ".env"
DEFAULT_SESSION = HOME / "kes" / "kes_send_session"


def aes_backend() -> str:
    if _aes.cryptg:
        return "cryptg (hizli)"
    if _aes.libssl.encrypt_ige:
        return "libssl (yavas; cryptg kurun)"
    return "pyaes (cok yavas; cryptg kurun)"


def load_env(env_file: Path) -> None:
    """~/telegram-user/.env içinden TG_API_ID ve TG_API_HASH'i okur."""
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _read_exact(fd: int, length: int, offset: int) -> bytes:
    chunks = []
    got = 0
    while got < length:
        chunk = os.pread(fd, length - got, offset + got)
        if not chunk:
            break
        chunks.append(chunk)
        got += len(chunk)
    return b"".join(chunks)


def _file_md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


async def parallel_upload(
    client: TelegramClient,
    path: Path,
    *,
    concurrency: int = DEFAULT_CONCURRENCY,
    part_size: int = PART_SIZE,
    max_parts: int = 8000,
    progress=None,
) -> InputFile | InputFileBig:
    """Dosyayı paralel `saveBigFilePart` çağrılarıyla yükler ve InputFile* döndürür.

    Aynı Telethon bağlantısı üzerinde birden çok istek uçuşta olabilir
    (MTProto pipeline); bu yüzden ek oturum/istemci açmadan paralellik sağlanır.
    """
    path = Path(path)
    size = path.stat().st_size
    if size == 0:
        raise ValueError("Dosya bos")
    part_size = min(part_size, PART_SIZE)
    if part_size % 1024:
        raise ValueError("part_size 1024'un kati olmali")
    if 524288 % part_size:
        raise ValueError("512 KB, part_size'a tam bolunmeli")

    is_big = size > BIG_FILE_THRESHOLD
    part_count = (size + part_size - 1) // part_size
    if part_count > max_parts:
        raise ValueError(
            f"{part_count} parca > {max_parts} parca siniri "
            f"({part_size // 1024} KB parca ile ~{max_parts * part_size / 1048576:.0f} MiB): "
            "dosya bu hesap icin cok buyuk. 512 KB parca kullanin, dosyayi bolun "
            "veya Premium (4000 MiB) gerekir."
        )
    file_id = helpers.generate_random_long()
    loop = asyncio.get_running_loop()
    fd = os.open(path, os.O_RDONLY)
    sem = asyncio.Semaphore(max(1, concurrency))
    done = 0
    started = time.perf_counter()
    last_report = 0.0
    md5_hex = None if is_big else await asyncio.to_thread(_file_md5, path)

    async def upload_one(index: int) -> None:
        nonlocal done, last_report
        offset = index * part_size
        read_len = min(part_size, size - offset)
        async with sem:
            data = await loop.run_in_executor(None, _read_exact, fd, read_len, offset)
            if len(data) != read_len:
                raise IOError(f"parca {index} okunamadi ({len(data)}/{read_len})")
            if is_big:
                request = SaveBigFilePartRequest(file_id, index, part_count, data)
            else:
                request = SaveFilePartRequest(file_id, index, data)

            last_err: Exception | None = None
            for attempt in range(1, MAX_PART_RETRIES + 1):
                try:
                    ok = await client(request)
                    if ok:
                        last_err = None
                        break
                    last_err = RuntimeError(
                        f"saveFilePart({index}) False dondu (deneme {attempt})"
                    )
                except (errors.FloodPremiumWaitError, errors.FloodWaitError) as exc:
                    wait = max(int(getattr(exc, "seconds", 0)), 1) + 1
                    print(
                        f"[flood] parca {index}: {type(exc).__name__} {wait}s bekleniyor",
                        file=sys.stderr,
                        flush=True,
                    )
                    await asyncio.sleep(wait)
                    last_err = exc
                except (errors.RPCError, ConnectionError, OSError, asyncio.TimeoutError) as exc:
                    last_err = exc
                    print(
                        f"[retry] parca {index}: {type(exc).__name__} ({attempt}/{MAX_PART_RETRIES})",
                        file=sys.stderr,
                        flush=True,
                    )
                    await asyncio.sleep(min(2 * attempt, 10))
            if last_err is not None:
                raise RuntimeError(f"parca {index} yuklenemedi: {last_err!r}")

            done += read_len
            if progress:
                progress(done, size, time.perf_counter() - started)
            else:
                now = time.perf_counter()
                if now - last_report >= 2.0 or done >= size:
                    last_report = now
                    elapsed = max(now - started, 1e-6)
                    print(
                        f"\r{done / 1048576:8.1f}/{size / 1048576:.1f} MB "
                        f"{done / elapsed / 1048576:6.1f} MB/s",
                        end="",
                        flush=True,
                    )

    try:
        await asyncio.gather(*(upload_one(i) for i in range(part_count)))
    finally:
        os.close(fd)
    if not progress:
        print(flush=True)

    if is_big:
        return InputFileBig(file_id, part_count, path.name)
    return InputFile(file_id, part_count, path.name, md5_checksum=md5_hex)


def video_attributes(path: Path) -> tuple[list, Path | None]:
    """ffprobe/ffmpeg varsa video attribute'lari ve kapak üretir (opsiyonel)."""
    attributes: list = []
    thumb: Path | None = None
    try:
        out = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "json", str(path),
            ],
            capture_output=True, text=True, timeout=60,
        ).stdout
        js = json.loads(out or "{}")
        stream = (js.get("streams") or [{}])[0]
        duration = int(float((js.get("format") or {}).get("duration") or 0))
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
        if width and height:
            attributes = [
                DocumentAttributeVideo(
                    duration=duration, w=width, h=height, supports_streaming=True
                )
            ]
    except Exception as exc:  # noqa: BLE001
        print(f"[meta] ffprobe atlandi: {exc}", file=sys.stderr)
    try:
        candidate = path.with_suffix(".kapak.jpg")
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-ss", "1", "-i", str(path), "-vframes", "1",
                "-vf", "scale=320:-2", "-q:v", "4", str(candidate),
            ],
            timeout=60,
            check=False,
        )
        if candidate.exists() and candidate.stat().st_size:
            thumb = candidate
    except Exception:  # noqa: BLE001
        pass
    return attributes, thumb


async def run(args: argparse.Namespace) -> int:
    backend = aes_backend()
    print(f"[aes] {backend}", flush=True)
    if not _aes.cryptg:
        print(
            "[uyari] cryptg yok: AES-IGE ~6 MB/s (libssl) veya ~0.2 MB/s (pyaes) "
            "olabilir. 'pip install cryptg' ile ~300-500 MB/s'ye cikar.",
            file=sys.stderr,
            flush=True,
        )

    load_env(Path(args.env).expanduser())
    api_id = os.environ.get("TG_API_ID", "").strip()
    api_hash = os.environ.get("TG_API_HASH", "").strip()
    if not api_id or not api_hash:
        print(
            f"TG_API_ID / TG_API_HASH yok ({args.env}). "
            "Ortam degiskeni olarak verin veya .env dosyasini gosterin.",
            file=sys.stderr,
        )
        return 2

    path = Path(args.file).expanduser().resolve()
    if not path.is_file():
        print(f"dosya yok: {path}", file=sys.stderr)
        return 2
    if not args.test and not args.peer:
        print("hedef (peer) gerekli; ya da --test kullanin", file=sys.stderr)
        return 2

    session = Path(args.session).expanduser()
    client = TelegramClient(
        str(session), int(api_id), api_hash, flood_sleep_threshold=float(os.environ.get("HIZ_FLOOD_THRESHOLD", "300"))
    )
    await client.connect()
    try:
        if not await client.is_user_authorized():
            print(
                f"oturum yetkili degil: {session}. Once tg.py ile giris yapin "
                "veya --session ile yetkili bir kopya verin.",
                file=sys.stderr,
            )
            return 2

        me = await client.get_me()
        is_premium = bool(getattr(me, "premium", False))
        max_parts = 8000 if is_premium else 4000
        print(
            f"[hesap] id={getattr(me, 'id', '?')} premium={is_premium} "
            f"(parca siniri {max_parts})",
            flush=True,
        )
        size = path.stat().st_size
        print(
            f"[dosya] {path.name} ({size / 1048576:.1f} MB) | "
            f"paralellik={args.concurrency} part={args.part_size_kb}KB "
            f"(~{args.concurrency * args.part_size_kb / 1024:.1f} MB uçuşta)",
            flush=True,
        )
        t0 = time.perf_counter()
        input_file = await parallel_upload(
            client,
            path,
            concurrency=args.concurrency,
            part_size=max(1, args.part_size_kb) * 1024,
            max_parts=max_parts,
        )
        upload_secs = time.perf_counter() - t0
        mb = size / 1048576
        print(
            f"[yukleme] {upload_secs:.2f} s, {mb / max(upload_secs, 1e-9):.1f} MB/s "
            f"({mb * 8 / max(upload_secs, 1e-9):.0f} Mbps ortalama)",
            flush=True,
        )
        if args.test:
            print("[test] Mesaj gonderilmedi; parcalar sunucuda suresi dolunca silinir.")
            return 0

        peer = args.peer
        if peer == "me":
            entity = await client.get_me()
        else:
            if peer.lstrip("-").isdigit():
                peer = int(peer)
            entity = await client.get_entity(peer)
        attributes, thumb = video_attributes(path)
        kwargs: dict = dict(
            caption=args.caption or path.name,
            supports_streaming=True,
            force_document=False,
            attributes=attributes,
        )
        if thumb:
            kwargs["thumb"] = str(thumb)
        if args.topic:
            kwargs["reply_to"] = int(args.topic)

        t1 = time.perf_counter()
        msg = await client.send_file(entity, input_file, **kwargs)
        total = time.perf_counter() - t0
        print(
            f"[gonderim] msg_id={getattr(msg, 'id', '?')} | toplam {total:.2f} s "
            f"({mb / max(total, 1e-9):.1f} MB/s)",
            flush=True,
        )
        return 0
    finally:
        await client.disconnect()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", help="gonderilecek dosya")
    parser.add_argument("peer", nargs="?", help="hedef: ID, @kullaniciadi veya 'me'")
    parser.add_argument("--topic", type=int, default=0, help="forum konu (topic) ID")
    parser.add_argument("--caption", default="", help="mesaj basligi")
    parser.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_CONCURRENCY,
        help=f"ayni anda uçan parca sayisi (varsayilan {DEFAULT_CONCURRENCY}; 4/8/10/16 deneyin)",
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="sadece yukle, mesaj gonderme (hiz olcumu)",
    )
    parser.add_argument(
        "--session",
        default=str(DEFAULT_SESSION),
        help=f"Telethon oturum dosyasi (varsayilan {DEFAULT_SESSION})",
    )
    parser.add_argument(
        "--env", default=str(DEFAULT_ENV), help="TG_API_ID/TG_API_HASH icin .env yolu"
    )
    parser.add_argument(
        "--part-size-kb",
        type=int,
        default=PART_SIZE // 1024,
        help="parca boyutu KB (en fazla 512; varsayilan 512)",
    )
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
