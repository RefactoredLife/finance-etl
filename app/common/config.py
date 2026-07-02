from __future__ import annotations

from enum import Enum
import json
import os
import socket
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import Field, PrivateAttr
from pydantic_settings import BaseSettings, SettingsConfigDict
import requests
import keyring

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python <3.11 fallback
    import tomli as tomllib  # type: ignore

def _load_project_config() -> Dict[str, Any]:
    candidates = [
        Path.cwd() / "project.toml",
        Path(__file__).resolve().parents[1] / "project.toml",
        Path(__file__).resolve().parents[2] / "project.toml",
    ]
    seen: set[Path] = set()
    for candidate in candidates:
        candidate = candidate.resolve()
        if candidate in seen:
            continue
        seen.add(candidate)
        if candidate.exists():
            with candidate.open("rb") as handle:
                return tomllib.load(handle)
    return {}


class AppSettings(BaseSettings):
    """Application configuration loaded from env variables and project.toml."""

    model_config = SettingsConfigDict(extra="ignore")

    _project: Dict[str, Any] = PrivateAttr(default_factory=dict)

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        self._project = _load_project_config()

    # ------------------------------------------------------------------ #
    # Helpers

    def get_project_section(self, section: str, default: Dict[str, Any] | List[Any] | str | None = None):
        if default is None:
            default = {}
        return self._project.get(section, default)

    def get_path(self, key: str, default: str) -> str:
        paths = self.get_project_section("paths")
        return paths.get(key, default)

    def get_file_entry(self, group: str, key: str, default: Any) -> Any:
        files = self.get_project_section("files")
        return files.get(group, {}).get(key, default)

    def get_header(self, key: str, default: List[str]) -> List[str]:
        headers = self.get_project_section("headers")
        return headers.get(key, default)

    def parse_json_env(self, raw_value: Optional[str], default_obj: Any) -> Any:
        if raw_value is None:
            raw_value = json.dumps(default_obj)
        try:
            return json.loads(raw_value.encode("utf-8").decode("unicode_escape"))
        except json.JSONDecodeError:
            return default_obj


settings = AppSettings()

# ---------------------------------------------------------------------- #
# Sections loaded from project.toml & env vars via the settings instance

paths = settings.get_project_section("paths")

FINANCE_PATH = keyring.get_password("etl","FINANCE_PATH")
PDF_PATH = keyring.get_password("etl","PDF_PATH")

pdf_files = settings.get_file_entry("pdf", "", {})
PDF_FILE_TAXABLE = pdf_files.get("taxable", "Fidelity Consolidated.pdf")
PDF_FILE_RETIREMENT = pdf_files.get("retirement", "BrokerageLink.pdf")
PDF_FILE_SPOUSE = pdf_files.get("spouse", "IRA SEHAR.pdf")

dates_cfg = settings.get_project_section("dates")
PDF_FORMAT_CHANGE_DATE = dates_cfg.get("pdf_format_change", "07/01/2017")
STATEMENT_START_DATE = dates_cfg.get("statement_start", "2016-12-31")

FIDELITY_RETIREMENT_ACCOUNTS = keyring.get_password("api","FIDELITY_RETIREMENT_ACCOUNTS").split(',')
TAXABLE_ACCOUNTS = keyring.get_password("api","TAXABLE_ACCOUNTS").split(',')
RETIREMENT_ACCOUNTS = keyring.get_password("api","RETIREMENT_ACCOUNTS").split(',')
ALL_ACCOUNTS_2023 = keyring.get_password("api","ALL_ACCOUNTS_2023").split(',')
ALL_ACCOUNTS_2024 = keyring.get_password("api","ALL_ACCOUNTS_2024").split(',')
ACTIVE_ACCOUNTS = keyring.get_password("api","ACTIVE_ACCOUNTS").split(',')

ACCOUNT_NUMBER_MAPPING = settings.parse_json_env(keyring.get_password("api","ACCOUNT_NUMBER_MAPPING"),{"spousalira": "Unknown"})
EXTERNAL_ACCOUNTS = settings.parse_json_env(keyring.get_password("api","EXTERNAL_ACCOUNTS"),{})

