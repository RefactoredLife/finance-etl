from app.processors.CreditCard import CreditCard
from app.common.config import CHASE_CARD, CHASE_PURCHASE_HEADER, CHASE_PURCHASE_FOOTER, CHASE_PAYMENT_HEADER, CHASE_PAYMENT_FOOTER
from app.common.utils import *

class ChaseVisa(CreditCard):
    def __init__(self, callback=None):
        super().__init__(CHASE_CARD, callback)
        self.df = self.df[self.df['Account'] == self.name]

    def extract_section(self, df, year, month):
        df = safe_concat(df, self.get_section(CHASE_PURCHASE_HEADER.replace(' ',''), CHASE_PURCHASE_FOOTER.replace(' ',''), [97,450], year))
        df = safe_concat(df, self.get_section(CHASE_PAYMENT_HEADER.replace(' ',''), CHASE_PAYMENT_FOOTER.replace(' ',''), [97,450], year))
        #Bug in the get_section function, it is using reward points as dollar amount. But we can ignore stuff bought using rewards points
        #rewards_df = self.get_section('^SHOP W$', '0000001', [80,390,450], year)
        #df = safe_concat(df, rewards_df)
        return df
    
    def get_new_data(self, credit):
        df = self.process_txns(self.extract_section)
        credit = safe_concat(credit, df)
        return credit
