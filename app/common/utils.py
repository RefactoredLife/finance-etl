import logging
import os
import re
import time
from datetime import datetime
from hashlib import sha256
from typing import Dict, Iterable

import numpy as np
import pandas as pd
import requests
import keyring

from app.common.config import (
    BALANCES_HEADER,
    CASHFLOW_HEADER,
    HOLDINGS_HEADER,
    STATEMENT_START_DATE,
)

#import streamlit as st

# Configure logging
#logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

DEBUG=False

#API_KEY = requests.get(f'{os.getenv("SECRET_CACHE_BASE_URL")}/api/MY_API_KEY').json()["value"]
API_KEY = keyring.get_password("api","MY_API_KEY")
API_KEY_NAME = "X-API-Key"



def get_credit_df(app):
    return app.state.credit_df

def set_credit_df(app, df):
    app.state.credit_df = df

def _clean_numeric(x):
    if pd.isna(x) or x == 'unavailable' or x == '-' or 'applicable' in str(x) or 'unknown' in str(x) or 'B' in str(x):
        return 0.0
    return_value = float(
        str(x).replace('$', '')
              .replace('%', '')
              .replace(',', '')
              .replace('f','')
              .replace('t','')
              .strip()
    )
    return round(return_value, 3)


def prep_month_df(df: pd.DataFrame, user_id: str) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.copy()
    out["user_id"] = user_id

    # Normalize dates and amounts
    if 'Date' in out.columns:
        out["Date"] = pd.to_datetime(out["Date"]).dt.date
        # Derive month key as *first day of month* (DATE)
        period = pd.to_datetime(out["Date"]).dt.to_period("M").dt.to_timestamp("D", "start").dt.date
        out["period_ym"] = period
    #if 'Amount' in out.columns:
    #    out["Amount"] = out["Amount"].apply(_clean_numeric)
    #if 'Beginning_Market_Value' in out.columns:
    #    out["Beginning_Market_Value"] = out["Beginning_Market_Value"].apply(_clean_numeric)
    #if 'Quantity' in out.columns:
    #    out["Quantity"] = out["Quantity"].apply(_clean_numeric)
    #if 'Price_Per_Unit' in out.columns:
    #    out["Price_Per_Unit"] = out["Price_Per_Unit"].apply(_clean_numeric)
    #if 'Ending_Market_Value' in out.columns:
    #    out["Ending_Market_Value"] = out["Ending_Market_Value"].apply(_clean_numeric)
    #if 'Total_Cost_Basis' in out.columns:
    #    out["Total_Cost_Basis"] = out["Total_Cost_Basis"].apply(_clean_numeric)

    for header in HOLDINGS_HEADER: 
        if header not in ["Description","Account"] and header in out.columns:
            out[header] = out[header].apply(_clean_numeric)
    if 'Day_Gain' in out.columns:
        out['Day_Gain'] = out['Day_Gain'].apply(_clean_numeric)
    if 'Day_Change' in out.columns:
        out['Day_Change'] = out['Day_Change'].apply(_clean_numeric)

    return out
        
def get_category(merchant):
    cat_df = read_csv(MERCHANT_CATEGORY_CSV, ["category"])
    cat_df = cat_df.set_index('merchant')
    sub_merchant_list = merchant.split(' ')
    if len(sub_merchant_list) > 1:
        sub_merchant = '{} {}'.format(sub_merchant_list[0], sub_merchant_list[1])
    else:
        sub_merchant = sub_merchant_list[0]
    merchant_list = cat_df.index.values.tolist()
    choice = process.extractOne(sub_merchant, merchant_list)
    # print(self.cat_df['category'][choice[0]])
    return cat_df['category'][choice[0]]

def log_runtime(func):
    def wrapper(*args, **kwargs):
        start_time = time.perf_counter()
        result = func(*args, **kwargs)
        end_time = time.perf_counter()
        logging.info(f"Method {func.__name__} took {end_time - start_time:.4f} seconds")
        return result
    return wrapper

