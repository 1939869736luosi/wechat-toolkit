#!/usr/bin/env python3
"""
WeChat DB - 查询模块
联系人解析、群查找、消息查询、搜索
"""
import os, re, time, hashlib
from concurrent.futures import ThreadPoolExecutor

from wechat_keys import (
    get_db_base, get_key, get_wxid, normalize_account_id,
    sqlcipher_query, sanitize_sql_input,
    load_table_map, save_table_map, logger,
)

MSG_DEFAULT_LIMIT = 2000
_DELIM = "|||DELIM|||"


def _split_output_line(line: str, maxsplit: int) -> list:
    delimiter = _DELIM if _DELIM in line else "|"
    return line.split(delimiter, maxsplit)


# ─── 联系人与群 ──────────────────────────────────────────────

def _get_display_name(username: str, nick_name: str, remark: str) -> str:
    username = username.strip()
    nick_name = nick_name.strip()
    remark = remark.strip()
    return remark or nick_name or username


def _classify_chat_scope(chat_id: str) -> str:
    if not chat_id:
        return "unknown"
    if chat_id.endswith("@chatroom"):
        return "group"
    if chat_id.startswith("gh_") or chat_id in {
        "brandsessionholder",
        "brandservicesessionholder",
        "@placeholder_foldgroup",
    }:
        return "other"
    return "private"


def _is_private_chat_candidate(chat_id: str) -> bool:
    return _classify_chat_scope(chat_id) == "private"


def _format_timestamp(ts: int) -> str:
    if not ts:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def _query_contact_rows(cache: dict, where_sql: str = "", order_sql: str = "") -> list:
    db_base = get_db_base()
    key = get_key(cache, "contact/contact.db")
    if not key:
        return []
    query = f".separator '{_DELIM}'\nSELECT username, nick_name, remark FROM contact"
    if where_sql:
        query += f" WHERE {where_sql}"
    if order_sql:
        query += f" ORDER BY {order_sql}"
    result = sqlcipher_query(
        os.path.join(db_base, "contact/contact.db"), key, query
    )
    rows = []
    for line in result.split("\n"):
        parts = _split_output_line(line, 2)
        if len(parts) >= 2:
            rows.append((
                parts[0].strip(),
                parts[1].strip(),
                parts[2].strip() if len(parts) >= 3 else "",
            ))
    return rows


def _load_recent_session_map(cache: dict) -> dict:
    db_base = get_db_base()
    key = get_key(cache, "session/session.db")
    if not key:
        return {}
    result = sqlcipher_query(
        os.path.join(db_base, "session/session.db"), key,
        f".separator '{_DELIM}'\n"
        "SELECT username, last_timestamp FROM SessionTable "
        "WHERE is_hidden=0 ORDER BY sort_timestamp DESC;"
    )
    session_map = {}
    for line in result.split("\n"):
        parts = _split_output_line(line, 1)
        if len(parts) >= 2:
            username = parts[0].strip()
            ts = parts[1].strip()
            if username and username not in session_map and ts.isdigit():
                session_map[username] = int(ts)
    return session_map


def _build_chat_lookup(cache: dict, contacts: dict = None) -> dict:
    contacts = contacts or resolve_contacts(cache)
    lookup = {}
    for username, nick_name, remark in _query_contact_rows(cache):
        if not username:
            continue
        lookup[_find_msg_table(username)] = {
            "chat_id": username,
            "chat_name": _get_display_name(username, nick_name, remark),
            "scope": _classify_chat_scope(username),
        }
    for username, ts in _load_recent_session_map(cache).items():
        table = _find_msg_table(username)
        if table not in lookup:
            lookup[table] = {
                "chat_id": username,
                "chat_name": contacts.get(username, username),
                "scope": _classify_chat_scope(username),
            }
        lookup[table]["recent_ts"] = ts
    return lookup


