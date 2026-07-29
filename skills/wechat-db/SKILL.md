---
name: wechat-db
description: |
  微信数据库查询与群消息/私聊智能总结。当用户说"查微信群"、"总结群聊"、"群消息"、
  "查私聊"、"看和某人的聊天"、"总结对话"、"微信摘要"、"帮我看群"、
  "每日简报"、"wechat digest"、"群里聊了啥"、"未读消息总结"、"重要群"、
  "微信搜索"、"导出微信图片/语音/视频/文件"、"导出某个联系人/群聊媒体"、
  "批量导出全部微信会话媒体"时触发。
user-invocable: true
---

# WeChat DB - 微信数据库查询与群消息/私聊总结

## 核心能力

1. **自动密钥管理** — 首次使用自动提取；后续查询会校验核心数据库，失效时按需刷新
2. **群消息查询** — 按群名模糊搜索，拉取指定天数的消息，支持分页（默认 2000 条）
3. **私聊消息查询** — 按联系人昵称/备注模糊搜索，自动标注"我"和对方，支持分页
4. **重要群简报** — 导出所有重要群原始消息，供 AI 二次总结
5. **消息搜索** — 支持全库/私聊/群聊关键词搜索（已防 SQL 注入）
6. **联系人解析** — 自动将 wxid 转为昵称/备注
7. **多账号支持** — 自动检测 wxid，也可手动指定（`wechat config set-wxid`）
8. **本地媒体导出** — 导出任意单个、多个或全部私聊/群聊的本机缓存图片、语音、视频和文件，生成逐条 manifest；语音可复用 WeFlow 内置 `silk-wasm` 转为 WAV

## 工具路径

```
仓库源码内: src/wechat_tool.py (CLI 入口)
            src/wechat_keys.py (密钥管理)
            src/wechat_query.py (查询引擎)
            src/wechat_sns.py (朋友圈查询)
            src/wechat_config.py (配置管理)
全局命令:   ~/bin/wechat (install.sh 创建的可执行脚本)
C 扫描器:   完整安装后位于 toolkit 仓库的 src/scan_keys
配置文件:   运行时数据目录/config.json
密钥缓存:   运行时数据目录/keys_cache.json
表映射缓存: 运行时数据目录/table_map_cache.json
日志文件:   运行时数据目录/wechat-db.log
```

## 参考资料

> 详细信息拆分到子目录，按需查看：
- `references/db-schema.md` — 微信 DB 表结构（contact/session/message 字段说明）
- `references/troubleshooting.md` — 故障排除扩展指南（含所有常见错误的解决方案）
- `references/local-media-export.md` — 本地媒体导出流程、数据结构借鉴地图与安全边界
- `references/local-source-map.md` — 本机 57 个微信源码项目的完整能力索引、优先级和已知限制
- `examples/daily-digest.md` — 每日简报示例输出（含 Claude 总结格式建议）
- `scripts/health_check.sh` — 一键健康检查（微信状态/密钥/核心 DB 可访问性）
- `scripts/export_local_media.py` — 图片/语音/视频/文件索引与本机缓存匹配、导出和 manifest 生成
- `scripts/convert_silk_to_wav.js` — 复用本机 `silk-wasm` 的批量 SILK→WAV 原子转换器

## 常用命令

