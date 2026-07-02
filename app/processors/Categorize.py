from app.app.common.config import CASHFLOW_CSV, GOOGLE_API_KEY
from app.common.utils import safe_concat
import pandas as pd
from io import StringIO
import google.generativeai as genai

class Categorize:
    def __init__(self, df):
        #if not df.isnull().values.any():
        #if 'Subcategory' in df.columns and 'Category' in df.columns:
        #    self.df = df
        #    return
        #self.output_file = f'{LOG_PATH}/gemini.log'
        self.categories = ['rent','home maintenance','fuel','auto service','transportation','auto insurance','groceries','restaurants','electricity','water',
                           'gas','internet','phone bill','health insurance','health','streaming subscriptions','events','hobbies','clothing','electronics',
                           'grooming','airfare','lodging','car rentals','vacation','credit card payments','fees','miscellaneous','tax', 'education'] #, 'paycheck']



        self.cat_map_by_desc = {
            "RALPHS": "groceries",
            "TRADER JOE": "groceries",
            "PAYPAL": "credit card payments",
            "RUBIOS": "restaurants",
            "IN N OUT BURGER": "restaurants",
            "McDonalds": "restaurants",
            "OPS* CERRITOS APARTMEN": "home maintenance",
            "MCDONALD'S": "restaurants",
            "SHEAPROPERTIES": "rent",
            "APPLE /BILL CA": "streaming subscriptions",
            "WAL-MART": "groceries",
            "PAYMENTTHANK": "credit card payments",
            "WALMART": "groceries",
            "Yardi": "fees",
            "WM": "groceries",
            "PLANET FIT": "health",
            "Amazon": "groceries",
            "CITI AUTO": "credit card payments",
            "AUTOMATIC PAY": "credit card payments",
            "SO CAL EDISON": "electricity",
            "OLD NAVY": "clothing",
            "CHEVRON": "fuel",
            "PIONEER": "groceries",
            "IKEA": "home maintenance",
            "TARGET": "groceries",
            "eBay": "home maintenance",
            "AMZN Mktp": "home maintenance",
            "AMAZON ": "home maintenance",
            "HOMEGOODS": "home maintenance",
            "BATH & BODY": "home maintenance",
            "CONSERVICE": "water",
            "AUTOPAY": "credit card payments", #Citi Auto payments
            "TELLO": "internet",
            "US TREASURY": "tax",
            "AT&T INC. INS PREM": "health insurance",
            "SEHAR": "credit card payments", # IRA Contribution
            "FRONTIER": "internet"
        }

        #TODO: call_api("/credit/category")

        #common_df = df.copy()
        if 'Category' in df.columns:
            #categorized_df = df[df['Category'].notna()]
            categorized_df = df[df['Category'].notna() & (df['Category'].str.strip() != "")]
            #uncategorized_df = df[df['Category'].isna()] # all rows where category is missing
            uncategorized_df = df[df['Category'].isna() | (df['Category'].str.strip() == "")]
            #logging.info(categorized_df.to_string())
        else:
            categorized_df = pd.DataFrame(columns=df.columns)
            uncategorized_df = df.copy() # First run, all rows are uncategorized
        
        uncategorized_df['Category'] = uncategorized_df['Description'].apply(self.get_category_by_desc)
        categorized_df = safe_concat(categorized_df, uncategorized_df[uncategorized_df['Category'] != 'NA'])
        uncategorized_df = uncategorized_df[uncategorized_df['Category'] == 'NA']

        newly_categorized_df = pd.DataFrame(columns=categorized_df.columns)
        newly_categorized_df = safe_concat(newly_categorized_df, self.categorize(uncategorized_df[uncategorized_df['Account'] == 'cash']))
        newly_categorized_df = safe_concat(newly_categorized_df, self.categorize(uncategorized_df[uncategorized_df['Account'] == 'FidelityVisa']))
        newly_categorized_df = safe_concat(newly_categorized_df, self.categorize(uncategorized_df[uncategorized_df['Account'] == 'Citi']))
        newly_categorized_df = safe_concat(newly_categorized_df, self.categorize_chase(uncategorized_df[uncategorized_df['Account'] == 'ChaseVisa']))


        self.df = safe_concat(categorized_df, newly_categorized_df)

        if 'Subcategory' not in self.df.columns:
            self.df['Subcategory'] = None
        unsubcategorized_df = self.df[self.df['Subcategory'].isna()]
        subcategorized_df = self.df[self.df['Subcategory'].notna()]
        newly_subcategorized_df = self.create_subcategories(unsubcategorized_df)
        self.df = safe_concat(subcategorized_df, newly_subcategorized_df)


    # Define a helper function that checks for a matching prefix
    def get_category_by_desc(self, description):
        # Check for missing values (optional)
        if pd.isnull(description):
            return 'NA'
        for key, category in self.cat_map_by_desc.items():
            if description.startswith(key):
                return category
        return 'NA'  # Default if no key matches

    def categorize_unique_descriptions(self, df):
        if df.empty:
            return pd.DataFrame(columns=['Description','Category'])
        if not GOOGLE_API_KEY or not isinstance(GOOGLE_API_KEY, str):
            raise ValueError("Invalid or missing GOOGLE_API_KEY. Please set a valid API key.")
        genai.configure(api_key=GOOGLE_API_KEY)
        model = genai.GenerativeModel(model_name="gemini-1.5-flash")
        request = f"Categorize following transactions from a snippet of a csv file.\n{df['Description'].unique().tolist()}\nReturn in csv format that has two columns. Description, Category.\nRespond only with comma seperated data values. Use '|' as delimiter. Use only following categories:\n{self.categories}"
        #with open(self.output_file, 'a') as f:
        #    f.write(request)
        response = model.generate_content(request)
        #with open(self.output_file, 'a') as f:
        #    f.write(response.text)
        response_df = pd.read_csv(StringIO(response.text), delimiter='|')
        if not response_df.empty:
            response_df['Subscription'] = 'No'

        return response_df

    def categorize_duplicate_descriptions(self, df, response_df):
        merged = df.merge(response_df[['Description', 'Category', 'Subscription']], 
                        on='Description', 
                        how='left', 
                        suffixes=('', '_new'))
        if 'Category_new' in merged.columns:
            merged['Category'] = merged['Category_new'].combine_first(merged['Category'])
            if 'Subscription_new' in merged.columns:
                merged['Subscription'] = merged['Subscription_new'].combine_first(merged['Subscription'])
                merged.drop(columns=['Subscription_new'], inplace=True)
            merged.drop(columns=['Category_new'], inplace=True)
        return merged
    
    def categorize(self, df):
        pivot_df = self.categorize_unique_descriptions(df)
        if pivot_df.empty:
            return df
        else:
            merged = self.categorize_duplicate_descriptions(df, pivot_df)
            missing_categories = merged[pd.isnull(merged['Category'])]
            if not missing_categories.empty:
                merged = safe_concat(merged, self.categorize(missing_categories))
            return merged

    def categorize_chase(self, temp_df):
        df = temp_df.copy()
        df['Category'] = 'home maintenance'
        df['Subscription'] = 'No'
        df.loc[df['Description'].str.contains('Fresh', case=False, na=False), 'Category'] = 'groceries'
        df.loc[df['Description'].str.contains('Stores', case=False, na=False), 'Category'] = 'groceries'
        df.loc[df['Description'].str.contains('Prime', case=False, na=False), 'Category'] = 'home maintenance'
        df.loc[df['Description'].str.contains('Kids', case=False, na=False), 'Category'] = 'streaming subscriptions'
        df.loc[df['Description'].str.contains('Audible', case=False, na=False), 'Category'] = 'streaming subscriptions'
        df.loc[df['Description'].str.contains('Payment', case=False, na=False), 'Category'] = 'credit card payments'
        return df

    def create_subcategories(self, df):
        df['Subcategory'] = df['Category']

        # Step 2: Define a mapping dictionary from the original subcategory values to high-level categories
        mapping_old = {
            'Finance': 'Financial',
            'Financial': 'Financial',
            'Grocery': 'Food & Dining',
            #'Groceries': 'Food & Dining',
            'Software Services': 'Property Management',
            'Food': 'Food & Dining',
            'Travel': 'Travel',
            'Entertainment': 'Entertainment',
            'Retail': 'Shopping',
            'Telecom': 'Utilities',
            'Utilities': 'Utilities',
            'Shopping': 'Shopping',
            'Gas': 'Transportation',
            'Insurance': 'Insurance',
            'Parking': 'Transportation',
            'Pharmacy': 'Healthcare',
            'Transportation': 'Transportation',
            'Subscription': 'Subscription',
            'Shipping': 'Shopping',
            'Automotive': 'Transportation',
            'Housing': 'Property Management',
            'Property Management': 'Property Management',
            'Home': 'Property Management',
            'Fitness': 'Healthcare',
            'Party': 'Entertainment',
            'Personal': 'Shopping',
            #'Real Estate': 'Property Management',
            'Electronics': 'Shopping',
            'Healthcare': 'Healthcare',
            'Clothing': 'Shopping',
            'Home Goods': 'Shopping',
            'Party Supplies': 'Entertainment',
            'Auto': 'Transportation',
            'Online Shopping': 'Shopping',
            'Legal': 'Taxes & Fees',
            'Education': 'Education',
            'Software': 'Taxes & Fees',
            'Sporting Goods': 'Shopping',
            'Toys': 'Entertainment',
            'Government': 'Taxes & Fees',
            'Taxes': 'Taxes & Fees',
            'Other': 'Other',
            '': 'Food & Dining'
        }

        mapping = {
            'rent': 'Housing',
            'home maintenance': 'Housing',
            'fuel': 'Transportation',
            'auto service': 'Transportation',
            'transportation': 'Transportation',
            'auto insurance': 'Insurance',
            'groceries': 'Food & Dining',
            'restaurants': 'Food & Dining',
            'electricity': 'Utilities',
            'water': 'Utilities',
            'gas': 'Utilities',          # Assuming this refers to utility gas; if it's fuel, you might map it to Transportation instead.
            'internet': 'Utilities',
            'phone bill': 'Utilities',
            'health insurance': 'Insurance',
            'health': 'Healthcare',
            'streaming subscriptions': 'Subscription',
            'events': 'Entertainment',
            'hobbies': 'Entertainment',
            'clothing': 'Shopping',
            'electronics': 'Shopping',
            'grooming': 'Personal Care',
            'airfare': 'Travel',
            'lodging': 'Travel',
            'car rentals': 'Travel',
            'vacation': 'Travel',
            'credit card payments': 'Debt Payments',
            'fees': 'Tax',
            'tax': 'Tax',
            'education': 'Education',
            'miscellaneous': 'Miscellaneous',
            'paycheck': 'Income'
        }

        # Step 3: Create a function to map original categories to the high-level ones.
        def map_category(x):
            # Treat missing values as 'Miscellaneous'
            if pd.isna(x):
                return 'Miscellaneous'
            # Use the mapping dictionary; if not found, default to 'Miscellaneous'
            return mapping.get(x, 'Miscellaneous')

        # Step 4: Create a new Category column by applying the mapping function on the Subcategory column.
        df['Category'] = df['Subcategory'].apply(map_category)
        return df
