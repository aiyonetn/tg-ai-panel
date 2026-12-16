"""Telegram'sız birim testleri: `tgapi.upload_engine` fake client ile (CONTRACT §5).

Fake client: `await client(request)` çağrısını yakalar; `SaveBigFilePartRequest` /
`SaveFilePartRequest` baytlarını hash'leyerek bütünlük doğrular; flood/retry/hata
senaryoları enjekte edilebilir. Gerçek Telegram bağlantısı YOKTUR.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from telethon import errors
from telethon.tl.functions.upload import SaveBigFilePartRequest, SaveFilePartRequest
from telethon.tl.types import DocumentAttributeVideo, InputFile, InputFileBig

from tgapi.uploads import engine as ue
from tgapi.uploads import media as ue_media
from tgapi.uploads import sender as ue_sender
from tgapi.domain.errors import ApiError, FloodWaitExceeded, JobCanceled

pytestmark = [pytest.mark.unit]

KIB = 1024
MIB = 1024 * 1024
PART_512 = 512 * KIB


# ---------------------------------------------------------------------------
# Fake client
# ---------------------------------------------------------------------------
class FakeClient:
    """Telethon istemcisi taklidi: `await client(request)` -> True/False veya hata."""

    def __init__(
        self,
        *,
        delay: float = 0.0,
        flood: dict[int, list[Exception]] | None = None,
        false_plan: dict[int, list[bool]] | None = None,
        error_plan: dict[int, list[Exception]] | None = None,
        on_request=None,
        store_bytes: bool = False,
    ) -> None:
        self.delay = delay
        self.flood = {k: list(v) for k, v in (flood or {}).items()}
        self.false_plan = {k: list(v) for k, v in (false_plan or {}).items()}
        self.error_plan = {k: list(v) for k, v in (error_plan or {}).items()}
        self.on_request = on_request
        self.store_bytes = store_bytes
        self.calls: list[dict] = []
        self.received: dict[int, dict] = {}
        self.bytes_by_part: dict[int, bytes] = {}
        self.in_flight = 0
        self.max_in_flight = 0

    async def __call__(self, request):
        is_big = isinstance(request, SaveBigFilePartRequest)
        is_small = isinstance(request, SaveFilePartRequest)
        assert is_big or is_small, f"beklenmeyen istek türü: {type(request).__name__}"
        part = int(request.file_part)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            self.calls.append(
                {
                    "part": part,
                    "big": is_big,
                    "len": len(request.bytes),
                    "file_id": request.file_id,
                    "total_parts": getattr(request, "file_total_parts", None),
                }
            )
            if self.on_request is not None:
                self.on_request(self, request)
            if self.delay:
                await asyncio.sleep(self.delay)
            for plan in (self.flood, self.false_plan, self.error_plan):
                actions = plan.get(part)
                if actions:
                    action = actions.pop(0)
                    if isinstance(action, Exception):
                        raise action
                    if action is False:
                        return False
                    break
            data = bytes(request.bytes)
            self.received[part] = {
                "len": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "big": is_big,
                "file_id": request.file_id,
                "total_parts": getattr(request, "file_total_parts", None),
                "md5": hashlib.md5(data).hexdigest(),
            }
            if self.store_bytes:
                self.bytes_by_part[part] = data
            return True
        finally:
            self.in_flight -= 1


def run(coro):
    return asyncio.run(coro)


def _write_pattern(path: Path, size: int) -> bytes:
    """Deterministik, sıfır olmayan içerik (bütünlük testleri için)."""
    data = bytes((i * 37 + 11) % 256 for i in range(size))
    path.write_bytes(data)
    return data


def _write_sparse(path: Path, size: int) -> None:
    with open(path, "wb") as fh:
        fh.truncate(size)


def _expected_digest(path: Path, offset: int, length: int) -> str:
    with open(path, "rb") as fh:
        fh.seek(offset)
        return hashlib.sha256(fh.read(length)).hexdigest()


def _assert_received_integrity(path: Path, fake: FakeClient, *, size: int, part_size: int) -> None:
    """Fake client'a giden her parça, dosyanın doğru dilimiyle birebir aynı olmalı."""
    part_count = (size + part_size - 1) // part_size
    assert sorted(fake.received) == list(range(part_count)), (
        f"parça indeksleri 0..{part_count - 1} olmalı; gelen: {sorted(fake.received)}"
    )
    got_total = 0
    file_ids = set()
    for index in range(part_count):
        offset = index * part_size
        length = min(part_size, size - offset)
        rec = fake.received[index]
        assert rec["len"] == length, f"parça {index} uzunluğu {rec['len']} != {length}"
        assert rec["sha256"] == _expected_digest(path, offset, length), (
            f"parça {index} içeriği dosyadaki dilimle uyuşmuyor (offset={offset}, len={length})"
        )
        got_total += rec["len"]
        file_ids.add(rec["file_id"])
    assert got_total == size, f"toplam yüklenen bayt {got_total} != dosya boyutu {size}"
    assert len(file_ids) == 1, f"tüm parçalar aynı file_id ile gitmeli: {file_ids}"
    # Başarısız denemeler hariç: her parça en az bir kez başarıyla alınmış olmalı
    success_parts = [c["part"] for c in fake.calls if c["part"] in fake.received]
    assert set(success_parts) == set(range(part_count))