def resolve_contacts(cache: dict) -> dict:
    """获取 wxid -> 昵称 映射"""
    contacts = {}
    for wxid, nick_name, remark in _query_contact_rows(
        cache, "nick_name != '' OR remark != ''"
    ):
        name = _get_display_name(wxid, nick_name, remark)
        if wxid and name:
            contacts[wxid] = name
    return contacts


def find_group(cache: dict, name_pattern: str) -> list:
    """按名称模糊搜索群（已防 SQL 注入）"""
    safe_pattern = sanitize_sql_input(name_pattern)
    groups = []
    for username, nick_name, remark in _query_contact_rows(
        cache,
        f"username LIKE '%@chatroom' AND nick_name LIKE '%{safe_pattern}%'",
    ):
        if username.endswith("@chatroom"):
            groups.append((username, _get_display_name(username, nick_name, remark)))
    return groups


def find_contact(cache: dict, name_pattern: str) -> list:
    """按名称模糊搜索联系人（已防 SQL 注入）"""
    safe_pattern = sanitize_sql_input(name_pattern)
    session_map = _load_recent_session_map(cache)
    matches = []
    for username, nick_name, remark in _query_contact_rows(
        cache,
        f"username NOT LIKE '%@chatroom' "
        f"AND (username LIKE '%{safe_pattern}%' "
        f"OR nick_name LIKE '%{safe_pattern}%' "
        f"OR remark LIKE '%{safe_pattern}%')",
    ):
        if not username or not _is_private_chat_candidate(username):
            continue
        matches.append({
            "username": username,
            "display_name": _get_display_name(username, nick_name, remark),
            "recent_ts": session_map.get(username, 0),
        })

    matches.sort(
        key=lambda item: (
            0 if item["recent_ts"] else 1,
            -item["recent_ts"],
            item["display_name"],
            item["username"],
        )
    )
    return [(item["username"], item["display_name"]) for item in matches]


def list_groups(cache: dict) -> list:
    """列出所有群"""
    db_base = get_db_base()
    key = get_key(cache, "contact/contact.db")
    if not key:
        return []
    result = sqlcipher_query(
        os.path.join(db_base, "contact/contact.db"), key,
        f".separator '{_DELIM}'\n"
        "SELECT username, nick_name FROM contact "
        "WHERE username LIKE '%@chatroom' AND nick_name != '' ORDER BY nick_name;"
    )
    groups = []
    for line in result.split("\n"):
        parts = _split_output_line(line, 1)
        if len(parts) >= 2 and "@chatroom" in parts[0]:
            groups.append((parts[0].strip(), parts[1].strip()))
    return groups


# ─── 消息查询 ───────────────────────────────────────────────

def _find_msg_table(chatroom_id: str) -> str:
    md5 = hashlib.md5(chatroom_id.encode()).hexdigest()
    return f"Msg_{md5}"


def _is_group_chat(chat_id: str) -> bool:
    return bool(chat_id and chat_id.endswith("@chatroom"))


def _get_account_candidates() -> list:
    raw = get_wxid().strip()
    candidates = []
    if raw:
        candidates.append(raw)
    normalized = normalize_account_id(raw)
    if normalized and normalized not in candidates:
        candidates.append(normalized)
    return candidates


def _get_msg_dbs(cache: dict) -> list:
    """获取排序后的 message DB 列表（按文件大小降序）"""
    db_base = get_db_base()
    message_dir = os.path.join(db_base, "message")
    if not os.path.isdir(message_dir):
        return []

    key_map = dict(cache)
    for rel, key in list(cache.items()):
        group = re.sub(r'_\d+\.db$', '', rel)
        key_map.setdefault(group, key)

    rels = []
    for filename in os.listdir(message_dir):
        if not re.match(r"^message_\d+\.db$", filename):
            continue
        rel = f"message/{filename}"
        if rel in cache:
            rels.append(rel)
            continue
        group = re.sub(r'_\d+\.db$', '', rel)
        if group in key_map:
            cache[rel] = key_map[group]
            rels.append(rel)

    return sorted(
        rels,
        key=lambda x: (os.path.getsize(os.path.join(db_base, x))
                        if os.path.exists(os.path.join(db_base, x)) else 0),
        reverse=True
    )


