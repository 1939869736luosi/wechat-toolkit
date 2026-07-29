#!/usr/bin/env python3
"""
WeChat DB - 朋友圈（SNS/Moments）查询模块
浏览动态、按联系人查看、关键词搜索、点赞评论查看
"""
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Callable, Optional, TypedDict

from wechat_keys import get_db_base, get_key, sqlcipher_query, sanitize_sql_input, logger
from wechat_query import resolve_contacts

SNS_DEFAULT_LIMIT = 50
SNS_SCAN_LIMIT = 5000  # 时间过滤时的最大扫描行数，确保不遗漏
_SNS_DELIM = "|||DELIM|||"


# ─── 数据结构 ─────────────────────────────────────────────

class SNSMedia(TypedDict, total=False):
    type: str
    url: str
    thumb: str
    duration: str
    size: str


class SNSMoment(TypedDict, total=False):
    username: str
    nickname: str
    create_time: int
    time_str: str
    text: str
    private: bool
    is_top: bool
    location: str
    content_type: str
    media: list[SNSMedia]
    link_title: str
    link_url: str
    finder_nickname: str
    finder_desc: str
    source: str
    weapp_title: str
    weapp_url: str
    likes: list[dict]
    comments: list[dict]


# ─── 内容类型映射 ───────────────────────────────────────────

CONTENT_TYPE_MAP = {
    "1": "文字",
    "2": "图片",
    "3": "链接",
    "15": "小视频",
    "28": "视频号",
    "6": "文件",
}

MEDIA_TYPE_MAP = {
    "2": "图片",
    "6": "视频",
}


# ─── XML 解析 ──────────────────────────────────────────────

def _parse_sns_xml(xml_str: str) -> Optional[SNSMoment]:
    """解析朋友圈 XML 内容，提取结构化数据"""
    if not xml_str or not xml_str.strip():
        return None
    try:
        root = ET.fromstring(xml_str)
    except ET.ParseError:
        try:
            root = ET.fromstring(f"<root>{xml_str}</root>")
        except ET.ParseError:
            # 降级：用正则提取 contentDesc
            logger.debug("XML 解析失败，尝试正则降级提取")
            return _regex_fallback_parse(xml_str)

    tl = root.find(".//TimelineObject")
    if tl is None:
        return None

    # 基本信息
    data: SNSMoment = {
        "username": _text(tl, "username", ""),
        "create_time": _safe_timestamp(_text(tl, "createTime", "0")),
        "text": _text(tl, "contentDesc", ""),
        "private": _text(tl, "private", "0") == "1",
        "is_top": _text(tl, "isTop", "0") == "1",
    }

    # 格式化时间
    if data["create_time"]:
        data["time_str"] = datetime.fromtimestamp(
            data["create_time"]
        ).strftime("%Y-%m-%d %H:%M")
    else:
        data["time_str"] = ""

    # 地理位置
    loc = tl.find("location")
    if loc is not None:
        lat = loc.get("latitude", "0")
        lng = loc.get("longitude", "0")
        poi = loc.get("poiName", "")
        if poi or (lat != "0" and lng != "0"):
            data["location"] = poi or f"{lat},{lng}"

    # 内容类型和媒体
    co = tl.find("ContentObject")
    if co is not None:
        ctype = _text(co, "type", "1")
        data["content_type"] = CONTENT_TYPE_MAP.get(ctype, f"类型{ctype}")

        # 媒体列表
        media_list: list[SNSMedia] = []
        for media in co.findall(".//media"):
            mtype = _text(media, "type", "")
            url = _text(media, "url", "")
            thumb = _text(media, "thumb", "")
            duration = _text(media, "videoDuration", "")
            size = media.find("size")
            w = size.get("width", "") if size is not None else ""
            h = size.get("height", "") if size is not None else ""
            m: SNSMedia = {"type": MEDIA_TYPE_MAP.get(mtype, mtype)}
            if url:
                m["url"] = url
            if thumb:
                m["thumb"] = thumb
            # 只有视频类型才添加时长
            if duration and duration != "0" and mtype in ("6",):
                m["duration"] = f"{duration}秒"
            if w and h:
                m["size"] = f"{w}x{h}"
            media_list.append(m)
        if media_list:
            data["media"] = media_list

        # 链接分享
        title = _text(co, "title", "")
        content_url = _text(co, "contentUrl", "")
        if title:
            data["link_title"] = title
        if content_url:
            data["link_url"] = content_url

        # 视频号
        ff = co.find("finderFeed")
        if ff is not None:
            data["finder_nickname"] = _text(ff, "nickname", "")
            data["finder_desc"] = _text(ff, "desc", "")

        # 小程序分享
        weapp = co.find(".//weappinfo")
        if weapp is not None:
            wt = _text(weapp, "display_name", "") or _text(weapp, "appName", "")
            wu = _text(weapp, "pagePath", "")
            if wt:
                data["weapp_title"] = wt
            if wu:
                data["weapp_url"] = wu

    # 发布来源
    source_tag = tl.find(".//appInfo/appName")
    if source_tag is not None and source_tag.text:
        data["source"] = source_tag.text.strip()

    # 点赞列表
    likes = []
    for uc in root.findall(".//like_user_list/user_comment"):
        likes.append({
            "username": _text(uc, "username", ""),
            "nickname": _text(uc, "nickname", ""),
        })
    if likes:
        data["likes"] = likes

    # 评论列表
    comments = []
    for uc in root.findall(".//comment_user_list/user_comment"):
        c = {
            "username": _text(uc, "username", ""),
            "nickname": _text(uc, "nickname", ""),
            "content": _text(uc, "content", ""),
        }
        ref = _text(uc, "ref_username", "")
        if ref:
            ref_nick = _text(uc, "ref_nickname", "")
            c["reply_to"] = ref_nick or ref
        comments.append(c)
    if comments:
        data["comments"] = comments

    # 昵称（来自 LocalExtraInfo）
    nickname = root.findtext(".//LocalExtraInfo/nickname") or ""
    if nickname:
        data["nickname"] = nickname

    return data