# ---------------------------------------------------------------------------
# Parça sayısı / istek türü / InputFile
# ---------------------------------------------------------------------------
def test_small_file_uses_save_file_part_and_inputfile_with_md5(tmp_path):
    path = tmp_path / "kucuk.bin"
    size = 1 * MIB + 12345
    data = _write_pattern(path, size)
    fake = FakeClient()
    outcome = run(ue.parallel_upload(fake, path, concurrency=4, part_size_kb=512))

    assert outcome.size == size
    assert outcome.part_size == PART_512
    assert outcome.part_count == 3, f"1 MiB + 12345 bayt / 512 KiB = 3 parça: {outcome.part_count}"
    assert outcome.is_big is False
    assert outcome.dry_run is False
    assert outcome.flood_waits == 0 and outcome.retries == 0
    assert isinstance(outcome.input_file, InputFile), f"InputFile beklendi: {type(outcome.input_file).__name__}"
    assert outcome.input_file.id == outcome.file_id
    assert outcome.input_file.parts == 3
    assert outcome.input_file.name == "kucuk.bin"
    assert outcome.input_file.md5_checksum == hashlib.md5(data).hexdigest(), "InputFile MD5 yanlış"
    assert outcome.file_id != 0
    # Tüm istekler SaveFilePartRequest (küçük dosya); file_id aynı
    assert fake.calls and all(c["big"] is False for c in fake.calls), f"küçük dosyada SaveBigFilePart kullanılmamalı: {fake.calls}"
    _assert_received_integrity(path, fake, size=size, part_size=PART_512)
    assert {c["file_id"] for c in fake.calls} == {outcome.file_id}
    assert outcome.upload_seconds > 0
    assert outcome.avg_mb_s == pytest.approx(size / MIB / outcome.upload_seconds, rel=1e-6)
    assert outcome.avg_mb_s > 0


@pytest.mark.parametrize(
    "size,part_size_kb,expected_parts",
    [
        (1, 512, 1),                       # 1 bayt -> 1 parça (ceil)
        (PART_512, 512, 1),                # tam 512 KiB -> 1
        (PART_512 + 1, 512, 2),            # 512 KiB + 1 -> 2
        (2 * MIB, 128, 16),                # 2 MiB / 128 KiB = 16
        (2 * MIB, 256, 8),                 # 2 MiB / 256 KiB = 8
        (64 * MIB, 512, 128),              # 64 MiB / 512 KiB = 128
    ],
)
def test_part_count_ceil(tmp_path, size, part_size_kb, expected_parts):
    path = tmp_path / f"p_{size}_{part_size_kb}.bin"
    _write_sparse(path, size)
    fake = FakeClient()
    outcome = run(
        ue.parallel_upload(fake, path, concurrency=8, part_size_kb=part_size_kb, max_parts=10_000)
    )
    assert outcome.part_count == expected_parts, f"size={size}, part={part_size_kb}KB -> {outcome.part_count} != {expected_parts}"
    assert outcome.size == size
    assert len(fake.received) == expected_parts
    assert sum(rec["len"] for rec in fake.received.values()) == size
    assert outcome.is_big is (size > 10 * MIB)
    # Son parça boyutu: kalan bayt
    last_len = min(part_size_kb * KIB, size - (expected_parts - 1) * part_size_kb * KIB)
    assert fake.received[expected_parts - 1]["len"] == last_len


def test_exact_10mib_is_small_above_10mib_is_big(tmp_path):
    """Eşik: >10 MiB `saveBigFilePart` + InputFileBig; <=10 MiB `saveFilePart` + MD5 + InputFile."""
    small = tmp_path / "on_mib.bin"
    _write_sparse(small, 10 * MIB)
    fake_small = FakeClient()
    out_small = run(ue.parallel_upload(fake_small, small, concurrency=8))
    assert out_small.part_count == 20
    assert out_small.is_big is False
    assert isinstance(out_small.input_file, InputFile)
    assert all(c["big"] is False for c in fake_small.calls), "10 MiB tam sınırda SaveFilePart olmalı"

    big = tmp_path / "on_mib_arti.bin"
    _write_sparse(big, 10 * MIB + 1)
    fake_big = FakeClient()
    out_big = run(ue.parallel_upload(fake_big, big, concurrency=8))
    assert out_big.part_count == 21
    assert out_big.is_big is True
    assert isinstance(out_big.input_file, InputFileBig), f"InputFileBig beklendi: {type(out_big.input_file).__name__}"
    assert all(c["big"] is True for c in fake_big.calls), ">10 MiB SaveBigFilePart olmalı"
    assert all(c["total_parts"] == 21 for c in fake_big.calls), "file_total_parts tüm parçalarda 21 olmalı"
    assert not hasattr(out_big.input_file, "md5_checksum"), "InputFileBig'de MD5 alanı olmamalı"


