"""CLI: job olayları (SSE) komutu."""

from __future__ import annotations

import argparse
import json
from typing import Mapping, Optional

from ...http import TGAPIClient
from ...settings import EXIT_API_ERROR, EXIT_OK
from ..output import _note


def cmd_events(args: argparse.Namespace, client: TGAPIClient) -> int:
    """`events` — job olaylarını SSE akışı olarak yazar (GET /v1/jobs/{id}/events)."""
    end_status: Optional[str] = None
    saw_end = False
    current_event: Optional[str] = None
    try:
        for line in client.job_events(
            args.job_id, timeout_seconds=args.timeout_seconds
        ):
            print(line, flush=True)
            if line.startswith("event:"):
                current_event = line[len("event:"):].strip()
            elif line.startswith("data:"):
                payload = line[len("data:"):].strip()
                if current_event == "end":
                    saw_end = True
                    try:
                        parsed = json.loads(payload)
                        if isinstance(parsed, Mapping):
                            end_status = parsed.get("status")
                    except ValueError:
                        end_status = None
    except BrokenPipeError:  # pragma: no cover
        return EXIT_OK
    if not args.json:
        if saw_end and end_status == "done":
            _note("SSE akışı bitti: job done (çıkış 0).")
        elif saw_end:
            _note(f"SSE akışı bitti: job {end_status or 'bilinmiyor'} (çıkış 1).")
        else:
            _note("SSE akışı end olayı olmadan kapandı (çıkış 1).")
    return EXIT_OK if (saw_end and end_status == "done") else EXIT_API_ERROR
