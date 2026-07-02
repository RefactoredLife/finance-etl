from __future__ import annotations
import asyncio
import inspect
import os, uuid, json, shutil, threading, time
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Dict, Any
from urllib.parse import quote, unquote, urljoin, urlparse
from xml.etree import ElementTree as ET

if __package__ in (None, ""):
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

from pydantic import BaseModel, Field
import requests
from app.processors.Statement import Statement
import logging
import keyring
from app.common.observability import (
    configure_logging,
    import_context,
    observe_import_created,
    observe_import_finished,
    set_span_attributes,
    start_span,
)

logger = logging.getLogger(__name__)
configure_logging()


def _secret_or_env(key: str, default: Optional[str] = None) -> Optional[str]:
    value = keyring.get_password("etl", key)
    if value not in (None, ""):
        return value
    return os.environ.get(key, default)


# ---------------- Config ----------------
UPLOAD_DIR = os.environ.get("IMPORT_UPLOAD_DIR", "/tmp/imports")
os.makedirs(UPLOAD_DIR, exist_ok=True)

REDIS_URL = os.environ.get("REDIS_URL")         # e.g. redis://localhost:6379/0
USE_RQ     = os.environ.get("USE_RQ", "0") == "1"

# ---------------- Auth (placeholder) ----------------
class User(BaseModel):
    id: str

class RouteError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message

def get_current_user(x_user_id: Optional[str] = None) -> User:
    if not x_user_id:
        raise RouteError(401, "Missing X-User-Id")
    return User(id=x_user_id)

def _require_user(user: User | str | None) -> User:
    if isinstance(user, User):
        return user
    return get_current_user(user)

def _close_upload(pdf: Any) -> None:
    close = getattr(pdf, "close", None)
    if callable(close):
        result = close()
        if inspect.isawaitable(result):
            asyncio.run(result)

def _copy_pdf(pdf: Any, dest: str) -> None:
    if isinstance(pdf, (str, os.PathLike)):
        with open(pdf, "rb") as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
        return

    if isinstance(pdf, dict) and pdf.get("type") == "webdav":
        auth = (pdf["username"], pdf["password"])
        try:
            with requests.get(pdf["url"], auth=auth, stream=True, timeout=60) as response:
                response.raise_for_status()
                with open(dest, "wb") as out:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            out.write(chunk)
        except requests.RequestException as exc:
            raise RouteError(502, f"Failed to download WebDAV file {pdf['url']}: {exc}") from exc
        return

    source = getattr(pdf, "file", pdf)
    with open(dest, "wb") as out:
        shutil.copyfileobj(source, out)

def _get_pdf_name(pdf: Any, idx: int) -> str:
    if isinstance(pdf, (str, os.PathLike)):
        return Path(pdf).name
    if isinstance(pdf, dict) and pdf.get("type") == "webdav":
        return pdf.get("name") or f"webdav_{idx}.pdf"
    return getattr(pdf, "filename", None) or f"upload_{idx}.pdf"


def _source_type_for_request(
    pdfs: Optional[List[Any]],
    *,
    folder: Optional[Dict[str, Any]] = None,
    webdav: Optional[Dict[str, Any]] = None,
) -> str:
    if folder:
        return "folder"
    if webdav:
        return "webdav"
    if pdfs:
        return "upload"
    return "unknown"


def _source_summary(sources: List[Any]) -> str:
    names = [_get_pdf_name(source, idx) for idx, source in enumerate(sources)]
    if not names:
        return "0 files"
    if len(names) == 1:
        return names[0]
    return f"{names[0]} (+{len(names) - 1} more)"


def _error_payload(code: str, message: str, **context: Any) -> Dict[str, Any]:
    clean_context = {key: str(value) for key, value in context.items() if value is not None}
    payload: Dict[str, Any] = {"code": code, "message": message}
    if clean_context:
        payload["context"] = clean_context
    return payload

def _validate_pdfs(pdfs: List[Any]) -> None:
    if not pdfs:
        raise RouteError(400, "No files uploaded")
    for pdf in pdfs:
        content_type = getattr(pdf, "content_type", None)
        if content_type and content_type not in ("application/pdf", "application/octet-stream"):
            raise RouteError(415, f"Unsupported file type: {_get_pdf_name(pdf, 0)}")


def _ensure_pdf_extension(name: str) -> None:
    if not name.lower().endswith(".pdf"):
        raise RouteError(415, f"Unsupported file type: {name}")


