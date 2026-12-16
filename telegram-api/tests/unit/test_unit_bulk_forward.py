"""Telegram'sız birim testleri: toplu forward (`POST /v1/forward/bulk`).

Gerçek Telegram/HTTP bağlantısı yoktur. Fake repo/manager/worker ile istek
şeması, 1..50 limiti, kaynak/hedef doğrulaması, override'lar, idempotency,
preflight atomikliği, `resolve_entity` çağrı sayısı ve route kaydı sınanır.
"""
from __future__ import annotations

import asyncio
import copy
import json
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from tgapi.api.router import build_router
from tgapi.api.routes.forwards import create_bulk_forward as create_bulk_forward_route
from tgapi.api.schemas.forward import BulkForwardItem, BulkForwardRequest, ForwardRequest
from tgapi.domain.errors import ApiError
from tgapi.persistence.database import Database
from tgapi.persistence.repositories import Repositories, default_progress
from tgapi.services import forward_service

pytestmark = pytest.mark.unit

LINK_A = "https://t.me/c/3930719892/256"
LINK_B = "https://t.me/c/3930719892/300"
LINK_TOPIC = "https://t.me/c/3930719892/55/301"


# ---------------------------------------------------------------------------
# Fake altyapı
# ---------------------------------------------------------------------------
class FakeJobs:
    """`JobsRepository` idempotency/create/public davranışını taklit eder."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.created_count = 0
        self._seq = 0

    def find_idempotent(self, account: str, kind: str, idempotency_key: str) -> dict[str, Any] | None:
        row = self.by_key.get((account, kind, idempotency_key))
        return copy.deepcopy(row) if row is not None else None

    def create_or_get_job(
        self,
        *,
        kind: str,
        account: str,
        request: dict[str, Any],
        request_hash: str,
        idempotency_key: str | None = None,
        source_job_id: str | None = None,
        progress: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, bool]:
        if idempotency_key:
            existing = self.by_key.get((account, kind, idempotency_key))
            if existing is not None:
                if existing["request_hash"] == request_hash:
                    return copy.deepcopy(existing), True
                return None, False
        self._seq += 1
        job: dict[str, Any] = {
            "id": f"job_{self._seq:012x}",
            "kind": kind,
            "account": account,
            "status": "queued",
            "created_at": "2026-12-16T12:00:00Z",
            "started_at": None,
            "finished_at": None,
            "idempotency_key": idempotency_key,
            "request": copy.deepcopy(request),
            "request_hash": request_hash,
            "progress": copy.deepcopy(progress) if progress is not None else {},
            "result": None,
            "error": None,
        }
        self.rows[job["id"]] = copy.deepcopy(job)
        if idempotency_key:
            self.by_key[(account, kind, idempotency_key)] = copy.deepcopy(job)
        self.created_count += 1
        return copy.deepcopy(job), False

    @staticmethod
    def public_job(job: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": job["id"],
            "kind": job["kind"],
            "account": job["account"],
            "status": job["status"],
            "created_at": job["created_at"],
            "started_at": job["started_at"],
            "finished_at": job["finished_at"],
            "idempotency_key": job["idempotency_key"],
            "request": copy.deepcopy(job["request"]),
            "progress": copy.deepcopy(job["progress"]),
            "result": copy.deepcopy(job["result"]),
            "error": copy.deepcopy(job["error"]),
        }


class FakeRepos:
    def __init__(self) -> None:
        self.jobs = FakeJobs()


class FakeManager:
    def __init__(
        self,
        *,
        default_account: str = "test",
        known: tuple[str, ...] = ("test",),
        resolve_error: ApiError | None = None,
    ) -> None:
        self.default_account = default_account
        self._known = tuple(known)
        self.resolve_error = resolve_error
        self.resolve_calls: list[tuple[str, str]] = []

    def is_known(self, account: str) -> bool:
        return account in self._known

    def account_ids(self) -> list[str]:
        return list(self._known)

    async def resolve_entity(self, account: str, target: str) -> Any:
        self.resolve_calls.append((account, target))
        if self.resolve_error is not None:
            raise self.resolve_error
        return SimpleNamespace(id=1)


class FakeWorker:
    def __init__(self) -> None:
        self.submitted: list[dict[str, Any]] = []

    def submit(self, job: dict[str, Any]) -> None:
        self.submitted.append(job)


def _env(**manager_kwargs: Any) -> tuple[FakeRepos, FakeManager, FakeWorker]:
    return FakeRepos(), FakeManager(**manager_kwargs), FakeWorker()


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _bulk(messages: list[dict[str, Any]] | None = None, **overrides: Any) -> BulkForwardRequest:
    data: dict[str, Any] = {
        "account": "test",
        "target": "me",
        "messages": messages if messages is not None else [{"message_link": LINK_A}],
    }
    data.update(overrides)
    return BulkForwardRequest(**data)


def _request(repos: FakeRepos, manager: FakeManager, worker: FakeWorker) -> SimpleNamespace:
    return SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(config=None, repos=repos, manager=manager, worker=worker)
        ),
        state=SimpleNamespace(request_id="req_bulk_test"),
    )


# ---------------------------------------------------------------------------
# Şema: limit, extra=forbid, override ve drop/hide doğrulaması
# ---------------------------------------------------------------------------
def test_bulk_messages_limit_one_and_fifty_accepted():
    one = _bulk([{"message_link": LINK_A}])
    assert len(one.messages) == 1
    fifty = _bulk([{"message_link": LINK_A}] * 50)
    assert len(fifty.messages) == 50


@pytest.mark.parametrize("count", [0, 51])
def test_bulk_messages_limit_rejects_zero_and_more_than_fifty(count):
    with pytest.raises(ValidationError):
        _bulk([{"message_link": LINK_A}] * count)


def test_bulk_extra_forbid_at_batch_and_item():
    with pytest.raises(ValidationError):
        BulkForwardRequest(
            account="test", target="me", messages=[{"message_link": LINK_A}], unexpected=True
        )
    with pytest.raises(ValidationError):
        _bulk([{"message_link": LINK_A, "unexpected": True}])


def test_bulk_item_field_bounds():
    with pytest.raises(ValidationError):
        _bulk([{"message_link": LINK_A, "idempotency_key": ""}])
    with pytest.raises(ValidationError):
        _bulk([{"message_link": LINK_A, "idempotency_key": "k" * 129}])
    with pytest.raises(ValidationError):
        _bulk([{"message_link": LINK_A, "topic": 0}])
    with pytest.raises(ValidationError):
        _bulk([{"chat": "@kanal", "message_id": 0}])
    with pytest.raises(ValidationError):
        _bulk([{"message_link": LINK_A}], topic=0)
    ok = _bulk([{"message_link": LINK_A, "idempotency_key": "k" * 128, "topic": 1}])
    assert len(ok.messages[0].idempotency_key) == 128


def test_bulk_drop_media_captions_requires_effective_hide_author():
    with pytest.raises(ValidationError) as excinfo:
        _bulk([{"message_link": LINK_A}], drop_media_captions=True)
    error = excinfo.value.errors()[0]
    assert error["type"] == "drop_media_captions_requires_hide_author"

    # Batch hide=true/drop=true; öğe hide'ı false'a çekip drop'u override etmezse etkin drop geçersiz.
    with pytest.raises(ValidationError) as excinfo:
        _bulk(
            [{"message_link": LINK_A, "hide_author": False}],
            hide_author=True,
            drop_media_captions=True,
        )
    assert excinfo.value.errors()[0]["type"] == "drop_media_captions_requires_hide_author"

    # Öğe kendi hide=true'ıyla drop=true verirse geçerli (batch hide=false olsa bile).
    body = _bulk(
        [{"message_link": LINK_A, "hide_author": True, "drop_media_captions": True}],
        hide_author=False,
        drop_media_captions=False,
    )
    assert body.messages[0].drop_media_captions is True

    # Öğe drop=true'yu false'a çekerse batch hide=true olsa bile geçerli.
    body = _bulk(
        [{"message_link": LINK_A, "hide_author": False, "drop_media_captions": False}],
        hide_author=True,
        drop_media_captions=True,
    )
    assert body.messages[0].drop_media_captions is False


def test_bulk_item_effective_options_inherit_and_override():
    item = BulkForwardItem(message_link=LINK_A)
    assert item.effective_options(hide_author=True, drop_media_captions=True, topic=7) == (
        True,
        True,
        7,
    )
    override = BulkForwardItem(
        message_link=LINK_A, hide_author=False, drop_media_captions=False, topic=3
    )
    assert override.effective_options(hide_author=True, drop_media_captions=True, topic=7) == (
        False,
        False,
        3,
    )
    partial = BulkForwardItem(message_link=LINK_A, topic=4)
    assert partial.effective_options(hide_author=False, drop_media_captions=False, topic=7) == (
        False,
        False,
        4,
    )


# ---------------------------------------------------------------------------
# Servis: job üretimi, override'lar, resolve_entity bir kez
# ---------------------------------------------------------------------------
def test_bulk_creates_forward_job_per_item_with_request_fields():
    repos, manager, worker = _env()
    body = _bulk(
        [
            {"message_link": LINK_A},
            {"chat": "@kanal", "message_id": 123, "idempotency_key": "batch-1"},
            {
                "message_link": LINK_B,
                "hide_author": True,
                "drop_media_captions": True,
                "topic": 5,
            },
            {"message_link": LINK_TOPIC},
        ],
        target="@mesela",
    )
    data, all_replayed = _run(forward_service.create_bulk_forward(repos, manager, worker, body))

    assert all_replayed is False
    assert data["count"] == 4 and len(data["jobs"]) == 4
    assert repos.jobs.created_count == 4
    assert len(worker.submitted) == 4
    assert manager.resolve_calls == [("test", "@mesela")]
    assert [job["id"] for job in data["jobs"]] == [job["id"] for job in worker.submitted]

    jobs = data["jobs"]
    assert all(job["kind"] == "forward" for job in jobs)
    assert all(job["account"] == "test" for job in jobs)
    assert all(job["status"] == "queued" for job in jobs)
    assert all(job["progress"] == default_progress() for job in jobs)
    assert "request_hash" not in jobs[0]

    assert jobs[0]["request"] == {
        "account": "test",
        "message_link": LINK_A,
        "chat": "-1003930719892",
        "message_id": 256,
        "source_topic": None,
        "target": "@mesela",
        "topic": None,
        "hide_author": False,
        "drop_media_captions": False,
    }
    assert jobs[1]["request"]["chat"] == "@kanal"
    assert jobs[1]["request"]["message_id"] == 123
    assert jobs[1]["request"]["message_link"] is None
    assert jobs[1]["idempotency_key"] == "batch-1"
    assert jobs[2]["request"]["topic"] == 5
    assert jobs[2]["request"]["hide_author"] is True
    assert jobs[2]["request"]["drop_media_captions"] is True
    assert jobs[3]["request"]["source_topic"] == 55
    assert jobs[3]["request"]["message_id"] == 301


def test_bulk_batch_overrides_and_item_override_precedence():
    repos, manager, worker = _env()
    body = _bulk(
        [
            {"message_link": LINK_A},
            {
                "message_link": LINK_B,
                "hide_author": False,
                "drop_media_captions": False,
                "topic": 5,
            },
            {"chat": "@kanal", "message_id": 7, "hide_author": False, "drop_media_captions": False},
        ],
        topic=10,
        hide_author=True,
        drop_media_captions=True,
    )
    data, _ = _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    requests = [job["request"] for job in data["jobs"]]

    assert (requests[0]["topic"], requests[0]["hide_author"], requests[0]["drop_media_captions"]) == (
        10,
        True,
        True,
    )
    assert (requests[1]["topic"], requests[1]["hide_author"], requests[1]["drop_media_captions"]) == (
        5,
        False,
        False,
    )
    # topic override yoksa batch topic korunur; hide/drop öğe override'ı geçerli.
    assert (requests[2]["topic"], requests[2]["hide_author"], requests[2]["drop_media_captions"]) == (
        10,
        False,
        False,
    )


def test_bulk_default_account_and_normalized_target():
    repos, manager, worker = _env(default_account="varsayilan", known=("varsayilan",))
    body = BulkForwardRequest(
        target="self",
        messages=[{"message_link": LINK_A}, {"chat": "me", "message_id": 3}],
    )
    data, _ = _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    assert data["count"] == 2
    assert all(job["account"] == "varsayilan" for job in data["jobs"])
    assert all(job["request"]["account"] == "varsayilan" for job in data["jobs"])
    assert all(job["request"]["target"] == "me" for job in data["jobs"])
    assert manager.resolve_calls == [("varsayilan", "me")]


def test_bulk_resolve_entity_called_once_for_fifty_items():
    repos, manager, worker = _env()
    body = _bulk([{"message_link": LINK_A}] * 50)
    data, all_replayed = _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    assert data["count"] == 50
    assert all_replayed is False
    assert manager.resolve_calls == [("test", "me")]
    assert repos.jobs.created_count == 50
    assert len(worker.submitted) == 50


# ---------------------------------------------------------------------------
# Doğrulama/atomiklik: hata varsa hiç job oluşmaz
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad_item,expected_code,expected_status",
    [
        ({"message_link": LINK_A, "chat": "@x", "message_id": 1}, "VALIDATION_ERROR", 422),
        ({"chat": "@x"}, "VALIDATION_ERROR", 422),
        ({"message_id": 5}, "VALIDATION_ERROR", 422),
        ({}, "VALIDATION_ERROR", 422),
        ({"message_link": "gecersiz-link"}, "LINK_INVALID", 400),
    ],
)
def test_bulk_source_validation_error_creates_no_jobs(bad_item, expected_code, expected_status):
    repos, manager, worker = _env()
    body = _bulk([{"message_link": LINK_A}, bad_item])
    with pytest.raises(ApiError) as excinfo:
        _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    err = excinfo.value
    assert err.code == expected_code
    assert err.status_code == expected_status
    assert repos.jobs.created_count == 0
    assert repos.jobs.rows == {}
    assert worker.submitted == []
    assert manager.resolve_calls == []


def test_bulk_unknown_account_creates_no_jobs():
    repos, manager, worker = _env()
    body = _bulk([{"message_link": LINK_A}], account="yok")
    with pytest.raises(ApiError) as excinfo:
        _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    assert excinfo.value.code == "ACCOUNT_UNKNOWN"
    assert excinfo.value.status_code == 404
    assert repos.jobs.created_count == 0
    assert worker.submitted == []
    assert manager.resolve_calls == []


def test_bulk_invalid_target_normalization_creates_no_jobs():
    repos, manager, worker = _env()
    body = _bulk([{"message_link": LINK_A}], target="gecersiz hedef!")
    with pytest.raises(ApiError) as excinfo:
        _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    assert excinfo.value.code == "TARGET_INVALID"
    assert excinfo.value.status_code == 400
    assert repos.jobs.created_count == 0
    assert worker.submitted == []
    assert manager.resolve_calls == []


def test_bulk_resolve_entity_failure_after_preflight_creates_no_jobs():
    resolve_error = ApiError("TARGET_INVALID", "hedef bulunamadı", 400)
    repos, manager, worker = _env(resolve_error=resolve_error)
    body = _bulk([{"message_link": LINK_A}, {"message_link": LINK_B}])
    with pytest.raises(ApiError) as excinfo:
        _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    assert excinfo.value is resolve_error
    assert manager.resolve_calls == [("test", "me")]
    assert repos.jobs.created_count == 0
    assert worker.submitted == []


# ---------------------------------------------------------------------------
# Idempotency: replay, kısmi replay, çakışma, tekil forward ile ortak kapsam
# ---------------------------------------------------------------------------
def test_bulk_all_items_replay_returns_all_replayed_true_without_new_jobs_or_resolve():
    repos, manager, worker = _env()
    body = _bulk(
        [
            {"message_link": LINK_A, "idempotency_key": "k1"},
            {"chat": "@kanal", "message_id": 9, "idempotency_key": "k2"},
        ]
    )
    first, first_all_replayed = _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    assert first_all_replayed is False
    first_ids = [job["id"] for job in first["jobs"]]
    assert repos.jobs.created_count == 2

    worker.submitted.clear()
    manager.resolve_calls.clear()
    second, second_all_replayed = _run(forward_service.create_bulk_forward(repos, manager, worker, body))

    assert second_all_replayed is True
    assert [job["id"] for job in second["jobs"]] == first_ids
    assert second == first
    assert repos.jobs.created_count == 2
    assert worker.submitted == []
    assert manager.resolve_calls == []


def test_bulk_partial_replay_creates_only_new_item_and_resolves_once():
    repos, manager, worker = _env()
    first_body = _bulk([{"message_link": LINK_A, "idempotency_key": "k1"}])
    first, _ = _run(forward_service.create_bulk_forward(repos, manager, worker, first_body))
    first_id = first["jobs"][0]["id"]

    worker.submitted.clear()
    manager.resolve_calls.clear()
    mixed_body = _bulk(
        [
            {"message_link": LINK_A, "idempotency_key": "k1"},
            {"message_link": LINK_B, "idempotency_key": "k2"},
        ]
    )
    mixed, all_replayed = _run(forward_service.create_bulk_forward(repos, manager, worker, mixed_body))
    assert all_replayed is False
    assert mixed["count"] == 2
    assert mixed["jobs"][0]["id"] == first_id
    assert mixed["jobs"][1]["id"] != first_id
    assert repos.jobs.created_count == 2
    assert [job["id"] for job in worker.submitted] == [mixed["jobs"][1]["id"]]
    assert manager.resolve_calls == [("test", "me")]


def test_bulk_conflict_in_later_item_preflight_creates_no_new_jobs():
    repos, manager, worker = _env()
    first_body = _bulk([{"message_link": LINK_A, "idempotency_key": "k1"}])
    _run(forward_service.create_bulk_forward(repos, manager, worker, first_body))
    assert repos.jobs.created_count == 1

    worker.submitted.clear()
    manager.resolve_calls.clear()
    conflict_body = _bulk(
        [
            {"message_link": LINK_B, "idempotency_key": "k-new"},
            {"message_link": LINK_B, "idempotency_key": "k1"},
        ]
    )
    with pytest.raises(ApiError) as excinfo:
        _run(forward_service.create_bulk_forward(repos, manager, worker, conflict_body))
    assert excinfo.value.code == "IDEMPOTENCY_CONFLICT"
    assert excinfo.value.status_code == 409
    assert repos.jobs.created_count == 1, "ilk öğe için bile job oluşmamalı (preflight)"
    assert worker.submitted == []
    assert manager.resolve_calls == []


def test_bulk_within_batch_same_key_different_request_conflicts_before_jobs():
    repos, manager, worker = _env()
    body = _bulk(
        [
            {"message_link": LINK_A, "idempotency_key": "dup"},
            {"message_link": LINK_B, "idempotency_key": "dup"},
        ]
    )
    with pytest.raises(ApiError) as excinfo:
        _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    assert excinfo.value.code == "IDEMPOTENCY_CONFLICT"
    assert excinfo.value.status_code == 409
    assert repos.jobs.created_count == 0
    assert worker.submitted == []
    assert manager.resolve_calls == []


def test_bulk_within_batch_same_key_same_request_reuses_first_job():
    repos, manager, worker = _env()
    body = _bulk(
        [
            {"message_link": LINK_A, "idempotency_key": "dup"},
            {"message_link": LINK_A, "idempotency_key": "dup"},
        ]
    )
    data, all_replayed = _run(forward_service.create_bulk_forward(repos, manager, worker, body))
    assert all_replayed is False
    assert data["count"] == 2
    assert data["jobs"][0]["id"] == data["jobs"][1]["id"]
    assert repos.jobs.created_count == 1
    assert len(worker.submitted) == 1
    assert manager.resolve_calls == [("test", "me")]


def test_bulk_replays_job_created_by_single_forward_with_same_key():
    repos, manager, worker = _env()
    single_body = ForwardRequest(
        account="test",
        message_link=LINK_A,
        target="me",
        idempotency_key="paylasim",
    )
    single_job, single_replayed = _run(
        forward_service.create_forward(repos, manager, worker, single_body)
    )
    assert single_replayed is False
    assert repos.jobs.created_count == 1

    worker.submitted.clear()
    manager.resolve_calls.clear()
    bulk_body = _bulk([{"message_link": LINK_A, "idempotency_key": "paylasim"}])
    data, all_replayed = _run(forward_service.create_bulk_forward(repos, manager, worker, bulk_body))
    assert all_replayed is True
    assert data["jobs"][0]["id"] == single_job["id"]
    assert repos.jobs.created_count == 1
    assert worker.submitted == []
    assert manager.resolve_calls == []


def _install_resolve_barrier(manager: FakeManager, parties: int = 2) -> None:
    """İki bulk isteğin preflight sonrası `resolve_entity`'de birlikte beklemesini sağlar."""
    arrived = 0
    gate = asyncio.Event()

    async def barrier_resolve(account: str, target: str) -> Any:
        nonlocal arrived
        manager.resolve_calls.append((account, target))
        arrived += 1
        if arrived >= parties:
            gate.set()
        await gate.wait()
        return SimpleNamespace(id=1)

    manager.resolve_entity = barrier_resolve  # type: ignore[method-assign]


