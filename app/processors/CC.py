import pandas as pd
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
    SPECIFIC_DESCRIPTION_MAPPINGS,
)
from app.common.db import get_mariadb_engine
from app.common.utils import safe_concat
import re
import tabula
from datetime import datetime

class CC:
    def __init__(self, bank, user_id, cc_pdf_table_info, pdf_path):
        self.bank = bank
        self.user_id = user_id
        self.pdf_path = pdf_path
        self.cc_pdf_table_info = cc_pdf_table_info
        self.transactions = pd.DataFrame(columns=['Date','Description','Modified_Description','Amount','Category','Subcategory','Subscription'])
        self.balance = 0.0
        self._engine = None
        self.df = self.process_txns()

    @property
    def engine(self):
        if self._engine is None:
            self._engine = get_mariadb_engine()
        return self._engine
    def normalize_description(self, description):
        if description is None:
            return description
        for keyword, replacement in SPECIFIC_DESCRIPTION_MAPPINGS.items():
            if keyword in str(description).upper():
                return replacement
        return description
    def cleanup_description(self, description: str = "") -> str:
        # Treat NaN/None as empty string
        if pd.isna(description):
            updated_description = ""
        else:
            updated_description = str(description)
        # Apply regex-based mappings
        for pattern, replacement in DESCRIPTION_MAPPINGS.items():
            updated_description = re.sub(pattern, replacement, updated_description, flags=re.IGNORECASE)

        updated_description = self.normalize_description(updated_description)
        return updated_description.strip()
    def charge(self, dt, desc, amount):
        category, subcategory, subscription = self.categorize_txn(desc)
        self.transactions.loc[len(self.transactions)] = [dt, desc, self.cleanup_description(desc), amount, category, subcategory, subscription]
        self.balance = self.balance + amount
    def credit(self, dt, desc, amount):
        category, subcategory, subscription = self.categorize_txn(desc)
        self.transactions.loc[len(self.transactions)] = [dt, desc, self.cleanup_description(desc), -amount, category, subcategory, subscription]
        self.balance = self.balance + amount
    def categorize_txn(self, desc):
        cleaned_desc = self.cleanup_description(desc)

        if cleaned_desc is None or str(cleaned_desc).strip() == "":
            return ("UNKNOWN", "UNKNOWN", "UNKNOWN")

        try:
            query = (
                "SELECT Category, Subcategory, Subscription "
                "FROM categories WHERE Modified_Description = %(md)s LIMIT 1"
            )
            df = pd.read_sql(query, self._engine, params={"md": cleaned_desc})
            if not df.empty:
                row = df.iloc[0]
                cat = row.get("Category") if pd.notna(row.get("Category")) else "UNKNOWN"
                sub = row.get("Subcategory") if pd.notna(row.get("Subcategory")) else "UNKNOWN"
                subsc = row.get("Subscription") if pd.notna(row.get("Subscription")) else "UNKNOWN"
                return (str(cat), str(sub), str(subsc))
        except Exception:
            pass

        return ("UNKNOWN", "UNKNOWN", "UNKNOWN")
    def categorize_table(self, df):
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
    def fix_rolling_calendar(self, year, df):
        if not df.empty:
            reference_year = year  # e.g., your target calendar year starts in Jan 2024
            df['Parsed'] = pd.to_datetime(df['Date'] + '/2000', format='%m/%d/%Y')
            df['Date'] = df['Parsed'].apply(
                lambda x: x.replace(year=reference_year - 1) if x.month == 12 else x.replace(year=reference_year)
            )
            df.drop(columns=['Parsed'], inplace=True)
    def remove_columns(self, i, table_indices, header):
        if self.bank.find(CITI_CARD) != -1:
            if len(table_indices) > 3:
                if 'payment' in header.lower():  
                    # Drop the 'Trans Date' column (Payments don't have a transaction date)
                    self.df_list[i].drop(self.df_list[i].columns[0], axis=1, inplace=True)
                else:
                    # Drop the 'Post Date' column
                    self.df_list[i].drop(self.df_list[i].columns[1], axis=1, inplace=True)
        if self.bank.find(FIDELITY_VISA) != -1:
            self.df_list[i].loc[pd.isna(self.df_list[i].iloc[:, 1]), self.df_list[i].columns[1]] = self.df_list[i].iloc[:, 0]
            self.df_list[i].drop(self.df_list[i].columns[2], axis=1, inplace=True)
            self.df_list[i].drop(self.df_list[i].columns[0], axis=1, inplace=True)
        if self.bank.find(CHASE_CARD) != -1 and len(table_indices) > 2:
            self.df_list[i].drop(self.df_list[i].columns[3], axis=1, inplace=True)
    def convert_amount_to_float(self, df):
        df['Amount'] = df['Amount'].astype(str).apply(lambda x: '-' + x[:-2] if x.endswith('CR') else x)
        df['Amount'] = df['Amount'].str.replace(' ','').str.replace('$','').str.replace(',','').str.replace('"','').astype(float)
        return df
    def get_section(self, header, footer, table_indices):
        df = pd.DataFrame(columns=['Date', 'Description', 'Amount'])
        self.df_list = tabula.read_pdf(self.pdf_name, pages='all', area=[0,0,100,100], relative_area=True, multiple_tables=True, columns=table_indices)
        month_year = "".join(self.df_list[0])
        match = re.search(r'(?:19|20)\d{2}', str(month_year))
        year = int(match.group(0)) if match else datetime.now().year

        for i in range(len(self.df_list)):
            if self.bank.upper() == CITI_CARD.upper() or (self.bank.upper() == CHASE_CARD.upper() and header.startswith('^SHOP')):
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
                if not (self.bank.find(CITI_CARD) != -1 and 'payment' in header.lower()):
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
    def process_txns(self):
        df = pd.DataFrame(columns=CREDIT_HEADER)
        print(f'Processing {self.pdf_path}...')
        #year = int(self.file_path.split('/')[-3])
        #month = int(self.file_path.split('/')[-2])
        self.pdf_name = self.pdf_path
        df = safe_concat(df, self.get_section(self.cc_pdf_table_info[self.bank]["purchase_header"].replace(' ',''), self.cc_pdf_table_info[self.bank]["purchase_footer"].replace(' ',''), self.cc_pdf_table_info[self.bank]["purchase_indices"]))
        df = safe_concat(df, self.get_section(self.cc_pdf_table_info[self.bank]["payment_header"].replace(' ',''), self.cc_pdf_table_info[self.bank]["payment_footer"].replace(' ',''), self.cc_pdf_table_info[self.bank]["payment_indices"]))
        df['Account'] = self.bank
        df['Modified_Description'] = df['Description'].apply(self.cleanup_description)
        df = self.convert_amount_to_float(df)
        df = self.categorize_table(df)
        return df    