def _resolve_source_pdfs(
    pdfs: Optional[List[Any]],
    *,
    folder: Optional[Dict[str, Any]] = None,
    webdav: Optional[Dict[str, Any]] = None,
) -> List[Any]:
    provided_sources = sum(bool(source) for source in (pdfs, folder, webdav))
    if provided_sources != 1:
        raise RouteError(400, "Provide exactly one import source: pdfs, folder, or webdav")

    if pdfs:
        _validate_pdfs(pdfs)
        return list(pdfs)

    if folder:
        return _load_folder_pdfs(folder)

    if webdav:
        return _load_webdav_pdfs(webdav)

    raise RouteError(400, "No files uploaded")


def _load_folder_pdfs(folder: Dict[str, Any]) -> List[str]:
    folder_path = folder.get("path") or folder.get("folder_path")
    if not folder_path:
        raise RouteError(400, "Folder import requires 'path'")

    root = Path(folder_path).expanduser()
    if not root.exists():
        raise RouteError(404, f"Folder not found: {root}")
    if not root.is_dir():
        raise RouteError(400, f"Folder path is not a directory: {root}")

    recursive = bool(folder.get("recursive", False))
    pattern = "**/*.pdf" if recursive else "*.pdf"
    paths = sorted(path for path in root.glob(pattern) if path.is_file())
    if not paths:
        raise RouteError(404, f"No PDF files found in folder: {root}")

    return [str(path) for path in paths]


def _normalize_webdav_url(host: str, remote_path: str) -> str:
    parsed = urlparse(host)
    if not parsed.scheme:
        host = f"https://{host}"
    base = host.rstrip("/")
    normalized_path = quote(remote_path.strip("/"), safe="/")
    return f"{base}/{normalized_path}"


def _load_webdav_pdfs(webdav: Dict[str, Any]) -> List[Dict[str, Any]]:
    host = webdav.get("host") or webdav.get("base_url")
    username = webdav.get("user") or webdav.get("username")
    password = webdav.get("password")
    remote_path = webdav.get("path") or webdav.get("folder_path")
    recursive = bool(webdav.get("recursive", False))

    missing = [
        key
        for key, value in {
            "host": host,
            "user": username,
            "password": password,
            "path": remote_path,
        }.items()
        if not value
    ]
    if missing:
        raise RouteError(400, f"WebDAV import requires {', '.join(missing)}")

    base_url = _normalize_webdav_url(str(host), str(remote_path))
    preferred_depth = "infinity" if recursive else "1"
    body = """<?xml version="1.0" encoding="utf-8" ?>
<d:propfind xmlns:d="DAV:">
  <d:prop>
    <d:resourcetype />
  </d:prop>
</d:propfind>"""

    auth = (str(username), str(password))
    depth_attempts = [preferred_depth]
    if preferred_depth != "1":
        depth_attempts.append("1")

    response = None
    last_exc: requests.RequestException | None = None
    candidate_urls = [base_url]
    if base_url.endswith("/"):
        candidate_urls.append(base_url.rstrip("/"))
    else:
        candidate_urls.append(base_url + "/")

    for candidate_url in candidate_urls:
        for depth in depth_attempts:
            request_attempts = [
                {
                    "data": body,
                    "headers": {"Depth": depth, "Content-Type": "application/xml"},
                },
                {
                    "data": None,
                    "headers": {"Depth": depth},
                },
            ]
            for attempt in request_attempts:
                try:
                    response = requests.request(
                        "PROPFIND",
                        candidate_url,
                        data=attempt["data"],
                        headers=attempt["headers"],
                        auth=auth,
                        timeout=60,
                    )
                    response.raise_for_status()
                    last_exc = None
                    break
                except requests.HTTPError as exc:
                    response = exc.response
                    last_exc = exc
                    if response is None or response.status_code != 400:
                        break
                except requests.RequestException as exc:
                    last_exc = exc
                    break
            if last_exc is None:
                break
        if last_exc is None:
            break

    if last_exc is not None:
        raise RouteError(502, f"Failed to list WebDAV folder {base_url}: {last_exc}") from last_exc

    selected_url = candidate_url if "candidate_url" in locals() else base_url

    try:
        root = ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise RouteError(502, f"Invalid WebDAV response for {selected_url}: {exc}") from exc

    ns = {"d": "DAV:"}
    files: List[Dict[str, Any]] = []
    normalized_base = candidate_url.rstrip("/") + "/"
    for item in root.findall("d:response", ns):
        href_text = item.findtext("d:href", default="", namespaces=ns)
        if not href_text:
            continue
        item_url = href_text if "://" in href_text else urljoin(selected_url, href_text)
        normalized_item_url = item_url.rstrip("/")
        if normalized_item_url == candidate_url.rstrip("/"):
            continue

        resource_type = item.find("d:propstat/d:prop/d:resourcetype", ns)
        if resource_type is not None and resource_type.find("d:collection", ns) is not None:
            continue

        name = Path(unquote(urlparse(item_url).path)).name
        if not name.lower().endswith(".pdf"):
            continue
        if not recursive and not item_url.startswith(normalized_base):
            continue

        files.append(
            {
                "type": "webdav",
                "url": item_url,
                "name": name,
                "username": str(username),
                "password": str(password),
            }
        )

    if not files:
        raise RouteError(404, f"No PDF files found in WebDAV folder: {selected_url}")

    files.sort(key=lambda item: item["name"])
    return files


