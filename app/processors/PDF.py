import tabula
from app.processors.Account import Account
from app.processors.Portfolio import Portfolio
import pandas as pd
from app.common.config import (
    PDF_FILE_RETIREMENT,
    PDF_FILE_SPOUSE,
    PDF_FILE_TAXABLE,
    PDF_PATH,
)
from app.common.db import get_mariadb_engine
from datetime import datetime
import logging
import re
from sqlalchemy.exc import SQLAlchemyError

class PDF:
    def __init__(self, type, name):
        self.type = type
        self.name = name
        self.sum = 0.0
        account_column_index = 650
        self.accounts = []
        self.df = tabula.read_pdf(self.name, pages='all', area=[0,0,100,100], relative_area=True, multiple_tables=True, columns=[account_column_index])
        self.portfolio = Portfolio(self.df)
        self.month = self.portfolio.period_begin_date.month
        self.year = self.portfolio.period_begin_date.year
        if getattr(self.portfolio, "account_number", None) is None:
            self.set_accounts_table() 

        for account, number in self.account_name_number.items():
            self.accounts.append(Account(account, number, self.portfolio.period_begin_date, self.portfolio.period_end_date, self.name, type, self.df))
            if hasattr(self.accounts[-1], "sum"):
                self.sum = self.sum + self.accounts[-1].sum
        self.sum = round(self.sum, 2)
        self.statement_info = [] 
        self.pages = len(self.df)
        try:
            assert self.sum == self.net_portfolio_value(), f'Portfolio Value {self.sum} <> Actual {self.net_portfolio_value()}, Difference: {self.net_portfolio_value() - self.sum}'
        except AssertionError as assertion:
            logging.error(f'Assertion: {assertion}')
            logging.error(self)
            exit(0)
    
    def set_bank(self):
        first_column = self.df[0].iloc[:, 0]
        column_str = first_column.dropna().astype(str)
        has_fidelity_envelope = (
            column_str.str.contains("Envelope #", na=False)
            | column_str.str.contains("Fidelity", na=False)
        ).any()
        self.bank = "Fidelity" if has_fidelity_envelope else "TDW"

    def set_accounts_table(self):
        df = tabula.read_pdf(self.name, pages='2', area=[0,0,100,100], relative_area=True, multiple_tables=True, columns=[40,350,410,650])[0]
        df.columns = ['Page','Account_Type_Name', 'Account_Number','Beginning_Value','Ending_Value']
        for i in range(1, len(df)):
            if pd.isna(df.loc[i, 'Page']):
                prev_name = df.loc[i-1, 'Account_Type_Name']
                current_name = df.loc[i, 'Account_Type_Name']
                df.loc[i-1, 'Account_Type_Name'] = f"{prev_name} {current_name}"

        df = df[3:]
        df = df[~df['Page'].isna()]
        self.rename_multiple_account(df, 'UTMA')
        self.rename_multiple_account(df, 'ROTH')
        self.rename_multiple_account(df, 'TRADITIONAL')
        self.rename_multiple_account(df, 'ROLLOVER')
        self.rename_multiple_account(df, 'CASH')
        self.rename_multiple_account(df, 'HEALTH')
        self.rename_multiple_account(df, 'INDIVIDUAL')

        df['Ending_Value'] = df['Ending_Value'].replace(r'[\$,]', '', regex=True)
        df['Beginning_Value'] = (
            df['Beginning_Value']
            .replace('-', '0.0')               # replace placeholder dash with numeric string
            .replace('[\$,]', '', regex=True)  # remove $ and commas
        )

        df['Beginning_Value'] = pd.to_numeric(df['Beginning_Value'], errors='coerce')
        df['Ending_Value'] = pd.to_numeric(df['Ending_Value'], errors='coerce')
        df = df.dropna(subset=['Ending_Value'])
        df.reset_index(drop=True, inplace=True)
        account_names = df['Account_Type_Name'].dropna().tolist()
        account_numbers = df['Account_Number'].dropna().tolist()
        self.account_names = account_names
        self.account_name_number = dict(zip(account_names, account_numbers))
        self.save_to_mariadb(df)

    def save_to_mariadb(self, df):
        if not df.empty:
            payload = df.copy()
            payload['Page'] = pd.to_numeric(payload['Page'], errors='coerce')
            payload['statement_type'] = self.type
            payload['period_begin_date'] = self.portfolio.period_begin_date
            payload['period_end_date'] = self.portfolio.period_end_date
            payload['source_name'] = self.name
            payload['ingested_at'] = datetime.utcnow()

            try:
                payload.to_sql(
                    'accounts',
                    con=get_mariadb_engine(),
                    if_exists='append',
                    index=False,
                    method='multi',
                )
            except SQLAlchemyError as exc:
                logging.error(f"Failed to store Account dataframe: {exc}")

    def rename_multiple_account(self, df, from_name, *, contains=True, case=False):
        """
        Rename rows whose Account_Type_Name matches `from_name` (substring by default)
        to `from_name_<last4(Account_Number)>`.

        contains=True  -> substring/regex match (like str.contains)
        contains=False -> exact match
        case=False     -> case-insensitive when contains=True
        """
        if contains:
            mask = df['Account_Type_Name'].str.contains(from_name, case=case, na=False, regex=True)
        else:
            mask = (df['Account_Type_Name'] == from_name)

        # Per-row suffix from Account_Number (cast to str for safety)
        suffix = df['Account_Number'].astype(str).str[-4:].fillna('')

        # Vectorized assignment
        df.loc[mask, 'Account_Type_Name'] = from_name + '_' + suffix[mask]
        return df

    def net_portfolio_value(self):
        if self.type == 'Taxable':
            filt = (self.df[0].iloc[:,0]+self.df[0].iloc[:,1]).str.contains('Portfolio Value:', na=False)   
            row = self.df[0][filt].iloc[0,0]+self.df[0][filt].iloc[0,1]
            portfolio_value = row.split('Portfolio Value:')[-1].replace('$','').replace(',','')
            return float(portfolio_value)
        if self.type == 'My_Retirement':
            filt = self.df[0].iloc[:,0].str.contains(r'Your Account Value:|THE BANK OF NEW YORK MELLON', na=False, regex=True)   
            if not pd.isna(self.df[0][filt].iloc[0,1]):
                portfolio_value = self.df[0][filt].iloc[0,1].replace('$','').replace(',','')
            else:
                portfolio_value = self.df[0][filt].iloc[1,1].replace('$','').replace(',','')
            return float(portfolio_value)

        return 0.0

    def diff(self, date1, date2):
        if isinstance(date1, datetime):
            date1 = date1.date()
        date2 = datetime.strptime(date2, '%m/%d/%Y').date()
        return date2 - date1
    def set_name(self):
        if 'Taxable' in self.type:
            self.name = f'{PDF_PATH}/{self.year}/{self.month}/{PDF_FILE_TAXABLE}'
        else:
            if 'My_Retirement' in self.type:
                self.name = f'{PDF_PATH}/{self.year}/{self.month}/{PDF_FILE_RETIREMENT}'
            elif 'Spousal_Retirement' in self.type:
                self.name = f'{PDF_PATH}/{self.year}/{self.month}/{PDF_FILE_SPOUSE}'

    def lookup_ticker(self, cusip, name):
        return 'UNKN'
    def __str__(self):
        return_str = ''
        for account in self.accounts:
            return_str = return_str + str(account)
        return return_str

if __name__ == '__main__':
    file_path = "/Volumes/Data/finance/statements/2017/1/Fidelity Consolidated.pdf"
    pdf = PDF('Taxable', file_path)
    exit(0)

    #from app.modules.PDF import PDF 
    for year in range(2017,2017):
        for month in range(1,13):
            try:
                pdf = PDF('Taxable', month, year)
                pdf.set_accounts_table()
                print(f"{month}/{year} ---> {pdf.accounts_df['Ending_Value'].sum()}")
                print("===========================================")
                print(pdf.accounts_df.to_string())
            except FileNotFoundError as e:
                pass
    exit(0)

    for account in pdf.accounts:
        print(account.name)
        if account.holdings.stocks.df.empty:
            continue
        df = account.holdings.stocks.df[account.holdings.stocks.df['Account'] == account.name]
        if df.empty:
            continue
        print(df.sum()['Ending_Market_Value'])
    print('done')
