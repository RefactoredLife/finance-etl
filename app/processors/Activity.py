from pymongo import MongoClient
from app.common.config import DB_CONNECTION_STRING

#import tabula
from app.processors.sections.BillPayments import BillPayments
from app.processors.sections.CheckingActivity import CheckingActivity
from app.processors.sections.Contributions import Contributions
from app.processors.sections.CoreAccount import CoreAccount
from app.processors.sections.DebitCardActivity import DebitCardActivity
from app.processors.sections.Deposts import Deposits
from app.processors.sections.DividendsInterestAndOtherIncome import DividendsInterestAndOtherIncome
from app.processors.sections.Distributions import Distributions
from app.processors.sections.ExchangeTradedProducts import ExchangeTradedProducts
from app.processors.sections.ExchangesIn import ExchangesIn
from app.processors.sections.ExchangesOut import ExchangesOut
from app.processors.sections.FeesandCharges import FeesandCharges
from app.processors.sections.MarginInterest import MarginInterest
from app.processors.sections.MutualFunds import MutualFunds
from app.processors.sections.Options import Options
from app.processors.sections.Other import Other
from app.processors.sections.OtherActivityIn import OtherActivityIn
from app.processors.sections.OtherActivityOut import OtherActivityOut
from app.processors.sections.Section import Section
from app.processors.sections.SecuritiesBoughtAndSold import SecuritiesBoughtAndSold
from app.processors.sections.SecuritiesTransferredIn import SecuritiesTransferredIn
from app.processors.sections.SecuritiesTransferredOut import SecuritiesTransferredOut
from app.processors.sections.Stocks import Stocks
from app.processors.sections.TaxesWithheld import TaxesWithheld
from app.processors.sections.TransfersBetweenFidelityAccounts import TransfersBetweenFidelityAccounts
from app.processors.sections.Withdrawals import Withdrawals

#Holdings
from app.processors.sections.Bonds import Bonds
#import pandas as pd

