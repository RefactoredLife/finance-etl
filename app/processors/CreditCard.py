import pandas as pd
import logging
import os
import re
import time
from datetime import date
from datetime import datetime
from io import StringIO
from pathlib import Path

import google.generativeai as genai
import tabula
from app.common.config import (
    CHASE_CARD,
    CITI_CARD,
    CREDIT_HEADER,
    DESCRIPTION_MAPPINGS,
    FIDELITY_VISA,
    MARIADB_DATABASE,
    MARIADB_HOST,
    MARIADB_PASSWORD,
    MARIADB_PORT,
    MARIADB_USER,
    PDF_PATH,
    SPECIFIC_DESCRIPTION_MAPPINGS,
    STATEMENT_START_DATE,
)
from app.common.db import get_mariadb_engine
from app.common.utils import safe_concat
from pymongo import MongoClient

def log_runtime(func):
    def wrapper(*args, **kwargs):
        start_time = time.perf_counter()
        result = func(*args, **kwargs)
        end_time = time.perf_counter()
        logging.info(f"Method {func.__name__} took {end_time - start_time:.4f} seconds")
        return result
    return wrapper

class CreditCard:
    def __init__(self, name, file_path, user_id):
        self.name = name
        self.file_path = file_path
        self.user_id = user_id
        self._engine = None

    @property
    def engine(self):
        if self._engine is None:
            self._engine = get_mariadb_engine()
        return self._engine

    def load_last_stmt_dt(self, name: str) -> datetime:
        doc = self.config_collection.find_one({"name": name})
        if doc and "last_stmt" in doc:
            try:
                return datetime.strptime(doc["last_stmt"], "%Y-%m")
            except ValueError:
                print(f"Invalid date format in DB for {name}, falling back.")
        return datetime(date.today().year, date.today().month, 1)

    def save_last_stmt_dt(self, name: str, folder_date: datetime):
        self.config_collection.update_one(
            {"name": name},
            {"$set": {"last_stmt": folder_date.strftime("%Y-%m")}},
            upsert=True
        )
    
    #def read_csv(self):
    #    try:
    #        credit = pd.read_csv(CREDIT_CSV, parse_dates=['Date'])
    #    except FileNotFoundError:
    #        credit = pd.DataFrame(columns=CREDIT_HEADER)
    #        credit.to_csv(CREDIT_CSV, index=False, mode='w', header=True)
    #    return credit
    
    def next_update_on_bad(self):
        if self.df.empty:
            etd = pd.Timestamp(STATEMENT_START_DATE)
            return etd
        else:
            last_txn_month = self.last_txn_dt.month
            last_txn_year = self.last_txn_dt.year
            if last_txn_month == 12:
                last_txn_month = 1 # If last txn was 1/13/2025, next update will be in 2/2025 statement
                last_txn_year += 1
            else:
                last_txn_month += 1
            stmt_dt = datetime.strptime(f'{last_txn_year}-{last_txn_month}-01', '%Y-%m-%d')
            return stmt_dt

    def next_update_on(self) -> datetime:
        last_stmt_dt = self.load_last_stmt_dt(self.name)
        year = last_stmt_dt.year
        month = last_stmt_dt.month + 1
        if month > 12:
            month = 1
            year += 1
        return datetime(year, month, 1)

    @staticmethod
    def normalize_description(description):
        if description is None:
            return description
        for keyword, replacement in SPECIFIC_DESCRIPTION_MAPPINGS.items():
            if keyword in str(description).upper():
                return replacement
        return description

    @staticmethod
    def cleanup_description(description: str = "") -> str:
        # Treat NaN/None as empty string
        if pd.isna(description):
            updated_description = ""
        else:
            updated_description = str(description)
        # Apply regex-based mappings
        for pattern, replacement in DESCRIPTION_MAPPINGS.items():
            updated_description = re.sub(pattern, replacement, updated_description, flags=re.IGNORECASE)

        updated_description = CreditCard.normalize_description(updated_description)
        return updated_description.strip()
    
    def categorize(self, df):
        new_df = df.copy()
        # Set Category, Subcategory and Subscription in new_df to the values in
        # categories table where Description = Description
        # Optimize with a single fetch + vectorized map instead of per-row queries
        target_cols = ["Category", "Subcategory", "Subscription"]
        for col in target_cols:
            if col not in new_df.columns:
                new_df[col] = None

        # Nothing to do if no descriptions
        if "Modified_Description" not in new_df.columns or new_df.empty:
            return new_df

        try:
            categories_df = pd.read_sql(
                "SELECT Modified_Description, Category, Subcategory, Subscription FROM categories",
                self.engine,
            )
        except Exception:
            # If the categories table is unavailable, return the original DataFrame
            return new_df

        if categories_df.empty:
            return new_df

        # Deduplicate and index by Description for fast mapping
        categories_df = categories_df.drop_duplicates(subset=["Modified_Description"]).set_index("Modified_Description")

        # Vectorized assignment: only update rows that have a match in categories
        desc_series = new_df["Modified_Description"]
        for col in target_cols:
            if col in categories_df.columns:
                mapped = desc_series.map(categories_df[col])
                mask = mapped.notna()
                if mask.any():
                    new_df.loc[mask, col] = mapped[mask]

        return new_df

    def convert_amount_to_float(self, df):
        df['Amount'] = df['Amount'].astype(str).apply(lambda x: '-' + x[:-2] if x.endswith('CR') else x)
        df['Amount'] = df['Amount'].str.replace(' ','').str.replace('$','').str.replace(',','').str.replace('"','').astype(float)
        return df

    def remove_columns(self, i, table_indices, header):
        if self.name.find(CITI_CARD) != -1:
            if len(table_indices) > 3:
                if 'payment' in header.lower():  
                    # Drop the 'Trans Date' column (Payments don't have a transaction date)
                    self.df_list[i].drop(self.df_list[i].columns[0], axis=1, inplace=True)
                else:
                    # Drop the 'Post Date' column
                    self.df_list[i].drop(self.df_list[i].columns[1], axis=1, inplace=True)
        if self.name.find(FIDELITY_VISA) != -1:
            self.df_list[i].loc[pd.isna(self.df_list[i].iloc[:, 1]), self.df_list[i].columns[1]] = self.df_list[i].iloc[:, 0]
            self.df_list[i].drop(self.df_list[i].columns[2], axis=1, inplace=True)
            self.df_list[i].drop(self.df_list[i].columns[0], axis=1, inplace=True)
        if self.name.find(CHASE_CARD) != -1 and len(table_indices) > 2:
            self.df_list[i].drop(self.df_list[i].columns[3], axis=1, inplace=True)

    def get_section(self, header, footer, table_indices):
        df = pd.DataFrame(columns=['Date', 'Description', 'Amount'])
        self.df_list = tabula.read_pdf(self.pdf_name, pages='all', area=[0,0,100,100], relative_area=True, multiple_tables=True, columns=table_indices)
        month_year = "".join(self.df_list[0])
        match = re.search(r'(?:19|20)\d{2}', str(month_year))
        year = int(match.group(0)) if match else datetime.now().year

        for i in range(len(self.df_list)):
            if self.name.upper() == CITI_CARD.upper() or (self.name.upper() == CHASE_CARD.upper() and header.startswith('^SHOP')):
                # Citi statements have a different format. The right side of the statement is unused.
                self.df_list[i].drop(self.df_list[i].columns[-1], axis=1, inplace=True)
            self.df_list[i]['Header'] = self.df_list[i].agg(lambda row: ''.join(str(x).replace(' ', '') for x in row if pd.notnull(x)), axis=1)
            start_df = self.df_list[i].index[self.df_list[i]['Header'] == header].tolist()
            if len(start_df) > 0:
                end_index = -1
                start_index = start_df[0] + 1
                self.df_list[i].drop(self.df_list[i].index[:start_index], inplace=True)
                self.df_list[i].reset_index(drop=True, inplace=True)
                #end_df = self.df_list[i][self.df_list[i].iloc[:,0].str.contains(footer, na=False, regex=True)].index
                end_df = self.df_list[i].index[self.df_list[i]['Header'] == footer].tolist()
                if len(end_df) > 0:
                    end_index = end_df[0]
                if footer == 'INTEREST C':
                    end_index = end_index - 1
                self.df_list[i].drop(self.df_list[i].index[end_index:], inplace=True)
                self.df_list[i].reset_index(drop=True, inplace=True)
                if not (self.name.find(CITI_CARD) != -1 and 'payment' in header.lower()):
                    self.df_list[i].dropna(subset=[self.df_list[i].columns[0]], inplace=True)
                    self.df_list[i] = self.df_list[i][self.df_list[i].iloc[:,0].str.contains(r'\d{2}/\d{2}', na=False, regex=True)]
                else:
                    self.df_list[i].dropna(subset=[self.df_list[i].columns[1]], inplace=True)
                    self.df_list[i] = self.df_list[i][self.df_list[i].iloc[:,1].str.contains(r'\d{2}/\d{2}', na=False, regex=True)]

                self.remove_columns(i, table_indices, header)

                self.df_list[i].drop('Header', axis=1, inplace=True)
                self.df_list[i].columns = ['Date', 'Description', 'Amount']
                df = safe_concat(df, self.df_list[i])
        self.fix_rolling_calendar(year, df)
        return df

    def fix_rolling_calendar(self, year, df):
        if not df.empty:
            reference_year = year  # e.g., your target calendar year starts in Jan 2024
            df['Parsed'] = pd.to_datetime(df['Date'] + '/2000', format='%m/%d/%Y')
            df['Date'] = df['Parsed'].apply(
                lambda x: x.replace(year=reference_year - 1) if x.month == 12 else x.replace(year=reference_year)
            )
            df.drop(columns=['Parsed'], inplace=True)

    def process_txns(self, extraction_func):
        df = pd.DataFrame(columns=CREDIT_HEADER)
        print(f'Processing {self.file_path}...')
        self.pdf_name = self.file_path
        df = extraction_func(df)
        df['Account'] = self.name
        df['Modified_Description'] = df['Description'].apply(CreditCard.cleanup_description)
        df = self.convert_amount_to_float(df)
        df = self.categorize(df)
        return df

    def find_statement_files(self):
        target_filenames = {f'{self.name}.pdf'}
        matching_files = []

        for root, dirs, files in os.walk(PDF_PATH):
            for file in files:
                if file in target_filenames:
                    matching_files.append(os.path.join(root, file))
        return matching_files
