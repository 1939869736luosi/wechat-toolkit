import os
import sys
import io
import tempfile
import unittest
from unittest.mock import patch


os.environ.setdefault("WECHAT_TOOLKIT_DATA", "/tmp/wechat-toolkit-tests")

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import wechat_query  # noqa: E402
import wechat_tool  # noqa: E402
import wechat_keys  # noqa: E402
import wechat_config  # noqa: E402

wechat_keys.logger.disabled = True


DELIM = "|||DELIM|||"


class WechatQueryTests(unittest.TestCase):
    def test_select_contact_match_returns_exact_username(self):
        match, candidates = wechat_tool._select_contact_match(
            "wxid_abc",
            [("wxid_abc", "联系人甲"), ("wxid_def", "联系人甲")],
        )
        self.assertEqual(match, ("wxid_abc", "联系人甲"))
        self.assertEqual(candidates, [])

    def test_select_contact_match_returns_candidates_when_ambiguous(self):
        match, candidates = wechat_tool._select_contact_match(
            "联系人甲",
            [
                ("wxid_abc", "联系人甲"),
                ("wxid_def", "联系人甲"),
                ("wxid_abc", "联系人甲"),
            ],
        )
        self.assertIsNone(match)
        self.assertEqual(
            candidates,
            [("wxid_abc", "联系人甲"), ("wxid_def", "联系人甲")],
        )

    def test_resolve_contacts_prefers_remark_and_keeps_remark_only(self):
        cache = {"contact/contact.db": "contact-key"}
        raw_result = "\n".join([
            f"wxid_friend{DELIM}昵称{DELIM}备注|特别版",
            f"wxid_remark_only{DELIM}{DELIM}只写备注",
        ])

        with patch("wechat_query.get_db_base", return_value="/tmp/db"), \
             patch("wechat_query.sqlcipher_query", return_value=raw_result):
            contacts = wechat_query.resolve_contacts(cache)

        self.assertEqual(contacts["wxid_friend"], "备注|特别版")
        self.assertEqual(contacts["wxid_remark_only"], "只写备注")

    def test_get_private_messages_uses_name2id_and_real_sender_id(self):
        cache = {"message/message_0.db": "msg-key"}
        raw_result = "\n".join([
            f"2026-04-04 09:12:28{DELIM}15{DELIM}wxid_me{DELIM}2{DELIM}嗯",
            f"2026-04-04 09:12:42{DELIM}886{DELIM}wxid_friend{DELIM}4{DELIM}回你",
        ])

        with patch("wechat_query.get_db_base", return_value="/tmp/db"), \
             patch("wechat_query._find_db_for_table", return_value=("message/message_0.db", "msg-key")), \
             patch("wechat_query._has_name2id_table", return_value=True), \
             patch("wechat_query._get_my_sender_rowid", return_value="15"), \
             patch("wechat_query._get_account_candidates", return_value=["wxid_me"]), \
             patch("wechat_query.sqlcipher_query", return_value=raw_result):
            messages = wechat_query.get_private_messages(
                cache,
                "wxid_friend",
                days=7,
                contacts={"wxid_friend": "南陪1.6"},
                limit=10,
            )

        self.assertEqual(
            messages,
            [
                {"time": "2026-04-04 09:12:28", "sender": "我", "content": "嗯"},
                {"time": "2026-04-04 09:12:42", "sender": "南陪1.6", "content": "回你"},
            ],
        )

    def test_get_private_messages_falls_back_to_status_without_name2id(self):
        cache = {"message/message_0.db": "msg-key"}
        raw_result = "\n".join([
            f"2026-04-04 10:00:00{DELIM}15{DELIM}{DELIM}2{DELIM}我先发",
            f"2026-04-04 10:01:00{DELIM}886{DELIM}{DELIM}4{DELIM}对方回复",
        ])

        with patch("wechat_query.get_db_base", return_value="/tmp/db"), \
             patch("wechat_query._find_db_for_table", return_value=("message/message_0.db", "msg-key")), \
             patch("wechat_query._has_name2id_table", return_value=False), \
             patch("wechat_query.sqlcipher_query", return_value=raw_result):
            messages = wechat_query.get_private_messages(
                cache,
                "wxid_friend",
                days=7,
                contacts={"wxid_friend": "朋友"},
                limit=10,
            )

        self.assertEqual(messages[0]["sender"], "我")
        self.assertEqual(messages[1]["sender"], "朋友")

    def test_get_private_messages_merges_multiple_message_dbs(self):
        cache = {"message/message_0.db": "key-0", "message/message_1.db": "key-1"}
        old_result = f"2026-04-01 10:00:00{DELIM}15{DELIM}wxid_me{DELIM}2{DELIM}旧分片"
        new_result = f"2026-04-16 12:00:00{DELIM}886{DELIM}wxid_friend{DELIM}4{DELIM}新分片"

        with patch("wechat_query.get_db_base", return_value="/tmp/db"), \
             patch(
                 "wechat_query._find_dbs_for_table",
                 return_value=[("message/message_0.db", "key-0"), ("message/message_1.db", "key-1")],
             ), \
             patch("wechat_query._has_name2id_table", return_value=True), \
             patch("wechat_query._get_my_sender_rowid", return_value="15"), \
             patch("wechat_query._get_account_candidates", return_value=["wxid_me"]), \
             patch(
                 "wechat_query.sqlcipher_query",
                 side_effect=["1711956000", old_result, "1713182400", new_result],
             ):
            messages = wechat_query.get_private_messages(
                cache,
                "wxid_friend",
                days=30,
                contacts={"wxid_friend": "朋友"},
                limit=10,
            )

        self.assertEqual([m["content"] for m in messages], ["旧分片", "新分片"])

    def test_search_messages_returns_structured_private_results(self):
        cache = {"message/message_0.db": "key-0"}
        raw_result = f"2026-04-16 12:00:00{DELIM}15{DELIM}wxid_me{DELIM}2{DELIM}测试关键词"

        with patch("wechat_query.get_db_base", return_value="/tmp/db"), \
             patch(
                 "wechat_query._build_chat_lookup",
                 return_value={
                     "Msg_table": {
                         "chat_id": "wxid_friend",
                         "chat_name": "朋友",
                         "scope": "private",
                     }
                 },
             ), \
             patch("wechat_query._get_msg_dbs", return_value=["message/message_0.db"]), \
             patch("wechat_query._has_name2id_table", return_value=True), \
             patch("wechat_query._get_my_sender_rowid", return_value="15"), \
             patch("wechat_query._get_account_candidates", return_value=["wxid_me"]), \
             patch(
                 "wechat_query.sqlcipher_query",
                 side_effect=["Msg_table", raw_result],
             ):
            results = wechat_query.search_messages(
                cache,
                "关键词",
                contacts={"wxid_friend": "朋友"},
                scope="private",
                limit=20,
            )

        self.assertEqual(results[0]["chat_name"], "朋友")
        self.assertEqual(results[0]["scope"], "private")
        self.assertEqual(results[0]["sender"], "我")

    def test_wechat_sns_module_imports_under_python39_annotations(self):
        import importlib

        module = importlib.import_module("wechat_sns")
        self.assertTrue(hasattr(module, "SNS_DEFAULT_LIMIT"))

    def test_get_recent_sessions_keeps_summary_with_pipe(self):
        cache = {"session/session.db": "session-key"}
        raw_result = (
            f"2026-04-16 12:00:00{DELIM}1713230400{DELIM}"
            f"wxid_friend{DELIM}朋友{DELIM}计划A | 计划B"
        )

        with patch("wechat_query.get_db_base", return_value="/tmp/db"), \
             patch("wechat_query.sqlcipher_query", return_value=raw_result):
            sessions = wechat_query.get_recent_sessions(cache, 1)

        self.assertEqual(sessions[0]["summary"], "计划A | 计划B")

    def test_get_wxid_handles_invalid_config_json(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = os.path.join(temp_dir, "config.json")
            with open(config_path, "w", encoding="utf-8") as f:
                f.write("{")

            original_cache = wechat_keys._WXID_CACHE
            original_logged = wechat_keys._LOGGED_AUTO_WXID
            try:
                wechat_keys._WXID_CACHE = None
                wechat_keys._LOGGED_AUTO_WXID = False
                with patch("wechat_keys.CONFIG_FILE", config_path), \
                     patch("wechat_keys.detect_wxid", return_value="wxid_auto"):
                    self.assertEqual(wechat_keys.get_wxid(), "wxid_auto")
            finally:
                wechat_keys._WXID_CACHE = original_cache
                wechat_keys._LOGGED_AUTO_WXID = original_logged

    def test_extract_keys_uses_dump_output_without_found_keys_file(self):
        pgrep_result = type("Result", (), {"stdout": "12345\n", "stderr": "", "returncode": 0})()
        scan_result = type(
            "Result", (), {
                "stdout": "=== WeChat Key Scanner ===\nKEY:" + "a" * 96 + "\nKEY:" + "b" * 96 + "\n",
                "stderr": "",
                "returncode": 0,
            }
        )()

        with patch("wechat_keys.os.path.exists", return_value=True), \
             patch("wechat_keys.subprocess.run", side_effect=[pgrep_result, scan_result]), \
             patch("wechat_keys.os.remove") as mock_remove:
            keys = wechat_keys.extract_keys()

        self.assertEqual(keys, ["a" * 96, "b" * 96])
        mock_remove.assert_called_once_with(wechat_keys.FOUND_KEYS)

    def test_ensure_keys_refreshes_when_contact_cache_is_invalid(self):
        cache = {
            "session/session.db": "old-key",
            "contact/contact.db": "old-key",
            "message/message_0.db": "old-key",
        }
        refreshed = {"session/session.db": "new-key"}

        with patch("wechat_keys.get_db_base", return_value="/tmp/db"), \
             patch("wechat_keys.load_keys_cache", return_value=cache), \
             patch("wechat_keys._validate_cache", return_value=False), \
             patch("wechat_keys.extract_keys", return_value=["fresh"]), \
             patch("wechat_keys.match_all_keys", return_value=refreshed):
            result = wechat_keys.ensure_keys()

        self.assertEqual(result, refreshed)

    def test_important_remove_requires_name_argument(self):
        output = io.StringIO()
        original_argv = sys.argv[:]
        try:
            sys.argv = ["wechat", "important", "remove"]
            with patch("wechat_tool.ensure_keys", return_value={"session/session.db": "key"}), \
                 patch("sys.stdout", output):
                wechat_tool.main()
        finally:
            sys.argv = original_argv

        self.assertIn("用法: wechat important remove <群名关键词>", output.getvalue())

    def test_show_wxid_prints_data_dir(self):
        output = io.StringIO()
        with patch("wechat_config.load_config", return_value={"wxid": "wxid_conf"}), \
             patch("wechat_config.detect_wxid", return_value="wxid_auto"), \
             patch("wechat_config.DATA_DIR", "/tmp/wechat-toolkit-tests"), \
             patch("sys.stdout", output):
            wechat_config.show_wxid()

        text = output.getvalue()
        self.assertIn("配置 wxid: wxid_conf", text)
        self.assertIn("检测 wxid: wxid_auto", text)
        self.assertIn("数据目录: /tmp/wechat-toolkit-tests", text)


if __name__ == "__main__":
    unittest.main()
