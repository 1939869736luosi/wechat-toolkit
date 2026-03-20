---
name: wechat-sns
description: |
  微信朋友圈查询、分析与报告生成。当用户说"朋友圈"、"看朋友圈"、"看看朋友圈"、
  "谁发了朋友圈"、"朋友圈动态"、"moments"、"sns"、"搜朋友圈"、
  "谁给我点赞了"、"朋友圈通知"、"朋友圈统计"、"导出朋友圈"、
  "朋友圈报告"、"朋友圈总结"、"朋友圈分析"时触发。
user-invocable: true
---

# WeChat SNS - 微信朋友圈查询与分析

## 核心能力

1. **朋友圈浏览** — 获取时间线全部动态，按天数范围，不遗漏
2. **按人查看** — 按昵称/备注查看某人的朋友圈动态
3. **关键词搜索** — 搜索朋友圈文案内容
4. **互动通知** — 查看点赞和评论通知（含 from_username 和 feed_id）
5. **朋友圈统计** — 总动态数和发布最多的好友排名
6. **智能分析** — 按主题分类、提取洞察、识别关联与趋势
7. **HTML 报告** — 生成精美的可视化报告页面，支持下载长图
8. **导出** — 导出为 Markdown 文件

## 工具路径

```
核心模块: <项目目录>/src/wechat_sns.py
CLI 入口: <项目目录>/src/wechat_tool.py（sns 子命令）
全局命令: wechat（全局命令，由 install.sh 安装） sns ...
密钥管理: 复用 wechat-db 的密钥系统（wechat_keys.py）
```

## 参考资料

> 详细信息拆分到子目录，按需查看：
- `references/sns-schema.md` — 朋友圈 DB 表结构和 XML 字段说明
- `references/html-report-guide.md` — HTML 报告制作规范（样式/下载功能/踩坑记录）
- `examples/timeline-output.md` — 示例输出

## 常用命令

```bash
# 浏览朋友圈
wechat sns                        # 默认最近7天（limit=50）
wechat sns 1 --all                # 最近1天，全部动态（不截断！）
wechat sns 3 --all                # 最近3天，全部动态
wechat sns 7 --limit 200          # 最近7天，最多200条
wechat sns 3 --compact            # 列表模式（每条一行）

# 按人查看
wechat sns user "好友昵称"             # 某人最近30天的朋友圈
wechat sns user "好友昵称" 90         # 某人最近90天

# 搜索
wechat sns search "AI"            # 搜索朋友圈文案

# 互动通知
wechat sns notify                 # 查看点赞/评论通知

# 统计
wechat sns stats                  # 总数 + 发布排名

# 导出
wechat sns 7 --all --export ~/Downloads/moments.md  # 全量导出 Markdown
```

---

## 数据完整性规则（极其重要！）

### 原则：宁多勿少，不可遗漏

1. **用户要看朋友圈 → 必须用 `--all` 获取全部数据**
   - 默认 limit=50 只适合快速浏览，正式分析/报告必须 `--all`
   - 例：`wechat sns 1 --all` 获取今天的全部动态（可能 200-500 条）

2. **分析前确认数据完整**
   - 检查输出的"共 N 条动态"，如果和预期差距大，调大天数或确认用了 `--all`
   - 宁可多拉几天的数据，也不要因为默认 limit 导致截断

3. **广告过滤规则**（仅在分析/总结时过滤，原始数据不丢弃）
   - 纯广告特征：无文案 + 无互动 + 昵称含营销关键词（如"国补找我"、"电话号码"）
   - 模板化营销：多人同时段发完全相同的文案（如"早安XX 某某广场"）
   - 但**不要过滤**：有实际观点的营销人员（如分享行业见解的地产策划）
   - 不确定是否是广告时，**保留**

4. **用户要求"按时间给到全部内容"时**
   - 必须呈现该时间段内的每一条动态（广告除外）
   - 用 verbose 模式（`format_moment(m, contacts, verbose=True)`）展示完整文案
   - 不截断文案，不省略评论和点赞

---

## 智能分析工作流

### 场景 A：用户说"看看朋友圈" / "今天朋友圈有什么值得关注的"

```bash
# 第一步：拉取全部数据
wechat sns 1 --all    # 今天
# 或
wechat sns 2 --all    # 最近2天（数据更丰富）
```

