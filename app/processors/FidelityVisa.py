import re
import pandas as pd
from app.processors.CreditCard import CreditCard
from app.common.config import DESCRIPTION_MAPPINGS, SPECIFIC_DESCRIPTION_MAPPINGS, PDF_PATH, FIDELITY_VISA, FIDELITY_VISA_PURCHASE_HEADER, FIDELITY_VISA_PURCHASE_FOOTER, FIDELITY_VISA_PAYMENT_HEADER, FIDELITY_VISA_PAYMENT_FOOTER, CREDIT_HEADER
from app.common.utils import *

class FidelityVisa(CreditCard):
    def __init__(self, file_path, user_id):
        super().__init__(FIDELITY_VISA, file_path, user_id)

    def extract_section(self, df): #, year, month):
        df = safe_concat(df, self.get_section(FIDELITY_VISA_PURCHASE_HEADER.replace(' ',''), FIDELITY_VISA_PURCHASE_FOOTER.replace(' ',''), [101,136,172,476]))
        df = safe_concat(df, self.get_section(FIDELITY_VISA_PAYMENT_HEADER.replace(' ',''), FIDELITY_VISA_PAYMENT_FOOTER.replace(' ',''), [101,136,172,476]))
        return df

    def get_new_data(self):
        df = self.process_txns(self.extract_section)
        df = prep_month_df(df, self.user_id)
        if not df.empty:
            df.to_sql("credit", self.engine, if_exists="append", index=False)
        self.import_status = "IMPORTED"
