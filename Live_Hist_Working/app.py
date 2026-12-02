import json
import pyotp
import requests
import threading
import time as tm
import pandas as pd
from urllib import parse
import credentials as cr
from flask_cors import CORS
from datetime import datetime
from fyers_apiv3 import fyersModel
from flask_socketio import SocketIO
from flask_sqlalchemy import SQLAlchemy
from fyers_apiv3.FyersWebsocket import data_ws, order_ws
from werkzeug.security import generate_password_hash, check_password_hash
from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
######################## ########################
app = Flask(__name__)
app.secret_key = 'your_secret_key'  # Change this to a random secret key
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///users.db'
db = SQLAlchemy(app)
CORS(app, resources={r"/*": {"origins": "*"}})
socketio = SocketIO(app, cors_allowed_origins="*")

# Credentials and API details
FY_ID = cr.FY_ID
APP_ID = cr.APP_ID
APP_TYPE = cr.APP_TYPE
SECRET_KEY = cr.SECRET_KEY
APP_ID_TYPE = cr.APP_ID_TYPE
client_id = f'{APP_ID}-{APP_TYPE}'

# TOTP and PIN
PIN = cr.PIN
TOTP_KEY = cr.TOTP_KEY
REDIRECT_URI = cr.REDIRECT_URI

# API endpoints
BASE_URL = "https://api-t2.fyers.in/vagator/v2"
BASE_URL_2 = "https://api-t1.fyers.in/api/v3"
URL_SEND_LOGIN_OTP = BASE_URL + "/send_login_otp"
URL_VERIFY_TOTP = BASE_URL + "/verify_otp"
URL_VERIFY_PIN = BASE_URL + "/verify_pin"
URL_TOKEN = BASE_URL_2 + "/token"
SUCCESS = 1
ERROR = -1
URL_VALIDATE_AUTH_CODE = BASE_URL_2 + "/validate-authcode"
######################## DataBase Connection And Login/Logout ########################
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)

# Create the database and add the admin user if it doesn't exist
with app.app_context():
    db.create_all()
    if not User.query.filter_by(email='admin@example.com').first():
        admin = User(email='admin@example.com', password=generate_password_hash('change-me'))
        db.session.add(admin)
        db.session.commit()

@app.route('/')
def home():
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        user = User.query.filter_by(email=email).first()
        
        if user and check_password_hash(user.password, password):
            session['user'] = user.email
            flash('Login successful!', 'success')
            return redirect(url_for('index'))  # Redirect to index.html
        else:
            flash('Invalid email or password.', 'danger')
    
    return render_template('login.html')

@app.route('/index')
def index():
    if 'user' in session:
        return render_template('index.html', user=session['user'])  # Pass user to the template
    return redirect(url_for('login'))

@app.route('/logout', methods=['POST'])
def logout():
    session.clear() # Remove user from session
    flash('You have been logged out.', 'info')  # Flash message for logout
    return redirect(url_for('login'))  # Redirect to login page

######################## Fetch Live Data And Manage Orders ########################
client_id = 'YOUR_CLIENT_ID'
fyers = fyersModel.FyersModel(client_id=client_id, token=cr.access_token, is_async=False, log_path="")

# Global variables
current_symbol = ""
previous_symbol = ""
ohlc_data = pd.DataFrame(columns=['time', 'open', 'high', 'low', 'close'])
ws_connection = None

def clear_data():
    """Clear existing OHLC data."""
    global ohlc_data
    ohlc_data = pd.DataFrame(columns=['time', 'open', 'high', 'low', 'close'])
    # Send empty data to frontend to clear charts
    socketio.emit('new_data', [])

def update_chart():
    """Update the chart with new OHLC data."""
    if not ohlc_data.empty:
        socketio.emit('new_data', ohlc_data.to_dict(orient='records'))

