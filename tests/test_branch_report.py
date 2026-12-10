#!/usr/bin/env python3
"""
分支合并报告脚本测试。
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = ROOT / "branch" if (ROOT / "branch").exists() else ROOT
sys.path.insert(0, str(CODE_ROOT))

import dreo_branch_manager as bm


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} 执行失败\n标准输出:\n{result.stdout}\n标准错误:\n{result.stderr}"
        )
    return result.stdout.strip()


class BranchReportTest(unittest.TestCase):
    def test_parse_git_iso_datetime_supports_utc_z_suffix(self) -> None:
        dt = bm.parse_git_iso_datetime("2021-07-14T03:42:18Z")
        self.assertEqual(dt.year, 2021)
        self.assertEqual(dt.month, 7)
        self.assertEqual(dt.day, 14)
        self.assertEqual(dt.hour, 3)
        self.assertEqual(dt.minute, 42)
        self.assertEqual(dt.second, 18)
        self.assertEqual(dt.utcoffset().total_seconds(), 0)

    def test_create_branch_time_prefers_reflog_over_merge_base_commit_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")

            env = os.environ.copy()
            env["GIT_AUTHOR_DATE"] = "2026-03-13T16:56:16+08:00"
            env["GIT_COMMITTER_DATE"] = "2026-03-13T16:56:16+08:00"
            (repo / "README.md").write_text("init\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, env=env)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, env=env)

            git(repo, "checkout", "-b", "dev_3.8.0_20260319")

            previous = Path.cwd()
            try:
                os.chdir(repo)
                events = bm.collect_report_events()
            finally:
                os.chdir(previous)

            self.assertTrue(events)
            self.assertEqual(events[0]["kind"], "create_branch")
            self.assertEqual(events[0]["description"], "从 master 拉出 dev_3.8.0_20260319")
            self.assertNotEqual(events[0]["timestamp"].strftime("%Y-%m-%d %H:%M:%S"), "2026-03-13 16:56:16")

    def test_new_branch_from_master_only_reports_create_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")

            (repo / "README.md").write_text("init\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "init")
            git(repo, "checkout", "-b", "report_test_1")
            git(repo, "checkout", "master")
            git(repo, "checkout", "-b", "feature_noise_20260311")
            (repo / "noise.txt").write_text("noise\n", encoding="utf-8")
            git(repo, "add", "noise.txt")
            git(repo, "commit", "-m", "noise")
            git(repo, "checkout", "report_test_1")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn("从 master 拉出 report_test_1", content)
            self.assertNotIn("master 提交 init", content)
            self.assertNotIn("feature_noise_20260311", content)
            self.assertEqual(content.count('<article class="timeline-item'), 1)

    def test_generate_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")

            (repo / "README.md").write_text("m0\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m0")

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "commit", "-am", "m1")

            git(repo, "checkout", "-b", "feature_demo_20260311")
            (repo / "README.md").write_text("feature demo\n", encoding="utf-8")
            git(repo, "commit", "-am", "f1")

            git(repo, "checkout", "master")
            git(repo, "checkout", "-b", "dev_1.0.0_20260311")
            git(repo, "merge", "--no-ff", "feature_demo_20260311", "-m", "Merge branch 'feature_demo_20260311' into dev_1.0.0_20260311")
            git(repo, "commit", "--allow-empty", "-m", "[DREO-MERGE] dev_1.0.0_20260311 <- feature_demo_20260311")

            output = repo / "report.md"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn("# Git 分支合并报告", content)
            self.assertIn("feature_demo_20260311", content)
            self.assertIn("dev_1.0.0_20260311", content)
            self.assertIn("```mermaid", content)
            self.assertIn("[DREO-MERGE] dev_1.0.0_20260311 <- feature_demo_20260311", content)
            self.assertIn("从 master 拉出 dev_1.0.0_20260311", content)
            self.assertNotIn("master 提交 m0", content)
            self.assertNotIn("推断的处理顺序", content)

    def test_generate_html_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")

            git(repo, "checkout", "-b", "feature_html_20260311")
            (repo / "README.md").write_text("feature html\n", encoding="utf-8")
            git(repo, "commit", "-am", "f1")

            git(repo, "checkout", "master")
            git(repo, "checkout", "-b", "dev_2.0.0_20260311")
            git(repo, "merge", "--no-ff", "feature_html_20260311", "-m", "Merge branch 'feature_html_20260311' into dev_2.0.0_20260311")
            git(repo, "commit", "--allow-empty", "-m", "[DREO-MERGE] dev_2.0.0_20260311 <- feature_html_20260311")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn("<!DOCTYPE html>", content)
            self.assertIn("<svg", content)
            self.assertIn("Git 分支合并报告", content)
            self.assertIn("feature_html_20260311", content)
            self.assertIn("dev_2.0.0_20260311", content)
            self.assertIn("追踪提交", content)
            self.assertIn("class=\"meta-card\"", content)
            self.assertIn("color: var(--text);", content)
            self.assertNotIn("推断的处理顺序", content)

    def test_report_includes_skipped_tracked_branches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")

            git(repo, "checkout", "-b", "feature_test1_20260319")
            git(repo, "checkout", "master")
            git(repo, "checkout", "-b", "feature_test2_20260319")
            git(repo, "checkout", "master")
            git(repo, "checkout", "-b", "feature_test3")
            (repo / "README.md").write_text("feature test3\n", encoding="utf-8")
            git(repo, "commit", "-am", "feat: test3 1")

            git(repo, "checkout", "master")
            git(repo, "checkout", "-b", "dev_3.8.0_20260319")
            git(repo, "merge", "--no-ff", "feature_test3", "-m", "Merge branch 'feature_test3' into dev_3.8.0_20260319")
            git(repo, "commit", "--allow-empty", "-m", "[DREO-MERGE] dev_3.8.0_20260319 <- feature_test1_20260319,feature_test2_20260319,feature_test3")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn("从 master 拉出 feature_test1_20260319", content)
            self.assertIn("从 master 拉出 feature_test2_20260319", content)
            self.assertIn("feature_test1_20260319 与 dev_3.8.0_20260319 一致，跳过合并", content)
            self.assertIn("feature_test2_20260319 与 dev_3.8.0_20260319 一致，跳过合并", content)

    def test_report_supports_remote_only_tracked_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote.git"
            repo = root / "repo"

            git(root, "init", "--bare", str(remote))
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")
            git(repo, "remote", "add", "origin", str(remote))

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")
            git(repo, "push", "-u", "origin", "master")

            feature = "feature_remote_20260319"
            integration = "dev_9.0.0_20260319"

            git(repo, "checkout", "-b", feature)
            (repo / "remote.txt").write_text("remote only\n", encoding="utf-8")
            git(repo, "add", "remote.txt")
            git(repo, "commit", "-m", "remote feature commit")
            git(repo, "push", "-u", "origin", feature)

            git(repo, "checkout", "master")
            git(repo, "branch", "-D", feature)
            git(repo, "checkout", "-b", integration)
            git(repo, "commit", "--allow-empty", "-m", f"[DREO-MERGE] {integration} <- {feature}")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn(feature, content)
            self.assertIn(integration, content)

    def test_report_includes_remote_tracking_merges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote.git"
            repo = root / "repo"

            git(root, "init", "--bare", str(remote))
            repo.mkdir(parents=True, exist_ok=True)
            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")
            git(repo, "remote", "add", "origin", str(remote))
            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")
            git(repo, "push", "-u", "origin", "master")

            feature = "feature_remote_merge_20260319"
            integration = "dev_9.1.0_20260319"
            git(repo, "checkout", "-b", feature)
            (repo / "f.txt").write_text("f\n", encoding="utf-8")
            git(repo, "add", "f.txt")
            git(repo, "commit", "-m", "feature commit")
            git(repo, "push", "-u", "origin", feature)
            git(repo, "checkout", "-b", integration, "master")
            git(repo, "merge", "--no-ff", "--no-edit", f"origin/{feature}")
            git(repo, "commit", "--allow-empty", "-m", f"[DREO-MERGE] {integration} <- {feature}")
            git(repo, "checkout", "master")

            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.clear_report_cache()
                events = bm.collect_report_events()
            finally:
                os.chdir(previous)

            merges = [e for e in events if e['kind'] == 'merge']
            self.assertIn((feature, integration), [(e['source'], e['target']) for e in merges])

    def test_report_includes_merges_into_master_without_target_in_subject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote.git"
            repo = root / "repo"

            git(root, "init", "--bare", str(remote))
            repo.mkdir(parents=True, exist_ok=True)
            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")
            git(repo, "remote", "add", "origin", str(remote))
            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")
            git(repo, "push", "-u", "origin", "master")

            remote_release = "release_1.0.0_20260319"
            local_release = "release_1.1.0_20260320"
            for release in (remote_release, local_release):
                git(repo, "checkout", "-b", release, "master")
                (repo / f"{release}.txt").write_text("r\n", encoding="utf-8")
                git(repo, "add", f"{release}.txt")
                git(repo, "commit", "-m", f"{release} commit")
                git(repo, "push", "-u", "origin", release)
                git(repo, "checkout", "master")
                ref = f"origin/{release}" if release == remote_release else release
                git(repo, "merge", "--no-ff", "--no-edit", ref)
            subjects = git(repo, "log", "--merges", "--format=%s", "master").splitlines()
            self.assertTrue(all(" into " not in subject for subject in subjects), msg=subjects)

            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.clear_report_cache()
                events = bm.collect_report_events()
            finally:
                os.chdir(previous)

            merges = [(e['source'], e['target']) for e in events if e['kind'] == 'merge']
            self.assertIn((remote_release, "master"), merges)
            self.assertIn((local_release, "master"), merges)

    def test_report_does_not_fail_when_tracked_branch_was_deleted_everywhere(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")

            feature = "feature_test_20260414"
            integration = "dev_test_20260414"

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")

            git(repo, "checkout", "-b", integration)
            git(repo, "commit", "--allow-empty", "-m", f"[DREO-MERGE] {integration} <- {feature}")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn(integration, content)
            self.assertIn(feature, content)
            self.assertIn("[DREO-MERGE] dev_test_20260414 &lt;- feature_test_20260414", content)

    def test_report_detects_merge_with_custom_commit_subject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")

            git(repo, "checkout", "-b", "feature_custom_merge_20260323")
            (repo / "feature.txt").write_text("feature\n", encoding="utf-8")
            git(repo, "add", "feature.txt")
            git(repo, "commit", "-m", "feature work")

            git(repo, "checkout", "master")
            (repo / "master.txt").write_text("master update\n", encoding="utf-8")
            git(repo, "add", "master.txt")
            git(repo, "commit", "-m", "master update")

            git(repo, "checkout", "feature_custom_merge_20260323")
            git(repo, "merge", "--no-ff", "master", "-m", "feat: 合并冲突")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn("将 master 合入 feature_custom_merge_20260323", content)

    def test_report_does_not_fake_create_event_for_remote_tracking_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote.git"
            repo = root / "repo"

            git(root, "init", "--bare", str(remote))
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")
            git(repo, "remote", "add", "origin", str(remote))

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")
            git(repo, "push", "-u", "origin", "master")

            feature = "feature_remote_track_20260323"
            git(repo, "checkout", "-b", feature)
            git(repo, "push", "-u", "origin", feature)

            git(repo, "checkout", "master")
            git(repo, "branch", "-D", feature)
            git(repo, "checkout", "-b", feature, "--track", f"origin/{feature}")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertNotIn(f"从 master 拉出 {feature}", content)

    def test_report_uses_first_unique_commit_as_create_event_when_reflog_is_remote_tracking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            remote = root / "remote.git"
            repo = root / "repo"

            git(root, "init", "--bare", str(remote))
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")
            git(repo, "remote", "add", "origin", str(remote))

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")
            git(repo, "push", "-u", "origin", "master")

            feature = "feature_flow_20260323"
            git(repo, "checkout", "-b", feature)
            (repo / "feature.txt").write_text("feature start\n", encoding="utf-8")
            git(repo, "add", "feature.txt")
            git(repo, "commit", "-m", "feature start")
            git(repo, "push", "-u", "origin", feature)

            git(repo, "checkout", "master")
            git(repo, "branch", "-D", feature)
            git(repo, "checkout", "-b", feature, "--track", f"origin/{feature}")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn(f"从 master 拉出 {feature}，并提交 feature start", content)

    def test_report_uses_actual_parent_branch_as_creation_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir(parents=True, exist_ok=True)

            git(repo, "init", "-b", "master")
            git(repo, "config", "user.name", "Codex Test")
            git(repo, "config", "user.email", "codex-test@example.com")

            (repo / "README.md").write_text("m1\n", encoding="utf-8")
            git(repo, "add", "README.md")
            git(repo, "commit", "-m", "m1")

            parent = "feature_parent_20260323"
            child = "feature_child_20260323"

            git(repo, "checkout", "-b", parent)
            (repo / "parent.txt").write_text("parent\n", encoding="utf-8")
            git(repo, "add", "parent.txt")
            git(repo, "commit", "-m", "parent start")

            git(repo, "checkout", "-b", child)
            (repo / "child.txt").write_text("child\n", encoding="utf-8")
            git(repo, "add", "child.txt")
            git(repo, "commit", "-m", "child start")

            output = repo / "report.html"
            previous = Path.cwd()
            try:
                os.chdir(repo)
                bm.generate_branch_report(output)
            finally:
                os.chdir(previous)
            content = output.read_text(encoding="utf-8")

            self.assertIn(f"从 {parent} 拉出 {child}", content)
            self.assertNotIn(f"从 master 拉出 {child}", content)


if __name__ == "__main__":
    unittest.main()
