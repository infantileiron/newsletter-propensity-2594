from .cohorts import cohorts, evidence, key, number, text, validate


def evaluate(query, records, policy, context):
    validate(policy)
    market = key(query.get('market'), '发行区')
    day = number(query.get('day'), '发行序日')
    cap = number(query.get('budget_cents'), '订阅预算分', 1)
    term = text(query.get('text', ''))
    mature, provisional = cohorts(records, market, day, policy)
    items = []
    for row in records:
        if row.get('kind') != 'edition' or row['market'] != market or not row['enabled'] or row['fee'] > cap:
            continue
        if term and not any(term in text(value) for value in [row['title'], *row['tags']]):
            continue
        edition = row['id']
        found = evidence(mature.get(edition, {}), provisional.get(edition, set()), policy)
        items.append({'id': edition, 'title': row['title'], 'price_cents': row['fee'], 'calibration': found})
    items.sort(key=lambda row: (-row['calibration']['cvr_bps'], row['price_cents'], row['id']))
    return {'items': items, 'market': market, 'baseline_days': policy['lookback'], 'maturity_days': policy['window']}
