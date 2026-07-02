from __future__ import annotations

import json
import os
from datetime import date, datetime
from hashlib import sha256
from typing import Any

import pandas as pd
from sqlalchemy import Engine, text


LEDGER_EVENT_TYPE_SECURITIES_TRANSFERRED_IN = "securities_transferred_in"
LEDGER_EVENT_TYPE_SECURITIES_TRANSFERRED_OUT = "securities_transferred_out"
LEDGER_EVENT_TYPE_SECURITIES_BOUGHT_SOLD = "securities_bought_sold"
LEDGER_EVENT_TYPE_DIVIDENDS_INTEREST_OTHER_INCOME = "dividends_interest_other_income"
LEDGER_EVENT_TYPE_OTHER_ACTIVITY_IN = "other_activity_in"
LEDGER_EVENT_TYPE_OTHER_ACTIVITY_OUT = "other_activity_out"
LEDGER_EVENT_TYPE_DEPOSIT = "deposit"
LEDGER_EVENT_TYPE_WITHDRAWAL = "withdrawal"
LEDGER_EVENT_TYPE_CONTRIBUTION = "contribution"
LEDGER_EVENT_TYPE_DISTRIBUTION = "distribution"
LEDGER_EVENT_TYPE_TRANSFER_BETWEEN_FIDELITY_ACCOUNTS = "transfer_between_fidelity_accounts"
LEDGER_EVENT_TYPE_EXCHANGE_IN = "exchange_in"
LEDGER_EVENT_TYPE_EXCHANGE_OUT = "exchange_out"
LEDGER_EVENT_TYPE_BILL_PAYMENT = "bill_payment"
LEDGER_EVENT_TYPE_DEBIT_CARD_ACTIVITY = "debit_card_activity"
LEDGER_EVENT_TYPE_FEE_CHARGE = "fee_charge"
LEDGER_EVENT_TYPE_CHECKING_ACTIVITY = "checking_activity"
LEDGER_EVENT_TYPE_TAX_WITHHELD = "tax_withheld"
LEDGER_EVENT_TYPE_MARGIN_INTEREST = "margin_interest"

_LEDGER_SECTION_EVENT_TYPES = {
    "Securities Transferred In": LEDGER_EVENT_TYPE_SECURITIES_TRANSFERRED_IN,
    "Securities Transferred Out": LEDGER_EVENT_TYPE_SECURITIES_TRANSFERRED_OUT,
    "Securities Bought & Sold": LEDGER_EVENT_TYPE_SECURITIES_BOUGHT_SOLD,
    "Dividends, Interest & Other Income": LEDGER_EVENT_TYPE_DIVIDENDS_INTEREST_OTHER_INCOME,
    "Other Activity In": LEDGER_EVENT_TYPE_OTHER_ACTIVITY_IN,
    "Other Activity Out": LEDGER_EVENT_TYPE_OTHER_ACTIVITY_OUT,
    "Deposits": LEDGER_EVENT_TYPE_DEPOSIT,
    "Withdrawals": LEDGER_EVENT_TYPE_WITHDRAWAL,
    "Contributions": LEDGER_EVENT_TYPE_CONTRIBUTION,
    "Distributions": LEDGER_EVENT_TYPE_DISTRIBUTION,
    "Transfers Between Fidelity Accounts": LEDGER_EVENT_TYPE_TRANSFER_BETWEEN_FIDELITY_ACCOUNTS,
    "Exchanges In": LEDGER_EVENT_TYPE_EXCHANGE_IN,
    "Exchanges Out": LEDGER_EVENT_TYPE_EXCHANGE_OUT,
    "Bill Payments": LEDGER_EVENT_TYPE_BILL_PAYMENT,
    "Debit Card Activity": LEDGER_EVENT_TYPE_DEBIT_CARD_ACTIVITY,
    "Fees and Charges": LEDGER_EVENT_TYPE_FEE_CHARGE,
    "Checking Activity": LEDGER_EVENT_TYPE_CHECKING_ACTIVITY,
    "Taxes Withheld": LEDGER_EVENT_TYPE_TAX_WITHHELD,
    "Margin Interest": LEDGER_EVENT_TYPE_MARGIN_INTEREST,
}

