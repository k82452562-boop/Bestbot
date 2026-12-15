import os
from dotenv import load_dotenv
load_dotenv()

from nexo_bot import main as run_bot

if __name__ == "__main__":
    if not os.getenv("DISCORD_TOKEN", "").strip():
        raise RuntimeError("DISCORD_TOKEN is missing. Add it to Railway Variables.")
    run_bot()
