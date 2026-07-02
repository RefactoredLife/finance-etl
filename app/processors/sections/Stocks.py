import pandas as pd
from app.processors.sections.Section import Section

class Stocks(Section):
    def __init__(self, account, pages, statement_begin_date):
        super().__init__(account, 'stock', statement_begin_date, pages, amount_column_index = 4)
        self.set_table()
        self.set_sum()

    def set_table(self):
        if self.header_filter.empty:
            self.df = pd.DataFrame(columns=self.column_header)
            return 

        header_index = self.header_filter.index[0]

        footer_index = self.footer_filter.index[0]
        self.df = self.df.iloc[header_index+1:footer_index,:]

        self.df = self.df[~self.df['Description'].str.contains(r'\(continued\)|Holdings|MANUFACTURING SPON', na=False)]
        self.df = self.flatten_table()
        self.df = self.df[self.df.fillna('').iloc[:,4].str.contains(r'^.*[0-9]+\.[0-9]{2}$', na=False)]

        self.convert_column_to_float(self.column_header[self.amount_column_index])        
        self.convert_column_to_float('Unrealized_Gain/Loss')        
        self.df.loc[self.df['EAI_($)_/_EY_(%)'] == '-', 'EAI_($)_/_EY_(%)'] = '0.0'
        self.convert_column_to_float('EAI_($)_/_EY_(%)')        
        self.include_year() 
    def set_market_value_formula(self):
        df = self.df.copy()
        # Set data type of Market Value to string
        df.iloc[:, 4] = df.iloc[:, 4].astype(str)
        # Loop through df index
        for i in range(len(df)):
            if df.iloc[i, 0] != '':
                # Extract the ticker from the description inside parenthesis
                ticker = df.iloc[i, 0].split('(')[-1].split(')')[0]
                # Set the market value formula
                df.iloc[i, 4] = f'=GOOGLEFINANCE("{ticker}")*{df.iloc[i, 2].replace(",", "")}'
        return df

if __name__ == '__main__':
    print('Hello')