BALANCES_HEADER = settings.get_header("balances", ["Date", "Account", "Balance"])
CASHFLOW_HEADER = settings.get_header("cashflow", ["Date", "Description", "Amount", "Account"])
HOLDINGS_HEADER = settings.get_header(
    "holdings",
    ["Description", "Beginning_Market_Value", "Quantity", "Price_Per_Unit", "Ending_Market_Value", "Total_Cost_Basis", "Unrealized_Gain/Loss", "EAI_($)_/_EY_(%)", "Account"],
)
CASH_HEADER = settings.get_header(
    "cash",
    ["Description", "Beginning_Market_Value", "Quantity", "Price_Per_Unit", "Ending_Market_Value", "Total_Cost_Basis", "Unrealized_Gain/Loss", "EAI_($)_/_EY_(%)", "Account"],
)
SBS_DIOI_HEADER = settings.get_header(
    "sbs_dioi",
    ["Date", "Security_Name", "CUSIP", "Description", "Quantity", "Price", "Amount", "Account", "Total_Cost_Basis", "Ticker"],
)
CREDIT_HEADER = settings.get_header("credit", ["Date", "Description", "Amount", "Account"])

credit_cards_cfg = settings.get_project_section("credit_cards")
CHASE_CARD = credit_cards_cfg.get("chase_card", "ChaseVisa")
CHASE_PURCHASE_HEADER = credit_cards_cfg.get("chase_purchase_header", "PURCHASE")
CHASE_PURCHASE_FOOTER = credit_cards_cfg.get("chase_purchase_footer", "INTEREST CHARGES")
CHASE_PAYMENT_HEADER = credit_cards_cfg.get("chase_payment_header", "PAYMENTS AND OTHER CREDITS")
CHASE_PAYMENT_FOOTER = credit_cards_cfg.get("chase_payment_footer", "PURCHASE")

CITI_CARD = credit_cards_cfg.get("citi_card", "Citi")
CITI_PURCHASE_HEADER = credit_cards_cfg.get("citi_purchase_header", "Standard Purchases")
CITI_PURCHASE_FOOTER = credit_cards_cfg.get("citi_purchase_footer", "Interest Charged")
CITI_PAYMENT_HEADER = credit_cards_cfg.get("citi_payment_header", "Payments, Credits and Adjustments")
CITI_PAYMENT_FOOTER = credit_cards_cfg.get("citi_payment_footer", "Standard Purchases")
PDF_CITI_ANNUAL = credit_cards_cfg.get("citi_pdf", "Citi Card Annual Summary.pdf")

FIDELITY_VISA = credit_cards_cfg.get("fidelity_visa", "FidelityVisa")
FIDELITY_VISA_PURCHASE_HEADER = credit_cards_cfg.get("fidelity_visa_purchase_header", "Purchases and Other Debits")
FIDELITY_VISA_PURCHASE_FOOTER = credit_cards_cfg.get("fidelity_visa_purchase_footer", "Interest Charge Calculation")
FIDELITY_VISA_PAYMENT_HEADER = credit_cards_cfg.get("fidelity_visa_payment_header", "Payments and Other Credits")
FIDELITY_VISA_PAYMENT_FOOTER = credit_cards_cfg.get("fidelity_visa_payment_footer", "Purchases and Other Debits")

MARIADB_HOST = keyring.get_password("etl","MARIADB_HOST")
MARIADB_USER = keyring.get_password("etl","MARIADB_USER")
MARIADB_PASSWORD = keyring.get_password("etl","MARIADB_PASSWORD")
MARIADB_PORT = keyring.get_password("etl","MARIADB_PORT")
MARIADB_DATABASE = keyring.get_password("etl","MARIADB_DATABASE")
DB_CONNECTION_STRING = f"mysql+pymysql://{MARIADB_USER}:{MARIADB_PASSWORD}@{MARIADB_HOST}:{MARIADB_PORT}/{MARIADB_DATABASE}"

