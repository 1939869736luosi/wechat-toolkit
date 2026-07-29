import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "wechat-db"
    / "scripts"
    / "export_local_media.py"
)
SPEC = importlib.util.spec_from_file_location("export_local_media", SCRIPT)
MEDIA = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MEDIA)


class ExportLocalMediaTests(unittest.TestCase):
    def test_resolve_contact_accepts_exact_display_name_or_wxid(self):
        matches = [("wxid_alpha", "同名"), ("wxid_beta", "另一个")]
        with mock.patch.object(MEDIA, "find_contact", return_value=matches):
            self.assertEqual(MEDIA.resolve_contact({}, "同名"), "wxid_alpha")
            self.assertEqual(MEDIA.resolve_contact({}, "wxid_beta"), "wxid_beta")

    def test_select_targets_supports_contacts_and_groups(self):
        with (
            mock.patch.object(MEDIA, "resolve_contact", return_value="wxid_alpha"),
            mock.patch.object(
                MEDIA, "resolve_group", return_value="group@chatroom"
            ),
        ):
            targets = MEDIA.select_targets(
                {},
                ["联系人"],
                ["群聊"],
                False,
                False,
                False,
            )
        self.assertEqual(
            targets,
            [
                {
                    "chat_id": "wxid_alpha",
                    "name": "联系人",
                    "scope": "private",
                },
                {
                    "chat_id": "group@chatroom",
                    "name": "群聊",
                    "scope": "group",
                },
            ],
        )

    def test_resolve_group_accepts_exact_chatroom_id(self):
        with (
            mock.patch.object(MEDIA, "find_group", return_value=[]),
            mock.patch.object(
                MEDIA,
                "list_groups",
                return_value=[("group@chatroom", "群聊")],
            ),
        ):
            self.assertEqual(
                MEDIA.resolve_group({}, "group@chatroom"),
                "group@chatroom",
            )

    def test_discover_local_targets_filters_scope_and_missing_tables(self):
        lookup = {
            "Msg_private": {
                "chat_id": "wxid_alpha",
                "chat_name": "联系人",
                "scope": "private",
            },
            "Msg_group": {
                "chat_id": "group@chatroom",
                "chat_name": "群聊",
                "scope": "group",
            },
            "Msg_missing": {
                "chat_id": "wxid_missing",
                "chat_name": "无本地表",
                "scope": "private",
            },
        }
        with (
            mock.patch.object(
                MEDIA,
                "existing_message_tables",
                return_value={"Msg_private", "Msg_group"},
            ),
            mock.patch.object(MEDIA, "_build_chat_lookup", return_value=lookup),
        ):
            targets = MEDIA.discover_local_targets({}, {"private"})
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0]["name"], "联系人")

    def test_batch_selector_rejects_named_target_mix(self):
        with self.assertRaisesRegex(RuntimeError, "Choose named"):
            MEDIA.select_targets({}, ["联系人"], [], True, False, False)

    def test_finalize_keeps_not_cached_out_of_raw_quality_buckets(self):
        records = [
            {"type": "image", "status": "not_cached", "files": []},
            {"type": "video", "status": "not_cached", "files": []},
            {"type": "voice", "status": "not_cached", "files": []},
            {"type": "file", "status": "not_cached", "files": []},
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir)
            (output / "manifest.json").write_text(
                json.dumps(records), encoding="utf-8"
            )
            result = MEDIA.finalize_export(output, "测试会话")
        self.assertEqual(
            result["quality_coverage"],
            {
                "file_not_cached": 1,
                "image_not_cached": 1,
                "video_not_cached": 1,
                "voice_not_cached": 1,
            },
        )


if __name__ == "__main__":
    unittest.main()
