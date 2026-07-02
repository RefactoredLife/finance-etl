# finance-etl

Personal finance ETL utilities for importing brokerage and credit-card statements, extracting transactions and balances, and loading normalized data into downstream storage.

The repository is centered around PDF statement ingestion. Statement files are detected, routed to a processor, normalized into tabular data, and then written to CSVs and/or MariaDB depending on the processor involved.

The project is structured as a standalone Python package rooted at `app/`. Consumers should import modules as `app.*` from the repository root without needing `PYTHONPATH=app`.

## Happy path

If you want to run the import API and trigger a WebDAV import quickly:

1. Create and activate a virtual environment.
2. Install the project into it with `pip install -e .`.
3. Set `SECRET_CACHE_BASE_URL`.
4. Define the remaining ETL config and secrets in Vaultwarden cache and/or environment variables.
5. Start the API server.
6. Trigger an import with the example client or a REST request.

Start the API:

```bash
export FINANCE_ETL_API_TOKEN=change-me
uvicorn app.portfolios_api:app --host 0.0.0.0 --port 8000
```

Trigger a direct WebDAV import:

```bash
export FINANCE_ETL_API_URL=http://127.0.0.1:8000
export FINANCE_ETL_API_TOKEN=change-me
export FINANCE_ETL_PORTFOLIO_ID=demo
export FINANCE_ETL_USER=alice@example.com
export WEBDAV_HOST=https://webdav.example.com/remote.php/webdav
export WEBDAV_USER=alice
export WEBDAV_PASSWORD=app-password
export WEBDAV_PATH=/Statements/2026
export IMPORT_RECURSIVE=0
python3 examples/hello_world_api_client.py
```

Upload PDFs directly from a local drive:

```bash
curl -X POST \
  "http://127.0.0.1:8000/portfolios/demo/imports/upload" \
  -H "X-API-Token: change-me" \
  -F "user=alice@example.com" \
  -F "files=@/path/to/statement-1.pdf;type=application/pdf" \
  -F "files=@/path/to/statement-2.pdf;type=application/pdf"
```

Docker build and run:

```bash
docker build -t finance-etl .
docker run --rm -p 8000:8000 \
  -e SECRET_CACHE_BASE_URL=http://vaultwarden-cache:8080 \
  -e FINANCE_ETL_API_TOKEN=change-me \
  --name finance-etl \
  finance-etl
```

Docker Compose:

```bash
export SECRET_CACHE_BASE_URL=http://vaultwarden-cache:8080
export FINANCE_ETL_API_TOKEN=change-me
export HOST_WEBDAV_PATH=/host/webdav
docker compose up --build
```

The Compose setup uses Docker's `loki` logging driver and expects the Docker Loki logging plugin to be installed on the host before you start the stack.

## Observability

The import API can now emit three useful debugging signals for failed imports:

- structured JSON logs with `import_id`, `portfolio_id`, `user_id`, `source_type`, and `source_summary`
- Prometheus metrics at `GET /metrics`
- OpenTelemetry traces for FastAPI requests, WebDAV HTTP calls, and import worker spans

When an import fails, the stored job error now includes extra context such as the failure `stage`, failing `file_path`, and `exception_type` when available. That makes `GET /portfolios/{portfolio_id}/imports/{import_id}` much more useful during support calls.

### Metrics

Prometheus can scrape `GET /metrics` from the API process. The endpoint includes counters and histograms such as:

- `finance_etl_import_jobs_created_total`
- `finance_etl_import_jobs_finished_total`
- `finance_etl_import_job_failures_total`
- `finance_etl_import_job_duration_seconds`
- `finance_etl_import_files_processed_total`

These metrics intentionally avoid high-cardinality labels like `import_id`; use logs and traces for per-job debugging.

### Traces

To export traces to Tempo over OTLP HTTP, set the usual OTEL environment variables before starting the API:

```bash
export OTEL_SERVICE_NAME=finance-etl
export OTEL_EXPORTER_OTLP_ENDPOINT=http://tempo:4318/v1/traces
```

The service will instrument inbound FastAPI requests, outbound `requests` calls, and import-worker spans. Import-specific attributes are attached to spans so you can search Tempo using the import id from the customer.

### Logs

Logs are emitted as JSON to stdout. For a failed import id, search Loki by `import_id="<the-id>"` to quickly find:

- import creation
- source resolution
- file save
- file processing
- terminal failure with error code and contextual fields

### Grafana Cheat Sheet

Use these Loki queries when a customer calls with a failed import id.

#### Find every log line for one import

```logql
{service="finance-etl"} | json | import_id="imp_1234567890abcd"
```

#### Show only failure logs for one import

```logql
{service="finance-etl"} | json | import_id="imp_1234567890abcd" | event="import.job.failed"
```

#### Show exceptions for one import

```logql
{service="finance-etl"} | json | import_id="imp_1234567890abcd" | exception=~".+"
```

#### Show recent failed imports with error codes

```logql
{service="finance-etl"} | json | event="import.job.failed" | line_format "{{.timestamp}} import_id={{.import_id}} source_type={{.source_type}} error_code={{.error.code}} stage={{.error.context.stage}} file={{.error.context.file_name}} message={{.error.message}}"
```

If your Loki labels use different names, swap `service="finance-etl"` for whatever label your log pipeline attaches to this service.

### Dashboard Panels

These PromQL queries are a good compact starter dashboard for import health.

#### ETL errors overview

Panel type: Stat

Use this when you want a single red/green signal for whether any ETL imports have failed in the selected Grafana time range.

```promql
sum(
  increase(finance_etl_import_job_failures_total[$__range])
)
```

Recommended panel settings:

- Unit: `none`
- Calculation: `Last`
- Thresholds: green at `0`, red above `0`
- Title: `ETL Errors`

#### Failed imports by error code

Panel type: Time series or bar chart

```promql
sum by (error_code) (
  increase(finance_etl_import_job_failures_total[$__range])
)
```

Optional split by stage too:

```promql
sum by (error_code, stage) (
  increase(finance_etl_import_job_failures_total[$__range])
)
```

#### P95 import duration

Panel type: Time series

```promql
histogram_quantile(
  0.95,
  sum by (le) (
    rate(finance_etl_import_job_duration_seconds_bucket[$__rate_interval])
  )
)
```

Optional split by terminal status:

```promql
histogram_quantile(
  0.95,
  sum by (le, status) (
    rate(finance_etl_import_job_duration_seconds_bucket[$__rate_interval])
  )
)
```

#### Failure count by source type

Panel type: Time series or stacked bar chart

```promql
sum by (source_type) (
  increase(finance_etl_import_job_failures_total[$__range])
)
```

### Suggested Panel Set

For a small dashboard, use these five panels:

1. `ETL Errors`
   Query:

   ```promql
   sum(
     increase(finance_etl_import_job_failures_total[$__range])
   )
   ```

2. `Failed Imports by Error Code`
   Query:

   ```promql
   sum by (error_code) (
     increase(finance_etl_import_job_failures_total[$__range])
   )
   ```

3. `P95 Import Duration`
   Query:

   ```promql
   histogram_quantile(
     0.95,
     sum by (le) (
       rate(finance_etl_import_job_duration_seconds_bucket[$__rate_interval])
     )
   )
   ```

4. `Failures by Source Type`
   Query:

   ```promql
   sum by (source_type) (
     increase(finance_etl_import_job_failures_total[$__range])
   )
   ```

5. `Recent Failed Import Logs`
   Query:

   ```logql
   {service="finance-etl"} | json | event="import.job.failed"
   ```

For fast debugging, pair the dashboard with a Grafana variable named `import_id` and a Loki panel query like:

```logql
{service="finance-etl"} | json | import_id="$import_id"
```

### Support Dashboard

A ready-to-import Grafana dashboard for customer-call debugging and proactive ETL monitoring lives at `grafana/dashboards/finance-etl-support-dashboard.json`.

It includes:

- top-level stats for ETL errors, failure rate, failed jobs, and p95 import duration
- failure trend panels by `error_code` and `stage`
- a failure breakdown table by `error_code`, `stage`, and `source_type`
- Loki log panels filtered by `import_id`, `portfolio_id`, `user_id`, and `source_type`

When importing the dashboard, point the datasource selectors at your existing Prometheus and Loki datasources. The text filters default to `.*`, which means "show everything" until you paste a specific customer or import identifier.

## What is in this repo

