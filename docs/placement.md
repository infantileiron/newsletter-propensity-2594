# 按店配试摆样报

发行员按每一版（`edition` + `version`）的成效汇总备报：照「试摆门店占比」备报，照「待回访门店数」排电话。统计单位始终是**门店（店号）**，不是回执张数——一家报亭只有一份报。

## 口径

- `stores_total`：该版下有回执的不同门店数（看到这一版的店）。
- `trial_stores`：至少有一次点选（accept）的门店数，含后来又谢绝的分歧店。
- `trial_store_rate_bps`：`trial_stores / stores_total`，以基点（万分之一）表示。40 家店 10 家点选即 2500。回执从 40 张涨到 1000 张，只要还是那 10 家点选，占比仍是 2500，不被重复领单稀释。
- `copies_to_prepare`：备报份数，每家愿意试摆的店最多一份，故等于 `trial_stores`。
- `follow_up_store_count`：同店两种答复都出现的分歧店数，与 `conflicted_stores` 的长度一致。
- 纯谢绝店不备报、不回访（口径明确无分歧）。

## 门店状态机

回执只沿状态机推进门店状态，同版同回执号只入账一次：

```text
pending ──accept──▶ accept_only ──decline──▶ conflicted
pending ──decline─▶ decline_only ──accept──▶ conflicted
```

- 重复同答复：状态不变，回执记为幂等重放（`recorded=false`）。
- 同回执号换答复或换门店：409 冲突，拒绝改口复用。
- 分歧店两个柜台共用一个店号、回执不分柜台：仍有柜台愿意试摆，备报占一份，同时进入待回访。

## 版次隔离与迟到回执

新旧两版各算各的，分区键是 `(edition, version)`：

- 旧版谢绝回执在换版后才到，仍记在旧版，不影响新版。
- 旧单重试不重复增加待回访门店（同回执号幂等）。
- 同一家在新版只回了点选，就按愿意试摆算，不继承旧版的谢绝。

## 存储与并发

- `placement_receipts`：每张回执一行，主键 `(edition, version, receipt_id)` 保证幂等。
- `placement_store_states`：每店每版一行，用 `accept_seen`、`decline_seen` 两位记录状态；汇总只扫这张小表，回执涨到 1000 张也不拖慢查询。
- SQLite WAL 下读不阻塞写。四名发行员可在回执入账期间并发查汇总，1000 张回执规模下查询 95 分位远低于 180 毫秒（实测约 2 毫秒量级）。
- 旧库（`user_version=1`）在初始化时自动补建上述两表并升到版本 2。

## 命令与接口

```sh
python3 -m app --role viewer placement-receipt receipt.json --key retry-key
python3 -m app --role viewer placement-batch receipts.json
python3 -m app --role viewer placement-summary --edition north-street --version 1
python3 -m app --role viewer placement-store --edition north-street --version 1 --store-id S-07
```

回执 JSON：`{"edition","version","store_id","receipt_id","answer"}`，`answer` 取 `accept` 或 `decline`。三个角色均有 `placement` 权限，可入账也可查汇总。