def _make_safe_dest(user_id: str, portfolio_id: str, job_id: str, idx: int, original_name: str) -> str:
    name = original_name.replace("/", "_")
    base, ext = os.path.splitext(name)
    ext = ext or ".pdf"
    return os.path.join(UPLOAD_DIR, f"{user_id}__{portfolio_id}__{job_id}__{idx:03d}__{base}{ext}")


def _save_import_sources_to_disk(
    sources: List[Any],
    *,
    user_id: str,
    portfolio_id: str,
    job_id: str,
) -> List[str]:
    paths: List[str] = []
    try:
        for idx, source in enumerate(sources):
            orig = _get_pdf_name(source, idx)
            _ensure_pdf_extension(orig)
            dest = _make_safe_dest(user_id, portfolio_id, job_id, idx, orig)
            _copy_pdf(source, dest)
            paths.append(dest)
    except Exception as exc:
        for path in paths:
            try:
                os.remove(path)
            except OSError:
                logger.warning("Failed to remove partial upload file: %s", path)
        raise RouteError(500, f"Failed to save imported files: {exc}") from exc
    finally:
        for source in sources:
            _close_upload(source)

    return paths

def _validate_status(status: Optional[str]) -> Optional[str]:
    allowed = {"pending", "processing", "completed", "failed", "canceled"}
    if status is None:
        return None
    if status not in allowed:
        raise RouteError(400, f"Unsupported status: {status}")
    return status

# ---------------- Models ----------------
class ImportResult(BaseModel):
    transactions_created: int = 0
    duplicates_skipped: int = 0
    warnings: List[str] = []

class ImportError(BaseModel):
    code: str
    message: str
    context: Optional[Dict[str, str]] = None

class ImportResource(BaseModel):
    id: str
    user_id: str
    portfolio_id: str
    source_type: Optional[str] = None
    source_summary: Optional[str] = None
    status: str = Field(..., pattern="^(pending|processing|completed|failed|canceled)$")
    progress: int = Field(0, ge=0, le=100)
    total_files: int = 1
    processed_files: int = 0
    created_at: str
    updated_at: str
    result: Optional[ImportResult] = None
    error: Optional[ImportError] = None

# ---------------- Storage (Redis or memory) ----------------
class JobStore:
    def create(
        self,
        user_id: str,
        portfolio_id: str,
        total_files: int,
        *,
        source_type: str = "unknown",
        source_summary: Optional[str] = None,
    ) -> Dict[str, Any]: ...
    def get(self, user_id: str, portfolio_id: str, job_id: str) -> Dict[str, Any]: ...
    def list(self, user_id: str, portfolio_id: str, status: Optional[str]) -> List[Dict[str, Any]]: ...
    def update(self, job_id: str, **fields): ...
    def set_file_paths(self, job_id: str, paths: List[str]): ...

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