def _find_db_for_table(cache: dict, table_name: str) -> tuple:
    """在所有 message_*.db 中查找包含指定表的数据库（带缓存）"""
    db_base = get_db_base()
    # 检查表映射缓存
    table_map = load_table_map()
    if table_name in table_map:
        rel = table_map[table_name]
        if rel in cache:
            return rel, cache[rel]

    for rel in _get_msg_dbs(cache):
        key = cache[rel]
        result = sqlcipher_query(
            os.path.join(db_base, rel), key,
            f"SELECT count(*) FROM sqlite_master WHERE name='{table_name}';"
        )
        if any(line.strip() == "1" for line in result.split("\n")):
            # 更新缓存
            table_map[table_name] = rel
            save_table_map(table_map)
            return rel, key
    return None, None


def _find_dbs_for_table(cache: dict, table_name: str) -> list:
    """获取包含指定表的所有消息数据库，兼容同一会话跨多个 DB 分片。"""
    db_base = get_db_base()
    matches = []
    cached_rel, cached_key = _find_db_for_table(cache, table_name)
    if cached_rel and cached_key:
        matches.append((cached_rel, cached_key))

    for rel in _get_msg_dbs(cache):
        if any(existing_rel == rel for existing_rel, _ in matches):
            continue
        key = cache[rel]
        result = sqlcipher_query(
            os.path.join(db_base, rel), key,
            f"SELECT count(*) FROM sqlite_master WHERE name='{table_name}';"
        )
        if any(line.strip() == "1" for line in result.split("\n")):
            matches.append((rel, key))
    return matches


def _has_name2id_table(db_path: str, key: str) -> bool:
    result = sqlcipher_query(
        db_path, key,
        "SELECT count(*) FROM sqlite_master WHERE name='Name2Id';"
    )
    return any(line.strip() == "1" for line in result.split("\n"))


def _get_my_sender_rowid(db_path: str, key: str) -> str:
    for candidate in _get_account_candidates():
        safe_candidate = sanitize_sql_input(candidate)
        result = sqlcipher_query(
            db_path, key,
            f"SELECT rowid FROM Name2Id WHERE user_name = '{safe_candidate}' LIMIT 1;"
        )
        for line in result.split("\n"):
            value = line.strip()
            if value.isdigit():
                return value
    return ""


def _build_message_query(table: str, since: int, limit: int,
                         with_name2id: bool, descending: bool = True) -> str:
    sender_username_sql = "COALESCE(n.user_name, '')" if with_name2id else "''"
    join_sql = "LEFT JOIN Name2Id n ON m.real_sender_id = n.rowid" if with_name2id else ""
    order_dir = "DESC" if descending else "ASC"
    return (
        f".separator '{_DELIM}'\n"
        f"SELECT datetime(m.create_time,'unixepoch','localtime'), "
        f"COALESCE(CAST(m.real_sender_id AS TEXT), ''), "
        f"{sender_username_sql}, "
        f"COALESCE(CAST(m.status AS TEXT), ''), "
        f"replace(replace(m.message_content, char(10), '\u23ce'), char(13), '') "
        f"FROM {table} m {join_sql} WHERE m.create_time >= {since} "
        f"ORDER BY m.create_time {order_dir} LIMIT {limit};"
    )


def _query_table_max_time(db_path: str, key: str, table: str) -> int:
    result = sqlcipher_query(
        db_path, key, f"SELECT COALESCE(MAX(create_time), 0) FROM {table};"
    )
    for line in result.split("\n"):
        value = line.strip()
        if value.isdigit():
            return int(value)
    return 0


def _build_empty_chat_result(chat_id: str) -> dict:
    return {
        "chat_id": chat_id,
        "messages": [],
        "matched_db_count": 0,
        "has_local_table": False,
        "latest_local_message_ts": 0,
        "latest_local_message_time": "",
        "truncated": False,
        "empty_reason": "no_local_history",
    }