CC_PDF_TABLE_INFO: Dict[str, Dict[str, Any]] = {}
for card_name, table_info in credit_cards_cfg.get("table_info", {}).items():
    card_config = dict(table_info)
    if "purchase_indices" in card_config:
        card_config["purchase_indices"] = list(card_config["purchase_indices"])
    if "payment_indices" in card_config:
        card_config["payment_indices"] = list(card_config["payment_indices"])
    CC_PDF_TABLE_INFO[card_name] = card_config

if not CC_PDF_TABLE_INFO:
    CC_PDF_TABLE_INFO = {
        "FidelityVisa": {
            "purchase_header": FIDELITY_VISA_PURCHASE_HEADER,
            "purchase_footer": FIDELITY_VISA_PURCHASE_FOOTER,
            "purchase_indices": [101, 136, 172, 476],
            "payment_header": FIDELITY_VISA_PAYMENT_HEADER,
            "payment_footer": FIDELITY_VISA_PAYMENT_FOOTER,
            "payment_indices": [101, 136, 172, 476],
        },
        "ChaseVisa": {
            "purchase_header": CHASE_PURCHASE_HEADER,
            "purchase_footer": CHASE_PURCHASE_FOOTER,
            "payment_header": CHASE_PAYMENT_HEADER,
            "payment_footer": CHASE_PAYMENT_FOOTER,
        },
        "Citi": {
            "purchase_header": CITI_PURCHASE_HEADER,
            "purchase_footer": CITI_PURCHASE_FOOTER,
            "payment_header": CITI_PAYMENT_HEADER,
            "payment_footer": CITI_PAYMENT_FOOTER,
        },
    }

geo_cfg = settings.get_project_section("geo")
US_STATE_ABBREVIATIONS = set(
    geo_cfg.get(
        "us_state_abbreviations",
        [
            "AL",
            "AK",
            "AZ",
            "AR",
            "CA",
            "CO",
            "CT",
            "DE",
            "FL",
            "GA",
            "HI",
            "ID",
            "IL",
            "IN",
            "IA",
            "KS",
            "KY",
            "LA",
            "ME",
            "MD",
            "MA",
            "MI",
            "MN",
            "MS",
            "MO",
            "MT",
            "NE",
            "NV",
            "NH",
            "NJ",
            "NM",
            "NY",
            "NC",
            "ND",
            "OH",
            "OK",
            "OR",
            "PA",
            "RI",
            "SC",
            "SD",
            "TN",
            "TX",
            "UT",
            "VT",
            "VA",
            "WA",
            "WV",
            "WI",
            "WY",
        ],
    )
)

# ---------------------------------------------------------------------- #
# Environment-dependent secrets and credentials

GMAIL_SMTP_SERVER = keyring.get_password("google","GMAIL_SMTP_SERVER")
GMAIL_USER = keyring.get_password("google","GMAIL_USER")
GMAIL_PASSWORD = keyring.get_password("google","GMAIL_PASSWORD")
GMAIL_IMAP_SERVER = keyring.get_password("google","GMAIL_IMAP_SERVER")
GOOGLE_API_KEY = keyring.get_password("google","GOOGLE_API_KEY")

CREDS_JSON = {
    "type": "service_account",
    "project_id": keyring.get_password("google","GOOGLE_PROJECT_ID"),
    "private_key_id": keyring.get_password("google","GOOGLE_PRIVATE_KEY_ID"),
    "private_key": (keyring.get_password("google","GOOGLE_PRIVATE_KEY") or "").replace("\\n", "\n"),
    "client_email": keyring.get_password("google","GOOGLE_CLIENT_EMAIL"),
    "client_id": keyring.get_password("google","GOOGLE_CLIENT_ID"),
    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": "https://oauth2.googleapis.com/token",
    "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
    "client_x509_cert_url": keyring.get_password("google","GOOGLE_CLIENT_CERT_URL"),
    "universe_domain": "googleapis.com",
}

SCOPE = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]

HOLDINGS_WEB_APP_URL = keyring.get_password("google","HOLDINGS_WEB_APP_URL")

