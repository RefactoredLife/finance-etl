from app.processors.CreditCard import CreditCard
from app.common.config import PDF_PATH, CITI_CARD, CITI_PURCHASE_HEADER, CITI_PURCHASE_FOOTER, CITI_PAYMENT_HEADER, CITI_PAYMENT_FOOTER, PDF_CITI_ANNUAL
from app.common.utils import *
import pandas as pd
import tabula

class Citi(CreditCard):
    def __init__(self, callback=None):
        super().__init__(CITI_CARD, callback)
        self.df = self.df[self.df['Account'] == self.name]

    def extract_section(self, df, year, month):
        if year >= 2015 and year <= 2021:
            if month == 12: # Only process annual statements for December (Once a year)
                df = safe_concat(df, self.get_citi_annual('^Date$', '^Date$', [95,355, 410], year))
                #TODO: Payments missing when using the get_citi_annual function
        else:
            df = safe_concat(df, self.get_section(CITI_PURCHASE_HEADER.replace(' ',''), CITI_PURCHASE_FOOTER.replace(' ',''), [101,124,355, 410], year))
            df = safe_concat(df, self.get_section(CITI_PAYMENT_HEADER.replace(' ',''), CITI_PAYMENT_FOOTER.replace(' ',''), [101,125,355,410], year))
        return df

    def get_citi_annual(self, header, footer, table_indices, year):
        df = pd.DataFrame(columns=['Date', 'Description', 'Amount'])
        self.df_list = tabula.read_pdf(f'{PDF_PATH}/{year}/{PDF_CITI_ANNUAL}', pages='all', area=[0,0,100,100], relative_area=True, multiple_tables=True, columns=table_indices)
        for i in range(len(self.df_list)):
            pattern = r'^(Jan\.?|Feb\.?|Mar\.?|Apr\.?|May\.?|Jun\.?|Jul\.?|Aug\.?|Sep\.?|Oct\.?|Nov\.?|Dec\.?) \d{1,2}, \d{4}$'
            self.df_list[i] = self.df_list[i][self.df_list[i].iloc[:, 0].astype(str).str.match(pattern, na=False)]
            self.df_list[i].drop(self.df_list[i].columns[3], axis=1, inplace=True)

            col = self.df_list[i].iloc[:, 0].astype(str).str.replace(r'(?<=\b[A-Za-z]{3})\.', '', regex=True)
            self.df_list[i].iloc[:, 0] = pd.to_datetime(col, format='%b %d, %Y', errors='coerce')

            self.df_list[i].iloc[:,0] = pd.to_datetime(self.df_list[i].iloc[:,0], format='%b %d, %Y', errors='coerce')
            if not (self.name.find(CITI_CARD) != -1 and 'payment' in header.lower()):
                self.df_list[i].dropna(subset=[self.df_list[i].columns[0]], inplace=True)
                self.df_list[i] = self.df_list[i][self.df_list[i].iloc[:,0].astype(str).str.contains(r'\d{4}-\d{2}-\d{2}', na=False, regex=True)]
            else:
                self.df_list[i].dropna(subset=[self.df_list[i].columns[1]], inplace=True)
                self.df_list[i] = self.df_list[i][self.df_list[i].iloc[:,1].astype(str).str.contains(r'\d{4}-\d{2}-\d{2}', na=False, regex=True)]

            self.df_list[i].columns = ['Date', 'Description', 'Amount']
            df = safe_concat(df, self.df_list[i])
        df = self.convert_amount_to_float(df)
        df['Date'] = pd.to_datetime(df['Date'])
        return df
    
    def get_new_data(self, credit):
        df = self.process_txns(self.extract_section)
        credit = safe_concat(credit, df)
        return credit