if __name__ == "__main__":
    df = pd.read_csv(CASHFLOW_CSV, parse_dates=['Date'])
    categorize = Categorize(df)
    '''
        •	Housing:
    Rent or mortgage payments, property taxes, home maintenance, and related expenses.
        •	Transportation:
    Fuel, car maintenance and repairs, public transportation, ride-sharing, and vehicle insurance.
        •	Food & Dining:
    Groceries, restaurants, takeout, and snacks.
        •	Utilities:
    Electricity, water, gas, internet, phone bills, and other recurring utility costs.
        •	Insurance:
    Health, auto, home, life, and other types of insurance premiums.
        •	Healthcare & Medical:
    Doctor visits, prescriptions, medical procedures, and other healthcare-related expenses.
        •	Entertainment & Leisure:
    Movies, concerts, events, streaming subscriptions, hobbies, and other recreational activities.
        •	Shopping & Personal Care:
    Clothing, electronics, personal grooming, and other discretionary purchases.
        •	Travel:
    Airfare, lodging, car rentals, and vacation-related expenses.
        •	Education & Self-Development:
    Tuition, books, courses, and professional development expenses.
        •	Debt Payments & Financial Obligations:
    Credit card payments, loan repayments, and other debt servicing costs.
        •	Miscellaneous:
    Any expenses that don’t neatly fit into the above categories.        
    '''
