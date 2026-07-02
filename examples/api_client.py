from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import requests

if __package__ in (None, ""):
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

import keyring


def _raise_with_api_details(response: requests.Response) -> None:
    if response.ok:
        return

    try:
        payload = response.json()
    except ValueError:
        detail = response.text.strip()
    else:
        if isinstance(payload, dict):
            detail = payload.get("detail") or payload
        else:
            detail = payload

    print(f"API error {response.status_code}: {detail}")
    response.raise_for_status()


def main() -> None:
    base_url = keyring.get_password("etl","FINANCE_ETL_API_URL").rstrip("/") or os.environ.get("FINANCE_ETL_API_URL").rstrip("/")
    api_token = keyring.get_password("etl","FINANCE_ETL_API_TOKEN") or os.environ.get("FINANCE_ETL_API_TOKEN")
    portfolio_id = keyring.get_password("etl","FINANCE_ETL_PORTFOLIO_ID") or os.environ.get("FINANCE_ETL_PORTFOLIO_ID")
    user = keyring.get_password("etl","FINANCE_ETL_USER") or os.environ.get("FINANCE_ETL_USER")
    folder_path = False #keyring.get_password("etl","WEBDAV_POLL_PATH") or os.environ.get("WEBDAV_POLL_PATH")
    recursive = keyring.get_password("etl","IMPORT_RECURSIVE") == "1" or os.environ.get("IMPORT_RECURSIVE") == "1"

    webdav_host = keyring.get_password("etl","WEBDAV_HOST") or os.environ.get("WEBDAV_HOST")
    webdav_user = keyring.get_password("etl","WEBDAV_USER") or os.environ.get("WEBDAV_USER")
    webdav_password = keyring.get_password("etl","WEBDAV_PASSWORD") or os.environ.get("WEBDAV_PASSWORD")
    webdav_path = keyring.get_password("etl","WEBDAV_PATH") or os.environ.get("WEBDAV_PATH")

    if not folder_path and not (webdav_host and webdav_user and webdav_password and webdav_path):
        raise RuntimeError(
            "Set WEBDAV_POLL_PATH for a mounted folder, or set WEBDAV_HOST, WEBDAV_USER, "
            "WEBDAV_PASSWORD, and WEBDAV_PATH for direct WebDAV import."
        )

    headers = {}
    if api_token:
        headers["X-API-Token"] = api_token

    if folder_path:
        payload = {
            "user": user,
            "folder": {"path": folder_path, "recursive": recursive},
        }
    else:
        payload = {
            "user": user,
            "webdav": {
                "host": webdav_host,
                "user": webdav_user,
                "password": webdav_password,
                "path": webdav_path,
                "recursive": recursive,
            },
        }

    response = requests.post(
        f"{base_url}/portfolios/{portfolio_id}/imports",
        json=payload,
        headers=headers,
        timeout=30,
    )
    _raise_with_api_details(response)
    job = response.json()

    print("created import job:", job["id"])
    print("status:", job["status"])
    print("progress:", job["progress"])

    while job["status"] in {"pending", "processing"}:
        time.sleep(2)
        status_response = requests.get(
            f"{base_url}/portfolios/{portfolio_id}/imports/{job['id']}",
            params={"user": user},
            headers=headers,
            timeout=30,
        )
        _raise_with_api_details(status_response)
        job = status_response.json()
        print(
            "status:",
            job["status"],
            "progress:",
            job["progress"],
            "processed:",
            f"{job['processed_files']}/{job['total_files']}",
        )

    if job.get("error"):
        print("error:", f"{job['error']['code']}: {job['error']['message']}")
    if job.get("result"):
        print("result:", job["result"])


if __name__ == "__main__":
    main()
