import pandas as pd
from app.processors.sections.Section import Section

class ExchangeTradedProducts(Section):
    def __init__(self, account, pages, statement_begin_date):
        super().__init__(account, 'etp', statement_begin_date, pages, amount_column_index = 4)
        self.set_table()
        self.set_sum()

    def set_table(self):
        if self.header_filter.empty:
            self.df = pd.DataFrame(columns=self.column_header)
            return 

        header_index = self.header_filter.index[0]

        footer_index = self.footer_filter.index[0]
        self.df = self.df.iloc[header_index+1:footer_index-1,:]
        # Filter out rows where Description is NaN and Quantity is NaN
        self.df = self.df[~(pd.isna(self.df['Description']) & pd.isna(self.df['Quantity']))] 
        self.df = self.df[~self.df['Description'].str.contains(r'^Total|\(continued\)', na=False)]
        self.df = self.flatten_table()
        self.df = self.df[self.df.fillna('').iloc[:,4].str.contains(r'^.*[0-9]+\.[0-9]{2}$', na=False)]
        self.df = self.df[pd.notna(self.df.iloc[:, 0])]
        self.convert_column_to_float(self.column_header[self.amount_column_index])        
        self.convert_column_to_float('Unrealized_Gain/Loss')        
        self.df.loc[self.df['EAI_($)_/_EY_(%)'] == '-', 'EAI_($)_/_EY_(%)'] = '0.0'
        self.convert_column_to_float('EAI_($)_/_EY_(%)')
        self.include_year()
if __name__ == '__main__':
    print('hello')