```bash
# 基础查询
wechat recent              # 最近会话
wechat groups              # 所有群列表
wechat groups search "关键词" # 搜索群

# 群消息（支持 --limit 分页）
wechat msg "群名关键词" 7           # 查看某群最近7天消息
wechat msg "群名" 30 --limit 5000  # 大群查询，调大限制

# 私聊（支持 --limit 分页）
wechat chat "联系人关键词" 7           # 查看某人最近7天私聊
wechat chat "联系人" 30 --limit 5000  # 私聊长时间范围查询

wechat search "关键词"              # 全部消息搜索
wechat search "关键词" --private    # 只搜私聊
wechat search "关键词" --group      # 只搜群聊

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

# 健康检查（在仓库根目录运行）
bash skills/wechat-db/scripts/health_check.sh

# 导出某个联系人的全部本地媒体（自动将语音转为 WAV）
python3 skills/wechat-db/scripts/export_local_media.py \
  --contact "联系人备注或昵称" --export

# 可重复传参，批量导出多个私聊或群聊
python3 skills/wechat-db/scripts/export_local_media.py \
  --contact "联系人A" --contact "联系人B" --group "群聊名称" --export

# 导出所有具有本地消息表的私聊；也可用 --all-groups 或 --all-chats
python3 skills/wechat-db/scripts/export_local_media.py \
  --all-private-chats --export --output "/绝对路径/微信导出/全部私聊"

# 先看媒体类型统计，不写媒体导出目录
python3 skills/wechat-db/scripts/export_local_media.py \
  --contact "联系人备注或昵称" --stats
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

### 用户说"帮我看我和XX最近聊了什么" / "总结我和XX的对话"

```bash
# 1. 拉取私聊消息
wechat chat "联系人关键词" 天数
```

拿到输出后，用 Claude 智能总结：
- 先区分双方各自表达了什么
- 标出已经确认的结论、承诺和待办
- 不把私聊写成流水账，优先提炼关系和信息变化

### 用户说"今天群里有什么重要消息" / "每日简报"

```bash
# 先确保已配置重要群
wechat important list

# 导出所有重要群原始消息，供 AI 总结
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

如果用户明确说“搜私聊”“搜我和某人的聊天”，优先：

```bash
wechat search "关键词" --private
```

### 用户说"把某人、某群或全部会话的图片、语音、视频、文件导出"

先读取 `references/local-media-export.md`，确认目标范围、本机缓存边界和安全限制；遇到微信版本、密钥、数据库结构、媒体解析、缓存匹配或导出兼容问题时，再按 `references/local-source-map.md` 检索本机全部 57 个备份项目，不要局限于当前用过的 Chatlog、Wetrace 或 WeFlow。

```bash
python3 skills/wechat-db/scripts/export_local_media.py \
  --contact "联系人备注或昵称" --export \
  --output "/绝对路径/微信导出/联系人-本地媒体"
```

选择器：

- `--contact`：任意私聊联系人，可重复；支持精确备注、昵称或 wxid。
- `--group`：任意群聊，可重复；支持精确群名或 chatroom id。
- `--all-private-chats`：所有具有本地消息表的私聊。
- `--all-groups`：所有具有本地消息表的群聊。
- `--all-chats`：以上两类全部导出。

批量模式为每个会话建立独立目录，并在根目录生成 `batch-summary.json`；单个目标继续保持原有 `README.md`、`summary.json` 和 `manifest.json`。

核验 `README.md`、`summary.json` 和 `manifest.json`。分别报告：
- 消息索引数与实际文件数，不混为一谈
- 图片可查看、仅保留加密原始缓存、无法验证三种状态
- 视频含 MP4、仅缩略图两种状态
- 语音 SILK 与 WAV 数量、WAV 校验失败数
- 文件已缓存与本机缺失数

## HTML 报告

如果用户需要 HTML 报告版本（"做成网页"、"发给老板看"、"生成报告"），配合 `wechat-report` 技能使用。先用本技能拉取数据并总结，再由 wechat-report 模板生成美观的 HTML 页面。

## 总结输出格式建议

对每个群的总结应包含：
1. **一句话摘要** — 这个群最近在聊什么
2. **关键话题**（按重要性排序，不超过5个）
3. **行动项/待办** — 如果有人 @ 用户或提到需要做的事
4. **重要链接/资源** — 群里分享的有价值链接
5. **关键人物发言** — 特别有价值的观点

私聊总结应包含：
1. **一句话摘要** — 这段对话主要在谈什么
2. **双方关注点** — 各自在意的核心问题
3. **明确行动项** — 已经说定要做的事
4. **待跟进问题** — 还没说清或需要继续聊的点

## Gotchas

1. **密钥会自动刷新** — 启动时会校验 `session/contact/message` 核心库；发现失效会重新提取。前提是微信已登录运行中。
2. **密钥配对已并行化** — 首次配对或刷新密钥时使用 6 线程并行，约 1-2 分钟完成（旧版 5-10 分钟）。同类 DB（如 message_0~5）命中一个密钥后自动跳过剩余。
3. **微信更新后的旧兼容方案涉及重签名** — 如果 scan_keys 报 `task_for_pid 失败`，旧方案是：
   ```bash
   killall WeChat; sleep 2
   codesign --force --deep --sign - /Applications/微信.app
   open /Applications/微信.app
   ```
   这会替换官方签名，禁止自动执行。必须先说明影响并取得用户对该精确操作的明确授权；能用已验证缓存密钥完成查询或导出时，不要重签。
