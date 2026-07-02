import pandas as pd 
from app.processors.sections.Section import Section

class DividendsInterestAndOtherIncome(Section):
    def __init__(self, account, pages, statement_begin_date):
        super().__init__(account, 'dioi', statement_begin_date, pages, amount_column_index = 6)
        self.set_table()
        self.set_sum()

    def set_table(self):
        if self.header_filter.empty:
            self.df = pd.DataFrame(columns=self.column_header)
            return 

        header_index = self.header_filter.index[0]

        if self.footer_filter.empty:
            self.df = pd.DataFrame(columns=self.column_header)
            return 
        footer_index = self.footer_filter.index[0]
        self.df = self.df.iloc[header_index+1:footer_index,:]
        self.df = self.df[self.df.fillna('').iloc[:,3].str.contains(self.selector, na=False, regex=True)]
        self.df.loc[self.df.iloc[:, 3] == 'Distribution', self.df.columns[6]] = '0.0'
        self.convert_column_to_float(self.column_header[self.amount_column_index])        
        self.include_year()
