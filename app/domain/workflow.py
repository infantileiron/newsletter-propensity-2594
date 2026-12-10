from .cohorts import key, latest_touch, number, validate


def required_edition(payload, records):
    edition = key(payload.get('edition'), '地方专栏')
    market = key(payload.get('market'), '发行区')
    read = next((row for row in records if row.get('kind') == 'edition' and row['id'] == edition and
                 row['market'] == market), None)
    if read is None:
        raise ValueError('发行区和专栏登记不匹配')
    return read


def trial(payload, records, policy):
    edition = required_edition(payload, records)
    key_value = key(payload.get('touch'), '试读展示')
    if payload.get('consent') is not True or not edition['enabled']:
        raise ValueError('试读需要已同意的读者及在售专栏')
    if any(row['id'] == key_value for row in records):
        raise ValueError('展示流水号已用')
    seen = number(payload.get('seen'), '曝光序日')
    clicked = payload.get('clicked')
    if clicked is not None:
        clicked = number(clicked, '试读时间', seen, seen + policy['window'])
    row = {'id': key_value, 'kind': 'trial', 'edition': edition['id'], 'reader': key(payload.get('reader'), '读者'),
           'market': edition['market'], 'seen': seen, 'clicked': clicked}
    return {'changes': [row], 'response': {'touch': key_value, 'matures_at': seen + policy['window']}}


def refund(payload, rows, receipt):
    existing = next((row for row in rows if row.get('kind') == 'payment' and row['id'] == receipt), None)
    if existing is None or existing.get('refund') is not None:
        raise ValueError('到账不存在或重复撤付')
    if payload.get('settlement') != existing['settlement']:
        raise ValueError('撤付未核对原到账凭证')
    day = number(payload.get('day'), '撤付日期', existing['paid'])
    change = dict(existing, refund=day)
    return {'changes': [change], 'response': {'receipt': receipt, 'refund': day}}


def reconcile(payload, records, policy):
    receipt = key(payload.get('receipt'), '到账流水')
    state = payload.get('state')
    if state == 'refund':
        return refund(payload, records, receipt)
    if state != 'paid':
        raise ValueError('凭证状态应为到账或撤付')
    settlement = key(payload.get('settlement'), '收单凭证')
    if any(row['id'] == receipt or row.get('settlement') == settlement for row in records):
        raise ValueError('到账或收单凭证已经登记')
    edition = required_edition(payload, records)
    reader = key(payload.get('reader'), '读者')
    day = number(payload.get('day'), '支付日期')
    template = latest_touch(records, reader, edition['market'], edition['id'], day, policy['window'])
    if template is None:
        raise ValueError('没有落在成熟观察窗内的试读触点')
    row = {'id': receipt, 'kind': 'payment', 'edition': edition['id'], 'market': edition['market'],
           'reader': reader, 'paid': day, 'refund': None, 'touch': template['id'], 'settlement': settlement}
    return {'changes': [row], 'response': {'receipt': receipt, 'attributed_touch': template['id'],
                                          'matures_at': template['seen'] + policy['window']}}


def apply(command, payload, records, policy, context):
    validate(policy)
    if command == 'log_trial':
        return trial(payload, records, policy)
    if command == 'reconcile_payment':
        return reconcile(payload, records, policy)
    raise ValueError('未知订阅操作')