def _is_noise_message(content: str) -> bool:
    if not content:
        return True
    if content[0] in "(\x00\x01\x02" and len(content) < 50:
        return True
    if re.match(r'^\([\x00-\xff]{1,5}/', content):
        return True
    if content.count('\ufffd') > len(content) * 0.3:
        return True
    return False


def _parse_group_sender(content: str, sender_username: str, contacts: dict) -> tuple:
    sender = ""
    msg = content
    if ":\u23ce" in content:
        parts = content.split(":\u23ce", 1)
        sender_id = parts[0].strip()
        if sender_id.startswith("wxid_") or sender_id.startswith("gh_"):
            sender = contacts.get(sender_id, sender_id) if contacts else sender_id
            msg = parts[1]
        elif len(sender_id) < 40 and not sender_id.startswith("http"):
            sender = sender_id
            msg = parts[1]
    elif sender_username:
        sender = contacts.get(sender_username, sender_username) if contacts else sender_username
    return sender, msg.replace("\u23ce", "\n")


def _resolve_private_sender(chat_id: str, sender_id: str, sender_username: str,
                            status: str, my_sender_id: str, contacts: dict) -> str:
    account_candidates = set(_get_account_candidates())
    chat_name = contacts.get(chat_id, chat_id) if contacts else (chat_id or "对方")
    if sender_username:
        if sender_username in account_candidates:
            return "我"
        return contacts.get(sender_username, sender_username) if contacts else sender_username
    if my_sender_id and sender_id == my_sender_id:
        return "我"
    if status == "2":
        return "我"
    return chat_name or "对方"


def _get_chat_messages_result(cache: dict, chat_id: str, days: int = 7,
                              contacts: dict = None,
                              limit: int = MSG_DEFAULT_LIMIT) -> dict:
    """获取会话消息及诊断信息，支持群聊和私聊。"""
    db_base = get_db_base()
    table = _find_msg_table(chat_id)
    since = int(time.time()) - days * 86400
    is_group = _is_group_chat(chat_id)
    result = _build_empty_chat_result(chat_id)

    matched_dbs = _find_dbs_for_table(cache, table)
    if not matched_dbs:
        return result

    result["matched_db_count"] = len(matched_dbs)
    result["has_local_table"] = True

    raw_messages = []
    per_db_limit = limit + 100

    for rel, key in matched_dbs:
        db_path = os.path.join(db_base, rel)
        has_name2id = _has_name2id_table(db_path, key)
        my_sender_id = _get_my_sender_rowid(db_path, key) if has_name2id and not is_group else ""
        table_max_ts = _query_table_max_time(db_path, key, table)
        if table_max_ts > result["latest_local_message_ts"]:
            result["latest_local_message_ts"] = table_max_ts
            result["latest_local_message_time"] = _format_timestamp(table_max_ts)

        query_output = sqlcipher_query(
            db_path, key,
            _build_message_query(table, since, per_db_limit, has_name2id),
            timeout=30
        )
        for line in query_output.split("\n"):
            if _DELIM not in line:
                continue
            parts = line.split(_DELIM, 4)
            if len(parts) < 5:
                continue
            ts = parts[0].strip()
            sender_id = parts[1].strip()
            sender_username = parts[2].strip()
            status = parts[3].strip()
            content = parts[4].strip()

            if _is_noise_message(content):
                continue

            if is_group:
                sender, msg = _parse_group_sender(content, sender_username, contacts or {})
            else:
                sender = _resolve_private_sender(
                    chat_id, sender_id, sender_username, status, my_sender_id, contacts or {}
                )
                msg = content.replace("\u23ce", "\n")

            msg = msg.strip()
            if not msg:
                continue
            if re.match(r'^[\[\u3010].+[\]\u3011]$', msg) and len(msg) < 10:
                continue

            raw_messages.append((ts, {"time": ts, "sender": sender, "content": msg}))

    deduped = {}
    for ts, payload in raw_messages:
        dedupe_key = (ts, payload["sender"], payload["content"])
        deduped[dedupe_key] = payload

    sorted_messages = sorted(deduped.values(), key=lambda item: item["time"])
    if len(sorted_messages) > limit:
        result["truncated"] = True
        result["messages"] = sorted_messages[-limit:]
    else:
        result["messages"] = sorted_messages

    if result["messages"]:
        result["empty_reason"] = ""
    elif result["latest_local_message_ts"]:
        result["empty_reason"] = "no_messages_in_range"
    else:
        result["empty_reason"] = "no_local_messages"

    if result["truncated"]:
        logger.info(f"消息已截断至 {limit} 条（共有更多消息）")
    return result


