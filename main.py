import os
from threading import Thread

from nexo_bot import bot
from web_dashboard import run_web_server, set_bot_instance

TOKEN = os.getenv("DISCORD_TOKEN", "")

if __name__ == "__main__":
    set_bot_instance(bot)
    web_thread = Thread(target=run_web_server, daemon=True)
    web_thread.start()

    if TOKEN:
        bot.run(TOKEN)
    else:
        print("يرجى ضبط متغيرات البيئة: DISCORD_TOKEN و DISCORD_CLIENT_ID و DISCORD_CLIENT_SECRET و DISCORD_REDIRECT_URI")
