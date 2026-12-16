#!/usr/bin/env python3
"""Aynı hesabı N ayrı TCP bağlantısıyla (N Telethon istemcisi, aynı StringSession)
kullanarak 256 KiB/512 KiB parçaları paralel yükleyen DENEYSEL ölçüm betiği.

Amaç: tek bağlantı ~20 MB/s'de plato yaparsa, çok bağlantının (Y>1) kazanç getirip
getirmediğini ve AUTH_KEY_DUPLICATED / wrong session ID / -429 davranışını ölçmek.

Kullanım:
  PYTHONPATH=/tmp/tgcryptg ~/venvs/tg/bin/python arastirma/cok_baglanti_test.py \
      /tmp/tg_hiz_test_256.bin --connections 2 --inflight 4 \
      --session arastirma/hesap_447862617899

Not: Aynı oturumun (auth key) çok istemcide kullanılması resmî olarak önerilmez;
FAQ "multiple connections ... seems to confuse Telegram" uyarır. Bu betik test amaçlıdır.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

from telethon import TelegramClient, errors, helpers
from telethon.crypto import aes as _aes
from telethon.sessions import SQLiteSession, StringSession
from telethon.tl.functions.upload import SaveBigFilePartRequest
from telethon.tl.types import InputFileBig

PART_SIZE = 512 * 1024
BIG_THRESHOLD = 10 * 1024 * 1024
MAX_RETRIES = 6


def load_env(env_file: Path) -> None:
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def aes_backend() -> str:
    if _aes.cryptg:
        return "cryptg (hizli)"
    if _aes.libssl.encrypt_ige:
        return "libssl (yavas)"
    return "pyaes (cok yavas)"


def _read_exact(fd: int, length: int, offset: int) -> bytes:
    parts = []
    got = 0
    while got < length:
        b = os.pread(fd, length - got, offset + got)
        if not b:
            break
        parts.append(b)
        got += len(b)
    return b"".join(parts)


async def main(args: argparse.Namespace) -> int:
    load_env(Path(args.env).expanduser())
    api_id = int(os.environ["TG_API_ID"])
    api_hash = os.environ["TG_API_HASH"]
    path = Path(args.file).expanduser().resolve()
    size = path.stat().st_size
    part_size = args.part_size_kb * 1024
    part_count = (size + part_size - 1) // part_size
    if size <= BIG_THRESHOLD:
        print("Bu betik >10 MiB dosyalar icin", file=sys.stderr)
        return 2
    print(f"[aes] {aes_backend()} | dosya {size/1048576:.1f} MB | {part_count} parca x {part_size//1024} KB", flush=True)
    print(f"[plan] {args.connections} baglanti x {args.inflight} eszamanli parca = {args.connections*args.inflight} parca / ~{args.connections*args.inflight*part_size/1048576:.1f} MB ucus", flush=True)

    sess = SQLiteSession(str(Path(args.session).expanduser()))
    sess_str = StringSession.save(sess)
    clients = [
        TelegramClient(StringSession(sess_str), api_id, api_hash, flood_sleep_threshold=float(os.environ.get("HIZ_FLOOD_THRESHOLD", "300")))
        for _ in range(args.connections)
    ]

    connected = []
    try:
        for i, c in enumerate(clients):
            try:
                await c.connect()
                if not await c.is_user_authorized():
                    print(f"[hata] baglanti {i}: yetkisiz", file=sys.stderr)
                    return 2
                connected.append(c)
                print(f"[baglanti {i}] dc={c.session.dc_id} ok", flush=True)
            except Exception as exc:  # noqa: BLE001
                msg = f"{type(exc).__name__}: {exc}"
                print(f"[hata] baglanti {i}: {msg}", file=sys.stderr, flush=True)
                if "AUTH_KEY" in msg.upper() or "DUPLICATED" in msg.upper():
                    print("[uyari] AUTH_KEY_DUPLICATED olabilir; oturum gecersizlesmis olabilir.", file=sys.stderr)
                return 3
        me = await clients[0].get_me()
        print(f"[hesap] id={me.id} premium={bool(getattr(me,'premium',False))}", flush=True)

        file_id = helpers.generate_random_long()
        fd = os.open(path, os.O_RDONLY)
        loop = asyncio.get_running_loop()
        lock = asyncio.Lock()
        next_part = 0
        done = 0
        counts = [0] * len(connected)
        errors_by_client = [0] * len(connected)
        started = time.perf_counter()
        last_report = 0.0

        async def worker(c: TelegramClient, sem: asyncio.Semaphore, ci: int) -> None:
            nonlocal next_part, done, last_report
            while True:
                async with lock:
                    if next_part >= part_count:
                        return
                    idx = next_part
                    next_part += 1
                offset = idx * part_size
                read_len = min(part_size, size - offset)
                async with sem:
                    data = await loop.run_in_executor(None, _read_exact, fd, read_len, offset)
                    if len(data) != read_len:
                        raise IOError(f"parca {idx} okunamadi")
                    req = SaveBigFilePartRequest(file_id, idx, part_count, data)
                    last_err: Exception | None = None
                    for attempt in range(1, MAX_RETRIES + 1):
                        try:
                            ok = await c(req)
                            if ok:
                                last_err = None
                                break
                            last_err = RuntimeError(f"parca {idx} reddedildi")
                        except (errors.FloodPremiumWaitError, errors.FloodWaitError) as exc:
                            wait = max(int(getattr(exc, "seconds", 0)), 1) + 1
                            print(f"[flood] baglanti {ci} parca {idx}: {type(exc).__name__} {wait}s", file=sys.stderr, flush=True)
                            await asyncio.sleep(wait)
                            last_err = exc
                        except (errors.RPCError, ConnectionError, OSError, asyncio.TimeoutError) as exc:
                            last_err = exc
                            print(f"[retry] baglanti {ci} parca {idx}: {type(exc).__name__} ({attempt}/{MAX_RETRIES})", file=sys.stderr, flush=True)
                            await asyncio.sleep(min(2 * attempt, 10))
                    if last_err is not None:
                        errors_by_client[ci] += 1
                        raise RuntimeError(f"parca {idx} yuklenemedi: {last_err!r}")
                    counts[ci] += 1
                    done += read_len
                    now = time.perf_counter()
                    if now - last_report >= 2.0 or done >= size:
                        last_report = now
                        el = max(now - started, 1e-6)
                        print(f"\r{done/1048576:7.1f}/{size/1048576:.1f} MB {done/el/1048576:6.1f} MB/s", end="", flush=True)

        sems = [asyncio.Semaphore(args.inflight) for _ in connected]
        try:
            await asyncio.gather(*(
                worker(connected[i], sems[i], i)
                for i in range(len(connected)) for _ in range(args.inflight)
            ))
        finally:
            os.close(fd)
        print(flush=True)
        el = time.perf_counter() - started
        mb = size / 1048576
        print(f"[sonuc] {args.connections} conn x {args.inflight} = {args.connections*args.inflight} parca | {el:.2f} s | {mb/el:.1f} MB/s ({mb*8/el:.0f} Mbps)", flush=True)
        print(f"[parca/baglanti] {counts} | hata={errors_by_client}", flush=True)
        return 0
    finally:
        for c in connected:
            try:
                await c.disconnect()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--connections", type=int, default=2)
    ap.add_argument("--inflight", type=int, default=4)
    ap.add_argument("--part-size-kb", type=int, default=512)
    ap.add_argument("--session", default=str(Path(__file__).resolve().parent / "hesap_447862617899"))
    ap.add_argument("--env", default=str(Path.home() / "telegram-user" / ".env"))
    raise SystemExit(asyncio.run(main(ap.parse_args())))