def test_big_file_save_big_file_part_requests_and_inputfilebig(tmp_path):
    path = tmp_path / "buyuk.bin"
    size = 12 * MIB
    _write_sparse(path, size)
    fake = FakeClient()
    outcome = run(ue.parallel_upload(fake, path, concurrency=8, part_size_kb=512))

    assert outcome.is_big is True
    assert outcome.part_count == 24
    assert isinstance(outcome.input_file, InputFileBig)
    assert outcome.input_file.id == outcome.file_id
    assert outcome.input_file.parts == 24
    assert outcome.input_file.name == "buyuk.bin"
    assert all(c["big"] is True for c in fake.calls), "tüm istekler SaveBigFilePartRequest olmalı"
    assert {c["total_parts"] for c in fake.calls} == {24}
    assert all(c["len"] <= PART_512 for c in fake.calls), "parça boyutu 512 KiB'ı aşmamalı"
    _assert_received_integrity(path, fake, size=size, part_size=PART_512)
    # 12 MiB sıfır bayt: her parça sha256'sı sıfır bloğun özeti olmalı
    chunk = b"\x00" * PART_512
    assert fake.received[0]["sha256"] == hashlib.sha256(chunk).hexdigest()
    assert outcome.upload_seconds > 0
    assert outcome.avg_mb_s > 0


def test_part_size_128_and_256_byte_lengths(tmp_path):
    for part_size_kb, expected_parts in ((128, 8), (256, 4)):
        path = tmp_path / f"ps_{part_size_kb}.bin"
        size = 1 * MIB
        _write_pattern(path, size)
        fake = FakeClient()
        outcome = run(ue.parallel_upload(fake, path, concurrency=8, part_size_kb=part_size_kb))
        assert outcome.part_size == part_size_kb * KIB
        assert outcome.part_count == expected_parts
        assert all(c["len"] <= part_size_kb * KIB for c in fake.calls), f"{part_size_kb}KB parça sınırı aşıldı"
        _assert_received_integrity(path, fake, size=size, part_size=part_size_kb * KIB)


# ---------------------------------------------------------------------------
# dry_run
# ---------------------------------------------------------------------------
def test_dry_run_still_uploads_parts_but_marks_outcome(tmp_path):
    path = tmp_path / "dry.bin"
    size = 1 * MIB
    _write_pattern(path, size)
    fake = FakeClient()
    outcome = run(ue.parallel_upload(fake, path, dry_run=True, concurrency=4))
    assert outcome.dry_run is True
    assert outcome.part_count == 2
    assert len(fake.received) == 2, "dry_run'da parçalar yine yüklenmeli (hız ölçümü için)"
    assert isinstance(outcome.input_file, InputFile)
    _assert_received_integrity(path, fake, size=size, part_size=PART_512)

    fake2 = FakeClient()
    outcome2 = run(ue.parallel_upload(fake2, path, dry_run=False, concurrency=4))
    assert outcome2.dry_run is False


# ---------------------------------------------------------------------------
# Concurrency / in-flight / progress
# ---------------------------------------------------------------------------
def test_concurrency_limits_in_flight(tmp_path):
    path = tmp_path / "conc.bin"
    size = 2 * MIB  # 128 KiB parça -> 16 parça
    _write_sparse(path, size)

    for concurrency in (1, 4, 8):
        fake = FakeClient(delay=0.02)
        outcome = run(
            ue.parallel_upload(fake, path, concurrency=concurrency, part_size_kb=128, max_parts=10_000)
        )
        assert outcome.part_count == 16
        assert fake.max_in_flight <= concurrency, (
            f"concurrency={concurrency} iken in-flight {fake.max_in_flight} (semaphore ihlali)"
        )
        if concurrency > 1:
            assert fake.max_in_flight >= 2, f"concurrency={concurrency} iken paralellik görülmedi: {fake.max_in_flight}"
        else:
            assert fake.max_in_flight == 1, "concurrency=1'de tek parça uçuşta olmalı"
        _assert_received_integrity(path, fake, size=size, part_size=128 * KIB)


def test_progress_snapshots_monotonic_and_in_flight_bounded(tmp_path):
    path = tmp_path / "prog.bin"
    size = 1 * MIB
    _write_sparse(path, size)
    snapshots: list[dict] = []
    fake = FakeClient(delay=0.01)
    outcome = run(
        ue.parallel_upload(
            fake, path, concurrency=4, part_size_kb=128, max_parts=10_000,
            progress_cb=lambda p: snapshots.append(dict(p)),
        )
    )
    assert outcome.part_count == 8
    assert snapshots, "progress_cb hiç çağrılmadı"
    required = {
        "bytes_done", "bytes_total", "percent", "speed_mb_s", "parts_done",
        "parts_total", "in_flight", "elapsed_s", "flood_waits", "retries",
    }
    for snap in snapshots:
        assert required <= set(snap), f"progress alanı eksik: {required - set(snap)}"
        assert snap["bytes_total"] == size
        assert snap["parts_total"] == 8
        assert 0 <= snap["in_flight"] <= 4, f"progress.in_flight sınır dışı: {snap['in_flight']}"
        assert 0 <= snap["parts_done"] <= 8
        assert 0 <= snap["bytes_done"] <= size
        assert 0.0 <= snap["percent"] <= 100.0
    done_seq = [s["bytes_done"] for s in snapshots]
    assert done_seq == sorted(done_seq), f"bytes_done geriye gitti: {done_seq}"
    assert max(s["in_flight"] for s in snapshots) >= 2, "progress'te paralel in-flight görülmedi"
    assert snapshots[-1]["bytes_done"] == size
    assert snapshots[-1]["parts_done"] == 8
    assert snapshots[-1]["percent"] == 100.0
    assert snapshots[-1]["in_flight"] == 0
    elapsed_seq = [s["elapsed_s"] for s in snapshots]
    assert elapsed_seq == sorted(elapsed_seq), "elapsed_s geriye gitti"


