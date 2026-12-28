---
name: wecom-aibot-ws
description: 企业微信智能机器人（doc_id=21661 / 101463）长连接接入、群内真 `@` 互补群 Webhook（doc_id=91770）与自建应用明文 userid 解析（doc_id=101521）规范。当需要接入、调试、审核或重构企业微信机器人（私聊卡片、群聊 `@` 强提醒、Webhook `mentioned_list`/`mentioned_mobile_list` 与 `open_userid` 转明文）时启用，严禁把 `markdown_v2` 的 `<@login>` 当成真群 `@`。
---

# 企业微信机器人双通道与真 `@` 接入规范（`101463` + `91770` + `101521`）

> 核心结论：**智能机器人长连接（`aibot_send_msg`）天然支持私聊（`chat_type=1`）交互卡片与群聊（`chat_type=2`）`chatid` 自动捕获；但企微官方协议（`101463` + `@wecom/aibot-node-sdk` + `91770`）明确长连接 `markdown` 实为 `markdown_v2`（不支持 `@群成员` 与 `<font color>`，且无 `text`/`mentioned_list`）。群内需要真 `@` 弹窗并自动渲染群成员真实昵称时，必须走传统群机器人 Webhook（`91770`）+ 企业明文 `userid`（自建应用解析）。**

---

## 一、能力与通道边界（实证铁律）

| 能力需求 | 正确做法 | 禁止踩坑 |
|---|---|---|
| 私聊推交互卡片 / 问答 | **智能机器人长连接** `aibot_send_msg` + `chat_type: 1` + `chatid: <userid 或 open_userid>` | 禁止强迫全员手工维护私聊映射表 |
| 群内 **真 `@` 强提醒 + 自动显示群昵称** | **传统群 Webhook（`91770`）**：`msgtype: "text"` + `mentioned_list: ["<明文userid>"]`（或 `mentioned_mobile_list`），或旧版 `markdown` 内联 `<@明文userid>` | **严禁在长连接 `aibot_send_msg(msgtype="markdown")` 中写 `<@userid>` 指望触发群 `@`**（`markdown_v2` 不支持 `@群成员`） |
| 群聊 `chatid` 自动捕获 / 群问答 / 无 `@` 摘要 | 同一智能机器人长连接 `aibot_msg_callback`（`chattype="group"`）捕获 `chatid` | 不可填 `openBotProfile` 名片页冒充 Webhook 地址 |
| 获取成员真实企微明文 `userid` | **自建应用凭证（`corpid` + `corpsecret`）**：`user/get_userid_by_email`（按邮箱查明文）与 `batch/openuserid_to_userid`（`101521` 密文 `wo...` 转明文） | **严禁把 ONES 邮箱前缀或中文群昵称当成企微 `userid`**；`get_userid_by_email` 须做命中+24h负缓存防 20% 错率当日封禁 |
| 交互式按钮 / 原地更新卡 | `template_card` + 回调 `aibot_respond_update_msg`（配齐 `task_id`） | 缺少全局唯一 `task_id` 或缺少 `card_action` 会导致更新静默失败或报错 |

---

## 二、WebSocket 协议帧契约（零第三方库纯 stdlib 可实现）

1. **建连地址与认证帧**
   - 接入网关：`wss://openws.work.weixin.qq.com`
   - 握手成功后首帧必须发订阅认证：
     ```json
     {
       "cmd": "aibot_subscribe",
       "headers": {"req_id": "req_xxx"},
       "body": {"bot_id": "<BOT_ID>", "secret": "<BOT_SECRET>"}
     }
     ```
   - 所有请求通过 `headers.req_id` 关联回包；回包 `errcode != 0` 即判失败，异常文本绝不能带 `secret`。

2. **心跳保活与 RFC6455 分片重组（高频隐蔽 Bug）**
   - **必须发 JSON 业务心跳**：每 `30s` 发送 `{"cmd": "ping", "headers": {"req_id": "req_ping_xxx"}, "body": {}}`。只发 RFC6455 控制帧 `0x89` 会被企微网关按无业务心跳判超时断开。
   - **必须按 `FIN` 位循环拼接分片帧**：服务端下发长回调或欢迎包可能拆为多帧（首帧 `FIN=0` + 续帧 opcode `0x0` 直到 `FIN=1`），读帧逻辑未处理 `FIN == 0` 会截断 JSON 并引发连环断连。

3. **入站回调与群 `chatid` 自动捕获**
   - 消息回调 `cmd == "aibot_msg_callback"`：
     - `body.from.userid`：发送人企微账号（顺手缓存用于私聊/身份映射）。
     - **`body.chattype == "group"`（或 `body.chatid` 非空且不等于 `userid`）**：**自动持久化 `body.chatid`** 供配置界面一键点选，实现零门槛绑定目标项目群。
   - 事件回调 `cmd == "aibot_event_callback"`：
     - `enter_chat`（无 `event_key`）：用 `aibot_respond_welcome_msg` 回复简短欢迎语激活上下文；
     - 卡片点击 `template_card_event`：提取 `event_key` 与 `task_id`，先做服务端角色与幂等校验，再用 `aibot_respond_update_msg`（`response_type: "update_template_card"`）替换卡片消除重复按钮。
   - 回调文本即时回包：使用 `aibot_respond_msg`（携带入站同一 `headers.req_id`），支持 `msgtype: "stream"`（`finish: true`）回显已捕获的 `chatid` 或 `userid`。

