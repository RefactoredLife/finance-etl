from app.processors.Activity import Activity
from app.processors.Holdings import Holdings
from app.common.config import DB_CONNECTION_STRING
from pymongo import MongoClient
import tabula
import pandas as pd

class Account:
    def __init__(self, name, number, statement_begin_date, statement_end_date, file_path, type, df):
        self.name = name
        self.number = number
        self.statement_begin_date = statement_begin_date
        self.statement_end_date = statement_end_date
        self.type = type
        self.df = df
        self.filename = file_path
        self.pages = self.set_pages()
        self.sections = self.get_sections()
        self.balance_date = statement_end_date.isoformat()

        if len(self.pages) == 0:
            self.value = 0.0
            return
        else:
            self.holdings = Holdings(self, self.pages, statement_begin_date)
            self.activity = Activity(self, self.pages, statement_begin_date, self.sections)

        self.sum = round(self.holdings.sum, 2) # Activity doesn't count in account value # + self.activity.sum, 2) 
        self.tia = round(self.activity.tia, 2)

    def get_sections(self):
        tabula_pages = [x + 1 for x in self.pages] # tabula is not 0 indexed
        dfs = tabula.read_pdf(self.filename, pages=tabula_pages, area=[0,0,100,100], relative_area=True, multiple_tables=True, columns=[250])
        unified_df = pd.DataFrame()
        for df in dfs:
            unified_df = pd.concat([unified_df, df], ignore_index=True) 
        unified_df.reset_index(inplace=True, drop=True)
        unified_df['remaining_columns'] = unified_df.fillna('').iloc[:, 1:].apply(lambda row: ' '.join(row.astype(str)), axis=1)
        filter = unified_df[((unified_df.iloc[:,-1]).str.contains(r'^\s*$', na=False, regex=True))]
        filter = filter[filter.fillna('(test)').iloc[:,0].str.contains(r'^[^-()#:.%@\d]*$', regex=True)]
        filter = filter[~filter.iloc[:, 0].str.contains(r"\+|Stock Funds|Holdings|^Activity$|Core Fund Activity|Investment Activity|Cash Management Activity|Settlement Account|MARKET|RESERVES|Common Stock|Date|Daily|Equity ETPs|Fixed Income ETPs|Other ETPs|Trades Pending Settlement|Cash Flow|Net Adjustments|Income Summary|Balance Details|program|ket|Debit Card Summary|David's Fool", na=False, regex=True)]
        filter = filter[~filter.iloc[:, 0].str.contains(r'\b[A-Z]+\b', na=False, regex=True)]
        return filter

    def save_to_db(self, db_name, df):
        db = MongoClient(DB_CONNECTION_STRING)[db_name]
        if df.empty == False:
            collection = db[self.name]
            collection.insert_many(df.to_dict('records'))

    def set_pages(self):
        pages = []
        for i, df in enumerate(self.df):
            if df.empty:
                continue
            account_filt = (df.fillna('').iloc[:,-1]).str.endswith(self.number, na=False)
            if not df[account_filt].empty:
                pages.append(i)
        return pages    

    def __str__(self) -> str:
        if hasattr(self, 'holdings') and hasattr(self, 'activity'):
            return f'{self.name}:\n{self.holdings}{self.activity}'
        elif hasattr(self, 'holdings'):
            return f'{self.name}:\n{self.holdings}'
        elif hasattr(self, 'activity'):
            return f'{self.name}:\n{self.activity}'
        else:
            return ""