def test_progress_callback_exception_swallowed(tmp_path):
    path = tmp_path / "cb.bin"
    _write_pattern(path, 300 * KIB)
    calls = {"n": 0}

    def bad_cb(progress):
        calls["n"] += 1
        raise RuntimeError("cb patladı")

    fake = FakeClient()
    outcome = run(ue.parallel_upload(fake, path, concurrency=2, progress_cb=bad_cb))
    assert calls["n"] >= 1
    assert outcome.part_count == 1
    assert outcome.size == 300 * KIB


# ---------------------------------------------------------------------------
# Cancel
# ---------------------------------------------------------------------------
def test_cancel_before_start_raises_job_canceled_without_requests(tmp_path):
    path = tmp_path / "cancel0.bin"
    _write_pattern(path, 100 * KIB)
    cancel_event = asyncio.Event()
    cancel_event.set()
    fake = FakeClient()
    with pytest.raises(JobCanceled):
        run(ue.parallel_upload(fake, path, concurrency=4, cancel_event=cancel_event))
    assert fake.calls == [], "iptal edilmiş iş hiç istek göndermemeli"


def test_cancel_mid_upload_stops_new_parts_and_raises_job_canceled(tmp_path):
    """Uçuşta 4 parça varken iptal: uçuştakiler tamamlanır, yeni parça başlamaz, JobCanceled."""
    path = tmp_path / "cancel1.bin"
    size = 4 * MIB  # 512 KiB -> 8 parça
    _write_sparse(path, size)
    cancel_event = asyncio.Event()
    sim = {"loop": None, "scheduled": False}

    def on_request(fake: FakeClient, request):
        # İlk 2 istek geldikten sonra (en az 2 parça uçuşta) iptal bayrağını zamanla
        if len(fake.calls) >= 2 and not sim["scheduled"]:
            sim["scheduled"] = True
            sim["loop"].call_later(0.02, cancel_event.set)

    fake = FakeClient(delay=0.05, on_request=on_request)

    async def main():
        sim["loop"] = asyncio.get_running_loop()
        with pytest.raises(JobCanceled):
            await ue.parallel_upload(fake, path, concurrency=4, cancel_event=cancel_event)

    started = time.time()
    run(main())
    elapsed = time.time() - started
    sent = len(fake.calls)
    assert 2 <= sent <= 4, f"iptal anında 2..4 parça uçuşta olmalı (concurrency=4); gönderilen: {sent}"
    assert sent < 8, "iptale rağmen tüm parçalar gönderilmiş"
    assert len(fake.received) == sent, "uçuştaki parçalar tamamlanmış olmalı (received == sent)"
    assert fake.in_flight == 0, "iptal sonrası uçuşta parça kalmamalı"
    assert elapsed < 3.0, f"iptal çok yavaş: {elapsed:.2f}s"
    # Hiçbir yeni istek gelmemeli (kısa bekleme sonrası)
    time.sleep(0.05)
    assert len(fake.calls) == sent, "iptalden sonra yeni parça isteği başlatılmış"


def test_cancel_interrupts_flood_sleep(tmp_path):
    """Flood uykusu sırasında iptal: 6 sn beklemeden hızla JobCanceled."""
    path = tmp_path / "cancel_flood.bin"
    _write_sparse(path, 100 * KIB)  # 1 parça
    cancel_event = asyncio.Event()
    fake = FakeClient(flood={0: [errors.FloodWaitError(request=None, capture=5)]})

    async def main():
        loop = asyncio.get_running_loop()
        loop.call_later(0.2, cancel_event.set)  # flood uykusunun (5+1=6 sn) içinde iptal
        with pytest.raises(JobCanceled):
            await ue.parallel_upload(fake, path, concurrency=4, cancel_event=cancel_event, max_flood_wait_s=120)

    started = time.time()
    run(main())
    elapsed = time.time() - started
    assert elapsed < 3.0, f"flood uykusu iptal edilebilir olmalı; {elapsed:.2f}s sürdü"
    assert len(fake.calls) == 1, f"flood sonrası tekrar denenmemeli: {fake.calls}"
    assert fake.in_flight == 0


# ---------------------------------------------------------------------------
# Flood / retry davranışı
# ---------------------------------------------------------------------------
def test_flood_wait_retry_then_success(tmp_path, monkeypatch):
    """Kısa FloodWait: aynı parça tekrar denenir; flood_waits/retries sayılır."""
    slept: list[float] = []

    async def fast_sleep(seconds, cancel_event):
        slept.append(seconds)
        return True

    monkeypatch.setattr(ue, "_sleep_or_cancel", fast_sleep)
    path = tmp_path / "flood.bin"
    size = 1 * MIB  # 2 parça
    _write_pattern(path, size)
    fake = FakeClient(flood={0: [errors.FloodWaitError(request=None, capture=3)]})
    outcome = run(ue.parallel_upload(fake, path, concurrency=2, max_flood_wait_s=120))
    assert outcome.flood_waits == 1, f"flood_waits: {outcome.flood_waits}"
    assert outcome.retries == 1, f"retries: {outcome.retries}"
    assert slept == [4.0], f"FloodWait(3) için 3+1=4 sn uyku beklenir: {slept}"
    part0_calls = [c for c in fake.calls if c["part"] == 0]
    assert len(part0_calls) == 2, f"parça 0 iki kez denenmeli (flood + başarı): {part0_calls}"
    _assert_received_integrity(path, fake, size=size, part_size=PART_512)


