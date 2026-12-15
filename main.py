
import os
import requests
from datetime import datetime, timezone, timedelta

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API_KEY = os.environ["TWELVE_DATA_API_KEY"]

def send_message(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    r = requests.post(
        url,
        data={"chat_id": CHAT_ID, "text": message},
        timeout=20
    )
    r.raise_for_status()

def get_candles():
    url = "https://api.twelvedata.com/time_series"
    params = {
        "symbol": "EUR/USD",
        "interval": "5min",
        "outputsize": 100,
        "timezone": "UTC",
        "apikey": API_KEY
    }
    r = requests.get(url, params=params, timeout=20)
    r.raise_for_status()
    data = r.json()

    if "values" not in data:
        raise RuntimeError(data.get("message", "No market data"))

    candles = data["values"]
    candles.sort(key=lambda x: x["datetime"])

    now = datetime.now(timezone.utc)
    closed = []

    for c in candles:
        t = datetime.fromisoformat(c["datetime"])
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)

        if t + timedelta(minutes=5, seconds=10) <= now:
            closed.append({
                "time": c["datetime"],
                "close": float(c["close"])
            })

    return closed

def ema(values, period):
    result = []
    multiplier = 2 / (period + 1)
    current = sum(values[:period]) / period
    result.extend([None] * (period - 1))
    result.append(current)

    for price in values[period:]:
        current = price * multiplier + current * (1 - multiplier)
        result.append(current)

    return result

def rsi(values, period=14):
    changes = [values[i] - values[i-1] for i in range(1, len(values))]
    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100

    return 100 - (100 / (1 + avg_gain / avg_loss))

def analyze():
    candles = get_candles()

    if len(candles) < 40:
        return "NO TRADE — Not enough candle data."

    prices = [c["close"] for c in candles]
    fast = ema(prices, 9)
    slow = ema(prices, 21)

    previous_fast = fast[-2]
    previous_slow = slow[-2]
    current_fast = fast[-1]
    current_slow = slow[-1]
    current_rsi = rsi(prices)

    signal = "NO TRADE"

    if previous_fast <= previous_slow and current_fast > current_slow:
        if 52 <= current_rsi <= 68:
            signal = "BUY"

    elif previous_fast >= previous_slow and current_fast < current_slow:
        if 32 <= current_rsi <= 48:
            signal = "SELL"

    return (
        f"🤖 QUANT IQ AI\n"
        f"Pair: EUR/USD\n"
        f"Timeframe: M5\n"
        f"Signal: {signal}\n"
        f"RSI: {current_rsi:.2f}\n"
        f"Price: {prices[-1]:.5f}\n"
        f"Candle: {candles[-1]['time']} UTC\n"
        f"Strategy: EMA 9/21 + RSI 14\n"
        f"Status: Experimental — demo testing only"
    )

if __name__ == "__main__":
    try:
        send_message(analyze())
    except Exception as e:
        print("ERROR:", str(e))
        raise
