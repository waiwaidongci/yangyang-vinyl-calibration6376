from fastapi import HTTPException
from sqlalchemy import update

from src.constants.workflow import IssuanceStatus, Role, RunStatus
from src.domain import issuance as domain
from src.models.issuance import Issuance
from src.models.run import Run
from src.services.catalog import get_dataset
from src.utils.time import utc_stamp

EXPORT_FIELDS = {
    'id': '片段编号', 'record_ref': '唱片档号', 'side': '盘面', 'scored_on': '质控打分日',
    'raw_score': '原始风险分', 'probability': '校准概率', 'evidence': '签发时结论状态',
    'needs_relisten': '签发时返听结论', 'signed_at': '签发时间',
    'max_brier_diff': '签发时最大Brier差值（校准减原始）',
}


def get_issuance(session, run_id, actor):
    issuance = session.get(Issuance, run_id)
    if issuance is None or (actor.role == Role.VIEWER and issuance.status != IssuanceStatus.SIGNED):
        raise LookupError('找不到可查看的签发批次')
    return issuance


def detail_payload(issuance):
    tallies = _tally_map(issuance)
    confirmed = _confirmed_map(issuance)
    return {
        'run_id': issuance.run_id,
        'status': issuance.status,
        'created_at': issuance.created_at,
        'segments': [
            {**segment, 'needs_relisten': confirmed.get(segment['id'])}
            for segment in issuance.segments
        ],
        'tallies': _tally_list(tallies),
        'evaluation': domain.brier_diff_bounds(issuance.segments, tallies, confirmed),
        'signed': issuance.outcome,
    }


def create_issuance(session, run_id, actor):
    run = session.get(Run, run_id)
    if run is None:
        raise LookupError('找不到运行')
    if run.status != RunStatus.COMPLETED:
        raise HTTPException(409, '仅计算成功的运行可以建立签发批次')
    if session.get(Issuance, run_id) is not None:
        raise HTTPException(409, '该运行已建立签发批次')
    holdout = next((table for table in run.result['tables'] if table['key'] == 'holdout_predictions'), None)
    if holdout is None:
        raise HTTPException(409, '运行结果缺少逐片段留出验证表')
    rows_by_id = {row['id']: row for row in get_dataset(session, run.dataset_id).rows}
    segments = domain.freeze_segments(holdout['rows'], rows_by_id)
    issuance = Issuance(run_id=run_id, created_by=actor.id, created_at=utc_stamp(),
                        status=IssuanceStatus.PENDING, segments=segments, tallies=[], confirmed={})
    session.add(issuance)
    session.commit()
    return detail_payload(issuance)


def submit_tallies(session, run_id, payload, actor):
    issuance = get_issuance(session, run_id, actor)
    merged, skipped = domain.apply_tallies(
        issuance.segments, _tally_map(issuance), _confirmed_map(issuance),
        [item.model_dump() for item in payload.items],
    )
    issuance.tallies = _tally_list(merged)
    session.commit()
    return _receipt(issuance, len(payload.items) - skipped, skipped)


def submit_records(session, run_id, payload, actor):
    issuance = get_issuance(session, run_id, actor)
    merged, skipped = domain.apply_records(
        issuance.segments, _tally_map(issuance), _confirmed_map(issuance),
        [item.model_dump() for item in payload.items],
    )
    issuance.confirmed = merged
    session.commit()
    return _receipt(issuance, len(payload.items) - skipped, skipped)


def signoff(session, run_id, actor):
    issuance = get_issuance(session, run_id, actor)
    if issuance.status == IssuanceStatus.SIGNED:
        raise HTTPException(409, '该批次已签发')
    tallies = _tally_map(issuance)
    confirmed = _confirmed_map(issuance)
    bounds = domain.brier_diff_bounds(issuance.segments, tallies, confirmed)
    if not bounds['signable']:
        raise HTTPException(409, detail={
            'message': '存在符合盘面总数和已确认结论的补全不能降低 Brier，暂缓签发',
            'evaluation': bounds,
        })
    outcome = {
        'signed_at': utc_stamp(),
        'signed_by': actor.id,
        'max_brier_diff': bounds['max_brier_diff'],
        'min_brier_diff': bounds['min_brier_diff'],
        'tallied_sides': len(tallies),
        'confirmed_segments': len(confirmed),
        'pending_segments': bounds['pending_segments'],
        'tallies': _tally_list(tallies),
        'confirmed': confirmed,
    }
    result = session.execute(
        update(Issuance)
        .where(Issuance.run_id == run_id, Issuance.status == IssuanceStatus.PENDING)
        .values(status=IssuanceStatus.SIGNED, signed_by=actor.id,
                signed_at=outcome['signed_at'], outcome=outcome)
    )
    session.commit()
    if result.rowcount != 1:
        raise HTTPException(409, '该批次已签发')
    return {'run_id': run_id, 'status': IssuanceStatus.SIGNED, 'signed': outcome}


def export_table(session, run_id, actor):
    """正式导出以签发时锁定的证据为准，保留当时最大的 Brier 差值。"""
    issuance = get_issuance(session, run_id, actor)
    if issuance.status != IssuanceStatus.SIGNED:
        raise HTTPException(409, '签发后可下载正式导出')
    outcome = issuance.outcome
    confirmed = outcome['confirmed']
    rows = []
    for segment in issuance.segments:
        label = confirmed.get(segment['id'])
        rows.append({
            'id': segment['id'],
            'record_ref': segment['record_ref'],
            'side': segment['side'],
            'scored_on': segment['scored_on'],
            'raw_score': segment['raw_score'],
            'probability': segment['probability'],
            'evidence': '已确认' if label is not None else '待收',
            'needs_relisten': label if label is not None else '',
            'signed_at': outcome['signed_at'],
            'max_brier_diff': outcome['max_brier_diff'],
        })
    return list(EXPORT_FIELDS), rows


def _receipt(issuance, accepted, skipped):
    return {
        'run_id': issuance.run_id,
        'accepted': accepted,
        'skipped': skipped,
        'evaluation': detail_payload(issuance)['evaluation'],
    }


def _tally_map(issuance):
    return {(item['record_ref'], item['side']): item['total'] for item in issuance.tallies}


def _tally_list(tallies):
    return [
        {'record_ref': record_ref, 'side': side, 'total': total}
        for (record_ref, side), total in sorted(tallies.items())
    ]


def _confirmed_map(issuance):
    return {record_id: int(label) for record_id, label in issuance.confirmed.items()}
