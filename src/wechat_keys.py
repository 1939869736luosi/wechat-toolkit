#!/usr/bin/env python3
"""
WeChat Toolkit - 密钥管理模块
密钥提取、验证、缓存、sqlcipher 查询
"""
import subprocess, json, os, sys, glob, time, re, threading, logging, tempfile
from concurrent.futures import ThreadPoolExecutor

# ─── 常量 ────────────────────────────────────────────────────

# 自动检测项目根目录（src/ 的上级）
_PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC_DIR = os.path.join(_PROJECT_DIR, "src")

# sqlcipher 路径：优先 Homebrew（Apple Silicon → Intel），然后 PATH
_BREW_PATHS = [
    "/opt/homebrew/opt/sqlcipher/bin/sqlcipher",  # Apple Silicon
    "/usr/local/opt/sqlcipher/bin/sqlcipher",      # Intel Mac
]
SQLCIPHER = next((p for p in _BREW_PATHS if os.path.exists(p)), "sqlcipher")

SCAN_BIN = os.path.join(_SRC_DIR, "scan_keys")
FOUND_KEYS = os.path.join(_SRC_DIR, "found_keys.txt")

# 数据目录：优先环境变量，其次 Claude Code skill-data，最后回退到 ~/.wechat-toolkit/
_ENV_DATA = os.environ.get("WECHAT_TOOLKIT_DATA", "").strip()
_CLAUDE_DATA = os.path.expanduser("~/.claude/skill-data/wechat-db")
_FALLBACK_DATA = os.path.expanduser("~/.wechat-toolkit")
_WXID_CACHE = None
_LOGGED_AUTO_WXID = False


def _pick_data_dir() -> str:
    candidates = []
    if _ENV_DATA:
        candidates.append(os.path.expanduser(_ENV_DATA))
    if os.path.exists(_CLAUDE_DATA) or os.path.exists(os.path.dirname(_CLAUDE_DATA)):
        candidates.append(_CLAUDE_DATA)
    candidates.append(_FALLBACK_DATA)

    for candidate in candidates:
        expanded = os.path.expanduser(candidate)
        probe = expanded if os.path.exists(expanded) else os.path.dirname(expanded)
        if probe and os.path.exists(probe) and os.access(probe, os.W_OK):
            return expanded
    return os.path.join(tempfile.gettempdir(), "wechat-toolkit")


DATA_DIR = _pick_data_dir()

KEYS_CACHE = os.path.join(DATA_DIR, "keys_cache.json")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
TABLE_MAP_CACHE = os.path.join(DATA_DIR, "table_map_cache.json")
LOG_FILE = os.path.join(DATA_DIR, "wechat-db.log")

os.makedirs(DATA_DIR, exist_ok=True)

# ─── 日志 ────────────────────────────────────────────────────

logger = logging.getLogger("wechat-db")
logger.setLevel(logging.INFO)
logger.propagate = False
logger.handlers.clear()

try:
    _fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    _fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(_fh)
except OSError:
    pass

_sh = logging.StreamHandler(sys.stderr)
_sh.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
logger.addHandler(_sh)


# ─── 安全 ────────────────────────────────────────────────────

def sanitize_sql_input(value: str) -> str:
    """清理用户输入，防止 SQL 注入"""
    value = value.replace("'", "''")
    value = value.replace(";", "").replace("--", "")
    value = value.replace("/*", "").replace("*/", "")
    return value