class LazyDataFrame:
    def __init__(self, csv_file, csv_header):
        self.csv_file = csv_file
        self.csv_header = csv_header
        self._df = None

    def get(self):
        if self._df is None or self._df.empty:
            logging.info(f"{self.csv_file} is not initialized, initializing...")
            self._df = read_csv(self.csv_file, self.csv_header)
        elif self.csv_file == HOLDINGS_CSV:
            logging.info(f"Holdings file {self.csv_file}, therefore reinitializing...")
            self._df = read_csv(self.csv_file, self.csv_header)
        else:
            logging.info(f"Loading CSV file {self.csv_file} from memory...")
        return self._df
    
    def set(self, df):
        self._df = df

#@st.cache_data(ttl=600)  # cache for 10 minutes
def load_holdings_from_google():
    gc = GoogleSheetConnector()
    return gc.read_sheet('Holdings')

def get_prices_as_of(tickers: Iterable[str], as_of) -> Dict[str, float]:
    return _market_data.get_prices_as_of(tickers, as_of)


def load_yahoo_holdings(df: pd.DataFrame) -> pd.DataFrame:
    return _market_data.load_yahoo_holdings(df)
        
def read_csv(csv_file, csv_header):
    logging.info(f"Reading {csv_file}")
    try:
        if csv_file == HOLDINGS_CSV:
            # get holdings from google sheet instead of csv. It's more updated
            #df = load_holdings_from_google()
            #if DEBUG:
            df = pd.read_csv(csv_file)
            df['Beginning_Market_Value'] = df['Beginning_Market_Value'].apply(_clean_numeric)
            df['Quantity'] = df['Quantity'].apply(_clean_numeric)
            df['Price_Per_Unit'] = df['Price_Per_Unit'].apply(_clean_numeric)
            df['Ending_Market_Value'] = df['Ending_Market_Value'].apply(_clean_numeric)
            df['Unrealized_Gain/Loss'] = df['Unrealized_Gain/Loss'].apply(_clean_numeric)
            df['Total_Cost_Basis'] = df["Total_Cost_Basis"].apply(_clean_numeric)
            df = load_yahoo_holdings(df)
        elif 'Volume' in csv_header:
            df = pd.read_csv(csv_file, parse_dates=['Date']).set_index('Date') 
        elif 'Date' in csv_header:
            df = pd.read_csv(csv_file, parse_dates=['Date'])
            df.sort_values(by=['Date'], inplace=True)
        elif 'EAI_($)_/_EY_(%)' in csv_header:
            df = pd.read_csv(csv_file, dtype={'EAI_($)_/_EY_(%)': float})
            df['Quantity'] = df['Quantity'].apply(_clean_numeric)
            df['Ending_Market_Value'] = df['Ending_Market_Value'].apply(_clean_numeric)
            df = df.replace("not applicable", np.nan)
            df = df.fillna(0.0)
            #df = pd.read_csv(
            #    csv_file,
            #    converters={
            #        'Quantity': _clean_numeric,
            #        'EAI_($)_/_EY_(%)': _clean_numeric
            #    }
            #)
        else:
            df = pd.read_csv(csv_file)
    except (FileNotFoundError, ValueError):
        df = pd.DataFrame(columns=csv_header)
        df.to_csv(csv_file, index=False, mode='w', header=True)
    return df

def safe_concat(df1, df2, ignore_index=False):
    if df1.empty and df2.empty:
        return df1
    elif df1.empty:
        return df2
    elif df2.empty:
        return df1
    else:
        #dfs = [df1, df2]  # List of DataFrames to concatenate
        #dfs_cleaned = [df.dropna(axis=1, how='all') for df in dfs] # Removes columns with all NaN
        #result = pd.concat(dfs_cleaned)
        #return result
        return pd.concat([df1, df2], ignore_index=ignore_index)

def xirr(cashflows: list[tuple[pd.Timestamp, float]]) -> float:
    def npv(rate):
        return sum(cf / (1 + rate) ** ((date - cashflows[0][0]).days / 365.0) for date, cf in cashflows)

    # Use Newton's method to solve for rate where NPV = 0
    try:
        return newton(npv, 0.1)
    except RuntimeError:
        raise ValueError("Failed to converge XIRR calculation")

