import logging
import re
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.common.db import get_mariadb_engine

_ACCOUNT_NUMBER_RE = re.compile(r"\b\d+-\d+-\d+-\d+\b")
_HEADER_DATE_RE = re.compile(r"\b\d{2}/\d{2}/\d{4}")

_CREATE_PORTFOLIO_TABLE_SQL = text(
    """
    CREATE TABLE IF NOT EXISTS portfolio (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        period_begin_date DATE NOT NULL,
        period_end_date DATE NOT NULL,
        value DOUBLE DEFAULT NULL,
        this_period_begin_value DOUBLE DEFAULT NULL,
        this_period_end_value DOUBLE DEFAULT NULL,
        year_to_date_begin_value DOUBLE DEFAULT NULL,
        year_to_date_end_value DOUBLE DEFAULT NULL,
        additions_this_period DOUBLE DEFAULT NULL,
        additions_year_to_date DOUBLE DEFAULT NULL,
        subtractions_this_period DOUBLE DEFAULT NULL,
        subtractions_year_to_date DOUBLE DEFAULT NULL,
        transaction_cost_fees_charges_this_period DOUBLE DEFAULT NULL,
        transaction_cost_fees_charges_year_to_date DOUBLE DEFAULT NULL,
        change_in_investment_value_this_period DOUBLE DEFAULT NULL,
        change_in_investment_value_year_to_date DOUBLE DEFAULT NULL,
        accrued_interest DOUBLE DEFAULT NULL,
        value_including_accrued_interest DOUBLE DEFAULT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uniq_portfolio_period (period_begin_date, period_end_date),
        PRIMARY KEY (id)
    )
    """
)

_INSERT_PORTFOLIO_SQL = text(
    """
    INSERT INTO portfolio (
        period_begin_date,
        period_end_date,
        value,
        this_period_begin_value,
        this_period_end_value,
        year_to_date_begin_value,
        year_to_date_end_value,
        additions_this_period,
        additions_year_to_date,
        subtractions_this_period,
        subtractions_year_to_date,
        transaction_cost_fees_charges_this_period,
        transaction_cost_fees_charges_year_to_date,
        change_in_investment_value_this_period,
        change_in_investment_value_year_to_date,
        accrued_interest,
        value_including_accrued_interest
    )
    VALUES (
        :period_begin_date,
        :period_end_date,
        :value,
        :this_period_begin_value,
        :this_period_end_value,
        :year_to_date_begin_value,
        :year_to_date_end_value,
        :additions_this_period,
        :additions_year_to_date,
        :subtractions_this_period,
        :subtractions_year_to_date,
        :transaction_cost_fees_charges_this_period,
        :transaction_cost_fees_charges_year_to_date,
        :change_in_investment_value_this_period,
        :change_in_investment_value_year_to_date,
        :accrued_interest,
        :value_including_accrued_interest
    )
    ON DUPLICATE KEY UPDATE
        value = VALUES(value),
        this_period_begin_value = VALUES(this_period_begin_value),
        this_period_end_value = VALUES(this_period_end_value),
        year_to_date_begin_value = VALUES(year_to_date_begin_value),
        year_to_date_end_value = VALUES(year_to_date_end_value),
        additions_this_period = VALUES(additions_this_period),
        additions_year_to_date = VALUES(additions_year_to_date),
        subtractions_this_period = VALUES(subtractions_this_period),
        subtractions_year_to_date = VALUES(subtractions_year_to_date),
        transaction_cost_fees_charges_this_period = VALUES(transaction_cost_fees_charges_this_period),
        transaction_cost_fees_charges_year_to_date = VALUES(transaction_cost_fees_charges_year_to_date),
        change_in_investment_value_this_period = VALUES(change_in_investment_value_this_period),
        change_in_investment_value_year_to_date = VALUES(change_in_investment_value_year_to_date),
        accrued_interest = VALUES(accrued_interest),
        value_including_accrued_interest = VALUES(value_including_accrued_interest),
        updated_at = CURRENT_TIMESTAMP
    """
)

_TABLE_INITIALIZED = False


def _ensure_portfolio_table():
    global _TABLE_INITIALIZED
    if _TABLE_INITIALIZED:
        return
    with get_mariadb_engine().begin() as conn:
        conn.execute(_CREATE_PORTFOLIO_TABLE_SQL)
    _TABLE_INITIALIZED = True