def _load_json_file(path: str, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(f"读取 JSON 失败，已忽略损坏文件: {path} ({exc})")
        return default


def _save_json_atomic(path: str, payload):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(temp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise


# ─── WXID 检测 ───────────────────────────────────────────────

def detect_wxid() -> str:
    """自动检测最近使用的 wxid 目录"""
    base = os.path.expanduser(
        "~/Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files"
    )
    if not os.path.exists(base):
        return ""
    wxid_dirs = [d for d in os.listdir(base)
                 if d.startswith("wxid_") and os.path.isdir(os.path.join(base, d))]
    if not wxid_dirs:
        return ""
    wxid_dirs.sort(
        key=lambda d: os.path.getmtime(os.path.join(base, d)), reverse=True
    )
    return wxid_dirs[0]


def normalize_account_id(account_id: str) -> str:
    """清理账号目录名，用于 Name2Id 查询"""
    trimmed = (account_id or "").strip()
    if not trimmed:
        return ""
    if trimmed.lower().startswith("wxid_"):
        match = re.match(r"^(wxid_[a-zA-Z0-9]+)", trimmed, re.IGNORECASE)
        return match.group(1) if match else trimmed
    suffix_match = re.match(r"^(.+)_([a-zA-Z0-9]{4})$", trimmed)
    return suffix_match.group(1) if suffix_match else trimmed


def get_wxid() -> str:
    """获取 wxid：优先配置文件，其次自动检测"""
    global _WXID_CACHE, _LOGGED_AUTO_WXID
    if _WXID_CACHE is not None:
        return _WXID_CACHE
    config = _load_json_file(CONFIG_FILE, {})
    wxid = config.get("wxid", "") if isinstance(config, dict) else ""
    if wxid:
        _WXID_CACHE = wxid
        return _WXID_CACHE
    wxid = detect_wxid()
    if wxid and not _LOGGED_AUTO_WXID:
        logger.info(f"自动检测到 wxid: {wxid}")
        _LOGGED_AUTO_WXID = True
    _WXID_CACHE = wxid
    return _WXID_CACHE


def get_db_base() -> str:
    """获取微信数据库根目录"""
    wxid = get_wxid()
    if not wxid:
        logger.error("无法确定 wxid，请手动设置: wechat config set-wxid <wxid>")
        return ""
    return os.path.expanduser(
        f"~/Library/Containers/com.tencent.xinWeChat/Data/Documents/"
        f"xwechat_files/{wxid}/db_storage"
    )


# ─── 密钥缓存 ───────────────────────────────────────────────

def load_keys_cache() -> dict:
    return _load_json_file(KEYS_CACHE, {})


def save_keys_cache(cache: dict):
    _save_json_atomic(KEYS_CACHE, cache)


# ─── 表映射缓存 ─────────────────────────────────────────────

def load_table_map() -> dict:
    return _load_json_file(TABLE_MAP_CACHE, {})


def save_table_map(table_map: dict):
    _save_json_atomic(TABLE_MAP_CACHE, table_map)


def clear_table_map():
    if os.path.exists(TABLE_MAP_CACHE):
        os.remove(TABLE_MAP_CACHE)


# ─── SQLCipher 查询 ──────────────────────────────────────────

def sqlcipher_query(db_path: str, key: str, sql: str, timeout: int = 10) -> str:
    """执行 sqlcipher 查询，支持数据库锁定自动重试"""
    full_sql = f"PRAGMA key=\"x'{key}'\";\nPRAGMA cipher_compatibility = 4;\n{sql}\n"
    retries = [0.5, 1.0, 1.5]
    for attempt in range(len(retries) + 1):
        try:
            r = subprocess.run(
                [SQLCIPHER, db_path], input=full_sql.encode(),
                capture_output=True, timeout=timeout
            )
            stdout = r.stdout.decode("utf-8", errors="replace")
            stderr = r.stderr.decode("utf-8", errors="replace")
            if "database is locked" in stderr.lower() and attempt < len(retries):
                logger.warning(f"数据库锁定，{retries[attempt]}秒后重试: {db_path}")
                time.sleep(retries[attempt])
                continue
            if "error" not in stderr.lower():
                return stdout.strip()
        except subprocess.TimeoutExpired:
            logger.warning(f"查询超时: {db_path}")
        except Exception as e:
            logger.error(f"查询异常: {e}")
        break
    return ""


def validate_key(db_path: str, key: str) -> bool:
    for attempt in range(2):
        result = sqlcipher_query(db_path, key, "SELECT count(*) FROM sqlite_master;")
        if any(line.strip().isdigit() for line in result.split("\n") if line.strip()):
            return True
        if attempt == 0:
            time.sleep(0.2)
    return False


# ─── 密钥提取与配对 ─────────────────────────────────────────

def _detect_wechat_pid() -> str:
    try:
        pid = subprocess.run(["pgrep", "-x", "WeChat"], capture_output=True, text=True)
        pids = [item.strip() for item in pid.stdout.splitlines() if item.strip()]
        if pids:
            return pids[0]
    except OSError:
        pass

    try:
        fallback = subprocess.run(
            ["ps", "ax", "-o", "pid=,command="],
            capture_output=True,
            text=True,
        )
    except OSError:
        return ""

    for line in fallback.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(
            r"^(\d+)\s+/Applications/WeChat\.app/Contents/MacOS/WeChat(?:\s|$)",
            line,
        )
        if match:
            return match.group(1)
    return ""


def extract_keys() -> list:
    """运行 scan_keys 提取内存中的密钥"""
    if not os.path.exists(SCAN_BIN):
        logger.error(f"scan_keys 不存在: {SCAN_BIN}，请先运行 install.sh 编译")
        return []
    pid = _detect_wechat_pid()
    if not pid:
        logger.error("微信未运行")
        return []
    if os.path.exists(FOUND_KEYS):
        try:
            os.remove(FOUND_KEYS)
        except OSError:
            pass
    result = subprocess.run(
        [SCAN_BIN, "--dump-keys", pid],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        error_text = (result.stderr or result.stdout).strip()
        if "Usage:" in error_text:
            logger.error("scan_keys 版本过旧，请重新运行 install.sh 重新编译")
            return []
        if error_text:
            logger.error(error_text.splitlines()[-1])
        return []

    keys = []
    for line in result.stdout.splitlines():
        if not line.startswith("KEY:"):
            continue
        key = line[4:].strip()
        if re.fullmatch(r"[0-9A-Fa-f]{96}", key) and key not in keys:
            keys.append(key)
    return keys


def match_all_keys(keys: list) -> dict:
    """将密钥与所有数据库并行配对（ThreadPoolExecutor）"""
    db_base = get_db_base()
    if not db_base:
        return {}
    cache = {}
    all_dbs = sorted(glob.glob(os.path.join(db_base, "*/*.db")))
    lock = threading.Lock()
    matched_groups: set = set()

    def try_match(db_path: str):
        rel = os.path.relpath(db_path, db_base)
        # 同类 DB 命中一个密钥后跳过
        group = re.sub(r'_\d+\.db$', '', rel)
        with lock:
            if group in matched_groups:
                return None
        for key in keys:
            if validate_key(db_path, key):
                with lock:
                    matched_groups.add(group)
                return rel, key
        return None

    with ThreadPoolExecutor(max_workers=6) as executor:
        results = executor.map(try_match, all_dbs)
        for result in results:
            if result:
                cache[result[0]] = result[1]

    save_keys_cache(cache)
    clear_table_map()
    logger.info(f"密钥配对完成，匹配 {len(cache)} 个数据库")
    return cache


def ensure_keys() -> dict:
    """确保密钥可用：缓存有效则直接用，否则自动刷新"""
    db_base = get_db_base()
    if not db_base:
        return {}
    cache = load_keys_cache()
    if cache:
        if _validate_cache(cache, db_base):
            return cache
        logger.info("缓存密钥已失效，正在重新提取...")
    else:
        logger.info("首次运行，正在提取密钥...")

    keys = extract_keys()
    if not keys:
        logger.error("提取密钥失败，请确保微信已登录")
        return {}
    cache = match_all_keys(keys)
    logger.info(f"密钥刷新完成，匹配 {len(cache)} 个数据库")
    return cache


def get_key(cache: dict, db_rel: str) -> str:
    return cache.get(db_rel, "")


def _get_cache_validation_targets(cache: dict) -> list:
    targets = []
    for rel in ("session/session.db", "contact/contact.db"):
        if rel in cache:
            targets.append(rel)

    message_rels = sorted(
        rel for rel in cache
        if re.match(r"^message/message_\d+\.db$", rel)
    )
    targets.extend(message_rels)
    return targets


def _validate_cache(cache: dict, db_base: str) -> bool:
    targets = _get_cache_validation_targets(cache)
    if not targets:
        return False

    def check(rel: str):
        db_path = os.path.join(db_base, rel)
        key = cache.get(rel, "")
        if not key or not os.path.exists(db_path):
            return rel, False
        return rel, validate_key(db_path, key)

    invalid = []
    worker_count = min(6, len(targets)) or 1
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        for rel, is_valid in executor.map(check, targets):
            if not is_valid:
                invalid.append(rel)

    if invalid:
        sample = ", ".join(invalid[:3])
        suffix = "..." if len(invalid) > 3 else ""
        logger.warning(f"缓存密钥校验失败: {sample}{suffix}")
        return False
    return True