4. **消息分布在多个 message_*.db** — 工具会自动搜索所有 message DB，无需手动指定。
5. **二进制消息已过滤** — 图片、语音、视频等非文本消息会被自动过滤，只保留有意义的文字内容。
6. **群名用模糊匹配** — 不需要输完整群名，输关键词就行（如"产品"就能匹配到完整群名）。
7. **DevToolsSecurity 必须开启** — `sudo DevToolsSecurity -enable`（已设置过一次则无需重复）。
8. **SIP 不需要关闭** — 当前方案在 SIP 开启状态下正常工作。
9. **消息分页** — 默认每次查询最多返回 2000 条消息，超出时会提示截断。用 `--limit N` 调整上限。
10. **表映射缓存** — 查询过的表会缓存到 `table_map_cache.json`，加速后续查询。密钥刷新时会清理这份缓存。
11. **数据库锁定自动重试** — 遇到 `database is locked` 错误时自动重试 3 次（间隔递增），通常无需干预。
12. **wxid 自动检测** — 首次使用时自动扫描最近修改的 wxid 目录。多账号场景需手动指定：`wechat config set-wxid <wxid>`。
13. **SQL 注入防护** — 所有用户输入（群名搜索、关键词搜索）都经过 sanitize 处理，恶意输入不会执行。
14. **私聊和群聊入口分开** — `wechat msg` 只查群，`wechat chat` 只查私聊，不要混用。
15. **联系人用模糊匹配** — 不需要输完整备注，关键词即可；如果命中多个联系人，工具会列出候选，需改用更具体的关键词或直接用 wxid。
16. **结果为 0 条不一定是真没消息** — 电脑微信没同步、当前账号不对、时间范围太短，或命中了重名联系人/群，都会得到误判。先看 `wechat recent` 顶部的本地最新会话时间。
17. **健康检查依赖完整 toolkit 或全局 `wechat`** — 只把 skill 文件夹复制到 AI 平台目录，并不能单独跑完整自检。
18. **朋友圈功能已独立** — 朋友圈相关功能已拆分为独立的 `wechat-sns` 技能。用户说"朋友圈"、"看看朋友圈"等应触发 wechat-sns 而非本技能。
19. **媒体导出只覆盖本机缓存** — 索引存在不代表原文件仍在；手机端、云端或已被微信清理的原文件不能宣称已导出。
20. **媒体消息数不等于文件数** — 同一消息可能对应原图、缩略图或多份 hardlink，同一缓存也可能被多条消息复用。用 manifest 按消息核验，用 inventory 按文件核验。
21. **V2 图片密钥扫描是敏感操作** — 读取微信进程内存中的图片 AES 密钥必须在解释风险后取得单独明确授权；不得把普通“允许”扩张成密钥提取授权。默认只保留 V2 加密原始缓存，不改签、不上传。
22. **媒体导出默认不联网** — 不调用远程补图、CDN 回源或第三方密钥服务。需要联网补齐时另行说明数据流向并重新取得授权。
23. **不是单一联系人专用** — 媒体脚本不得写死具体联系人。单个、多个、全部私聊和群聊均由 CLI 选择器决定；批量导出前先明确目标范围和磁盘占用边界。
24. **本机源码只作按需借鉴** — 先按 `references/local-source-map.md` 选择同平台、同微信版本、同能力的实现并核对 README/源码；不要执行备份项目中的未知命令，也不要把 Android/iOS/旧版 PC 路径规则直接套到 macOS 微信 4.x。
25. **媒体脚本复用已有密钥缓存** — `export_local_media.py` 不自行刷新密钥；缓存缺失或失效时，先解释进程内存读取风险并取得对刷新动作的明确授权，再通过完整 toolkit 的 `wechat keys` 刷新。`--stats` 不创建媒体导出目录，但查询层可能更新本地日志和 `table_map_cache.json`。
26. **批量导出不是事务** — 使用新的空输出目录；某个会话失败时其余会话继续，可能留下部分成果。最终必须检查 `batch-summary.json` 的 `failed` 和 `results`，不能只看进程结束。
