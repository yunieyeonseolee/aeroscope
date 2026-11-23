"""Resumable-safe file downloads with retries and provenance (SHA-256, size, Last-Modified)."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

from aeroscope.errors import AuthError, ProviderError, RateLimitError, TransientProviderError
from aeroscope.retry import RETRY_STATUSES, RetryPolicy, call_with_retry

USER_AGENT = "aeroscope-data-pipeline/0.1"


@dataclass
class FileInfo:
    url: str
    path: str
    sha256: str
    bytes: int
    last_modified: str | None  # ISO-8601 UTC from the server, if sent
    downloaded_at: str
    attempts: int = 1

    @property
    def sidecar(self) -> Path:
        return Path(self.path + ".json")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _raise_for_status(resp: httpx.Response, url: str) -> None:
    s = resp.status_code
    if 200 <= s < 300:
        return
    if s == 429:
        ra = resp.headers.get("Retry-After")
        raise RateLimitError(f"rate limited by {url}", retry_after=float(ra) if ra and ra.isdigit() else None)
    if s in RETRY_STATUSES:
        raise TransientProviderError(f"server error {s} for {url}", status_code=s)
    if s in (401, 403):
        raise AuthError(f"{url} refused the request ({s}). Download it in a browser instead; see README.", status_code=s)
    raise ProviderError(f"HTTP {s} for {url}", status_code=s)


def _once(client: httpx.Client, url: str, dest: Path) -> str | None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with client.stream("GET", url, headers={"User-Agent": USER_AGENT}) as resp:
            _raise_for_status(resp, url)
            with tmp.open("wb") as f:
                for chunk in resp.iter_bytes(1 << 20):
                    f.write(chunk)
            lm = resp.headers.get("Last-Modified")
    except httpx.TimeoutException as exc:
        raise TransientProviderError(f"timeout downloading {url}: {exc}") from exc
    except httpx.TransportError as exc:
        raise TransientProviderError(f"cannot reach {url}: {exc}", kind="UNREACHABLE") from exc
    os.replace(tmp, dest)  # only a complete file ever appears under the final name
    if lm:
        try:
            return parsedate_to_datetime(lm).astimezone(UTC).isoformat()
        except (TypeError, ValueError):
            return None
    return None


def download(url: str, dest: str | Path, *, refresh: bool = False, client: httpx.Client | None = None,
             policy: RetryPolicy | None = None, on_retry=None) -> FileInfo:
    """Download ``url`` to ``dest`` unless a cached copy with a sidecar exists (or ``refresh``)."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    sidecar = Path(str(dest) + ".json")
    if dest.exists() and sidecar.exists() and not refresh:
        info = FileInfo(**json.loads(sidecar.read_text()))
        info.attempts = 0  # served from cache
        return info
    client = client or httpx.Client(timeout=httpx.Timeout(30.0, read=300.0), follow_redirects=True)
    lm, attempts = call_with_retry(lambda: _once(client, url, dest), policy or RetryPolicy(base_delay=2.0, max_delay=30.0), on_retry)
    info = FileInfo(url=url, path=str(dest), sha256=sha256_file(dest), bytes=dest.stat().st_size,
                    last_modified=lm, downloaded_at=datetime.now(UTC).isoformat(), attempts=attempts)
    sidecar.write_text(json.dumps(asdict(info), indent=1))
    return info


def register_local(path: str | Path, url: str) -> FileInfo:
    """Provenance for a file the user downloaded manually in a browser (e.g. FAA registry)."""
    p = Path(path)
    if not p.exists():
        raise ProviderError(f"{p} not found")
    info = FileInfo(url=url, path=str(p), sha256=sha256_file(p), bytes=p.stat().st_size, last_modified=None,
                    downloaded_at=datetime.fromtimestamp(p.stat().st_mtime, UTC).isoformat(), attempts=0)
    Path(str(p) + ".json").write_text(json.dumps(asdict(info), indent=1))
    return info