- `app/portfolios.py`: import-job workflow for uploaded PDF statements, including in-memory or Redis-backed job state.
- `app/portfolios_api.py`: FastAPI REST wrapper for triggering folder or direct WebDAV imports from another VM.
- `app/credit.py`: legacy credit-import and reporting helpers retained for compatibility; this module is import-safe in standalone mode and initializes external services lazily.
- `app/processors/Statement.py`: dispatcher that routes a PDF to the correct processor.
- `app/processors/StatementFactory.py`: PDF signature detection.
- `app/processors/`: broker and card-specific parsers such as Fidelity, TD Waterhouse, Chase Visa, and Fidelity Visa.
- `app/common/config.py`: environment and `project.toml`-driven configuration.
- `app/common/db.py`: lazy MariaDB engine construction shared by the parser stack.
- `app/common/ledger.py`: MariaDB-backed accounting ledger helpers for balanced debit/credit entries.
- `app/db/mongo.py`: lazy MongoDB helpers.
- `app/project.toml`: local project paths, filenames, headers, and statement date defaults.
- `tests/test_portfolios.py`: unit tests for the import entrypoints in `app/portfolios.py`.
- `tests/test_package_imports.py`: integration test that imports the real package modules without path hacks.

## Supported statement detection

`StatementFactory` currently recognizes these PDF signatures:

- Fidelity brokerage statements
- Fidelity Rewards Visa statements
- Chase Amazon Visa statements
- TD Waterhouse Roth IRA statements
- TD Waterhouse Traditional IRA statements
- TD Waterhouse brokerage statements

If a PDF does not match one of these signatures, import processing will fail with an unknown statement-type error.

## Configuration

Two configuration layers are used together:

1. `app/project.toml`
2. Vaultwarden cache values and environment variables

`app/project.toml` defines local file locations and CSV/header metadata such as:

- statement PDF directory
- processed CSV output paths
- default statement filenames
- expected CSV headers
- credit-card parsing markers

Only one environment variable is required to be defined directly:

- `SECRET_CACHE_BASE_URL`

All other application settings can be defined in Vaultwarden cache and/or environment variables.

Important ETL configuration keys referenced in the code include:

- `VM_FINANCE_PATH`: base finance data path to use on the VM or non-container host.
- `DOCKER_FINANCE_PATH`: base finance data path to use when the app runs in a container.
- `MARIADB_HOST`: MariaDB server hostname or IP address.
- `MARIADB_PORT`: MariaDB server port, usually `3306`.
- `MARIADB_USER`: MariaDB username.
- `MARIADB_PASSWORD`: MariaDB password.
- `db_connection_string`: full SQLAlchemy connection string; if set, it overrides the individual MariaDB fields.
- `SECRET_CACHE_BASE_URL`: base URL for the Vaultwarden-backed secret cache service.
- `IMPORT_UPLOAD_DIR`: local directory where imported PDFs are copied before processing.
- `REDIS_URL`: Redis connection URL for persistent job state and optional queue support.
- `USE_RQ`: enables Redis Queue background workers when set to `1`.
- `FINANCE_ETL_API_TOKEN`: shared API token clients send as `X-API-Token`.
- `IMPORT_ALLOWED_ROOTS`: comma-separated local folder roots allowed for folder-based imports.
- `FINANCE_ETL_API_URL`: base URL of the import API used by the example client.
- `FINANCE_ETL_PORTFOLIO_ID`: portfolio id the example client sends with import requests.
- `FINANCE_ETL_USER`: user id associated with imports created by the example client.
- `WEBDAV_HOST`: WebDAV base URL, for example a Nextcloud or OpenCloud WebDAV endpoint.
- `WEBDAV_USER`: WebDAV username.
- `WEBDAV_PASSWORD`: WebDAV password or app token.
- `WEBDAV_PATH`: remote WebDAV folder path to scan for PDFs.
- `WEBDAV_POLL_PATH`: local mounted folder path used for folder-based imports or polling mode.
- `WEBDAV_POLL_USER`: user id associated with polling imports.
- `WEBDAV_POLL_PORTFOLIO_ID`: portfolio id associated with polling imports.
- `WEBDAV_POLL_INTERVAL_SECONDS`: polling interval in seconds. Defaults to `30` when unset.
- `WEBDAV_POLL_RECURSIVE`: when set to `1`, polling recurses into subdirectories.
- `IMPORT_RECURSIVE`: when set to `1`, folder and WebDAV imports recurse into subdirectories.

