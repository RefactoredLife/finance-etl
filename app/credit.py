"""Legacy credit import/reporting helpers kept for compatibility with older callers.

This module is intentionally import-safe in standalone library mode:
external services are initialized lazily when a function actually needs them.
"""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from typing import Optional, List, Dict, Any
from app.common.mongo_utils import make_dedup_key
from app.common.utils import get_credit_df, safe_concat
from app.common.config import FIDELITY_VISA_EMAIL, FIDELITY_VISA_EMAIL_SUBJECT,  mapping, cat_map_by_desc
from app.common.db import get_mariadb_engine
from app.db.mongo import get_email_collection
from enum import Enum
import calendar
import pandas as pd
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote_plus, quote_plus
from sqlalchemy import text
from app.common.config import STATEMENT_START_DATE
from pydantic import BaseModel, Field
import re
import os
import uuid
import json
import shutil
import threading
import logging

logger = logging.getLogger(__name__)


def _get_engine():
    return get_mariadb_engine()


def _get_email_notifications_collection():
    return get_email_collection()


def _get_fidelity_visa_cls():
    from app.processors.FidelityVisa import FidelityVisa

    return FidelityVisa


def _cleanup_fidelity_description(description: str) -> str:
    return _get_fidelity_visa_cls().cleanup_description(description)


def get_df(table_name: str, engine=None, ttl: int = 60, cols: str = "*", parse_dates: Optional[List[str]] = None):
    del ttl  # compatibility with the old cached helper signature
    query = f"SELECT {cols} FROM {table_name}"
    return pd.read_sql(query, con=engine or _get_engine(), parse_dates=parse_dates or [])

# ---------------- Config ----------------
UPLOAD_DIR = os.environ.get("IMPORT_UPLOAD_DIR", "/tmp/imports")
os.makedirs(UPLOAD_DIR, exist_ok=True)

REDIS_URL = os.environ.get("REDIS_URL")         # e.g. redis://localhost:6379/0
USE_RQ     = os.environ.get("USE_RQ", "0") == "1"

# ---------------- Auth (placeholder) ----------------
class Broker(str, Enum):
    fidelity = "fidelity"
    schwab = "schwab"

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

