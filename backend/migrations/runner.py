"""Простой runner миграций MongoDB.

Применяет пронумерованные миграции по порядку и записывает применённые
в коллекцию schema_migrations. Повторный запуск безопасен.
"""

from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules

MIGRATIONS_COLLECTION = "schema_migrations"


def _discover_migrations() -> list:
    package = __package__ or "migrations"
    migrations_dir = Path(__file__).resolve().parent
    migrations = []
    for mod in iter_modules([str(migrations_dir)]):
        name = mod.name
        if not name.startswith("m"):
            continue
        # ожидаем формат m001_...
        prefix = name.split("_", 1)[0][1:]
        if not prefix.isdigit():
            continue
        migrations.append((prefix, name))
    migrations.sort(key=lambda item: (int(item[0]), item[1]))
    return [import_module(f"{package}.{name}") for _, name in migrations]


async def run_migrations(db) -> list[str]:
    """Применяет неприменённые миграции по порядку. Возвращает список применённых."""
    migrations = _discover_migrations()
    applied_col = db[MIGRATIONS_COLLECTION]
    await applied_col.create_index("name", unique=True)

    applied = []
    for migration in migrations:
        name = getattr(migration, "NAME", migration.__name__.rsplit(".", 1)[-1])
        existing = await applied_col.find_one({"name": name})
        if existing:
            continue
        await migration.upgrade(db)
        await applied_col.insert_one({
            "name": name,
            "applied_at": datetime.now(timezone.utc),
        })
        applied.append(name)
    return applied
