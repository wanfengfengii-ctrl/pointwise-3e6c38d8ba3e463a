# 社区电台排练返听工作台

音控师用一拍整数样值校听社区电台的双席连线。两席可在同一正式拍上各自选择监听方式和本地提示。收场员凭实际听单核对当时的声音和接线。

## 运行

需要 Python 3.11，仅使用标准库。所有命令在项目目录执行。

```sh
python3 -B check_project.py
python3 -B -m unittest tests.test_http.HttpWorkflowTest.test_sample_workday
python3 -B -m monitor.http_service --db rehearsal.sqlite3 --port 8765
```

第一条运行完整回归，项目物化时提供 `check_project.py`。第二条用临时数据库和环回 HTTP 完成一次双席排练，输出独立预期、实领样值及下游核对结果。第三条开启监听 `127.0.0.1` 的工作台。退出服务再用同一数据库启动即可继续，启动只补缺少的内置登记和初始选择。已保存修订、工作台选择、场次和听单可继续使用。

## 一场排练

1. `GET /routes` 给出 `current_revision_id` 和 `builtin_revisions`。`GET /routes/{revision_id}` 查看一版接线。`fixtures/routes.json` 收录可用接线。
2. 音控师用 `POST /route_save` 定稿，再以 `POST /audition` 指定修订校听。校听确认两席收到的普通样值。
3. `POST /open_take` 指定定稿修订开练。尚未采入的新拍使用开练修订，直到开练后有新修订正式发布。
4. 用 `POST /frame_submit` 分别采入话筒干声。首次有效采入固定当拍的修订，同拍收齐前后均可在封拍前按话筒更正。
5. `POST /frame_freeze` 固定齐备的拍和冻结次序；重封同拍返回原记录。
6. 两席用 `POST /monitor_get` 决定本次模式和提示，并取得各自正式听单。
7. `GET /receipt_get/{receipt_id}` 按原号复领实际选择、声音和冻结出处。
8. `POST /finish_take` 固定该场实际交付的按席及按拍复盘。之后仍可领取返听，首次结场的截点和视图固定。

## JSON HTTP 约定

POST 以 `Content-Type: application/json` 提交 JSON 对象，单个请求体上限 65536 字节。修订号、场次号、拍号及听单号均为 SQLite 范围内的正整数。拍号由调用者指定，冻结序由场内实际封拍顺序分配。

| 操作 | 请求 | 响应中主要字段 |
| --- | --- | --- |
| `POST /route_save` | 接线对象，格式见下文 | `revision_id` |
| `POST /audition` | `revision_id`, `samples`，后者为话筒 ID 到干声样值的对象 | `revision_id`, `outputs`，后者以席别 ID 为键 |
| `POST /open_take` | `revision_id` | `take_id`, `revision_id` |
| `POST /frame_submit` | `take_id`, `frame_id`, `source`, `sample` | `take_id`, `frame_id`, `revision_id`, `received_sources`, `missing_sources`, `ready` |
| `POST /frame_freeze` | `take_id`, `frame_id` | `frame` 冻结出处 |
| `POST /monitor_get` | `take_id`, `frame_id`, `seat`, `mode`, `cue` | `receipt` 正式听单 |
| `GET /receipt_get/{receipt_id}` | 路径中的听单号 | `receipt` 原正式听单 |
| `POST /finish_take` | `take_id` | `take_id`, `receipt_cutoff`, `frames`, `seats` |

成功使用 `status: "ok"`。保存、开练及领取返回 HTTP 201，其余成功返回 200。冻结出处含 `take_id`, `frame_id`, `revision_id`, `sequence`。听单含 `receipt_id`, `seat`, `mode`, `cue`, `sample`, `frame`。复盘的 `frames` 包含各拍的 `frame` 和 `receipts`，`seats` 包含各席的 `seat` 和 `receipts`。`receipt_cutoff` 为固定复盘所含的最大听单号，空场为 0。

错误响应含 `status` 和 `message`。HTTP 400 的 `invalid` 表示非法字段、接线或选择。HTTP 404 的 `not_found` 表示路径或引用不存在。HTTP 409 的 `waiting` 表示尚未齐备或未封拍；封拍待齐另返回 `missing_sources`。HTTP 409 的 `frozen` 表示采入被封拍写保护。非法接线保留原定稿，非法采入不绑定新拍，待齐和失败的领取不签发听单。

### 接线与整数口径

接线对象有三个数组。`sources` 每项为 `{"id":"A","label":"主持 A"}`，`label` 可省略。`buses` 每项为 `{"id":"phones","inputs":[{"kind":"source","ref":"A"},{"kind":"source","ref":"B"}]}`。入路类型可为 `source` 或 `bus`，每个声明的连接都贡献一次。`seats` 正好两席，每项为 `{"id":"A","source":"A","output_bus":"phones","cue_bus":"phones"}`。两个席绑定各自话筒。校验全部引用和回路，提示入口须可到达本席出口，入口和出口可以相同。

一拍须交齐该版登记的每个话筒。整数零是实收，空值、布尔、浮点和字符串均拒绝。干声以精确整数持久保存。每条总线先把各入路与本席归属该节点的提示相加，再限幅至 `[-128,127]`。空汇入为零。后续节点使用上游限幅后的结果。

`mode` 取 `normal` 或 `no_self`。`no_self` 从源头去除本席话筒在所有路径上的贡献。`cue` 是 `[-128,127]` 的整数，只送到本席在该拍冻结接线中指定的节点。`fixtures/workday.json` 演示同一返送接线把提示入口从外层改到内层之后如何影响普通返听。外层提示拍 A 得 40、B 得 87，内层提示拍 A 得 40、B 得 127。B 的差异来自内层在外层提示拍先限幅到 127，而内层提示拍在加上提示后再限幅。旧听单仍返回原拍的结果。
