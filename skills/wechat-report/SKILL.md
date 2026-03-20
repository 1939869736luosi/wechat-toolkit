---
name: wechat-report
description: |
  微信群聊 HTML 报告生成。当用户说"生成报告"、"做成HTML"、"做个网页版"、
  "发给老板看"、"群聊报告"、"微信报告"、"wechat report"、"漂亮的总结页面"、
  "网页版总结"、"导出报告"时触发。配合 wechat-db 技能使用。
user-invocable: true
---

# WeChat Report - 微信群聊 HTML 报告生成

## 核心能力

将 wechat-db 提取的群聊数据，通过 HTML 模板生成美观的可视化报告页面。

## 工作流程

```
1. 确保已有群聊总结数据（来自 wechat-db 或用户提供）
2. 读取模板 → templates/group-summary.html
3. 根据实际数据填充模板中的占位符区域
4. 输出 HTML 到 ~/Downloads/{群名}-{天数}天总结.html
5. 自动用浏览器打开预览
```

## 模板使用方法

**模板位置**: `templates/group-summary.html`

模板采用占位符标记，Claude 读取后根据实际数据替换：

- `{{TITLE}}` — 群名
- `{{DATE_RANGE}}` — 日期范围（如 "2026.02.18 — 2026.03.20"）
- `{{REPORT_DESC}}` — 报告描述（如 "近30天群聊内容深度总结"）
- `{{STAT_MESSAGES}}` / `{{STAT_DAYS}}` / `{{STAT_MEMBERS}}` / `{{STAT_TOPICS}}` — 统计数字
- `{{NAV_PILLS}}` — 导航胶囊 HTML（根据话题动态生成）
- `{{SUMMARY_TEXT}}` — 核心摘要段落
- `{{CHART_DATA}}` — 活跃度图表的 JS 数据数组
- `{{CHART_LABELS}}` — 图表日期标签
- `{{SECTIONS}}` — 话题板块 HTML（最核心的内容区域）
- `{{TODO_LIST}}` — 待办事项 HTML
- `{{PEOPLE_GRID}}` — 关键人物卡片 HTML
- `{{REPORT_DATE}}` — 报告生成日期
- `{{FILE_NAME}}` — 下载文件名（用于下载按钮）

## 数据结构规范

Claude 分析群聊后，按此结构组织数据再填充模板：

```json
{
  "title": "群名",
  "dateRange": "2026.02.18 — 2026.03.20",
  "reportDesc": "近30天群聊内容深度总结",
  "stats": { "messages": 180, "days": 30, "members": 9, "topics": 5 },
  "summary": "一句话核心摘要（支持 <strong> 加粗关键词）",
  "navItems": [
    { "id": "supply", "icon": "📦", "label": "食材供应" }
  ],
  "chartData": [
    { "d": "2/18", "v": 7 },
    { "d": "2/19", "v": 6 }
  ],
  "sections": [
    {
      "id": "supply",
      "icon": "📦",
      "iconBg": "#fef2f2",
      "title": "食材供应与调配",
      "count": 4,
      "highlight": null,
      "topics": [
        {
          "tag": "断货应急",
          "tagColor": "red",
          "title": "三角肉断货与替代方案",
          "content": "HTML 内容（支持 timeline/list/blockquote）"
        }
      ]
    }
  ],
  "todos": [
    { "text": "黑胡椒碎规格确认", "status": "pending", "detail": "详细说明" },
    { "text": "三角肉恢复供货", "status": "done", "detail": "3/19 已到货" }
  ],
  "people": [
    {
      "name": "丹姐",
      "initial": "丹",
      "color": "#dc2626,#b91c1c",
      "role": "管理 · 统筹",
      "roleColor": "var(--red)",
      "desc": "全局调度、品控要求..."
    }
  ]
}
```

## 内容生成要点

### Section 内容类型

每个 topic 的 content 可灵活使用以下 HTML 结构：

1. **时间线**（适合有发展过程的话题）：
```html
<div class="timeline">
  <div class="tl-item">
    <div class="tl-date">3月9日</div>
    <div class="tl-text">具体内容</div>
  </div>
</div>
```

2. **列表**（适合多条并列信息）：
```html
<ul>
  <li><strong>项目</strong>：说明</li>
</ul>
```

