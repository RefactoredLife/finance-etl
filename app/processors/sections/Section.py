from app.common.config import PDF_FORMAT_CHANGE_DATE
import tabula
import pandas as pd
from datetime import datetime

class Section():
    def __init__(self, account, name, statement_begin_date, pages, amount_column_index):
        self.account = account
        self.name = name
        self.statement_begin_date = statement_begin_date
        self.year = statement_begin_date.year
        self.pages = pages
        self.amount_column_index = amount_column_index
        if self.account.type == 'My_Retirement':
            self.set_retirement_section_parameters(name)
        elif self.statement_date_is_before(PDF_FORMAT_CHANGE_DATE):
            self.set_old_format_section_parameters(name)
        else:
            self.set_section_parameters(name)

        self.df = self.read_section_pages(self.pages, self.indices, self.column_header)

        self.df.columns = self.column_header
        self.header_filter = self.df[(self.df.fillna('').iloc[:,0]+self.df.fillna('').iloc[:,1]+self.df.fillna('').iloc[:,2]).str.contains(self.header, na=False, regex=True)]
        self.footer_filter = self.df[((self.df.fillna('').iloc[:,0]+self.df.fillna('').iloc[:,1]).str.contains(self.footer, na=False, regex=True))]
        self.subtotal = self.get_section_subtotal()
        # Remove rows where first column contains (continued)
        #self.df = self.df[~(self.df.fillna('').iloc[:,0].str.contains(r'\(continued\)', na=False, regex=True))]
        self.df['Account'] = account.name
    
    def has_mm_yield(self):
        return hasattr(self, 'mm_yield')

    def statement_date_is_before(self, date2):
        #date1 = f'{self.month}/01/{self.year}'
        date1 = self.statement_begin_date.strftime("%m/%d/%Y")
        date1 = datetime.strptime(date1, '%m/%d/%Y')
        date2 = datetime.strptime(date2, '%m/%d/%Y')
        return (date2 - date1).days > 0

    def include_year(self):
        if self.df.empty:
            return
        if 'Trans._Date' in self.df.columns:
            self.df['Trans._Date'] = pd.to_datetime(self.df['Trans._Date'].str.replace('^t ','', regex=True).replace('^s ','',regex=True) + '/' + str(self.year))
        if 'Post_Date' in self.df.columns:
            self.df['Post_Date'] = pd.to_datetime(self.df['Post_Date'].str.replace('^t ','', regex=True).replace('^s ','',regex=True) + '/' + str(self.year))
        if 'Settlement_Date' in self.df.columns:
            self.df['Settlement_Date'] = pd.to_datetime(self.df['Settlement_Date'].str.replace('^s ','', regex=True).replace('^t ','',regex=True) + '/' + str(self.year))
        if 'Date' in self.df.columns:
            self.df['Date'] = pd.to_datetime(self.df['Date'].str.replace('^t ','', regex=True).replace('^s ','',regex=True) + '/' + str(self.year))
        if 'Period' in self.df.columns:
            self.df['Period'] = pd.to_datetime(self.df['Period'].str.replace('^.*-','', regex=True) + '/' + str(self.year))

    def read_section_pages(self, pages, indices, column_header):
        tabula_pages = [x + 1 for x in pages] # tabula is not 0 indexed
        dfs = tabula.read_pdf(self.account.filename, pages=tabula_pages, area=[0,0,100,100], relative_area=True, multiple_tables=True, columns=indices)
        unified_df = pd.DataFrame()
        for df in dfs:
            unified_df = pd.concat([unified_df, df], ignore_index=True) 

        unified_df.columns = column_header
        unified_df.reset_index(inplace=True, drop=True)
        return unified_df

    def convert_column_to_float(self, column_name):
        if self.df.empty:
            return

        if column_name in self.df.columns:
            self.df[column_name] = self.df[column_name].str.replace('$', '').str.replace(',', '').replace('unknown','0.0').replace('unavailable','0.0')
            self.df[column_name] = self.df[column_name].replace('', '0.0').replace('-','0.0').astype(float)

    def convert_holdings_to_float(self):
        if self.df.empty:
            return
        if 'Quantity' in self.df.columns:
            self.df['Quantity'] = self.df['Quantity'].str.replace('$', '').str.replace(',', '').astype(float)
        if 'Price_Per_Unit' in self.df.columns:
            self.df['Price_Per_Unit'] = self.df['Price_Per_Unit'].str.replace('$', '').str.replace(',', '').astype(float)
        if 'Ending_Market_Value' in self.df.columns:
            self.df['Ending_Market_Value'] = self.df['Ending_Market_Value'].str.replace('$', '').str.replace(',', '').astype(float)

    def get_section_subtotal(self):
        if self.header_filter.index.size > 0 and self.footer_filter.index.size > 0: 
            if self.name == 'fees_and_charges': # This is a Split table
                footer_filter = self.df[((self.df.fillna('').iloc[:,-1]).str.contains('Total Fees', na=False, regex=True))]
                if footer_filter.index.size > 0:
                    value = footer_filter.fillna('-').iloc[0,-1].split('Charges')[1].replace('$','').replace(',','')
                    return float(value)
                return 0.0
            else:
                value = self.footer_filter.fillna('-').iloc[0,self.amount_column_index]
                if value == '-':
                    return 0.0
                else:
                    return float(value.replace('$','').replace(',',''))
        else:
            return 0.0
    def flatten_table(self):
        df = self.df.copy().fillna('')
        for i in reversed(range(len(df))):
            if (df.iloc[i, 1] == '' or pd.isna(df.iloc[i, 1])) and '(' not in str(df.iloc[i-1, 0]) and ')' not in str(df.iloc[i-1, 0]):
                df.iloc[i-1, 0] = df.iloc[i-1, 0] + ' ' + df.iloc[i, 0]
        filter = (df.fillna('').iloc[:,1] == '')
        return df[~filter]
    def set_sum(self):
        if self.df.empty:
            self.sum = 0.0
        else:
            self.sum = round(self.df.iloc[:,self.amount_column_index].sum(), 2)
    def set_investment_activity(self):
        if self.df.empty:
            self.investment_activity = 0.0
        else:
            self.investment_activity = round(self.df.iloc[:,self.amount_column_index].sum(), 2) 
    def set_section_parameters(self, name):
        if name.lower() == 'activity':
            pass
        if name.lower() == 'stock':
            self.parent = 'Holdings'
            self.indices = [216, 275, 350, 425, 500, 575, 653]
            self.header = 'Common Stock'
            self.footer = r'Total Common Stock' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'options':
            self.parent = 'Holdings'
            self.indices = [216, 275, 350, 425, 500, 575, 600]
            self.header = r'^Options$'
            self.footer = r'Total Options' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'mutual_funds':
            self.parent = 'Holdings'
            self.indices = [216, 275, 362, 425, 500, 575, 650]
            self.header = r'^Mutual Funds$'
            self.footer = r'^Total Stock Funds' #|^Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'core_account':
            self.parent = 'Holdings'
            self.indices = [216, 275, 362, 425, 500, 575, 650]
            self.header = r'Core Account$'
            self.footer = r'^Total Core Account' #|^Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'other':
            self.parent = 'Holdings'
            self.indices = [208, 271, 342, 405, 496, 570, 660]
            self.header = r'^Other$'
            self.footer = r'^Total Other \(' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'bond':
            self.parent = 'Holdings'
            #self.indices = [212, 275, 350, 425, 500, 565, 600]
            self.indices = [191, 263, 334, 406, 486, 556, 628, 700]
            self.header = 'Bonds'
            self.footer = r'Total US' #US|^Activity$' #TODO: Should be Total Bonds
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss', 'EAI_($)_/_EY_(%)', 'Coupon_Rate']
        if name.lower() == 'etp':
            self.parent = 'Holdings'
            self.indices = [207, 276, 353, 420, 518, 593, 671]
            self.header = 'Exchange Traded Products'
            self.footer = r'^Total Exchange Traded Products' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'tbfa':
            self.parent = 'Activity'
            self.indices = [68, 234, 289, 401, 467, 529, 594, 647]
            self.header = r'Transfers Between Fidelity Accounts' 
            self.footer = r'Total Transfers Between Fidelity Accounts'
            self.selector = r'Transferred From|Transferred To'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'sbs':
            self.parent = 'Activity'
            self.indices = [68, 234, 289, 401, 467, 529, 594, 647]
            self.header = r'Securities Bought & Sold' 
            self.footer = r'Net Securities Bought & Sold'
            self.selector = r'You Bought|You Sold|Redeemed'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'securities_transferred_in':
            self.parent = 'Activity'
            self.indices = [69, 235, 288, 421, 466, 538]
            self.header = 'Securities Transferred In' 
            self.footer = 'Total Securities Transferred In'
            self.selector = r'Transfer Of Assets|Received From You'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'securities_transferred_out':
            self.parent = 'Activity'
            self.indices = [84, 229, 301, 459, 538, 639]
            self.header = 'Securities Transferred Out' 
            self.footer = 'Total Securities Transferred Out'
            self.selector = 'Transfer Of Assets'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'dioi':
            self.parent = 'Activity'
            #self.indices = [69, 238, 292, 427, 476, 655]
            self.indices = [69, 238, 292, 427, 470, 655]
            self.header = r'Dividends,\s*Interest\s*&\s*Other\s*Income'
            self.footer = r'Total Dividends, Interest & Other Income'
            self.selector = r'Dividend Received|Interest Earned|Distribution|Reinvestment|^Interest|Adj Reinvest.*$|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'exchanges_in':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 427, 476, 595, 655]
            self.indices = [71, 238, 292, 427, 476, 655]
            self.header = r'Exchanges\s*In$'
            self.footer = 'Total Exchanges In'
            self.selector = 'Transferred From'
            self.column_header = ['Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'exchanges_out':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 427, 476, 595, 655]
            self.indices = [71, 238, 292, 427, 476, 655]
            self.header = r'Exchanges\s*Out$'
            self.footer = 'Total Exchanges Out'
            self.selector = 'Transferred To'
            self.column_header = ['Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'other_activity_out':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 417, 473, 552, 655]
            self.indices = [71, 238, 292, 417, 473, 548, 580, 655]
            self.header = r'Other Activity Out$'
            self.footer = r'Total\s*Other\s*Activity\s*Out'
            self.selector = r'Other Debit|Redeemed|Merger|Journaled|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'other_activity_in':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 417, 473, 552, 655]
            self.indices = [71, 238, 292, 417, 473, 552, 580, 655]
            self.header = r'Other Activity In$'
            self.footer = r'Total\s*Other\s*Activity\s*In'
            self.selector = r'Other Credit|Redeemed|Journaled|Merger|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'deposits':
            self.parent = 'Activity'
            self.indices = [71, 238, 610]
            self.header = r'Deposits$'
            self.footer = r'Total\s*Deposits'
            self.selector = ''
            self.column_header = ['Date','Reference', 'Description','Amount']
        if name.lower() == 'withdrawals':
            self.parent = 'Activity'
            self.indices = [71, 238, 610]
            self.header = r'^Withdrawals$'
            self.footer = r'Total\s*Withdrawals'
            self.selector = ''
            self.column_header = ['Date','Reference', 'Description','Amount']
        if name.lower() == 'bill_payments':
            self.parent = 'Activity'
            self.indices = [71, 238, 450, 610]
            self.header = r'^Bill Payments$'
            self.footer = r'Total Bill Payments'
            self.selector = ''
            self.column_header = ['Post_Date','Payee', 'Payee_Account','Amount','YTD_Payments']
        if name.lower() == 'debit_card_activity':
            self.parent = 'Activity'
            self.indices = [214, 261, 307, 671]
            self.header = 'Debit C'
            self.footer = 'Total Debit C'
            self.selector = ''
            self.column_header = ['Unused','Trans._Date','Post_Date','Location_Reference/Description', 'Amount']
        if name.lower() == 'fees_and_charges':
            self.parent = 'Activity'
            #self.indices = [70,307,378]
            self.indices = [73,311,378]
            self.header = r'^Fees\s*and\s*Charges'
            self.footer = r'^Taxes\s*Withheld$|^Daily\s*Additions\s*and\s*Subtractions$|^Date\s*Description'
            self.selector = ''
            self.column_header = ['Date','Description','Amount','Unused']
        if name.lower() == 'checking_activity':
            self.parent = 'Activity'
            self.indices = [100, 185, 285, 654]
            self.header = 'Check Number'
            self.footer = 'Total Checking'
            self.selector = ''
            self.column_header = ['Check_Number','Post_Date', 'Code','Description','Amount']
        if name.lower() == 'contributions':
            self.parent = 'Activity'
            self.indices = [73, 215, 638]
            self.header = r'^Contributions$'
            self.footer = 'Total Contributions'
            self.selector = ''
            self.column_header = ['Date','Reference','Description','Amount']
        if name.lower() == 'taxes_withheld':
            self.parent = 'Activity'
            self.indices = [68, 287, 474]
            self.header = r'^Taxes\s*Withheld$'
            self.footer = r'Total\s*Taxes\s*Withheld'
            self.selector = 'Tax'
            self.column_header = ['Date','Security','Description','Amount']
        if name.lower() == 'distributions':
            self.parent = 'Activity'
            self.indices = [68, 287, 649]
            self.header = r'^Distributions$'
            self.footer = r'Total\s*Distributions'
            self.selector = ''
            self.column_header = ['Date','Reference','Description','Amount']
        if name.lower() == 'margin_interest':
            self.parent = 'Activity'
            self.indices = [106,170,220,295,383]
            self.header = r'^Margin\s*Interest$'
            self.footer = r'^Total\s*This\s*Period'
            self.selector = ''
            self.column_header = ['Period','Period Balance','Interest Rate','Average_Daily_Balance', 'Interest_Paid','Unused']

    # Format before July 2017
    def set_old_format_section_parameters(self, name):
        if name.lower() == 'activity':
            pass
        if name.lower() == 'stock':
            self.parent = 'Holdings'
            self.indices = [216, 275, 350, 425, 500, 575, 653]
            self.header = 'Common Stock'
            self.footer = r'Total Common Stock' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'options':
            self.parent = 'Holdings'
            self.indices = [216, 275, 350, 425, 500, 575, 600]
            self.header = r'^Options$'
            self.footer = r'Total Options' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'core_account':
            self.parent = 'Holdings'
            self.indices = [216, 275, 362, 425, 500, 575, 650]
            self.header = r'Core Account$'
            self.footer = r'^Total Core Account' #|^Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'mutual_funds':
            self.parent = 'Holdings'
            self.indices = [216, 275, 362, 425, 500, 575, 650]
            self.header = r'^Mutual Funds$'
            self.footer = r'^Total Stock Funds' #|^Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'other':
            self.parent = 'Holdings'
            self.indices = [208, 271, 342, 405, 496, 570, 660]
            self.header = r'^Other$'
            self.footer = r'^Total Other \(' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'bond':
            self.parent = 'Holdings'
            #self.indices = [212, 275, 350, 425, 500, 565, 600]
            self.indices = [191, 263, 334, 406, 486, 556, 628, 700]
            self.header = 'Bonds'
            self.footer = r'Total Bonds' #US|^Activity$' #TODO: Should be Total Bonds
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss', 'EAI_($)_/_EY_(%)', 'Coupon_Rate']
        if name.lower() == 'etp':
            self.parent = 'Holdings'
            self.indices = [207, 276, 353, 420, 518, 593, 671]
            self.header = 'Exchange Traded Products'
            self.footer = r'^Total Exchange Traded Products' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'sbs':
            self.parent = 'Activity'
            self.indices = [68, 240, 303, 433, 483, 534, 600, 653]
            self.header = r'Securities Bought & Sold' 
            self.footer = r'Net Securities Bought & Sold'
            self.selector = r'You Bought|You Sold|Redeemed'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'securities_transferred_in':
            self.parent = 'Activity'
            self.indices = [84, 229, 301, 459, 538, 639]
            self.header = 'Securities Transferred In' 
            self.footer = 'Total Securities Transferred In'
            self.selector = r'Transfer Of Assets|Received From You'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'securities_transferred_out':
            self.parent = 'Activity'
            self.indices = [84, 229, 301, 459, 538, 639]
            self.header = 'Securities Transferred Out' 
            self.footer = 'Total Securities Transferred Out'
            self.selector = 'Transfer Of Assets'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'dioi':
            self.parent = 'Activity'
            self.indices = [84, 231, 299, 467, 529, 612]
            self.header = r'Dividends,\s*Interest\s*&\s*Other\s*Income'
            self.footer = r'Total Dividends, Interest & Other Income'
            self.selector = r'Dividend Received|Interest Earned|Distribution|Reinvestment|^Interest|Adj Reinvest.*$|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'exchanges_in':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 427, 476, 595, 655]
            self.indices = [83, 272, 344, 509, 586, 654]
            self.header = r'^Exchanges\s*In$'
            self.footer = 'Total Exchanges In'
            self.selector = 'Transferred From'
            self.column_header = ['Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'exchanges_out':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 427, 476, 595, 655]
            self.indices = [83, 272, 344, 509, 586, 654]
            self.header = r'^Exchanges\s*Out$'
            self.footer = 'Total Exchanges Out'
            self.selector = 'Transferred To'
            self.column_header = ['Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'other_activity_out':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 417, 473, 552, 655]
            self.indices = [71, 238, 292, 417, 473, 548, 580, 655]
            self.header = r'Other Activity Out$'
            self.footer = r'Total\s*Other\s*Activity\s*Out'
            self.selector = r'Other Debit|Redeemed|Merger|Journaled|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'other_activity_in':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 417, 473, 552, 655]
            self.indices = [71, 238, 292, 417, 473, 552, 580, 655]
            self.header = r'Other Activity In$'
            self.footer = r'Total\s*Other\s*Activity\s*In'
            self.selector = r'Other Credit|Redeemed|Journaled|Merger|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'deposits':
            self.parent = 'Activity'
            self.indices = [71, 238, 610]
            self.header = r'Deposits$'
            self.footer = r'Total\s*Deposits'
            self.selector = ''
            self.column_header = ['Date','Reference', 'Description','Amount']
        if name.lower() == 'withdrawals':
            self.parent = 'Activity'
            self.indices = [71, 238, 610]
            self.header = r'^Withdrawals$'
            self.footer = r'Total\s*Withdrawals'
            self.selector = ''
            self.column_header = ['Date','Reference', 'Description','Amount']
        if name.lower() == 'bill_payments':
            self.parent = 'Activity'
            self.indices = [71, 238, 450, 610]
            self.header = r'^Bill Payments$'
            self.footer = 'Total Bill Payments'
            self.selector = ''
            self.column_header = ['Post_Date','Payee', 'Payee_Account','Amount','YTD_Payments']
        if name.lower() == 'debit_card_activity':
            self.parent = 'Activity'
            self.indices = [214, 261, 307, 671]
            self.header = 'Debit C'
            self.footer = 'Total Debit C'
            self.selector = ''
            self.column_header = ['Unused','Trans._Date','Post_Date','Location_Reference/Description', 'Amount']
        if name.lower() == 'fees_and_charges':
            self.parent = 'Activity'
            #self.indices = [70,307,378]
            self.indices = [73,311,378]
            self.header = r'^Fees\s*and\s*Charges'
            self.footer = r'^Taxes\s*Withheld$|^Daily\s*Additions\s*and\s*Subtractions$'
            self.selector = ''
            self.column_header = ['Date','Description','Amount','Unused']
        if name.lower() == 'checking_activity':
            self.parent = 'Activity'
            self.indices = [100, 185, 285, 654]
            self.header = 'Check Number'
            self.footer = 'Total Checking'
            self.selector = ''
            self.column_header = ['Check_Number','Post_Date', 'Code','Description','Amount']
        if name.lower() == 'contributions':
            self.parent = 'Activity'
            self.indices = [73, 215, 638]
            self.header = r'^Contributions$'
            self.footer = 'Total Contributions'
            self.selector = ''
            self.column_header = ['Date','Reference','Description','Amount']
        if name.lower() == 'taxes_withheld':
            self.parent = 'Activity'
            self.indices = [100, 373, 651]
            self.header = r'^Taxes\s*Withheld$'
            self.footer = r'Total\s*Taxes\s*Withheld'
            self.selector = 'Tax'
            self.column_header = ['Date','Security','Description','Amount']
        if name.lower() == 'distributions':
            self.parent = 'Activity'
            self.indices = [100, 373, 651]
            self.header = r'^Distributions$'
            self.footer = r'Total\s*Distributions'
            self.selector = ''
            self.column_header = ['Date','Reference','Description','Amount']
        if name.lower() == 'margin_interest':
            self.parent = 'Activity'
            self.indices = [106,170,220,295,383]
            self.header = r'^Margin\s*Interest$'
            self.footer = r'^Total\s*This\s*Period'
            self.selector = ''
            self.column_header = ['Period','Period Balance','Interest Rate','Average_Daily_Balance', 'Interest_Paid','Unused']

    def set_retirement_section_parameters(self, name):
        if name.lower() == 'activity':
            pass
        if name.lower() == 'stock':
            self.parent = 'Holdings'
            self.indices = [216, 275, 350, 425, 500, 575, 653]
            self.header = 'Common Stock'
            self.footer = 'Total Common Stock' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'options':
            self.parent = 'Holdings'
            self.indices = [216, 275, 350, 425, 500, 575, 600]
            self.header = r'^Options$'
            self.footer = 'Total Options' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'core_account':
            self.parent = 'Holdings'
            self.indices = [216, 275, 362, 425, 500, 575, 650]
            self.header = r'Core Account$'
            self.footer = r'^Total Core Account' #|^Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'mutual_funds':
            self.parent = 'Holdings'
            self.indices = [216, 275, 362, 425, 500, 575, 650]
            self.header = r'^Mutual Funds$'
            self.footer = r'^Total Stock Funds' #|^Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'other':
            self.parent = 'Holdings'
            self.indices = [208, 271, 342, 405, 496, 570, 660]
            self.header = r'^Other$'
            self.footer = r'^Total Other \(' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'bond':
            self.parent = 'Holdings'
            #self.indices = [212, 275, 350, 425, 500, 565, 600]
            self.indices = [191, 263, 334, 406, 486, 556, 628, 700]
            self.header = 'Bonds'
            self.footer = 'Total Bonds' #US|^Activity$' #TODO: Should be Total Bonds
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss', 'EAI_($)_/_EY_(%)', 'Coupon_Rate']
        if name.lower() == 'etp':
            self.parent = 'Holdings'
            self.indices = [207, 276, 353, 420, 518, 593, 671]
            self.header = 'Exchange Traded Products'
            self.footer = r'^Total Exchange Traded Products' #|Activity$'
            self.selector = ''
            self.column_header = ['Description','Beginning_Market_Value','Quantity','Price_Per_Unit','Ending_Market_Value','Total_Cost_Basis','Unrealized_Gain/Loss','EAI_($)_/_EY_(%)']
        if name.lower() == 'sbs':
            self.parent = 'Activity'
            self.indices = [68, 240, 303, 433, 483, 534, 600, 653]
            self.header = r'Securities Bought & Sold' 
            self.footer = r'Net Securities Bought & Sold'
            self.selector = r'You Bought|You Sold|Redeemed'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'securities_transferred_in':
            self.parent = 'Activity'
            self.indices = [87, 230, 301, 420, 527, 633]
            self.header = 'Securities Transferred In' 
            self.footer = 'Total Securities Transferred In'
            self.selector = 'rTransfer Of Assets|Received From You'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'securities_transferred_out':
            self.parent = 'Activity'
            self.indices = [84, 229, 301, 459, 538, 639]
            self.header = 'Securities Transferred Out' 
            self.footer = 'Total Securities Transferred Out'
            self.selector = 'Transfer Of Assets'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'dioi':
            self.parent = 'Activity'
            self.indices = [84, 231, 299, 467, 529, 612]
            self.header = r'Dividends,\s*Interest\s*&\s*Other\s*Income'
            self.footer = r'Total Dividends, Interest & Other Income'
            self.selector = r'Dividend Received|Interest Earned|Distribution|Reinvestment|^Interest|Adj Reinvest.*$|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'exchanges_in':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 427, 476, 595, 655]
            self.indices = [83, 272, 344, 509, 586, 654]
            self.header = r'^Exchanges\s*In$'
            self.footer = r'Total Exchanges In'
            self.selector = 'Transferred From'
            self.column_header = ['Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'exchanges_out':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 427, 476, 595, 655]
            self.indices = [83, 272, 344, 509, 586, 654]
            self.header = r'^Exchanges\s*Out$'
            self.footer = 'Total Exchanges Out'
            self.selector = 'Transferred To'
            self.column_header = ['Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Amount']
        if name.lower() == 'other_activity_out':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 417, 473, 552, 655]
            self.indices = [71, 238, 292, 417, 473, 548, 580, 655]
            self.header = r'Other Activity Out$'
            self.footer = r'Total\s*Other\s*Activity\s*Out'
            self.selector = r'Other Debit|Redeemed|Merger|Journaled|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'other_activity_in':
            self.parent = 'Activity'
            #self.indices = [71, 238, 292, 417, 473, 552, 655]
            self.indices = [71, 238, 292, 417, 473, 552, 580, 655]
            self.header = r'Other Activity In$'
            self.footer = r'Total\s*Other\s*Activity\s*In'
            self.selector = r'Other Credit|Redeemed|Journaled|Merger|In Lieu Of Frx Share'
            self.column_header = ['Settlement_Date','Security_Name','Symbol/CUSIP','Description','Quantity','Price','Total_Cost_Basis','Transaction_Cost','Amount']
        if name.lower() == 'deposits':
            self.parent = 'Activity'
            self.indices = [71, 238, 610]
            self.header = r'Deposits$'
            self.footer = r'Total\s*Deposits'
            self.selector = ''
            self.column_header = ['Date','Reference', 'Description','Amount']
        if name.lower() == 'withdrawals':
            self.parent = 'Activity'
            self.indices = [71, 238, 610]
            self.header = r'^Withdrawals$'
            self.footer = r'Total\s*Withdrawals'
            self.selector = ''
            self.column_header = ['Date','Reference', 'Description','Amount']
        if name.lower() == 'bill_payments':
            self.parent = 'Activity'
            self.indices = [71, 238, 450, 610]
            self.header = r'^Bill Payments$'
            self.footer = 'Total Bill Payments'
            self.selector = ''
            self.column_header = ['Post_Date','Payee', 'Payee_Account','Amount','YTD_Payments']
        if name.lower() == 'debit_card_activity':
            self.parent = 'Activity'
            self.indices = [214, 261, 307, 671]
            self.header = 'Debit C'
            self.footer = 'Total Debit C'
            self.selector = ''
            self.column_header = ['Unused','Trans._Date','Post_Date','Location_Reference/Description', 'Amount']
        if name.lower() == 'fees_and_charges':
            self.parent = 'Activity'
            #self.indices = [70,307,378]
            self.indices = [73,311,378]
            self.header = r'^Fees\s*and\s*Charges'
            self.footer = r'^Taxes\s*Withheld$|^Daily\s*Additions\s*and\s*Subtractions$'
            self.selector = ''
            self.column_header = ['Date','Description','Amount','Unused']
        if name.lower() == 'checking_activity':
            self.parent = 'Activity'
            self.indices = [100, 185, 285, 654]
            self.header = 'Check Number'
            self.footer = 'Total Checking'
            self.selector = ''
            self.column_header = ['Check_Number','Post_Date', 'Code','Description','Amount']
        if name.lower() == 'contributions':
            self.parent = 'Activity'
            self.indices = [73, 215, 638]
            self.header = r'^Contributions$'
            self.footer = 'Total Contributions'
            self.selector = ''
            self.column_header = ['Date','Reference','Description','Amount']
        if name.lower() == 'taxes_withheld':
            self.parent = 'Activity'
            self.indices = [100, 373, 651]
            self.header = r'^Taxes\s*Withheld$'
            self.footer = r'Total\s*Taxes\s*Withheld'
            self.selector = 'Tax'
            self.column_header = ['Date','Security','Description','Amount']
        if name.lower() == 'distributions':
            self.parent = 'Activity'
            self.indices = [100, 373, 651]
            self.header = r'^Distributions$'
            self.footer = r'Total\s*Distributions'
            self.selector = ''
            self.column_header = ['Date','Reference','Description','Amount']
        if name.lower() == 'margin_interest':
            self.parent = 'Activity'
            self.indices = [106,170,220,295,383]
            self.header = r'^Margin\s*Interest$'
            self.footer = r'^Total\s*This\s*Period'
            self.selector = ''
            self.column_header = ['Period','Period Balance','Interest Rate','Average_Daily_Balance', 'Interest_Paid','Unused']