def _regex_fallback_parse(xml_str: str) -> Optional[SNSMoment]:
    """XML 解析失败时，用正则降级提取关键字段"""
    text_match = re.search(r"<contentDesc>(.*?)</contentDesc>", xml_str, re.DOTALL)
    time_match = re.search(r"<createTime>(\d+)</createTime>", xml_str)
    user_match = re.search(r"<username>(.*?)</username>", xml_str)

    if not text_match and not time_match:
        return None

    ts = _safe_timestamp(time_match.group(1)) if time_match else 0
    data: SNSMoment = {
        "username": user_match.group(1) if user_match else "",
        "create_time": ts,
        "text": text_match.group(1) if text_match else "",
        "time_str": datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "",
        "private": False,
        "is_top": False,
    }
    return data


def _safe_timestamp(ts_str: str) -> int:
    """安全的时间戳转换，防溢出"""
    try:
        ts = int(ts_str)
        # 合理范围：2010-01-01 ~ 2100-01-01
        if ts < 1262304000 or ts > 4102444800:
            return 0
        return ts
    except (ValueError, OverflowError):
        return 0


def _text(elem, tag: str, default: str = "") -> str:
    """安全获取 XML 子元素文本"""
    child = elem.find(tag)
    return child.text.strip() if child is not None and child.text else default


# ─── 通用查询+解析 ────────────────────────────────────────