def test_flood_premium_wait_counts_and_retries(tmp_path, monkeypatch):
    slept: list[float] = []

    async def fast_sleep(seconds, cancel_event):
        slept.append(seconds)
        return True

    monkeypatch.setattr(ue, "_sleep_or_cancel", fast_sleep)
    path = tmp_path / "flood_premium.bin"
    _write_pattern(path, 100 * KIB)
    fake = FakeClient(flood={0: [errors.FloodPremiumWaitError(request=None, capture=2)]})
    outcome = run(ue.parallel_upload(fake, path, concurrency=2, max_flood_wait_s=120))
    assert outcome.flood_waits == 1, "FloodPremiumWaitError flood_waits sayacına yazılmalı"
    assert outcome.retries == 1
    assert slept == [3.0], f"FloodPremiumWait(2) -> 2+1=3 sn: {slept}"
    assert len(fake.received) == 1 and fake.received[0]["len"] == 100 * KIB


def test_flood_wait_exceeded_short_circuits(tmp_path, monkeypatch):
    """max_flood_wait_s aşılırsa beklemeden FloodWaitExceeded fırlar."""
    async def fail_sleep(seconds, cancel_event):  # pragma: no cover - çağrılmamalı
        raise AssertionError("sınırı aşan flood'da uyunmamalı")

    monkeypatch.setattr(ue, "_sleep_or_cancel", fail_sleep)
    path = tmp_path / "flood_big.bin"
    _write_sparse(path, 100 * KIB)
    fake = FakeClient(flood={0: [errors.FloodWaitError(request=None, capture=200)]})
    started = time.time()
    with pytest.raises(FloodWaitExceeded) as excinfo:
        run(ue.parallel_upload(fake, path, concurrency=2, max_flood_wait_s=120))
    assert time.time() - started < 2.0
    assert excinfo.value.seconds == 200
    assert excinfo.value.premium is False
    assert len(fake.calls) == 1, "sınırı aşan flood'da tekrar denenmemeli"


def test_flood_premium_exceeded_marks_premium(tmp_path, monkeypatch):
    async def fail_sleep(seconds, cancel_event):  # pragma: no cover
        raise AssertionError("uyunmamalı")

    monkeypatch.setattr(ue, "_sleep_or_cancel", fail_sleep)
    path = tmp_path / "flood_prem_big.bin"
    _write_sparse(path, 100 * KIB)
    fake = FakeClient(flood={0: [errors.FloodPremiumWaitError(request=None, capture=10)]})
    with pytest.raises(FloodWaitExceeded) as excinfo:
        run(ue.parallel_upload(fake, path, concurrency=2, max_flood_wait_s=5))
    assert excinfo.value.seconds == 10
    assert excinfo.value.premium is True


def test_flood_attempts_exhausted_after_six_tries(tmp_path, monkeypatch):
    """6 deneme kuralı: aynı parça 6 kez flood alırsa FloodWaitExceeded."""
    async def fast_sleep(seconds, cancel_event):
        return True

    monkeypatch.setattr(ue, "_sleep_or_cancel", fast_sleep)
    path = tmp_path / "flood6.bin"
    _write_sparse(path, 100 * KIB)
    fake = FakeClient(
        flood={0: [errors.FloodWaitError(request=None, capture=1) for _ in range(10)]}
    )
    with pytest.raises(FloodWaitExceeded) as excinfo:
        run(ue.parallel_upload(fake, path, concurrency=2, max_flood_wait_s=120))
    assert excinfo.value.seconds == 1
    assert len(fake.calls) == 6, f"6 deneme sonrası durmalı; çağrı sayısı: {len(fake.calls)}"
    assert fake.in_flight == 0
    assert fake.received == {}, "hiçbir parça başarıyla yüklenmemiş olmalı"


def test_false_save_retries_same_part(tmp_path, monkeypatch):
    """saveFilePart False -> tekrar denenir; başarıda retries sayacı artar."""
    slept: list[float] = []

    async def fast_sleep(seconds, cancel_event):
        slept.append(seconds)
        return True

    monkeypatch.setattr(ue, "_sleep_or_cancel", fast_sleep)
    path = tmp_path / "false.bin"
    _write_pattern(path, 200 * KIB)
    fake = FakeClient(false_plan={0: [False]})
    outcome = run(ue.parallel_upload(fake, path, concurrency=2))
    assert outcome.retries == 1, f"retries: {outcome.retries}"
    assert outcome.flood_waits == 0
    assert len([c for c in fake.calls if c["part"] == 0]) == 2, "False sonrası aynı parça tekrar denenmeli"
    assert slept == [0.5], f"ilk tekrar beklemesi 0.5 sn olmalı: {slept}"
    _assert_received_integrity(path, fake, size=200 * KIB, part_size=PART_512)


def test_connection_error_retry_then_success(tmp_path, monkeypatch):
    slept: list[float] = []

    async def fast_sleep(seconds, cancel_event):
        slept.append(seconds)
        return True

    monkeypatch.setattr(ue, "_sleep_or_cancel", fast_sleep)
    path = tmp_path / "conn.bin"
    _write_pattern(path, 200 * KIB)
    fake = FakeClient(error_plan={0: [ConnectionResetError("bağlantı koptu")]})
    outcome = run(ue.parallel_upload(fake, path, concurrency=2))
    assert outcome.retries == 1
    assert outcome.flood_waits == 0
    assert len([c for c in fake.calls if c["part"] == 0]) == 2
    assert slept == [2.0], f"ilk bağlantı hatası backoff'u 2 sn olmalı: {slept}"
    _assert_received_integrity(path, fake, size=200 * KIB, part_size=PART_512)


