#!/bin/bash
# WeChat DB 健康检查脚本

PYTHON_BIN="${PYTHON_BIN:-python3}"

resolve_toolkit_src() {
    local script_src
    script_src="$(cd "$(dirname "$0")/../../../src" 2>/dev/null && pwd)"
    if [ -n "$script_src" ] && [ -d "$script_src" ]; then
        printf '%s\n' "$script_src"
        return
    fi

    local wechat_cmd
    wechat_cmd="$(command -v wechat 2>/dev/null || true)"
    if [ -z "$wechat_cmd" ] && [ -x "$HOME/bin/wechat" ]; then
        wechat_cmd="$HOME/bin/wechat"
    fi
    if [ -z "$wechat_cmd" ] || [ ! -f "$wechat_cmd" ]; then
        return
    fi

    WECHAT_CMD="$wechat_cmd" "$PYTHON_BIN" - <<'PY' 2>/dev/null
import os
import re

wechat_cmd = os.environ.get("WECHAT_CMD", "")
try:
    text = open(wechat_cmd, encoding="utf-8").read()
except OSError:
    text = ""
match = re.search(r'exec python3 "([^"]+)/wechat_tool\.py"', text)
if match:
    print(match.group(1))
PY
}

TOOLKIT_DIR="$(resolve_toolkit_src)"
export WECHAT_TOOLKIT_SRC_DIR="${TOOLKIT_DIR:-}"

DATA_DIR="$($PYTHON_BIN - <<'PY' 2>/dev/null
import os, sys
src_dir = os.environ.get("WECHAT_TOOLKIT_SRC_DIR", "")
if not src_dir:
    raise SystemExit(1)
sys.path.insert(0, src_dir)
import wechat_keys
print(wechat_keys.DATA_DIR)
PY
)"
if [ -z "$DATA_DIR" ]; then
    if [ -n "${WECHAT_TOOLKIT_DATA:-}" ]; then
        DATA_DIR="$WECHAT_TOOLKIT_DATA"
    elif [ -d "$HOME/.claude/skill-data/wechat-db" ] || [ -d "$HOME/.claude/skill-data" ]; then
        DATA_DIR="$HOME/.claude/skill-data/wechat-db"
    elif [ -d "$HOME/.wechat-toolkit" ] || [ -d "$HOME" ]; then
        DATA_DIR="$HOME/.wechat-toolkit"
    else
        DATA_DIR="/tmp/wechat-toolkit"
    fi
fi

echo "=== WeChat DB 健康检查 ==="
echo ""

detect_wechat_pid() {
    local pid
    pid="$(pgrep -x WeChat 2>/dev/null | head -1)"
    if [ -n "$pid" ]; then
        printf '%s\n' "$pid"
        return
    fi

    ps ax -o pid=,command= 2>/dev/null | "$PYTHON_BIN" - <<'PY'
import re
import sys

for raw in sys.stdin:
    line = raw.strip()
    match = re.match(r"^(\d+)\s+/Applications/WeChat\.app/Contents/MacOS/WeChat(?:\s|$)", line)
    if match:
        print(match.group(1))
        break
PY
}

# 1. 微信进程
echo -n "微信进程:       "
WECHAT_PID="$(detect_wechat_pid)"
if [ -n "$WECHAT_PID" ]; then
    echo "OK - 运行中 (PID: $WECHAT_PID)"
else
    echo "FAIL - 未运行"
fi

# 2. scan_keys 可用性
echo -n "scan_keys:      "
if [ -n "$TOOLKIT_DIR" ] && [ -x "$TOOLKIT_DIR/scan_keys" ]; then
    echo "OK - 可用 ($TOOLKIT_DIR/scan_keys)"
else
    echo "FAIL - 无法定位完整 toolkit，或 scan_keys 无执行权限"
fi

# 3. sqlcipher
echo -n "sqlcipher:      "
if [ -x /opt/homebrew/opt/sqlcipher/bin/sqlcipher ]; then
    echo "OK - /opt/homebrew/opt/sqlcipher/bin/sqlcipher"
