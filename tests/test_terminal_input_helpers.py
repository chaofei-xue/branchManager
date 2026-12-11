#!/usr/bin/env python3
"""
终端输入辅助函数测试。
"""

from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = ROOT / "branch" if (ROOT / "branch").exists() else ROOT
sys.path.insert(0, str(CODE_ROOT))

import dreo_branch_manager as bm
from dreo_bm import ui


class FakeTTYIn:
    def isatty(self) -> bool:
        return True

    def fileno(self) -> int:
        return 0


class FakeTTYOut(io.StringIO):
    def isatty(self) -> bool:
        return True


class TerminalInputHelpersTest(unittest.TestCase):
    def test_display_width_counts_chinese_as_double_width(self) -> None:
        self.assertEqual(bm.display_width("test"), 4)
        self.assertEqual(bm.display_width("中文"), 4)
        self.assertEqual(bm.display_width("a中b"), 4)

    def test_display_width_ignores_ansi_sequences(self) -> None:
        self.assertEqual(bm.display_width("\033[4;34mtest\033[0m"), 4)
        self.assertEqual(bm.display_width("\033[32m中文\033[0m"), 4)

    def test_display_width_treats_emoji_sequences_as_one_glyph(self) -> None:
        self.assertEqual(bm.display_width("👩‍💻"), 2)
        self.assertEqual(bm.display_width("👍🏽"), 2)
        self.assertEqual(bm.display_width("❤️"), 2)
        self.assertEqual(bm.display_width("é"), 1)

    def test_emoji_sequence_at_line_edge_does_not_rewind_extra_row(self) -> None:
        output = FakeTTYOut()
        with mock.patch.object(sys, "stdout", output), \
             mock.patch("dreo_bm.ui.shutil.get_terminal_size", return_value=mock.Mock(columns=20)):
            ui._replace_terminal_line("  ❯ " + "a" * 12 + "👩‍💻", "x")
        self.assertEqual(output.getvalue(), "\r\033[Jx")

    def test_status_line_rejects_unknown_level(self) -> None:
        with self.assertRaises(ValueError):
            ui.summary_block("汇总", [("❌", "失败")])

    def test_truecolor_theme_follows_known_background(self) -> None:
        cases = {
            "0;15": "\033[38;2;15;118;110mb\033[0m",
            "0;255": "\033[38;2;15;118;110mb\033[0m",
            "15;0": "\033[38;2;94;234;212mb\033[0m",
            "": "\033[36mb\033[0m",
        }
        for colorfgbg, expected in cases.items():
            with self.subTest(colorfgbg=colorfgbg), \
                 mock.patch.object(ui, "USE_COLOR", True), \
                 mock.patch.dict("os.environ", {"COLORTERM": "truecolor", "COLORFGBG": colorfgbg}):
                self.assertEqual(ui.tone("b", "mint"), expected)

    def test_wrapped_line_count_expands_for_wide_characters(self) -> None:
        with mock.patch("dreo_bm.ui.shutil.get_terminal_size", return_value=mock.Mock(columns=20)):
            self.assertEqual(bm.wrapped_line_count("  > test"), 1)
            self.assertEqual(bm.wrapped_line_count("  > 中文中文中文中文中文"), 2)

    def test_raw_readers_return_cursor_to_left_margin(self) -> None:
        for reader in (bm.read_text_input, bm.read_menu_input):
            with self.subTest(reader=reader.__name__):
                output = FakeTTYOut()
                with mock.patch.object(sys, "stdin", FakeTTYIn()), mock.patch.object(sys, "stdout", output), \
                     mock.patch("dreo_bm.ui.termios.tcgetattr", return_value=[]), \
                     mock.patch("dreo_bm.ui.termios.tcsetattr"), mock.patch("dreo_bm.ui.tty.setraw"), \
                     mock.patch("dreo_bm.ui.os.read", side_effect=[b"x", b"\n"]):
                    self.assertEqual(reader(""), "x")
                    bm.note("下一步")
                self.assertIn("\r\n  ", output.getvalue())

    def test_wrapped_wide_input_rewinds_before_redraw(self) -> None:
        output = FakeTTYOut()
        with mock.patch.object(sys, "stdout", output), \
             mock.patch("dreo_bm.ui.shutil.get_terminal_size", return_value=mock.Mock(columns=6)):
            bm._replace_terminal_line("12345中中中", "12345")
        self.assertEqual(output.getvalue(), "\r\033[1A\033[J12345")

    def test_read_menu_input_recognizes_arrow_up(self) -> None:
        fake_in = FakeTTYIn()
        fake_out = FakeTTYOut()
        bm._stdin_pushback.clear()

        with mock.patch.object(sys, "stdin", fake_in), \
             mock.patch.object(sys, "stdout", fake_out), \
             mock.patch("dreo_bm.ui.termios.tcgetattr", return_value=["settings"]), \
             mock.patch("dreo_bm.ui.termios.tcsetattr"), \
             mock.patch("dreo_bm.ui.tty.setraw"), \
             mock.patch("dreo_bm.ui.os.read", side_effect=[b"\x1b", b"[", b"A"]), \
             mock.patch("select.select", side_effect=[([0], [], []), ([0], [], [])]):
            result = bm.read_menu_input()

        self.assertEqual(result, "__UP__")

    def test_read_text_input_ignores_escape_sequences(self) -> None:
        fake_in = FakeTTYIn()
        fake_out = FakeTTYOut()
        bm._stdin_pushback.clear()

        with mock.patch.object(sys, "stdin", fake_in), \
             mock.patch.object(sys, "stdout", fake_out), \
             mock.patch("dreo_bm.ui.termios.tcgetattr", return_value=["settings"]), \
             mock.patch("dreo_bm.ui.termios.tcsetattr"), \
             mock.patch("dreo_bm.ui.tty.setraw"), \
             mock.patch(
                 "dreo_bm.ui.os.read",
                 side_effect=[b"a", b"\x1b", b"[", b"A", b"b", b"\r"],
             ), \
             mock.patch(
                 "select.select",
                 side_effect=[([0], [], []), ([0], [], []), ([], [], []), ([], [], [])],
             ):
            result = bm.read_text_input("输入测试")

        self.assertEqual(result, "ab")

    def test_read_menu_input_drains_crlf_trailing_newline(self) -> None:
        """CRLF 终端一次回车发 \\r\\n，残留 \\n 不应泄漏到下一次输入。"""
        fake_in = FakeTTYIn()
        fake_out = FakeTTYOut()
        bm._stdin_pushback.clear()
        reads = [b"1", b"\r", b"\n"]

        with mock.patch.object(sys, "stdin", fake_in), \
             mock.patch.object(sys, "stdout", fake_out), \
             mock.patch("dreo_bm.ui.termios.tcgetattr", return_value=["settings"]), \
             mock.patch("dreo_bm.ui.termios.tcsetattr"), \
             mock.patch("dreo_bm.ui.tty.setraw"), \
             mock.patch("dreo_bm.ui.os.read", side_effect=reads), \
             mock.patch("select.select", return_value=([0], [], [])):
            result = bm.read_menu_input()

        self.assertEqual(result, "1")
        self.assertEqual(bm._stdin_pushback, bytearray())

    def test_select_many_confirms_on_first_enter(self) -> None:
        options = [f"opt_{i}" for i in range(25)]
        with mock.patch("dreo_bm.ui.read_menu_input", return_value="1,3"):
            result = bm.select_many(options)

        self.assertEqual(result, [0, 2])

    def test_has_merge_conflict_detects_unmerged_files(self) -> None:
        with mock.patch("dreo_bm.git_ops.get_unmerged_files", return_value=["README.md"]):
            self.assertTrue(bm._has_merge_conflict("", ""))

    def test_get_merged_feature_branches_matches_exact_prefix(self) -> None:
        int_branch = "dev_1.0.0_20260319"
        other_branch = "dev_1.0.0_202603190"
        log = "\n".join([
            f"{bm.MERGE_TAG} {int_branch} <- feature_a_{bm.today_str()}",
            f"{bm.MERGE_TAG} {other_branch} <- feature_wrong_{bm.today_str()}",
            "noise line",
        ])
        with mock.patch("dreo_bm.git_ops.run_git", return_value=(True, log, "")):
            merged = bm.get_merged_feature_branches(int_branch)

        self.assertEqual(merged, [f"feature_a_{bm.today_str()}"])

    def test_check_rerere_auto_enables_without_confirmation(self) -> None:
        calls = []

        def fake_run_git(*args, **kwargs):
            calls.append(args)
            if args == ('config', '--local', 'rerere.enabled'):
                return True, 'false', ''
            if args == ('config', '--local', 'rerere.enabled', 'true'):
                return True, '', ''
            return True, '', ''

        with mock.patch("dreo_bm.git_ops.run_git", side_effect=fake_run_git), \
             mock.patch("dreo_bm.ui.confirm") as confirm_mock:
            bm.check_rerere()

        self.assertIn(('config', '--local', 'rerere.enabled', 'true'), calls)
        confirm_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