FIDELITY_VISA_EMAIL = "fidelityealerts@alert.fidelityrewards.com"
FIDELITY_VISA_EMAIL_SUBJECT = "A charge was authorized for your Fidelity"
FIDELITY_INVESTMENTS_EMAIL = "Fidelity.Alerts@Fidelity.com"
FIDELITY_INVESTMENTS_EMAIL_SUBJECT = "Fidelity Alerts: Order "
SCHWAB_INVESTMENTS_EMAIL = "donotreply@mail.schwab.com"
SCHWAB_INVESTMENTS_EMAIL_SUBJECT = "Schwab Trade Confirmation eNotification account ending in 807"

# Mappings for cleanup_description
DESCRIPTION_MAPPINGS = {
    r"^tocaya\b.*": "Tocaya Mexican Grill",
    r"^CALI SATE UNIV DOMINGU\b.*": "Cal State University Dominguez Hills",
    r"^LEGO\b.*": "The Lego Group",
    r"^temu\b.*": "Temu",
    r"^Kaiser\b.*": "Kaiser Permanente",
    r"^Metro Express\b.*": "Metro Express Lanes",
    r"\d{10}|\d{3}-\d{3,}-\d{4,}|\d{3}-\d{7,}": "",
    r"\.COM(?!\s)": " ",
    r"'S(?!\s)": "'S ",
    r"(?<!\s)(HTTP)": r" \1",
    r"\S*(HTTP|//)\S*": "",
    r"\b(" + "|".join(US_STATE_ABBREVIATIONS) + r")$": "",
    r"TST\*": "",
    r"(?<=\D)(?=\d)|(?<=\d)(?=\D)": " ",
    r"\s+": " ",
}

# Additional mappings for specific descriptions
SPECIFIC_DESCRIPTION_MAPPINGS = {
    "RALPHS": "RALPHS",
    "NETFLIX": "NETFLIX",
    "DMV": "DMV",
    "RUBIO": "RUBIO'S COASTAL GRILL",
    "LUNA": "LUNA GRILL",
    "MOTLEY": "THE MOTLEY FOOL",
    "BATH": "BATH & BODY WORKS",
    "READYREFRESH": "READYREFRESH WATER",
    "BUNDOO": "BUNDOO KHAN",
    "SHAHNAWAZ": "SHAHNAWAZ",
    "IKEA": "IKEA",
    "NAVY": "OLD NAVY",
    "DOLLAR": "DOLLAR TREE",
    "CHIPOTLE": "CHIPOTLE MEXICAN GRILL",
    "CAFISHGR": "CALIFORNIA FISH GRILL",
    "STARBUCKS": "STARBUCKS COFFEE",
    "OLIVE GARDEN": "OLIVE GARDEN RESTAURANT",
    "PANINI": "PANINI KABOB GRILL",
    "CHILI": "CHILI'S RESTAURANT",
    "BLAZE": "BLAZE PIZZA",
    "WHICH WICH": "WHICH WICH CAFE",
    "UNIQLO": "UNIQLO",
    "TOUS LES": "TOUS LES JOUS",
    "POPEYES": "POPEYES CHICKEN",
    "PANDA": "PANDA EXPRESS",
    "DOMINO": "DOMINO'S PIZZA",
    "WILDWATER": "WILDWATER EXPRESS CARWASH",
    "HOMEGOODS": "HOMEGOODS",
    "CHICK-FIL": "CHICK-FIL-A RESTAURANT",
    "PIONEER": "PIONEER CASH & CARRY GROCERY",
    "CHEVRON": "CHEVRON GAS STATION",
    "SHELL": "SHELL GAS STATION",
    "FRONTIER": "FRONTIER COMMUNICATIONS",
    "TRADER": "TRADER JOE'S",
    "WALMART": "WALMART",
    "KP": "KAISER PERMANENTE",
    "KAISER": "KAISER PERMANENTE",
    "AMAZON FRESH": "AMAZON FRESH",
    "AMAZONSTORES": "AMAZON FRESH",
    "AMAZON PRIME": "AMAZON PRIME",
    "AMAZON": "AMAZON.COM",
    "IN N OUT": "IN N OUT BURGERS",
    "IN-N-OUT": "IN N OUT BURGERS",
    "AUTOPAY": "AUTOPAY",
    "AUTOMATIC PAYMENT": "AUTOPAY",
    "MCDONALD": "McDONALD'S RESTAURANT",
    "MC DONALD": "McDONALD'S RESTAURANT",
}