def _get_credit_base_df(app: Any = None, credit_df: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    if credit_df is not None:
        return credit_df.copy()
    if app is None:
        try:
            return get_credit_df()
        except TypeError as exc:
            raise ValueError("app is required when credit_df is not provided") from exc
    return get_credit_df(app)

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

    source = getattr(pdf, "file", pdf)
    with open(dest, "wb") as out:
        shutil.copyfileobj(source, out)

def _get_pdf_name(pdf: Any, idx: int) -> str:
    if isinstance(pdf, (str, os.PathLike)):
        return Path(pdf).name
    return getattr(pdf, "filename", None) or f"upload_{idx}.pdf"

def _validate_pdfs(pdfs: List[Any]) -> None:
    if not pdfs:
        raise RouteError(400, "No files uploaded")
    for pdf in pdfs:
        content_type = getattr(pdf, "content_type", None)
        if content_type and content_type not in ("application/pdf", "application/octet-stream"):
            raise RouteError(415, f"Unsupported file type: {_get_pdf_name(pdf, 0)}")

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

class ImportResource(BaseModel):
    id: str
    user_id: str
    portfolio_id: str
    status: str = Field(..., pattern="^(pending|processing|completed|failed|canceled)$")
    progress: int = Field(0, ge=0, le=100)
    total_files: int = 1
    processed_files: int = 0
    created_at: str
    updated_at: str
    result: Optional[ImportResult] = None
    error: Optional[ImportError] = None

class HealthResponse(BaseModel):
    ok: bool
    backend: str

class CategoryLookupResponse(BaseModel):
    description: str = ""
    category: str = ""
    subscription: str = ""
    subcategory: str = ""

class LastExpenseResponse(BaseModel):
    Description: Optional[str] = None
    Date: Optional[datetime] = None
    Amount: Optional[float] = None

class AnnualCategoryExpenseRecord(BaseModel):
    Year: int
    Category: str
    Amount: float

class CategoryAggregateRecord(BaseModel):
    YearMonth: datetime
    Category: str
    Amount: float

class CategoryMeanRecord(BaseModel):
    Category: str
    total_amount: float
    transaction_count: int
    average_amount: float

class MerchantAnnualRecord(BaseModel):
    Year: int
    Amount: float

class CategoryTotalRecord(BaseModel):
    Category: str
    Amount: float

class MessageResponse(BaseModel):
    message: str

# ---------------- Storage (Redis or memory) ----------------
class JobStore:
    def create(self, user_id: str, portfolio_id: str, total_files: int) -> Dict[str, Any]: ...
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

    def create(self, user_id: str, portfolio_id: str, total_files: int) -> Dict[str, Any]:
        with self.lock:
            jid = f"imp_{uuid.uuid4().hex[:14]}"
            job = dict(
                id=jid, user_id=user_id, portfolio_id=portfolio_id,
                status="pending", progress=0,
                total_files=total_files, processed_files=0,
                created_at=_now(), updated_at=_now(),
                result=None, error=None, _file_paths=[],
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

    class RedisStore(JobStore):
        def _k(self, jid: str) -> str: return f"job:{jid}"
        def create(self, user_id: str, portfolio_id: str, total_files: int) -> Dict[str, Any]:
            jid = f"imp_{uuid.uuid4().hex[:14]}"
            job = dict(
                id=jid, user_id=user_id, portfolio_id=portfolio_id,
                status="pending", progress=0,
                total_files=total_files, processed_files=0,
                created_at=_now(), updated_at=_now(),
                result=None, error=None, _file_paths=[],
            )
            redis.hset(self._k(jid), mapping={k: json.dumps(v) if isinstance(v,(dict,list)) else v for k,v in job.items()})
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
            mapping = {}
            for k,v in fields.items():
                mapping[k] = json.dumps(v) if isinstance(v,(dict,list)) else v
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
    """Replace with your real parser. Process entire file (no chunking)."""
    # Example: open(file_path, "rb"); parse; insert into DB...
    fidelityvisa = _get_fidelity_visa_cls()(file_path, user_id)
    fidelityvisa.get_new_data() # Populates credit table
    return ImportResult(transactions_created=120, duplicates_skipped=0, warnings=[])

def process_many_worker(job_id: str, user_id: str):
    """Process multiple PDFs; update progress after each; allow cancel between files."""
    STORE.update(job_id, status="processing", progress=0)

    if isinstance(STORE, MemoryStore):
        job = STORE.jobs.get(job_id)
    elif isinstance(STORE, RedisStore):
        job = STORE._read(job_id)
    else:
        job = None

    if not job:
        logger.error("Import job %s not found while starting worker", job_id)
        return

    file_paths = job.get("_file_paths", [])
    total = job.get("total_files", len(file_paths))

    processed = 0
    total_created = 0
    warnings: List[str] = []

    for path in file_paths:
        # Check cancel flag by status (simple convention)
        if isinstance(STORE, MemoryStore):
            current = STORE.jobs.get(job_id)
        elif isinstance(STORE, RedisStore):
            current = STORE._read(job_id)
        else:
            current = None

        if not current:
            logger.warning("Import job %s disappeared during processing", job_id)
            return

        if current["status"] == "canceled":
            return

        res = process_single_pdf(path, user_id)
        total_created += res.transactions_created
        warnings.extend(res.warnings or [])
        processed += 1
        progress = 100 if processed == total else int(processed / total * 100)
        STORE.update(job_id, processed_files=processed, progress=progress, status="processing")

    STORE.update(job_id, status="completed", progress=100,
                 result=ImportResult(transactions_created=total_created, warnings=warnings).model_dump())

# ---------------- FastAPI app ----------------

def to_resource(job: Dict[str, Any]) -> ImportResource:
    return ImportResource(
        id=job["id"], user_id=job["user_id"], portfolio_id=job["portfolio_id"],
        status=job["status"], progress=job["progress"],
        total_files=job.get("total_files",1), processed_files=job.get("processed_files",0),
        created_at=job["created_at"], updated_at=job["updated_at"],
        result=(ImportResult(**job["result"]) if job.get("result") else None),
        error=(ImportError(**job["error"]) if job.get("error") else None)
    )

def create_import(
    portfolio_id: str,
    pdfs: List[Any],
    user: User | str,
) -> ImportResource:
    user = _require_user(user)
    _validate_pdfs(pdfs)

    job = STORE.create(user.id, portfolio_id, total_files=len(pdfs))
    job_id = job["id"]

    # Save files to disk
    paths: List[str] = []

    #try:
    #    for f in pdfs:
    #        safe = f"{user.id}__{portfolio_id}__{job_id}__{f.filename.replace('/','_')}"
    #        dest = os.path.join(UPLOAD_DIR, safe)
    #        with open(dest, "wb") as out:
    #            shutil.copyfileobj(f.file, out)
    #        paths.append(dest)
    #finally:
    #    for f in pdfs:  # close uploaded files
    #        await f.close()
    try:
        for idx, f in enumerate(pdfs):
            # Ensure unique dest even when filenames are identical
            orig = _get_pdf_name(f, idx)
            name = orig.replace("/", "_")
            base, ext = os.path.splitext(name)
            ext = ext or ".pdf"
            safe = f"{user.id}__{portfolio_id}__{job_id}__{idx:03d}__{base}{ext}"
            dest = os.path.join(UPLOAD_DIR, safe)
            _copy_pdf(f, dest)
            paths.append(dest)
    finally:
        for f in pdfs:  # close uploaded files
            _close_upload(f)

    STORE.set_file_paths(job_id, paths)

    if len(paths) == 1:
        # Process immediately
        try:
            res = process_single_pdf(paths[0], user.id)
            STORE.update(job_id, status="completed", progress=100, processed_files=1, result=res.model_dump())
        except Exception as e:
            STORE.update(job_id, status="failed", error={"code":"PARSE_ERROR","message":str(e)})
        return to_resource(STORE.get(user.id, portfolio_id, job_id))

    # Multiple files: background processing
    if RQ_QUEUE:
        # Enqueue to RQ worker if enabled
        RQ_QUEUE.enqueue("worker.process_many", job_id=job_id, user_id=user.id, job_timeout="30m")
        STORE.update(job_id, status="processing", progress=0)
    else:
        # In-process thread
        t = threading.Thread(target=process_many_worker, args=(job_id,user.id), daemon=True)
        t.start()
        STORE.update(job_id, status="processing", progress=0)

    return to_resource(STORE.get(user.id, portfolio_id, job_id))

def get_status(portfolio_id: str, import_id: str, user: User | str) -> ImportResource:
    user = _require_user(user)
    try:
        job = STORE.get(user.id, portfolio_id, import_id)
    except KeyError:
        raise RouteError(404, "Import not found")
    return to_resource(job)

def list_imports(
    portfolio_id: str,
    status: Optional[str] = None,
    user: User | str = None,
) -> List[ImportResource]:
    user = _require_user(user)
    status = _validate_status(status)
    jobs = STORE.list(user.id, portfolio_id, status)
    return [to_resource(j) for j in jobs]

def cancel_import(portfolio_id: str, import_id: str, user: User | str) -> ImportResource:
    user = _require_user(user)
    try:
        job = STORE.get(user.id, portfolio_id, import_id)
    except KeyError:
        raise RouteError(404, "Import not found")
    # Simple cancel: flip status; worker checks between files
    if job["status"] in ("completed", "failed", "canceled"):
        return to_resource(job)
    STORE.update(import_id, status="canceled")
    return to_resource(STORE.get(user.id, portfolio_id, import_id))

def healthz() -> HealthResponse:
    backend = "redis" if REDIS_URL else "memory"
    return {"ok": True, "backend": backend}

def debug_import(
    portfolio_id: str,
    pdfs: List[Any],
    user: User | str,
) -> ImportResult:
    """
    Synchronous import endpoint for debugging.
    Saves the file to disk, runs parser inline, returns result.
    """
    user = _require_user(user)
    _validate_pdfs(pdfs)
    for pdf in pdfs:
        try:
            # Save file to disk
            safe_path = os.path.join(UPLOAD_DIR, _get_pdf_name(pdf, 0))
            _copy_pdf(pdf, safe_path)
        finally:
            _close_upload(pdf)

    try:
        # Run parser inline (blocking)
        result = process_single_pdf(safe_path, user.id)
        return result
    except Exception as e:
        logging.exception("Error while processing PDF")
        raise RouteError(500, f"Parsing failed: {e}")

def map_category(subcategory):
    # Treat missing values as 'Miscellaneous'
    if pd.isna(subcategory):
        return ''
    # Use the mapping dictionary; if not found, default to 'Miscellaneous'
    return mapping.get(subcategory, '')

# Define a helper function that checks for a matching prefix
def get_category_by_desc(description):
    # Check for missing values (optional)
    if pd.isnull(description):
        return 'NA'
    for key, category in cat_map_by_desc.items():
        if description.startswith(key):
            return category
    return 'NA'  # Default if no key matches

def store_notifications(df: pd.DataFrame, app: Any = None, credit_df: Optional[pd.DataFrame] = None):
    df['Category'] = ""
    df['Subscription'] = ""
    df['Subcategory'] = ""

    for idx, desc in df["Description"].items():
        try:
            encoded_desc = quote_plus(desc)
            resp = get_category(encoded_desc, app=app, credit_df=credit_df)
            df.at[idx, "Description"] = resp.get("description", "")
            df.at[idx, "Category"] = resp.get("category", "")
            df.at[idx, "Subscription"] = resp.get("subscription", "")
            df.at[idx, "Subcategory"] = resp.get("subcategory", "")
        except Exception as e:
            print(f"Error processing '{desc}': {e}")

    txns = df.to_dict(orient='records')

    for record in txns:
        record['dedup_key'] = make_dedup_key(record)
        
    if txns:
        result = _get_email_notifications_collection().insert_many(txns)
        logging.info(f"Inserted {len(txns)} emails into MongoDB")
        return result.inserted_ids
    else:
        logging.warning("No emails to insert")
        return []

def _ensure_credit_notifications_table():
    sql = text(
        """
        CREATE TABLE IF NOT EXISTS credit_notifications (
            Date date DEFAULT NULL,
            Description text DEFAULT NULL,
            Modified_Description text DEFAULT NULL,
            Amount double DEFAULT NULL,
            Account text DEFAULT NULL,
            Category text DEFAULT NULL,
            Subcategory text DEFAULT NULL,
            Subscription text DEFAULT NULL,
            user_id text DEFAULT NULL,
            period_ym date DEFAULT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE KEY uniq_credit_notifications (Date, Amount, Account(191), Description(191), user_id(191))
        )
        """
    )
    with _get_engine().begin() as conn:
        conn.execute(sql)

def store_notifications_mariadb(df: pd.DataFrame, app: Any = None, credit_df: Optional[pd.DataFrame] = None):
    """Store credit notifications in MariaDB, skipping duplicates by unique key.

    Mirrors `store_notifications` behavior but targets MariaDB instead of MongoDB.
    Returns the number of newly inserted rows.
    """
    # Normalize and enrich dataframe similar to Mongo path
    df = df.copy()
    df['Category'] = ""
    df['Subscription'] = ""
    df['Subcategory'] = ""

    for idx, desc in df["Description"].items():
        try:
            encoded_desc = quote_plus(desc)
            resp = get_category(encoded_desc, app=app, credit_df=credit_df)
            df.at[idx, "Description"] = resp.get("description", "")
            df.at[idx, "Category"] = resp.get("category", "")
            df.at[idx, "Subscription"] = resp.get("subscription", "")
            df.at[idx, "Subcategory"] = resp.get("subcategory", "")
        except Exception as e:
            logging.warning(f"Error processing '{desc}': {e}")

    # Prepare records
    txns = df.to_dict(orient='records')

    if not txns:
        logging.warning("No emails to insert (MariaDB)")
        return 0

    # Ensure destination table exists
    _ensure_credit_notifications_table()

    # Convert records to DB params
    params = []
    for r in txns:
        date_val = r.get('Date')
        # Convert pandas/str to Python datetime
        try:
            if hasattr(date_val, 'tz_convert'):
                # pandas Timestamp with tz
                date_val = date_val.tz_convert('UTC').tz_localize(None).to_pydatetime()
            elif hasattr(date_val, 'to_pydatetime'):
                date_val = date_val.to_pydatetime()
        except Exception:
            pass

        period_val = r.get('period_ym')
        try:
            if hasattr(period_val, 'to_pydatetime'):
                period_val = period_val.to_pydatetime().date()
        except Exception:
            pass

        params.append({
            'date': date_val,
            'description': str(r.get('Description', ''))[:255],
            'modified_description': _cleanup_fidelity_description(str(r.get('Description', ''))[:255]),
            'amount': float(r.get('Amount', 0.0)),
            'account': str(r.get('Account', ''))[:128],
            'category': (r.get('Category') or '')[:128],
            'subscription': (r.get('Subscription') or '')[:128],
            'subcategory': (r.get('Subcategory') or '')[:128],
            'user_id': r.get('user_id'),
            'period_ym': period_val,
        })

    insert_sql = text(
        """
        INSERT IGNORE INTO credit_notifications
            (Date, Description, Modified_Description, Amount, Account, Category, Subscription, Subcategory, user_id, period_ym)
        VALUES
            (:date, :description, :modified_description, :amount, :account, :category, :subscription, :subcategory, :user_id, :period_ym)
        """
    )

    with _get_engine().begin() as conn:
        result = conn.execute(insert_sql, params)

    inserted = result.rowcount or 0
    logging.info(f"Inserted {inserted} emails into MariaDB (credit_notifications)")
    return inserted
        
class Interval(str, Enum):
    yearly = "yearly"
    monthly = "monthly"
    daily = "daily"

def convert_to_df(collection):
    # Fetch documents (as a list of dicts)
    docs = list(collection.find())

    # Remove ObjectId if needed
    for doc in docs:
        doc["_id"] = str(doc["_id"])  # optional, to make it JSON serializable

    # Convert to DataFrame
    df = pd.DataFrame(docs)
    df["Date"] = pd.to_datetime(df["Date"])
    return df
    
def get_recent_txns():
    collection = get_email_collection()
    current_df = convert_to_df(collection)
    current_df = current_df.drop(columns=['_id'])
    #current_df['Category'] = ""
    #current_df['Subscription'] = ""
    #current_df['Subcategory'] = ""
    return current_df

def get_recent_txns_mariadb():
    """Return recent credit notifications from MariaDB as a DataFrame.

    Mirrors `get_recent_txns()` but reads from the SQL table `credit_notifications`.
    Columns are normalized to match the Mongo-based schema: Date, Description, Amount, Account,
    Category, Subscription, Subcategory.
    """
    df = get_df(
        "credit_notifications",
        engine=_get_engine(),
        ttl=60,
        cols="Date, Description, Amount, Account, Category, Subscription, Subcategory",
        parse_dates=["Date"],
    )
    if df is None or df.empty:
        return pd.DataFrame(columns=[
            "Date", "Description", "Amount", "Account", "Category", "Subscription", "Subcategory"
        ])
    return df

def get_cutoff_date(interval: Interval, month: int, year: int):
    today = datetime.today()
    if interval == Interval.daily:
        if 1 <= month <= 12:
            cutoff_begin_date = datetime(year, month, 1)
            month_end_date = calendar.monthrange(year, month)[1]
            cutoff_end_date = datetime(year, month, month_end_date)
        else:
            cutoff_begin_date = today - timedelta(days=1)
            cutoff_end_date = today
    elif interval == Interval.monthly:
        if 1 <= month <= 12:
            cutoff_begin_date = datetime(year, month, 1)
            month_end_date = calendar.monthrange(year, month)[1]
            cutoff_end_date = datetime(year, month, month_end_date)
        else:
            cutoff_begin_date = today - timedelta(days=30)
            cutoff_end_date = today
    elif interval == Interval.yearly:
        # month = 0 => last year (365 days)
        # month 0 and less than 13 => 1/1/year to 12/31/year or 1/1/year to current date if current year
        if 1 <= month <= 12:
            cutoff_begin_date = datetime(year, 1, 1)
            cutoff_end_date = datetime(year, 12, 31)
        else:
            cutoff_begin_date = today - timedelta(days=365)
            cutoff_end_date = datetime.now()
    else:
        raise RouteError(400, f"Unsupported interval: {interval}")
    return cutoff_begin_date, cutoff_end_date
        
def convert_objectid(doc):
    doc["_id"] = str(doc["_id"])
    return doc

def get_credit_notifications_sql(credit):
    """Populate st.session_state.unbilled_txns from MariaDB instead of MongoDB.

    Mirrors get_credit_notifications() but reads from the `emails` table via
    SQLAlchemy engine using the cached get_df helper. Filters to only rows with
    Date greater than the max Date in the current credit DataFrame.
    """
    df2 = pd.DataFrame()

    max_date = pd.to_datetime(credit['Date'].max(), errors='coerce')
    try:
        df2 = get_df("credit_notifications", engine=_get_engine(), ttl=60, parse_dates=["Date"])  # expects columns incl. Date
    except Exception:
        pass

    if df2.empty:
        return pd.DataFrame()

    df2['Date'] = pd.to_datetime(df2['Date'], errors='coerce')
    df2 = df2[df2['Date'] > max_date]
    return df2

def get_category(
    description: str = "",
    app: Any = None,
    credit_df: Optional[pd.DataFrame] = None,
) -> Dict[str, str]:
    category = ""
    subscription = ""
    subcategory = ""
    df = _get_credit_base_df(app=app, credit_df=credit_df)

    df = safe_concat(df, get_credit_notifications_sql(df))

    clean_description = _cleanup_fidelity_description(unquote_plus(description))
    df = df[df["Description"].str.split().str[0] == re.split(r'[ .]', clean_description)[0]]
    if not df.empty:
        category = df['Category'].iloc[-1]
        if pd.isna(df['Subscription'].iloc[-1]):
            subscription = ""
        else:
            subscription = df['Subscription'].iloc[-1]
        subcategory = df['Subcategory'].iloc[-1]
    if category == "":
        subcategory = get_category_by_desc(clean_description)
        category = map_category(subcategory)
    return {"description": clean_description, "category": category, "subscription": subscription, "subcategory": subcategory}

def get_last_expense() -> Dict[str, Any]:
    current_df = get_recent_txns_mariadb()
    if current_df.empty:
        return {}
    date_series = current_df["Date"]
    if date_series.notna().any():
        current_df = current_df.loc[[date_series.idxmax()]]
    else:
        return {}
    return current_df[['Description','Date','Amount']].to_dict(orient="records")[0]

def get_annual_expenses(
    category: Optional[str] = "all",
    app: Any = None,
    credit_df: Optional[pd.DataFrame] = None,
) -> List[Dict[str, Any]]:
    current_df = get_recent_txns_mariadb()
    df = _get_credit_base_df(app=app, credit_df=credit_df)
    df = safe_concat(df, get_credit_notifications_sql(df))
    df = safe_concat(df, current_df)
    if category != 'all':
        df = df[df['Category'] == category].copy()
    df = df[(df['Category'] != 'Education') & (df['Category'] != 'Debt Payments') & (df['Category'] != 'Tax') ]
    if df.empty:
        return []
    df['Year'] = df['Date'].dt.year
    grouped = df.groupby(['Year', 'Category'])['Amount'].sum().reset_index()

    # Deleteme
    #grouped_df = pd.DataFrame(grouped.to_dict(orient="records"))
    #total_grouped = grouped_df.groupby('Year', as_index=False)['Amount'].sum()

    return grouped.to_dict(orient="records")

def get_monthly_expenses(
    app: Any = None,
    credit_df: Optional[pd.DataFrame] = None,
) -> List[Dict[str, Any]]:
    current_df = get_recent_txns_mariadb()
    df = _get_credit_base_df(app=app, credit_df=credit_df)
    df = safe_concat(df, get_credit_notifications_sql(df))
    df = safe_concat(df, current_df)

    df = df[df['Category'] != 'Education']
    df['Date'] = pd.to_datetime(df['Date'])
    df['YearMonth'] = df['Date'].dt.to_period('M').dt.to_timestamp()

    # Group by YearMonth and Category, summing the amounts:
    agg_df = df.groupby(['YearMonth', 'Category'], as_index=False)['Amount'].sum()
    return agg_df.to_dict(orient="records")
    
def get_category_mean(
    app: Any = None,
    credit_df: Optional[pd.DataFrame] = None,
) -> List[Dict[str, Any]]:
    current_df = get_recent_txns_mariadb()
    df = _get_credit_base_df(app=app, credit_df=credit_df)
    df = safe_concat(df, get_credit_notifications_sql(df))
    df = safe_concat(df, current_df)
    # Ensure Date is a datetime if needed
    df['Date'] = pd.to_datetime(df['Date'])

    # Aggregate the data by expense Category
    agg_df = df.groupby('Category').agg(
        total_amount=('Amount', 'sum'),
        transaction_count=('Amount', 'count'),
        average_amount=('Amount', 'mean')
    ).reset_index()
    return agg_df.to_dict(orient="records")

def list_merchants(
    app: Any = None,
    credit_df: Optional[pd.DataFrame] = None,
) -> List[str]:
    current_df = get_recent_txns_mariadb()
    df = _get_credit_base_df(app=app, credit_df=credit_df)
    df = safe_concat(df, get_credit_notifications_sql(df))
    df = safe_concat(df, current_df)
    descriptions = df['Description'].dropna().unique().tolist()
    return descriptions

def get_merchant_total(
    merchant: str = "None",
    interval: Interval = Interval.yearly,
    month: Optional[int] = 0,
    year: Optional[str] = "all",
    app: Any = None,
    credit_df: Optional[pd.DataFrame] = None,
) -> List[Dict[str, Any]]:
    if year == "all":
        cutoff_begin_date, cutoff_end_date = get_cutoff_date(interval, 1, int(STATEMENT_START_DATE[:4]))
        cutoff_end_date = datetime.now()
    else:
        cutoff_begin_date, cutoff_end_date = get_cutoff_date(interval, month, int(year))
    current_df = get_recent_txns_mariadb()
    df = _get_credit_base_df(app=app, credit_df=credit_df)
    df = safe_concat(df, get_credit_notifications_sql(df))
    df = safe_concat(df, current_df)
    result_df = df[df['Description'].str.contains(merchant, case=False, na=False)]
    result_df = result_df[(result_df["Date"] >= cutoff_begin_date) & (result_df["Date"] <= cutoff_end_date)]
    result_df = result_df.fillna(0.0)
    if result_df.empty:
        return []
    result_df['Year'] = result_df['Date'].dt.year
    annual_amount = result_df.groupby('Year', as_index=False)['Amount'].sum()
    #if merchant:
    #    result_df = df[df['Description'] == merchant].copy()
    return annual_amount.to_dict(orient="records")

def get_category_total(
    interval: Interval = Interval.yearly,
    category: Optional[str] = "",
    month: Optional[int] = 0,
    year: Optional[str] = "all",
    app: Any = None,
    credit_df: Optional[pd.DataFrame] = None,
) -> List[Dict[str, Any]]:
    if year == "all":
        cutoff_begin_date, cutoff_end_date = get_cutoff_date(interval, 1, int(STATEMENT_START_DATE[:4]))
        cutoff_end_date = datetime.now()
    else:
        cutoff_begin_date, cutoff_end_date = get_cutoff_date(interval, month, int(year))
    current_df = get_recent_txns_mariadb()
    df = _get_credit_base_df(app=app, credit_df=credit_df)
    df = safe_concat(df, get_credit_notifications_sql(df))
    df = safe_concat(df, current_df)
    df = df[(df["Date"] >= cutoff_begin_date) & (df["Date"] <= cutoff_end_date)]
    if category != "":
        df = df[df['Category'] == category]
    grouped = df.groupby(['Category'])['Amount'].sum().reset_index()
    return grouped.to_dict(orient="records")

def get_txns(
    interval: Interval,
    creditor: Broker = Broker.fidelity,
    email_provider: EmailProvider = None,
):
    if email_provider is None:
        raise ValueError("email_provider is required")
    days = 0
    txns = []
    if creditor == 'fidelity':
        sender = FIDELITY_VISA_EMAIL
        subject = f'"{FIDELITY_VISA_EMAIL_SUBJECT}"'
    else:
        raise RouteError(400, f"Unsupported creditor: {creditor}")
    if interval == Interval.monthly:
        days = 30
    email_uids = fetch_email_ids(days=days, unread=True, sender=sender, subject=subject, email_provider=email_provider)
    #logging.info(email_uids)
    for email_uid in email_uids['uid']:
        txn = get_credit_txn(email_uid)
        txns.append(txn)
    return txns

def update_credit_df(
    creditor: Broker,
    email_provider: EmailProvider,
    user: User | str,
    app: Any = None,
    credit_df: Optional[pd.DataFrame] = None,
) -> Dict[str, str]:
    user = _require_user(user)
    txns = get_txns(Interval.monthly, creditor, email_provider)
    if txns:
        df = pd.DataFrame(txns)
        df = df.rename(columns={"amount": "Amount",
                                "description": "Description",
                                "datetime": "Date"})
        df['Account'] = df['account_last4'].apply(get_account_info)
        df['user_id'] = user.id
        period = pd.to_datetime(df["Date"]).dt.to_period("M").dt.to_timestamp("D", "start").dt.date
        df["period_ym"] = period
        #df['Date'] = pd.to_datetime(df['Date'], errors='coerce') #.dt.strftime('%Y-%m-%d')

        inserted = store_notifications_mariadb(
            df[['Date', 'Description', 'Amount', 'Account', 'user_id', 'period_ym']],
            app=app,
            credit_df=credit_df,
        )
        return {"message": f"Inserted {inserted} notifications"}
    else:
        return {"message": "No transactions found"}