class Portfolio():
    def __init__(self, df):
        self.df = df
        self.set_bank()
        # From Page 1 (index 0)
        if self.bank == "TDW":
            self.set_period_dates()
        else:
            self.set_fidelity_period_dates()

            self.value = self.extract_from_two_col_table(attribute_name="Your Portfolio Value:")
            
            #Following won't work because instead of a positive or negative sign PDF shows an up or down arrow which is not read by tabula
            #self.change_in_portfolio_value_from_last_period = self.extract_from_two_col_table(attribute_name="Portfolio Change from Last Period:")

            portfolio_value = self.extract_from_three_col_table(attribute_name="Beginning Portfolio Value")
            self.this_period_begin_value = portfolio_value[0]
            self.year_to_date_begin_value = portfolio_value[1]

            additions = self.extract_from_three_col_table(attribute_name="Additions")
            self.additions_this_period = additions[0]
            self.additions_year_to_date = additions[1]
            
            subtractions = self.extract_from_three_col_table(attribute_name="Subtractions")
            self.subtractions_this_period = subtractions[0]
            self.subtractions_year_to_date = subtractions[1]

            transaction_cost_fees_charges = self.extract_from_three_col_table(attribute_name="Transaction Cost, Fees & Charges")
            self.transaction_cost_fees_charges_this_period = transaction_cost_fees_charges[0]
            self.transaction_cost_fees_charges_year_to_date = transaction_cost_fees_charges[1]

            change_in_investment_value = self.extract_from_three_col_table(attribute_name="Change in Investment Value")
            self.change_in_investment_value_this_period = change_in_investment_value[0]
            self.change_in_investment_value_year_to_date = change_in_investment_value[1]

            ending_value = self.extract_from_three_col_table(attribute_name="Ending Portfolio Value")
            self.this_period_end_value = ending_value[0]
            self.year_to_date_end_value = ending_value[1]

            self.accrued_interest = self.extract_from_two_col_table(attribute_name="Accrued Interest (AI)")

            self.value_including_accrued_interest = self.value + self.accrued_interest
            self.store_portfolio()

    def set_bank(self):
        first_column = self.df[0].iloc[:, 0]
        column_str = first_column.dropna().astype(str)
        has_fidelity_envelope = (
            column_str.str.contains("Envelope #", na=False)
            | column_str.str.contains("Fidelity", na=False)
        ).any()
        self.bank = "Fidelity" if has_fidelity_envelope else "TDW"
        
    def set_fidelity_period_dates(self):
        # Get the first row (index 0 because it's 0-based)
        row = self.df[0].iloc[0]

        # Last two cells in that row
        last_two = row.iloc[-2:]   # Series with last 2 values

        # Concatenate as string
        statement_period = str(last_two.iloc[0]) + str(last_two.iloc[1])
        clean = re.sub(r",(\d)", r", \1", statement_period)

        # Split into two date strings
        begin_str, end_str = [s.strip() for s in clean.split("-")]

        # Parse into datetime.date objects
        fmt = "%B %d, %Y"
        self.period_begin_date = datetime.strptime(begin_str, fmt).date()
        self.period_end_date   = datetime.strptime(end_str, fmt).date()
         
    def set_period_dates(self):
        for i in range(0, 5):
            row = self.df[0].iloc[i]
            last_two = row.iloc[-2:]   # Series with last 2 values
            target_str = str(last_two.iloc[0]) + str(last_two.iloc[1])
            if getattr(self, "account_number", None) is None:
                account_match = _ACCOUNT_NUMBER_RE.search(target_str)
                if account_match:
                    self.account_number = account_match.group(0)

            if getattr(self, "period_end_date", None) is None:
                date_match = _HEADER_DATE_RE.search(target_str)
                if date_match:
                    self.period_end_date = datetime.strptime(date_match.group(0), "%m/%d/%Y").date()

        if getattr(self, "period_end_date", None) is not None:
            self.period_begin_date = datetime(self.period_end_date.year, self.period_end_date.month, 1).date().replace(day=1)

    def extract_from_two_col_table(self, attribute_name):
        found_attribute = False
        for i in range(1, 15):
            row = self.df[0].iloc[i]
            last_two_col = row.iloc[-2:]   # Series with last 2 values    
            target_str = str(last_two_col.iloc[0]) + str(last_two_col.iloc[1])
            #target_token = target_str.split(' ')[0]
            #if target_str.startswith(target_token):
            if attribute_name in target_str:
                found_attribute = True
                break
        if not found_attribute:
            return 0.0

        match = re.search(rf'{re.escape(attribute_name)}\s*\$([\d,]+\.\d{{2}})', target_str)
        if match:
            value = match.group(1)
            if value != "-":
                return float(value.replace(',', ''))
            else:
                return 0.0
        else:
            return 0.0

    def extract_from_three_col_table(self, attribute_name):
        found_attribute = False
        for i in range(1, 15):
            row = self.df[0].iloc[i]
            last_two_col = row.iloc[-2:]   # Series with last 2 values    
            target_str = str(last_two_col.iloc[0]) + str(last_two_col.iloc[1])
            if attribute_name in target_str:
                found_attribute = True
                break
        if not found_attribute:
            return [0.0, 0.0]
        
        if len(target_str.split(' ')) < 3:
            # - is not minus, it's a dash
            target_str = target_str.replace('-', '$0.00$')

        pattern = r'(?:' \
          r'\(\s*\$?\s*[\d,]+\.\d{2}\s*\)' \
          r'|' \
          r'-?\s*\$?\s*[\d,]+\.\d{2}' \
          r'|' \
          r'-\s*(?![\d$])' \
          r')'
        amounts = re.findall(pattern, target_str)
        #portfolio_values = [float(a.replace('$', '').replace(',', '')) for a in amounts]
        #values = [float(a.replace('$', '').replace(',', '').strip()) for a in amounts]
        values = [0.0 if a.strip() == '-' else float(a.replace('$', '').replace(',', '').strip()) for a in amounts ]

        #numbers = re.search(rf'{re.escape(attribute_name)}[\s*]*((?:[\d,]+\.\d+\s*)+)', target_str)
        #amounts = [float(num.replace(',', '')) for num in numbers]
        return values

    def store_portfolio(self):
        payload = {
            "period_begin_date": self.period_begin_date,
            "period_end_date": self.period_end_date,
        }

        numeric_fields = {
            "value": "value",
            "this_period_begin_value": "this_period_begin_value",
            "this_period_end_value": "this_period_end_value",
            "year_to_date_begin_value": "year_to_date_begin_value",
            "year_to_date_end_value": "year_to_date_end_value",
            "additions_this_period": "additions_this_period",
            "additions_year_to_date": "additions_year_to_date",
            "subtractions_this_period": "subtractions_this_period",
            "subtractions_year_to_date": "subtractions_year_to_date",
            "transaction_cost_fees_charges_this_period": "transaction_cost_fees_charges_this_period",
            "transaction_cost_fees_charges_year_to_date": "transaction_cost_fees_charges_year_to_date",
            "change_in_investment_value_this_period": "change_in_investment_value_this_period",
            "change_in_investment_value_year_to_date": "change_in_investment_value_year_to_date",
            "accrued_interest": "accrued_interest",
            "value_including_accrued_interest": "value_including_accrued_interest",
        }

        for column, attr_name in numeric_fields.items():
            value = getattr(self, attr_name, None)
            payload[column] = float(value) if value is not None else None

        try:
            _ensure_portfolio_table()
            with get_mariadb_engine().begin() as conn:
                conn.execute(_INSERT_PORTFOLIO_SQL, payload)
        except SQLAlchemyError as exc:
            logging.exception("Failed to persist portfolio snapshot")
            raise

def _create_property(_public_name):
    _private_name = f"_{_public_name}"

    def _getter(self, __private_name=_private_name):
        return object.__getattribute__(self, __private_name)

    def _setter(self, value, __private_name=_private_name):
        object.__setattr__(self, __private_name, value)

    return property(_getter, _setter)


_PORTFOLIO_ATTRS = (
    "period_begin_date",
    "period_end_date",
    "value",
    "change_in_investment_value_this_period",
    "change_in_investment_value_year_to_date",
    "year_to_date_begin_value",
    "year_to_date_end_value",
    "additions_this_period",
    "additions_year_to_date",
    "subtractions_this_period",
    "subtractions_year_to_date",
    "transaction_cost_fees_charges_this_period",
    "transaction_cost_fees_charges_year_to_date",
    "accrued_interest",
    "value_including_accrued_interest",
)


for _attr_name in _PORTFOLIO_ATTRS:
    setattr(Portfolio, _attr_name, _create_property(_attr_name))


del _attr_name
del _PORTFOLIO_ATTRS
del _create_property