# ---------------------------------------------------------------------- #
# Static mappings and enums retained from the legacy configuration

class Category(str, Enum):
    housing = "Housing"
    transportation = "Transportation"
    fooddinning = "Food & Dining"
    utilities = "Utilities"
    insurance = "Insurance"
    healthcare = "Healthcare"
    subscription = "Subscription"
    entertainment = "Entertainment"
    shopping = "Shopping"
    personalcare = "Personal Care"
    travel = "Travel"
    debtpayments = "Debt Payments"
    tax = "Tax"
    education = "Education"
    miscellaneous = "Miscellaneous"
    income = "Income"


mapping = {
    "rent": Category.housing,
    "home maintenance": Category.housing,
    "fuel": Category.transportation,
    "auto service": Category.transportation,
    "transportation": Category.transportation,
    "auto insurance": Category.insurance,
    "groceries": Category.fooddinning,
    "restaurants": Category.fooddinning,
    "electricity": Category.utilities,
    "water": Category.utilities,
    "gas": Category.utilities,
    "internet": Category.utilities,
    "phone bill": Category.utilities,
    "health insurance": Category.insurance,
    "health": Category.healthcare,
    "streaming subscriptions": Category.subscription,
    "events": Category.entertainment,
    "hobbies": Category.entertainment,
    "clothing": Category.shopping,
    "electronics": Category.shopping,
    "grooming": Category.personalcare,
    "airfare": Category.travel,
    "lodging": Category.travel,
    "car rentals": Category.travel,
    "vacation": Category.travel,
    "credit card payments": Category.debtpayments,
    "fees": Category.tax,
    "tax": Category.tax,
    "education": Category.education,
    "miscellaneous": Category.miscellaneous,
    "paycheck": Category.income,
}


cat_map_by_desc = {
    "RALPHS": "groceries",
    "TRADER JOE": "groceries",
    "PAYPAL": "credit card payments",
    "RUBIOS": "restaurants",
    "IN N OUT BURGER": "restaurants",
    "McDonalds": "restaurants",
    "OPS* CERRITOS APARTMEN": "home maintenance",
    "MCDONALD'S": "restaurants",
    "SHEAPROPERTIES": "rent",
    "APPLE /BILL CA": "streaming subscriptions",
    "WAL-MART": "groceries",
    "PAYMENTTHANK": "credit card payments",
    "WALMART": "groceries",
    "Yardi": "fees",
    "WM": "groceries",
    "PLANET FIT": "health",
    "Amazon": "groceries",
    "CITI AUTO": "credit card payments",
    "AUTOMATIC PAY": "credit card payments",
    "SO CAL EDISON": "electricity",
    "OLD NAVY": "clothing",
    "CHEVRON": "fuel",
    "PIONEER": "groceries",
    "IKEA": "home maintenance",
    "TARGET": "groceries",
    "eBay": "home maintenance",
    "AMZN Mktp": "home maintenance",
    "AMAZON ": "home maintenance",
    "HOMEGOODS": "home maintenance",
    "BATH & BODY": "home maintenance",
    "CONSERVICE": "water",
    "AUTOPAY": "credit card payments",
    "TELLO": "internet",
    "US TREASURY": "tax",
    "AT&T INC. INS PREM": "health insurance",
    "SEHAR": "credit card payments",
    "FRONTIER": "internet",
}