```bash
# 第二步：同时拉取互动通知
wechat sns notify
```

**第三步：Claude 分析**（用 verbose=True 确保信息完整）

分析必须覆盖的维度：
1. **按主题分类** — 不少于 5 个板块（如：AI/科技、创业商业、本地动态、行业圈、生活文化）
2. **每条动态** — 需包含：发布者、时间、完整文案、媒体类型、位置、互动情况
3. **洞察分析** — 每个重要动态附带"为什么值得关注"和"对用户的启发"
4. **行动建议** — 基于分析内容给出具体可执行的建议
5. **互动状态** — 用户被点赞/评论的情况、多久没发朋友圈等

### 场景 B：用户说"看看XX的朋友圈"

```bash
wechat sns user "昵称" 30
```

总结此人的发布规律、主要话题、社交互动情况。

### 场景 C：用户说"搜下朋友圈关于XX的内容"

```bash
wechat sns search "关键词"
```

汇总搜索结果，按相关性排序，提炼核心观点。

### 场景 D：用户说"谁给我点赞了" / "朋友圈通知"

```bash
wechat sns notify
```

### 场景 E：用户说"导出朋友圈"

```bash
wechat sns 7 --all --export ~/Downloads/moments.md
```

---

## HTML 报告生成规范

### 触发条件

用户说"做成HTML"、"生成报告"、"朋友圈报告"、"做个网页版"、"长图"

### 制作标准

1. **暗色主题** — 背景 `#0f0f13`，卡片 `#1a1a24`，紫色系强调色
2. **结构完整** — Hero 概览 → 目录导航 → 分类板块 → 互动通知 → 行动建议
3. **详细不省略** — 每条值得关注的动态都要有独立卡片，附完整文案和洞察
4. **视觉精美** — 渐变头像、彩色标签、洞察框、交互表格
5. **下载功能（必须有！）** — 底部固定栏含"下载长图"+"下载 HTML"两个按钮

### 下载长图实现（已验证的方案，不可简化）

```html
<!-- head 中引入 -->
<script src="https://html2canvas.hertzen.com/dist/html2canvas.min.js"></script>
```

```html
<!-- body 底部：下载栏 -->
<div class="download-bar" id="downloadBar">
  <button class="dl-btn dl-btn-primary" id="btnImage" onclick="downloadImage()">下载长图</button>
  <button class="dl-btn dl-btn-secondary" onclick="downloadHTML()">下载 HTML</button>
</div>
```

```javascript
async function downloadImage() {
  var btn = document.getElementById('btnImage');
  var bar = document.getElementById('downloadBar');
  var originalText = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = '生成中...';

  // 1. 注入 capture-fix 强制所有动画元素可见
  var style = document.createElement('style');
  style.id = 'capture-fix';
  style.textContent = [
    '.animate-in,.delay-1,.delay-2,.delay-3,.delay-4,.delay-5',
    '{animation:none!important;opacity:1!important;transform:none!important}',
    '.section{opacity:1!important;transform:none!important}',
    '.hero::before{animation:none!important}',
    '.card:hover{transform:none!important}'
  ].join('');
  document.head.appendChild(style);

  // 2. 隐藏下载栏
  bar.style.display = 'none';

  // 3. 等两帧（一帧不够！）
  await new Promise(function(r) {
    requestAnimationFrame(function() { requestAnimationFrame(r); });
  });

  // 4. 截图
  try {
    var canvas = await html2canvas(document.body, {
      scale: 2, useCORS: true,
      backgroundColor: '#0f0f13', logging: false
    });
    var link = document.createElement('a');
    link.download = '文件名.png';
    link.href = canvas.toDataURL('image/png');
    link.click();
  } catch (err) { alert('截图失败: ' + err.message); }

  // 5. 恢复
  document.getElementById('capture-fix').remove();
  bar.style.display = '';
  btn.disabled = false;
  btn.innerHTML = originalText;
}

function downloadHTML() {
  var blob = new Blob(['<!DOCTYPE html>\n' + document.documentElement.outerHTML],
    { type: 'text/html;charset=utf-8' });
  var a = Object.assign(document.createElement('a'),
    { href: URL.createObjectURL(blob), download: '文件名.html' });
  a.click();
  URL.revokeObjectURL(a.href);
}
```

### 下载栏 CSS（暗色主题适配）

