#!/usr/bin/env python3
"""
WeChat Toolkit - 密钥管理模块
密钥提取、验证、缓存、sqlcipher 查询
"""
import subprocess, json, os, sys, glob, time, re, threading, logging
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

# 数据目录：优先 Claude Code skill-data，回退到 ~/.wechat-toolkit/
_CLAUDE_DATA = os.path.expanduser("~/.claude/skill-data/wechat-db")
_FALLBACK_DATA = os.path.expanduser("~/.wechat-toolkit")
DATA_DIR = _CLAUDE_DATA if os.path.exists(os.path.dirname(_CLAUDE_DATA)) else _FALLBACK_DATA

KEYS_CACHE = os.path.join(DATA_DIR, "keys_cache.json")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
TABLE_MAP_CACHE = os.path.join(DATA_DIR, "table_map_cache.json")
LOG_FILE = os.path.join(DATA_DIR, "wechat-db.log")

os.makedirs(DATA_DIR, exist_ok=True)

# ─── 日志 ────────────────────────────────────────────────────

logger = logging.getLogger("wechat-db")
logger.setLevel(logging.INFO)

_fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
_fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logger.addHandler(_fh)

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


def get_wxid() -> str:
    """获取 wxid：优先配置文件，其次自动检测"""
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE) as f:
            config = json.load(f)
        wxid = config.get("wxid", "")
        if wxid:
            return wxid
    wxid = detect_wxid()
    if wxid:
        logger.info(f"自动检测到 wxid: {wxid}")
    return wxid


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
    if os.path.exists(KEYS_CACHE):
        with open(KEYS_CACHE) as f:
            return json.load(f)
    return {}


def save_keys_cache(cache: dict):
    with open(KEYS_CACHE, "w") as f:
        json.dump(cache, f, indent=2, ensure_ascii=False)


# ─── 表映射缓存 ─────────────────────────────────────────────

def load_table_map() -> dict:
    if os.path.exists(TABLE_MAP_CACHE):
        with open(TABLE_MAP_CACHE) as f:
            return json.load(f)
    return {}


def save_table_map(table_map: dict):
    with open(TABLE_MAP_CACHE, "w") as f:
        json.dump(table_map, f, indent=2)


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
    result = sqlcipher_query(db_path, key, "SELECT count(*) FROM sqlite_master;")
    return any(line.strip().isdigit() for line in result.split("\n") if line.strip())


# ─── 密钥提取与配对 ─────────────────────────────────────────

def extract_keys() -> list:
    """运行 scan_keys 提取内存中的密钥"""
    if not os.path.exists(SCAN_BIN):
        logger.error(f"scan_keys 不存在: {SCAN_BIN}，请先运行 install.sh 编译")
        return []
    pid = subprocess.run(["pgrep", "-x", "WeChat"], capture_output=True, text=True)
    pids = pid.stdout.strip().split("\n")
    if not pids or not pids[0]:
        logger.error("微信未运行")
        return []
    r = subprocess.run([SCAN_BIN, pids[0]], capture_output=True, text=True, timeout=120)
    if os.path.exists(FOUND_KEYS):
        with open(FOUND_KEYS) as f:
            return [l.strip() for l in f if l.strip()]
    return []


def match_all_keys(keys: list) -> dict:
    """将密钥与所有数据库并行配对（ThreadPoolExecutor）"""
    db_base = get_db_base()
    if not db_base:
        return {}
    cache = {}
    all_dbs = sorted(glob.glob(os.path.join(db_base, "*/*.db")))
    lock = threading.Lock()
    matched_groups: set = set()

    def try_match(db_path: str) -> tuple | None:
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
        test_db = "session/session.db"
        test_path = os.path.join(db_base, test_db)
        if test_db in cache and validate_key(test_path, cache[test_db]):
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