def test_connection_error_exhausted_raises_upload_failed(tmp_path, monkeypatch):
    slept: list[float] = []

    async def fast_sleep(seconds, cancel_event):
        slept.append(seconds)
        return True

    monkeypatch.setattr(ue, "_sleep_or_cancel", fast_sleep)
    path = tmp_path / "conn_bad.bin"
    _write_sparse(path, 100 * KIB)
    fake = FakeClient(error_plan={0: [ConnectionError("koptu") for _ in range(10)]})
    with pytest.raises(ApiError) as excinfo:
        run(ue.parallel_upload(fake, path, concurrency=2))
    err = excinfo.value
    assert err.code == "UPLOAD_FAILED", f"code: {err.code}"
    assert err.status_code == 502
    assert err.retryable is True, "UPLOAD_FAILED retryable olmalı"
    assert err.details and err.details.get("part") == 0
    assert len(fake.calls) == 6, f"6 deneme sonrası durmalı: {len(fake.calls)}"
    assert slept == [2.0, 4.0, 8.0, 8.0, 8.0], f"backoff 2,4,8,8,8 olmalı: {slept}"


def test_rpc_error_exhausted_raises_upload_failed(tmp_path, monkeypatch):
    async def fast_sleep(seconds, cancel_event):
        return True

    monkeypatch.setattr(ue, "_sleep_or_cancel", fast_sleep)
    path = tmp_path / "rpc_bad.bin"
    _write_sparse(path, 100 * KIB)

    def rpc_error():
        return errors.RPCError(request=None, message="rpc patladı", code=400)

    fake = FakeClient(error_plan={0: [rpc_error() for _ in range(10)]})
    with pytest.raises(ApiError) as excinfo:
        run(ue.parallel_upload(fake, path, concurrency=2))
    assert excinfo.value.code == "UPLOAD_FAILED"
    assert excinfo.value.retryable is True
    assert len(fake.calls) == 6


def test_all_parts_must_succeed_no_silent_partial_success(tmp_path, monkeypatch):
    """Bir parça kalıcı olarak başarısızsa iş başarı sayılmaz (UPLOAD_FAILED)."""
    async def fast_sleep(seconds, cancel_event):
        return True

    monkeypatch.setattr(ue, "_sleep_or_cancel", fast_sleep)
    path = tmp_path / "partial.bin"
    _write_sparse(path, 1 * MIB)  # 2 parça
    # delay: parça 0'ın (başarılı) tamamlanması, parça 1'in 6 denemelik hata döngüsünden önce bitsin
    fake = FakeClient(
        delay=0.02,
        false_plan={1: [False for _ in range(10)]},
    )
    with pytest.raises(ApiError) as excinfo:
        run(ue.parallel_upload(fake, path, concurrency=2))
    assert excinfo.value.code == "UPLOAD_FAILED"
    assert excinfo.value.retryable is True
    assert 0 in fake.received and 1 not in fake.received, (
        f"parça 0 başarılı, parça 1 başarısız olmalı; received={sorted(fake.received)}"
    )
    assert fake.in_flight == 0, "hata sonrası uçuşta parça kalmamalı"


# ---------------------------------------------------------------------------
# Argüman / dosya hata yolları
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("concurrency", [0, 33, -1])
def test_invalid_concurrency_value_error(tmp_path, concurrency):
    path = tmp_path / "x.bin"
    _write_sparse(path, 100 * KIB)
    with pytest.raises(ValueError):
        run(ue.parallel_upload(FakeClient(), path, concurrency=concurrency))


@pytest.mark.parametrize("part_size_kb", [64, 1024, 0, 513])
def test_invalid_part_size_value_error(tmp_path, part_size_kb):
    path = tmp_path / "x.bin"
    _write_sparse(path, 100 * KIB)
    with pytest.raises(ValueError):
        run(ue.parallel_upload(FakeClient(), path, part_size_kb=part_size_kb))


def test_empty_file_validation_error(tmp_path):
    path = tmp_path / "bos.bin"
    path.write_bytes(b"")
    fake = FakeClient()
    with pytest.raises(ApiError) as excinfo:
        run(ue.parallel_upload(fake, path))
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422
    assert fake.calls == []


def test_file_too_large_before_any_upload(tmp_path):
    path = tmp_path / "buyuk.bin"
    _write_sparse(path, 3 * PART_512)  # 3 parça
    fake = FakeClient()
    with pytest.raises(ApiError) as excinfo:
        run(ue.parallel_upload(fake, path, part_size_kb=512, max_parts=2))
    err = excinfo.value
    assert err.code == "FILE_TOO_LARGE"
    assert err.status_code == 400
    assert err.retryable is False
    assert err.details == {"part_count": 3, "max_parts": 2, "part_size_kb": 512}
    assert fake.calls == [], "FILE_TOO_LARGE'da hiçbir parça yüklenmemeli"


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        run(ue.parallel_upload(FakeClient(), tmp_path / "yok.bin"))


