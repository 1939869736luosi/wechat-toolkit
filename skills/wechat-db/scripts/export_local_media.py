#!/usr/bin/env python3
"""Local-only reusable WeChat media export helper.

The script intentionally never prints database keys or internal contact ids.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Iterable


SCRIPT_DIR = Path(__file__).resolve().parent
DELIMITER = "|||MEDIA_DELIM|||"
MEDIA_TYPES = (3, 34, 43, 25769803825)


def find_toolkit_root() -> Path:
    candidates = []
    configured = os.environ.get("WECHAT_TOOLKIT_ROOT", "").strip()
    if configured:
        candidates.append(Path(configured).expanduser())
    candidates.append(SCRIPT_DIR.parents[2])
    for candidate in candidates:
        if (candidate / "src" / "wechat_keys.py").is_file():
            return candidate
    raise RuntimeError(
        "Unable to locate the full wechat-toolkit source; set "
        "WECHAT_TOOLKIT_ROOT to the directory containing src/wechat_keys.py"
    )


TOOLKIT_ROOT = find_toolkit_root()
TOOLKIT_SRC = TOOLKIT_ROOT / "src"
sys.path.insert(0, str(TOOLKIT_SRC))

from wechat_keys import (  # noqa: E402
    KEYS_CACHE as WECHAT_KEYS_CACHE,
    SQLCIPHER,
    get_db_base,
    logger,
    sqlcipher_query,
)
from wechat_query import (  # noqa: E402
    _build_chat_lookup,
    _find_dbs_for_table,
    _find_msg_table,
    _get_msg_dbs,
    find_contact,
    find_group,
    list_groups,
)

for handler in logger.handlers:
    if isinstance(handler, logging.StreamHandler) and not isinstance(
        handler, logging.FileHandler
    ):
        handler.setLevel(logging.WARNING)


def find_key_cache() -> Path:
    candidates = []
    configured = os.environ.get("WECHAT_TOOLKIT_DATA", "").strip()
    if configured:
        candidates.append(Path(configured).expanduser() / "keys_cache.json")
    candidates.extend(
        [
            Path(WECHAT_KEYS_CACHE),
            Path("~/.wechat-toolkit/keys_cache.json").expanduser(),
            Path("~/.claude/skill-data/wechat-db/keys_cache.json").expanduser(),
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "No existing keys_cache.json found; validate or refresh keys with "
        "the toolkit before exporting media"
    )


def load_cache() -> dict[str, str]:
    with find_key_cache().open("r", encoding="utf-8") as handle:
        return json.load(handle)


def resolve_contact(cache: dict[str, str], name: str) -> str:
    matches = find_contact(cache, name)
    exact = [
        username
        for username, display_name in matches
        if display_name == name or username == name
    ]
    if len(exact) != 1:
        raise RuntimeError(
            f"Expected one exact contact named {name!r}, found {len(exact)}"
        )
    return exact[0]


def resolve_group(cache: dict[str, str], name: str) -> str:
    matches = find_group(cache, name)
    if name.endswith("@chatroom"):
        matches.extend(list_groups(cache))
    exact = [
        username
        for username, display_name in matches
        if display_name == name or username == name
    ]
    if len(exact) != 1:
        raise RuntimeError(
            f"Expected one exact group named {name!r}, found {len(exact)}"
        )
    return exact[0]


def existing_message_tables(cache: dict[str, str]) -> set[str]:
    """Read each message shard once and return chats with local history."""
    tables: set[str] = set()
    db_base = Path(get_db_base())
    for rel in _get_msg_dbs(cache):
        output = sqlcipher_query(
            str(db_base / rel),
            cache[rel],
            "SELECT name FROM sqlite_master "
            "WHERE type='table' AND name LIKE 'Msg_%';",
            timeout=120,
        )
        tables.update(line.strip() for line in output.splitlines() if line.strip())
    return tables


def discover_local_targets(
    cache: dict[str, str], scopes: set[str]
) -> list[dict[str, str]]:
    """Discover named private/group chats that have a local message table."""
    tables = existing_message_tables(cache)
    lookup = _build_chat_lookup(cache)
    targets = []
    for table, item in lookup.items():
        scope = str(item.get("scope") or "unknown")
        if table not in tables or scope not in scopes:
            continue
        chat_id = str(item.get("chat_id") or "")
        if not chat_id:
            continue
        targets.append(
            {
                "chat_id": chat_id,
                "name": str(item.get("chat_name") or "未命名会话"),
                "scope": scope,
            }
        )
    targets.sort(key=lambda item: (item["scope"], item["name"]))
    return targets


def select_targets(
    cache: dict[str, str],
    contacts: list[str],
    groups: list[str],
    all_private_chats: bool,
    all_groups: bool,
    all_chats: bool,
) -> list[dict[str, str]]:
    batch_flags = sum((all_private_chats, all_groups, all_chats))
    if batch_flags > 1 or (batch_flags and (contacts or groups)):
        raise RuntimeError(
            "Choose named --contact/--group targets or one all-chat selector"
        )
    if all_private_chats or all_groups or all_chats:
        scopes = set()
        if all_private_chats or all_chats:
            scopes.add("private")
        if all_groups or all_chats:
            scopes.add("group")
        return discover_local_targets(cache, scopes)

    targets = []
    for name in contacts:
        targets.append(
            {
                "chat_id": resolve_contact(cache, name),
                "name": name,
                "scope": "private",
            }
        )
    for name in groups:
        targets.append(
            {
                "chat_id": resolve_group(cache, name),
                "name": name,
                "scope": "group",
            }
        )
    deduplicated = {}
    for target in targets:
        deduplicated[target["chat_id"]] = target
    return list(deduplicated.values())


def inspect_schema(cache: dict[str, str], chat_id: str) -> None:
    table = _find_msg_table(chat_id)
    db_base = Path(get_db_base())
    matches = _find_dbs_for_table(cache, table)
    print(f"matched_message_databases={len(matches)}")
    for rel, key in matches:
        db_path = db_base / rel
        schema = sqlcipher_query(
            str(db_path),
            key,
            f"PRAGMA table_info('{table}');",
            timeout=30,
        )
        count = sqlcipher_query(
            str(db_path),
            key,
            f"SELECT count(*) FROM '{table}';",
            timeout=30,
        )
        print(f"database={rel} rows={count.strip()}")
        print(schema)


def inspect_stats(cache: dict[str, str], chat_id: str) -> None:
    table = _find_msg_table(chat_id)
    db_base = Path(get_db_base())
    matches = _find_dbs_for_table(cache, table)
    total = 0
    combined: dict[int, int] = {}
    for rel, key in matches:
        db_path = db_base / rel
        output = sqlcipher_query(
            str(db_path),
            key,
            f"SELECT local_type, count(*) FROM '{table}' "
            "GROUP BY local_type ORDER BY count(*) DESC;",
            timeout=60,
        )
        db_total = 0
        print(f"database={rel}")
        for line in output.splitlines():
            parts = line.split("|", 1)
            if len(parts) != 2:
                continue
            try:
                local_type = int(parts[0])
                count = int(parts[1])
            except ValueError:
                continue
            db_total += count
            combined[local_type] = combined.get(local_type, 0) + count
            print(f"  local_type={local_type} count={count}")
        total += db_total
        print(f"  total={db_total}")
    print("combined")
    for local_type, count in sorted(
        combined.items(), key=lambda item: (-item[1], item[0])
    ):
        print(f"  local_type={local_type} count={count}")
    print(f"  total={total}")


def inspect_media_schema(cache: dict[str, str]) -> None:
    db_base = Path(get_db_base())
    for rel in ("hardlink/hardlink.db", "message/media_0.db"):
        key = cache.get(rel)
        if not key:
            print(f"database={rel} missing_key=true")
            continue
        db_path = db_base / rel
        tables = sqlcipher_query(
            str(db_path),
            key,
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;",
            timeout=30,
        )
        print(f"database={rel}")
        for table in tables.splitlines():
            if not table:
                continue
            schema = sqlcipher_query(
                str(db_path),
                key,
                f"PRAGMA table_info('{table}');",
                timeout=30,
            )
            count = sqlcipher_query(
                str(db_path),
                key,
                f"SELECT count(*) FROM '{table}';",
                timeout=30,
            )
            print(f"table={table} rows={count.strip()}")
            print(schema)


def _read_varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while offset < len(data) and shift < 70:
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, offset
        shift += 7
    raise ValueError("invalid protobuf varint")


def _protobuf_fields(data: bytes) -> Iterable[tuple[int, int, object]]:
    offset = 0
    while offset < len(data):
        tag, offset = _read_varint(data, offset)
        field_number = tag >> 3
        wire_type = tag & 7
        if wire_type == 0:
            value, offset = _read_varint(data, offset)
        elif wire_type == 1:
            value = data[offset : offset + 8]
            offset += 8
        elif wire_type == 2:
            length, offset = _read_varint(data, offset)
            value = data[offset : offset + length]
            offset += length
        elif wire_type == 5:
            value = data[offset : offset + 4]
            offset += 4
        else:
            raise ValueError(f"unsupported protobuf wire type: {wire_type}")
        yield field_number, wire_type, value


def _protobuf_bytes_field(data: bytes, field_number: int) -> bytes:
    found = b""
    try:
        for current, wire_type, value in _protobuf_fields(data):
            if current == field_number and wire_type == 2:
                found = bytes(value)
    except ValueError:
        return b""
    return found


def packed_media_md5(data: bytes, local_type: int) -> str:
    nested_field = 3 if local_type == 3 else 4
    md5_field = 4 if local_type == 3 else 8
    nested = _protobuf_bytes_field(data, nested_field)
    value = _protobuf_bytes_field(nested, md5_field)
    text = value.decode("ascii", errors="ignore").lower()
    if re.fullmatch(r"[0-9a-f]{32}", text):
        return text
    printable = "".join(chr(byte) if 32 <= byte < 127 else " " for byte in data)
    match = re.search(r"\b[0-9a-fA-F]{32}\b", printable)
    return match.group(0).lower() if match else ""


def decode_hex(value: str) -> bytes:
    try:
        return bytes.fromhex(value) if value else b""
    except ValueError:
        return b""


def decode_message_content(message_hex: str, compress_hex: str) -> str:
    candidates = [decode_hex(message_hex), decode_hex(compress_hex)]
    for raw in candidates:
        if not raw:
            continue
        if raw.startswith(b"\x28\xb5\x2f\xfd"):
            result = subprocess.run(
                ["/opt/homebrew/bin/zstd", "-q", "-d", "-c"],
                input=raw,
                capture_output=True,
                timeout=30,
            )
            if result.returncode == 0:
                raw = result.stdout
        text = raw.decode("utf-8", errors="ignore").strip("\x00 \r\n")
        if text:
            return text
    return ""


def parse_app_file(content: str) -> tuple[str, str]:
    md5_value = ""
    title = ""
    if content:
        try:
            root = ET.fromstring(content)
            md5_value = (root.findtext(".//appmsg/md5") or "").strip().lower()
            title = (root.findtext(".//appmsg/title") or "").strip()
        except ET.ParseError:
            match = re.search(r"<md5>([0-9a-fA-F]{32})</md5>", content)
            if match:
                md5_value = match.group(1).lower()
            match = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", content)
            if match:
                title = match.group(1).strip()
    if not re.fullmatch(r"[0-9a-f]{32}", md5_value):
        md5_value = ""
    return md5_value, title


def query_media_messages(
    cache: dict[str, str], chat_id: str
) -> list[dict[str, object]]:
    table = _find_msg_table(chat_id)
    db_base = Path(get_db_base())
    matches = _find_dbs_for_table(cache, table)
    rows: list[dict[str, object]] = []
    type_sql = ",".join(str(value) for value in MEDIA_TYPES)
    for rel, key in matches:
        output = sqlcipher_query(
            str(db_base / rel),
            key,
            f".separator '{DELIMITER}'\n"
            "SELECT local_id, server_id, local_type, create_time, "
            "hex(packed_info_data), hex(message_content), hex(compress_content) "
            f"FROM '{table}' WHERE local_type IN ({type_sql}) "
            "ORDER BY sort_seq;",
            timeout=180,
        )
        shard = Path(rel).stem
        for line in output.splitlines():
            parts = line.split(DELIMITER)
            if len(parts) != 7:
                continue
            try:
                local_id = int(parts[0])
                server_id = int(parts[1])
                local_type = int(parts[2])
                create_time = int(parts[3])
            except ValueError:
                continue
            packed = decode_hex(parts[4])
            md5_value = (
                packed_media_md5(packed, local_type)
                if local_type in (3, 43)
                else ""
            )
            title = ""
            if local_type == 25769803825:
                content = decode_message_content(parts[5], parts[6])
                md5_value, title = parse_app_file(content)
            rows.append(
                {
                    "id": f"{shard}-{local_id}",
                    "server_id": server_id,
                    "local_type": local_type,
                    "create_time": create_time,
                    "md5": md5_value,
                    "title": title,
                }
            )
    rows.sort(key=lambda row: (int(row["create_time"]), str(row["id"])))
    return rows


def load_hardlink_catalog(
    cache: dict[str, str],
) -> dict[tuple[str, str], list[dict[str, object]]]:
    rel = "hardlink/hardlink.db"
    key = cache.get(rel)
    if not key:
        return {}
    db_path = Path(get_db_base()) / rel
    statements = []
    for media_type in ("image", "video", "file"):
        table = f"{media_type}_hardlink_info_v4"
        statements.append(
            "SELECT "
            f"'{media_type}', lower(f.md5), hex(f.file_name), f.file_size, "
            "hex(IFNULL(d1.username,'')), hex(IFNULL(d2.username,'')) "
            f"FROM {table} f "
            "LEFT JOIN dir2id d1 ON d1.rowid=f.dir1 "
            "LEFT JOIN dir2id d2 ON d2.rowid=f.dir2"
        )
    output = sqlcipher_query(
        str(db_path),
        key,
        f".separator '{DELIMITER}'\n" + " UNION ALL ".join(statements) + ";",
        timeout=120,
    )
    catalog: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for line in output.splitlines():
        parts = line.split(DELIMITER)
        if len(parts) != 6:
            continue
        media_type, md5_value = parts[:2]
        if not re.fullmatch(r"[0-9a-f]{32}", md5_value):
            continue
        try:
            file_name = bytes.fromhex(parts[2]).decode("utf-8", errors="replace")
            size = int(parts[3] or 0)
            dir1 = bytes.fromhex(parts[4]).decode("utf-8", errors="replace")
            dir2 = bytes.fromhex(parts[5]).decode("utf-8", errors="replace")
        except (ValueError, UnicodeDecodeError):
            continue
        catalog[(media_type, md5_value)].append(
            {
                "file_name": file_name,
                "size": size,
                "dir1": dir1,
                "dir2": dir2,
            }
        )
    return catalog


def hardlink_source(
    account_root: Path, media_type: str, entry: dict[str, object]
) -> Path:
    file_name = str(entry["file_name"])
    dir1 = str(entry["dir1"])
    dir2 = str(entry["dir2"])
    if media_type == "image":
        return account_root / "msg" / "attach" / dir1 / dir2 / "Img" / file_name
    if media_type == "video":
        return account_root / "msg" / "video" / dir1 / file_name
    return account_root / "msg" / "file" / dir1 / file_name


def safe_name(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[\x00-\x1f/:*?\"<>|]+", "_", value).strip(" .")
    return (cleaned[:120] or fallback)


IMAGE_MAGICS = (
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"GIF8", "gif"),
    (b"II*\x00", "tiff"),
    (b"MM\x00*", "tiff"),
    (b"BM", "bmp"),
    (b"RIFF", "webp"),
)


def image_extension(data: bytes) -> str:
    for magic, extension in IMAGE_MAGICS:
        if data.startswith(magic):
            if extension == "webp" and data[8:12] != b"WEBP":
                continue
            return extension
    return ""


def decrypt_v4(data: bytes, aes_key: bytes) -> tuple[bytes, str]:
    if len(data) < 15:
        return b"", "v4_too_short"
    aes_size = struct.unpack_from("<I", data, 6)[0]
    xor_size = struct.unpack_from("<I", data, 10)[0]
    file_data = data[15:]
    aligned = aes_size + (16 - aes_size % 16)
    if aligned > len(file_data) or xor_size > len(file_data) - aligned:
        return b"", "v4_invalid_lengths"
    aes_part = file_data[:aligned]
    if len(aes_key) != 16:
        return b"", "v4_invalid_aes_key"
    key_hex = aes_key.hex()
    result = subprocess.run(
        [
            "/opt/homebrew/bin/openssl",
            "enc",
            "-d",
            "-aes-128-ecb",
            "-K",
            key_hex,
            "-nopad",
        ],
        input=aes_part,
        capture_output=True,
        timeout=30,
    )
    if result.returncode != 0:
        return b"", "v4_aes_failed"
    decrypted = result.stdout
    if decrypted:
        pad = decrypted[-1]
        if 0 < pad <= 16 and decrypted.endswith(bytes([pad]) * pad):
            decrypted = decrypted[:-pad]
    remaining = file_data[aligned:]
    raw_length = len(remaining) - xor_size
    raw_middle = remaining[:raw_length]
    xor_tail = remaining[raw_length:]
    xor_key = 0x37
    if len(xor_tail) >= 2:
        first = xor_tail[-2] ^ 0xFF
        second = xor_tail[-1] ^ 0xD9
        if first == second:
            xor_key = first
    decoded_tail = bytes(byte ^ xor_key for byte in xor_tail)
    output = decrypted[:aes_size] + raw_middle + decoded_tail
    extension = image_extension(output)
    return (output, "") if extension else (b"", "v4_bad_magic")


def decode_image_file(source: Path) -> tuple[bytes, str, str]:
    data = source.read_bytes()
    extension = image_extension(data)
    if extension:
        return data, extension, ""
    if data.startswith(b"\x07\x08V1\x08\x07"):
        decoded, error = decrypt_v4(data, b"cfcd208495d565ef")
        extension = image_extension(decoded)
        return decoded, extension, error
    if data.startswith(b"\x07\x08V2\x08\x07"):
        return b"", "", "v4_v2_aes_key_unavailable"
    for magic, candidate_extension in IMAGE_MAGICS:
        if len(data) >= len(magic):
            key = data[0] ^ magic[0]
            if all((data[index] ^ key) == byte for index, byte in enumerate(magic)):
                decoded = bytes(byte ^ key for byte in data)
                if image_extension(decoded):
                    return decoded, candidate_extension, ""
    return b"", "", "unknown_image_format"


def scan_image_aes_key(wechat_pid: int, image_dir: Path) -> bytes:
    helper = Path(
        "/Applications/WeFlow.app/Contents/Resources/resources/image_scan_helper"
    )
    template = None
    for candidate in image_dir.glob("*"):
        try:
            with candidate.open("rb") as handle:
                header = handle.read(31)
        except OSError:
            continue
        if header.startswith(b"\x07\x08V2\x08\x07") and len(header) >= 31:
            template = header
            break
    if template is None:
        raise RuntimeError("No V2 image template found")
    result = subprocess.run(
        [str(helper), str(wechat_pid), template[15:31].hex()],
        capture_output=True,
        text=True,
        timeout=180,
    )
    try:
        payload = json.loads(result.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        raise RuntimeError("Image key scanner returned invalid output") from exc
    if not payload.get("success"):
        raise RuntimeError(str(payload.get("error") or "Image key scan failed"))
    key = str(payload.get("aesKey") or "")[:16].encode("ascii", errors="ignore")
    if len(key) != 16:
        raise RuntimeError("Image key scanner returned an invalid key")
    return key


def decode_exported_v2_images(
    output: Path, wechat_pid: int
) -> dict[str, int]:
    raw_dir = output / "图片-原始缓存"
    decoded_dir = output / "图片-可查看"
    decoded_dir.mkdir(parents=True, exist_ok=True)
    aes_key = scan_image_aes_key(wechat_pid, raw_dir)
    converted = 0
    failed = 0
    total = 0
    for index, source in enumerate(raw_dir.glob("*"), 1):
        try:
            data = source.read_bytes()
        except OSError:
            continue
        if not data.startswith(b"\x07\x08V2\x08\x07"):
            continue
        total += 1
        decoded, error = decrypt_v4(data, aes_key)
        extension = image_extension(decoded)
        if decoded and extension:
            target = decoded_dir / f"{source.stem}.{extension}"
            if not target.exists():
                target.write_bytes(decoded)
            converted += 1
        else:
            failed += 1
        if index % 500 == 0:
            print(f"image_decode_processed={index}", flush=True)
    result = {"total": total, "converted": converted, "failed": failed}
    summary_path = output / "summary.json"
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        summary["v2_image_decode"] = result
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return result


def timestamp_label(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%Y%m%d-%H%M%S")


def copy_cached_asset(
    source: Path, target_dir: Path, timestamp: int, message_id: str
) -> Path:
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / safe_name(
        f"{timestamp_label(timestamp)}_{message_id}_{source.name}",
        f"{message_id}.bin",
    )
    suffix = 1
    while target.exists() and target.stat().st_size != source.stat().st_size:
        target = target.with_name(f"{target.stem}_{suffix}{target.suffix}")
        suffix += 1
    if not target.exists():
        shutil.copy2(source, target)
    return target


def decrypt_database_to_plain(source: Path, key: str, target: Path) -> None:
    escaped_target = str(target).replace("'", "''")
    sql = (
        f"PRAGMA key=\"x'{key}'\";\n"
        "PRAGMA cipher_compatibility = 4;\n"
        f"ATTACH DATABASE '{escaped_target}' AS plaintext KEY '';\n"
        "SELECT sqlcipher_export('plaintext');\n"
        "DETACH DATABASE plaintext;\n"
    )
    result = subprocess.run(
        [SQLCIPHER, str(source)],
        input=sql.encode(),
        capture_output=True,
        timeout=300,
    )
    if result.returncode != 0 or not target.exists():
        raise RuntimeError("Unable to create temporary plaintext media database")


def export_voices(
    cache: dict[str, str],
    rows: list[dict[str, object]],
    output: Path,
) -> dict[int, str]:
    voice_rows = [row for row in rows if row["local_type"] == 34]
    wanted = {int(row["server_id"]) for row in voice_rows if int(row["server_id"])}
    if not wanted:
        return {}
    rel = "message/media_0.db"
    key = cache.get(rel)
    if not key:
        return {}
    raw_dir = output / "语音-SILK原始缓存"
    raw_dir.mkdir(parents=True, exist_ok=True)
    by_server: dict[int, list[dict[str, object]]] = defaultdict(list)
    for row in voice_rows:
        by_server[int(row["server_id"])].append(row)
    exported: dict[int, str] = {}
    with tempfile.TemporaryDirectory(prefix="wechat-media-voice-") as temp_dir:
        plain_db = Path(temp_dir) / "media_plain.db"
        decrypt_database_to_plain(Path(get_db_base()) / rel, key, plain_db)
        connection = sqlite3.connect(str(plain_db))
        try:
            ids = sorted(wanted)
            for start in range(0, len(ids), 500):
                chunk = ids[start : start + 500]
                placeholders = ",".join("?" for _ in chunk)
                query = (
                    "SELECT svr_id, voice_data FROM VoiceInfo "
                    f"WHERE svr_id IN ({placeholders})"
                )
                for server_id, voice_data in connection.execute(query, chunk):
                    if not voice_data:
                        continue
                    row = by_server[int(server_id)][0]
                    name = safe_name(
                        f"{timestamp_label(int(row['create_time']))}_"
                        f"{row['id']}_{server_id}.silk",
                        f"{row['id']}.silk",
                    )
                    target = raw_dir / name
                    if not target.exists():
                        target.write_bytes(bytes(voice_data))
                    exported[int(server_id)] = str(target.relative_to(output))
        finally:
            connection.close()
    return exported


def export_media(
    cache: dict[str, str],
    chat_id: str,
    output: Path,
    contact_name: str,
) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=True)
    rows = query_media_messages(cache, chat_id)
    catalog = load_hardlink_catalog(cache)
    account_root = Path(get_db_base()).parent
    copied_sources: dict[Path, str] = {}
    manifest: list[dict[str, object]] = []
    stats = Counter()
    decode_failures = Counter()

    voice_paths = export_voices(cache, rows, output)
    for index, row in enumerate(rows, 1):
        local_type = int(row["local_type"])
        md5_value = str(row["md5"])
        record: dict[str, object] = {
            "message_id": row["id"],
            "time": datetime.fromtimestamp(int(row["create_time"])).isoformat(
                timespec="seconds"
            ),
            "type": {
                3: "image",
                34: "voice",
                43: "video",
                25769803825: "file",
            }[local_type],
            "status": "not_cached",
            "files": [],
        }
        if local_type == 34:
            voice_path = voice_paths.get(int(row["server_id"]))
            if voice_path:
                record["status"] = "exported"
                record["files"] = [voice_path]
                stats["voice_exported"] += 1
            else:
                stats["voice_not_cached"] += 1
            manifest.append(record)
            continue

        media_type = {3: "image", 43: "video", 25769803825: "file"}[local_type]
        entries = catalog.get((media_type, md5_value), []) if md5_value else []
        sources = []
        for entry in entries:
            source = hardlink_source(account_root, media_type, entry)
            if source.is_file() and source not in sources:
                sources.append(source)
        if not sources and md5_value:
            if media_type == "image":
                month = datetime.fromtimestamp(int(row["create_time"])).strftime(
                    "%Y-%m"
                )
                chat_hash = hashlib.md5(chat_id.encode()).hexdigest()
                base = (
                    account_root
                    / "msg"
                    / "attach"
                    / chat_hash
                    / month
                    / "Img"
                )
                sources.extend(path for path in base.glob(f"{md5_value}*") if path.is_file())
            elif media_type == "video":
                month = datetime.fromtimestamp(int(row["create_time"])).strftime(
                    "%Y-%m"
                )
                base = account_root / "msg" / "video" / month
                sources.extend(path for path in base.glob(f"{md5_value}*") if path.is_file())

        exported_paths = []
        for source in sources:
            if source in copied_sources:
                relative = copied_sources[source]
            else:
                folder = {
                    "image": "图片-原始缓存",
                    "video": "视频",
                    "file": "文件",
                }[media_type]
                target = copy_cached_asset(
                    source,
                    output / folder,
                    int(row["create_time"]),
                    str(row["id"]),
                )
                relative = str(target.relative_to(output))
                copied_sources[source] = relative
            exported_paths.append(relative)

            if media_type == "image":
                try:
                    decoded, extension, error = decode_image_file(source)
                except (OSError, subprocess.SubprocessError) as exc:
                    decoded, extension, error = b"", "", type(exc).__name__
                if decoded and extension:
                    decoded_dir = output / "图片-可查看"
                    decoded_dir.mkdir(parents=True, exist_ok=True)
                    target = decoded_dir / safe_name(
                        f"{timestamp_label(int(row['create_time']))}_"
                        f"{row['id']}_{source.stem}.{extension}",
                        f"{row['id']}.{extension}",
                    )
                    if not target.exists():
                        target.write_bytes(decoded)
                    decoded_relative = str(target.relative_to(output))
                    if decoded_relative not in exported_paths:
                        exported_paths.append(decoded_relative)
                    stats["image_decoded"] += 1
                elif error:
                    decode_failures[error] += 1

        if exported_paths:
            record["status"] = "exported"
            record["files"] = exported_paths
            stats[f"{media_type}_exported"] += 1
        else:
            stats[f"{media_type}_not_cached"] += 1
        if local_type == 25769803825 and row["title"]:
            record["title"] = safe_name(str(row["title"]), "未命名文件")
        manifest.append(record)
        if index % 500 == 0:
            print(f"processed={index}/{len(rows)}", flush=True)

    manifest_path = output / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    summary = {
        "contact": contact_name,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "local_only": True,
        "message_rows": len(rows),
        "stats": dict(sorted(stats.items())),
        "image_decode_failures": dict(sorted(decode_failures.items())),
        "manifest": manifest_path.name,
    }
    (output / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary


def finalize_export(output: Path, contact_name: str) -> dict[str, object]:
    try:
        from PIL import Image
    except ImportError:
        Image = None

    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    invalid_image_dir = output / "图片-无法验证"
    moved_images: dict[str, str] = {}
    decoded_image_dir = output / "图片-可查看"
    if decoded_image_dir.exists() and Image is not None:
        for image_path in decoded_image_dir.iterdir():
            if not image_path.is_file():
                continue
            try:
                with Image.open(image_path) as image:
                    image.verify()
            except Exception:
                invalid_image_dir.mkdir(parents=True, exist_ok=True)
                target = invalid_image_dir / image_path.name
                shutil.move(str(image_path), str(target))
                moved_images[
                    str(image_path.relative_to(output))
                ] = str(target.relative_to(output))
    voice_wav_dir = output / "语音-WAV可播放"
    for record in manifest:
        files = [
            moved_images.get(str(item), str(item))
            for item in list(record.get("files") or [])
        ]
        record["files"] = files
        if record.get("type") != "voice" or record.get("status") != "exported":
            continue
        silk = next((Path(item) for item in files if item.endswith(".silk")), None)
        if silk:
            wav = voice_wav_dir / f"{silk.stem}.wav"
            if wav.exists():
                relative = str(wav.relative_to(output))
                if relative not in files:
                    files.append(relative)
        record["files"] = files
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    folders = [
        "图片-原始缓存",
        "图片-可查看",
        "图片-无法验证",
        "语音-SILK原始缓存",
        "语音-WAV可播放",
        "视频",
        "文件",
    ]
    inventory = {}
    total_bytes = 0
    for folder in folders:
        directory = output / folder
        files = [path for path in directory.iterdir() if path.is_file()] if directory.exists() else []
        size = sum(path.stat().st_size for path in files)
        inventory[folder] = {"files": len(files), "bytes": size}
        total_bytes += size

    coverage = Counter()
    quality = Counter()
    for record in manifest:
        coverage[f"{record['type']}_{record['status']}"] += 1
        files = [str(item) for item in record.get("files") or []]
        if record["type"] == "image":
            if record["status"] != "exported":
                quality["image_not_cached"] += 1
                continue
            key = (
                "image_viewable"
                if any(item.startswith("图片-可查看/") for item in files)
                else "image_raw_only"
            )
            quality[key] += 1
        elif record["type"] == "video":
            if record["status"] != "exported":
                quality["video_not_cached"] += 1
                continue
            key = (
                "video_with_mp4"
                if any(item.lower().endswith(".mp4") for item in files)
                else "video_thumbnail_only"
            )
            quality[key] += 1
        elif record["type"] == "voice":
            if record["status"] != "exported":
                quality["voice_not_cached"] += 1
                continue
            key = (
                "voice_with_wav"
                if any(item.lower().endswith(".wav") for item in files)
                else "voice_raw_only"
            )
            quality[key] += 1
        elif record["type"] == "file":
            quality[
                "file_cached" if record["status"] == "exported" else "file_not_cached"
            ] += 1
    result = {
        "contact": contact_name,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "local_only": True,
        "message_rows": len(manifest),
        "message_coverage": dict(sorted(coverage.items())),
        "quality_coverage": dict(sorted(quality.items())),
        "inventory": inventory,
        "total_bytes": total_bytes,
        "limitations": [
            "只包含本机当前缓存；已被微信清理或仅在手机/云端的原文件无法从本机恢复。",
            "微信 V2 图片原始缓存已保留，但未读取进程内 AES 密钥，因此多数尚未转换为普通图片。",
            "表情消息不在本轮图片、语音、视频和文件导出范围内。",
        ],
    }
    (output / "summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    lines = [
        f"# {contact_name} 全部本地媒体导出",
        "",
        f"- 生成时间：{result['generated_at']}",
        "- 数据边界：仅处理本机微信缓存，全程本地，不上传聊天数据。",
        f"- 媒体消息索引：{len(manifest):,} 条",
        f"- 导出占用：{total_bytes / 1024 / 1024 / 1024:.2f} GiB",
        "",
        "## 消息覆盖",
        "",
    ]
    for key, value in sorted(coverage.items()):
        lines.append(f"- {key}: {value:,}")
    lines.extend(["", "## 可用性覆盖", ""])
    for key, value in sorted(quality.items()):
        lines.append(f"- {key}: {value:,}")
    lines.extend(["", "## 文件清单", ""])
    for folder, item in inventory.items():
        lines.append(
            f"- {folder}: {item['files']:,} 个文件，"
            f"{item['bytes'] / 1024 / 1024:.2f} MiB"
        )
    lines.extend(["", "## 限制", ""])
    lines.extend(f"- {item}" for item in result["limitations"])
    (output / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


def convert_exported_voices(output: Path) -> dict[str, int]:
    input_dir = output / "语音-SILK原始缓存"
    output_dir = output / "语音-WAV可播放"
    if not input_dir.exists():
        return {"total": 0, "converted": 0, "validated": 0, "failed": 0}
    result = subprocess.run(
        [
            "node",
            str(SCRIPT_DIR / "convert_silk_to_wav.js"),
            str(input_dir),
            str(output_dir),
        ],
        capture_output=True,
        text=True,
        timeout=1800,
    )
    if result.returncode != 0:
        raise RuntimeError(
            result.stderr.strip() or "SILK-to-WAV conversion failed"
        )
    try:
        return json.loads(result.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError) as exc:
        raise RuntimeError("SILK converter returned invalid output") from exc


def default_output(contact_name: str) -> Path:
    date = datetime.now().strftime("%Y-%m-%d")
    return Path.cwd() / "微信导出" / f"{safe_name(contact_name, '联系人')}-本地媒体-{date}"


def default_batch_output(scope_label: str) -> Path:
    date = datetime.now().strftime("%Y-%m-%d")
    return Path.cwd() / "微信导出" / f"{scope_label}-本地媒体-{date}"


def unique_target_output(
    root: Path, target: dict[str, str], used_names: Counter
) -> Path:
    base = safe_name(target["name"], "未命名会话")
    used_names[base] += 1
    suffix = "" if used_names[base] == 1 else f"-{used_names[base]}"
    scope_label = "群聊" if target["scope"] == "group" else "私聊"
    return root / f"{base}{suffix}-{scope_label}"


def export_targets(
    cache: dict[str, str],
    targets: list[dict[str, str]],
    output: Path | None,
    skip_wav: bool,
) -> tuple[dict[str, object], int]:
    if not targets:
        raise RuntimeError("No matching local chats with message history")
    if len(targets) == 1:
        target = targets[0]
        target_output = output or default_output(target["name"])
        started = time.monotonic()
        summary = export_media(
            cache, target["chat_id"], target_output, target["name"]
        )
        if not skip_wav:
            summary["voice_wav"] = convert_exported_voices(target_output)
        summary["final"] = finalize_export(target_output, target["name"])
        summary["elapsed_seconds"] = round(time.monotonic() - started, 2)
        summary["scope"] = target["scope"]
        summary["output"] = str(target_output)
        (target_output / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return summary, 0

    scope_label = "全部会话"
    if all(target["scope"] == "private" for target in targets):
        scope_label = "全部私聊"
    elif all(target["scope"] == "group" for target in targets):
        scope_label = "全部群聊"
    root = output or default_batch_output(scope_label)
    root.mkdir(parents=True, exist_ok=True)
    results = []
    failed = 0
    used_names: Counter = Counter()
    started = time.monotonic()
    for index, target in enumerate(targets, 1):
        target_output = unique_target_output(root, target, used_names)
        print(
            f"target={index}/{len(targets)} "
            f"scope={target['scope']} name={target['name']}",
            flush=True,
        )
        try:
            summary = export_media(
                cache, target["chat_id"], target_output, target["name"]
            )
            if not skip_wav:
                summary["voice_wav"] = convert_exported_voices(target_output)
            summary["final"] = finalize_export(target_output, target["name"])
            summary["scope"] = target["scope"]
            summary["output"] = str(target_output)
            (target_output / "summary.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            results.append(
                {
                    "name": target["name"],
                    "scope": target["scope"],
                    "status": "exported",
                    "output": str(target_output.relative_to(root)),
                    "message_rows": summary["final"]["message_rows"],
                    "total_bytes": summary["final"]["total_bytes"],
                }
            )
        except Exception as exc:
            failed += 1
            results.append(
                {
                    "name": target["name"],
                    "scope": target["scope"],
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    batch_summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "local_only": True,
        "targets": len(targets),
        "exported": len(targets) - failed,
        "failed": failed,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "output": str(root),
        "results": results,
    }
    (root / "batch-summary.json").write_text(
        json.dumps(batch_summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return batch_summary, 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Export locally cached WeChat media for named or all private/group chats"
        )
    )
    parser.add_argument(
        "--contact",
        action="append",
        default=[],
        help="exact private-chat remark, nickname, or wxid; repeatable",
    )
    parser.add_argument(
        "--group",
        action="append",
        default=[],
        help="exact group name or chatroom id; repeatable",
    )
    parser.add_argument("--all-private-chats", action="store_true")
    parser.add_argument("--all-groups", action="store_true")
    parser.add_argument("--all-chats", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--inspect-schema", action="store_true")
    mode.add_argument("--stats", action="store_true")
    mode.add_argument("--inspect-media-schema", action="store_true")
    mode.add_argument("--export", action="store_true")
    mode.add_argument("--decode-exported-images", action="store_true")
    mode.add_argument("--finalize", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--wechat-pid", type=int)
    parser.add_argument(
        "--allow-process-memory-secret-scan",
        action="store_true",
        help="required acknowledgement for the sensitive V2 image AES scan",
    )
    parser.add_argument("--skip-wav", action="store_true")
    parser.add_argument(
        "--target-label",
        help="display label for standalone --finalize or image decode",
    )
    args = parser.parse_args()

    if args.inspect_media_schema:
        cache = load_cache()
        inspect_media_schema(cache)
        return 0

    standalone_label = (
        args.target_label
        or (args.contact[0] if len(args.contact) == 1 else "")
        or (args.group[0] if len(args.group) == 1 else "")
        or "微信会话"
    )
    if args.decode_exported_images:
        if not args.output:
            parser.error("--decode-exported-images requires --output")
        if not args.wechat_pid:
            parser.error("--decode-exported-images requires --wechat-pid")
        if not args.allow_process_memory_secret_scan:
            parser.error(
                "--decode-exported-images requires explicit user approval and "
                "--allow-process-memory-secret-scan"
            )
        try:
            result = decode_exported_v2_images(args.output, args.wechat_pid)
        except RuntimeError as exc:
            print(f"image_decode_status=failed reason={exc}")
            return 1
        print(
            "image_decode_status=success "
            f"total={result['total']} converted={result['converted']} "
            f"failed={result['failed']}"
        )
        return 0
    if args.finalize:
        if not args.output:
            parser.error("--finalize requires --output")
        result = finalize_export(args.output, standalone_label)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    cache = load_cache()
    try:
        targets = select_targets(
            cache,
            args.contact,
            args.group,
            args.all_private_chats,
            args.all_groups,
            args.all_chats,
        )
    except RuntimeError as exc:
        parser.error(str(exc))
    if not targets:
        parser.error(
            "select --contact, --group, --all-private-chats, --all-groups, "
            "or --all-chats"
        )
    if args.inspect_schema:
        if len(targets) != 1:
            parser.error("--inspect-schema requires exactly one target")
        inspect_schema(cache, targets[0]["chat_id"])
        return 0
    if args.stats:
        for index, target in enumerate(targets, 1):
            print(
                f"target={index}/{len(targets)} "
                f"scope={target['scope']} name={target['name']}"
            )
            inspect_stats(cache, target["chat_id"])
        return 0
    if args.export:
        try:
            result, exit_code = export_targets(
                cache, targets, args.output, args.skip_wav
            )
        except RuntimeError as exc:
            print(f"export_status=failed reason={exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return exit_code

    print("No export mode selected.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
