from collections import defaultdict
import re
import unicodedata


KEY = re.compile(r'[^\W_][\w-]{0,49}\Z', re.ASCII)


def key(value, label):
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise ValueError(f'{label}编号格式无效')
    return value


def number(value, label, minimum=0, maximum=1_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f'{label}须为 {minimum} 至 {maximum} 的整数')
    return value


def text(value):
    if not isinstance(value, str) or len(value) > 60:
        raise ValueError('标签须为最多 60 字的文本')
    return unicodedata.normalize('NFKC', value).strip().casefold()


def validate(policy):
    window = number(policy.get('window'), '归因窗', 1, 31)
    number(policy.get('lookback'), '回看窗', window, 365)
    prior = number(policy.get('prior_trials'), '平滑试读', 1, 100)
    number(policy.get('prior_paid'), '平滑付款', 0, prior)


def latest_touch(records, reader, market, edition, paid, window):
    possible = [row for row in records if row.get('kind') == 'trial' and row['reader'] == reader and
                row['market'] == market and row['edition'] == edition and row['clicked'] is not None and
                row['seen'] <= row['clicked'] <= paid <= row['seen'] + window]
    return max(possible, key=lambda row: (row['clicked'], row['seen'], row['id']), default=None)


def cohorts(records, market, day, policy):
    window = policy['window']
    samples = defaultdict(dict)
    provisional = defaultdict(set)
    credited = set()
    for row in records:
        if row.get('kind') == 'payment' and row['market'] == market:
            is_active = row['paid'] <= day and (row.get('refund') is None or day < row['refund'])
            if is_active:
                credited.add(row['touch'])
    for row in records:
        if row.get('kind') != 'trial' or row['market'] != market or not day - policy['lookback'] <= row['seen'] <= day:
            continue
        edition, reader = row['edition'], row['reader']
        if day - row['seen'] < window:
            provisional[edition].add(reader)
            continue
        sample = samples[edition].setdefault(reader, [False, False])
        sample[0] |= row['clicked'] is not None
        sample[1] |= row['id'] in credited
    return samples, provisional


def evidence(mature, provisional, policy):
    hits = sum(point[0] for point in mature.values())
    paid = sum(point[1] for point in mature.values())
    rate = (paid + policy['prior_paid']) * 10_000 // (len(mature) + policy['prior_trials'])
    return {'mature_exposure_readers': len(mature), 'mature_trial_readers': hits, 'mature_paid_readers': paid,
            'awaiting_maturity': len(provisional), 'cvr_bps': rate,
            'trial_bps': hits * 10_000 // len(mature) if mature else None}
