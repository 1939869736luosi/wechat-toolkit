# WeChat Toolkit - AI Agent Instructions

> 本文件为 AI 编码助手提供微信数据查询工具的使用指引。
> 兼容 Claude Code、Codex、OpenClaw 等平台。

## 可用工具

本项目提供 `wechat` CLI 命令，可查询 macOS 微信的群消息、私聊消息和朋友圈数据。

### 群消息相关

```bash
wechat recent              # 最近会话列表
wechat groups              # 所有群列表
wechat groups search "关键词" # 搜索群
wechat msg "群名" 7        # 查看群最近7天消息（模糊匹配群名）
wechat msg "群名" 30 --limit 5000  # 大群查询
wechat chat "联系人" 7     # 查看某个联系人最近7天私聊
wechat chat "联系人" 30 --limit 5000  # 私聊长时间范围查询
wechat search "关键词" --private  # 只搜私聊
wechat search "关键词" --group    # 只搜群聊
wechat search "关键词"            # 搜全部消息
wechat digest              # 重要群消息摘要
wechat important list      # 查看重要群列表
wechat important add "群名" high 7  # 添加重要群
```

### 朋友圈相关

```bash
wechat sns                 # 最近7天朋友圈（默认50条）
wechat sns 1 --all         # 今天全部朋友圈（不截断）
wechat sns 3 --all         # 最近3天全部
wechat sns 3 --compact     # 紧凑模式（每条一行）
wechat sns user "昵称"     # 某人最近30天朋友圈
wechat sns user "昵称" 90  # 某人最近90天
wechat sns search "关键词" # 搜索朋友圈文案
wechat sns notify          # 点赞/评论通知
wechat sns stats           # 发布排名统计
wechat sns 7 --all --export ~/Downloads/moments.md  # 导出Markdown
```

### 配置管理

```bash
wechat keys                # 提取/刷新密钥
wechat config              # 查看配置
wechat config set-wxid <wxid>  # 手动设置微信账号
wechat config show-wxid    # 查看当前 wxid
```

## 使用规则

### 数据完整性

- 分析朋友圈时**必须**使用 `--all` 参数获取全部数据
- 默认 limit=50 仅适合快速浏览，正式分析/报告必须 `--all`
- 宁可多拉几天数据，也不要因为 limit 截断导致遗漏

### 广告过滤（仅分析时）

- **过滤**：无文案 + 无互动 + 营销昵称；多人同时段相同文案
- **保留**：有个人观点的营销人员；有互动的内容
- 不确定是否广告时，**保留**

### 群消息总结格式

1. 一句话摘要
2. 关键话题（按重要性排序，不超过5个）
3. 行动项/待办
4. 重要链接/资源
5. 关键人物发言

### 私聊总结格式

1. 一句话摘要
2. 双方主要关注点
3. 明确的行动项/承诺
4. 值得跟进的问题

### 私聊联系人选择

- `wechat chat` 命中多个联系人时，不要默认取第一个
- 直接向用户展示候选昵称和 `wxid`
- 优先建议用户用更具体的关键词，或直接传 `wxid`

### 数据新鲜度

- `wechat recent` 顶部会显示本地最新会话时间
- 如果查询结果为 0 条，要提醒用户这可能是电脑微信没同步、账号不对，或时间范围太短
- 不要把“没搜到”直接等同于“没有”

### HTML 报告

生成 HTML 报告时必须包含：
- 暗色主题（朋友圈报告）或白色主题（群聊报告）
- 下载长图 + 下载 HTML 按钮（底部固定栏）
- html2canvas 截图前注入 `#capture-fix` CSS 覆盖动画

## 故障排除

| 错误 | 解决方案 |
|------|---------|
| `task_for_pid 失败` | `killall WeChat; sleep 2; codesign --force --deep --sign - /Applications/微信.app; open /Applications/微信.app` |
| `密钥提取失败` | 确保微信已登录 + 打开聊天窗口 + `sudo DevToolsSecurity -enable` |
| `database is locked` | 自动重试3次，通常无需干预 |
| 密钥缓存失效 | `wechat keys` 重新提取 |

## 详细文档

更多细节参见 `skills/` 目录下的技能文档：
- `skills/wechat-db/SKILL.md` — 群消息/私聊查询完整指南
- `skills/wechat-sns/SKILL.md` — 朋友圈查询完整指南
- `skills/wechat-report/SKILL.md` — HTML 报告生成指南
