# 街线短报·本地专栏订阅提示

街线短报 4 位订阅运营每周把可售地方专栏嵌入试读版。曝光、试读和支付有不同入账节奏，同一读者多次试读时需找到最近一次可归因的提示。

交接结果为含成熟曝光、付费人数和暂缺回执的付费专栏推荐序列。

## 本地运行

使用 Python 3.11.2。应用只依赖标准库，SQLite 以 WAL 模式保存状态。
在新数据文件上运行演示。命令接受 JSON 文件，也可使用 `-` 从标准输入读取。

```sh
export CATALOG_DB=data/example.sqlite3
python3 -m app seed
python3 -m app demo
python3 -m app --actor demo-viewer --role viewer search examples/query.json
python3 -m app --actor demo-viewer --role viewer search examples/dirty-query.json
python3 -m app operate examples/operation.json --key sample-operation
python3 -m app --actor demo-viewer --role viewer search examples/after-query.json
python3 -m app deltas --limit 4
python3 -m unittest
```

正常样例首条结果为 `ED-A`。异常样例命令报告结构化输入错误。
可在已配置 pytest 的测试环境中运行 `pytest -q`。

## 业务流程

- 08:30 导入北区两篇同价地方专栏。
- 09:00 观察窗口内试读与归因分母。
- 09:40 核验一笔迟到但支付日期仍在窗内的到账。
- 09:50 同笔支付重试不再计数。
- 10:10 专栏排序随成熟回执变化。
- 11:00 原车站专栏仍可从北区偏好中找到。

## HTTP 服务

通过环境变量传入三枚不同、长度至少 24 位的 ASCII 令牌。
`viewer` 可查询和反馈，`editor` 可导入和预演，`publisher` 可发布、回滚和审计。
`CATALOG_DB` 指定本地 SQLite 文件。`CATALOG_PORT` 可覆盖 Compose 的宿主机端口。

```sh
export CATALOG_VIEWER_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export CATALOG_EDITOR_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export CATALOG_PUBLISHER_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
docker compose up --build -d
```

默认 Compose 端口为 19854，健康检查为 `/healthz`。本地可运行 `python3 -m app serve --seed`。
可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)，按店配试摆口径见 [试摆样报](docs/placement.md)。

## 按店配试摆样报

一家报亭一份报，按门店（店号）而非回执张数统计：

- 40 家店 10 家点选，点选店反复领单到 1000 张、张张仍回点选，试摆门店占比仍是 25%，不被重复领单稀释。
- 两个柜台共用一个店号、同店点选与谢绝都出现时算分歧店：备报最多占一份，并计入待回访，待回访门店数与实际分歧店数相符。
- 新旧版各算各的：旧版谢绝迟到仍记旧版、旧单重试不重复增加待回访；新版只回点选即按愿意试摆算。
- 回执号同版幂等；WAL 下四名发行员可在入账期间并发查汇总，1000 张回执时查询 95 分位低于 180 毫秒。

## 目录结构

```text
app/                  Python 应用入口、命令和 HTTP 服务
  access.py           三角色授权与请求身份
  cli*.py             JSON 子命令、输入解析和错误退出
  http_api.py         ThreadingHTTPServer 与请求并发上限
  protocol.py         版本化 HTTP 路由及 JSON 请求边界
  db.py / schema.py   SQLite WAL 初始化、事务和表约束
  inventory.py        有序输入、软撤回与草稿快照
  postings.py         版本化倒排词项及增量更新
  releases.py         发布代次、校验与回滚
  release_checks.py   样例预演及校验签名
  search.py           请求读取固定代次并分发给领域引擎
  mutations.py        在同一事务内执行领域操作和重新发布
  feedback.py        曝光与反馈登记
  journal.py         幂等回执和审计事件
  placement/         按店配试摆：回执状态机、门店级汇总与持久化
    domain.py        纯函数状态机与占比/待回访口径
    store.py         回执幂等表、门店状态表与版次隔离
  domain/            本业务查询、写入规则与演示数据
    contracts.py    项目约定、演示数据和可用操作
    engine.py       在线检索、推荐或答案选择
    workflow.py     业务变更校验及生成记录变更
    cohorts.py       查询和写入共用的业务规则
tests/               unittest 业务规则、并发、发布与端到端测试
examples/            正常查询、异常查询和上线操作 JSON
docs/                HTTP 合约和发布运行说明
Dockerfile           固定到 Python 3.11.2 的基础镜像
compose.yaml         API 服务和 SQLite 命名卷
requirements.txt     空依赖清单
pyproject.toml       工程元数据和可选 pytest 发现配置
```