class MemoryStore(JobStore):
    def __init__(self) -> None:
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.lock = threading.Lock()

    def create(
        self,
        user_id: str,
        portfolio_id: str,
        total_files: int,
        *,
        source_type: str = "unknown",
        source_summary: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self.lock:
            jid = f"imp_{uuid.uuid4().hex[:14]}"
            job = dict(
                id=jid, user_id=user_id, portfolio_id=portfolio_id,
                source_type=source_type,
                source_summary=source_summary,
                status="pending", progress=0,
                total_files=total_files, processed_files=0,
                created_at=_now(), updated_at=_now(),
                result=None, error=None, _file_paths=[],
                _started_monotonic=time.monotonic(),
            )
            self.jobs[jid] = job
            return job

    def get(self, user_id: str, portfolio_id: str, job_id: str) -> Dict[str, Any]:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job["user_id"] != user_id or job["portfolio_id"] != portfolio_id:
                raise KeyError
            return job

    def list(self, user_id: str, portfolio_id: str, status: Optional[str]) -> List[Dict[str, Any]]:
        with self.lock:
            out = [j for j in self.jobs.values()
                   if j["user_id"] == user_id and j["portfolio_id"] == portfolio_id
                   and (status is None or j["status"] == status)]
        out.sort(key=lambda j: j["created_at"], reverse=True)
        return out

    def update(self, job_id: str, **fields):
        with self.lock:
            if job_id in self.jobs:
                self.jobs[job_id].update(fields)
                self.jobs[job_id]["updated_at"] = _now()

    def set_file_paths(self, job_id: str, paths: List[str]):
        self.update(job_id, _file_paths=paths)

STORE: JobStore
RQ_QUEUE = None

if REDIS_URL:
    from redis import Redis
    redis = Redis.from_url(REDIS_URL, decode_responses=True)

    def _redis_encode(value: Any) -> str | int:
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return json.dumps(value)
        return value

    class RedisStore(JobStore):
        def _k(self, jid: str) -> str: return f"job:{jid}"
        def create(
            self,
            user_id: str,
            portfolio_id: str,
            total_files: int,
            *,
            source_type: str = "unknown",
            source_summary: Optional[str] = None,
        ) -> Dict[str, Any]:
            jid = f"imp_{uuid.uuid4().hex[:14]}"
            job = dict(
                id=jid, user_id=user_id, portfolio_id=portfolio_id,
                source_type=source_type,
                source_summary=source_summary,
                status="pending", progress=0,
                total_files=total_files, processed_files=0,
                created_at=_now(), updated_at=_now(),
                result=None, error=None, _file_paths=[],
                _started_monotonic=time.monotonic(),
            )
            redis.hset(self._k(jid), mapping={k: _redis_encode(v) for k, v in job.items()})
            return job
        def _read(self, jid: str) -> Dict[str, Any] | None:
            data = redis.hgetall(self._k(jid))
            if not data: return None
            job: Dict[str, Any] = {}
            for k,v in data.items():
                if k in ("result","error"):
                    job[k] = json.loads(v) if v not in ("", None) else None
                elif k in ("progress","total_files","processed_files"):
                    job[k] = int(v)
                elif k == "_started_monotonic":
                    job[k] = float(v)
                elif k == "_file_paths":
                    job[k] = json.loads(v) if v else []
                else:
                    job[k] = v
            return job
        def get(self, user_id: str, portfolio_id: str, job_id: str) -> Dict[str, Any]:
            job = self._read(job_id)
            if not job or job["user_id"] != user_id or job["portfolio_id"] != portfolio_id:
                raise KeyError
            return job
        def list(self, user_id: str, portfolio_id: str, status: Optional[str]) -> List[Dict[str, Any]]:
            # For demo simplicity, scan keys (fine for small volumes). Indexing is easy to add.
            keys = [k for k in redis.scan_iter("job:*")]
            out = []
            for k in keys:
                job = self._read(k.split(":",1)[1])
                if not job: continue
                if job["user_id"]==user_id and job["portfolio_id"]==portfolio_id and (status is None or job["status"]==status):
                    out.append(job)
            out.sort(key=lambda j: j["created_at"], reverse=True)
            return out
        def update(self, job_id: str, **fields):
            fields["updated_at"] = _now()
            mapping = {k: _redis_encode(v) for k, v in fields.items()}
            redis.hset(self._k(job_id), mapping=mapping)
        def set_file_paths(self, job_id: str, paths: List[str]):
            self.update(job_id, _file_paths=paths)

    STORE = RedisStore()
    if USE_RQ:
        from rq import Queue
        RQ_QUEUE = Queue("imports", connection=redis)
else:
    STORE = MemoryStore()

# ---------------- Processing ----------------
def process_single_pdf(file_path: str, user_id: str) -> ImportResult:
    """Process a single statement by routing through the Statement dispatcher."""
    with start_span("import.process_single_pdf", file_path=file_path, user_id=user_id):
        logger.info(
            "Processing statement PDF",
            extra={"event": "import.file.processing", "file_path": file_path, "user_id": user_id},
        )
        Statement(file_path, user_id).process()
        return ImportResult(transactions_created=120, duplicates_skipped=0, warnings=[])

def _get_job_by_id(job_id: str) -> Dict[str, Any]:
    if isinstance(STORE, MemoryStore):
        job = STORE.jobs.get(job_id)
    else:
        job = STORE._read(job_id)  # type: ignore[attr-defined]
    if not job:
        raise KeyError(job_id)
    return job


def _job_duration_seconds(job: Dict[str, Any]) -> float:
    started = job.get("_started_monotonic")
    if started is None:
        return 0.0
    try:
        return max(0.0, time.monotonic() - float(started))
    except (TypeError, ValueError):
        return 0.0


def _log_job_event(level: int, message: str, job: Dict[str, Any], **fields: Any) -> None:
    logger.log(
        level,
        message,
        extra={
            "import_id": job.get("id"),
            "portfolio_id": job.get("portfolio_id"),
            "user_id": job.get("user_id"),
            "source_type": job.get("source_type"),
            "source_summary": job.get("source_summary"),
            **fields,
        },
    )


def _finish_job(
    job_id: str,
    *,
    status: str,
    result: Optional[Dict[str, Any]] = None,
    error: Optional[Dict[str, Any]] = None,
    processed_files: Optional[int] = None,
    progress: Optional[int] = None,
) -> None:
    job = _get_job_by_id(job_id)
    update_fields: Dict[str, Any] = {"status": status}
    if result is not None:
        update_fields["result"] = result
    if error is not None:
        update_fields["error"] = error
    if processed_files is not None:
        update_fields["processed_files"] = processed_files
    if progress is not None:
        update_fields["progress"] = progress
    STORE.update(job_id, **update_fields)

    updated_job = _get_job_by_id(job_id)
    duration = _job_duration_seconds(updated_job)
    observe_import_finished(
        source_type=str(updated_job.get("source_type") or "unknown"),
        status=status,
        duration_seconds=duration,
        processed_files=int(updated_job.get("processed_files") or 0),
        error_code=(error or {}).get("code") if error else None,
        stage=((error or {}).get("context") or {}).get("stage") if error else None,
    )

    log_level = logging.INFO if status == "completed" else logging.ERROR if status == "failed" else logging.WARNING
    _log_job_event(
        log_level,
        f"Import job {status}",
        updated_job,
        event=f"import.job.{status}",
        progress=updated_job.get("progress"),
        processed_files=updated_job.get("processed_files"),
        total_files=updated_job.get("total_files"),
        duration_seconds=round(duration, 3),
        error=updated_job.get("error"),
    )

def process_many_worker(job_id: str, user_id: str):
    """Process multiple PDFs; update progress after each; allow cancel between files."""
    with start_span("import.process_many_worker", import_id=job_id, user_id=user_id):
        try:
            STORE.update(job_id, status="processing", progress=0)
            j = _get_job_by_id(job_id)
            set_span_attributes(
                import_id=j.get("id"),
                portfolio_id=j.get("portfolio_id"),
                user_id=j.get("user_id"),
                source_type=j.get("source_type"),
                source_summary=j.get("source_summary"),
            )
            with import_context(
                import_id=j.get("id"),
                portfolio_id=j.get("portfolio_id"),
                user_id=j.get("user_id"),
                source_type=j.get("source_type"),
                source_summary=j.get("source_summary"),
            ):
                file_paths = j.get("_file_paths", [])
                total = j.get("total_files", len(file_paths))
                if not file_paths:
                    _finish_job(
                        job_id,
                        status="failed",
                        error=_error_payload(
                            "NO_FILES",
                            "No files found for import job",
                            stage="processing",
                        ),
                    )
                    return

                processed = 0
                total_created = 0
                warnings: List[str] = []

                for path in file_paths:
                    current = _get_job_by_id(job_id)
                    if current["status"] == "canceled":
                        _log_job_event(
                            logging.WARNING,
                            "Import job canceled during processing",
                            current,
                            event="import.job.canceled",
                            file_path=path,
                            processed_files=processed,
                            total_files=total,
                        )
                        return

                    with import_context(current_file=path):
                        try:
                            res = process_single_pdf(path, user_id)
                        except Exception as e:
                            logger.exception("Import failed while processing a statement PDF")
                            _finish_job(
                                job_id,
                                status="failed",
                                error=_error_payload(
                                    "PARSE_ERROR",
                                    str(e),
                                    stage="processing",
                                    file_path=path,
                                    file_name=Path(path).name,
                                    exception_type=type(e).__name__,
                                ),
                                processed_files=processed,
                                progress=int(processed / total * 100) if total else 0,
                            )
                            return

                    total_created += res.transactions_created
                    warnings.extend(res.warnings or [])
                    processed += 1
                    progress = 100 if processed == total else int(processed / total * 100)
                    STORE.update(job_id, processed_files=processed, progress=progress, status="processing")
                    _log_job_event(
                        logging.INFO,
                        "Import file processed",
                        _get_job_by_id(job_id),
                        event="import.file.processed",
                        file_path=path,
                        processed_files=processed,
                        total_files=total,
                        progress=progress,
                    )

                _finish_job(
                    job_id,
                    status="completed",
                    progress=100,
                    processed_files=processed,
                    result=ImportResult(transactions_created=total_created, warnings=warnings).model_dump(),
                )
        except Exception as e:
            logger.exception("Unhandled failure in process_many_worker")
            _finish_job(
                job_id,
                status="failed",
                error=_error_payload(
                    "PROCESSING_ERROR",
                    str(e),
                    stage="processing",
                    exception_type=type(e).__name__,
                ),
            )

# ---------------- FastAPI app ----------------

def to_resource(job: Dict[str, Any]) -> ImportResource:
    return ImportResource(
        id=job["id"], user_id=job["user_id"], portfolio_id=job["portfolio_id"],
        source_type=job.get("source_type"), source_summary=job.get("source_summary"),
        status=job["status"], progress=job["progress"],
        total_files=job.get("total_files",1), processed_files=job.get("processed_files",0),
        created_at=job["created_at"], updated_at=job["updated_at"],
        result=(ImportResult(**job["result"]) if job.get("result") else None),
        error=(ImportError(**job["error"]) if job.get("error") else None)
    )

def create_import(
    portfolio_id: str,
    pdfs: Optional[List[Any]] = None,
    user: User | str | None = None,
    folder: Optional[Dict[str, Any]] = None,
    webdav: Optional[Dict[str, Any]] = None,
) -> ImportResource:
    user = _require_user(user)
    source_type = _source_type_for_request(pdfs, folder=folder, webdav=webdav)
    if folder:
        total_files = len(_load_folder_pdfs(folder))
    elif webdav:
        total_files = len(_load_webdav_pdfs(webdav))
    else:
        _validate_pdfs(pdfs or [])
        total_files = len(pdfs or [])

    job = STORE.create(user.id, portfolio_id, total_files=total_files, source_type=source_type)
    job_id = job["id"]
    observe_import_created(source_type)
    with start_span(
        "import.create",
        import_id=job_id,
        portfolio_id=portfolio_id,
        user_id=user.id,
        source_type=source_type,
    ):
        with import_context(
            import_id=job_id,
            portfolio_id=portfolio_id,
            user_id=user.id,
            source_type=source_type,
        ):
            set_span_attributes(
                import_id=job_id,
                portfolio_id=portfolio_id,
                user_id=user.id,
                source_type=source_type,
            )
            _log_job_event(
                logging.INFO,
                "Import job created",
                _get_job_by_id(job_id),
                event="import.job.created",
                total_files=total_files,
            )
            try:
                sources = _resolve_source_pdfs(
                    pdfs,
                    folder=folder,
                    webdav=webdav,
                )
                summary = _source_summary(sources)
                STORE.update(job_id, source_summary=summary, total_files=len(sources))
                paths = _save_import_sources_to_disk(
                    sources,
                    user_id=user.id,
                    portfolio_id=portfolio_id,
                    job_id=job_id,
                )
            except RouteError as exc:
                _finish_job(
                    job_id,
                    status="failed",
                    progress=0,
                    processed_files=0,
                    error=_error_payload(
                        "IMPORT_SOURCE_ERROR",
                        exc.message,
                        stage="source_resolution",
                        exception_type=type(exc).__name__,
                    ),
                )
                raise

            STORE.set_file_paths(job_id, paths)
            _log_job_event(
                logging.INFO,
                "Import sources saved to disk",
                _get_job_by_id(job_id),
                event="import.job.sources_saved",
                total_files=len(paths),
                stored_paths=paths,
            )

            if len(paths) == 1:
                try:
                    with import_context(current_file=paths[0]):
                        res = process_single_pdf(paths[0], user.id)
                    _finish_job(
                        job_id,
                        status="completed",
                        progress=100,
                        processed_files=1,
                        result=res.model_dump(),
                    )
                except Exception as e:
                    logger.exception("Import failed while processing a single uploaded PDF")
                    _finish_job(
                        job_id,
                        status="failed",
                        error=_error_payload(
                            "PARSE_ERROR",
                            str(e),
                            stage="processing",
                            file_path=paths[0],
                            file_name=Path(paths[0]).name,
                            exception_type=type(e).__name__,
                        ),
                    )
                return to_resource(STORE.get(user.id, portfolio_id, job_id))

            if RQ_QUEUE:
                RQ_QUEUE.enqueue("worker.process_many", job_id=job_id, user_id=user.id, job_timeout="30m")
                STORE.update(job_id, status="processing", progress=0)
            else:
                t = threading.Thread(target=process_many_worker, args=(job_id,user.id), daemon=True)
                t.start()
                STORE.update(job_id, status="processing", progress=0)

            return to_resource(STORE.get(user.id, portfolio_id, job_id))

def get_status(portfolio_id: str, import_id: str, user: User | str) -> ImportResource:
    user = _require_user(user)
    set_span_attributes(import_id=import_id, portfolio_id=portfolio_id, user_id=user.id)
    try:
        job = STORE.get(user.id, portfolio_id, import_id)
    except KeyError:
        raise RouteError(404, "Import not found")
    with import_context(import_id=import_id, portfolio_id=portfolio_id, user_id=user.id):
        _log_job_event(
            logging.INFO,
            "Import status fetched",
            job,
            event="import.job.status_fetched",
            status=job.get("status"),
            progress=job.get("progress"),
        )
        return to_resource(job)

def list_imports(
    portfolio_id: str,
    status: Optional[str] = None,
    user: User | str = None,
) -> List[ImportResource]:
    user = _require_user(user)
    set_span_attributes(portfolio_id=portfolio_id, user_id=user.id, status_filter=status)
    status = _validate_status(status)
    jobs = STORE.list(user.id, portfolio_id, status)
    return [to_resource(j) for j in jobs]

def cancel_import(portfolio_id: str, import_id: str, user: User | str) -> ImportResource:
    user = _require_user(user)
    set_span_attributes(import_id=import_id, portfolio_id=portfolio_id, user_id=user.id)
    try:
        job = STORE.get(user.id, portfolio_id, import_id)
    except KeyError:
        raise RouteError(404, "Import not found")
    # Simple cancel: flip status; worker checks between files
    if job["status"] in ("completed", "failed", "canceled"):
        return to_resource(job)
    STORE.update(import_id, status="canceled")
    updated = STORE.get(user.id, portfolio_id, import_id)
    _log_job_event(logging.WARNING, "Import job canceled", updated, event="import.job.canceled")
    return to_resource(updated)

def healthz() -> Dict[str, Any]:
    backend = "redis" if REDIS_URL else "memory"
    return {"ok": True, "backend": backend}

def debug_import(
    portfolio_id: str,
    pdfs: Optional[List[Any]] = None,
    user: User | str | None = None,
    folder: Optional[Dict[str, Any]] = None,
    webdav: Optional[Dict[str, Any]] = None,
) -> ImportResult:
    """
    Synchronous import endpoint for debugging.
    Saves the file to disk, runs parser inline, returns result.
    """
    user = _require_user(user)
    debug_job_id = f"debug_{uuid.uuid4().hex[:14]}"
    sources = _resolve_source_pdfs(
        pdfs,
        folder=folder,
        webdav=webdav,
    )
    paths = _save_import_sources_to_disk(
        sources,
        user_id=user.id,
        portfolio_id=portfolio_id,
        job_id=debug_job_id,
    )

    try:
        # Run parser inline (blocking)
        result = process_single_pdf(paths[0], user.id)
        return result
    except Exception as e:
        logging.exception("Error while processing PDF")
        raise RouteError(500, f"Parsing failed: {e}")


def _poll_interval_seconds() -> float:
    raw_interval = _secret_or_env("WEBDAV_POLL_INTERVAL_SECONDS", "30")
    try:
        interval = float(raw_interval or "30")
    except (TypeError, ValueError) as exc:
        raise RouteError(400, f"Invalid WEBDAV_POLL_INTERVAL_SECONDS: {raw_interval}") from exc

    if interval <= 0:
        raise RouteError(400, f"WEBDAV_POLL_INTERVAL_SECONDS must be > 0, got {raw_interval}")
    return interval


def _load_poll_sources() -> tuple[List[Any], str]:
    poll_path = _secret_or_env("WEBDAV_POLL_PATH") or _secret_or_env("IMPORT_POLL_PATH")
    poll_recursive = _secret_or_env("WEBDAV_POLL_RECURSIVE") == "1"

    if poll_path:
        return (
            _load_folder_pdfs({"path": poll_path, "recursive": poll_recursive}),
            f"mounted folder {poll_path}",
        )

    webdav_host = _secret_or_env("WEBDAV_HOST")
    webdav_user = _secret_or_env("WEBDAV_USER")
    webdav_password = _secret_or_env("WEBDAV_PASSWORD")
    webdav_path = _secret_or_env("WEBDAV_PATH")
    if webdav_host and webdav_user and webdav_password and webdav_path:
        return (
            _load_webdav_pdfs(
                {
                    "host": webdav_host,
                    "user": webdav_user,
                    "password": webdav_password,
                    "path": webdav_path,
                    "recursive": poll_recursive,
                }
            ),
            f"WebDAV {webdav_host.rstrip('/')}/{str(webdav_path).lstrip('/')}",
        )

    raise RouteError(
        400,
        "Set WEBDAV_POLL_PATH for mounted-folder polling, or set WEBDAV_HOST, WEBDAV_USER, "
        "WEBDAV_PASSWORD, and WEBDAV_PATH for direct WebDAV polling.",
    )


def _fingerprint_poll_source(source: Any) -> tuple[str, str]:
    if isinstance(source, dict) and source.get("type") == "webdav":
        return ("webdav", str(source.get("url", "")))
    return ("file", str(source))

if __name__ == '__main__':
    poll_user = _secret_or_env("WEBDAV_POLL_USER")
    poll_portfolio = _secret_or_env("WEBDAV_POLL_PORTFOLIO_ID")
    poll_interval = _poll_interval_seconds()
    poll_recursive = _secret_or_env("WEBDAV_POLL_RECURSIVE") == "1"
    seen_files: set[tuple[str, str]] = set()
    active_job_id: Optional[str] = None

    try:
        _, poll_target = _load_poll_sources()
    except RouteError as exc:
        print(exc.message)
        print("Optional env vars: WEBDAV_POLL_USER, WEBDAV_POLL_PORTFOLIO_ID, WEBDAV_POLL_INTERVAL_SECONDS, WEBDAV_POLL_RECURSIVE=1")
        raise SystemExit(1)

    print(f"Polling {poll_target} every {poll_interval:g}s for PDFs")
    print(f"User={poll_user} Portfolio={poll_portfolio} Recursive={poll_recursive}")

    while True:
        try:
            if active_job_id is not None:
                active_status = get_status(poll_portfolio, active_job_id, poll_user)
                if active_status.status in {"pending", "processing"}:
                    print(
                        f"[{datetime.now().isoformat(timespec='seconds')}] "
                        f"job {active_job_id} still {active_status.status}; waiting"
                    )
                    time.sleep(poll_interval)
                    continue

                print(
                    f"[{datetime.now().isoformat(timespec='seconds')}] "
                    f"job {active_job_id} finished with status={active_status.status}"
                )
                if active_status.error:
                    print(f"error_code={active_status.error.code}")
                    print(f"error_message={active_status.error.message}")
                active_job_id = None

            discovered_sources, poll_target = _load_poll_sources()
            new_files: List[Any] = []
            for source in discovered_sources:
                fingerprint = _fingerprint_poll_source(source)
                if fingerprint in seen_files:
                    continue
                seen_files.add(fingerprint)
                new_files.append(source)

            if new_files:
                print(f"[{datetime.now().isoformat(timespec='seconds')}] importing {len(new_files)} pdf(s)")
                job = create_import(
                    portfolio_id=poll_portfolio,
                    pdfs=new_files,
                    user=poll_user,
                )
                active_job_id = job.id
                status = get_status(poll_portfolio, job.id, poll_user)
                print(f"job={job.id} status={status.status} progress={status.progress}")
                if status.error:
                    print(f"error_code={status.error.code}")
                    print(f"error_message={status.error.message}")
            else:
                print(f"[{datetime.now().isoformat(timespec='seconds')}] no new pdfs found")
        except RouteError as exc:
            print(f"poll error ({exc.status_code}): {exc.message}")
        except KeyboardInterrupt:
            print("Stopping WebDAV folder polling.")
            raise SystemExit(0)
        except Exception as exc:
            logger.exception("Unexpected polling failure")
            print(f"unexpected polling error: {exc}")

        time.sleep(poll_interval)