_CREATE_LEDGER_TABLE_SQL = text(
    """
    CREATE TABLE IF NOT EXISTS ledger (
        event_id CHAR(64) NOT NULL,
        user_id VARCHAR(255) NOT NULL,
        event_type VARCHAR(128) NOT NULL,
        event_date DATE NULL,
        account VARCHAR(255) NULL,
        security_name VARCHAR(512) NULL,
        cusip VARCHAR(128) NULL,
        quantity DOUBLE NULL,
        price DOUBLE NULL,
        amount DOUBLE NULL,
        source_name VARCHAR(512) NULL,
        source_period_begin_date DATE NULL,
        source_period_end_date DATE NULL,
        payload JSON NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (event_id),
        KEY idx_ledger_user_event_date (user_id, event_date),
        KEY idx_ledger_event_type (event_type)
    )
    """
)

_INSERT_LEDGER_EVENT_SQL = text(
    """
    INSERT IGNORE INTO ledger (
        event_id,
        user_id,
        event_type,
        event_date,
        account,
        security_name,
        cusip,
        quantity,
        price,
        amount,
        source_name,
        source_period_begin_date,
        source_period_end_date,
        payload
    )
    VALUES (
        :event_id,
        :user_id,
        :event_type,
        :event_date,
        :account,
        :security_name,
        :cusip,
        :quantity,
        :price,
        :amount,
        :source_name,
        :source_period_begin_date,
        :source_period_end_date,
        :payload
    )
    """
)


def ensure_ledger_table(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(_CREATE_LEDGER_TABLE_SQL)


def securities_transferred_in_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Securities Transferred In": LEDGER_EVENT_TYPE_SECURITIES_TRANSFERRED_IN},
    )


def securities_transferred_out_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Securities Transferred Out": LEDGER_EVENT_TYPE_SECURITIES_TRANSFERRED_OUT},
    )


def securities_bought_sold_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Securities Bought & Sold": LEDGER_EVENT_TYPE_SECURITIES_BOUGHT_SOLD},
    )


def dividends_interest_other_income_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={
            "Dividends, Interest & Other Income": LEDGER_EVENT_TYPE_DIVIDENDS_INTEREST_OTHER_INCOME
        },
    )


def other_activity_in_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Other Activity In": LEDGER_EVENT_TYPE_OTHER_ACTIVITY_IN},
    )


def other_activity_out_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Other Activity Out": LEDGER_EVENT_TYPE_OTHER_ACTIVITY_OUT},
    )


def deposit_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Deposits": LEDGER_EVENT_TYPE_DEPOSIT},
    )


def withdrawal_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Withdrawals": LEDGER_EVENT_TYPE_WITHDRAWAL},
    )


def contribution_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Contributions": LEDGER_EVENT_TYPE_CONTRIBUTION},
    )


def distribution_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Distributions": LEDGER_EVENT_TYPE_DISTRIBUTION},
    )


def transfer_between_fidelity_accounts_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={
            "Transfers Between Fidelity Accounts": LEDGER_EVENT_TYPE_TRANSFER_BETWEEN_FIDELITY_ACCOUNTS
        },
    )


def exchange_in_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Exchanges In": LEDGER_EVENT_TYPE_EXCHANGE_IN},
    )


def exchange_out_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Exchanges Out": LEDGER_EVENT_TYPE_EXCHANGE_OUT},
    )


def bill_payment_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Bill Payments": LEDGER_EVENT_TYPE_BILL_PAYMENT},
    )


def debit_card_activity_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Debit Card Activity": LEDGER_EVENT_TYPE_DEBIT_CARD_ACTIVITY},
    )


def fee_charge_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Fees and Charges": LEDGER_EVENT_TYPE_FEE_CHARGE},
    )


def checking_activity_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Checking Activity": LEDGER_EVENT_TYPE_CHECKING_ACTIVITY},
    )


def tax_withheld_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Taxes Withheld": LEDGER_EVENT_TYPE_TAX_WITHHELD},
    )


def margin_interest_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types={"Margin Interest": LEDGER_EVENT_TYPE_MARGIN_INTEREST},
    )


