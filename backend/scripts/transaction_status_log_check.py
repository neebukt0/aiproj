"""Проверка ТЗ: смена статуса и запись в status_logs в одной транзакции.

Запуск на реальной MongoDB replica set:
  $env:MONGODB_URL='mongodb://127.0.0.1:27018/?replicaSet=rs0&directConnection=true'
  $env:MONGODB_DB='booking_tx_check'
  .\\.venv\\Scripts\\python.exe scripts/transaction_status_log_check.py

Ожидание: при ошибке записи журнала статус брони НЕ меняется.
"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from motor.motor_asyncio import AsyncIOMotorClient
from httpx import ASGITransport, AsyncClient

import app.database as database


async def main() -> int:
    mongo_url = os.environ.get('MONGODB_URL', 'mongodb://127.0.0.1:27018/?replicaSet=rs0&directConnection=true')
    db_name = os.environ.get('MONGODB_DB', 'booking_tx_check')
    client = AsyncIOMotorClient(mongo_url)
    db = client[db_name]
    # clean
    for name in await db.list_collection_names():
        await db.drop_collection(name)

    database.db = db
    # rebind module globals
    from app import auth, bookings, logs, reports, resources, users
    from app.main import app
    auth.users_col = db.users
    auth.refresh_col = db.refresh_tokens
    bookings.bookings_col = db.bookings
    bookings.resources_col = db.resources
    bookings.status_logs_col = db.status_logs
    bookings.locks_col = db.bookings_locks
    bookings.participants_col = db.booking_participants
    bookings.users_col = db.users
    reports.db = db
    resources.resources_col = db.resources
    resources.bookings_col = db.bookings
    users.users_col = db.users
    logs.status_logs_col = db.status_logs

    import scripts.seed as seed
    seed.db = db
    seed.ensure_indexes = database.ensure_indexes
    await seed.main()

    # pick a created booking owned by client
    booking = await db.bookings.find_one({'status': 'created'})
    assert booking, 'no created booking'
    booking_id = str(booking['_id'])
    before_status = booking['status']

    # login as employee
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as ac:
        login = await ac.post('/api/auth/login', json={'email': 'employee@example.com', 'password': 'EmpPass123!'})
        login.raise_for_status()
        token = login.json()['access']
        headers = {'Authorization': f'Bearer {token}'}

        # force journal write failure
        original_insert_one = bookings.status_logs_col.insert_one

        async def boom(*args, **kwargs):
            raise RuntimeError('simulated journal failure')

        bookings.status_logs_col.insert_one = boom
        try:
            resp = await ac.post(f'/api/bookings/{booking_id}/status', json={'status': 'confirmed'}, headers=headers)
        finally:
            bookings.status_logs_col.insert_one = original_insert_one

    after = await db.bookings.find_one({'_id': booking_id})
    logs_count = await db.status_logs.count_documents({'booking_id': booking_id, 'to_status': 'confirmed'})

    print('response_status=', resp.status_code)
    print('before_status=', before_status)
    print('after_status=', after.get('status'))
    print('confirmed_log_count=', logs_count)

    ok = (
        resp.status_code == 500
        and after.get('status') == before_status
        and logs_count == 0
    )
    print('RESULT:', 'OK' if ok else 'FAILED')
    client.close()
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
