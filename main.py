
import os
import requests
from datetime import datetime, timezone, timedelta

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
API_KEY = os.environ["TWELVE_DATA_API_KEY"]

PAIR = "EUR/USD"
TIMEFRAME_MINUTES = 5


def send_message(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    response = requests.post(
        url,
        data={"chat_id": CHAT_ID, "text": message},
        timeout=20
    )
    response.raise_for_status()


def parse_time(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def get_candles():
    url = "https://api.twelvedata.com/time_series"

    params = {
        "symbol": PAIR,
        "interval": "5min",
        "outputsize": 100,
        "timezone": "UTC",
        "apikey": API_KEY
    }

    response = requests.get(url, params=params, timeout=20)
    response.raise_for_status()
    data = response.json()

    if "values" not in data:
        raise RuntimeError(data.get("message", "No market data received"))

    values = sorted(
        data["values"],
        key=lambda candle: candle["datetime"]
    )

    now = datetime.now(timezone.utc)
    closed = []

    for candle in values:
        start = parse_time(candle["datetime"])
        close_time = start + timedelta(minutes=TIMEFRAME_MINUTES)

        # Ignore candles that have not fully closed.
        if close_time + timedelta(seconds=5) <= now:
            closed.append({
                "time": start,
                "open": float(candle["open"]),
                "high": float(candle["high"]),
                "low": float(candle["low"]),
                "close": float(candle["close"])
            })

    return closed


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

    if average_loss == 0:
        return 100.0

    relative_strength = average_gain / average_loss
    return 100 - (100 / (1 + relative_strength))


def candle_pattern(previous, current):
    body = abs(current["close"] - current["open"])
    candle_range = current["high"] - current["low"]

    if candle_range <= 0:
        return "NONE", 0

    upper_wick = current["high"] - max(
        current["open"], current["close"]
    )

    lower_wick = min(
        current["open"], current["close"]
    ) - current["low"]

    # Doji: small body compared with the full candle.
    if body / candle_range <= 0.10:
        return "DOJI", 0

    previous_bearish = previous["close"] < previous["open"]
    previous_bullish = previous["close"] > previous["open"]
    current_bullish = current["close"] > current["open"]
    current_bearish = current["close"] < current["open"]

    # Bullish engulfing.
    if (
        previous_bearish
        and current_bullish
        and current["open"] <= previous["close"]
        and current["close"] >= previous["open"]
    ):
        return "BULLISH ENGULFING", 2

    # Bearish engulfing.
    if (
        previous_bullish
        and current_bearish
        and current["open"] >= previous["close"]
        and current["close"] <= previous["open"]
    ):
        return "BEARISH ENGULFING", -2

    # Bullish pin bar.
    if lower_wick >= body * 2 and upper_wick <= body:
        if current_bullish:
            return "BULLISH PIN BAR", 1

    # Bearish pin bar.
    if upper_wick >= body * 2 and lower_wick <= body:
        if current_bearish:
            return "BEARISH PIN BAR", -1

    return "NONE", 0


def analyze():
    candles = get_candles()

    if len(candles) < 40:
        return "QUANT IQ AI\nSignal: NO TRADE\nReason: Not enough candle data."

    closes = [candle["close"] for candle in candles]

    fast_ema = ema(closes, 9)
    slow_ema = ema(closes, 21)
    current_rsi = calculate_rsi(closes)

    previous = candles[-2]
    current = candles[-1]

    pattern, pattern_score = candle_pattern(previous, current)

    buy_score = 0
    sell_score = 0

    # Trend direction.
    if fast_ema[-1] > slow_ema[-1]:
        buy_score += 1
    elif fast_ema[-1] < slow_ema[-1]:
        sell_score += 1

    # Candle pattern.
    if pattern_score > 0:
        buy_score += pattern_score
    elif pattern_score < 0:
        sell_score += abs(pattern_score)

    # Recent price momentum.
    if closes[-1] > closes[-4]:
        buy_score += 1
    elif closes[-1] < closes[-4]:
        sell_score += 1

    # RSI confirmation.
    if 50 < current_rsi < 68:
        buy_score += 1
    elif 32 < current_rsi < 50:
        sell_score += 1

    signal = "NO TRADE"

    if buy_score >= 3 and buy_score >= sell_score + 2:
        signal = "BUY"

    elif sell_score >= 3 and sell_score >= buy_score + 2:
        signal = "SELL"

    next_candle = current["time"] + timedelta(minutes=5)
    now = datetime.now(timezone.utc)

    # Never send a late entry as if it were a fresh signal.
    if now > next_candle + timedelta(seconds=30):
        signal = "NO TRADE — SIGNAL TOO LATE"

    return (
        "🤖 QUANT IQ AI\n"
        "━━━━━━━━━━━━━━\n"
        f"Pair: {PAIR}\n"
        "Timeframe: M5\n"
        f"Signal: {signal}\n"
        f"Next candle: {next_candle.strftime('%H:%M:%S')} UTC\n"
        f"Reference price: {current['close']:.5f}\n"
        f"Pattern: {pattern}\n"
        f"RSI 14: {current_rsi:.2f}\n"
        f"BUY score: {buy_score}\n"
        f"SELL score: {sell_score}\n"
        "Strategy: EMA + RSI + Candle Patterns\n"
        "━━━━━━━━━━━━━━\n"
        "Experimental signal — DEMO ONLY"
    )


if __name__ == "__main__":
    try:
        send_message(analyze())
    except Exception as error:
        print("ERROR:", str(error))
        raise
