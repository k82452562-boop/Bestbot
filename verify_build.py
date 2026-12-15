from pathlib import Path
import ast
import py_compile

ROOT = Path(__file__).parent
FILES = ["main.py", "nexo_bot.py", "command_modules.py", "database.py", "commands_catalog.py", "promotion_service.py"]
for name in FILES:
    source = ROOT / name
    ast.parse(source.read_text(encoding="utf-8"))
    py_compile.compile(str(source), doraise=True)
print(f"Syntax verification passed for {len(FILES)} Python files.")