def _fetch_and_parse_moments(
    cache: dict,
    sql: str,
    limit: int = SNS_DEFAULT_LIMIT,
    filter_fn: Optional[Callable[[SNSMoment], bool]] = None,
    time_boundary: int = 0,
    timeout: int = 30,
) -> list[SNSMoment]:
    """通用的查询→解析→过滤→收集逻辑

    Args:
        time_boundary: 时间下界（unix timestamp）。设置后会扫描到该时间边界，
                       而非仅靠 limit 截断，确保时间范围内的数据不遗漏。
                       limit=0 表示不限数量，收集全部匹配项。
    """
    db_base = get_db_base()
    key = get_key(cache, "sns/sns.db")
    if not key:
        logger.error("未找到 sns.db 密钥")
        return []

    db_path = os.path.join(db_base, "sns/sns.db")
    logger.info(f"查询朋友圈: limit={limit}, time_boundary={time_boundary}")

    result = sqlcipher_query(db_path, key, sql, timeout=timeout)
    if not result:
        logger.info("查询结果为空")
        return []

    moments: list[SNSMoment] = []
    for line in result.split("\n"):
        line = line.strip()
        if not line or line == "ok":
            continue
        data = _parse_sns_xml(line)
        if not data:
            continue
        # 时间边界模式：遇到早于边界的记录就停止扫描
        if time_boundary and data["create_time"] and data["create_time"] < time_boundary:
            break
        if filter_fn and not filter_fn(data):
            continue
        moments.append(data)
        if limit > 0 and len(moments) >= limit:
            break

    logger.info(f"解析完成: {len(moments)} 条动态")
    return moments


# ─── 格式化输出 ─────────────────────────────────────────────

def format_moment(data: SNSMoment, contacts: dict = None, verbose: bool = False) -> str:
    """格式化单条朋友圈为可读字符串"""
    lines = []

    # 发布者和时间
    name = data.get("nickname", "")
    if not name and contacts:
        name = contacts.get(data.get("username", ""), "")
    if not name:
        name = data.get("username", "") or "未知用户"

    header = f"[{data.get('time_str', '')}] {name}"
    if data.get("is_top"):
        header += " 📌"
    if data.get("private"):
        header += " 🔒"
    lines.append(header)

    # 文案
    text = data.get("text", "").strip()
    if text:
        if not verbose and len(text) > 200:
            text = text[:200] + "..."
        lines.append(f"  {text}")

    # 内容类型提示
    media = data.get("media", [])
    if media:
        media_desc = ", ".join(
            f"{m['type']}" + (f"({m['duration']})" if m.get("duration") else "")
            for m in media
        )
        lines.append(f"  [{media_desc}]")
    else:
        ct = data.get("content_type", "")
        if ct and ct != "文字":
            extra = ""
            if data.get("link_title"):
                extra = f": {data['link_title']}"
            elif data.get("finder_nickname"):
                extra = f": {data['finder_nickname']}"
            elif data.get("weapp_title"):
                extra = f": {data['weapp_title']}"
            lines.append(f"  [{ct}{extra}]")

    # 位置
    if data.get("location"):
        lines.append(f"  📍 {data['location']}")

    # 来源
    if data.get("source") and verbose:
        lines.append(f"  via {data['source']}")

    # 点赞
    likes = data.get("likes", [])
    if likes:
        like_names = [l["nickname"] or l["username"] for l in likes[:10]]
        suffix = f" 等{len(likes)}人" if len(likes) > 10 else ""
        lines.append(f"  ❤️ {', '.join(like_names)}{suffix}")

    # 评论
    comments = data.get("comments", [])
    if comments:
        lines.append(f"  💬 {len(comments)}条评论:")
        for c in comments[:5]:
            cn = c["nickname"] or c["username"]
            reply = f" → {c['reply_to']}" if c.get("reply_to") else ""
            lines.append(f"    {cn}{reply}: {c['content']}")
        if len(comments) > 5:
            lines.append(f"    ...还有{len(comments) - 5}条")

    return "\n".join(lines)


