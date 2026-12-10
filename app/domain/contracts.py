PROFILE = {'title': '街线短报·本地专栏订阅提示', 'direction': '地方新闻多触点归因与成熟样本推荐',
           'summary': '街线短报 4 位订阅运营每周把可售地方专栏嵌入试读版。曝光、试读和支付有不同入账节奏，同一读者多次试读时需找到最近一次可归因的提示。',
           'object': '地方付费专栏会员的试读触点及支付凭据', 'outcome': '含成熟曝光、付费人数和暂缺回执的付费专栏推荐序列',
           'workflow': ['08:30 导入北区两篇同价地方专栏。', '09:00 观察窗口内试读与归因分母。',
                        '09:40 核验一笔迟到但支付日期仍在窗内的到账。', '09:50 同笔支付重试不再计数。',
                        '10:10 专栏排序随成熟回执变化。', '11:00 原车站专栏仍可从北区偏好中找到。']}
POLICY = {'window': 7, 'lookback': 35, 'prior_paid': 2, 'prior_trials': 4, 'batch_level': 'daily'}
OTHER_POLICY = dict(POLICY, window=5)
RECORDS = [
    {'id':'ED-A', 'kind':'edition', 'title':'北街通报', 'tags':['街区','north'], 'market':'north', 'enabled': True, 'fee': 1200},
    {'id':'ED-B', 'kind':'edition', 'title':'北站调查信', 'tags':['街区','north'], 'market':'north', 'enabled': True, 'fee': 1200},
    {'id':'ED-C', 'kind':'edition', 'title':'河口往事', 'tags':['口述','south'], 'market':'south', 'enabled': True, 'fee': 1000},
    {'id':'TOUCH-1','kind':'trial','edition':'ED-A','reader':'R-1','market':'north','seen':41,'clicked':42},
    {'id':'TOUCH-2','kind':'trial','edition':'ED-B','reader':'R-2','market':'north','seen':41,'clicked':43},
    {'id':'TOUCH-3','kind':'trial','edition':'ED-B','reader':'R-3','market':'north','seen':49,'clicked':50},
    {'id':'TOUCH-4','kind':'trial','edition':'ED-B','reader':'R-4','market':'north','seen':41,'clicked':None},
]
Q = {'text': '街区', 'market': 'north', 'day': 54, 'budget_cents': 1500}
DEMOS = [(Q, 'ED-A'), (dict(Q, text='北站'), 'ED-B'), (dict(Q, budget_cents=900), None), (dict(Q, market='south'), None)]
COMMANDS = {'log_trial': '登记经过用户同意的独立试读曝光，允许无试读回执。',
            'reconcile_payment': '回录到账或撤付凭证，按事件日期锁定归因额度。'}
PUBLISHER_COMMANDS = {'reconcile_payment'}
