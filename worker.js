
export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return new Response("QUANT IQ AI Worker is online!");
    }

    if (url.pathname === "/telegram" && request.method === "POST") {
      const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
console.log("WEBHOOK_SECRET configured:", Boolean(env.WEBHOOK_SECRET));
console.log("Telegram header received:", Boolean(secret));
console.log("Secret matches:", secret === env.WEBHOOK_SECRET);
      if (!secret || secret !== env.WEBHOOK_SECRET) {
        return new Response("Unauthorized", { status: 401 });
      }

      const update = await request.json();
      const message = update.message;
      if (message?.text === "/start") {
        await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            chat_id: message.chat.id,
            text: "QUANT IQ AI is connected! 🚀"
          })
        });
      }

      return new Response("OK");
    }

    return new Response("QUANT IQ AI");
  }
};