def test_concurrent_bulk_same_key_different_request_conflict_has_no_side_effects():
    """İki eşzamanlı bulk aynı key + farklı istekle: biri 409, kaybeden hiç job üretmez."""

    async def scenario():
        repos, manager, worker = _env()
        _install_resolve_barrier(manager)
        body_a = _bulk(
            [
                {"message_link": LINK_A},
                {"message_link": LINK_B, "idempotency_key": "race-key"},
            ]
        )
        body_b = _bulk(
            [
                {"message_link": LINK_A},
                {"message_link": LINK_TOPIC, "idempotency_key": "race-key"},
            ]
        )
        results = await asyncio.gather(
            forward_service.create_bulk_forward(repos, manager, worker, body_a),
            forward_service.create_bulk_forward(repos, manager, worker, body_b),
            return_exceptions=True,
        )
        return repos, manager, worker, results

    repos, manager, worker, results = _run(scenario())
    successes = [result for result in results if not isinstance(result, Exception)]
    failures = [result for result in results if isinstance(result, Exception)]
    assert len(successes) == 1 and len(failures) == 1
    error = failures[0]
    assert isinstance(error, ApiError)
    assert error.code == "IDEMPOTENCY_CONFLICT"
    assert error.status_code == 409

    data, all_replayed = successes[0]
    assert all_replayed is False
    assert data["count"] == 2
    # Kaybeden isteğin ilk (anahtarsız) öğesi dahil hiçbir yan etkisi kalmaz.
    assert repos.jobs.created_count == 2
    assert len(repos.jobs.rows) == 2
    assert len(worker.submitted) == 2
    assert [job["id"] for job in worker.submitted] == [job["id"] for job in data["jobs"]]
    assert len(manager.resolve_calls) == 2


