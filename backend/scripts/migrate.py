"""Применяет пронумерованные миграции MongoDB по порядку.

Запоминает применённые миграции в коллекции schema_migrations.
Повторный запуск безопасен.

Пример:
    .\\.venv\\Scripts\\python.exe scripts/migrate.py
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import db  # noqa: E402
from migrations.runner import run_migrations  # noqa: E402


async def main() -> None:
    applied = await run_migrations(db)
    if applied:
        print("Applied migrations:")
        for name in applied:
            print(f" - {name}")
    else:
        print("No new migrations. Schema is up to date.")
    print(f"Database: {os.environ.get('MONGODB_DB', 'booking')}")


if __name__ == "__main__":
    asyncio.run(main())
