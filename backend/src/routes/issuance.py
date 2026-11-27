from fastapi import APIRouter
from fastapi.responses import Response

from src.controllers.dependencies import Actor, Admin, Db, Writer
from src.schemas.issuance import RecordBatch, TallyBatch
from src.services import issuance
from src.utils.csv_files import write_rows

router = APIRouter(prefix='/runs/{run_id}/issuance')


@router.post('', status_code=201)
def create(run_id: int, session: Db, actor: Writer):
    return issuance.create_issuance(session, run_id, actor)


@router.get('')
def detail(run_id: int, session: Db, actor: Actor):
    return issuance.detail_payload(issuance.get_issuance(session, run_id, actor))


@router.post('/tallies')
def tallies(run_id: int, payload: TallyBatch, session: Db, actor: Writer):
    return issuance.submit_tallies(session, run_id, payload, actor)


@router.post('/records')
def records(run_id: int, payload: RecordBatch, session: Db, actor: Writer):
    return issuance.submit_records(session, run_id, payload, actor)


@router.post('/signoff')
def signoff(run_id: int, session: Db, actor: Admin):
    return issuance.signoff(session, run_id, actor)


@router.get('/export')
def export(run_id: int, session: Db, actor: Actor):
    columns, rows = issuance.export_table(session, run_id, actor)
    return Response(write_rows(columns, rows), media_type='text/csv',
                    headers={'Content-Disposition': f'attachment; filename="run-{run_id}-issuance.csv"'})
