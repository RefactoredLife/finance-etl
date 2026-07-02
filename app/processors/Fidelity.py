import pandas as pd
import logging
from datetime import date
from datetime import datetime
from hashlib import sha256

from pypdf import PdfReader
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.common.config import (
    BALANCES_HEADER,
    CASH_HEADER,
    EXTERNAL_ACCOUNTS,
)
from app.common.db import get_mariadb_engine
from app.common.ledger import append_investment_ledger_events
from app.common.utils import prep_month_df, safe_concat
from app.processors.ChaseVisa import ChaseVisa
from app.processors.FidelityVisa import FidelityVisa
from app.processors.GoogleSheets import GoogleSheetConnector
from app.processors.investment_activity import (
    enrich_sbs_dioi_tickers,
    ensure_sbs_dioi_ticker_column,
    normalize_sbs_dioi_numeric_columns,
)
from app.processors.PDF import PDF
import os

class Fidelity():
    def __init__(self, file_path, user_id):
        self.user_id = user_id
        self.file_path = file_path
        self.cashflow = pd.DataFrame()
        self.sbs_dioi = pd.DataFrame()
        self.holdings_df = pd.DataFrame()
        self.holdings_history_df = pd.DataFrame()
        self.balances = pd.DataFrame()
        self.cash_df = pd.DataFrame()
        self.spy_max_from_perplexity_df = pd.DataFrame()
        self._engine = None
        logging.info(f"Processing {file_path}")
        if self.pdf_contains("Fidelity® Rewards Visa Signature® Card"):
            logging.info("Processing Fidelity Visa Statement...")
            fidelityvisa = FidelityVisa(file_path, user_id)
            fidelityvisa.get_new_data()
        elif self.pdf_contains("INVESTMENT REPORT"):
            logging.info("Processing Fidelity Investments Statement...")
            self.parse_pdf("Taxable")
        elif self.pdf_contains("www.chase.com/amazon"):
            logging.info("Processing Chase Visa Statement...")
            chase = ChaseVisa()
            chase.get_new_data()
        else:
            logging.info("Unable to identify statement type")

    @property
    def engine(self):
        if self._engine is None:
            self._engine = get_mariadb_engine()
        return self._engine

    def pdf_contains(self, needle: str = "INVESTMENT REPORT") -> bool:
        needle = needle.lower()
        with open(self.file_path, "rb") as f:
            reader = PdfReader(f)
            for page in reader.pages:
                text = (page.extract_text() or "").lower()
                if needle in text:
                    return True
        return False

    def convert_holdings(self):
        df = self.holdings_df.copy()
        df['Description'] = df['Description'].str.strip()
        df['Beginning_Market_Value'] = df['Beginning_Market_Value'].str.replace('unavailable','0.0').str.replace('$', '').str.replace(',', '').astype(float)

        # remove non-numeric characters from Quantity and Price_Per_Unit columns
        df['Quantity'] = df['Quantity'].str.replace(r'[^\d.]', '', regex=True).astype(float)

        df['Price_Per_Unit'] = df['Price_Per_Unit'].str.replace('$', '').str.replace(',', '').astype(float)
        df['Ending_Market_Value'] = df['Ending_Market_Value'].astype(float)
        df['Total_Cost_Basis'] = df['Total_Cost_Basis'].str.replace('$', '').str.replace(',', '').str.replace('unknown','0.0').str.replace(r'[A-Za-z]', '', regex=True).astype(float)
        df['Unrealized_Gain/Loss'] = df['Unrealized_Gain/Loss'].astype(float)
        df['EAI_($)_/_EY_(%)'] = df['EAI_($)_/_EY_(%)'].astype(float)
        self.holdings_df = df.copy()

    def add_external_accounts(self):
        balances = pd.DataFrame(columns=BALANCES_HEADER)
        today = date.today()
        starting_year = int(self.new_pdfs[0].split('/')[-3])
        start_date = date(starting_year, 1, 1)
        months_since = (today.year - start_date.year) * 12 + today.month - start_date.month
        i = 1
        for year in range(starting_year, self.end_year + 1):
            for month in range(1, 13):
                if month >= date.today().month and year == date.today().year:
                    continue
                last_day = pd.Timestamp(f'{month}/1/{year}') + pd.offsets.MonthEnd(0)
                for external_account in EXTERNAL_ACCOUNTS.keys():
                    tmp_balances = pd.DataFrame([(pd.Timestamp(f'{month}/{last_day.day}/{year}'), external_account, i * (EXTERNAL_ACCOUNTS[external_account] / months_since))], columns=['Date', 'Account', 'Balance'])
                    balances = safe_concat(balances, tmp_balances)
                i = i + 1
        return balances

    def save_maria_db(self):
        self.holdings_df = prep_month_df(self.holdings_df, self.user_id)
        self.holdings_df['Ticker'] = self.holdings_df['Description'].apply(lambda x: x.split('(')[-1].split(')')[0])
        self.holdings_df = self.holdings_df[self.holdings_df["Total_Cost_Basis"].ne(0)]
        if not self.holdings_df.empty:
            with self.engine.begin() as conn:
                conn.execute(text("DROP TABLE IF EXISTS holdings"))
            self.holdings_df.to_sql("holdings", self.engine, if_exists="append", index=False)
            gc = GoogleSheetConnector()
            gc.write_df_to_sheet(self.holdings_df)
        
        self.holdings_history_df = prep_month_df(self.holdings_history_df, self.user_id)
        self.holdings_history_df['Ticker'] = self.holdings_history_df['Description'].apply(lambda x: x.split('(')[-1].split(')')[0])
        self.holdings_history_df = self.holdings_history_df[self.holdings_history_df["Total_Cost_Basis"].ne(0)]
        if not self.holdings_history_df.empty:
            with self.engine.begin() as conn:
                self.holdings_history_df.to_sql("holdings_history", self.engine, if_exists="append", index=False)
        
        self.balances = prep_month_df(self.balances, self.user_id)
        if not self.balances.empty:
            self.balances.to_sql("balances", self.engine, if_exists="append", index=False)

        self.cash_df = prep_month_df(self.cash_df, self.user_id)
        with self.engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS cash"))
        if not self.cash_df.empty:
            self.cash_df.to_sql("cash", self.engine, if_exists="append", index=False)

        self.sbs_dioi = enrich_sbs_dioi_tickers(self.sbs_dioi, self.holdings_history_df)
        self.sbs_dioi = normalize_sbs_dioi_numeric_columns(self.sbs_dioi)
        self.sbs_dioi = prep_month_df(self.sbs_dioi, self.user_id)
        ensure_sbs_dioi_ticker_column(self.engine)
        if not self.sbs_dioi.empty:
            self.sbs_dioi.to_sql("sbs_dioi", self.engine, if_exists="append", index=False)

        self.cashflow = prep_month_df(self.cashflow, self.user_id)
        if not self.cashflow.empty:
            self.cashflow.to_sql("cashflow", self.engine, if_exists="append", index=False)

    def register_month(self, engine: Engine,
                    user_id: str,
                    period_ym: datetime.date,
                    begin_date: datetime.date,
                    end_date: datetime.date,
                    source_path: str | None) -> bool:
        """Returns True if registration succeeded (new), False if already registered."""
        source_name = os.path.basename(source_path) if source_path else None
        source_hash = None
        if source_path and os.path.exists(source_path):
            with open(source_path, "rb") as f:
                source_hash = sha256(f.read()).hexdigest()

        sql = text("""
        INSERT INTO statements(user_id, period_ym, begin_date, end_date, source_name, source_hash)
        VALUES (:user_id, :period_ym, :begin_date, :end_date, :source_name, :source_hash)
        """)
        try:
            with engine.begin() as conn:
                conn.execute(
                    sql,
                    {
                        "user_id": user_id,
                        "period_ym": period_ym,
                        "begin_date": begin_date,
                        "end_date": end_date,
                        "source_name": source_name,
                        "source_hash": source_hash
                    }
                )
            return True
        except IntegrityError:
            # UNIQUE (user_id, period_ym, account) violated → already imported
            return False
        except OperationalError as e:
            logging.exception("[IMPORT] Database unavailable while registering statement month")
            raise RuntimeError(
                "Database unavailable: unable to connect to MariaDB host. Check DB_HOST/network configuration."
            ) from e
    
    def parse_pdf(self, type):
        try:
            self.current_file = self.file_path
            pdf = PDF(type, self.file_path)

            logging.info(f"[IMPORT] {self.user_id} {pdf.portfolio.period_begin_date} {self.file_path}")
            ensure_sbs_dioi_ticker_column(self.engine)
            # Try to register this user/month[/account]
            if not self.register_month(self.engine, self.user_id, pdf.portfolio.period_begin_date, pdf.portfolio.period_begin_date, pdf.portfolio.period_end_date, self.file_path):
                logging.info(f"[SKIP] {self.user_id} {pdf.portfolio.period_begin_date} {self.file_path} already imported.")
                self.import_status = "SKIP"
                return

            append_investment_ledger_events(
                self.engine,
                user_id=self.user_id,
                pdf=pdf,
                source_path=self.file_path,
            )
        
            temp_holdings_df, temp_cash_df = self.normalize_holdings(pdf.accounts)

            # Following is when only one pdf statement is given to Fidelity.py at a time
            self.holdings_df = safe_concat(self.holdings_df, temp_holdings_df)
            if type != 'My_Retirement': # Retirement account (brokeragelink) no longer active
                self.cash_df = temp_cash_df
            temp_holdings_df['Date'] = pdf.portfolio.period_end_date
            self.holdings_history_df = safe_concat(self.holdings_history_df, temp_holdings_df)

            self.sbs_dioi = safe_concat(self.sbs_dioi, self.consolidate_investment_activity(pdf.accounts))
            for account in pdf.accounts:
                self.process_account(pdf.portfolio.period_end_date, account)
        except FileNotFoundError as e:
            print(e)
            print(f'File {self.current_file} not found')
        self.balances = self.balances.drop_duplicates()
        self.save_maria_db()
        self.import_status = "IMPORTED"

    def process_account(self, statement_end_date, account):
        if hasattr(account, "sum"):
            tmp_balances = pd.DataFrame([(statement_end_date, account.name, account.sum)], columns=['Date', 'Account', 'Balance'])
        else:
            tmp_balances = pd.DataFrame([(statement_end_date, account.name, 0.0)], columns=['Date', 'Account', 'Balance'])
        self.balances = safe_concat(self.balances, tmp_balances)
        if hasattr(account, "activity"):
            for section in account.activity.sections.keys():
                df = pd.DataFrame()
                if section in ['Contributions', 'Distributions', 'Deposits', 'Withdrawals', 'Exchanges In', 'Exchanges Out', 'Fees and Charges']:
                    df['Date'] = account.activity.sections[section].df['Date']
                    df['Description'] = account.activity.sections[section].df['Description']
                    df['Amount'] = account.activity.sections[section].df['Amount']
                    df['Account'] = account.name
                elif section in ['Securities Transferred In', 'Securities Transferred Out']:
                    df['Date'] = account.activity.sections[section].df['Settlement_Date']
                    df['Description'] = account.activity.sections[section].df['Description']
                    df['Amount'] = account.activity.sections[section].df['Quantity'].astype(float) * account.activity.sections[section].df['Price']
                    df['Account'] = account.name
                elif section == 'Margin Interest':
                    df['Date'] = account.activity.sections[section].df['Period']
                    df['Description'] = 'Margin Interest'
                    df['Amount'] = account.activity.sections[section].df['Interest_Paid']
                    df['Account'] = account.name
                elif section == 'Bill Payments':
                    df['Date'] = account.activity.sections[section].df['Post_Date']
                                    #df['Description'] = f"DEBIT {account.activity.sections[section].df['Payee'].astype(str)}"
                    df['Description'] = account.activity.sections[section].df['Payee'].apply(lambda x: "DEBIT " + x)
                    df['Amount'] = account.activity.sections[section].df['Amount']
                    df['Account'] = account.name
                self.cashflow = safe_concat(self.cashflow, df)

    def consolidate_investment_activity(self, accounts):
        sbs_dioi = pd.DataFrame()
        register = pd.DataFrame()
        for account in accounts:
            if hasattr(account, "activity") and 'Securities Bought & Sold' in account.activity.sections.keys():
                sbs_dioi = safe_concat(account.activity.sections['Securities Bought & Sold'].df, sbs_dioi)
            if hasattr(account, "activity") and 'Dividends, Interest & Other Income' in account.activity.sections.keys():
                sbs_dioi = safe_concat(account.activity.sections['Dividends, Interest & Other Income'].df, sbs_dioi)
            if hasattr(account, "activity") and 'Transfers Between Fidelity Accounts' in account.activity.sections.keys():
                sbs_dioi = safe_concat(account.activity.sections['Transfers Between Fidelity Accounts'].df, sbs_dioi)
        if sbs_dioi.empty:
            return register
        register['Date'] = sbs_dioi['Settlement_Date']
        register['Security_Name'] = sbs_dioi['Security_Name'] 
        register['CUSIP'] = sbs_dioi['Symbol/CUSIP'] 
        register['Description'] = sbs_dioi['Description']
        register['Quantity'] = sbs_dioi['Quantity']
        register['Price'] = sbs_dioi['Price']
        register['Amount'] = sbs_dioi['Amount']
        register['Account'] = sbs_dioi['Account']
        if 'Total_Cost_Basis' in sbs_dioi.columns:
            register['Total_Cost_Basis'] = sbs_dioi['Total_Cost_Basis'].str.replace('-','').str.replace(',', '').str.replace('$','').str.replace('f','').str.replace(r'^$','0.0',regex=True).astype(float)
        else:
            register['Total_Cost_Basis'] = 0.0
        return register

    def normalize_holdings(self, accounts):
        holdings = pd.DataFrame()
        cash = pd.DataFrame(columns=CASH_HEADER)
        for account in accounts:
            if hasattr(account, "holdings"):
                holdings = safe_concat(holdings, account.holdings.stocks.df)
                if not account.holdings.bonds.df.empty:
                    temp_copy = account.holdings.bonds.df.copy()
                    temp_copy.drop(columns=['Coupon_Rate'], inplace=True)
                    holdings = safe_concat(holdings, temp_copy)
                holdings = safe_concat(holdings, account.holdings.options.df)
                holdings = safe_concat(holdings, account.holdings.other.df)
                holdings = safe_concat(holdings, account.holdings.etp.df)
                cash = safe_concat(cash, account.holdings.core_account.df)
        return holdings, cash

    def __str__(self):
        return_str = ''
        return_str = return_str + f"Non Cash Holdings: {fidelity.stats['all'].non_cash_holdings_value}\n"
        return_str = return_str + f"Unrealized Gain: {fidelity.stats['all'].unrealized_gain}\n"
        return_str = return_str + f"Cash: {fidelity.stats['all'].cash}\n"
        return_str = return_str + f"Acrued Dividends: {fidelity.stats['all'].accrued_dividends}\n"
        return_str = return_str + f"Acrued Interest: {fidelity.stats['all'].accrued_interest}\n"
        return_str = return_str + f"Portfolio Balance: {fidelity.stats['all'].ending_balance}\n"
        return return_str
