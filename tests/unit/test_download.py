import httpx
import pytest
import respx

from aeroscope.download import download, sha256_file
from aeroscope.errors import AuthError, TransientProviderError
from aeroscope.retry import RetryPolicy

URL = "https://example.test/file.zip"


def policy(sleeps):
    return RetryPolicy(sleep=sleeps.append, rand=lambda: 0.0)


@respx.mock
def test_download_records_provenance_and_uses_cache(tmp_path):
    route = respx.get(URL).mock(return_value=httpx.Response(200, content=b"PK-data",
                                                            headers={"Last-Modified": "Mon, 26 Oct 2026 20:49:33 GMT"}))
    dest = tmp_path / "f.zip"
    info = download(URL, dest, policy=policy([]))
    assert dest.read_bytes() == b"PK-data" and info.sha256 == sha256_file(dest) and info.bytes == 7
    assert info.last_modified == "2026-10-26T20:49:33+00:00" and info.attempts == 1
    again = download(URL, dest, policy=policy([]))
    assert route.call_count == 1 and again.attempts == 0 and again.sha256 == info.sha256  # served from cache
    download(URL, dest, refresh=True, policy=policy([]))
    assert route.call_count == 2


@respx.mock
def test_transient_errors_are_retried_and_no_partial_file_left(tmp_path):
    sleeps = []
    respx.get(URL).mock(side_effect=[httpx.Response(503), httpx.ReadTimeout("slow"), httpx.Response(200, content=b"ok")])
    info = download(URL, tmp_path / "f.zip", policy=policy(sleeps))
    assert info.attempts == 3 and len(sleeps) == 2
    assert not list(tmp_path.glob("*.part"))


@respx.mock
def test_forbidden_is_not_retried(tmp_path):
    route = respx.get(URL).mock(return_value=httpx.Response(403))
    with pytest.raises(AuthError, match="browser"):
        download(URL, tmp_path / "f.zip", policy=policy([]))
    assert route.call_count == 1 and not (tmp_path / "f.zip").exists()


@respx.mock
def test_persistent_outage_gives_up(tmp_path):
    respx.get(URL).mock(return_value=httpx.Response(502))
    with pytest.raises(TransientProviderError):
        download(URL, tmp_path / "f.zip", policy=RetryPolicy(max_attempts=3, sleep=lambda s: None, rand=lambda: 0.0))