Configuration lookup is cache-first:

1. The code checks Vaultwarden cache first, using `SECRET_CACHE_BASE_URL`.
2. If a value is not defined there, it falls back to the corresponding environment variable.

Define the listed configuration values in Vaultwarden cache and/or environment variables. `SECRET_CACHE_BASE_URL` is the only variable that must be set explicitly so the app can locate the cache service.

Core ETL settings are typically read from `/etl/<ENV_VAR>`, while some legacy values still come from paths such as `/api/...`, `/google/...`, and `/mariadb/...`. When a cached secret is unavailable, the code falls back to the matching environment variable.

MariaDB and MongoDB clients are initialized lazily. Importing `app.portfolios`, `app.credit`, or the dispatcher stack should not attempt to connect to external services. Database configuration is only required once code paths that persist or query data are executed.

## Outputs

Based on `app/project.toml`, the ETL flow writes or expects processed data like:

- `processed/holdings.csv`
- `processed/cash.csv`
- `processed/credit.csv`
- `processed/sbs_dioi.csv`
- `processed/balances.csv`
- `processed/cashflow.csv`

Some processors also write to MariaDB tables.

The repo also includes a MariaDB `ledger` table for accounting entries. It is created lazily on first use and stores balanced debit/credit transaction lines keyed by `transaction_id`, `line_number`, `account_code`, `side`, and `amount`. Import workflow state remains separate from the accounting ledger.

Current ledger projection is additive only: existing `balances`, `cashflow`, `holdings`, and related tables are unchanged, while Fidelity and TD Waterhouse cashflow rows can also be posted into `ledger` as double-entry transactions.

## Running the code

There is not currently a single packaged CLI. The main import workflow is exposed as Python functions in `app/portfolios.py`:

- `create_import(...)`
- `get_status(...)`
- `list_imports(...)`
- `cancel_import(...)`
- `debug_import(...)`

`create_import(...)` supports three input styles:

- uploaded PDF files
- a mounted local folder path such as an SMB or WebDAV share available on disk
- a direct WebDAV source defined by host, user, password, and path

Single-file imports are processed immediately. Multi-file imports are processed in a background thread unless Redis + RQ are configured.

For cross-VM use, the repo also exposes a REST API in `app.portfolios_api`.

Example usage from another project:

```python
from app.portfolios import create_import, get_status
```

Example test run:

```bash
.venv/bin/python -m unittest discover -s tests
```

## REST API

`app.portfolios_api` exposes the import workflow over HTTP so a second VM can trigger imports on the VM that processes the statements.

The API supports both:

- JSON requests for mounted-folder or direct WebDAV imports at `POST /portfolios/{portfolio_id}/imports`
- multipart uploads for one or more local PDF files at `POST /portfolios/{portfolio_id}/imports/upload`

Start the API:

```bash
export FINANCE_ETL_API_TOKEN=change-me
export IMPORT_ALLOWED_ROOTS=/mnt/webdav,/srv/imports
uvicorn app.portfolios_api:app --host 0.0.0.0 --port 8000
```

Run the API in Docker:

```bash
docker build -t finance-etl .
docker run --rm -p 8000:8000 \
  -e SECRET_CACHE_BASE_URL=http://vaultwarden-cache:8080 \
  -e FINANCE_ETL_API_TOKEN=change-me \
  -e IMPORT_ALLOWED_ROOTS=/mnt/webdav,/srv/imports \
  --name finance-etl \
  finance-etl
```

The included [docker-compose.yml](${HOME}/services/finance-etl/docker-compose.yml:1) starts `finance-etl` plus Redis and bind-mounts `HOST_WEBDAV_PATH` into `/mnt/webdav` inside the container.

If you need local mounted-folder imports inside the container, bind-mount the folders and point `IMPORT_ALLOWED_ROOTS` at the in-container paths:

```bash
docker run --rm -p 8000:8000 \
  -v /host/webdav:/mnt/webdav \
  -e SECRET_CACHE_BASE_URL=http://vaultwarden-cache:8080 \
  -e IMPORT_ALLOWED_ROOTS=/mnt/webdav \
  --name finance-etl \
  finance-etl
```