def test_concurrent_bulk_same_key_same_request_replays_without_duplicate_jobs():
    async def scenario():
        repos, manager, worker = _env()
        _install_resolve_barrier(manager)
        body = _bulk(
            [
                {"message_link": LINK_A, "idempotency_key": "race-same-1"},
                {"message_link": LINK_B, "idempotency_key": "race-same-2"},
            ]
        )
        results = await asyncio.gather(
            forward_service.create_bulk_forward(repos, manager, worker, body),
            forward_service.create_bulk_forward(repos, manager, worker, body),
            return_exceptions=True,
        )
        return repos, worker, results

    repos, worker, results = _run(scenario())
    assert all(not isinstance(result, Exception) for result in results)
    first_data, first_replayed = results[0]
    second_data, second_replayed = results[1]
    assert sorted([first_replayed, second_replayed]) == [False, True]
    first_ids = [job["id"] for job in first_data["jobs"]]
    second_ids = [job["id"] for job in second_data["jobs"]]
    assert first_ids == second_ids
    assert repos.jobs.created_count == 2
    assert len(repos.jobs.rows) == 2
    assert len(worker.submitted) == 2
    assert [job["id"] for job in worker.submitted] == first_ids


def test_concurrent_bulk_real_sqlite_conflict_commits_only_winner_jobs(tmp_path):
    """Gerçek SQLite lock/transaction: eşzamanlı çakışmada kaybedenin hiç satırı kalmaz."""

    async def scenario():
        database = Database(tmp_path / "bulk-race.sqlite3")
        database.init()
        repos = Repositories(database)
        manager = FakeManager()
        _install_resolve_barrier(manager)
        worker = FakeWorker()
        body_a = _bulk(
            [
                {"message_link": LINK_A},
                {"message_link": LINK_B, "idempotency_key": "real-race-key"},
            ]
        )
        body_b = _bulk(
            [
                {"message_link": LINK_A},
                {"message_link": LINK_TOPIC, "idempotency_key": "real-race-key"},
            ]
        )
        try:
            results = await asyncio.gather(
                forward_service.create_bulk_forward(repos, manager, worker, body_a),
                forward_service.create_bulk_forward(repos, manager, worker, body_b),
                return_exceptions=True,
            )
            rows, total = repos.jobs.list_jobs(limit=100)
        finally:
            database.close()
        return results, rows, total, worker

    results, rows, total, worker = _run(scenario())
    successes = [result for result in results if not isinstance(result, Exception)]
    failures = [result for result in results if isinstance(result, Exception)]
    assert len(successes) == 1 and len(failures) == 1
    assert isinstance(failures[0], ApiError)
    assert failures[0].code == "IDEMPOTENCY_CONFLICT"
    assert failures[0].status_code == 409
    data, all_replayed = successes[0]
    assert all_replayed is False
    assert data["count"] == 2
    assert total == 2
    assert len(rows) == 2
    assert len(worker.submitted) == 2
    assert sorted(job["id"] for job in rows) == sorted(job["id"] for job in worker.submitted)
    assert sorted(job["id"] for job in data["jobs"]) == sorted(job["id"] for job in worker.submitted)