def format_moment_compact(data: SNSMoment, contacts: dict = None) -> str:
    """紧凑格式：一条动态一行（时间+人+前50字+互动数）"""
    name = data.get("nickname", "")
    if not name and contacts:
        name = contacts.get(data.get("username", ""), "")
    if not name:
        name = data.get("username", "") or "未知用户"

    text = data.get("text", "").strip().replace("\n", " ")
    if len(text) > 50:
        text = text[:50] + "…"

    likes_count = len(data.get("likes", []))
    comments_count = len(data.get("comments", []))
    interact = ""
    if likes_count or comments_count:
        parts = []
        if likes_count:
            parts.append(f"❤️{likes_count}")
        if comments_count:
            parts.append(f"💬{comments_count}")
        interact = f" [{' '.join(parts)}]"

    return f"{data.get('time_str', '')} | {name} | {text}{interact}"


# ─── 导出 ─────────────────────────────────────────────────

def export_moments_md(moments: list[SNSMoment], contacts: dict = None, title: str = "朋友圈动态") -> str:
    """将动态列表导出为 Markdown 格式"""
    lines = [f"# {title}", f"", f"导出时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}", f"共 {len(moments)} 条动态", ""]

    for i, m in enumerate(moments, 1):
        name = m.get("nickname", "")
        if not name and contacts:
            name = contacts.get(m.get("username", ""), "")
        if not name:
            name = m.get("username", "") or "未知用户"

        lines.append(f"## {i}. {name} — {m.get('time_str', '')}")
        lines.append("")

        text = m.get("text", "").strip()
        if text:
            lines.append(text)
            lines.append("")

        ct = m.get("content_type", "")
        media = m.get("media", [])
        if media:
            for med in media:
                lines.append(f"- [{med['type']}] {med.get('url', '')}")
            lines.append("")
        elif ct and ct != "文字":
            extra = m.get("link_title", "") or m.get("finder_nickname", "") or m.get("weapp_title", "")
            lines.append(f"- [{ct}] {extra}")
            lines.append("")

        if m.get("location"):
            lines.append(f"📍 {m['location']}")
            lines.append("")

        likes = m.get("likes", [])
        comments = m.get("comments", [])
        if likes:
            like_names = [l["nickname"] or l["username"] for l in likes]
            lines.append(f"❤️ {', '.join(like_names)}")
        if comments:
            for c in comments:
                cn = c["nickname"] or c["username"]
                reply = f" → {c['reply_to']}" if c.get("reply_to") else ""
                lines.append(f"💬 {cn}{reply}: {c['content']}")

        lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines)


# ─── 查询函数 ──────────────────────────────────────────────

def get_sns_timeline(
    cache: dict,
    days: int = 7,
    limit: int = SNS_DEFAULT_LIMIT,
    contacts: dict = None,
) -> list[SNSMoment]:
    """获取朋友圈时间线

    limit=0 表示获取时间范围内的全部动态（不截断）。
    """
    since = int(time.time()) - days * 86400

    # 用 SNS_SCAN_LIMIT 扫描足够多的行，靠 time_boundary 精确截止
    sql = f"SELECT content FROM SnsTimeLine ORDER BY tid DESC LIMIT {SNS_SCAN_LIMIT};"

    return _fetch_and_parse_moments(
        cache, sql, limit=limit,
        time_boundary=since,
        timeout=60,
    )


def get_user_moments(
    cache: dict,
    user_pattern: str,
    days: int = 30,
    limit: int = SNS_DEFAULT_LIMIT,
    contacts: dict = None,
) -> tuple[str, list[SNSMoment]]:
    """查看某人的朋友圈，按昵称/备注模糊匹配"""
    if contacts is None:
        contacts = resolve_contacts(cache)

    target_wxid = ""
    target_name = ""
    safe_pattern = user_pattern.lower()

    for wxid, name in contacts.items():
        if safe_pattern in name.lower():
            target_wxid = wxid
            target_name = name
            break

    if not target_wxid:
        if user_pattern.startswith("wxid_"):
            target_wxid = user_pattern
            target_name = contacts.get(user_pattern, user_pattern)
        else:
            return user_pattern, []

    since = int(time.time()) - days * 86400
    safe_wxid = sanitize_sql_input(target_wxid)

    sql = (
        f"SELECT content FROM SnsTimeLine "
        f"WHERE user_name = '{safe_wxid}' "
        f"ORDER BY tid DESC LIMIT {SNS_SCAN_LIMIT};"
    )

    moments = _fetch_and_parse_moments(
        cache, sql, limit=limit,
        time_boundary=since,
    )
    return target_name, moments


