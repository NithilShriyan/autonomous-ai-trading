"""Telegram alerts for warnings and worse: fills, exits, halts, worker stopping."""
import atexit, logging, threading
import httpx

def start_alerts(settings) -> None:
    token, chat = settings.telegram_bot_token, settings.telegram_chat_id
    if not token or not token.get_secret_value() or not chat:
        return

    def send(text: str) -> None:
        try:
            httpx.post(f"https://api.telegram.org/bot{token.get_secret_value()}/sendMessage",
                       json={"chat_id": chat, "text": text[:1000]}, timeout=5)
        except httpx.HTTPError:
            pass  # an alert must never affect trading

    class Handler(logging.Handler):
        def emit(self, record):
            threading.Thread(target=send, args=(record.getMessage(),), daemon=True).start()

    logging.getLogger().addHandler(Handler(logging.WARNING))
    atexit.register(send, "Trading worker stopped")