# ---------------------------------------------------------------------------
# Mevcut tekil forward davranışı korunur
# ---------------------------------------------------------------------------
def test_single_forward_unchanged_create_resolve_replay_and_validation():
    repos, manager, worker = _env()
    body = ForwardRequest(
        account="test",
        chat="@kanal",
        message_id=123,
        target="me",
        topic=5,
        hide_author=True,
        drop_media_captions=True,
        idempotency_key="tekil",
    )
    job, replayed = _run(forward_service.create_forward(repos, manager, worker, body))
    assert replayed is False
    assert job["kind"] == "forward"
    assert job["idempotency_key"] == "tekil"
    assert job["request"] == {
        "account": "test",
        "message_link": None,
        "chat": "@kanal",
        "message_id": 123,
        "source_topic": None,
        "target": "me",
        "topic": 5,
        "hide_author": True,
        "drop_media_captions": True,
    }
    assert manager.resolve_calls == [("test", "me")]

    worker.submitted.clear()
    manager.resolve_calls.clear()
    replay_job, replayed = _run(forward_service.create_forward(repos, manager, worker, body))
    assert replayed is True
    assert replay_job["id"] == job["id"]
    assert repos.jobs.created_count == 1
    assert worker.submitted == []
    assert manager.resolve_calls == []

    with pytest.raises(ValidationError):
        ForwardRequest(
            account="test",
            message_link=LINK_A,
            target="me",
            drop_media_captions=True,
        )


