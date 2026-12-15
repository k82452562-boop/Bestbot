import os
from threading import Thread

from nexo_bot import bot
from web_dashboard import run_web_server, set_bot_instance
from database import init_db

TOKEN = os.getenv("DISCORD_TOKEN", "")


def main() -> None:
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN غير مضبوط في متغيرات البيئة.")

    # Ensure all tables exist before either the dashboard or bot accesses them.
    init_db()
    set_bot_instance(bot)

    web_thread = Thread(target=run_web_server, daemon=True)
    web_thread.start()

    bot.run(TOKEN)


if __name__ == "__main__":
    main()
