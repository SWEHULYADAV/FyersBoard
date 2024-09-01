import json
import requests
import pyotp
from urllib import parse
import time as tm
import pandas as pd
import datetime
from fyers_apiv3 import fyersModel
import credentials as cr
from flask import Flask, render_template, request, redirect, url_for , jsonify

app = Flask(__name__)

# Credentials and API details
APP_ID = cr.APP_ID
APP_TYPE = cr.APP_TYPE
SECRET_KEY = cr.SECRET_KEY
client_id = f'{APP_ID}-{APP_TYPE}'

FY_ID = cr.FY_ID
APP_ID_TYPE = cr.APP_ID_TYPE  # 2 denotes web login

# TOTP and PIN
TOTP_KEY = cr.TOTP_KEY
PIN = cr.PIN
REDIRECT_URI = cr.REDIRECT_URI

# API endpoints
BASE_URL = "https://api-t2.fyers.in/vagator/v2"
BASE_URL_2 = "https://api-t1.fyers.in/api/v3"
URL_SEND_LOGIN_OTP = BASE_URL + "/send_login_otp"
URL_VERIFY_TOTP = BASE_URL + "/verify_otp"
URL_VERIFY_PIN = BASE_URL + "/verify_pin"
URL_TOKEN = BASE_URL_2 + "/token"
URL_VALIDATE_AUTH_CODE = BASE_URL_2 + "/validate-authcode"

SUCCESS = 1
ERROR = -1

# Function to send login OTP
def send_login_otp(fy_id, app_id):
    try:
        result = requests.post(url=URL_SEND_LOGIN_OTP, json={"fy_id": fy_id, "app_id": app_id})
        if result.status_code != 200:
            return [ERROR, result.text]
        response = json.loads(result.text)
        request_key = response["request_key"]
        return [SUCCESS, request_key]
    except Exception as e:
        return [ERROR, str(e)]

# Function to verify TOTP
def verify_totp(request_key, totp):
    try:
        result = requests.post(url=URL_VERIFY_TOTP, json={"request_key": request_key, "otp": totp})
        if result.status_code != 200:
            return [ERROR, result.text]
        response = json.loads(result.text)
        request_key = response["request_key"]
        return [SUCCESS, request_key]
    except Exception as e:
        return [ERROR, str(e)]

# Function to generate TOTP
def generate_totp(secret):
    try:
        generated_totp = pyotp.TOTP(secret).now()
        return [SUCCESS, generated_totp]
    except Exception as e:
        return [ERROR, str(e)]

# Function to verify PIN
def verify_PIN(request_key, pin):
    try:
        payload = {
            "request_key": request_key,
            "identity_type": "pin",
            "identifier": pin
        }
        result = requests.post(url=URL_VERIFY_PIN, json=payload)
        if result.status_code != 200:
            return [ERROR, result.text]
        response = json.loads(result.text)
        access_token = response["data"]["access_token"]
        return [SUCCESS, access_token]
    except Exception as e:
        return [ERROR, str(e)]

# Function to get authentication code
def token(fy_id, app_id, redirect_uri, app_type, access_token):
    try:
        payload = {
            "fyers_id": fy_id,
            "app_id": app_id,
            "redirect_uri": redirect_uri,
            "appType": app_type,
            "code_challenge": "",
            "state": "sample_state",
            "scope": "",
            "nonce": "",
            "response_type": "code",
            "create_cookie": True
        }
        headers = {'Authorization': f'Bearer {access_token}'}
        result = requests.post(url=URL_TOKEN, json=payload, headers=headers)
        if result.status_code != 308:
            return [ERROR, result.text]
        response = json.loads(result.text)
        url = response["Url"]
        auth_code = parse.parse_qs(parse.urlparse(url).query)['auth_code'][0]
        return [SUCCESS, auth_code]
    except Exception as e:
        return [ERROR, str(e)]