def _get_chat_messages(cache: dict, chat_id: str, days: int = 7,
                       contacts: dict = None, limit: int = MSG_DEFAULT_LIMIT) -> list:
    return _get_chat_messages_result(
        cache, chat_id, days=days, contacts=contacts, limit=limit
    )["messages"]


def get_messages(cache: dict, chatroom_id: str, days: int = 7,
                 contacts: dict = None, limit: int = MSG_DEFAULT_LIMIT) -> list:
    """获取群消息，自动过滤噪音，解析发送人。支持 limit 分页"""
    return _get_chat_messages(
        cache, chatroom_id, days=days, contacts=contacts, limit=limit
    )


def get_private_messages(cache: dict, chat_id: str, days: int = 7,
                         contacts: dict = None,
                         limit: int = MSG_DEFAULT_LIMIT) -> list:
    """获取私聊消息，优先使用 real_sender_id 标注我/对方。"""
    return _get_chat_messages(
        cache, chat_id, days=days, contacts=contacts, limit=limit
    )


def get_chat_query_info(cache: dict, chat_id: str, days: int = 7,
                        contacts: dict = None,
                        limit: int = MSG_DEFAULT_LIMIT) -> dict:
    """获取会话消息和诊断信息。"""
    return _get_chat_messages_result(
        cache, chat_id, days=days, contacts=contacts, limit=limit
    )


def get_recent_sessions(cache: dict, limit: int = 20) -> list:
    """获取最近会话"""
    db_base = get_db_base()
    key = get_key(cache, "session/session.db")
    if not key:
        return []
    result = sqlcipher_query(
        os.path.join(db_base, "session/session.db"), key,
        f".separator '{_DELIM}'\n"
        f"SELECT datetime(last_timestamp, 'unixepoch', 'localtime'), "
        f"last_timestamp, username, last_sender_display_name, substr(summary,1,80) "
        f"FROM SessionTable WHERE is_hidden=0 "
        f"ORDER BY sort_timestamp DESC LIMIT {limit};"
    )
    sessions = []
    for line in result.split("\n"):
        parts = _split_output_line(line, 4)
        if len(parts) >= 5:
            ts_raw = parts[1].strip()
            sessions.append({
                "time": parts[0].strip(),
                "timestamp": int(ts_raw) if ts_raw.isdigit() else 0,
                "username": parts[2].strip(),
                "sender": parts[3].strip(),
                "summary": parts[4].strip(),
            })
    return sessions


def get_local_sync_status(cache: dict) -> dict:
    """获取本地数据库最近活跃时间，用于判断是否可能未同步。"""
    sessions = get_recent_sessions(cache, 1)
    if not sessions:
        return {
            "latest_time": "",
            "latest_timestamp": 0,
            "age_minutes": None,
            "is_stale": False,
        }
    latest = sessions[0]
    now = int(time.time())
    latest_ts = latest.get("timestamp", 0)
    age_minutes = int((now - latest_ts) / 60) if latest_ts else None
    return {
        "latest_time": latest.get("time", ""),
        "latest_timestamp": latest_ts,
        "age_minutes": age_minutes,
        "is_stale": age_minutes is not None and age_minutes > 30,
    }