```css
.download-bar {
  position: fixed; bottom: 0; left: 0; right: 0;
  background: rgba(15,15,19,.92);
  backdrop-filter: blur(16px) saturate(180%);
  padding: 14px 20px;
  display: flex; justify-content: center; gap: 12px;
  box-shadow: 0 -4px 24px rgba(0,0,0,.3);
  z-index: 100;
  border-top: 1px solid #2a2a3a;
}
.dl-btn {
  padding: 12px 28px; border: none; border-radius: 12px;
  font-size: 14px; font-weight: 700; cursor: pointer;
  display: inline-flex; align-items: center; gap: 8px;
  transition: all .2s; color: #fff;
}
.dl-btn-primary { background: #6c5ce7; }
.dl-btn-secondary { background: #2a2a3a; }
.dl-btn:disabled { opacity: .6; cursor: not-allowed; }
@media print { .download-bar { display: none !important; } }
```

### HTML 报告内容结构

```
1. Hero 区
   - 标题：朋友圈情报日报
   - 日期 + 描述
   - 统计数字（动态总数、今日发布、板块数、互动数）

2. 目录导航
   - 可点击跳转各板块

3. 分类板块（每个板块）
   - 板块标题 + 图标 + 描述
   - 动态卡片（每条包含）：
     - 头像（首字渐变色圆形）
     - 发布者 + 时间
     - 完整文案（不截断）
     - 媒体标签（图片x3、视频15秒 等）
     - 位置信息
     - 点赞/评论
     - 彩色标签（🔥高关注、AI工具、本地 等）
     - 洞察分析框（紫色渐变背景，解释为什么重要）

4. 互动通知表格
   - 时间、谁、动作、内容

5. 行动建议
   - 编号 + 优先级标签（高/中）
   - 具体可执行的建议

6. Footer
   - 技能署名 + 数据范围 + 动态总数
```

### 页面底部留白

container 的 `padding-bottom` 至少 100px，确保最后的内容不被下载栏遮挡。

---

## Gotchas

1. **密钥管理复用 wechat-db** — 朋友圈数据在 `sns/sns.db`，密钥由 wechat-db 统一管理。如果报"密钥失效"，运行 `wechat keys` 刷新。
2. **微信更新后需要重签名** — 同 wechat-db，`codesign --force --deep --sign - /Applications/微信.app`。
3. **XML 解析容错** — 朋友圈内容存储为 XML，解析失败时会用正则降级提取 `contentDesc`，不会直接报错。
4. **内容类型映射不完整** — 目前已知类型：1=文字、2=图片、3=链接、15=小视频、28=视频号、6=文件。遇到未知类型会显示"类型N"。
5. **图片不显示时长** — 图片类型不显示 `(0秒)`，只有视频才显示时长。
6. **搜索精度** — `search` 在 SQL 层用 `LIKE` 匹配 `<contentDesc>` 标签内容，已足够精准。
7. **SnsTimeLine 没有独立时间列** — 时间信息在 XML 的 `createTime` 字段中，`tid` 降序即时间降序。代码使用 `time_boundary` 机制扫描到时间边界自动停止，确保不遗漏。
8. **联系人缺失** — 如果联系人库中找不到 wxid 对应的昵称，会显示"未知用户"。
9. **导出路径** — `--export` 支持 `~` 展开，建议导出到 `~/Downloads/`。
10. **`--all` 模式数据量可能很大** — 2天可能 300+ 条，7天可能 1000+ 条。分析时先用 `--compact` 快速扫描，再对重要内容深入解读。
11. **HTML 报告必须有下载功能** — 每次生成 HTML 必须包含下载长图 + 下载 HTML 按钮。不要省略 `#capture-fix` 逻辑，否则动画元素在长图中会消失。
12. **`requestAnimationFrame` 必须两帧** — html2canvas 截图前等一帧不够让 `!important` 样式生效，必须嵌套两帧。
13. **分析不要过度精简** — 用户明确要求"详细""不遗漏"。宁可多写几段洞察，也不要把重要信息一笔带过。每个值得关注的动态都应该有独立的分析。
14. **广告判定要保守** — 只过滤确定是广告的（无内容纯刷屏、统一模板群发），有实际观点内容的营销人员帖子要保留。
15. **HTML 报告保存位置** — `~/Downloads/moments-report-{日期}.html`，生成后自动用 `open` 命令打开浏览器预览。