# Function to get access token
def main():
    session = fyersModel.SessionModel(client_id=client_id, secret_key=SECRET_KEY, redirect_uri=REDIRECT_URI, response_type='code', grant_type='authorization_code')
    urlToActivate = session.generate_authcode()
    print(f'URL to activate APP: {urlToActivate}')

    send_otp_result = send_login_otp(fy_id=FY_ID, app_id=APP_ID_TYPE)
    if send_otp_result[0] != SUCCESS:
        print(f"send_login_otp msg failure - {send_otp_result[1]}")
        return None

    generate_totp_result = generate_totp(secret=TOTP_KEY)
    if generate_totp_result[0] != SUCCESS:
        print(f"generate_totp msg failure - {generate_totp_result[1]}")
        return None

    for _ in range(3):
        request_key = send_otp_result[1]
        totp = generate_totp_result[1]
        verify_totp_result = verify_totp(request_key=request_key, totp=totp)
        if verify_totp_result[0] != SUCCESS:
            print(f"verify_totp_result msg failure - {verify_totp_result[1]}")
            tm.sleep(1)
        else:
            request_key_2 = verify_totp_result[1]
            break
    else:
        print("Failed to verify TOTP")
        return None

    verify_pin_result = verify_PIN(request_key=request_key_2, pin=PIN)
    if verify_pin_result[0] != SUCCESS:
        print(f"verify_pin_result got failure - {verify_pin_result[1]}")
        return None

    token_result = token(fy_id=FY_ID, app_id=APP_ID, redirect_uri=REDIRECT_URI, app_type=APP_TYPE, access_token=verify_pin_result[1])
    if token_result[0] != SUCCESS:
        print(f"token_result msg failure - {token_result[1]}")
        return None

    auth_code = token_result[1]
    session.set_token(auth_code)
    response = session.generate_token()
    if response['s'] == 'ERROR':
        print("\n Cannot Login. Check your credentials thoroughly!")
        return None

    access_token = response["access_token"]
    print("Access Token:", access_token)
    return access_token

# Function to fetch historical data
def fetch_historical_data(access_token, symbol, start_date, end_date, resolution="D"):
    fyers = fyersModel.FyersModel(client_id=client_id, is_async=False, token=access_token, log_path="")
    data = {
        "symbol": symbol,
        "resolution": resolution,
        "date_format": "0",
        "range_from": start_date,
        "range_to": end_date,
        "cont_flag": "1"
    }
    response = fyers.history(data=data)
    return response['candles']

# Function to get all historical data in chunks
def get_all_historical_data(access_token, symbol, start_date, end_date, resolution="D"):
    start_timestamp = int(datetime.datetime.strptime(start_date, '%Y-%m-%d').timestamp())
    end_timestamp = int(datetime.datetime.strptime(end_date, '%Y-%m-%d').timestamp())

    all_data = []
    current_start = start_timestamp
    increment = 60 * 60 * 24 * 30  # 30 days in seconds

    while current_start < end_timestamp:
        current_end = min(current_start + increment, end_timestamp)
        print(f"Fetching data from {current_start} to {current_end}")
        data_chunk = fetch_historical_data(access_token, symbol, current_start, current_end, resolution)
        all_data.extend(data_chunk)
        current_start = current_end + 1  # Move to the next chunk

    df = pd.DataFrame(all_data, columns=['Date', 'Open', 'High', 'Low', 'Close', 'Volume'])
    df['Date'] = pd.to_datetime(df['Date'], unit='s')
    df.set_index('Date', inplace=True)
    return df

# Function to prepare chart data
def prepare_chart_data(df, chart_type):
    chart_data = {
        "labels": df.index.strftime('%Y-%m-%d').tolist(),
        "datasets": [
            {
                "label": "Close Price",
                "data": df['Close'].tolist(),
                "borderColor": "#3e95cd",
                "fill": False
            },
            {
                "label": "Open Price",
                "data": df['Open'].tolist(),
                "borderColor": "#8e5ea2",
                "fill": False
            }
        ]
    }
    return chart_data

# Route to render the index page
@app.route('/')
def index():
    return render_template('index.html')

# Route to fetch and display data
@app.route('/fetch_data', methods=['POST'])
def fetch_data():
    try:
        selected_stock = request.form.get('stock')
        start_date = request.form.get('start_date')
        end_date = request.form.get('end_date')
        resolution = request.form.get('resolution', 'D')

        # Assuming `main` and `get_all_historical_data` are defined elsewhere
        access_token = main()
        if access_token and selected_stock and start_date and end_date:
            df = get_all_historical_data(access_token, selected_stock, start_date, end_date, resolution)
            
            chart_data = df.reset_index().to_dict('records')
            chart_data = [
                {
                    'time': int(pd.to_datetime(record['Date']).timestamp()) * 1000,  # Convert to milliseconds
                    'open': record['Open'],
                    'high': record['High'],
                    'low': record['Low'],
                    'close': record['Close']
                } for record in chart_data
            ]
            return jsonify(chart_data)
        else:
            return jsonify({"error": "Invalid input parameters"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True)
