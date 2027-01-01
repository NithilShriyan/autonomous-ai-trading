"""One-time setup: writes a disabled Angel One configuration and migrates the database."""
import getpass, os, secrets, socket, subprocess, sys, uuid
from pathlib import Path
import httpx

root = Path(__file__).resolve().parent
os.chdir(root)
env = Path(".env")
lines = (env if env.exists() else Path(".env.example")).read_text(encoding="utf-8").splitlines()
values = dict(l.split("=", 1) for l in lines if "=" in l and not l.startswith("#"))

def ask(key, label, secret=False):
    reply = (getpass.getpass if secret else input)(f"{label} (Enter keeps current): ").strip()
    if reply:
        values[key] = reply

ask("ANGELONE_API_KEY", "API key", True)
ask("ANGELONE_CLIENT_CODE", "Client code")
ask("ANGELONE_PIN", "PIN", True)
ask("ANGELONE_TOTP_SECRET", "TOTP secret", True)
ask("ANGELONE_ESTIMATED_ROUND_TRIP_COST", "Estimated charges per round trip in rupees")
ask("TELEGRAM_BOT_TOKEN", "Telegram bot token for alerts, optional", True)
ask("TELEGRAM_CHAT_ID", "Telegram chat ID, optional")
if not values.get("APP_ADMIN_TOKEN"):
    values["APP_ADMIN_TOKEN"] = secrets.token_urlsafe(32)
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.connect(("8.8.8.8", 80))
values["ANGELONE_CLIENT_LOCAL_IP"] = s.getsockname()[0]
values["ANGELONE_CLIENT_PUBLIC_IP"] = httpx.get("https://api.ipify.org", timeout=10).text.strip()
values["ANGELONE_MAC_ADDRESS"] = ":".join(f"{uuid.getnode():012x}"[i:i+2] for i in range(0, 12, 2))
print("Register this static IP in SmartAPI:", values["ANGELONE_CLIENT_PUBLIC_IP"])

values.update(BROKER="angelone", TRADING_MODE="DISABLED")
for key in ("LIVE_TRADING_ENABLED", "ANGELONE_LIVE_ENABLED",
            "ANGELONE_ORDER_TAG_SCHEMA_CONFIRMED", "ANGELONE_STOP_ORDER_SCHEMA_CONFIRMED"):
    values[key] = "false"
env.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")

if subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"]).returncode:
    sys.exit("Database upgrade failed. Keep the existing database unchanged and review the error.")
state = Path(values.get("ANGELONE_STATE_DIR") or "live_data")
state.mkdir(exist_ok=True)
(state / "STOP").touch()
print("Done. Live trading remains disabled. No worker was scheduled or started.")
print("Your APP_ADMIN_TOKEN is in .env")
