from pymongo import MongoClient
from app.processors.sections.Bonds import Bonds
from app.processors.sections.CoreAccount import CoreAccount
from app.processors.sections.ExchangeTradedProducts import ExchangeTradedProducts
from app.processors.sections.MutualFunds import MutualFunds
from app.processors.sections.Options import Options
from app.processors.sections.Other import Other
from app.processors.sections.Stocks import Stocks

class Holdings():
    def __init__(self, account, pages, statement_begin_date):
        self.account = account
        self.pages = pages
        self.statement_begin_date = statement_begin_date
        self.header = 'Holdings'
        self.footer = 'Total Holdings'

        self.core_account = CoreAccount(account, pages, statement_begin_date)
        self.mutual_funds = MutualFunds(account, pages, statement_begin_date)
        self.stocks = Stocks(account, pages, statement_begin_date)
        self.bonds = Bonds(account, pages, statement_begin_date)
        self.options = Options(account, pages, statement_begin_date)
        self.other = Other(account, pages, statement_begin_date)
        self.etp = ExchangeTradedProducts(account, pages, statement_begin_date)

        self.sum = self.core_account.sum + \
                    self.stocks.sum + \
                    self.bonds.sum + \
                    self.options.sum + \
                    self.other.sum + \
                    self.mutual_funds.sum + \
                    self.etp.sum

        #self.db = MongoClient(DB_CONNECTION_STRING)['portfolio']
        #self.save_to_db()
    def save_to_db(self):
        if self.stocks.df.empty == False:
            self.db.holdings.insert_many(self.stocks.df.to_dict('records'))
        if self.bonds.df.empty == False:
            self.db.holdings.insert_many(self.bonds.df.to_dict('records'))
        if self.options.df.empty == False:
            self.db.holdings.insert_many(self.options.df.to_dict('records'))
        if self.other.df.empty == False:
            self.db.holdings.insert_many(self.other.df.to_dict('records'))
        if self.etp.df.empty == False:
            self.db.holdings.insert_many(self.etp.df.to_dict('records'))
    def __str__(self):
        return_str = ''
        if self.core_account.sum != self.core_account.subtotal:
            return_str = f'Core Account: {self.core_account.sum} == Expected {self.core_account.subtotal}\n'
        if self.stocks.sum != self.stocks.subtotal:
            return_str = f'Stocks: {self.stocks.sum} == Expected {self.stocks.subtotal}\n'
        if self.bonds.sum != self.bonds.subtotal:
            return_str = f'Bonds: {self.bonds.sum} == Expected {self.bonds.subtotal}\n'
        if self.options.sum != self.options.subtotal:
            return_str = f'Options: {self.options.sum} == Expected {self.options.subtotal}\n'
        if self.other.sum != self.other.subtotal:
            return_str = f'Other: {self.other.sum} == Expected {self.other.subtotal}\n'
        if self.etp.sum != self.etp.subtotal:
            return_str = f'Exchange Traded Products: {self.etp.sum} == Expected {self.etp.subtotal}\n'

        return return_str

if __name__ == '__main__':    
    print('Hello')    
    #assert account.holdings_df.empty == False
