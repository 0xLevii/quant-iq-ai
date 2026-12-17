
const PAIR = "EUR/USD";
const INTERVAL = "5min";
const EXPIRY_MS = 5 * 60 * 1000;
const INDEX_KEY = "signals:index";

async function telegram(env, method, body) {
  const r = await fetch(
    `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }
  );
  return r.json();
}

async function sendMessage(env, chatId, text) {
  return telegram(env, "sendMessage", {
    chat_id: chatId,
    text,
    reply_markup: {
      inline_keyboard: [
        [{ text: "📊 GET SIGNAL", callback_data: "SIGNAL" }],
        [{ text: "📈 STATS", callback_data: "STATS" },
         { text: "ℹ️ STATUS", callback_data: "STATUS" }]
      ]
    }
  });
}

async function getCandles(env) {
  const p = new URLSearchParams({
    symbol: PAIR,
    interval: INTERVAL,
    outputsize: "100",
    timezone: "UTC",
    apikey: env.TWELVE_DATA_API_KEY
  });

  const r = await fetch(
    `https://api.twelvedata.com/time_series?${p}`
  );
  const data = await r.json();

  if (!data.values) {
    throw new Error(data.message || "Market data unavailable");
  }

  const candles = data.values.map(c => ({
    time: Date.parse(c.datetime.replace(" ", "T") + "Z"),
    open: Number(c.open),
    high: Number(c.high),
    low: Number(c.low),
    close: Number(c.close)
  })).filter(c => Number.isFinite(c.close))
    .sort((a, b) => a.time - b.time);

  const currentStart = Math.floor(Date.now() / 300000) * 300000;
  return candles.filter(c => c.time < currentStart);
}

async function getPrice(env) {
  const p = new URLSearchParams({
    symbol: PAIR,
    apikey: env.TWELVE_DATA_API_KEY
  });

  const r = await fetch(`https://api.twelvedata.com/price?${p}`);
  const data = await r.json();
  const price = Number(data.price);

  if (!Number.isFinite(price)) {
    throw new Error(data.message || "Live price unavailable");
  }
  return price;
}

function ema(values, period) {
  const k = 2 / (period + 1);
  let result = values[0];

  for (let i = 1; i < values.length; i++) {
    result = values[i] * k + result * (1 - k);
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

  if (losses === 0) return 100;
  return 100 - 100 / (1 + gains / losses);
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
    signal = "CALL";
  } else if (putScore >= 5 && putScore - callScore >= 2) {
    signal = "PUT";
  }

  return {
    signal,
    callScore,
    putScore,
    rsi: rsi.toFixed(1),
    candlePrice: last.close.toFixed(5),
    candleTime: new Date(last.time).toISOString()
  };
}

async function getIndex(env) {
  return await env.SIGNALS_KV.get(INDEX_KEY, "json") || [];
}

async function saveIndex(env, index) {
  await env.SIGNALS_KV.put(
    INDEX_KEY,
    JSON.stringify(index.slice(-500))
  );
}

async function getPending(env) {
  const index = await getIndex(env);
  const records = await Promise.all(
    index.map(id => env.SIGNALS_KV.get(`signal:${id}`, "json"))
  );
  return records.filter(s => s && s.status === "PENDING");
}

async function getStats(env) {
  const index = await getIndex(env);
  const records = await Promise.all(
    index.map(id => env.SIGNALS_KV.get(`signal:${id}`, "json"))
  );

  const finished = records.filter(
    s => s && ["WIN", "LOSS", "DRAW"].includes(s.status)
  );

  const wins = finished.filter(s => s.status === "WIN").length;
  const losses = finished.filter(s => s.status === "LOSS").length;
  const draws = finished.filter(s => s.status === "DRAW").length;
  const pending = records.filter(
    s => s && s.status === "PENDING"
  ).length;

  const total = wins + losses;
  const rate = total ? (wins / total * 100).toFixed(1) : "0.0";

  return { wins, losses, draws, pending, total, rate };
}

