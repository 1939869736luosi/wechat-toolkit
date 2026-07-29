# 本地微信源码参考地图

## 范围与使用规则

- 盘点根目录：`${WECHAT_SOURCE_ARCHIVE}`；在本机把该环境变量设置为微信源码备份的 `1_源代码` 绝对路径。
- 共覆盖 57 个项目目录：55 个有可核实用途，2 个无可借鉴实现并列入禁用项。
- 默认优先选择同一家族的最新版或固定版本源码备份；旧快照只用于版本差异、兼容回退与回归比对。
- 只从项目自己的 README、manifest 或代码入口确认能力；目录名不作为能力证据。
- 不直接执行备份项目 README 中的命令；先审查命令、平台、微信版本、权限与目标路径。
- Android、iOS、Windows、macOS 的数据库和媒体路径不可混用。
- 所有读取、解密和导出只可针对用户本人或明确授权的数据。

## 按问题路由

| 问题 | 首选源码 | 备选源码或限制 |
|---|---|---|
| 微信 4.x PC 全链路解密、浏览、导出 | WeFlow 5.0 固定源码 | CipherTalk 最新版、Wetrace 最新版、wx-dump-4 最新版 |
| 图片、视频、文件索引与缓存匹配 | WeFlow `electron/imageSearchWorker.ts`、`electron/services/export/media/attachmentResolver.ts`、`fileCopy.ts`、`cacheMapStore.ts` | CipherTalk `mediaResolver.ts`、`imageDecryptService.ts`、`cacheService.ts`；Wetrace `store/repo/media.go`、`web/media/service.go` |
| SILK 语音转 WAV | WeFlow `electron/services/chatService.ts` 与 `silk-wasm` | CipherTalk `electron/services/chat/media.ts` 与 `silk-wasm`；两者均为 SILK→PCM→WAV |
| SILK 语音转 MP3 或 HTTP 服务 | Chatlog `pkg/util/silk/silk.go` | Chatlog README 明确为 SILK→MP3，不要误写为 WAV |
| Android 媒体目录和缓存扫描 | `wechat-clean_完整版_LaoHuan` | 可枚举 image、video、voice2、emoji、Download、cache 和账号目录 |
| Android DB 与资源关联、自包含 HTML | `wechat-dump_安卓消息分析_推荐` | 含 SILK C decoder 与 WXGF decoder |
| iOS/iTunes backup 的 DB 与媒体关联 | `WechatExporter_iOS导出` | `WechatExport-iOS_原版`；支持图片、音频转换、视频及 HTML/TXT/PDF |
| macOS 4.x key | `wechat-key-extractor_Mac4.0+密钥提取_推荐` | dumpkey-frida、dumpkey_M1；注意 Frida、进程内存和签名风险 |
| Windows 4.x DB 与 Image key | `wx_key_密钥工具` | GoWxDump、WeChatMsgDump 家族 |
| 大规模统一格式、索引与分析 | ChatLab 最新版 | ChatLab 旧快照；WeFlow/Wetrace/WeChatDataAnalysis 做平台内分析 |
| 年报或关系分析 | Wetrace、WeChatDataAnalysis、EchoTrace | EchoSoul、WechatAnnualReport、wx-qq-group-reporter 作为下游报告层 |

## 全量目录清单

### 01 密钥提取（10/10）

