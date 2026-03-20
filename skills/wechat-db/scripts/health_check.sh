#!/bin/bash
# WeChat DB 健康检查脚本

# 自动检测 toolkit 目录
TOOLKIT_DIR="$(cd "$(dirname "$0")/../../../src" 2>/dev/null && pwd)"
if [ -z "$TOOLKIT_DIR" ] || [ ! -d "$TOOLKIT_DIR" ]; then
    # 回退：尝试从 wechat 命令推断
    WECHAT_CMD="$(which wechat 2>/dev/null || echo "$HOME/bin/wechat")"
    if [ -L "$WECHAT_CMD" ]; then
        TOOLKIT_DIR="$(dirname "$(readlink "$WECHAT_CMD")")"
    fi
fi

# 数据目录：优先 Claude Code，回退到 ~/.wechat-toolkit
if [ -d "$HOME/.claude/skill-data/wechat-db" ]; then
    DATA_DIR="$HOME/.claude/skill-data/wechat-db"
else
    DATA_DIR="${WECHAT_TOOLKIT_DATA:-$HOME/.wechat-toolkit}"
fi

echo "=== WeChat DB 健康检查 ==="
echo ""

# 1. 微信进程
echo -n "微信进程:       "
if pgrep -x WeChat > /dev/null 2>&1; then
    echo "OK - 运行中 (PID: $(pgrep -x WeChat | head -1))"
else
    echo "FAIL - 未运行"
fi

# 2. scan_keys 可用性
echo -n "scan_keys:      "
if [ -n "$TOOLKIT_DIR" ] && [ -x "$TOOLKIT_DIR/scan_keys" ]; then
    echo "OK - 可用 ($TOOLKIT_DIR/scan_keys)"
else
    echo "FAIL - 不可用或无执行权限"
fi

# 3. sqlcipher
echo -n "sqlcipher:      "
if [ -x /opt/homebrew/opt/sqlcipher/bin/sqlcipher ]; then
    echo "OK - 已安装"
else
    echo "FAIL - 未安装 (brew install sqlcipher)"
fi

# 4. wechat 命令
echo -n "wechat 命令:    "
if [ -x ~/bin/wechat ]; then
    echo "OK - ~/bin/wechat"
elif command -v wechat > /dev/null 2>&1; then
    echo "OK - $(which wechat)"
else
    echo "WARN - 未找到全局命令"
fi

# 5. 密钥缓存
echo -n "密钥缓存:       "
CACHE="$DATA_DIR/keys_cache.json"
if [ -f "$CACHE" ]; then
    COUNT=$(python3 -c "import json; print(len(json.load(open('$CACHE'))))" 2>/dev/null)
    echo "OK - ${COUNT:-0} 个密钥"
else
    echo "WARN - 无缓存（首次使用时自动创建）"
fi

# 6. 配置文件
echo -n "配置文件:       "
CONFIG="$DATA_DIR/config.json"
if [ -f "$CONFIG" ]; then
    GROUPS=$(python3 -c "import json; print(len(json.load(open('$CONFIG')).get('important_groups',[])))" 2>/dev/null)
    WXID=$(python3 -c "import json; print(json.load(open('$CONFIG')).get('wxid',''))" 2>/dev/null)
    echo "OK - ${GROUPS:-0} 个重要群, wxid=${WXID:-'(自动检测)'}"
else
    echo "WARN - 不存在（首次使用时自动创建）"
fi

# 7. DB 目录
echo -n "DB 目录:        "
DB_BASE=~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files
if [ -d "$DB_BASE" ]; then
    WXID_COUNT=$(ls -d "$DB_BASE"/wxid_* 2>/dev/null | wc -l | tr -d ' ')
    echo "OK - 找到 $WXID_COUNT 个 wxid 目录"
else
    echo "FAIL - 目录不存在"
fi

# 8. DevToolsSecurity
echo -n "DevToolsSecurity: "
if DevToolsSecurity 2>/dev/null | grep -q "enabled"; then
    echo "OK - 已启用"
else
    echo "WARN - 未启用（需要 sudo DevToolsSecurity -enable）"
fi

# 9. 表映射缓存
echo -n "表映射缓存:     "
TABLE_CACHE="$DATA_DIR/table_map_cache.json"
if [ -f "$TABLE_CACHE" ]; then
    T_COUNT=$(python3 -c "import json; print(len(json.load(open('$TABLE_CACHE'))))" 2>/dev/null)
    echo "OK - ${T_COUNT:-0} 条映射"
else
    echo "INFO - 无缓存（查询时自动创建）"
fi

echo ""
echo "=== 检查完成 ==="
