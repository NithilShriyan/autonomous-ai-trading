"""One-time setup: writes .env, migrates the database, schedules the worker (Windows)."""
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

print("\nLive mode places REAL orders. Type YES only if you have confirmed the order-tag and")
print("stop-loss order formats with Angel One.")
live = input("Enable live trading? ") == "YES"
values.update(BROKER="angelone", TRADING_MODE="LIVE" if live else "PAPER")
for key in ("LIVE_TRADING_ENABLED", "ANGELONE_LIVE_ENABLED",
            "ANGELONE_ORDER_TAG_SCHEMA_CONFIRMED", "ANGELONE_STOP_ORDER_SCHEMA_CONFIRMED"):
    values[key] = "true" if live else "false"
env.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")

if subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"]).returncode:
    sys.exit("Database upgrade failed. Back up and rename trading.db, then run setup again.")
state = Path(values.get("ANGELONE_STATE_DIR") or "live_data")
state.mkdir(exist_ok=True)
(state / "STOP").touch()  # nothing is bought until you press Allow entries

bat = root / "start_worker.bat"
bat.write_text(f'@echo off\ncd /d "%~dp0"\n"{sys.executable}" -m backend.live_trading\n')
if os.name == "nt":
    subprocess.run(["schtasks", "/Create", "/F", "/TN", "TradingWorker", "/TR", f'"{bat}"',
                    "/SC", "WEEKLY", "/D", "MON,TUE,WED,THU,FRI", "/ST", "09:10"], check=True)
print("Done. Your APP_ADMIN_TOKEN is in .env")