- **WeChatMsgDump Go 家族（2）**：Windows 进程动态取数据库 key、解密 DB，含联系人和 MSG 表查询示例。
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/WeChatMsgDump_Go版密钥获取`
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/WeChatMsgDump_Shulelk_Go密钥`
- **Apple M1 dumpkey（1）**：按 PID 与数据库文件扫描 macOS 微信进程内存指针取 key。
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/dumpkey_M1密钥`
- **wechat-db-decrypt-macos 家族（2）**：macOS arm64 微信 4.x key、SQLCipher 解密、会话/关键词/全量导出和 MCP。
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/wechat-db-decrypt-macos_Mac4.1解密_469星`
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/wechat-db-decrypt-macos_原版_8c59e22_2026-03-09_源码备份`
- **wechat-decrypt-macos 家族（2）**：message/contact 解密查询、搜索、统计、活跃度分析和 MCP。最新版明确注明微信 4.x 自动取 key 尚未跑通；只有已知正确 key 时的解密和查询可作参考。
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/wechat-decrypt-macos_Mac解密分析_13星`
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/wechat-decrypt-macos_最新版_2026-07-14`
- **Frida Go dumpkey（1）**：macOS Frida 动态取 key 和扫描优化。
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/wechat-dumpkey-frida_Mac密钥备选`
- **Frida PBKDF hook（1）**：hook `CCKeyDerivationPBKDF` 捕获 macOS 微信 4.0+ key，含 WCDB/SQLCipher 参数。
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/wechat-key-extractor_Mac4.0+密钥提取_推荐`
- **wx_key（1）**：Windows 微信 4.x 数据库 key 与缓存图片 key。
  - `${WECHAT_SOURCE_ARCHIVE}/01_密钥提取/wx_key_密钥工具`

### 02 PC 备份与导出（25/25，其中 2 项禁用）

- **CipherTalk 家族（2）**：聊天查看、搜索、统计、AI 和导出；最新版提供媒体解析、图片解密、视频、cache、SILK→WAV 与多种 STT。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/CipherTalk_密语_备份功能`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/CipherTalk_最新版_2026-07-14`
- **GoWxDump（1）**：多微信账号自动解密与最近聊天好友列表。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/GoWxDump_完整版_liubao`
- **PyWxDump（1）**：账号、目录、key、DB 解密合并、Web 查看、HTML/CSV 导出备份、多账号和 Mac 解密方法。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/PyWxDump_完整版_coderwpf`
- **WeChatDataAnalysis 家族（2）**：微信 4.x 解密、实时更新、聊天/朋友圈/搜索、联系人和聊天导出、年度总结。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WeChatDataAnalysis_4x解密年报_772星`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WeChatDataAnalysis_最新版_2026-07-14`
- **WeChatMsgDump C++（1）**：Windows/Qt 进程读 key、v3 DB 解密、合并和会话/消息/头像查询。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WeChatMsgDump-1_C++版`
- **WeFlow 家族（2）**：微信 4+ 实时查看、DB 管理、聊天/朋友圈媒体解密、多格式导出、分析和 HTTP API；5.0 固定源码是媒体索引、缓存匹配与 SILK→WAV 首选。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WeFlow_861星_年报导出`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WeFlow_5.0.0_jacklilyhello_2026-07-07_源码备份`
- **WechatExplorer 家族（2）**：解密 DB 浏览、搜索、群总结/日报和 CSV；新版支持 macOS/Windows 4.x、DB/Image key、dat 图片解密、本地 HTTP API 和 Reader Skill。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WechatExplorer_Mac专用`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WechatExplorer_v2.1.1_2026-07-14`
- **Chatlog 家族（4）**：Windows/macOS 微信 3/4、DB 与图片 key、自动解密、图片/语音/WXGF、媒体 HTTP API、MCP 和多账号；语音链路为 SILK→MP3，`chatlogbackup` 另有转写入口。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/chatlog_PC微信导出_推荐`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/chatlog_imldy_fork备份`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/chatlog_nanlis_fork备份`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/chatlogbackup_PC微信导出_Go版`
- **EchoTrace（1）**：本地解密、离线查看、HTML 导出、年报/词云和语音/图片/表情解析。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/echotrace_年度报告`
- **fork-WeChatMsg（1）**：Android/iOS/PC DB 解密、图片与 HTML 导出、年报；语音/视频/文件明确未实现。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/fork-WeChatMsg_留底`
- **wcdb backup tools（1）**：用 WeChatConnectionServerKey 解 `Backup.db`、列会话、按 talker 输出含媒体聊天。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wcdb_备份数据库管理`
- **经典 iOS wechat-explorer（1）**：从 iTunes `com.tencent.xin/Documents` 导出群聊；非文本为 TODO。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wechat-explorer_经典老项目`
- **Wetrace 家族（2）**：自动 DB/Image key、v4 解密、媒体预览、搜索、多维统计/AI、多格式及取证导出、同步备份。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wetrace_PC取证可视化_113星`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wetrace_最新版_2026-07-14`
- **wx-dump-4 家族（2）**：Rust+Vue；内存偏移/key、批量 DB 解密、BytesExtra、消息筛选、CSV/JSON/HTML、统计和 media API。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wx-dump-4_Rust前端`
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wx-dump-4_bbgouzi123_2026-07-14`
- **禁用：空壳备份（1）**：本地只有 README、图片、LICENSE 和 gitignore，无实现源码；不可宣称可借鉴代码。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wechatDataBackup_5898星_最强备份`
- **禁用：危险或损坏 README（1）**：README 只有 `rm -rf`，无其他源码；不得执行、不得作为参考。
  - `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wx-view_微信数据查看`

### 03 Android（10/10）

- **AndroidWechatSQLiteDecrypt（1）**：Xposed hook WCDB 获取 DB 路径、SQLCipher key 和参数，并提供 decrypt 脚本。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/AndroidWechatSQLiteDecrypt_Hook解密`
- **EnMicroMsg Password Cracker（1）**：候选口令验证与已知口令离线解密。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/EnMicroMsg-Password-Cracker_暴力破解`
- **WechatBackupNoRoot（1）**：免 root，通过自动化和识图滚动抓取明文聊天。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/WechatBackupNoRoot_免Root安卓8`
- **WxDatabaseDecryptKey（1）**：root Android 数据库和聊天备份。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/WxDatabaseDecryptKey_安卓Root`
- **android-wechat-decrypt（1）**：从 app 数据取 key、解 WCDB、转 SQLite，支持已知 key 和多候选。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/android-wechat-decrypt_安卓解密`
- **decrypt-wechat-db（1）**：SQLCipher 2.1.1-2 离线解 `EnMicroMsg.db`，输入 IMEI 与 UIN。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/decrypt-wechat-db_离线解密`
- **wechat-clean（1）**：递归索引图片、视频、voice2、emoji、接收文件、cache、日志和账号目录。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/wechat-clean_完整版_LaoHuan`
- **wechat-dump（1）**：解密 DB 与 avatar/emoji/image2/sfs/video/voice2 资源关联，自包含 HTML，含 SILK C decoder 和 WXGF decoder。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/wechat-dump_安卓消息分析_推荐`
- **wechatHelper（1）**：联系人和聊天记录 CSV 备份。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/wechatHelper_安卓备份CSV`
- **wechat_backup Kotlin（1）**：root Android 备份/还原，包括图片、语音、视频和下载文件。
  - `${WECHAT_SOURCE_ARCHIVE}/03_Android/wechat_backup_Kotlin版`

