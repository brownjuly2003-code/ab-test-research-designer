import gzip
import os
import re
from collections import OrderedDict
from hashlib import file_digest, sha256
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.staticfiles import NotModifiedResponse
from starlette.types import Scope

if TYPE_CHECKING:
    from app.backend.app.config import Settings


_MAX_GZIP_SIZE = 1024 * 1024
_compressed_files: OrderedDict[tuple[Path, str], bytes] = OrderedDict()
_compression_cache_lock = Lock()


def _accepts_gzip(headers: Headers) -> bool:
    weights: dict[str, float] = {}
    for item in ",".join(headers.getlist("accept-encoding")).lower().split(","):
        coding, _, params = item.strip().partition(";")
        coding = coding.strip()
        if coding not in {"gzip", "identity", "*"}:
            continue
        if not params:
            weights[coding] = 1.0
            continue
        quality = re.fullmatch(r"q\s*=\s*(0(?:\.\d{0,3})?|1(?:\.0{0,3})?)", params.strip())
        weights[coding] = float(quality[1]) if quality else 0.0
    gzip_weight = weights.get("gzip", weights.get("*", 0.0))
    return gzip_weight > 0 and gzip_weight >= weights.get("identity", 0.0)


def _unversioned_content(path: Path, *, buffer: bool) -> tuple[str, bytes | None]:
    # Copying a deployment can preserve both size and mtime. Verify the actual bytes.
    with path.open("rb") as source:
        if buffer:
            content = source.read(_MAX_GZIP_SIZE + 1)
            if len(content) <= _MAX_GZIP_SIZE:
                return f'"{sha256(content).hexdigest()}"', content
            source.seek(0)
        return f'"{file_digest(source, "sha256").hexdigest()}"', None


def _compressed_file(path: Path, etag: str, content: bytes | None) -> bytes:
    key = (path, etag)
    with _compression_cache_lock:
        cached = _compressed_files.get(key)
        if cached is not None:
            _compressed_files.move_to_end(key)
            return cached
    compressed = gzip.compress(path.read_bytes() if content is None else content, compresslevel=6, mtime=0)
    with _compression_cache_lock:
        _compressed_files[key] = compressed
        _compressed_files.move_to_end(key)
        if len(_compressed_files) > 64:
            _compressed_files.popitem(last=False)
    return compressed


class _FrontendFiles(StaticFiles):
    def __init__(self, directory: Path, *, vite_assets: bool = False) -> None:
        super().__init__(directory=directory)
        self.vite_assets = vite_assets

    def file_response(
        self, full_path: str | os.PathLike[str], stat_result: os.stat_result, scope: Scope, status_code: int = 200
    ) -> FileResponse:
        # Evaluate preconditions after setting the validator for the served file.
        return FileResponse(full_path, status_code=status_code, stat_result=stat_result)

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if not isinstance(response, FileResponse):
            return response

        request = Headers(scope=scope)
        file_path = Path(response.path)
        immutable = self.vite_assets and re.fullmatch(r".+-[a-zA-Z0-9_-]{8}\.(?:js|css)", Path(path).name) is not None
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if immutable else "no-cache"
        compressible = path.endswith((".js", ".css", ".json", ".html"))
        if compressible:
            response.headers.add_vary_header("Accept-Encoding")

        size = int(response.headers["content-length"])
        range_requested = "range" in request
        content = None
        if not immutable:
            etag, content = await run_in_threadpool(
                _unversioned_content, file_path, buffer=compressible and not range_requested and size <= _MAX_GZIP_SIZE
            )
            response.headers["ETag"] = etag
            if content is not None:
                size = len(content)
                response.headers["Content-Length"] = str(size)

        not_modified = self.is_not_modified(response.headers, request)
        gzip_accepted = compressible and not range_requested and _accepts_gzip(request)
        use_gzip = gzip_accepted and 1024 <= size <= _MAX_GZIP_SIZE and (immutable or content is not None)
        if use_gzip:
            response.headers["ETag"] = "W/" + response.headers["etag"]
        if not_modified:
            return NotModifiedResponse(response.headers)
        if use_gzip:
            content = await run_in_threadpool(_compressed_file, file_path, response.headers["etag"], content)
            del response.headers["accept-ranges"]
            response.headers["Content-Encoding"] = "gzip"
            response.headers["Content-Length"] = str(len(content))
        if content is None:
            return response
        return Response(b"" if scope["method"] == "HEAD" else content, headers=response.headers)


def register_frontend_routes(app: FastAPI, settings: "Settings") -> None:
    frontend_dist_path = Path(settings.frontend_dist_path)
    frontend_index_path = frontend_dist_path / "index.html"
    if not (settings.serve_frontend_dist and frontend_index_path.exists()):
        return
    frontend_dist_root = frontend_dist_path.resolve()
    public = _FrontendFiles(directory=frontend_dist_root)
    for folder in ("assets", "locales"):
        directory = frontend_dist_path / folder
        if directory.is_dir() and directory.resolve().is_relative_to(frontend_dist_root):
            app.mount(f"/{folder}", _FrontendFiles(directory=directory, vite_assets=folder == "assets"), name=f"frontend-{folder}")

    def public_path(full_path: str) -> str:
        if full_path.partition("/")[0] in {"api", "assets", "locales", "slack", "readyz"} or full_path.startswith(
            ("health", "docs", "openapi.json", "redoc")
        ):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (frontend_dist_path / full_path).resolve()
        if not candidate.is_relative_to(frontend_dist_root):
            raise HTTPException(status_code=404, detail="Not found")
        return full_path if candidate.is_file() else "index.html"

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    async def serve_frontend_index(request: Request) -> Response:
        return await public.get_response("index.html", request.scope)

    @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def serve_frontend_app(full_path: str, request: Request) -> Response:
        path = await run_in_threadpool(public_path, full_path)
        return await public.get_response(path, request.scope)
