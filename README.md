# Fyers Trading Dashboard (prototype)

A prototype I built as a freelance project. It connects to the Fyers trading API and shows market data and orders in a simple web page.

This is an early prototype, not a finished product. Please read the notes at the bottom before you run it.

## What is inside

- **Live_Hist_Working** - Flask web app with login. Shows live quotes, historical data and your orders. It can also place, modify and cancel orders through the Fyers API.
- **Plot_Graphs** - small Flask app that fetches historical data and plots a chart.
- **Plot_Images_Static_Folder** - same idea, but the chart is saved as an image.
- **TradingViewConsole** - script that streams real time data and draws it with lightweight-charts. Has a list of symbols and a history helper.

## Tech

Python, Flask, Flask-SocketIO, SQLAlchemy, pandas, pyotp, requests, lightweight-charts and the fyers-apiv3 package.

## How to run

1. Make a Fyers API app in your own Fyers account.
2. Open the `credentials.py` file in the folder you want to run and put your own values in place of the `YOUR_...` text.
3. Install the packages: `pip install -r requirements.txt` (the list is in the TradingViewConsole folder).
4. Run `python app.py` in that folder.

## Notes

- **No keys are included.** All values in `credentials.py` and `access.txt` are placeholders. Use your own, and never push them to GitHub.
- The order functions can place real orders. Test with a small quantity first and use it at your own risk.
- This is not financial advice, and it is not connected to Fyers in any official way.