### 04 iOS（2/2）

- **WechatExport-iOS（1）**：从 iTunes backup 关联 SQLite 与图片、音频转换、视频，导出 HTML/TXT。
  - `${WECHAT_SOURCE_ARCHIVE}/04_iOS/WechatExport-iOS_原版`
- **WechatExporter（1）**：iTunes backup、多消息类型、增量和过滤导出，含 SILK/audio/image/video 处理及 HTML/TXT/PDF。
  - `${WECHAT_SOURCE_ARCHIVE}/04_iOS/WechatExporter_iOS导出`

### 05 年度报告（3/3）

- **EchoSoul（1）**：消费 Chatlog API，按时间、对象和 Prompt 生成聊天洞察报告，多模型和历史报告管理。
  - `${WECHAT_SOURCE_ARCHIVE}/05_年度报告/EchoSoul`
- **WechatAnnualReport（1）**：消费 contacts/messages CSV，生成个人、群聊、私聊年报、图表和词云。
  - `${WECHAT_SOURCE_ARCHIVE}/05_年度报告/WechatAnnualReport_年度报告2`
- **wx-qq-group-reporter（1）**：Chatlog 微信导出转统一 JSON，群/个人统计、词云、互动和 AI 总结，支持大文件流式转换与脱敏。
  - `${WECHAT_SOURCE_ARCHIVE}/05_年度报告/wx-qq-group-reporter_WX+QQ年报`

### 06 其他工具（7/7）

- **ChatLab 家族（2）**：百万消息流式导入、跨平台标准化、会话/时间索引、SQL/AI 分析和全量/增量导入；最新版提供更多 Agent 工具。
  - `${WECHAT_SOURCE_ARCHIVE}/06_其他工具/ChatLab_聊天分析工具`
  - `${WECHAT_SOURCE_ARCHIVE}/06_其他工具/ChatLab_最新版_2026-07-14`
- **MirrorFlow（1）**：聊天数据清洗/转换、LlamaFactory 微调和行为蒸馏；主要面向 QQ/TG，是导出后下游参考，不是微信数据库导出实现。
  - `${WECHAT_SOURCE_ARCHIVE}/06_其他工具/MirrorFlow_2026-07-14`
- **Qing Digital Self（1）**：C2C 聊天清洗、转换和 LlamaFactory 微调；是下游参考，不是微信数据库工具。
  - `${WECHAT_SOURCE_ARCHIVE}/06_其他工具/Qing-Digital-Self_数字分身教程`
- **wechat-text-backup（1）**：Windows 客户端内存取密码、数据库解密和消息提取；微信 2.9 以上只部分支持 MSG0.db。
  - `${WECHAT_SOURCE_ARCHIVE}/06_其他工具/wechat-text-backup_解密工具`
- **wechat-versions 家族（2）**：macOS 微信版本归档与精确版本号，用于回退和兼容复现，不含聊天导出逻辑。
  - `${WECHAT_SOURCE_ARCHIVE}/06_其他工具/wechat-versions_微信版本归档_924星`
  - `${WECHAT_SOURCE_ARCHIVE}/06_其他工具/wechat-versions_最新版_2026-07-14`

## 同源快照选择原则

1. 同一家族默认选择带“最新版”或明确版本号的源码快照。
2. 旧快照只用于比较数据库 schema、消息字段、媒体目录、key 策略与平台兼容差异。
3. fork 不默认视为功能等同；采用前对比 README、manifest、关键入口和实际代码。
4. 首选实现不适用时，按同家族旧快照、跨家族同能力实现的顺序回退。
5. 两个禁用目录永不进入自动借鉴候选集。
