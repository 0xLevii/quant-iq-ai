
import os
import json
import requests
from datetime import datetime, timezone, timedelta

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API_KEY = os.environ["TWELVE_DATA_API_KEY"]

PAIR = "EUR/USD"
INTERVAL = 5
STATE_FILE = "state.json"


def send_message(message):
    response = requests.post(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": message},
        timeout=20
    )
    response.raise_for_status()


def load_state():
    default = {
        "pending": None,
        "history": [],
        "last_signal_candle": None,
        "last_checked_candle": None
    }

    if not os.path.exists(STATE_FILE):
        return default

    with open(STATE_FILE) as f:
        state = json.load(f)

    for key, value in default.items():
        state.setdefault(key, value)

    return state


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def parse_time(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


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
    changes = [values[i] - values[i-1] for i in range(1, len(values))]
    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_gain == 0 and avg_loss == 0:
        return 50

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def candle_pattern(previous, current):
    body = abs(current["close"] - current["open"])
    spread = current["high"] - current["low"]

    if spread <= 0:
        return "NONE", 0

    upper = current["high"] - max(current["open"], current["close"])
    lower = min(current["open"], current["close"]) - current["low"]

    if body / spread <= 0.10:
        return "DOJI", 0

    previous_bear = previous["close"] < previous["open"]
    previous_bull = previous["close"] > previous["open"]
    bull = current["close"] > current["open"]
    bear = current["close"] < current["open"]

    if previous_bear and bull and current["open"] <= previous["close"] and current["close"] >= previous["open"]:
        return "BULLISH ENGULFING", 2

    if previous_bull and bear and current["open"] >= previous["close"] and current["close"] <= previous["open"]:
        return "BEARISH ENGULFING", -2

    if lower >= body * 2 and upper <= body and bull:
        return "BULLISH PIN BAR", 1

    if upper >= body * 2 and lower <= body and bear:
        return "BEARISH PIN BAR", -1

    return "NONE", 0


def evaluate_pending(state, candles):
    pending = state.get("pending")

    if not pending:
        return False

    target_time = parse_time(pending["target_time"])
    target = next((c for c in candles if c["time"] == target_time), None)

    if target is None:
        return False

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

    total = wins + losses
    rate = wins / total * 100 if total else 0

    send_message(
        "📊 QUANT IQ AI — RESULT\n"
        f"Signal: {direction}\n"
        f"Result: {result}\n"
        f"Entry: {entry:.5f}\n"
        f"Exit: {exit_price:.5f}\n"
        f"Wins: {wins} | Losses: {losses} | Draws: {draws}\n"
        f"Win rate: {rate:.1f}%\n"
        "Historical candle test — DEMO ONLY"
    )

    return True


def create_signal(state, candles):
    if state.get("pending"):
        return "PENDING"

    if len(candles) < 40:
        return "NOT ENOUGH CANDLES"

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
        buy += 2
    elif fast[-1] < slow[-1]:
        sell += 2

    if pattern_score > 0:
        buy += pattern_score
    elif pattern_score < 0:
        sell += abs(pattern_score)

    if closes[-1] > closes[-4]:
        buy += 2
    elif closes[-1] < closes[-4]:
        sell += 2

    if 50 < rsi < 68:
        buy += 1
    elif 32 < rsi < 50:
        sell += 1

    if buy == sell:
        return "NO CLEAR SIGNAL"

    signal = "BUY" if buy > sell else "SELL"

    target_time = current["time"] + timedelta(minutes=5)
    now = datetime.now(timezone.utc)

    # Never send an expired signal.
    if now >= target_time:
        return "SIGNAL WINDOW MISSED"

    candle_id = target_time.isoformat()

    if state.get("last_signal_candle") == candle_id:
        return "DUPLICATE PREVENTED"

    total = buy + sell
    score = round(max(buy, sell) / total * 100) if total else 0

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
        f"RSI: {rsi:.2f}\n"
        f"Reference price: {current['close']:.5f}\n"
        f"Target candle: {target_time.strftime('%H:%M:%S')} UTC\n"
        "Experimental signal — DEMO ONLY"
    )

    return "SIGNAL SENT"


def main():
    state = load_state()
    candles = get_candles()

    if len(candles) < 40:
        send_message("⚠️ QUANT IQ AI: Not enough market candles.")
        return

    evaluated = evaluate_pending(state, candles)
    status = create_signal(state, candles)

    state["last_checked_candle"] = candles[-1]["time"].isoformat()
    save_state(state)

    print("Candles:", len(candles))
    print("Last candle:", candles[-1]["time"].isoformat())
    print("Result evaluated:", evaluated)
    print("Engine status:", status)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("ERROR:", str(error))
        raise