elif [ -x /usr/local/opt/sqlcipher/bin/sqlcipher ]; then
    echo "OK - /usr/local/opt/sqlcipher/bin/sqlcipher"
elif command -v sqlcipher > /dev/null 2>&1; then
    echo "OK - $(command -v sqlcipher)"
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
export WECHAT_TOOLKIT_CONFIG_PATH="$CONFIG"
if [ -f "$CONFIG" ]; then
    CONFIG_STATUS=$("$PYTHON_BIN" - <<'PY' 2>/dev/null
import json, os
config_path = os.environ["WECHAT_TOOLKIT_CONFIG_PATH"]
try:
    data = json.load(open(config_path))
    groups = len(data.get("important_groups", []))
    wxid = data.get("wxid", "") or "(自动检测)"
    print(f"OK - {groups} 个重要群, wxid={wxid}")
except Exception as exc:
    print(f"WARN - 配置文件不可读 ({exc})")
PY
)
    echo "${CONFIG_STATUS}"
else
    echo "WARN - 不存在（首次使用时自动创建）"
fi

# 6b. 实际数据目录
echo -n "数据目录:       "
echo "${DATA_DIR:-未知}"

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

# 10. 核心 DB 可访问性
echo -n "核心 DB 校验:   "
CORE_DB_STATUS=$("$PYTHON_BIN" - <<'PY' 2>/dev/null
import os, sys
src_dir = os.environ.get("WECHAT_TOOLKIT_SRC_DIR", "")
if not src_dir:
    print("WARN - 无法定位完整 toolkit 源码")
    raise SystemExit(0)
sys.path.insert(0, src_dir)
import re
import wechat_keys

cache = wechat_keys.load_keys_cache()
db_base = wechat_keys.get_db_base()
if not db_base or not cache:
    print("WARN - 缺少可用密钥缓存")
    raise SystemExit(0)

targets = []
for rel in ("session/session.db", "contact/contact.db"):
    if rel in cache:
        targets.append(rel)
targets.extend(
    rel for rel in sorted(cache)
    if re.match(r"^message/message_\d+\.db$", rel)
)
if not targets:
    print("WARN - 未发现可验证的核心数据库")
    raise SystemExit(0)

invalid = []
checked = 0
for rel in targets:
    db_path = os.path.join(db_base, rel)
    key = cache.get(rel, "")
    if not key or not os.path.exists(db_path) or not wechat_keys.validate_key(db_path, key):
        invalid.append(rel)
    checked += 1

if invalid:
    sample = ", ".join(invalid[:3])
    suffix = "..." if len(invalid) > 3 else ""
    print(f"FAIL - 以下缓存无效或缺失: {sample}{suffix}")
else:
    print(f"OK - 已验证 {checked} 个核心数据库")
PY
)
if [ -n "$CORE_DB_STATUS" ]; then
    echo "$CORE_DB_STATUS"
else
    echo "WARN - 核心 DB 检查执行失败"
fi

# 11. 本地最新会话时间
echo -n "最新会话时间:   "
LATEST_STATUS=$("$PYTHON_BIN" - <<'PY' 2>/dev/null
import os, sys
src_dir = os.environ.get("WECHAT_TOOLKIT_SRC_DIR", "")
if not src_dir:
    print("WARN - 无法定位完整 toolkit 源码")
    raise SystemExit(0)
sys.path.insert(0, src_dir)
import wechat_keys
import wechat_query

cache = wechat_keys.load_keys_cache()
status = wechat_query.get_local_sync_status(cache) if cache else {}
latest = status.get("latest_time", "")
age = status.get("age_minutes", None)
if latest:
    age_text = f"{age} 分钟前" if age is not None else "未知"
    stale = "，可能未同步最新消息" if status.get("is_stale") else ""
    print(f"OK - {latest}（{age_text}{stale}）")
else:
    print("WARN - 无法读取最近会话时间")
PY
)
if [ -n "$LATEST_STATUS" ]; then
    echo "$LATEST_STATUS"
else
    echo "WARN - 最近会话时间检查执行失败"
fi

echo ""
echo "=== 检查完成 ==="