def test_error_message_mentions_file_too_large_info(tmp_path):
    path = tmp_path / "buyuk2.bin"
    _write_sparse(path, 3 * PART_512)
    with pytest.raises(ApiError) as excinfo:
        run(ue.parallel_upload(FakeClient(), path, part_size_kb=512, max_parts=2))
    msg = excinfo.value.message
    assert "part" in msg.lower() or "parça" in msg.lower() or "3" in msg, f"mesaj bilgi içermiyor: {msg!r}"
    assert "2" in msg or "MiB" in msg, f"mesaj sınır bilgisi içermiyor: {msg!r}"


# ---------------------------------------------------------------------------
# send_uploaded
# ---------------------------------------------------------------------------
class FakeSendClient:
    def __init__(self, msg=None):
        self.calls: list[dict] = []
        self.msg = msg or SimpleNamespace(message_id=444, chat_id=-100123, date="2026-12-16T01:00:00Z", reply_to=None)

    async def send_file(self, entity, input_file, **kwargs):
        self.calls.append({"entity": entity, "input_file": input_file, "kwargs": kwargs})
        return self.msg


def test_send_uploaded_minimal_kwargs():
    client = FakeSendClient()
    entity = object()
    input_file = InputFile(123, 2, "a.bin", md5_checksum="x")
    msg = run(ue_sender.send_uploaded(client, entity, input_file))
    assert msg is client.msg
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["entity"] is entity and call["input_file"] is input_file
    kw = call["kwargs"]
    assert kw["caption"] == ""
    assert kw["attributes"] == []
    assert kw["supports_streaming"] is True
    assert kw["force_document"] is False
    for absent in ("parse_mode", "reply_to", "thumb", "silent"):
        assert absent not in kw, f"varsayılanda {absent} gönderilmemeli: {kw}"


def test_send_uploaded_all_options():
    client = FakeSendClient()
    entity = {"id": -1003910636325}
    input_file = InputFileBig(321, 128, "bolum.mkv")
    attr = DocumentAttributeVideo(duration=42, w=1920, h=1080, supports_streaming=True)
    thumb = Path("/tmp/kapak.jpg")
    run(
        ue_sender.send_uploaded(
            client, entity, input_file,
            caption="başlık Ğüşiöç",
            parse_mode="html",
            topic=513,
            attributes=[attr],
            thumb=thumb,
            supports_streaming=False,
            force_document=True,
            silent=True,
        )
    )
    kw = client.calls[0]["kwargs"]
    assert kw["caption"] == "başlık Ğüşiöç"
    assert kw["parse_mode"] == "html"
    assert kw["reply_to"] == 513, "topic -> reply_to=topic olmalı"
    assert kw["attributes"] == [attr]
    assert kw["thumb"] == "/tmp/kapak.jpg", f"thumb yol (str) olmalı: {kw['thumb']!r}"
    assert kw["supports_streaming"] is False
    assert kw["force_document"] is True
    assert kw["silent"] is True


def test_send_uploaded_no_topic_no_reply_to():
    client = FakeSendClient()
    run(ue_sender.send_uploaded(client, "me", InputFile(1, 1, "x.bin", md5_checksum="m"), topic=None))
    assert "reply_to" not in client.calls[0]["kwargs"], "topic yokken reply_to gönderilmemeli"


# ---------------------------------------------------------------------------
# cryptg / AES arka ucu, düşük seviye yardımcılar
# ---------------------------------------------------------------------------
def test_aes_backend_cryptg():
    assert ue.cryptg_available() is True, "cryptg bu ortamda kurulu olmalı"
    assert ue.aes_backend() == "cryptg"
    assert ue.aes_backend() in ("cryptg", "libssl", "pyaes")


def test_read_exact_and_file_md5(tmp_path):
    path = tmp_path / "raw.bin"
    data = _write_pattern(path, 1000)
    fd = os.open(path, os.O_RDONLY)
    try:
        assert ue._read_exact(fd, 100, 0) == data[:100]
        assert ue._read_exact(fd, 50, 200) == data[200:250]
        assert ue._read_exact(fd, 500, 900) == data[900:1000], "EOF'ta kısa okuma kalan baytları döndürmeli"
        assert ue._read_exact(fd, 10, 1000) == b""
    finally:
        os.close(fd)
    assert ue._file_md5(path) == hashlib.md5(data).hexdigest()


# ---------------------------------------------------------------------------
# prepare_media (as / thumbnail kuralları) — ffmpeg/ffprobe gerçek araçlar
# ---------------------------------------------------------------------------
def _make_mp4(path: Path) -> bool:
    import shutil
    import subprocess

    if shutil.which("ffmpeg") is None:
        return False
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ],
        capture_output=True, text=True, timeout=60,
    )
    return proc.returncode == 0 and path.is_file() and path.stat().st_size > 0


