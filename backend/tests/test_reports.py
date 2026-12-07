from tests.test_bookings import bearer, create_booking, create_resource, register_and_login


async def test_report_includes_resource_without_bookings_with_zeros(client):
    employee_token = await register_and_login(client, 'employee@example.com', role='employee')
    client_token = await register_and_login(client, 'client@example.com')

    resource_with_booking = await create_resource(client, employee_token, name='Зал A')
    resource_without_booking = await create_resource(client, employee_token, name='Зал B')

    await create_booking(client, client_token['access'], resource_with_booking)

    resp = await client.post('/api/reports', json={
        'start_at': '2026-11-01T00:00:00Z',
        'end_at': '2026-12-31T00:00:00Z',
    }, headers=bearer(employee_token['access']))
    assert resp.status_code == 200
    rows = {row['resource_id']: row for row in resp.json()['rows']}

    assert resource_without_booking in rows
    empty = rows[resource_without_booking]
    assert empty['resource_name'] == 'Зал B'
    assert empty['total_bookings'] == 0
    assert empty['confirmed_bookings'] == 0
    assert empty['completed_bookings'] == 0
    assert empty['cancelled_bookings'] == 0
    assert empty['total_minutes'] == 0

    csv_resp = await client.post('/api/reports/csv', json={
        'start_at': '2026-11-01T00:00:00Z',
        'end_at': '2026-12-31T00:00:00Z',
    }, headers=bearer(employee_token['access']))
    assert csv_resp.status_code == 200
    lines = [line for line in csv_resp.text.splitlines() if line.strip()]
    header = lines[0].split(',')
    assert 'resource_name' in header
    empty_line = next(line for line in lines[1:] if line.startswith(resource_without_booking + ','))
    # resource_id,resource_name,total,confirmed,completed,cancelled,total_minutes
    assert empty_line.split(',') == [resource_without_booking, 'Зал B', '0', '0', '0', '0', '0']