# ---------------------------------------------------------------------------
# Route: kayıt ve 202/200 + header sözleşmesi
# ---------------------------------------------------------------------------
def _registered_routes(router):
    routes = []
    for route in router.routes:
        candidates = route.effective_candidates() if hasattr(route, "effective_candidates") else [route]
        for candidate in candidates:
            path = getattr(candidate, "path", None)
            if path:
                routes.append((path, tuple(sorted(getattr(candidate, "methods", set()) or set()))))
    return routes


def test_bulk_route_registered_alongside_single_forward():
    router = build_router()
    paths = set(_registered_routes(router))
    assert ("/v1/forward/bulk", ("POST",)) in paths
    assert ("/v1/forward", ("POST",)) in paths


def test_bulk_route_returns_202_then_200_with_replay_header():
    repos, manager, worker = _env()
    body = _bulk(
        [
            {"message_link": LINK_A, "idempotency_key": "route-k1"},
            {"message_link": LINK_B, "idempotency_key": "route-k2"},
        ]
    )
    request = _request(repos, manager, worker)

    first = _run(create_bulk_forward_route(body, request))
    assert first.status_code == 202
    assert "x-idempotent-replay" not in first.headers
    first_payload = json.loads(first.body)
    assert first_payload["ok"] is True
    assert first_payload["request_id"] == "req_bulk_test"
    assert first_payload["data"]["count"] == 2
    assert len(first_payload["data"]["jobs"]) == 2
    first_ids = [job["id"] for job in first_payload["data"]["jobs"]]
    assert all(job["kind"] == "forward" for job in first_payload["data"]["jobs"])

    second = _run(create_bulk_forward_route(body, request))
    assert second.status_code == 200
    assert second.headers["x-idempotent-replay"] == "true"
    second_payload = json.loads(second.body)
    assert second_payload["ok"] is True
    assert second_payload["data"]["count"] == 2
    assert [job["id"] for job in second_payload["data"]["jobs"]] == first_ids
    assert repos.jobs.created_count == 2


def test_bulk_route_mixed_replay_returns_202_without_all_replay_header():
    repos, manager, worker = _env()
    first_body = _bulk([{"message_link": LINK_A, "idempotency_key": "route-mixed"}])
    request = _request(repos, manager, worker)
    first = _run(create_bulk_forward_route(first_body, request))
    assert first.status_code == 202

    mixed_body = _bulk(
        [
            {"message_link": LINK_A, "idempotency_key": "route-mixed"},
            {"message_link": LINK_B},
        ]
    )
    mixed = _run(create_bulk_forward_route(mixed_body, request))
    assert mixed.status_code == 202
    assert "x-idempotent-replay" not in mixed.headers
    payload = json.loads(mixed.body)
    assert payload["data"]["count"] == 2
    assert repos.jobs.created_count == 2
