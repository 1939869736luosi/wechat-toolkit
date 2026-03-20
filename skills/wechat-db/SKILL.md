---
name: wechat-db
description: |
  微信数据库查询与群消息智能总结。当用户说"查微信群"、"总结群聊"、"群消息"、
  "微信摘要"、"帮我看群"、"每日简报"、"wechat digest"、"群里聊了啥"、
  "未读消息总结"、"重要群"、"微信搜索"时触发。
user-invocable: true
---

# WeChat DB - 微信数据库查询与群消息总结

## 核心能力

1. **自动密钥管理** — 首次使用自动提取，后续查询自动验证+按需刷新，用户无感
2. **群消息查询** — 按群名模糊搜索，拉取指定天数的消息，支持分页（默认 2000 条）
3. **重要群简报** — 一键生成所有重要群的 AI 摘要
4. **消息搜索** — 全库关键词搜索（已防 SQL 注入）
5. **联系人解析** — 自动将 wxid 转为昵称/备注
6. **多账号支持** — 自动检测 wxid，也可手动指定（`wechat config set-wxid`）

## 工具路径

```
命令行工具: src/wechat_tool.py (CLI 入口)
模块文件:   src/wechat_keys.py (密钥管理)
            src/wechat_query.py (查询引擎)
            src/wechat_sns.py (朋友圈查询)
            src/wechat_config.py (配置管理)
全局命令:   ~/bin/wechat (install.sh 创建的符号链接)
C 扫描器:   src/scan_keys
配置文件:   ~/.wechat-toolkit/config.json
密钥缓存:   ~/.wechat-toolkit/keys_cache.json
表映射缓存: ~/.wechat-toolkit/table_map_cache.json
日志文件:   ~/.wechat-toolkit/wechat-db.log
```

## 参考资料

> 详细信息拆分到子目录，按需查看：
- `references/db-schema.md` — 微信 DB 表结构（contact/session/message 字段说明）
- `references/troubleshooting.md` — 故障排除扩展指南（含所有常见错误的解决方案）
- `examples/daily-digest.md` — 每日简报示例输出（含 Claude 总结格式建议）
- `scripts/health_check.sh` — 一键健康检查（微信状态/密钥/DB 可访问性）

## 常用命令

```bash
# 基础查询
wechat recent              # 最近会话
wechat groups              # 所有群列表
wechat groups search "关键词" # 搜索群

# 群消息（支持 --limit 分页）
wechat msg "群名关键词" 7           # 查看某群最近7天消息
wechat msg "群名" 30 --limit 5000  # 大群查询，调大限制
wechat search "关键词"              # 全库搜索

# 重要群管理
wechat important list       # 查看重要群列表
wechat important add "群名" high 7  # 添加（优先级: high/normal, 天数）
wechat important remove "群名"      # 移除

# 每日简报
wechat digest               # 按配置导出所有重要群消息
wechat digest 1             # 覆盖天数，只看今天

# 密钥
wechat keys                 # 手动刷新密钥（并行配对，约1-2分钟）

# 配置
wechat config               # 查看配置
wechat config set-wxid <wxid>  # 手动设置微信账号（多账号场景）
wechat config show-wxid     # 查看当前 wxid 信息

# 健康检查
bash scripts/health_check.sh
```

## 工作流程

### 用户说"帮我看XX群最近几天聊了啥" / "总结XX群"

```bash
# 1. 拉取消息（自动处理密钥）
wechat msg "群名关键词" 天数
```

拿到输出后，用 Claude 智能总结：
- 提炼主要话题和讨论要点
- 标注关键决策、待办事项、重要链接
- 按话题分类，不按时间线流水账
- 过滤无意义的闲聊和表情包

### 用户说"今天群里有什么重要消息" / "每日简报"

```bash
# 先确保已配置重要群
wechat important list

# 导出所有重要群消息
wechat digest
```

对每个群分别总结，然后给出全局摘要。

### 用户说"把XX群加为重要群"

```bash
wechat important add "群名关键词" high 7
```

### 用户说"搜下微信里关于XX的消息"

```bash
wechat search "关键词"
```

## HTML 报告

如果用户需要 HTML 报告版本（"做成网页"、"发给老板看"、"生成报告"），配合 `wechat-report` 技能使用。先用本技能拉取数据并总结，再由 wechat-report 模板生成美观的 HTML 页面。

## 总结输出格式建议

对每个群的总结应包含：
1. **一句话摘要** — 这个群最近在聊什么
2. **关键话题**（按重要性排序，不超过5个）
3. **行动项/待办** — 如果有人 @ 用户或提到需要做的事
4. **重要链接/资源** — 群里分享的有价值链接
5. **关键人物发言** — 特别有价值的观点

## Gotchas

1. **密钥会自动刷新** — 如果 wechat 命令报错"密钥失效"，它会自动重新提取。前提是微信已登录运行中。
2. **密钥配对已并行化** — 首次配对或刷新密钥时使用 6 线程并行，约 1-2 分钟完成（旧版 5-10 分钟）。同类 DB（如 message_0~5）命中一个密钥后自动跳过剩余。
3. **微信更新后需要重签名** — 如果 scan_keys 报 `task_for_pid 失败`，需要：
   ```bash
   killall WeChat; sleep 2
   codesign --force --deep --sign - /Applications/微信.app
   open /Applications/微信.app
   ```
4. **消息分布在多个 message_*.db** — 工具会自动搜索所有 message DB，无需手动指定。
5. **二进制消息已过滤** — 图片、语音、视频等非文本消息会被自动过滤，只保留有意义的文字内容。
6. **群名用模糊匹配** — 不需要输完整群名，输关键词就行（如"产品"就能匹配到完整群名）。
7. **DevToolsSecurity 必须开启** — `sudo DevToolsSecurity -enable`（已设置过一次则无需重复）。
8. **SIP 不需要关闭** — 当前方案在 SIP 开启状态下正常工作。
9. **消息分页** — 默认每次查询最多返回 2000 条消息，超出时会提示截断。用 `--limit N` 调整上限。
10. **表映射缓存** — 查询过的表会缓存到 `table_map_cache.json`，加速后续查询。密钥刷新时自动清除此缓存。
11. **数据库锁定自动重试** — 遇到 `database is locked` 错误时自动重试 3 次（间隔递增），通常无需干预。
12. **wxid 自动检测** — 首次使用时自动扫描最近修改的 wxid 目录。多账号场景需手动指定：`wechat config set-wxid <wxid>`。
13. **SQL 注入防护** — 所有用户输入（群名搜索、关键词搜索）都经过 sanitize 处理，恶意输入不会执行。
14. **朋友圈功能已独立** — 朋友圈相关功能已拆分为独立的 `wechat-sns` 技能。用户说"朋友圈"、"看看朋友圈"等应触发 wechat-sns 而非本技能。