Swagger and OpenAPI docs are available at:

- `http://<host>:8000/docs`
- `http://<host>:8000/redoc`

Available endpoints:

- `GET /healthz`
- `POST /portfolios/{portfolio_id}/imports`
- `GET /portfolios/{portfolio_id}/imports/{import_id}?user=...`
- `GET /portfolios/{portfolio_id}/imports?user=...`
- `POST /portfolios/{portfolio_id}/imports/{import_id}/cancel?user=...`

Example create-import request:

```bash
curl -X POST "http://importer-vm:8000/portfolios/demo/imports" \
  -H "Content-Type: application/json" \
  -H "X-API-Token: $FINANCE_ETL_API_TOKEN" \
  -d '{
    "user": "alice@example.com",
    "folder": {
      "path": "/mnt/webdav/alice/inbox",
      "recursive": false
    }
  }'
```

Example create-import request using direct WebDAV access:

```bash
curl -X POST "http://importer-vm:8000/portfolios/demo/imports" \
  -H "Content-Type: application/json" \
  -H "X-API-Token: $FINANCE_ETL_API_TOKEN" \
  -d '{
    "user": "alice@example.com",
    "webdav": {
      "host": "https://webdav.example.com/remote.php/webdav",
      "user": "alice",
      "password": "app-password",
      "path": "/Statements/2026",
      "recursive": false
    }
  }'
```

Security notes:

- If `FINANCE_ETL_API_TOKEN` is set, callers must send it as `X-API-Token`.
- If `IMPORT_ALLOWED_ROOTS` is set, folder imports are restricted to those comma-separated base directories.
- The API supports both local-folder imports and direct WebDAV imports.
- Some WebDAV servers reject recursive `PROPFIND`. Start with `recursive: false` or `IMPORT_RECURSIVE=0` and only enable recursion when needed.

Remote client example:

```bash
export FINANCE_ETL_API_URL=http://importer-vm:8000
export FINANCE_ETL_API_TOKEN=change-me
export FINANCE_ETL_PORTFOLIO_ID=demo
export FINANCE_ETL_USER=alice@example.com
export WEBDAV_POLL_PATH=/mnt/webdav/alice/inbox
python3 examples/hello_world_api_client.py
```

Direct WebDAV polling example:

```bash
export WEBDAV_POLL_USER=alice@example.com
export WEBDAV_POLL_PORTFOLIO_ID=demo
export WEBDAV_POLL_INTERVAL_SECONDS=30
export WEBDAV_POLL_RECURSIVE=0
export WEBDAV_HOST=https://webdav.example.com/remote.php/webdav
export WEBDAV_USER=alice
export WEBDAV_PASSWORD=app-password
export WEBDAV_PATH=/Statements/2026
python3 app/portfolios.py
```

Direct WebDAV example client mode:

```bash
export FINANCE_ETL_API_URL=http://importer-vm:8000
export FINANCE_ETL_API_TOKEN=change-me
export FINANCE_ETL_PORTFOLIO_ID=demo
export FINANCE_ETL_USER=alice@example.com
export WEBDAV_HOST=https://webdav.example.com/remote.php/webdav
export WEBDAV_USER=alice
export WEBDAV_PASSWORD=app-password
export WEBDAV_PATH=/Statements/2026
export IMPORT_RECURSIVE=0
python3 examples/hello_world_api_client.py
```

The example client reads `FINANCE_ETL_*` and `WEBDAV_*` values via `keyring.get_password("etl",...)` first and falls back to environment variables.

## Development notes

- `.gitignore` excludes `.env`, `.venv/`, and `.codex`.
- Intra-project imports should use the package path (`app.*`) so downstream consumers can import from the repo root without custom path setup.
- `app/common/db.py` is the shared entrypoint for MariaDB engine creation; avoid constructing SQLAlchemy engines at module import time in individual processors.
- The automated coverage now includes both import entrypoint tests and a package import integration test for the standalone-library contract.

## Quick start

1. Create and activate a virtual environment.
2. Install the dependencies needed by the processors you plan to use.
3. Add a `.env` file with database, path, and secret configuration.
4. Review `app/project.toml` and adjust file paths for your machine.
5. Run the test suite to verify the local environment.
6. Call the import functions in `app/portfolios.py` from your app or a small driver script.
