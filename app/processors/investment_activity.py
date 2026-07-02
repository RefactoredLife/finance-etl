from __future__ import annotations

import pandas as pd
from sqlalchemy import Engine, inspect, text

MAX_TICKER_LENGTH = 64
SBS_DIOI_NUMERIC_COLUMNS = ("Quantity", "Price", "Amount", "Total_Cost_Basis")


def _clean_ticker(value: object) -> str | None:
    if pd.isna(value):
        return None
    ticker = str(value).strip()
    if not ticker or len(ticker) > MAX_TICKER_LENGTH:
        return None
    return ticker


def enrich_sbs_dioi_tickers(
    sbs_dioi: pd.DataFrame,
    holdings_history: pd.DataFrame,
) -> pd.DataFrame:
    """Add Ticker where sbs_dioi.Security_Name appears in holdings_history.Description."""
    enriched = sbs_dioi.copy()
    enriched["Ticker"] = pd.NA

    required_sbs_columns = {"Security_Name"}
    required_holding_columns = {"Description", "Ticker"}
    if (
        enriched.empty
        or holdings_history.empty
        or not required_sbs_columns.issubset(enriched.columns)
        or not required_holding_columns.issubset(holdings_history.columns)
    ):
        return enriched

    holdings = holdings_history[["Description", "Ticker"]].copy()
    holdings["Ticker"] = holdings["Ticker"].apply(_clean_ticker)
    holdings = holdings.dropna(subset=["Description", "Ticker"])
    if holdings.empty:
        return enriched

    security_names = (
        enriched["Security_Name"]
        .dropna()
        .astype(str)
        .str.strip()
        .drop_duplicates()
    )
    ticker_by_security_name: dict[str, str] = {}
    for security_name in security_names:
        if not security_name:
            continue
        matching_tickers = holdings.loc[
            holdings["Description"].astype(str).str.contains(security_name, case=False, regex=False, na=False),
            "Ticker",
        ]
        if not matching_tickers.empty:
            ticker_by_security_name[security_name.casefold()] = matching_tickers.iloc[0]

    enriched["Ticker"] = (
        enriched["Security_Name"]
        .astype("string")
        .str.strip()
        .str.casefold()
        .map(ticker_by_security_name)
    )
    return enriched


def normalize_sbs_dioi_numeric_columns(sbs_dioi: pd.DataFrame) -> pd.DataFrame:
    normalized = sbs_dioi.copy()
    for column in SBS_DIOI_NUMERIC_COLUMNS:
        if column not in normalized.columns:
            continue
        values = (
            normalized[column]
            .astype("string")
            .str.strip()
            .replace({"": "0.0", "-": "0.0", "nan": "0.0", "None": "0.0"})
            .str.replace("$", "", regex=False)
            .str.replace(",", "", regex=False)
            .str.replace("f", "", regex=False)
            .str.replace("t", "", regex=False)
        )
        negative = values.str.match(r"^\(.*\)$", na=False)
        values = values.str.replace("(", "", regex=False).str.replace(")", "", regex=False)
        numeric = pd.to_numeric(values, errors="coerce").fillna(0.0)
        normalized[column] = numeric.mask(negative, -numeric)
    return normalized


def ensure_sbs_dioi_ticker_column(engine: Engine) -> None:
    inspector = inspect(engine)
    if not inspector.has_table("sbs_dioi"):
        return

    columns = {column["name"] for column in inspector.get_columns("sbs_dioi")}
    with engine.begin() as conn:
        if "Ticker" in columns:
            conn.execute(text(f"ALTER TABLE sbs_dioi MODIFY COLUMN Ticker VARCHAR({MAX_TICKER_LENGTH})"))
        else:
            conn.execute(text(f"ALTER TABLE sbs_dioi ADD COLUMN Ticker VARCHAR({MAX_TICKER_LENGTH})"))
