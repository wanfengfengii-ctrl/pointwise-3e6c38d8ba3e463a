# 双席等响对照

音控师提交一拍的两席候选，主持人各自在自己的工作台领听，调音台按办理号查两席的实际原执。对照听单在对照查询中读回。原返听入口、普通听单和结场继续按 README 办理。

## 工作台

沿用 README 的 JSON HTTP 约定。调音台仍通过 `python3 -B -m monitor.http_service --db desk.sqlite3 --port 8765` 启动。两个席端使用各自的 SQLite 文件和环回端口，以新增的 `--level-seat` 指定接收席位，值取冻结接线的席 ID。`--level-peer` 可提供另一席环回 HTTP 地址，供采用两席联络口径的工作台使用。三台信任彼此，以相同的 `LEVEL_CHECK_KEY` 环境变量部署。交件人持有可转交资料和原执，服务配置仅由工作台管理者掌握。传件可迟到、重复、错放或被改动。

## 办理入口

`check_id` 是调用方指定的正整数，适用 README 的 SQLite 整数范围。每个冻结拍可开一笔对照。候选 `id` 是席内唯一的非空字符串，`mode` 和 `cue` 沿用普通领听。两个候选数组的键为该拍冻结接线的两席 ID。样值由服务按原冻结拍实算。

| 接收端和入口 | 请求对象 | 成功响应中的业务字段 |
| --- | --- | --- |
| 调音台 `POST /level_checks` | `check_id`、`take_id`、`frame_id`、`candidates`。每席一至两项，每项含 `id`、`mode`、`cue` | HTTP 201。含 `check_id`、`frame`、`offer`、`eligible`、`policy`。`eligible` 按席列可领项，每项含原 `id`、`mode`、`cue` 及 `sample` |
| 席端 `POST /level_install` | `offer` 为开单返回的完整资料对象 | HTTP 200。含 `check_id`、`seat` |
| 席端 `POST /level_listen` | `check_id`、`candidate_id`。需要凭首执后领时附完整 `first_receipt` | HTTP 201。`receipt` 为本席实领原执 |
| 调音台 `POST /level_return` | `check_id`、一张完整的 `receipt` | HTTP 200。含 `check_id`、`seat`，表示该席原执已核回 |
| 调音台 `GET /level_checks/{check_id}` | 路径中的办理号 | 欠席为 HTTP 202，齐备为 HTTP 200。含 `check_id`、`frame`、按席键列出的 `receipts` 和 `missing_seats` 数组 |

`frame` 沿用原冻结出处。`policy.kind` 对应题面三种办理情况，取 `independent`、`fixed` 或 `coordinated`。`fixed` 的 `policy.first_seat` 明示先领席。每张原执含 `receipt_id`、`check_id`、`seat`、`candidate_id`、`mode`、`cue`、`sample` 和 `frame`，交件时须带全原执，包括服务附加的字段。各席可以使用本地听单号。调音台可在两席离线时核回已取得的原执。查单只读，齐备后结果固定。

办理中的缺项返回 202，其中席端待领响应的 `missing` 数组列欠缺事项。查单列出当前已核原执及所欠席位。开单时已知场次的未封拍可待办。没有相容组合、成功号改参、另号争占同拍、错绑、改件或失格返回 409。对照单内列过但当前不可领的候选属于失格。未知场次、办理号或候选号返回 404，字段无效返回 400。待办或拒绝均不出听单。成功操作同参重投返回该次的原业务结果。领听按办理号和本席识别，核回按办理号和原执所属席识别。

## 联排输入

用 `fixtures/routes.json` 的 `foldback` 接线和 `outer` 提示入口，采入 A=100、B=80 后封拍。用已封拍开单，即使工作台随后改用 `inner` 提示入口，本拍仍按原接线算。甲的 `no_self` 提示 −40、0 分别为 40、80。乙的 `normal` 提示 −87、−47 分别为 40、80。甲乙此单应兑现 40／40 或 80／80，不能实领交叉组合。

另一拍可让甲在 `no_self` 提示 −40 与 `normal` 提示 −87 中选，乙在 `normal` 和 `no_self` 各用提示 −87 的两项中选。四项都为 40，选择仍分别保留。若只给乙 40，甲原来的 80 成为孤立项。若仅给甲 40、乙 80，整单拒绝。

`python3 -B level_checks_lab.py v1` 用独立文件库展示普通实领和重新取件。实现新功能后，`python3 -B level_checks_lab.py verify` 通过真实环回请求核对等响办理并输出对照件。核验用同一套公开字段支持两种先领口径。将等响核验纳入原运行清单的验证入口，并继续运行原回归。