def onmessage(message):
    """Handle incoming WebSocket messages."""
    global ohlc_data, current_symbol
    
    if message.get('type') == 'dp' and message.get('symbol') == current_symbol:
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        
        # Calculate OHLC from depth data
        bid_prices = [message.get(f'bid_price{i}', None) for i in range(1, 6)]
        ask_prices = [message.get(f'ask_price{i}', None) for i in range(1, 6)]

        bid_price = sum(price for price in bid_prices if price is not None) / len([p for p in bid_prices if p is not None]) if any(bid_prices) else None
        ask_price = sum(price for price in ask_prices if price is not None) / len([p for p in ask_prices if p is not None]) if any(ask_prices) else None

        if bid_price is not None and ask_price is not None:
            latest_data = {
                'time': timestamp,
                'open': bid_price,
                'high': max(bid_price, ask_price),
                'low': min(bid_price, ask_price),
                'close': ask_price
            }

            new_data = pd.DataFrame([latest_data])
            ohlc_data = pd.concat([ohlc_data, new_data], ignore_index=True)
            update_chart()

def handle_symbol_change(new_symbol):
    """Handle symbol change including unsubscription and resubscription."""
    global current_symbol, previous_symbol, ws_connection
    
    if ws_connection:
        # Unsubscribe from previous symbol if it exists
        if previous_symbol:
            try:
                ws_connection.unsubscribe([previous_symbol])
                print(f"Unsubscribed from {previous_symbol}")
            except Exception as e:
                print(f"Error unsubscribing from {previous_symbol}: {e}")

        # Clear existing data
        clear_data()
        
        # Update symbols
        previous_symbol = current_symbol
        current_symbol = new_symbol
        
        # Subscribe to new symbol
        try:
            ws_connection.subscribe(symbols=[new_symbol], data_type="DepthUpdate")
            print(f"Subscribed to {new_symbol}")
        except Exception as e:
            print(f"Error subscribing to {new_symbol}: {e}")

# WebSocket connection handlers
def onopen():
    """Subscribe to market data on WebSocket connection."""
    global current_symbol, ws_connection
    if current_symbol and ws_connection:
        ws_connection.subscribe(symbols=[current_symbol], data_type="DepthUpdate")
        print(f"Initial subscription to {current_symbol}")

def onerror(error):
    """Handle WebSocket errors."""
    print(f"WebSocket error: {error}")
    socketio.emit('error', {'message': str(error)})

def onclose(message):
    """Handle WebSocket connection closure."""
    print(f"WebSocket closed: {message}")
    global ws_connection
    ws_connection = None

# SocketIO event handlers
@socketio.on('connect')
def handle_connect():
    """Handle client connection."""
    global ws_connection
    if not ws_connection:
        ws_connection = data_ws.FyersDataSocket(
            access_token=cr.access_token,
            log_path="",
            litemode=False,
            write_to_file=False,
            reconnect=True,
            on_connect=onopen,
            on_close=onclose,
            on_error=onerror,
            on_message=onmessage
        )
        ws_connection.connect()
        print("WebSocket connection established")

@socketio.on('search')
def handle_search(data):
    """Handle symbol search and subscription."""
    new_symbol = data.get('symbol', '').strip()
    if new_symbol:
        handle_symbol_change(new_symbol)

@socketio.on('disconnect')
def handle_disconnect():
    """Handle client disconnection."""
    global ws_connection, current_symbol, previous_symbol
    if ws_connection:
        if current_symbol:
            try:
                ws_connection.unsubscribe([current_symbol])
            except Exception as e:
                print(f"Error during unsubscription: {str(e)}")
        
        # Remove the line that calls ws_connection.close()
        ws_connection = None
        current_symbol = ""
        previous_symbol = ""

    clear_data()

new_access_token = f"{client_id}:{cr.access_token}"
# Create a FyersModel instance
fyers_model = fyersModel.FyersModel(client_id=client_id, token=cr.access_token, is_async=False)

# Global variables to store WebSocket data and canceled orders
order_data = []
trade_data = []
position_data = []
canceled_orders_list = []

def onOrder(message):
    """Callback function to handle incoming order messages."""
    global order_data
    order_data.append(message)  # Store incoming order messages

def onTrade(message):
    """Callback function to handle incoming trade messages."""
    global trade_data
    trade_data.append(message)  # Store incoming trade messages

