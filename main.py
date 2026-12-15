import requests
import os

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

def send_message(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    response = requests.post(
        url,
        data={"chat_id": CHAT_ID, "text": message},
        timeout=20
    )
    response.raise_for_status()

if __name__ == "__main__":
    send_message(
        "🚀 QUANT IQ AI\n"
        "Telegram connection successful!\n"
        "System status: ONLINE"
    )
