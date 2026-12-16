
import os
import json
import requests
from datetime import datetime, timezone, timedelta

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API_KEY = os.environ["TWELVE_DATA_API_KEY"]

STATE_FILE = "state.json"
PAIR = "EUR/USD"


def send_message(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    response = requests.post(
        url,
        data={"chat_id": CHAT_ID, "text": message},
        timeout=20
    )
    response.raise_for_status()


def load_state():
    if not os.path.exists(STATE_FILE):
        return {
            "pending": None,
            "history": [],
            "last_signal_candle": None
        }

    with open(STATE_FILE, "r") as file:
        return json.load(file)


def save_state(state):
    with open(STATE_FILE, "w") as file:
        json.dump(state, file, indent=2)


def parse_time(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def get_candles():
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": PAIR,
            "interval": "5min",
            "outputsize": 100,
            "timezone": "UTC",
            "apikey": API_KEY
        },
        timeout=20
    )
    response.raise_for_status()
    data = response.json()

    if "values" not in data:
        raise RuntimeError(data.get("message", "No market data"))

    now = datetime.now(timezone.utc)
    candles = []

    for item in sorted(data["values"], key=lambda x: x["datetime"]):
        start = parse_time(item["datetime"])

        if start + timedelta(minutes=5, seconds=5) <= now:
            candles.append({
                "time": start,
                "open": float(item["open"]),
                "high": float(item["high"]),
                "low": float(item["low"]),
                "close": float(item["close"])
            })

    return candles


def ema(values, period):
    multiplier = 2 / (period + 1)
    current = sum(values[:period]) / period
    result = [None] * (period - 1) + [current]

    for price in values[period:]:
        current = price * multiplier + current * (1 - multiplier)
        result.append(current)

    return result


def calculate_rsi(values, period=14):
    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]

    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period

    for i in range(period, len(changes)):
        average_gain = (
            average_gain * (period - 1) + gains[i]
        ) / period
        average_loss = (
            average_loss * (period - 1) + losses[i]
        ) / period

    if average_loss == 0:
        return 100.0

    rs = average_gain / average_loss
    return 100 - (100 / (1 + rs))


def candle_pattern(previous, current):
    body = abs(current["close"] - current["open"])
    candle_range = current["high"] - current["low"]

    if candle_range <= 0:
        return "NONE", 0

    upper = current["high"] - max(
        current["open"], current["close"]
    )
    lower = min(
        current["open"], current["close"]
    ) - current["low"]

    if body / candle_range <= 0.10:
        return "DOJI", 0

    prev_bear = previous["close"] < previous["open"]
    prev_bull = previous["close"] > previous["open"]
    bull = current["close"] > current["open"]
    bear = current["close"] < current["open"]

    if prev_bear and bull and (
        current["open"] <= previous["close"]
        and current["close"] >= previous["open"]
    ):
        return "BULLISH ENGULFING", 2

    if prev_bull and bear and (
        current["open"] >= previous["close"]
        and current["close"] <= previous["open"]
    ):
        return "BEARISH ENGULFING", -2

    if lower >= body * 2 and upper <= body and bull:
        return "BULLISH PIN BAR", 1

    if upper >= body * 2 and lower <= body and bear:
        return "BEARISH PIN BAR", -1

    return "NONE", 0


def evaluate_pending(state, candles):
    pending = state.get("pending")

    if not pending:
        return

    target_time = parse_time(pending["target_time"])

    target = next(
        (c for c in candles if c["time"] == target_time),
        None
    )

    if target is None:
        return

    entry = float(pending["entry_price"])
    exit_price = target["close"]
    direction = pending["signal"]

    if exit_price == entry:
        result = "DRAW"
    elif direction == "BUY" and exit_price > entry:
        result = "WIN"
    elif direction == "SELL" and exit_price < entry:
        result = "WIN"
    else:
        result = "LOSS"

    record = {
        "signal": direction,
        "entry": entry,
        "exit": exit_price,
        "target_time": pending["target_time"],
        "result": result
    }

    state["history"].append(record)
    state["pending"] = None

    wins = sum(x["result"] == "WIN" for x in state["history"])
    losses = sum(x["result"] == "LOSS" for x in state["history"])
    draws = sum(x["result"] == "DRAW" for x in state["history"])

    decided = wins + losses
    win_rate = (wins / decided * 100) if decided else 0

    send_message(
        "📊 QUANT IQ AI — RESULT\n"
        "━━━━━━━━━━━━━━\n"
        f"Signal: {direction}\n"
        f"Result: {result}\n"
        f"Entry: {entry:.5f}\n"
        f"Exit: {exit_price:.5f}\n"
        "━━━━━━━━━━━━━━\n"
        f"Wins: {wins} | Losses: {losses} | Draws: {draws}\n"
        f"Win rate: {win_rate:.1f}%\n"
        "Demo tracking only"
    )


def create_signal(state, candles):
    if state.get("pending"):
        return

    if len(candles) < 40:
        send_message("QUANT IQ AI\nNO TRADE — Not enough data.")
        return

    closes = [c["close"] for c in candles]
    fast = ema(closes, 9)
    slow = ema(closes, 21)
    rsi = calculate_rsi(closes)

    previous = candles[-2]
    current = candles[-1]

    pattern, pattern_score = candle_pattern(previous, current)

    buy = 0
    sell = 0

    if fast[-1] > slow[-1]:
        buy += 1
    elif fast[-1] < slow[-1]:
        sell += 1

    if pattern_score > 0:
        buy += pattern_score
    elif pattern_score < 0:
        sell += abs(pattern_score)

    if closes[-1] > closes[-4]:
        buy += 1
    elif closes[-1] < closes[-4]:
        sell += 1

    if 50 < rsi < 68:
        buy += 1
    elif 32 < rsi < 50:
        sell += 1

    signal = "NO TRADE"

    if buy >= 3 and buy >= sell + 2:
        signal = "BUY"
    elif sell >= 3 and sell >= buy + 2:
        signal = "SELL"

    target_time = current["time"] + timedelta(minutes=5)
    now = datetime.now(timezone.utc)

    if now > target_time + timedelta(seconds=30):
        signal = "NO TRADE — SIGNAL TOO LATE"

    if signal in ("BUY", "SELL"):
        candle_id = target_time.isoformat()

        if state.get("last_signal_candle") == candle_id:
            return

        state["last_signal_candle"] = candle_id
        state["pending"] = {
            "signal": signal,
            "entry_price": current["close"],
            "target_time": candle_id
        }

    send_message(
        "🤖 QUANT IQ AI\n"
        "━━━━━━━━━━━━━━\n"
        f"Pair: {PAIR}\n"
        "Timeframe: M5\n"
        f"Signal: {signal}\n"
        f"Next candle: {target_time.strftime('%H:%M:%S')} UTC\n"
        f"Reference price: {current['close']:.5f}\n"
        f"Pattern: {pattern}\n"
        f"RSI: {rsi:.2f}\n"
        f"BUY score: {buy}\n"
        f"SELL score: {sell}\n"
        "━━━━━━━━━━━━━━\n"
        "Experimental — DEMO ONLY"
    )


def main():
    state = load_state()
    candles = get_candles()

    evaluate_pending(state, candles)
    create_signal(state, candles)

    save_state(state)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("ERROR:", str(error))
        raise
