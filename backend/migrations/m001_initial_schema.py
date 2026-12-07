"""Начальная схема: коллекции и индексы.

Аналог SQL-миграции для MongoDB: создаёт коллекции и индексы из SPEC.
"""

NAME = "001_initial_schema"

COLLECTIONS = [
    "users",
    "resources",
    "bookings",
    "booking_participants",
    "status_logs",
    "refresh_tokens",
    "bookings_locks",
]


async def upgrade(db) -> None:
    existing = set(await db.list_collection_names())
    for name in COLLECTIONS:
        if name not in existing:
            await db.create_collection(name)

    await db.users.create_index("email", unique=True)
    await db.bookings.create_index([("resource_id", 1), ("start_at", 1)])
    await db.bookings.create_index([("user_id", 1), ("start_at", 1)])
    await db.status_logs.create_index([("booking_id", 1), ("changed_at", 1)])
    await db.refresh_tokens.create_index("expires_at")
    await db.booking_participants.create_index([("booking_id", 1)])