def investment_ledger_events_from_pdf(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> list[dict[str, Any]]:
    return _events_from_pdf_sections(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
        section_event_types=_LEDGER_SECTION_EVENT_TYPES,
    )


def _events_from_pdf_sections(
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
    section_event_types: dict[str, str],
) -> list[dict[str, Any]]:
    source_name = os.path.basename(source_path) if source_path else None
    period_begin = getattr(pdf.portfolio, "period_begin_date", None)
    period_end = getattr(pdf.portfolio, "period_end_date", None)
    events: list[dict[str, Any]] = []

    for account in getattr(pdf, "accounts", []):
        activity = getattr(account, "activity", None)
        sections = getattr(activity, "sections", {})
        for section_name, event_type in section_event_types.items():
            section = sections.get(section_name)
            if section is None or section.df.empty:
                continue

            for row_number, row in section.df.reset_index(drop=True).iterrows():
                payload = {
                    "source_section": section_name,
                    "source_row_number": int(row_number),
                    "description": _row_description(row),
                    "raw": _json_ready(row.to_dict()),
                }
                event = {
                    "user_id": user_id,
                    "event_type": event_type,
                    "event_date": _row_event_date(row),
                    "account": _clean_string(getattr(account, "name", None)),
                    "security_name": _row_security_name(row),
                    "cusip": _clean_string(row.get("Symbol/CUSIP")),
                    "quantity": _clean_number(row.get("Quantity")),
                    "price": _clean_number(row.get("Price")),
                    "amount": _row_amount(row),
                    "source_name": source_name,
                    "source_period_begin_date": _clean_date(period_begin),
                    "source_period_end_date": _clean_date(period_end),
                    "payload": payload,
                }
                event["event_id"] = _event_id(event)
                event["payload"] = json.dumps(event["payload"], sort_keys=True)
                events.append(event)

    return events


def append_investment_ledger_events(
    engine: Engine,
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> int:
    events = investment_ledger_events_from_pdf(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
    )
    if not events:
        return 0

    ensure_ledger_table(engine)
    with engine.begin() as conn:
        result = conn.execute(_INSERT_LEDGER_EVENT_SQL, events)
    return result.rowcount or 0


def append_securities_transferred_in_events(
    engine: Engine,
    *,
    user_id: str,
    pdf: Any,
    source_path: str | None,
) -> int:
    events = securities_transferred_in_events_from_pdf(
        user_id=user_id,
        pdf=pdf,
        source_path=source_path,
    )
    if not events:
        return 0

    ensure_ledger_table(engine)
    with engine.begin() as conn:
        result = conn.execute(_INSERT_LEDGER_EVENT_SQL, events)
    return result.rowcount or 0


def _event_id(event: dict[str, Any]) -> str:
    identity = {
        "user_id": event["user_id"],
        "event_type": event["event_type"],
        "event_date": _date_to_iso(event["event_date"]),
        "account": event["account"],
        "security_name": event["security_name"],
        "cusip": event["cusip"],
        "quantity": event["quantity"],
        "price": event["price"],
        "amount": event["amount"],
        "source_name": event["source_name"],
        "source_period_begin_date": _date_to_iso(event["source_period_begin_date"]),
        "source_period_end_date": _date_to_iso(event["source_period_end_date"]),
        "payload": event["payload"],
    }
    return sha256(json.dumps(identity, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _clean_date(value: Any) -> date | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, str):
        value = value.strip()
        if " - " in value:
            value = value.split(" - ")[-1].strip()
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.date()


def _row_event_date(row: pd.Series) -> date | None:
    return (
        _clean_date(row.get("Settlement_Date"))
        or _clean_date(row.get("Date"))
        or _clean_date(row.get("Post_Date"))
        or _clean_date(row.get("Trans._Date"))
        or _clean_date(row.get("Period"))
    )


def _row_description(row: pd.Series) -> str | None:
    return (
        _clean_string(row.get("Description"))
        or _clean_string(row.get("Payee"))
        or _clean_string(row.get("Location_Reference/Description"))
        or ("Margin Interest" if _clean_number(row.get("Interest_Paid")) is not None else None)
    )


def _row_security_name(row: pd.Series) -> str | None:
    return _clean_string(row.get("Security_Name")) or _clean_string(row.get("Security"))


def _row_amount(row: pd.Series) -> float | None:
    amount = _clean_number(row.get("Amount"))
    if amount is not None:
        return amount
    return _clean_number(row.get("Interest_Paid"))


def _clean_number(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = (
        str(value)
        .strip()
        .replace("$", "")
        .replace(",", "")
        .replace("f", "")
        .replace("t", "")
    )
    if cleaned in ("", "-"):
        return 0.0
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = f"-{cleaned[1:-1]}"
    numeric = pd.to_numeric(cleaned, errors="coerce")
    if pd.isna(numeric):
        return 0.0
    return float(numeric)


def _clean_string(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _json_ready(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_ready(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_ready(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if pd.isna(value):
        return None
    return value


def _date_to_iso(value: date | None) -> str | None:
    return value.isoformat() if value else None