def xirr_2(values, dates):
    '''Equivalent of Excel's XIRR function.

    >>> from datetime import date
    >>> dates = [date(2010, 12, 29), date(2012, 1, 25), date(2012, 3, 8)]
    >>> values = [-10000, 20, 10100]
    >>> xirr(values, dates)
    0.0100612...
    '''
    try:
        return scipy.optimize.newton(lambda r: xnpv(r, values, dates), 0.0)
    except RuntimeError:  # Failed to converge?
        a = -0.9999  # just below 0 to avoid divide-by-zero
        b = 10.0     # 1000% return upper bound — usually more than enough
        return scipy.optimize.brentq(lambda r: xnpv(r, values, dates), a, b)

def xnpv(rate, values, dates):
    '''Equivalent of Excel's XNPV function.

    >>> from datetime import date
    >>> dates = [date(2010, 12, 29), date(2012, 1, 25), date(2012, 3, 8)]
    >>> values = [-10000, 20, 10100]
    >>> xnpv(0.1, values, dates)
    -966.4345...
    '''
    if rate <= -1.0:
        return float('inf')
    d0 = datetime.strptime(dates[0], '%Y-%m-%d')  # or min(dates)
    x = zip(values, dates)
    return sum([vi / (1.0 + rate) ** ((datetime.strptime(di, '%Y-%m-%d') - d0 ).days / 365.0) for vi, di in x ])
        
def sanitize_path(path):
    return re.sub(r'[<>:"/\\|?*]', '_', path)  # replaces illegal characters

def calculate_portfolio_metrics(balances_df: pd.DataFrame, risk_free_rate: float = 0.052):
    """
    Compute average return, volatility, max drawdown, and Sharpe ratio
    from a balances DataFrame with multiple accounts.

    Args:
        balances_df (pd.DataFrame): DataFrame with 'Date', 'Account', and 'Balance' columns.
        risk_free_rate (float): Annual risk-free rate (e.g., 0.02 for 2%)

    Returns:
        dict: portfolio performance metrics
    """

    # Sum balances across accounts by month
    portfolio = balances_df.groupby("Date", as_index=False)["Balance"].sum()
    portfolio = portfolio.sort_values("Date")
    
    # Monthly return series
    portfolio["return"] = portfolio["Balance"].pct_change()
    portfolio = portfolio.dropna(subset=["return"])

    # Handle edge case: no returns
    if portfolio.empty:
        return {
            "average_return": 0,
            "volatility": 0,
            "max_drawdown": 0,
            "sharpe_ratio": 0
        }

    # Drawdown calculation
    portfolio["cum_max"] = portfolio["Balance"].cummax()
    portfolio["drawdown"] = (portfolio["Balance"] - portfolio["cum_max"]) / portfolio["cum_max"]
    max_drawdown = portfolio["drawdown"].min()

    average_return = portfolio["return"].mean()
    volatility = portfolio["return"].std()

    # Monthly risk-free rate
    rf_monthly = risk_free_rate / 12
    sharpe_ratio = (average_return - rf_monthly) / volatility if volatility else 0

    return {
        "average_return": (1 + average_return) ** 12 - 1,
        "volatility": volatility,
        "max_drawdown": max_drawdown,
        "sharpe_ratio": sharpe_ratio
    }
    
if __name__ == "__main__":
    #tickers = ["AAPL","GOOGL"]
    #prices = _market_data.fetch_day_gains_from_stooq(tuple(tickers))
    #prices = get_prices_as_of(tickers,"2025-10-16T15:20:45.789123")

    df = pd.DataFrame({"Ticker": ["AAPL"], "Quantity": [10]})
    prices = load_yahoo_holdings(df)
    print(prices)
    exit()

    from app.common.config import HOLDINGS_CSV, HOLDINGS_HEADER
    df = read_csv(HOLDINGS_CSV, HOLDINGS_HEADER)
    print(df)