CATEGORY_KEYWORDS = {
    "uber": (Category.transportation, "Ride Share"),
    "lyft": (Category.transportation, "Ride Share"),
    "shell": (Category.transportation, "Gas"),
    "chevron": (Category.transportation, "Gas"),
    "exxon": (Category.transportation, "Gas"),
    "toll": (Category.transportation, "Toll"),
    "metro": (Category.transportation, "Public Transit"),
    "parking": (Category.transportation, "Parking"),
    "mcdonald": (Category.fooddinning, "Fast Food"),
    "starbucks": (Category.fooddinning, "Coffee"),
    "kfc": (Category.fooddinning, "Fast Food"),
    "chipotle": (Category.fooddinning, "Restaurant"),
    "restaurant": (Category.fooddinning, "General"),
    "amazon": (Category.shopping, "Online Retail"),
    "target": (Category.shopping, "General"),
    "walmart": (Category.shopping, "General"),
    "costco": (Category.shopping, "Wholesale"),
    "best buy": (Category.shopping, "Electronics"),
    "pg&e": (Category.utilities, "Electricity"),
    "comcast": (Category.utilities, "Internet"),
    "verizon": (Category.utilities, "Mobile"),
    "att": (Category.utilities, "Mobile"),
    "spectrum": (Category.utilities, "Cable TV"),
    "walgreens": (Category.healthcare, "Pharmacy"),
    "cvs": (Category.healthcare, "Pharmacy"),
    "dental": (Category.healthcare, "Dental"),
    "hospital": (Category.healthcare, "Medical"),
    "urgent care": (Category.healthcare, "Medical"),
    "interest": ("Financial", "Interest"),
    "late fee": ("Financial", "Fee"),
    "overdraft": ("Financial", "Fee"),
    "zoom": ("Business", "Software"),
    "dropbox": ("Business", "Software"),
    "godaddy": ("Business", "Web Services"),
    "squarespace": ("Business", "Web Services"),
    "netflix": (Category.entertainment, "Streaming"),
    "hulu": (Category.entertainment, "Streaming"),
    "spotify": (Category.entertainment, "Music"),
    "amc": (Category.entertainment, "Movies"),
    "fandango": (Category.entertainment, "Movies"),
    "planet fitness": ("Fitness", "Gym"),
    "24 hour fitness": ("Fitness", "Gym"),
    "classpass": ("Fitness", "Workout Classes"),
    "delta": (Category.travel, "Airfare"),
    "united": (Category.travel, "Airfare"),
    "marriott": (Category.travel, "Hotel"),
    "airbnb": (Category.travel, "Lodging"),
    "expedia": (Category.travel, "Booking"),
    "udemy": (Category.education, "Online Course"),
    "coursera": (Category.education, "Online Course"),
    "tuition": (Category.education, "Tuition"),
    "petco": ("Pets", "Supplies"),
    "banfield": ("Pets", "Vet"),
    "petsmart": ("Pets", "Supplies"),
    "toysrus": ("Kids", "Toys"),
    "baby": ("Kids", "Supplies"),
    "childcare": ("Kids", "Childcare"),
    "home depot": (Category.housing, "Improvement"),
    "lowes": (Category.housing, "Improvement"),
    "ikea": (Category.housing, "Furniture"),
    "wayfair": (Category.housing, "Furniture"),
}

