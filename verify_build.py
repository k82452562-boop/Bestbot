from pathlib import Path
import py_compile

ROOT = Path(__file__).parent
FILES = ["main.py", "nexo_bot.py", "web_dashboard.py", "database.py", "commands_catalog.py"]
for name in FILES:
    py_compile.compile(str(ROOT / name), doraise=True)
print("Python syntax verification passed for all project modules.")
