# 本地媒体导出

## 目标

按任意单个、多个或全部私聊/群聊读取微信 4.x 消息分片，只在本机完成媒体索引解析、缓存匹配、复制、语音转换和核验。单目标输出 `manifest.json`、`summary.json`、`README.md` 以及分类目录；批量目标额外输出 `batch-summary.json`。

## 原子能力

```bash
# 全量导出；默认同时将 SILK 转成 WAV
python3 skills/wechat-db/scripts/export_local_media.py \
  --contact "联系人备注或昵称" --export \
  --output "/绝对路径/微信导出/联系人-本地媒体"

# 多联系人和群聊；--contact 与 --group 均可重复
python3 skills/wechat-db/scripts/export_local_media.py \
  --contact "联系人A" --contact "联系人B" --group "群聊名称" --export

# 批量范围三选一
python3 skills/wechat-db/scripts/export_local_media.py --all-private-chats --export
python3 skills/wechat-db/scripts/export_local_media.py --all-groups --export
python3 skills/wechat-db/scripts/export_local_media.py --all-chats --export

# 只统计，不创建媒体导出目录
python3 skills/wechat-db/scripts/export_local_media.py \
  --contact "联系人备注或昵称" --stats

# 独立转换已有 SILK
node skills/wechat-db/scripts/convert_silk_to_wav.js \
  "/绝对路径/语音-SILK原始缓存" \
  "/绝对路径/语音-WAV可播放"
```

`export_local_media.py` 复用 toolkit 的密钥缓存与 SQLCipher 查询层，不打印数据库密钥或会话内部 ID。命名目标必须精确命中一个备注/昵称/wxid 或群名/chatroom id，避免导错对象；批量选择器只纳入具有本地消息表的会话。独立安装 Skill 时如未自动找到完整 toolkit，设置 `WECHAT_TOOLKIT_ROOT` 指向含 `src/wechat_keys.py` 的目录。

媒体脚本不自行刷新密钥。缓存缺失或失效时，先解释进程内存读取风险并取得对刷新动作的明确授权，再用完整 toolkit 的 `wechat keys` 刷新；此动作会读取微信进程并写入密钥/表映射缓存。`--stats` 不创建媒体导出目录，但查询层仍可能写本地日志或更新 `table_map_cache.json`。

批量导出使用新的空输出目录。它不是事务：单个会话失败后会继续其他会话并最终返回非零退出码，目录中可能同时存在成功结果和部分失败残留。必须核验根目录 `batch-summary.json` 的 `failed`、`results` 和各会话的 `summary.json`。

## 本地源码借鉴地图

下面列的是当前导出器最直接的优先实现。遇到版本、密钥、数据库、媒体、缓存、导出或分析问题时，必须继续读取 `local-source-map.md`；那里覆盖本机备份根目录下全部 57 个项目，而不是只有下列已用项目。

公开仓库版使用 `${WECHAT_SOURCE_ARCHIVE}` 表示本机微信源码备份的 `1_源代码` 根目录；本地归档版可保留实际绝对路径。

### Chatlog：消息与 hardlink 主结构

根目录：

`${WECHAT_SOURCE_ARCHIVE}/02_PC备份/chatlog_imldy_fork备份/`

优先查看：

- `internal/model/wxproto/packedinfo.proto`：`packed_info_data` 中图片、视频 MD5 字段。
- `internal/model/message_v4.go`：V4 消息包装、图片/视频相对路径和语音 `server_id`。
- `internal/wechatdb/datasource/v4/datasource.go`：`image_hardlink_info_v4`、`video_hardlink_info_v4`、`file_hardlink_info_v4`、`VoiceInfo` 查询。
- `internal/model/media_v4.go`：hardlink 的 `dir1/dir2/file_name` 到真实缓存路径的映射。
- `pkg/util/silk/silk.go`：SILK 解码与音频转换的参考实现。

### Wetrace：V4 交叉核验与图片格式

根目录：

`${WECHAT_SOURCE_ARCHIVE}/02_PC备份/wetrace_最新版_2026-07-14/`

优先查看：

- `store/repo/message.go`：跨 message 分片查询和 `Name2Id` 关联。
- `internal/model/message_v4.go`：`message_content`、`compress_content`、`packed_info_data` 的 V4 处理。
- `internal/model/media_v4.go`：图片、视频、文件缓存路径。
- `pkg/util/data2img/dat2img.go`：V3 XOR、V4 V1/V2 图片封装与解码边界。
- `pkg/util/silk/silk.go`：SILK→MP3 参考。

### WeFlow：本机 SILK-WASM 运行时

已安装运行时：

- `/Applications/WeFlow.app/Contents/Resources/app.asar.unpacked/node_modules/silk-wasm/lib/index.cjs`
- `/Applications/WeFlow.app/Contents/Resources/app.asar.unpacked/node_modules/silk-wasm/lib/silk.wasm`

源码备份：

`${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WeFlow_5.0.0_jacklilyhello_2026-07-07_源码备份/`

`convert_silk_to_wav.js` 优先复用 WeFlow 已安装的 `silk-wasm`，也允许通过 `SILK_WASM_PATH` 指定本机模块；不自动下载依赖。

### 次级交叉参考

- EchoTrace：
  `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/echotrace_年度报告/`
- WeChatDataAnalysis：
  `${WECHAT_SOURCE_ARCHIVE}/02_PC备份/WeChatDataAnalysis_最新版_2026-07-14/`

只用它们交叉确认 V4 图片和媒体解析。默认禁止启用其中的远程补图、CDN 回源或第三方密钥接口。

## 数据边界

- `local_type=3`：图片；用 packed protobuf MD5 和 image hardlink 匹配。
- `local_type=34`：语音；用消息 `server_id` 关联 `message/media_0.db::VoiceInfo.svr_id`。
- `local_type=43`：视频；用 packed protobuf MD5 和 video hardlink 匹配。
- `local_type=(6<<32)|49`：文件；解压 XML 后取 MD5，再与 file hardlink 匹配。
- 表情 `local_type=47` 默认不在本原子能力范围内。

只报告本机实际存在的缓存。视频只有缩略图、文件索引存在但文件消失、图片仅剩 V2 加密缓存都必须单独计数。

WAV 的 `validated` 只验证 RIFF/WAVE 结构与长度字段，不等于人工听取或语义正确；始终同时报告 `voice_wav.failed`。未安装 Pillow 时不会执行完整图片解码验证，MP4 可用性也不能只凭扩展名宣称。

## 安全边界

1. 默认全程本地，不上传聊天、密钥、wxid、MD5 或媒体。
2. 不自动运行远程补图或第三方密钥服务。
3. 不自动改签微信，不关闭 SIP。
4. V2 图片进程内存 AES 扫描属于敏感密钥提取。必须先解释风险并取得用户对该精确动作的明确授权；随后才可同时传入 `--decode-exported-images`、`--wechat-pid` 和 `--allow-process-memory-secret-scan`。
5. 导出目录可能包含高度敏感的私聊内容；不要自动提交 Git、同步网盘或发往外部服务。
