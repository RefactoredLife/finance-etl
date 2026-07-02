from app.processors.sections.Section import Section

class CoreAccount(Section):
    def __init__(self, account, pages, statement_begin_date):
        super().__init__(account, 'core_account', statement_begin_date, pages, amount_column_index = 4)

        yield_filter = self.df[self.df.fillna('').iloc[:,0].str.contains('7-day yield:')]
        if yield_filter.empty:
            self.mm_yield = 0.0
        else:
            self.mm_yield = float(yield_filter.iloc[0,0].split(':')[-1].strip('%'))

        self.set_table()
        self.set_sum()        

    def set_table(self):
        if self.header_filter.empty:
            self.df = self.df[self.df.fillna('').iloc[:,0].str.startswith('Ending Balance')]
            if not self.df.empty:
                self.df.iloc[0,4] = self.df.iloc[0,1]
                self.convert_holdings_to_float()
            return

        header_index = self.header_filter.index[0]

        footer_index = self.footer_filter.index[0]
        self.df = self.df.iloc[header_index+1:footer_index-1,:]
        self.df = self.df[self.df.fillna('').iloc[:,4].str.contains(r'^.*[0-9]+\.[0-9]{2}$', na=False)]
        self.convert_column_to_float(self.column_header[self.amount_column_index])        
        self.df.loc[self.df['EAI_($)_/_EY_(%)'] == '-', 'EAI_($)_/_EY_(%)'] = '0.0'
        self.convert_column_to_float('EAI_($)_/_EY_(%)')   
        self.convert_column_to_float('Beginning_Market_Value')
        self.include_year()
if __name__ == '__main__':
    from app.processors.Holdings import Holdings 
