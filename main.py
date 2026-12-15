import os
from dotenv import load_dotenv
load_dotenv()

from nexo_bot import main as run_bot

if __name__ == "__main__":
    if not os.getenv("DISCORD_TOKEN", "").strip():
        raise RuntimeError("DISCORD_TOKEN is missing.")
    secret = os.getenv("FLASK_SECRET_KEY") or os.getenv("SESSION_SECRET") or ""
    if len(secret) < 32:
        raise RuntimeError("Set FLASK_SECRET_KEY to a random value of at least 32 characters.")
    if not os.getenv("DISCORD_CLIENT_SECRET", "").strip():
        raise RuntimeError("DISCORD_CLIENT_SECRET is missing.")
    run_bot()
