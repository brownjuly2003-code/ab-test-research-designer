import os
import sys
import uuid
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.backend.app.config import get_settings
from app.backend.app.frontend_routes import register_frontend_routes
from app.backend.app.main import create_app


@pytest.fixture
def static_client(tmp_path: Path) -> TestClient:
    (tmp_path / "assets").mkdir()
    (tmp_path / "locales").mkdir()
    (tmp_path / "index.html").write_text("<html>app</html>", encoding="utf-8")
    (tmp_path / "assets/index-Ab8_cd-E.js").write_bytes(b"console.log('hello');\n" * 4000)
    (tmp_path / "assets/index-X2B4MIz0.css").write_bytes(b".group { display: flex; }\n" * 100)
    (tmp_path / "assets/plain.js").write_bytes(b"let x=0;")
    (tmp_path / "locales/ru.json").write_text('{"title":"' + "Пример " * 500 + '"}', encoding="utf-8")
    app = FastAPI()
    register_frontend_routes(app, replace(get_settings(), serve_frontend_dist=True, frontend_dist_path=str(tmp_path)))
    return TestClient(app)


@pytest.mark.parametrize("path", ["assets/index-Ab8_cd-E.js", "assets/index-X2B4MIz0.css", "locales/ru.json"])
def test_compressed_frontend_files_support_revalidation(static_client: TestClient, tmp_path: Path, path: str) -> None:
    data = (tmp_path / path).read_bytes()
    url = f"/{path}"
    headers = {"Accept-Encoding": "br, GZip;q=0.9"}
    response = static_client.get(url, headers=headers)
    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    assert "Accept-Encoding" in response.headers["vary"]
    assert int(response.headers["content-length"]) < len(data)
    assert response.content == data
    cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
    assert response.headers["cache-control"] == cache
    head = static_client.head(url, headers=headers)
    assert head.status_code == 200 and not head.content
    for header in ("content-encoding", "content-type", "content-length", "etag"):
        assert head.headers[header] == response.headers[header]
    unchanged = static_client.get(url, headers={**headers, "If-None-Match": response.headers["etag"]})
    assert unchanged.status_code == 304 and not unchanged.content
    for header in ("cache-control", "etag", "vary"):
        assert unchanged.headers[header] == response.headers[header]


