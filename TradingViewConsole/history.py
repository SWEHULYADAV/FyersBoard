import pandas as pd
import datetime as dt
from fyers_apiv3 import fyersModel
from lightweight_charts import Chart
import logging


# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Load access token
with open('access.txt', 'r') as a:
    access_token = a.read().strip()

client_id = 'YOUR_CLIENT_ID'
fyers = fyersModel.FyersModel(client_id=client_id, is_async=False, token=access_token, log_path="")

MAX_DAYS = 60

def fetch_ohlc(ticker, interval, start_date, end_date):
    """Fetch OHLC data for a specific date range."""
    instrument = f"NSE:{ticker}"  # Ensure correct format for the API
    data = {
        "symbol": instrument,
        "resolution": interval,
        "date_format": "1",
        "range_from": start_date,
        "range_to": end_date,
        "cont_flag": "1"
    }
    try:
        logging.info(f"Request data: {data}")
        response = fyers.history(data)
        logging.info(f"API Response for fetch_ohlc: {response}")
        if response['s'] == 'no_data':
            logging.warning("No data available for the given range.")
            return pd.DataFrame()
        if 'candles' not in response:
            logging.error("Invalid API response format. 'candles' key missing.")
            return pd.DataFrame()
        df = pd.DataFrame(response['candles'])
        if df.empty:
            logging.warning("DataFrame is empty after fetching OHLC data.")
            return df
        df.columns = ['date', 'open', 'high', 'low', 'close', 'volume']
        df['date'] = pd.to_datetime(df['date'], unit='s').dt.tz_localize('UTC').dt.tz_convert('Asia/Kolkata').dt.tz_localize(None)
        df.set_index('date', inplace=True)
        return df
    except KeyError as e:
        logging.error(f"KeyError: {e} - Check the API response structure.")
        return pd.DataFrame()
    except Exception as e:
        logging.error(f"Error fetching OHLC data: {e}")
        return pd.DataFrame()

def get_history(symbol1, interval, start_date, end_date):
    """Fetch historical data in chunks."""
    symbol = f"NSE:{symbol1}"  # Ensure correct format for the API
    all_data = pd.DataFrame()
    
    while start_date <= end_date:
        chunk_end_date = min(start_date + dt.timedelta(days=MAX_DAYS), end_date)
        try:
            response = fyers.history({
                "symbol": symbol,
                "resolution": interval,
                "date_format": "1",
                "range_from": start_date,
                "range_to": chunk_end_date,
                "cont_flag": "1"
            })
            logging.info(f"API Response for get_history: {response}")
            if response['s'] == 'no_data':
                logging.warning("No data available for the given chunk.")
                break
            if 'candles' not in response:
                logging.error("Invalid API response format. 'candles' key missing.")
                break
            chunk_data = pd.DataFrame(response['candles'])
            if chunk_data.empty:
                logging.warning("Chunk DataFrame is empty.")
                break
            chunk_data.columns = ['date', 'open', 'high', 'low', 'close', 'volume']
            chunk_data['date'] = pd.to_datetime(chunk_data['date'], unit='s').dt.tz_localize('UTC').dt.tz_convert('Asia/Kolkata').dt.tz_localize(None)
            chunk_data.set_index('date', inplace=True)
            all_data = pd.concat([all_data, chunk_data])
        except KeyError as e:
            logging.error(f"KeyError: {e} - Check the API response structure.")
        except Exception as e:
            logging.error(f"Error fetching history: {e}")
            break
        
        start_date = chunk_end_date + dt.timedelta(days=1)
    
    return all_data

def validate_date(date_str):
    try:
        return dt.datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        logging.error(f"Invalid date format: {date_str}")
        return None

def fetch_data(ticker, interval, start_date, end_date):
    """Fetch historical data based on date range."""
    start_date = validate_date(start_date)
    end_date = validate_date(end_date)
    
    if not start_date or not end_date:
        return pd.DataFrame()
    
    if isinstance(start_date, str):
        start_date = dt.datetime.strptime(start_date, '%Y-%m-%d').date()
    if isinstance(end_date, str):
        end_date = dt.datetime.strptime(end_date, '%Y-%m-%d').date()
    
    total_days = (end_date - start_date).days
    if total_days <= MAX_DAYS:
        return fetch_ohlc(ticker, interval, start_date, end_date)
    else:
        all_data = pd.DataFrame()
        while start_date <= end_date:
            chunk_end_date = min(start_date + dt.timedelta(days=MAX_DAYS), end_date)
            chunk_data = get_history(ticker, interval, start_date, chunk_end_date)
            if chunk_data.empty:
                break
            all_data = pd.concat([all_data, chunk_data])
            start_date = chunk_end_date + dt.timedelta(days=1)
        return all_data

def calculate_sma(df, period: int = 50):
    """Calculate Simple Moving Average."""
    sma = df['close'].rolling(window=period).mean()
    return pd.DataFrame({
        'time': df.index,
        f'SMA {period}': sma
    }).dropna()

def plot_data(df):
    """Plot the data using lightweight-charts."""
    if df.empty:
        logging.warning("No data available to plot.")
        return
    
    chart = Chart()
    df = df.reset_index()
    df.columns = ['time', 'open', 'high', 'low', 'close', 'volume']
    df['time'] = df['time'].astype(str)

    # Calculate and plot SMA
    sma_data = calculate_sma(df, period=50)
    chart.set(df)
    chart.show(block=True)

def main():
    try:
        ticker = input("Enter the ticker symbol (e.g., 'NIFTYBANK'): ").strip()
        interval = input("Enter the interval (e.g., '1' for 1-minute, 'D' for daily): ").strip()
        start_date = input("Enter the start date (YYYY-MM-DD): ").strip()
        end_date = input("Enter the end date (YYYY-MM-DD): ").strip()

        # Validate inputs
        if not ticker or not interval or not start_date or not end_date:
            logging.error("Invalid input. All fields are required.")
            return
        
        # Fetch data
        data = fetch_data(ticker, interval, start_date, end_date)
        
        # Plot data if available
        if not data.empty:
            plot_data(data)
        else:
            logging.warning("No data fetched or error occurred.")
    
    except Exception as e:
        logging.error(f"An error occurred: {e}")

if __name__ == "__main__":
    main()