class Activity():
    def __init__(self, account, pages, statement_begin_date, sections):
        self.account = account
        self.pages = pages
        self.statement_begin_date = statement_begin_date
        self.header = 'Activity'
        self.footer = 'Estimated Cash Flow'
        self.tia = 0.0
        self.tcma = 0.0

        self.sections = self.build_section_list(sections)

        #self.save_to_db()

    def build_section_list(self, sections):
        section_dict = {}
        for section_name in sections.iloc[:,0].values:
            if sections[sections.iloc[:,0]==section_name].index.size > 0:
                class_name = section_name.replace(' ','').replace('&','And').replace(',','')
                section_obj = globals()[class_name](self.account, self.pages, self.statement_begin_date)
                if section_name in ['Core Account','Stocks','Bonds','Options','Other','Exchange Traded Products']:
                    self.tcma = self.tcma + section_obj.sum
                else:
                    self.tia = self.tia + section_obj.sum
                section_dict[section_name] = section_obj
        return section_dict

    def save_to_db(self):
        retries = 0
        for i in range(0, 3):
            try:
                self.db = MongoClient(DB_CONNECTION_STRING)['portfolio']
                break
            except Exception as e:
                print('Retrying...')
                retries = retries + 1
                if retries == 3:
                    raise e
                continue
        if self.security_bought_and_sold.df.empty == False:
            self.db.activity.insert_many(self.security_bought_and_sold.df.to_dict('records'))
        if self.dividends_interest_and_other_income.df.empty == False:
            self.db.activity.insert_many(self.dividends_interest_and_other_income.df.to_dict('records'))
        if self.exchanges_in.df.empty == False:
            self.db.activity.insert_many(self.exchanges_in.df.to_dict('records'))
        if self.exchanges_out.df.empty == False:
            self.db.activity.insert_many(self.exchanges_out.df.to_dict('records'))
        if self.other_activity_in.df.empty == False:
            self.db.activity.insert_many(self.other_activity_in.df.to_dict('records'))
        if self.other_activity_out.df.empty == False:
            self.db.activity.insert_many(self.other_activity_out.df.to_dict('records'))
        if self.deposits.df.empty == False:
            self.db.activity.insert_many(self.deposits.df.to_dict('records'))
        if self.withdrawals.df.empty == False:
            self.db.activity.insert_many(self.withdrawals.df.to_dict('records'))
        if self.contributions.df.empty == False:
            self.db.activity.insert_many(self.contributions.df.to_dict('records'))
        if self.bill_payments.df.empty == False:
            self.db.activity.insert_many(self.bill_payments.df.to_dict('records'))
        if self.fees_and_charges.df.empty == False:
            self.db.activity.insert_many(self.fees_and_charges.df.to_dict('records'))
        if self.debit_card_activity.df.empty == False:
            self.db.activity.insert_many(self.debit_card_activity.df.to_dict('records'))
        if self.checking_activity.df.empty == False:
            self.db.activity.insert_many(self.checking_activity.df.to_dict('records'))

    def __str__(self):
        return_str = ''
        for section_name in self.sections.keys():
            if self.sections[section_name].sum != self.sections[section_name].subtotal:
                return_str = return_str + f'{section_name}: {self.sections[section_name].sum} == Expected {self.sections[section_name].subtotal}\n'
        return return_str

        if self.security_bought_and_sold.sum != self.security_bought_and_sold.subtotal:
            return_str = f'Securities Bought & Sold: {self.security_bought_and_sold.sum} == Expected {self.security_bought_and_sold.subtotal}\n'
        if self.dividends_interest_and_other_income.sum != self.dividends_interest_and_other_income.subtotal:
            return_str = return_str + f'Dividends, Interest & Other Income: {self.dividends_interest_and_other_income.sum} == Expected {self.dividends_interest_and_other_income.subtotal}\n'
        if self.exchanges_in.sum != self.exchanges_in.subtotal:
            return_str = return_str + f'Exchanges In: {self.exchanges_in.sum} == Expected {self.exchanges_in.subtotal}\n'
        if self.exchanges_out.sum != self.exchanges_out.subtotal:
            return_str = return_str + f'Exchanges Out: {self.exchanges_out.sum} == Expected {self.exchanges_out.subtotal}\n'
        if self.other_activity_in.sum != self.other_activity_in.subtotal:
            return_str = return_str + f'Other Activity In: {self.other_activity_in.sum} == Expected {self.other_activity_in.subtotal}\n'
        if self.other_activity_out.sum != self.other_activity_out.subtotal:
            return_str = return_str + f'Other Activity Out: {self.other_activity_out.sum} == Expected {self.other_activity_out.subtotal}\n'
        if self.deposits.sum != self.deposits.subtotal:
            return_str = return_str + f'Deposits: {self.deposits.sum} == Expected {self.deposits.subtotal}\n'
        if self.withdrawals.sum != self.withdrawals.subtotal:
            return_str = return_str + f'Withdrawals: {self.withdrawals.sum} == Expected {self.withdrawals.subtotal}\n'
        if self.contributions.sum != self.contributions.subtotal:
            return_str = return_str + f'Contributions: {self.contributions.sum} == Expected {self.contributions.subtotal}\n'
        if self.distributions.sum != self.distributions.subtotal:
            return_str = return_str + f'Distributions: {self.distributions.sum} == Expected {self.distributions.subtotal}\n'
        if self.taxes_withheld.sum != self.taxes_withheld.subtotal:
            return_str = return_str + f'Taxes Withheld: {self.taxes_withheld.sum} == Expected {self.taxes_withheld.subtotal}\n'
        if self.bill_payments.sum != self.bill_payments.subtotal:
            return_str = return_str + f'Bill Payments: {self.bill_payments.sum} == Expected {self.bill_payments.subtotal}\n'
        if self.fees_and_charges.sum != self.fees_and_charges.subtotal:
            return_str = return_str + f'Fees and Charges: {self.fees_and_charges.sum} == Expected {self.fees_and_charges.subtotal}\n'
        if self.debit_card_activity.sum != self.debit_card_activity.subtotal:
            return_str = return_str + f'Debit Card Activity: {self.debit_card_activity.sum} == Expected {self.debit_card_activity.subtotal}\n'
        if self.checking_activity.sum != self.checking_activity.subtotal:
            return_str = return_str + f'Checking Activity: {self.checking_activity.sum} == Expected {self.checking_activity.subtotal}\n'
        if self.margin_interest.sum != self.margin_interest.subtotal:
            return_str = return_str + f'Margin Interest: {self.margin_interest.sum} == Expected {self.margin_interest.subtotal}\n'
        return return_str

if __name__ == '__main__':    
    print('Hello')    
