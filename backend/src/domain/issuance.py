"""签发判定：在盘面总数与部分逐段结论下，检验校准是否必然降低 Brier。

留出片段、原始分和校准分在建立签发批次时锁定。之后证据陆续到达：
盘面先报返听总数，逐段结论以补录形式迟收。签发要求每一种符合
盘面总数和已确认结论的补全都让校准 Brier 低于原始分 Brier。
"""

from fractions import Fraction


def freeze_segments(holdout_rows, rows_by_id):
    """锁定留出片段及其原始分、校准分，并补上盘面定位。"""
    segments = []
    for row in holdout_rows:
        source = rows_by_id.get(row['id'])
        if source is None:
            raise ValueError(f"留出片段 {row['id']} 不在来源台账中")
        segments.append({
            'id': row['id'],
            'record_ref': source['record_ref'],
            'side': source['side'],
            'scored_on': row['scored_on'],
            'raw_score': row['raw_score'],
            'probability': row['probability'],
        })
    return segments


def apply_tallies(segments, tallies, confirmed, items):
    """校验一批盘面返听总数。任一记录与已接收总数或已确认结论矛盾则整批退回。

    返回合并后的总数表和因重试而跳过的条数；相同盘面重复上报相同总数不重复计入。
    """
    groups = _groups(segments)
    merged = dict(tallies)
    skipped = 0
    for item in items:
        key = (item['record_ref'], item['side'])
        total = item['total']
        if key not in groups:
            raise ValueError(f'盘面 {key[0]} {key[1]} 不在本批留出片段中，整批退回')
        if key in merged:
            if merged[key] != total:
                raise ValueError(f'盘面 {key[0]} {key[1]} 上报总数 {total} 与已接收的 {merged[key]} 矛盾，整批退回')
            skipped += 1
            continue
        _check_feasible(key, groups[key], total, confirmed)
        merged[key] = total
    return merged, skipped


def apply_records(segments, tallies, confirmed, items):
    """校验一批迟到的逐段结论。任一记录矛盾则整批退回，不部分入账。

    返回合并后的结论表和因补录重试而跳过的条数；重复补录相同结论不重复计入。
    """
    groups = _groups(segments)
    by_id = {segment['id']: segment for segment in segments}
    merged = dict(confirmed)
    skipped = 0
    affected = set()
    for item in items:
        segment = by_id.get(item['id'])
        if segment is None:
            raise ValueError(f"片段 {item['id']} 不在本批留出片段中，整批退回")
        label = item['needs_relisten']
        if item['id'] in merged:
            if merged[item['id']] != label:
                raise ValueError(f"片段 {item['id']} 补录结论 {label} 与已确认的 {merged[item['id']]} 矛盾，整批退回")
            skipped += 1
            continue
        merged[item['id']] = label
        affected.add((segment['record_ref'], segment['side']))
    for key in affected:
        if key in tallies:
            _check_feasible(key, groups[key], tallies[key], merged)
    return merged, skipped


def brier_diff_bounds(segments, tallies, confirmed):
    """所有符合证据的补全中，校准减原始 Brier 差值的最小值和最大值。

    单条片段对差值的贡献只取决于结论：结论为 0 时是 p²−r²，为 1 时是
    (1−p)²−(1−r)²，两者之差为 2(r−p)。盘面总数固定了组内结论为 1 的条数，
    因此最大差值来自把结论 1 让给贡献增量最大的片段，无需枚举补全。
    用分数精确计算，只有每种补全的差值都严格小于 0 才可签发。
    """
    groups = _groups(segments)
    low = high = Fraction(0)
    pending = 0
    for key, group in groups.items():
        fixed = Fraction(0)
        terms = []
        for segment in group:
            zero, one = _contributions(segment)
            label = confirmed.get(segment['id'])
            if label is None:
                terms.append((zero, one))
            else:
                fixed += one if label else zero
        pending += len(terms)
        if key in tallies:
            known_positives = sum(confirmed[s['id']] for s in group if s['id'] in confirmed)
            remaining = tallies[key] - known_positives
            if not 0 <= remaining <= len(terms):
                raise ValueError(f'盘面 {key[0]} {key[1]} 的总数与已确认结论不一致')
            gains = sorted(one - zero for zero, one in terms)
            zeros = sum(zero for zero, _ in terms)
            low += fixed + zeros + sum(gains[:remaining])
            high += fixed + zeros + sum(gains[len(gains) - remaining:] if remaining else [])
        else:
            low += fixed + sum(min(zero, one) for zero, one in terms)
            high += fixed + sum(max(zero, one) for zero, one in terms)
    count = len(segments)
    low /= count
    high /= count
    return {
        'signable': high < 0,
        'min_brier_diff': float(low),
        'max_brier_diff': float(high),
        'segments': count,
        'pending_segments': pending,
    }


def _groups(segments):
    groups = {}
    for segment in segments:
        groups.setdefault((segment['record_ref'], segment['side']), []).append(segment)
    return groups


def _contributions(segment):
    raw = Fraction(segment['raw_score'])
    calibrated = Fraction(segment['probability'])
    return calibrated ** 2 - raw ** 2, (1 - calibrated) ** 2 - (1 - raw) ** 2


def _check_feasible(key, group, total, confirmed):
    positives = sum(confirmed[segment['id']] for segment in group if segment['id'] in confirmed)
    unknown = sum(1 for segment in group if segment['id'] not in confirmed)
    if not positives <= total <= positives + unknown:
        raise ValueError(f'盘面 {key[0]} {key[1]} 总数 {total} 与已确认结论矛盾，整批退回')