def test_frontend_identity_and_ranges_keep_the_original_bytes(static_client: TestClient, tmp_path: Path) -> None:
    path = "assets/index-Ab8_cd-E.js"
    data = (tmp_path / path).read_bytes()
    for encoding in ("identity", "gzip;q=0, *;q=1", "gzip;q=0.2, identity;q=1", "br", "not-gzip"):
        original = static_client.get("/" + path, headers={"Accept-Encoding": encoding})
        assert original.content == data
        assert "content-encoding" not in original.headers
        assert "Accept-Encoding" in original.headers["vary"]
    partial = static_client.get("/" + path, headers={"Accept-Encoding": "gzip", "Range": "bytes=5-16"})
    assert partial.status_code == 206 and partial.content == data[5:17]
    assert partial.headers["content-range"] == f"bytes 5-16/{len(data)}"
    assert "content-encoding" not in partial.headers
    small = static_client.get("/assets/plain.js", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in small.headers
    assert "immutable" not in small.headers.get("cache-control", "")
    cached = static_client.get("/assets/plain.js", headers={"Accept-Encoding": "gzip", "If-None-Match": small.headers["etag"]})
    assert cached.status_code == 304
    assert cached.headers["etag"] == small.headers["etag"]


def test_unversioned_shell_is_revalidated_after_deployment(static_client: TestClient) -> None:
    for url in ("/", "/index.html", "/runs/123"):
        response = static_client.get(url, headers={"Accept-Encoding": "gzip"})
        assert response.text == "<html>app</html>"
        assert response.headers.get("cache-control") == "no-cache"
    for url in ("/api/absent", "/assets/absent-12345678.js"):
        response = static_client.get(url, headers={"Accept-Encoding": "gzip"})
        assert response.status_code == 404
        assert "content-encoding" not in response.headers
        assert "immutable" not in response.headers.get("cache-control", "")


def test_help_pages_and_spa_shell_use_the_same_compression_contract(static_client: TestClient, tmp_path: Path) -> None:
    shell = b"<html>app</html>" * 100
    help_page = "<html>Справка</html>".encode() * 100
    (tmp_path / "index.html").write_bytes(shell)
    (tmp_path / "help.ru.html").write_bytes(help_page)
    for path, expected in (("/", shell), ("/runs/1", shell), ("/help.ru.html", help_page)):
        response = static_client.get(path, headers={"Accept-Encoding": "gzip"})
        assert response.headers.get("content-encoding") == "gzip"
        assert response.headers["cache-control"] == "no-cache"
        assert response.headers["content-type"].startswith("text/html")
        assert response.content == expected
        cached = static_client.get(path, headers={"Accept-Encoding": "gzip", "If-None-Match": response.headers["etag"]})
        assert cached.status_code == 304


def test_rebuilt_locale_and_missing_files_do_not_return_stale_content(static_client: TestClient, tmp_path: Path) -> None:
    headers = {"Accept-Encoding": "gzip"}
    first = static_client.get("/locales/ru.json", headers=headers)
    new = '{"title":"' + "Новый вариант " * 500 + '"}'
    (tmp_path / "locales/ru.json").write_text(new, encoding="utf-8")
    current = static_client.get("/locales/ru.json", headers={**headers, "If-None-Match": first.headers["etag"]})
    assert current.status_code == 200 and current.text == new
    assert current.headers.get("content-encoding") == "gzip"
    assert current.headers["etag"] != first.headers["etag"]
    assert static_client.get("/locales/missing.json").status_code == 404
    assert static_client.get("/assets/missing.js").status_code == 404
    assert static_client.get("/locales/..%2Findex.html").status_code == 404
    assert static_client.get("/runs/123").text == "<html>app</html>"


def test_head_matches_get_for_the_shell_help_and_public_files(static_client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_bytes(b"<main>app</main>" * 100)
    (tmp_path / "help.ru.html").write_bytes("<h1>Справка</h1>".encode() * 100)
    (tmp_path / "robots.txt").write_bytes(b"User-agent: *\nDisallow: /api/\n")
    headers = {"Accept-Encoding": "gzip"}
    for url in ("/", "/index.html", "/runs/42", "/help.ru.html", "/robots.txt"):
        get = static_client.get(url, headers=headers)
        head = static_client.head(url, headers=headers)
        assert head.status_code == get.status_code == 200, url
        assert get.content and not head.content
        for name in ("etag", "cache-control", "content-type", "content-length", "content-encoding", "vary"):
            assert head.headers.get(name) == get.headers.get(name), (url, name)
        cached = static_client.head(url, headers={**headers, "If-None-Match": get.headers["etag"]})
        assert cached.status_code == 304 and not cached.content


@pytest.mark.parametrize("path", ["/api", "/api/absent", "/health", "/readyz", "/slack/events", "/locales/missing.json"])
def test_frontend_fallback_never_claims_service_paths(static_client: TestClient, path: str) -> None:
    for method in ("GET", "HEAD"):
        response = static_client.request(method, path)
        assert response.status_code == 404
        assert "text/html" not in response.headers.get("content-type", "")


@pytest.mark.parametrize("encoding", ["identity", "gzip"])
def test_updated_locale_with_preserved_metadata_revalidates(
    static_client: TestClient, tmp_path: Path, encoding: str
) -> None:
    locale = tmp_path / "locales/ru.json"
    url = "/locales/ru.json"
    headers = {"Accept-Encoding": encoding}
    original = b'{"title":"' + b"a" * 2000 + b'"}'
    updated = original.replace(b"a" * 2000, b"b" * 2000)
    locale.write_bytes(original)
    first = static_client.get(url, headers=headers)
    assert first.status_code == 200 and first.content == original

    original_stat = locale.stat()
    locale.write_bytes(updated)
    os.utime(locale, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    updated_stat = locale.stat()
    assert (updated_stat.st_size, updated_stat.st_mtime_ns) == (original_stat.st_size, original_stat.st_mtime_ns)

    cached = static_client.get(url, headers={**headers, "If-None-Match": first.headers["etag"]})
    current = static_client.get(url, headers=headers)
    assert cached.status_code == current.status_code == 200
    assert cached.content == current.content == updated
    expected_encoding = "gzip" if encoding == "gzip" else None
    assert cached.headers.get("content-encoding") == current.headers.get("content-encoding") == expected_encoding
    assert cached.headers["etag"] == current.headers["etag"] != first.headers["etag"]
    unchanged = static_client.get(url, headers={**headers, "If-None-Match": current.headers["etag"]})
    assert unchanged.status_code == 304 and not unchanged.content
    assert unchanged.headers["etag"] == current.headers["etag"]


def test_immutable_only_applies_to_hashed_vite_assets(static_client: TestClient, tmp_path: Path) -> None:
    for path in ("app-settings.js", "locales/app-settings.js"):
        (tmp_path / path).write_bytes(b"const settings = {};")
        response = static_client.get("/" + path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"


def test_backend_serves_frontend_dist_when_present(monkeypatch: pytest.MonkeyPatch) -> None:
    temp_root = Path(__file__).resolve().parent / ".tmp"
    temp_root.mkdir(exist_ok=True)
    dist_dir = temp_root / f"frontend-dist-{uuid.uuid4()}"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><html><body>frontend shell</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('frontend asset');", encoding="utf-8")

    monkeypatch.setenv("AB_FRONTEND_DIST_PATH", str(dist_dir))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "true")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        index_response = client.get("/")
        assert index_response.status_code == 200
        assert "frontend shell" in index_response.text

        nested_route_response = client.get("/projects/local-smoke")
        assert nested_route_response.status_code == 200
        assert "frontend shell" in nested_route_response.text

        asset_response = client.get("/assets/app.js")
        assert asset_response.status_code == 200
        assert "frontend asset" in asset_response.text

        health_response = client.get("/health")
        assert health_response.status_code == 200
        assert health_response.json()["status"] == "ok"

    get_settings.cache_clear()


def test_backend_rejects_frontend_path_traversal(monkeypatch: pytest.MonkeyPatch) -> None:
    temp_root = Path(__file__).resolve().parent / ".tmp"
    temp_root.mkdir(exist_ok=True)
    dist_dir = temp_root / f"frontend-dist-{uuid.uuid4()}"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><html><body>frontend shell</body></html>", encoding="utf-8")
    outside_file = temp_root / f"secret-{uuid.uuid4()}.txt"
    outside_file.write_text("top secret", encoding="utf-8")

    monkeypatch.setenv("AB_FRONTEND_DIST_PATH", str(dist_dir))
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "true")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        for traversal_path in (
            f"/%2e%2e/{outside_file.name}",
            f"/assets/..%2F..%2F{outside_file.name}",
        ):
            response = client.get(traversal_path)
            assert response.status_code == 404
            assert "top secret" not in response.text

    get_settings.cache_clear()


def test_backend_skips_frontend_serving_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AB_SERVE_FRONTEND_DIST", "false")
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        response = client.get("/")
        assert response.status_code == 404

    get_settings.cache_clear()
