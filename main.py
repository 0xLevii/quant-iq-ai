
import os
import json
import requests
from datetime import datetime, timezone, timedelta

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API_KEY = os.environ["TWELVE_DATA_API_KEY"]

STATE_FILE = "state.json"
PAIR = "EUR/USD"
INTERVAL = 5


def send_message(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    response = requests.post(
        url,
        data={"chat_id": CHAT_ID, "text": message},
        timeout=20
    )
    response.raise_for_status()


def load_state():
    default = {
        "pending": None,
        "history": [],
        "last_signal_candle": None
    }

    if not os.path.exists(STATE_FILE):
        return default

    with open(STATE_FILE, "r") as file:
        saved = json.load(file)

    for key, value in default.items():
        saved.setdefault(key, value)

    return saved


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
        raise RuntimeError(data.get("message", "Market data unavailable"))

    now = datetime.now(timezone.utc)
    candles = []

    for item in sorted(data["values"], key=lambda x: x["datetime"]):
        start = parse_time(item["datetime"])

        # Use completed candles only.
        if start + timedelta(minutes=INTERVAL, seconds=5) <= now:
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

    gains = [max(change, 0) for change in changes]
    losses = [max(-change, 0) for change in changes]

    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period

    for i in range(period, len(changes)):
        average_gain = (
            average_gain * (period - 1) + gains[i]
        ) / period

        average_loss = (
            average_loss * (period - 1) + losses[i]
        ) / period

    if average_gain == 0 and average_loss == 0:
        return 50.0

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

    # Evaluate the target candle from its OPEN to its CLOSE.
    entry = target["open"]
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

    state["history"].append({
        "signal": direction,
        "entry": entry,
        "exit": exit_price,
        "target_time": pending["target_time"],
        "result": result
    })

    state["pending"] = None

    wins = sum(x["result"] == "WIN" for x in state["history"])
    losses = sum(x["result"] == "LOSS" for x in state["history"])
    draws = sum(x["result"] == "DRAW" for x in state["history"])

    decided = wins + losses
    win_rate = wins / decided * 100 if decided else 0

    send_message(
        "📊 QUANT IQ AI — RESULT\n"
        "━━━━━━━━━━━━━━\n"
        f"Signal: {direction}\n"
        f"Result: {result}\n"
        f"Entry (candle open): {entry:.5f}\n"
        f"Exit (candle close): {exit_price:.5f}\n"
        "━━━━━━━━━━━━━━\n"
        f"Wins: {wins} | Losses: {losses} | Draws: {draws}\n"
        f"Win rate: {win_rate:.1f}%\n"
        "Historical candle test — DEMO ONLY"
    )


def create_signal(state, candles):
    if state.get("pending"):
        return

    if len(candles) < 40:
        return

    closes = [c["close"] for c in candles]

    fast = ema(closes, 9)
    slow = ema(closes, 21)
    rsi_value = calculate_rsi(closes)

    previous = candles[-2]
    current = candles[-1]

    pattern, pattern_score = candle_pattern(previous, current)

    buy = 0
    sell = 0

    # Trend
    if fast[-1] > slow[-1]:
        buy += 2
    elif fast[-1] < slow[-1]:
        sell += 2

    # Candle pattern
    if pattern_score > 0:
        buy += pattern_score
    elif pattern_score < 0:
        sell += abs(pattern_score)

    # Momentum
    if closes[-1] > closes[-4]:
        buy += 2
    elif closes[-1] < closes[-4]:
        sell += 2

    # RSI confirmation
    if 50 < rsi_value < 68:
        buy += 1
    elif 32 < rsi_value < 50:
        sell += 1

    # Pick the stronger side. If tied, wait for a clearer setup.
    if buy > sell:
        signal = "BUY"
    elif sell > buy:
        signal = "SELL"
    else:
        return

    strongest = max(buy, sell)
    total = buy + sell
    score = round(strongest / total * 100) if total else 0

    target_time = current["time"] + timedelta(minutes=INTERVAL)
    now = datetime.now(timezone.utc)

    # Do not send an entry after the target candle has started.
    if now > target_time + timedelta(seconds=30):
        return

    candle_id = target_time.isoformat()

    if state.get("last_signal_candle") == candle_id:
        return

    state["last_signal_candle"] = candle_id

    state["pending"] = {
        "signal": signal,
        "target_time": candle_id
    }

    send_message(
        "🤖 QUANT IQ AI\n"
        "━━━━━━━━━━━━━━\n"
        f"Signal: {signal}\n"
        f"Pair: {PAIR}\n"
        "Timeframe: M5\n"
        "Expiry: 5 minutes\n"
        f"Direction score: {score}/100\n"
        f"BUY score: {buy}\n"
        f"SELL score: {sell}\n"
        f"Pattern: {pattern}\n"
        f"RSI: {rsi_value:.2f}\n"
        f"Reference price: {current['close']:.5f}\n"
        f"Target candle: {target_time.strftime('%H:%M:%S')} UTC\n"
        "Experimental signal — DEMO ONLY"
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