4. **主动推送（`aibot_send_msg`）**
   ```json
   {
     "cmd": "aibot_send_msg",
     "headers": {"req_id": "req_send_xxx"},
     "body": {
       "chatid": "<userid 或 群chatid>",
       "chat_type": 2,
       "msgtype": "markdown",
       "markdown": {
         "content": "**【待补日志 · LIVE】CPYF10-278372** <@zhangsan>\n- 阻塞：...\n- 入口：[打开专属取证页](https://...)"
       }
     }
   }
   ```
   - `chat_type`: `1` = 单聊，`2` = 群聊。
   - **重要限制**：`aibot_send_msg` 仅支持 `markdown`（即 `markdown_v2` 子集，官方 `91770` 明文不支持 `@群成员`）、`template_card`、`file`/`image`/`voice`/`video`，**不支持 `text` 与 `mentioned_list`**。
   - 无公网外链权限/未配置合法 `http(s)://` 域名时：`template_card` 若无合法 `card_action.url` 应自动降级为 `markdown` 推送，避免参数错误。

5. **群内真 `@` 互补推送（传统群机器人 Webhook + 自建应用明文 `userid`）**
   - 当群消息必须触发成员 `@` 红点并由企微按**群实际昵称**自动渲染时，走该群传统机器人 Webhook：
     ```json
     {
       "msgtype": "text",
       "text": {
         "content": "【ONES 新增工单 · CPYF10-xxx】\n...",
         "mentioned_list": ["<企微明文userid>"]
       }
     }
     ```
   - `text.content` 上限 `2048B`（UTF-8，建议安全阈值 `<= 1850B`）；获取不到明文 `userid` 时可用 `mentioned_mobile_list`。
   - 自建应用（`corpid` + `corpsecret`）：`gettoken` 缓存提前 `300s` 刷新；`user/get_userid_by_email`（`email_type=1`）必须加命中缓存 + `24h` 负缓存防止错率超 `20%` 被当日禁用；`batch/openuserid_to_userid` 把非超管智能机器人回调的 `wo...` 密文转为企业明文 `userid`（成员须在应用可见范围内）。

---

## 三、群 `chatid` 获取与运营规范（3 步极简接入）

1. **建群绑定（无需抓包、无需 Webhook）**：
   - 把已启用长连接的智能机器人拉进项目群 → 群内任意成员 `@机器人` 发一句任意消息 → 服务端通过 `aibot_msg_callback` 自动提取并落盘 `chatid`（仅新群首次捕获或显式口令 `@机器人 绑定`/`chatid` 时回复确认，已登记或已绑定群日常被 `@`/引用回复时直接静默不发 `aibot_respond_msg`，企微长连接下静默不回不会报错），设置页一键选中并保存即可生效。
2. **严控 UTF-8 字节预算与单条不分页**：
   - 企微群 Webhook `text` 单条硬上限 `2048B`（安全阈值 `<= 1850B`）；`markdown`/`markdown_v2` 单条 `4096B`（安全阈值 `<= 3600B`）。
   - 禁止长清单拆 2–3 条分页刷屏；超限列表按优先级/停滞天数保留 Top N，尾部追加 `…另有 {n} 单，查看完整看板：url`。
3. **单群出站速率控制**：
   - 按 `chatid` 维度做滑动窗口限流（建议 `<= 18/min`），防止集中状态跃迁触发网关频控。

---

## 四、生产环境必须守住的 5 条红线

1. **单实例 SQLite/分布式租约锁**：同一 `Bot ID` 同时仅允许 1 个活跃 WebSocket 实例建连（持租约过期重放），防止滚动发布或双副本互相踢下线。
2. **可操作化排障 `errcode=846607`**：不要只透传英文原错。`846607` 表示目标私聊/群聊尚未建立交互上下文或触发频控——明确提示「私聊需先给机器人发任意一句；群聊需在目标群 `@机器人` 任意一句激活 `chatid`」。
3. **身份映射零瞎猜（禁止用 ONES 登录名或中文名直接 `@`）**：发送前必须经过 `wecom_user_overrides` / 自建应用 `get_userid_by_email` / `openuserid_to_userid` 核实企业明文 `userid`；未核实时宁可展示姓名并提示待认领，严禁硬拼死文本 `@login`。回调逆向映射 `userid -> actor` 须兼容中文别名反查成员表（如 `吴安` → `wuan`）再匹配高权限名单，避免大小写或别名导致按钮鉴权误拒。
4. **密钥 `0600` 隔离与零回显**：`bot_secret`、`corpsecret` 与带 `key=` 的群 `webhook_url` 一律只读不回显、不进错误栈、不进审计日志、不写入仓库样例文件。
5. **交互按钮防重与回滚**：写卡片令牌（如一次性审批 token）必须在推送成功后再落盘；失败时绝不预占防重水位。
