---
name: wecom-aibot-ws
description: 企业微信智能机器人（doc_id=21661）长连接接入、群聊 chatid 主动推送与服务端防踩坑规范。当需要接入、调试、审核或重构企业微信智能机器人（Bot ID + Bot Secret、wss://openws.work.weixin.qq.com、私聊/群聊主动推送、交互卡片与防 846607/防多实例互踢）时启用，严禁误退回多套通道或冗余群 Webhook URL。
---

# 企业微信智能机器人长连接接入规范（doc_id=21661）

> 核心结论：**智能机器人长连接（WebSocket）天然同时支持私聊（`chat_type=1`）与群聊（`chat_type=2`，`chatid`）主动推送**，不需要额外配置传统群 Webhook URL，也不需要公网回调域名与 IP 白名单。

---

## 一、接入模型收敛（避免常见误区）

| 能力需求 | 正确做法（`doc_id=21661` 统一通道） | 禁止踩坑 |
|---|---|---|
| 私聊推个人卡片 / 消息 | `aibot_send_msg` + `chat_type: 1` + `chatid: <userid>` | 禁止另外自建应用代发或要求手工维护全员映射表 |
| 项目群主动推进展 / 晨报 | **同一长连接**发 `aibot_send_msg` + `chat_type: 2` + `chatid: <群chatid>` | **不需要另配传统群 Webhook URL**；不能只用 Webhook 导致运维双份配置 |
| 群内 `@` 特定成员强提醒 | `msgtype: "markdown"` 正文内联 `<@userid>`（如 `<@wuan>`） | `template_card` 与旧式换行文本不会触发群 `@我` 强红点 |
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
   - 无公网外链权限/未配置合法 `http(s)://` 域名时：`template_card` 若无合法 `card_action.url` 应自动降级为 `markdown` 推送，避免参数错误。

---

## 三、群 `chatid` 获取与运营规范（3 步极简接入）

1. **建群绑定（无需抓包、无需 Webhook）**：
   - 把已启用长连接的智能机器人拉进项目群 → 群内任意成员 `@机器人` 发一句任意消息 → 服务端通过 `aibot_msg_callback` 自动提取并落盘 `chatid`（并由机器人回复「已捕获本群 `chatid`」），设置页一键选中并保存即可生效。
2. **严格单条不分页 + UTF-8 字节预算**：
   - 企微 Markdown 单条硬上限 `4096B`（UTF-8）。发送前务必用**按 UTF-8 字节数精确截断**，安全阈值建议 `<= 3600B`。
   - 禁止长清单拆 2–3 条分页刷屏；超限列表按优先级/停滞天数保留 Top N，尾部追加 `…另有 {n} 单，[查看完整看板](url)`。
3. **单群出站速率控制**：
   - 按 `chatid` 维度做滑动窗口限流（建议 `<= 18/min`），防止集中状态跃迁触发网关频控。

---

## 四、生产环境必须守住的 5 条红线

1. **单实例 SQLite/分布式租约锁**：同一 `Bot ID` 同时仅允许 1 个活跃 WebSocket 实例建连（持租约过期重放），防止滚动发布或双副本互相踢下线。
2. **可操作化排障 `errcode=846607`**：不要只透传英文原错。`846607` 表示目标私聊/群聊尚未建立交互上下文或触发频控——明确提示「私聊需先给机器人发任意一句；群聊需在目标群 `@机器人` 任意一句激活 `chatid`」。
3. **身份映射全自动（不强迫人工填表）**：发送目标优先从业务系统（如 ONES 工单创建人/负责人 + 成员邮箱前缀 `login`）结合交互缓存推导；回调逆向映射 `userid -> actor` 优先匹配高权限已知成员列表（避免大小写差异导致误降级拒权）。
4. **密钥 `0600` 隔离与零回显**：`bot_secret` 只读不回显、不进错误栈、不进审计日志、不写入仓库样例文件。
5. **交互按钮防重与回滚**：写卡片令牌（如一次性审批 token）必须在推送成功后再落盘；失败时绝不预占防重水位。