def onPosition(message):
    """Callback function to handle incoming position messages."""
    global position_data
    position_data.append(message)  # Store incoming position messages

def onerror(message):
    """Callback function to handle WebSocket errors."""
    print("Error:", message)

def onclose(message):
    """Callback function to handle WebSocket connection close events."""
    print("Connection closed:", message)

def onopen():
    """Callback function to subscribe to data types upon WebSocket connection."""
    data_type = "OnOrders,OnTrades,OnPositions"
    fyers.subscribe(data_type=data_type)
    fyers.keep_running()  # Keep the socket running to receive real-time data

# Create a FyersDataSocket instance
fyers = order_ws.FyersOrderSocket(
    access_token=new_access_token,
    write_to_file=False,
    log_path="",
    on_connect=onopen,
    on_close=onclose,
    on_error=onerror,
    on_orders=onOrder,
    on_positions=onPosition,
    on_trades=onTrade
)

def run_socket():
    """Function to run the WebSocket connection in a separate thread."""
    fyers.connect()

@app.route('/fetch_orders', methods=['GET'])
def fetch_orders():
    """Fetch order book, positions, trade book, and canceled orders."""
    try:
        # Fetch order book
        order_response = fyers_model.orderbook()
        order_df = pd.DataFrame(order_response.get('orderBook', []))

        # Rename the orderDateTime column
        order_df.rename(columns={'orderDateTime': 'order_time'}, inplace=True)

        # Add price column
        if 'averagePrice' in order_df.columns:
            order_df['price'] = order_df['averagePrice']
        elif 'limitPrice' in order_df.columns:
            order_df['price'] = order_df['limitPrice']

        # Fetch positions
        position_response = fyers_model.positions()
        position_df = pd.DataFrame(position_response.get('netPositions', []))

        # Fetch trade book
        trade_response = fyers_model.tradebook()
        trade_df = pd.DataFrame(trade_response.get('tradeBook', []))

        # Convert order_time to datetime and format it
        if 'order_time' in order_df.columns:
            order_df['order_time'] = pd.to_datetime(order_df['order_time'], format='%d-%b-%Y %H:%M:%S')
            order_df['order_time'] = order_df['order_time'].dt.strftime('%d/%m/%Y %I:%M:%S %p')

        # Convert canceled orders list to DataFrame
        canceled_orders_df = pd.DataFrame(canceled_orders_list)

        # Process cancellation_time if exists in canceled_orders_df
        if not canceled_orders_df.empty and 'cancellation_time' in canceled_orders_df.columns:
            canceled_orders_df['cancellation_time'] = pd.to_datetime(canceled_orders_df['cancellation_time'], format='%d-%b-%Y %H:%M:%S')
            canceled_orders_df['cancellation_time'] = canceled_orders_df['cancellation_time'].dt.strftime('%d/%m/%Y %I:%M:%S %p')

        return render_template('orders_data.html', 
                               order_df=order_df, 
                               position_df=position_df, 
                               trade_df=trade_df,
                               canceled_orders=canceled_orders_df)  # Pass the canceled orders DataFrame
    except Exception as e:
        return f"Error fetching data: {e}"

@app.route('/place_order', methods=['POST'])
def place_order():
    """Place an order based on user input."""
    data = request.form.to_dict()
    try:
        # Convert types
        data["qty"] = int(data["qty"])
        data["type"] = int(data["type"])
        data["side"] = int(data["side"])
        data["limitPrice"] = float(data["limitPrice"])
        data["stopPrice"] = float(data["stopPrice"])
        data["disclosedQty"] = int(data["disclosedQty"])
        data["offlineOrder"] = data["offlineOrder"] == 'True'

        if data["productType"] in ["CO", "BO"]:
            data["stopLoss"] = float(data.get("stopLoss", 0))
            data["takeProfit"] = float(data.get("takeProfit", 0))
        else:
            data["stopLoss"] = 0
            data["takeProfit"] = 0

        data["orderTag"] = data.get("orderTag", "").strip()

        # Place the order
        response = fyers_model.place_order(data=data)
        flash(f"Order Placement Response: {response}", "success")
    except Exception as e:
        flash(f"Error placing order: {e}", "danger")

    return redirect(url_for('index'))