async function createSignal(env, chatId) {
  const pending = await getPending(env);

  if (pending.length > 0) {
    await sendMessage(
      env,
      chatId,
      "⏳ You already have a pending signal. Wait for its 5-minute evaluation."
    );
    return;
  }

  const candles = await getCandles(env);
  const result = analyze(candles);

  if (result.signal === "WAIT") {
    await sendMessage(
      env,
      chatId,
      `🟡 WAIT\n\nEUR/USD | M5\nCALL: ${result.callScore}/6\nPUT: ${result.putScore}/6\nRSI: ${result.rsi}\n\nNo clear setup.`
    );
    return;
  }

  const entryPrice = await getPrice(env);
  const now = Date.now();
  const id = crypto.randomUUID();

  const record = {
    id,
    chatId,
    pair: PAIR,
    direction: result.signal,
    entryPrice,
    createdAt: now,
    targetAt: now + EXPIRY_MS,
    status: "PENDING"
  };

  await env.SIGNALS_KV.put(
    `signal:${id}`,
    JSON.stringify(record)
  );

  const index = await getIndex(env);
  index.push(id);
  await saveIndex(env, index);

  await sendMessage(
    env,
    chatId,
    `QUANT IQ AI 🚀\n\n` +
    `Signal: ${result.signal === "CALL" ? "CALL 🟢" : "PUT 🔴"}\n` +
    `Pair: EUR/USD\nTimeframe: M5\nExpiry: 5 minutes\n\n` +
    `Entry price: ${entryPrice.toFixed(5)}\n` +
    `CALL score: ${result.callScore}/6\n` +
    `PUT score: ${result.putScore}/6\n` +
    `RSI: ${result.rsi}\n\n` +
    `Status: PENDING ⏳\n` +
    `Evaluation in 5 minutes.\n\n` +
    `Scores are not win probabilities. Demo testing only.`
  );
}

async function evaluatePending(env) {
  const pending = await getPending(env);
  const now = Date.now();

  for (const signal of pending) {
    if (now < signal.targetAt) continue;

    try {
      const exitPrice = await getPrice(env);

      let outcome = "DRAW";

      if (exitPrice > signal.entryPrice) {
        outcome = signal.direction === "CALL" ? "WIN" : "LOSS";
      } else if (exitPrice < signal.entryPrice) {
        outcome = signal.direction === "PUT" ? "WIN" : "LOSS";
      }

      signal.exitPrice = exitPrice;
      signal.evaluatedAt = now;
      signal.status = outcome;

      await env.SIGNALS_KV.put(
        `signal:${signal.id}`,
        JSON.stringify(signal)
      );

      await sendMessage(
        env,
        signal.chatId,
        `📊 SIGNAL RESULT\n\n` +
        `Direction: ${signal.direction}\n` +
        `Entry: ${signal.entryPrice.toFixed(5)}\n` +
        `Exit: ${exitPrice.toFixed(5)}\n\n` +
        `Result: ${outcome === "WIN" ? "🟢 WIN" :
          outcome === "LOSS" ? "🔴 LOSS" : "🟡 DRAW"}\n\n` +
        `Use /stats to see your results.`
      );
    } catch (error) {
      console.log("Evaluation error:", error.message);
    }
  }
}

async function showStats(env, chatId) {
  const s = await getStats(env);

  await sendMessage(
    env,
    chatId,
    `📈 QUANT IQ AI STATS\n\n` +
    `WIN: ${s.wins}\n` +
    `LOSS: ${s.losses}\n` +
    `DRAW: ${s.draws}\n` +
    `PENDING: ${s.pending}\n` +
    `Completed: ${s.total}\n` +
    `Win rate (excluding draws): ${s.rate}%\n\n` +
    `Early results are not a performance guarantee.`
  );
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
          const command = (update.message.text || "").trim();

          if (command === "/start") {
            await sendMessage(
              env,
              chatId,
              "Welcome to QUANT IQ AI 🚀\n\nEUR/USD | M5 | 5-minute expiry\n\nUse GET SIGNAL to analyze the market.\nUse /stats to see results."
            );
          } else if (command === "/signal" || command === "GET SIGNAL") {
            await createSignal(env, chatId);
          } else if (command === "/stats") {
            await showStats(env, chatId);
          } else if (command === "/status") {
            await sendMessage(
              env,
              chatId,
              "🟢 QUANT IQ AI ONLINE\nEUR/USD | M5 | 5 minutes"
            );
          }
        }

        if (update.callback_query) {
          const q = update.callback_query;
          const chatId = q.message.chat.id;

          await telegram(env, "answerCallbackQuery", {
            callback_query_id: q.id
          });

          if (q.data === "SIGNAL") {
            await createSignal(env, chatId);
          } else if (q.data === "STATS") {
            await showStats(env, chatId);
          } else if (q.data === "STATUS") {
            await sendMessage(
              env,
              chatId,
              "🟢 QUANT IQ AI ONLINE\nEUR/USD | M5 | 5 minutes"
            );
          }
        }

        return new Response("OK");
      } catch (error) {
        console.log("Telegram error:", error.message);
        return new Response("OK");
      }
    }

    return new Response("QUANT IQ AI");
  },

  async scheduled(controller, env, ctx) {
    ctx.waitUntil(evaluatePending(env));
  }
};