def search_moments(
    cache: dict,
    keyword: str,
    limit: int = 30,
    contacts: dict = None,
) -> list[SNSMoment]:
    """搜索朋友圈内容（文案关键词匹配）"""
    safe_kw = sanitize_sql_input(keyword)

    sql = (
        f"SELECT content FROM SnsTimeLine "
        f"WHERE content LIKE '%<contentDesc>%{safe_kw}%</contentDesc>%' "
        f"ORDER BY tid DESC LIMIT {SNS_SCAN_LIMIT};"
    )

    return _fetch_and_parse_moments(cache, sql, limit=limit)


def get_sns_notifications(
    cache: dict,
    limit: int = 30,
    contacts: dict = None,
) -> list[dict]:
    """获取朋友圈互动通知（点赞/评论）"""
    db_base = get_db_base()
    key = get_key(cache, "sns/sns.db")
    if not key:
        return []

    db_path = os.path.join(db_base, "sns/sns.db")
    logger.info(f"查询朋友圈通知: limit={limit}")

    result = sqlcipher_query(
        db_path, key,
        f".separator '{_SNS_DELIM}'\n"
        f"SELECT datetime(create_time,'unixepoch','localtime'), type, "
        f"from_nickname, to_nickname, content, from_username, feed_id "
        f"FROM SnsMessage_tmp3 "
        f"ORDER BY create_time DESC LIMIT {limit};",
        timeout=15,
    )
    if not result:
        return []

    notifications = []
    for line in result.split("\n"):
        delimiter = _SNS_DELIM if _SNS_DELIM in line else "|"
        parts = line.split(delimiter, 6)
        if len(parts) < 4:
            continue
        ntype = parts[1].strip()
        notif = {
            "time": parts[0].strip(),
            "type": "点赞" if ntype == "1" else "评论",
            "from": parts[2].strip() or "未知用户",
            "to": parts[3].strip() or "未知用户",
            "content": parts[4].strip() if len(parts) > 4 else "",
        }
        if len(parts) > 5:
            notif["from_username"] = parts[5].strip()
        if len(parts) > 6:
            notif["feed_id"] = parts[6].strip()
        notifications.append(notif)

    logger.info(f"获取通知: {len(notifications)} 条")
    return notifications


def get_sns_stats(cache: dict, contacts: dict = None) -> dict:
    """获取朋友圈统计信息"""
    db_base = get_db_base()
    key = get_key(cache, "sns/sns.db")
    if not key:
        return {}

    db_path = os.path.join(db_base, "sns/sns.db")
    logger.info("查询朋友圈统计")

    # 总数
    total = sqlcipher_query(
        db_path, key,
        "SELECT count(*) FROM SnsTimeLine;",
    )
    total_count = 0
    for line in total.split("\n"):
        line = line.strip()
        if line.isdigit():
            total_count = int(line)
            break

    # 发布最多的用户
    result = sqlcipher_query(
        db_path, key,
        f".separator '{_SNS_DELIM}'\n"
        f"SELECT user_name, count(*) as cnt FROM SnsTimeLine "
        f"GROUP BY user_name ORDER BY cnt DESC LIMIT 20;",
        timeout=15,
    )

    top_users = []
    if contacts is None:
        contacts = resolve_contacts(cache)
    for line in result.split("\n"):
        delimiter = _SNS_DELIM if _SNS_DELIM in line else "|"
        parts = line.split(delimiter, 1)
        if len(parts) >= 2:
            wxid = parts[0].strip()
            cnt = parts[1].strip()
            name = contacts.get(wxid, wxid)
            top_users.append({"name": name, "count": cnt})

    logger.info(f"统计完成: 总计 {total_count} 条")
    return {"total": total_count, "top_users": top_users[:15]}