def _build_search_query(table: str, keyword: str, limit: int, with_name2id: bool) -> str:
    sender_username_sql = "COALESCE(n.user_name, '')" if with_name2id else "''"
    join_sql = "LEFT JOIN Name2Id n ON m.real_sender_id = n.rowid" if with_name2id else ""
    safe_keyword = sanitize_sql_input(keyword)
    return (
        f".separator '{_DELIM}'\n"
        f"SELECT datetime(m.create_time,'unixepoch','localtime'), "
        f"COALESCE(CAST(m.real_sender_id AS TEXT), ''), "
        f"{sender_username_sql}, "
        f"COALESCE(CAST(m.status AS TEXT), ''), "
        f"replace(replace(m.message_content, char(10), '\u23ce'), char(13), '') "
        f"FROM {table} m {join_sql} "
        f"WHERE m.message_content LIKE '%{safe_keyword}%' "
        f"ORDER BY m.create_time DESC LIMIT {limit};"
    )


def search_messages(cache: dict, keyword: str, contacts: dict = None,
                    scope: str = "all", limit: int = 50) -> list:
    """全库关键词搜索，支持按私聊/群聊过滤。"""
    db_base = get_db_base()
    contacts = contacts or resolve_contacts(cache)
    chat_lookup = _build_chat_lookup(cache, contacts)
    results = []
    per_table_limit = max(limit, 1)

    def search_db(rel: str) -> list:
        db_path = os.path.join(db_base, rel)
        key = cache[rel]
        local_results = []
        tables_result = sqlcipher_query(
            db_path, key,
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'Msg_%';"
        )
        has_name2id = _has_name2id_table(db_path, key)
        my_sender_id = _get_my_sender_rowid(db_path, key) if has_name2id else ""

        for tbl in tables_result.split("\n"):
            tbl = tbl.strip()
            if not tbl.startswith("Msg_"):
                continue
            chat_meta = chat_lookup.get(
                tbl,
                {"chat_id": "", "chat_name": tbl, "scope": "unknown"},
            )
            chat_scope = chat_meta.get("scope", "unknown")
            if scope != "all" and chat_scope != scope:
                continue

            query_output = sqlcipher_query(
                db_path, key,
                _build_search_query(tbl, keyword, per_table_limit, has_name2id),
                timeout=15
            )
            for line in query_output.split("\n"):
                if _DELIM not in line:
                    continue
                parts = line.split(_DELIM, 4)
                if len(parts) < 5:
                    continue
                ts = parts[0].strip()
                sender_id = parts[1].strip()
                sender_username = parts[2].strip()
                status = parts[3].strip()
                content = parts[4].strip()
                if _is_noise_message(content):
                    continue
                if chat_scope == "group":
                    sender, msg = _parse_group_sender(content, sender_username, contacts)
                else:
                    sender = _resolve_private_sender(
                        chat_meta.get("chat_id", ""),
                        sender_id,
                        sender_username,
                        status,
                        my_sender_id if chat_scope == "private" else "",
                        contacts,
                    )
                    msg = content.replace("\u23ce", "\n")
                msg = msg.strip()
                if not msg:
                    continue
                if keyword.lower() not in msg.lower():
                    continue
                local_results.append({
                    "time": ts,
                    "chat_id": chat_meta.get("chat_id", ""),
                    "chat_name": chat_meta.get("chat_name", tbl),
                    "scope": chat_scope,
                    "sender": sender,
                    "content": msg,
                })
        return local_results

    dbs = _get_msg_dbs(cache)
    worker_count = min(4, len(dbs)) or 1
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        for chunk in executor.map(search_db, dbs):
            results.extend(chunk)

    deduped = {}
    for item in results:
        key = (item["time"], item["chat_id"], item["sender"], item["content"])
        deduped[key] = item
    return sorted(
        deduped.values(),
        key=lambda item: item["time"],
        reverse=True,
    )[:limit]
