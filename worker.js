
const PAIR = "EUR/USD";
const INTERVAL = "5min";

async function telegram(env, method, body) {
  const response = await fetch(
    `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }
  );

  return response.json();
}

async function sendMessage(env, chatId, text, keyboard = true) {
  const body = { chat_id: chatId, text };

  if (keyboard) {
    body.reply_markup = {
      inline_keyboard: [
        [{ text: "📊 GET SIGNAL", callback_data: "SIGNAL" }],
        [
          { text: "📈 STATUS", callback_data: "STATUS" }
        ]
      ]
    };
  }

  return telegram(env, "sendMessage", body);
}

async function getCandles(env) {
  const params = new URLSearchParams({
    symbol: PAIR,
    interval: INTERVAL,
    outputsize: "100",
    timezone: "UTC",
    apikey: env.TWELVE_DATA_API_KEY
  });

  const response = await fetch(
    `https://api.twelvedata.com/time_series?${params}`
  );

  const data = await response.json();

  if (!response.ok || !data.values) {
    throw new Error(data.message || "Market data unavailable");
  }

  const candles = data.values
    .map(c => ({
      time: Date.parse(c.datetime.replace(" ", "T") + "Z"),
      open: Number(c.open),
      high: Number(c.high),
      low: Number(c.low),
      close: Number(c.close)
    }))
    .filter(c => Number.isFinite(c.close) && Number.isFinite(c.time))
    .sort((a, b) => a.time - b.time);

  // Ignore the candle that is still forming.
  const currentCandleStart =
    Math.floor(Date.now() / 300000) * 300000;

  return candles.filter(c => c.time < currentCandleStart);
}

function ema(values, period) {
  const multiplier = 2 / (period + 1);
  let result = values[0];

  for (let i = 1; i < values.length; i++) {
    result = values[i] * multiplier +
      result * (1 - multiplier);
  }

  return result;
}

function calculateRSI(values, period = 14) {
  let gains = 0;
  let losses = 0;

  for (let i = values.length - period; i < values.length; i++) {
    const change = values[i] - values[i - 1];

    if (change > 0) gains += change;
    if (change < 0) losses += Math.abs(change);
  }

  const averageGain = gains / period;
  const averageLoss = losses / period;

  if (averageLoss === 0) return 100;

  return 100 - 100 / (1 + averageGain / averageLoss);
}

function analyze(candles) {
  if (candles.length < 30) {
    throw new Error("Not enough closed candles");
  }

  const closes = candles.map(c => c.close);
  const last = candles[candles.length - 1];

  const ema9 = ema(closes.slice(-40), 9);
  const ema21 = ema(closes.slice(-60), 21);
  const previousEma9 = ema(closes.slice(-41, -1), 9);
  const rsi = calculateRSI(closes);

  let callScore = 0;
  let putScore = 0;

  if (ema9 > ema21) callScore += 2;
  if (ema9 < ema21) putScore += 2;

  if (last.close > ema9) callScore++;
  if (last.close < ema9) putScore++;

  if (ema9 > previousEma9) callScore++;
  if (ema9 < previousEma9) putScore++;

  if (rsi >= 52 && rsi <= 68) callScore++;
  if (rsi >= 32 && rsi <= 48) putScore++;

  if (last.close > last.open) callScore++;
  if (last.close < last.open) putScore++;

  let signal = "WAIT";

  if (callScore >= 5 && callScore - putScore >= 2) {
    signal = "CALL 🟢";
  } else if (putScore >= 5 && putScore - callScore >= 2) {
    signal = "PUT 🔴";
  }

  return {
    signal,
    callScore,
    putScore,
    rsi: rsi.toFixed(1),
    price: last.close.toFixed(5),
    candleTime: new Date(last.time).toISOString()
  };
}

async function getSignal(env, chatId) {
  await sendMessage(env, chatId, "⏳ Analyzing EUR/USD M5 market...");

  try {
    if (!env.TWELVE_DATA_API_KEY) {
      throw new Error("Twelve Data API key is missing");
    }

    const candles = await getCandles(env);
    const result = analyze(candles);

    const message =
      `QUANT IQ AI 🚀\n\n` +
      `Pair: ${PAIR}\n` +
      `Timeframe: M5\n` +
      `Expiry: 5 minutes\n\n` +
      `Signal: ${result.signal}\n` +
      `CALL score: ${result.callScore}/6\n` +
      `PUT score: ${result.putScore}/6\n` +
      `RSI: ${result.rsi}\n` +
      `Last closed price: ${result.price}\n\n` +
      `Last candle: ${result.candleTime}\n\n` +
      `Note: Scores are technical setup scores, not win probabilities. Test on Demo first.`;

    await sendMessage(env, chatId, message);
  } catch (error) {
    await sendMessage(
      env,
      chatId,
      `⚠️ Analysis error:\n${error.message}\n\nCheck API configuration and data limits.`,
      false
    );
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return new Response("QUANT IQ AI Worker is online!");
    }

    if (url.pathname === "/telegram" && request.method === "POST") {
      const secret = request.headers.get(
        "X-Telegram-Bot-Api-Secret-Token"
      );

      if (!secret || secret !== env.WEBHOOK_SECRET) {
        return new Response("Unauthorized", { status: 401 });
      }

      try {
        const update = await request.json();

        if (update.message) {
          const chatId = update.message.chat.id;
          const text = (update.message.text || "").trim();

          if (text === "/start") {
            await sendMessage(
              env,
              chatId,
              "Welcome to QUANT IQ AI 🚀\n\nEUR/USD | M5 | 5-minute expiry\n\nTap GET SIGNAL to analyze the market."
            );
          } else if (text === "/signal" || text === "GET SIGNAL") {
            await getSignal(env, chatId);
          } else if (text === "/status") {
            await sendMessage(
              env,
              chatId,
              "🟢 QUANT IQ AI is online.\nPair: EUR/USD\nTimeframe: M5\nExpiry: 5 minutes"
            );
          }
        }

        if (update.callback_query) {
          const query = update.callback_query;
          const chatId = query.message.chat.id;

          await telegram(env, "answerCallbackQuery", {
            callback_query_id: query.id
          });

          if (query.data === "SIGNAL") {
            await getSignal(env, chatId);
          } else if (query.data === "STATUS") {
            await sendMessage(
              env,
              chatId,
              "🟢 QUANT IQ AI is online.\nEUR/USD | M5 | 5 minutes"
            );
          }
        }

        return new Response("OK");
      } catch (error) {
        console.log("Telegram processing error:", error.message);
        return new Response("OK");
      }
    }

    return new Response("QUANT IQ AI");
  }
};
