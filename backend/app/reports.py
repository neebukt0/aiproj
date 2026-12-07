import csv
import io

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app import schemas
from app.auth import get_current_user
from app.database import db
from app.utils import as_utc

router = APIRouter(prefix='/api/reports', tags=['Reports'])


def _validate_period(payload: schemas.ReportRequest) -> tuple:
    start = as_utc(payload.start_at)
    end = as_utc(payload.end_at)
    if end <= start:
        raise HTTPException(status_code=400, detail='end_at must be after start_at')
    return start, end


def _report_project_stage():
    return {
        '$project': {
            '_id': 0,
            'resource_id': '$_id',
            'resource_name': '$name',
            'total_bookings': {'$size': '$bookings'},
            'confirmed_bookings': {
                '$size': {
                    '$filter': {
                        'input': '$bookings',
                        'as': 'b',
                        'cond': {'$eq': ['$$b.status', 'confirmed']},
                    }
                }
            },
            'completed_bookings': {
                '$size': {
                    '$filter': {
                        'input': '$bookings',
                        'as': 'b',
                        'cond': {'$eq': ['$$b.status', 'completed']},
                    }
                }
            },
            'cancelled_bookings': {
                '$size': {
                    '$filter': {
                        'input': '$bookings',
                        'as': 'b',
                        'cond': {'$eq': ['$$b.status', 'cancelled']},
                    }
                }
            },
            'total_minutes': {
                '$sum': {
                    '$map': {
                        'input': '$bookings',
                        'as': 'b',
                        'in': {
                            '$divide': [
                                {'$subtract': ['$$b.end_at', '$$b.start_at']},
                                60000,
                            ]
                        },
                    }
                }
            },
        }
    }


async def _build_report(payload: schemas.ReportRequest) -> schemas.ReportOut:
    start, end = _validate_period(payload)

    resource_match = {}
    if payload.resource_id:
        resource_match['_id'] = payload.resource_id

    # Основной путь по ТЗ: агрегация от resources, брони за период подтягиваются
    # через $lookup с условием периода внутри pipeline.
    pipeline = [
        {'$match': resource_match},
        {
            '$lookup': {
                'from': 'bookings',
                'let': {'rid': '$_id'},
                'pipeline': [
                    {
                        '$match': {
                            '$expr': {
                                '$and': [
                                    {'$eq': ['$resource_id', '$$rid']},
                                    {'$gte': ['$start_at', start]},
                                    {'$lt': ['$start_at', end]},
                                ]
                            }
                        }
                    }
                ],
                'as': 'bookings',
            }
        },
        _report_project_stage(),
        {'$sort': {'resource_name': 1}},
    ]

    rows = []
    try:
        cursor = db.resources.aggregate(pipeline)
        async for doc in cursor:
            rows.append(schemas.ReportRow(
                resource_id=doc['resource_id'],
                resource_name=doc['resource_name'],
                total_bookings=doc['total_bookings'],
                confirmed_bookings=doc['confirmed_bookings'],
                completed_bookings=doc['completed_bookings'],
                cancelled_bookings=doc['cancelled_bookings'],
                total_minutes=int(doc['total_minutes'] or 0),
            ))
    except NotImplementedError:
        # Fallback для mongomock (в тестах): простой $lookup, фильтр периода в Python.
        rows = []
        fallback_pipeline = [
            {'$match': resource_match},
            {
                '$lookup': {
                    'from': 'bookings',
                    'localField': '_id',
                    'foreignField': 'resource_id',
                    'as': 'bookings',
                }
            },
            {'$sort': {'name': 1}},
        ]
        async for doc in db.resources.aggregate(fallback_pipeline):
            bookings_in_period = []
            for b in doc.get('bookings', []):
                b_start = as_utc(b.get('start_at'))
                if b_start is not None and start <= b_start < end:
                    bookings_in_period.append(b)
            total_minutes = 0
            for b in bookings_in_period:
                b_start = as_utc(b.get('start_at'))
                b_end = as_utc(b.get('end_at'))
                if b_start and b_end:
                    total_minutes += int((b_end - b_start).total_seconds() // 60)
            rows.append(schemas.ReportRow(
                resource_id=doc['_id'],
                resource_name=doc['name'],
                total_bookings=len(bookings_in_period),
                confirmed_bookings=sum(1 for b in bookings_in_period if b.get('status') == 'confirmed'),
                completed_bookings=sum(1 for b in bookings_in_period if b.get('status') == 'completed'),
                cancelled_bookings=sum(1 for b in bookings_in_period if b.get('status') == 'cancelled'),
                total_minutes=total_minutes,
            ))

    return schemas.ReportOut(rows=rows, period_start=start, period_end=end)


@router.post('', response_model=schemas.ReportOut)
async def report(
    payload: schemas.ReportRequest,
    user: dict = Depends(get_current_user),
):
    if user.get('role') not in ('admin', 'employee'):
        raise HTTPException(status_code=403, detail='Staff only')
    return await _build_report(payload)


@router.post('/csv')
async def report_csv(
    payload: schemas.ReportRequest,
    user: dict = Depends(get_current_user),
):
    if user.get('role') not in ('admin', 'employee'):
        raise HTTPException(status_code=403, detail='Staff only')

    report = await _build_report(payload)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        'resource_id', 'resource_name', 'total_bookings',
        'confirmed_bookings', 'completed_bookings', 'cancelled_bookings', 'total_minutes',
    ])
    for row in report.rows:
        writer.writerow([
            row.resource_id, row.resource_name, row.total_bookings,
            row.confirmed_bookings, row.completed_bookings,
            row.cancelled_bookings, row.total_minutes,
        ])

    buf.seek(0)
    start, end = _validate_period(payload)
    filename = f"report_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        buf,
        media_type='text/csv',
        headers={'Content-Disposition': f'attachment; filename={filename}'},
    )
