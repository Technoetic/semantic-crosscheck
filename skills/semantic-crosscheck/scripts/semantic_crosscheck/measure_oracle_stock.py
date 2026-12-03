"""Select the latest visible stock observation per entity at an authored calendar date."""
from datetime import date

from .measure_oracle import MAX_GROUPS, NotRun, _day, evaluate


def source(table, spec, conn, read_table):
    latest = spec['latest_by']
    key, day = latest['key'], latest['day']
    types, rows = read_table(conn, table, {key, day, spec['column']}, spec['max_rows'], time_column=day)
    if types[day] != 'date':
        raise NotRun('stock_date_required')
    if types[key] not in ('integer', 'text'):
        raise NotRun('unsupported_stock_identity')
    key_type = int if types[key] == 'integer' else str
    cutoff = _day(latest['as_of'])
    # Include future-only identities in the coverage count. A tie matters only at the chosen date.
    selected = {}
    tied = set()
    for row in rows:
        item, observed = row[key], row[day]
        if type(item) is not key_type:
            raise NotRun('invalid_stock_identity')
        if type(observed) is not date:
            raise NotRun('missing_stock_date')
        prior = selected.setdefault(item, None)
        if len(selected) > MAX_GROUPS:
            raise NotRun('group_limit')
        if observed > cutoff:
            continue
        if prior is None or prior[day] < observed:
            selected[item] = row
            tied.discard(item)
        elif prior[day] == observed:
            tied.add(item)
    if tied:
        raise NotRun('ambiguous_latest_stock')
    chosen = [row for row in selected.values() if row is not None]
    if any(row[spec['column']] is None for row in chosen):
        raise NotRun('missing_latest_stock_value')
    answer = evaluate(spec, types, chosen)
    answer.update(source_rows=len(rows), entities_without_prior=len(selected) - len(chosen))
    return answer