3. **引用**（适合原话引用）：
```html
<blockquote>"原话内容" — 发言人</blockquote>
```

4. **段落**（适合简单描述）：
```html
<p>描述内容。<em>重点强调</em></p>
```

### Tag 颜色选择

| 颜色 | class | 适用场景 |
|------|-------|---------|
| 红色 | tag-red | 紧急/断货/预警 |
| 橙色 | tag-orange | 注意/品质/调整 |
| 绿色 | tag-green | 已解决/已完成 |
| 蓝色 | tag-blue | 日常/新制度 |
| 紫色 | tag-purple | 新品/特别 |

### 人物头像颜色

根据角色分配渐变色：管理红色、运营橙色、厨房绿色、采购蓝色、前厅紫色。

## 下载功能

模板内置两个下载按钮：
1. **下载长图** — 使用 html2canvas 截取整页为 2x 分辨率 PNG
2. **下载 HTML** — 保存完整 HTML 文件

### 下载长图的关键实现（已踩坑验证）

模板使用 CSS 动画 `animate-in`（`@keyframes fadeUp`，起始帧 `opacity:0`）做入场效果，
同时 IntersectionObserver 给 `.section` 元素设置了 `opacity:0` 的内联样式。
**html2canvas 截图时会抓到这些透明状态**，导致 Hero 标题、统计卡片、导航、摘要、活跃度图表全部丢失。

模板中的 `downloadImage()` 已内置修复逻辑，**不要删除或简化这段代码**：

```javascript
// 截图前：动态注入 CSS 强制所有元素可见
var style = document.createElement('style');
style.id = 'capture-fix';
style.textContent = [
  '.animate-in,.delay-1,.delay-2,.delay-3,.delay-4,.delay-5',
  '{animation:none!important;opacity:1!important;transform:none!important}',
  '.section{opacity:1!important;transform:none!important}'
].join('');
document.head.appendChild(style);

// 等两帧让样式生效（一帧不够，必须两帧）
await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));

// 截图...

// 截图后：移除临时 CSS，页面恢复动画效果
document.getElementById('capture-fix').remove();
```

完整的截图前准备清单（`downloadImage` 函数中按顺序执行）：
1. 禁用按钮 + 显示 loading 状态（防重复点击）
2. 展开所有折叠的 `.section.collapsed`
3. 注入 `#capture-fix` 样式表覆盖所有动画
4. 隐藏下载栏 `bar.style.display = 'none'`
5. 等两帧 `requestAnimationFrame` 让样式生效
6. 执行 `html2canvas(document.body, { scale: 2 })`
7. 截图完成后：移除临时样式 → 恢复下载栏 → 恢复按钮

## 输出规范

- 文件名格式：`{群名}-{天数}天总结.html`
- 保存位置：`~/Downloads/`
- 生成后自动打开：`open ~/Downloads/xxx.html`

## Gotchas

1. **不要修改模板的 CSS/JS** — 只替换内容占位符，样式和交互逻辑保持不变
2. **绝对不要删除 `downloadImage` 中的 `#capture-fix` 逻辑** — 这是经过实际验证的 html2canvas 兼容修复。删掉会导致长图缺失 Hero 区和图表等动画元素（已踩过坑）
3. **图表数据要真实** — chartData 必须基于实际消息分布，不要编造
4. **Section 数量灵活** — 不强制 5 个话题，根据实际内容增减（2-8 个合理）
5. **长内容用折叠** — 模板的 section 默认支持折叠，内容多不怕
6. **html2canvas CDN** — 模板已内联引用（`<script src="https://html2canvas.hertzen.com/dist/html2canvas.min.js">`），不需要额外安装
7. **移动端适配** — 模板已包含响应式 CSS，无需额外处理
8. **配合 wechat-db 使用** — 本技能不拉取数据，只负责渲染。数据来源是 wechat-db
9. **如果新增 CSS 动画类** — 必须同步更新 `downloadImage` 中 `#capture-fix` 的选择器列表，否则新动画元素也会在长图中消失
10. **`requestAnimationFrame` 必须两帧** — 一帧不够让 `!important` 样式覆盖生效，html2canvas 仍会抓到旧状态