@app.route('/modify_order', methods=['POST'])
def modify_order():
    """Modify an existing order."""
    orderId = request.form['orderId'].strip()
    
    try:
        data = {
            "id": orderId,
            "type": int(request.form['type']),
            "limitPrice": float(request.form['limitPrice']),
            "qty": int(request.form['qty'])
        }
        
        response = fyers_model.modify_order(data=data)
        flash(f"Order Modification Response: {response}", "success")
    except KeyError as e:
        flash(f"Missing field: {e}", "danger")
    except Exception as e:
        flash(f"Error modifying order: {e}", "danger")

    return redirect(url_for('fetch_orders'))  # Ensure this fetches the latest data

@app.route('/cancel_order', methods=['POST'])
def cancel_order():
    """Cancel an existing order."""
    orderId = request.form['orderId'].strip()
    
    try:
        response = fyers_model.cancel_order(data={"id": orderId})
        # Fetch order details (you might need to adjust this part based on your API response)
        order_details = fyers_model.orderbook().get('orderBook', [])
        canceled_order = next((order for order in order_details if order['id'] == orderId), None)

        # Append relevant details to the canceled_orders_list
        if canceled_order:
            canceled_orders_list.append({
                'id': orderId,
                'symbol': canceled_order.get('symbol'),
                'price': canceled_order.get('limitPrice'),  # or 'averagePrice' based on your requirement
                'qty': canceled_order.get('qty'),
                'side': canceled_order.get('side'),
                'cancellation_time': pd.Timestamp.now().strftime('%d-%b-%Y %H:%M:%S'),
                'response': response
            })

        flash(f"Order Cancellation Response: {response}", "success")
    except Exception as e:
        flash(f"Error canceling order: {e}", "danger")

    return redirect(url_for('fetch_order'))
######################## Fetch Historical Data ########################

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
    start_timestamp = int(datetime.strptime(start_date, '%Y-%m-%d').timestamp())
    end_timestamp = int(datetime.strptime(end_date, '%Y-%m-%d').timestamp())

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
def prepare_chart_data(df):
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

# Route to fetch and display data
@app.route('/fetch_data', methods=['POST'])
def fetch_data():
    try:
        selected_stock = request.form.get('stock')
        start_date = request.form.get('start_date')
        end_date = request.form.get('end_date')
        resolution = request.form.get('resolution', 'D')

        # Debugging outputs
        print("Selected Stock:", selected_stock)
        print("Start Date:", start_date)
        print("End Date:", end_date)
        print("Resolution:", resolution)
        print("Access Token:", cr.access_token)

        if cr.access_token and selected_stock and start_date and end_date:
            df = get_all_historical_data(cr.access_token, selected_stock, start_date, end_date, resolution)

            # Check if df is empty
            if df.empty:
                return jsonify({"error": "No data fetched"}), 404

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
        # Log the exception
        print("Error:", str(e))
        return jsonify({"error": str(e)}), 500

@app.route('/historicalData')
def historical_data():
    return render_template('historicalData.html')

@app.route('/fetch_quotes', methods=['POST'])
def fetch_quotes():
    try:
        symbols = request.json.get('symbols', [])
        if not symbols:
            return jsonify({"error": "No symbols provided"}), 400

        fyers = fyersModel.FyersModel(client_id=client_id, is_async=False, token=cr.access_token, log_path="")
        quote_data = fyers.quotes(symbols)
        return jsonify(quote_data), 200

    except Exception as e:
        print(f"Error fetching quotes: {str(e)}")
        return jsonify({"error": str(e)}), 500
    
########################   ########################
##### App Execution #####
if __name__ == "__main__":
    # Start the WebSocket in a separate thread
    socket_thread = threading.Thread(target=run_socket)
    socket_thread.start()    
    socketio.run(app, debug=True)
    