def test_probe_video_valid_and_garbage(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    if not _make_mp4(mp4):
        pytest.skip("ffmpeg yok; video probe testi atlandı")
    meta = ue_media.probe_video(mp4)
    assert meta is not None, "geçerli mp4 için probe_video None döndü"
    assert meta["width"] == 160 and meta["height"] == 120, f"video boyutu: {meta}"
    assert meta["duration"] >= 1, f"süre: {meta}"

    garbage = tmp_path / "bozuk.mp4"
    garbage.write_bytes(b"bu bir video degil\n" * 10)
    assert ue_media.probe_video(garbage) is None, "bozuk dosya için probe_video None dönmeli"
    assert ue_media.probe_video(tmp_path / "olmayan.mp4") is None


def test_prepare_media_auto_valid_mp4_generates_thumb_and_attributes(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    if not _make_mp4(mp4):
        pytest.skip("ffmpeg yok; video testi atlandı")
    out_dir = tmp_path / "tmpout"
    plan = ue_media.prepare_media(mp4, as_mode="auto", thumbnail_mode="auto", tmp_dir=out_dir, job_id="job_test1")
    try:
        assert plan.is_video is True, "as=auto + geçerli mp4 -> video"
        assert len(plan.attributes) == 1, f"1 video attribute beklendi: {plan.attributes}"
        attr = plan.attributes[0]
        assert isinstance(attr, DocumentAttributeVideo)
        assert attr.w == 160 and attr.h == 120 and attr.duration >= 1
        assert attr.supports_streaming is True
        assert plan.thumb is not None, "thumbnail=auto + video -> kapak üretilmeli"
        assert plan.generated_thumb == plan.thumb
        assert plan.thumb.is_file() and plan.thumb.stat().st_size > 0, "kapak dosyası oluşmadı"
        assert plan.thumb.suffix == ".jpg", f"kapak JPG olmalı: {plan.thumb}"
        assert plan.thumb.parent == out_dir
    finally:
        plan.cleanup()
    assert not (out_dir / "thumb_job_test1.jpg").exists(), "cleanup() üretilen kapağı silmeli"


def test_prepare_media_auto_garbage_mp4_is_document(tmp_path):
    garbage = tmp_path / "bozuk.mp4"
    garbage.write_bytes(b"video degil\n" * 10)
    plan = ue_media.prepare_media(garbage, as_mode="auto", thumbnail_mode="auto", tmp_dir=tmp_path / "out", job_id="job_g")
    assert plan.is_video is False, "as=auto + ffprobe başarısız -> doküman"
    assert plan.attributes == []
    assert plan.thumb is None
    assert plan.generated_thumb is None


def test_prepare_media_as_video_requires_probe(tmp_path):
    garbage = tmp_path / "bozuk.mp4"
    garbage.write_bytes(b"video degil\n" * 10)
    with pytest.raises(ApiError) as excinfo:
        ue_media.prepare_media(garbage, as_mode="video")
    err = excinfo.value
    assert err.code == "VIDEO_METADATA_FAILED"
    assert err.status_code == 400
    assert err.retryable is False
    assert err.details == {"file": "bozuk.mp4", "as": "video"}


def test_prepare_media_as_document_ignores_video(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    if not _make_mp4(mp4):
        pytest.skip("ffmpeg yok; video testi atlandı")
    plan = ue_media.prepare_media(mp4, as_mode="document", thumbnail_mode="auto", tmp_dir=tmp_path / "out", job_id="job_d")
    assert plan.is_video is False, "as=document -> video attribute yok"
    assert plan.attributes == []
    assert plan.thumb is None and plan.generated_thumb is None


def test_prepare_media_as_video_with_thumbnail_none(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    if not _make_mp4(mp4):
        pytest.skip("ffmpeg yok; video testi atlandı")
    plan = ue_media.prepare_media(mp4, as_mode="video", thumbnail_mode="none", tmp_dir=tmp_path / "out", job_id="job_n")
    assert plan.is_video is True
    assert len(plan.attributes) == 1
    assert plan.thumb is None, "thumbnail=none -> kapak yok"
    assert plan.generated_thumb is None
    assert not (tmp_path / "out" / "thumb_job_n.jpg").exists()


def test_prepare_media_explicit_thumbnail_path(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    if not _make_mp4(mp4):
        pytest.skip("ffmpeg yok; video testi atlandı")
    cover = tmp_path / "kapak.jpg"
    cover.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    plan = ue_media.prepare_media(
        mp4, as_mode="video", thumbnail_mode=str(cover), allowed_roots=[tmp_path], tmp_dir=tmp_path / "out", job_id="job_c"
    )
    assert plan.is_video is True
    assert plan.thumb == cover.resolve(), f"açık kapak yolu: {plan.thumb}"
    assert plan.generated_thumb is None
    plan.cleanup()
    assert cover.exists(), "cleanup kullanıcının verdiği kapağı silmemeli"


def test_prepare_media_explicit_thumbnail_outside_roots_rejected(tmp_path):
    mp4 = tmp_path / "clip.mp4"
    if not _make_mp4(mp4):
        pytest.skip("ffmpeg yok; video testi atlandı")
    with pytest.raises(ApiError) as excinfo:
        ue_media.prepare_media(
            mp4, as_mode="video", thumbnail_mode="/etc/hostname", allowed_roots=[tmp_path], tmp_dir=tmp_path / "out"
        )
    assert excinfo.value.code == "PATH_NOT_ALLOWED"
    assert excinfo.value.status_code == 403


def test_prepare_media_invalid_modes(tmp_path):
    path = tmp_path / "x.bin"
    path.write_bytes(b"x")
    with pytest.raises(ApiError) as excinfo:
        ue_media.prepare_media(path, as_mode="audio")
    assert excinfo.value.code == "VALIDATION_ERROR"
    assert excinfo.value.status_code == 422
    with pytest.raises(ApiError) as excinfo:
        ue_media.prepare_media(path, as_mode="auto", thumbnail_mode="")
    assert excinfo.value.code == "VALIDATION_ERROR"
