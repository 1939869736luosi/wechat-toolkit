#!/usr/bin/env python3
"""
WeChat DB - 配置管理模块
配置读写、重要群管理、简报导出、WXID 设置
"""
import os

from wechat_keys import (
    CONFIG_FILE, DATA_DIR, detect_wxid, logger,
    _load_json_file, _save_json_atomic,
)
from wechat_query import resolve_contacts, get_messages


# ─── 配置读写 ────────────────────────────────────────────────

def load_config() -> dict:
    default = {
        "wxid": "",
        "important_groups": [],
        "settings": {
            "default_summary_days": 3,
            "filter_system_messages": True
        }
    }
    if os.path.exists(CONFIG_FILE):
        return _load_json_file(CONFIG_FILE, default)
    save_config(default)
    return default


def save_config(config: dict):
    _save_json_atomic(CONFIG_FILE, config)


# ─── WXID 管理 ──────────────────────────────────────────────

def set_wxid(wxid: str):
    """手动设置 wxid"""
    config = load_config()
    config["wxid"] = wxid
    save_config(config)
    logger.info(f"wxid 已设置为: {wxid}")


def show_wxid():
    """显示当前 wxid 信息"""
    config = load_config()
    configured = config.get("wxid", "")
    detected = detect_wxid()
    if configured:
        print(f"配置 wxid: {configured}")
    if detected:
        print(f"检测 wxid: {detected}")
    print(f"数据目录: {DATA_DIR}")
    if not configured and not detected:
        print("未找到 wxid，请手动设置: wechat config set-wxid <wxid>")


# ─── 重要群管理 ──────────────────────────────────────────────

def add_important_group(name: str, chatroom_id: str, alias: str = "",
                        priority: str = "normal", days: int = 3):
    config = load_config()
    config["important_groups"] = [
        g for g in config["important_groups"] if g["chatroom_id"] != chatroom_id
    ]
    config["important_groups"].append({
        "name": name, "chatroom_id": chatroom_id,
        "alias": alias or name[:10], "priority": priority,
        "summary_days": days
    })
    save_config(config)


# ─── 简报导出 ────────────────────────────────────────────────

def export_digest(cache: dict, days: int = None) -> str:
    """导出重要群消息摘要（供 Claude 总结用）"""
    config = load_config()
    groups = config.get("important_groups", [])
    if not groups:
        return "[!] 未配置重要群。请先添加：wechat important add \"群名\""

    contacts = resolve_contacts(cache)
    output = []

    for g in groups:
        d = days or g.get("summary_days", 3)
        msgs = get_messages(cache, g["chatroom_id"], days=d, contacts=contacts)
        if not msgs:
            output.append(f"\n## {g['name']}（最近{d}天无消息）")
            continue

        output.append(f"\n## {g['name']}（最近{d}天，{len(msgs)}条消息）")
        for m in msgs:
            sender = f"【{m['sender']}】" if m["sender"] else ""
            output.append(f"[{m['time']}] {sender}{m['content']}")

    return "\n".join(output)
