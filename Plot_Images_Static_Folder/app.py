import json
import os
import requests
import pyotp
from urllib import parse
import time as tm
import pandas as pd
import datetime
import mplfinance as mpf
from fyers_apiv3 import fyersModel
import credentials as cr
from flask import Flask, render_template, request, redirect, url_for

app = Flask(__name__)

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

def send_login_otp(fy_id, app_id):
    try:
        result_string = requests.post(url=URL_SEND_LOGIN_OTP, json={"fy_id": fy_id, "app_id": app_id})
        if result_string.status_code != 200:
            return [ERROR, result_string.text]
        result = json.loads(result_string.text)
        request_key = result["request_key"]
        return [SUCCESS, request_key]
    except Exception as e:
        return [ERROR, e]

def verify_totp(request_key, totp):
    try:
        result_string = requests.post(url=URL_VERIFY_TOTP, json={"request_key": request_key, "otp": totp})
        if result_string.status_code != 200:
            return [ERROR, result_string.text]
        result = json.loads(result_string.text)
        request_key = result["request_key"]
        return [SUCCESS, request_key]
    except Exception as e:
        return [ERROR, e]

def generate_totp(secret):
    try:
        generated_totp = pyotp.TOTP(secret).now()
        return [SUCCESS, generated_totp]
    except Exception as e:
        return [ERROR, e]

def verify_PIN(request_key, pin):
    try:
        payload = {
            "request_key": request_key,
            "identity_type": "pin",
            "identifier": pin
        }
        result_string = requests.post(url=URL_VERIFY_PIN, json=payload)
        if result_string.status_code != 200:
            return [ERROR, result_string.text]
        result = json.loads(result_string.text)
        access_token = result["data"]["access_token"]
        return [SUCCESS, access_token]
    except Exception as e:
        return [ERROR, e]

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
        result_string = requests.post(url=URL_TOKEN, json=payload, headers=headers)
        if result_string.status_code != 308:
            return [ERROR, result_string.text]
        result = json.loads(result_string.text)
        url = result["Url"]
        auth_code = parse.parse_qs(parse.urlparse(url).query)['auth_code'][0]
        return [SUCCESS, auth_code]
    except Exception as e:
        return [ERROR, e]

def main():
    session = fyersModel.SessionModel(client_id=client_id, secret_key=SECRET_KEY, redirect_uri=REDIRECT_URI, response_type='code', grant_type='authorization_code')

    urlToActivate = session.generate_authcode()
    print(f'URL to activate APP:  {urlToActivate}')

    send_otp_result = send_login_otp(fy_id=FY_ID, app_id=APP_ID_TYPE)
    if send_otp_result[0] != SUCCESS:
        print(f"send_login_otp msg failure - {send_otp_result[1]}")
        return

    generate_totp_result = generate_totp(secret=TOTP_KEY)
    if generate_totp_result[0] != SUCCESS:
        print(f"generate_totp msg failure - {generate_totp_result[1]}")
        return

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
        return

    verify_pin_result = verify_PIN(request_key=request_key_2, pin=PIN)
    if verify_pin_result[0] != SUCCESS:
        print(f"verify_pin_result got failure - {verify_pin_result[1]}")
        return

    token_result = token(fy_id=FY_ID, app_id=APP_ID, redirect_uri=REDIRECT_URI, app_type=APP_TYPE, access_token=verify_pin_result[1])
    if token_result[0] != SUCCESS:
        print(f"token_result msg failure - {token_result[1]}")
        return

    auth_code = token_result[1]
    session.set_token(auth_code)
    response = session.generate_token()
    if response['s'] == 'ERROR':
        print("\n Cannot Login. Check your credentials thoroughly!")
        return

    access_token = response["access_token"]
    print("Access Token:", access_token)

    return access_token

def fetch_historical_data(access_token, symbol, start_date, end_date, resolution):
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

def get_historical_data(access_token, symbol, start_date, end_date, resolution):
    start_date_timestamp = int(datetime.datetime.strptime(start_date, "%Y-%m-%d").timestamp())
    end_date_timestamp = int(datetime.datetime.strptime(end_date, "%Y-%m-%d").timestamp())

    data = fetch_historical_data(access_token, symbol, start_date_timestamp, end_date_timestamp, resolution)
    df = pd.DataFrame(data, columns=['Date', 'Open', 'High', 'Low', 'Close', 'Volume'])
    df['Date'] = pd.to_datetime(df['Date'], unit='s')
    df.set_index('Date', inplace=True)
    return df

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/fetch_data', methods=['POST'])
def fetch_data():
    selected_stock = request.form.get('stock')
    start_date = request.form.get('start_date')
    end_date = request.form.get('end_date')
    resolution = request.form.get('resolution')
    
    access_token = main()
    if access_token and selected_stock and start_date and end_date and resolution:
        df = get_historical_data(access_token, selected_stock, start_date, end_date, resolution)
        
        if df.empty:
            return render_template('index.html', error="No historical data available for the selected stock.", selected_stock=selected_stock)

        plot_dir = 'static'
        if not os.path.exists(plot_dir):
            os.makedirs(plot_dir)

        plot_path = f'{plot_dir}/{selected_stock.replace(":", "_")}.png'
        mpf.plot(df, type='candle', style='charles', title=f'Historical Data for {selected_stock}', ylabel='Price', savefig=plot_path)
        
        return render_template('index.html', plot_url=plot_path, selected_stock=selected_stock)
    return redirect(url_for('index'))

if __name__ == "__main__":
    app.run(debug=True)