MAP_1040 = {
    "2017": {
        "PAGE1_AREA": [250, 460, 770, 600],
        "FIRST_LINE": "7",
        "W2_WAGES": "7",
        "TAXABLE_INTEREST": "8a",
        "ORDINARY_DIVIDEND": "9a",
        "TOTAL_INCOME": "22",
        "AGI": "37",
        "TOTAL_PAYMENTS": "74",
        "TAXABLE_INCOME": "43",
        "CHILD_TAX_CREDIT": "12",
        "CAPITAL_GAIN": "13",
        "TOTAL_TAX": "63",
        "FEDERAL_W2_WITHHELD": "64",
        "REFUND": "75",
        "OWE": "78",
    },
    "2018": {
        "PAGE1_AREA": [250, 460, 770, 600],
        "FIRST_LINE": "1",
        "W2_WAGES": "1",
        "TAXABLE_INTEREST": "2b",
        "ORDINARY_DIVIDEND": "3b",
        "TOTAL_INCOME": "6",
        "AGI": "7",
        "TOTAL_PAYMENTS": "18",
        "TAXABLE_INCOME": "10",
        "CHILD_TAX_CREDIT": "12",
        "TOTAL_TAX": "15",
        "FEDERAL_W2_WITHHELD": "16",
        "REFUND": "19",
        "OWE": "22",
    },
    "2019": {
        "PAGE1_AREA": [250, 477, 770, 600],
        "FIRST_LINE": "1",
        "W2_WAGES": "1",
        "TAXABLE_INTEREST": "2b",
        "ORDINARY_DIVIDEND": "3b",
        "CAPITAL_GAIN": "6",
        "TOTAL_INCOME": "7b",
        "AGI": "8b",
        "TOTAL_PAYMENTS": "19",
        "TAXABLE_INCOME": "11b",
        "CHILD_TAX_CREDIT": "13b",
        "TOTAL_TAX": "16",
        "FEDERAL_W2_WITHHELD": "17",
        "REFUND": "20",
        "OWE": "23",
    },
    "2020": {
        "PAGE1_AREA": [250, 477, 770, 600],
        "FIRST_LINE": "1",
        "W2_WAGES": "1",
        "TAXABLE_INTEREST": "2b",
        "ORDINARY_DIVIDEND": "3b",
        "CAPITAL_GAIN": "7",
        "TOTAL_INCOME": "9",
        "AGI": "11",
        "TOTAL_PAYMENTS": "33",
        "TAXABLE_INCOME": "15",
        "CHILD_TAX_CREDIT": "19",
        "TOTAL_TAX": "24",
        "FEDERAL_W2_WITHHELD": "25d",
        "REFUND": "34",
        "OWE": "37",
    },
    "2021": {
        "PAGE1_AREA": [250, 477, 770, 600],
        "FIRST_LINE": "1",
        "W2_WAGES": "1",
        "TAXABLE_INTEREST": "2b",
        "ORDINARY_DIVIDEND": "3b",
        "CAPITAL_GAIN": "7",
        "TOTAL_INCOME": "9",
        "AGI": "11",
        "TOTAL_PAYMENTS": "33",
        "TAXABLE_INCOME": "15",
        "CHILD_TAX_CREDIT": "19",
        "TOTAL_TAX": "24",
        "FEDERAL_W2_WITHHELD": "25d",
        "REFUND": "34",
        "OWE": "37",
    },
    "2022": {
        "PAGE1_AREA": [250, 477, 770, 600],
        "FIRST_LINE": "1a",
        "W2_WAGES": "1a",
        "TAXABLE_INTEREST": "2b",
        "ORDINARY_DIVIDEND": "3b",
        "CAPITAL_GAIN": "7",
        "TOTAL_INCOME": "9",
        "AGI": "11",
        "TOTAL_PAYMENTS": "33",
        "TAXABLE_INCOME": "15",
        "CHILD_TAX_CREDIT": "19",
        "TOTAL_TAX": "24",
        "FEDERAL_W2_WITHHELD": "25d",
        "REFUND": "34",
        "OWE": "37",
    },
    "2023": {
        "PAGE1_AREA": [250, 477, 770, 600],
        "FIRST_LINE": "1a",
    },
    "2024": {
        "PAGE1_AREA": [250, 477, 770, 600],
        "FIRST_LINE": "1a",
        "W2_WAGES": "1a",
        "TAXABLE_INTEREST": "2b",
        "ORDINARY_DIVIDEND": "3b",
        "CAPITAL_GAIN": "7",
        "TOTAL_INCOME": "9",
        "AGI": "11",
        "TOTAL_PAYMENTS": "33",
        "TAXABLE_INCOME": "15",
        "CHILD_TAX_CREDIT": "19",
        "TOTAL_TAX": "24",
        "FEDERAL_W2_WITHHELD": "25d",
        "REFUND": "34",
        "OWE": "37",
    },
}

WELLS_FARGO_COLUMNS = [90, 100, 375, 450, 520]
WELLS_FARGO_AREA = [10, 9, 95, 100]
