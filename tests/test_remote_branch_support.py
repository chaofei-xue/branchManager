#!/usr/bin/env python3
"""
远端分支支持测试。
"""

from __future__ import annotations

import builtins
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = ROOT / "branch" if (ROOT / "branch").exists() else ROOT
sys.path.insert(0, str(CODE_ROOT))

import dreo_branch_manager as bm


TEST_DATE = "20260319"


def git(repo: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} 执行失败\n标准输出:\n{result.stdout}\n标准错误:\n{result.stderr}"
        )
    return result.stdout.strip()


@contextlib.contextmanager
def pushd(path: Path):
    previous = Path.cwd()
    try:
        os.chdir(path)
        yield
    finally:
        os.chdir(previous)


@contextlib.contextmanager
def scripted_input(steps):
    original_input = builtins.input
    iterator = iter(steps)

    def fake_input(prompt: str = "") -> str:
        print(prompt, end="")
        item = next(iterator)
        return str(item)

    builtins.input = fake_input
    try:
        yield
    finally:
        builtins.input = original_input


def run_flow(repo: Path, fn, steps):
    buffer = io.StringIO()
    with pushd(repo), scripted_input(steps), contextlib.redirect_stdout(buffer):
        result = fn()
    return result, buffer.getvalue()


class RemoteBranchSupportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.remote = self.root / "remote.git"
        self.repo = self.root / "repo"

        git(self.root, "init", "--bare", str(self.remote))
        self.repo.mkdir(parents=True, exist_ok=True)
        git(self.repo, "init", "-b", "master")
        git(self.repo, "config", "user.name", "Codex Test")
        git(self.repo, "config", "user.email", "codex-test@example.com")
        git(self.repo, "remote", "add", "origin", str(self.remote))

        (self.repo / "README.md").write_text("init\n", encoding="utf-8")
        git(self.repo, "add", "README.md")
        git(self.repo, "commit", "-m", "init")
        git(self.repo, "push", "-u", "origin", "master")

        self.original_today = bm.today_str
        bm.owner_module("today_str").today_str = lambda: TEST_DATE

    def tearDown(self) -> None:
        bm.owner_module("today_str").today_str = self.original_today
        self.tempdir.cleanup()

    def local_branches(self) -> set[str]:
        return set(git(self.repo, "branch", "--format=%(refname:short)").splitlines())

    def clone_remote_repo(self, name: str) -> Path:
        clone_dir = self.root / name
        git(self.root, "clone", str(self.remote), str(clone_dir))
        git(clone_dir, "config", "user.name", "Codex Test")
        git(clone_dir, "config", "user.email", "codex-test@example.com")
        return clone_dir

    def tracking_subjects(self, branch_name: str) -> list[str]:
        log = git(
            self.repo,
            "log",
            "--all",
            "-F",
            f"--grep={bm.MERGE_TAG} {branch_name} <-",
            "--pretty=format:%s",
        )
        return [line for line in log.splitlines() if line.strip()]

    def tag_version(self, version: str) -> None:
        """dev 分支版本号取远端最新的版本 Tag，创建 dev 前先打一个并推送。"""
        git(self.repo, "tag", version, "master")
        git(self.repo, "push", "origin", version)

    def create_remote_feature(self, name: str, message: str) -> None:
        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", name)
        (self.repo / f"{name}.txt").write_text(message + "\n", encoding="utf-8")
        git(self.repo, "add", f"{name}.txt")
        git(self.repo, "commit", "-m", message)
        git(self.repo, "push", "-u", "origin", name)
        git(self.repo, "checkout", "master")
        git(self.repo, "branch", "-D", name)

    def create_remote_integration(self, name: str) -> None:
        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", name)
        git(self.repo, "push", "-u", "origin", name)
        git(self.repo, "checkout", "master")
        git(self.repo, "branch", "-D", name)

    def test_view_integration_branch_shows_description_and_features(self) -> None:
        feature_a = f"feature_viewa_{TEST_DATE}"
        feature_b = f"feature_viewb_{TEST_DATE}"
        integration = f"dev_1.0.0_view_{TEST_DATE}"
        run_flow(self.repo, bm.create_feature_branch, ["1", "viewa", "登录开发", "y"])
        git(self.repo, "checkout", "master")
        run_flow(self.repo, bm.create_feature_branch, ["1", "viewb", "注册开发", "y"])
        git(self.repo, "checkout", "master")
        self.tag_version("1.0.0")
        run_flow(self.repo, bm.create_integration_branch, ["1", "view", "all", "y", "y"])
        git(self.repo, "checkout", "master")
        # 开发分支删除后仍保留在集成记录里，标注为不存在
        git(self.repo, "branch", "-D", feature_a)
        git(self.repo, "push", "origin", "--delete", feature_a)

        result, output = run_flow(self.repo, bm.view_integration_branch, ["1"])

        self.assertTrue(result)
        self.assertIn(f"集成分支: {integration}  [本地 + 远端]", output)
        desc_line = next(line for line in output.splitlines() if line.strip().startswith("描述:"))
        self.assertEqual(set(desc_line.split(":", 1)[1].strip().split(",")), {"登录开发", "注册开发"})
        self.assertIn("已集成开发分支（2）:", output)
        self.assertIn(f"- {feature_a}  [不存在]", output)
        self.assertIn(f"- {feature_b}  [本地 + 远端]", output)

    def create_viewed_integration(self) -> str:
        """创建已推送、集成了 viewa 的 dev 分支，再在本地追加 viewc 但不推送。"""
        integration = f"dev_1.0.0_view_{TEST_DATE}"
        run_flow(self.repo, bm.create_feature_branch, ["1", "viewa", "登录开发", "y"])
        git(self.repo, "checkout", "master")
        self.tag_version("1.0.0")
        run_flow(self.repo, bm.create_integration_branch, ["1", "view", "all", "y", "y"])
        git(self.repo, "checkout", "master")
        run_flow(self.repo, bm.create_feature_branch, ["1", "viewc", "支付开发", "y"])
        git(self.repo, "checkout", "master")
        # 选中唯一的集成分支与唯一的候选开发分支，最后不推送
        run_flow(self.repo, bm.add_branches_to_integration, ["1", "1", "y", "n"])
        git(self.repo, "checkout", "master")
        return integration

    def test_view_integration_branch_uses_local_when_ahead_of_remote(self) -> None:
        integration = self.create_viewed_integration()
        self.assertNotEqual(
            git(self.repo, "rev-parse", integration),
            git(self.repo, "rev-parse", f"origin/{integration}"),
        )

        _, output = run_flow(self.repo, bm.view_integration_branch, ["1"])

        self.assertIn("个提交未推送到远端", output)
        desc_line = next(line for line in output.splitlines() if line.strip().startswith("描述:"))
        self.assertEqual(set(desc_line.split(":", 1)[1].strip().split(",")), {"登录开发", "支付开发"})
        self.assertIn("已集成开发分支（2）:", output)

    def test_view_integration_branch_uses_remote_when_local_is_behind(self) -> None:
        integration = self.create_viewed_integration()
        # 推送后把本地回退到旧版本：本地落后远端，应读远端最新描述
        git(self.repo, "push", "origin", integration)
        git(self.repo, "branch", "-f", integration, f"{integration}~2")

        _, output = run_flow(self.repo, bm.view_integration_branch, ["1"])

        self.assertNotIn("未推送到远端", output)
        desc_line = next(line for line in output.splitlines() if line.strip().startswith("描述:"))
        self.assertEqual(set(desc_line.split(":", 1)[1].strip().split(",")), {"登录开发", "支付开发"})

    def test_view_integration_branch_without_records(self) -> None:
        integration = f"dev_1.0.0_empty_{TEST_DATE}"
        self.create_remote_integration(integration)

        result, output = run_flow(self.repo, bm.view_integration_branch, ["1"])

        self.assertTrue(result)
        self.assertIn(f"集成分支: {integration}  [仅远端]", output)
        self.assertIn("描述:     未记录描述", output)
        self.assertIn("已集成开发分支: 未记录已集成的开发分支", output)

    def test_view_feature_branch_shows_description_and_integrations(self) -> None:
        feature = f"feature_viewa_{TEST_DATE}"
        kept = f"dev_1.0.0_keep_{TEST_DATE}"
        deleted = f"dev_1.0.0_gone_{TEST_DATE}"
        run_flow(self.repo, bm.create_feature_branch, ["1", "viewa", "登录开发", "y"])
        git(self.repo, "checkout", "master")
        self.tag_version("1.0.0")
        run_flow(self.repo, bm.create_integration_branch, ["1", "keep", "all", "y", "y"])
        git(self.repo, "checkout", "master")
        run_flow(self.repo, bm.create_integration_branch, ["1", "gone", "all", "y", "y"])
        git(self.repo, "checkout", "master")
        # 被删除的集成分支在 git log --all 中已不可达，另起分支保留其追踪提交，确保记录仍能扫描到
        git(self.repo, "branch", "keep_record", deleted)
        git(self.repo, "branch", "-D", deleted)
        git(self.repo, "push", "origin", "--delete", deleted)

        result, output = run_flow(self.repo, bm.view_feature_branch, ["1"])

        self.assertTrue(result)
        self.assertIn(f"开发分支: {feature}  [本地 + 远端]", output)
        self.assertIn("描述:     登录开发", output)
        self.assertIn("所属集成分支（1）:", output)
        self.assertIn(f"- {kept}  [本地 + 远端]", output)
        self.assertNotIn(deleted, output)

    def test_view_feature_branch_without_integrations(self) -> None:
        feature = f"feature_lonely_{TEST_DATE}"
        run_flow(self.repo, bm.create_feature_branch, ["1", "lonely", "独立开发", "n"])
        git(self.repo, "checkout", "master")

        result, output = run_flow(self.repo, bm.view_feature_branch, ["1"])

        self.assertTrue(result)
        self.assertIn(f"开发分支: {feature}  [仅本地]", output)
        self.assertIn("描述:     独立开发", output)
        self.assertIn("所属集成分支: 尚未被任何集成分支集成", output)

    def test_view_feature_branch_without_feature_branches(self) -> None:
        result, output = run_flow(self.repo, bm.view_feature_branch, [])

        self.assertIsNone(result)
        self.assertIn("没有找到开发分支", output)

    def test_view_integration_branch_without_integration_branches(self) -> None:
        result, output = run_flow(self.repo, bm.view_integration_branch, [])

        self.assertIsNone(result)
        self.assertIn("没有找到集成分支", output)

    def test_create_feature_branch_restores_remote_only_branch(self) -> None:
        branch = f"feature_test_{TEST_DATE}"
        self.create_remote_feature(branch, "remote feature commit")

        _, output = run_flow(self.repo, bm.create_feature_branch, ["1", "test", "远端恢复"])

        self.assertIn("检测到同名远端分支", output)
        self.assertIn(branch, self.local_branches())

    def test_create_feature_branch_can_use_current_branch_as_base(self) -> None:
        parent = f"feature_parent_{TEST_DATE}"
        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", parent)
        (self.repo / "parent.txt").write_text("parent\n", encoding="utf-8")
        git(self.repo, "add", "parent.txt")
        git(self.repo, "commit", "-m", "parent commit")

        _, output = run_flow(
            self.repo,
            bm.create_feature_branch,
            ["2", "y", "1", "child", "子分支开发", "n"],
        )

        child = f"feature_child_{TEST_DATE}"
        self.assertIn(f"已创建并切换到: {child}  (基于 {parent})", output)
        self.assertEqual(git(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), child)
        self.assertTrue((self.repo / "parent.txt").exists())

    def test_create_feature_branch_writes_description_commit(self) -> None:
        _, output = run_flow(
            self.repo,
            bm.create_feature_branch,
            ["1", "desc", "登录开发", "n"],
        )

        branch = f"feature_desc_{TEST_DATE}"
        self.assertIn(f"已创建并切换到: {branch}  (基于 master)", output)
        self.assertIn("已记录版本描述: 登录开发", output)
        latest = git(self.repo, "log", "-1", "--pretty=format:%s", branch)
        self.assertEqual(latest, f"{bm.DESC_TAG}登录开发")
        self.assertEqual(bm.get_branch_description.__name__, "get_branch_description")
        with pushd(self.repo):
            self.assertEqual(bm.get_branch_description(branch), "登录开发")

    def test_create_feature_branch_requires_nonempty_description(self) -> None:
        _, output = run_flow(
            self.repo,
            bm.create_feature_branch,
            ["1", "nodesc", "", "必填描述", "n"],
        )

        branch = f"feature_nodesc_{TEST_DATE}"
        self.assertIn(f"已创建并切换到: {branch}", output)
        self.assertIn("版本描述不能为空", output)
        self.assertIn("已记录版本描述: 必填描述", output)
        latest = git(self.repo, "log", "-1", "--pretty=format:%s", branch)
        self.assertEqual(latest, f"{bm.DESC_TAG}必填描述")

    def test_create_integration_branch_writes_description_summary(self) -> None:
        run_flow(self.repo, bm.create_feature_branch, ["1", "login", "登录开发", "n"])
        git(self.repo, "checkout", "master")
        run_flow(self.repo, bm.create_feature_branch, ["1", "signup", "注册开发", "n"])
        git(self.repo, "checkout", "master")
        self.tag_version("1.0.0")

        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["1", "account", "all", "y", "n"],
        )

        integration = f"dev_1.0.0_account_{TEST_DATE}"
        self.assertIn(f"已创建集成分支: {integration}", output)
        self.assertIn(f"已写入集成分支描述提交: {integration}", output)
        latest = git(
            self.repo,
            "log",
            "-1",
            "--pretty=format:%s",
            integration,
        )
        self.assertTrue(latest.startswith(bm.DESC_TAG))
        descs = set(latest[len(bm.DESC_TAG):].split(','))
        self.assertEqual(descs, {'登录开发', '注册开发'})

    def test_create_release_branch_inherits_from_dev(self) -> None:
        feature_a = f"feature_rela_{TEST_DATE}"
        feature_b = f"feature_relb_{TEST_DATE}"
        dev_branch = f"dev_2.9.0_rel_{TEST_DATE}"
        release_branch = f"release_3.0.0_{TEST_DATE}"

        run_flow(self.repo, bm.create_feature_branch, ["1", "rela", "功能A", "n"])
        git(self.repo, "checkout", "master")
        run_flow(self.repo, bm.create_feature_branch, ["1", "relb", "功能B", "n"])
        git(self.repo, "checkout", "master")

        # 创建 dev 集成分支，把两个 feature 集成进去；版本号取最新 Tag 2.9.0
        self.tag_version("2.9.0")
        run_flow(
            self.repo,
            bm.create_integration_branch,
            ["1", "rel", "all", "y", "n"],
        )
        git(self.repo, "checkout", "master")

        # 创建 release 分支，选择"从已有 dev 集成分支继承"
        # select_one: "2"=release, "2"=从 dev 继承, "1"=选择第一个 dev 分支
        # select_many: "all"=全选继承的开发分支
        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["2", "3.0.0", "2", "1", "all", "y", "n"],
        )

        self.assertIn(f"已创建集成分支: {release_branch}", output)
        self.assertIn(f"从 [{dev_branch}] 继承", output)
        self.assertIn(release_branch, self.local_branches())

        tracking = self.tracking_subjects(release_branch)
        self.assertTrue(len(tracking) > 0)
        subject = tracking[0]
        self.assertIn(feature_a, subject)
        self.assertIn(feature_b, subject)

    def test_create_release_branch_manual_select(self) -> None:
        run_flow(self.repo, bm.create_feature_branch, ["1", "manual", "手动选择", "n"])
        git(self.repo, "checkout", "master")

        # 先创建一个 dev 分支使两种选项出现
        self.tag_version("3.9.0")
        run_flow(
            self.repo,
            bm.create_integration_branch,
            ["1", "manual", "all", "y", "n"],
        )
        self.assertIn(f"dev_3.9.0_manual_{TEST_DATE}", self.local_branches())
        git(self.repo, "checkout", "master")

        feature = f"feature_manual_{TEST_DATE}"
        release = f"release_4.0.0_{TEST_DATE}"

        # 创建 release 分支，选"手动选择开发分支"
        # select_one: "2"=release, "1"=手动选择
        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["2", "4.0.0", "1", "all", "y", "n"],
        )

        self.assertIn(f"已创建集成分支: {release}", output)
        self.assertIn(release, self.local_branches())

    def test_create_dev_branch_reprompts_until_description_is_valid(self) -> None:
        run_flow(self.repo, bm.create_feature_branch, ["1", "reprompt", "重新输入", "n"])
        git(self.repo, "checkout", "master")
        self.tag_version("3.0.0")

        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["1", "-login", "login_v2", "login", "all", "y", "n"],
        )

        self.assertEqual(output.count("描述只能包含字母、数字和连字符"), 2)
        self.assertIn(f"已创建集成分支: dev_3.0.0_login_{TEST_DATE}", output)

    def test_create_release_branch_reprompts_until_version_is_valid(self) -> None:
        run_flow(self.repo, bm.create_feature_branch, ["1", "relver", "版本校验", "n"])
        git(self.repo, "checkout", "master")
        self.tag_version("3.0.0")
        self.tag_version("2.10.0")
        # 本地未推送的更大 Tag 不应作为远端最新版本提示
        git(self.repo, "tag", "9.0.0", "master")

        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["2", "3.1.0_login", "3.0.0", "3.1.0", "all", "y", "n"],
        )

        self.assertIn("远端当前最新版本: 3.0.0", output)
        self.assertIn("版本号格式必须是 数字.数字.数字", output)
        self.assertIn("版本 Tag [3.0.0] 已存在", output)
        self.assertIn(f"已创建集成分支: release_3.1.0_{TEST_DATE}", output)
        self.assertNotIn(f"release_3.1.0_login_{TEST_DATE}", self.local_branches())

    def test_create_release_no_dev_branches_skips_source_selection(self) -> None:
        run_flow(self.repo, bm.create_feature_branch, ["1", "nodev", "无dev", "n"])
        git(self.repo, "checkout", "master")

        feature = f"feature_nodev_{TEST_DATE}"
        release = f"release_5.0.0_{TEST_DATE}"

        # 没有 dev 分支时，release 直接进入选择开发分支流程，不弹选择来源
        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["2", "5.0.0", "all", "y", "n"],
        )

        self.assertIn("远端暂无「数字.数字.数字」格式的版本 Tag。", output)
        self.assertIn(f"已创建集成分支: {release}", output)
        self.assertIn(release, self.local_branches())

    def test_create_custom_integration_branch_uses_literal_name(self) -> None:
        run_flow(self.repo, bm.create_feature_branch, ["1", "customfeat", "自定义集成", "n"])
        git(self.repo, "checkout", "master")

        feature = f"feature_customfeat_{TEST_DATE}"
        custom_branch = "hotfix/demo-integration"

        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["3", custom_branch, "all", "y", "n"],
        )

        self.assertIn(f"已创建集成分支: {custom_branch}", output)
        self.assertIn(custom_branch, self.local_branches())
        self.assertFalse(any(
            b.startswith("dev_") and custom_branch in b
            for b in self.local_branches()
        ))
        with pushd(self.repo):
            self.assertIn(custom_branch, bm.get_integration_branches())

        tracking = self.tracking_subjects(custom_branch)
        self.assertTrue(any(feature in subject for subject in tracking))

    def test_create_integration_branch_can_merge_remote_only_feature(self) -> None:
        feature = f"feature_alpha_{TEST_DATE}"
        integration = f"dev_1.0.0_alpha_{TEST_DATE}"
        self.create_remote_feature(feature, "alpha commit")
        self.create_remote_integration(integration)
        self.tag_version("1.0.0")

        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["1", "alpha", "1", "y", "n"],
        )

        self.assertIn("检测到同名远端集成分支", output)
        self.assertIn(feature, self.local_branches())
        self.assertIn(integration, self.local_branches())

    def test_create_integration_branch_prefers_remote_feature_over_stale_local(self) -> None:
        feature = f"feature_create_remote_{TEST_DATE}"
        integration = f"dev_1.1.0_sync_{TEST_DATE}"
        self.tag_version("1.1.0")

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", feature)
        (self.repo / "create-sync.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "create-sync.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)
        git(self.repo, "checkout", "master")

        other = self.clone_remote_repo("create-integration-updater")
        git(other, "checkout", "-b", feature, "--track", f"origin/{feature}")
        (other / "create-sync.txt").write_text("v2\n", encoding="utf-8")
        git(other, "commit", "-am", "feature v2")
        git(other, "push", "origin", feature)

        _, output = run_flow(
            self.repo,
            bm.create_integration_branch,
            ["1", "sync", "1", "y", "n"],
        )

        self.assertEqual((self.repo / "create-sync.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertIn(f"已创建集成分支: {integration}", output)

    def test_update_integration_branch_restores_remote_only_branches(self) -> None:
        feature = f"feature_sync_{TEST_DATE}"
        integration = f"dev_2.0.0_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", feature)
        (self.repo / "sync.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "sync.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.MERGE_TAG} {integration} <- {feature}")
        git(self.repo, "push", "-u", "origin", integration)

        git(self.repo, "checkout", feature)
        (self.repo / "sync.txt").write_text("v2\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "feature v2")
        git(self.repo, "push", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "branch", "-D", feature)
        git(self.repo, "branch", "-D", integration)
        previous_tracking = self.tracking_subjects(integration)

        _, output = run_flow(
            self.repo,
            bm.update_integration_branch,
            ["1", "y", "n"],
        )

        self.assertIn(feature, self.local_branches())
        self.assertIn(integration, self.local_branches())
        self.assertIn("已同步 (1)", output)
        self.assertIn("最新提交: feature v2", output)
        self.assertEqual(self.tracking_subjects(integration), previous_tracking)

    def test_update_integration_branch_prefers_remote_branch_over_stale_local(self) -> None:
        feature = f"feature_remote_preferred_{TEST_DATE}"
        integration = f"dev_2.1.0_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", feature)
        (self.repo / "sync.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "sync.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.MERGE_TAG} {integration} <- {feature}")
        git(self.repo, "push", "-u", "origin", integration)

        git(self.repo, "checkout", feature)
        (self.repo / "sync.txt").write_text("v2\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "feature v2")
        git(self.repo, "push", "origin", feature)
        git(self.repo, "reset", "--hard", "HEAD~1")

        git(self.repo, "checkout", integration)
        _, output = run_flow(
            self.repo,
            bm.update_integration_branch,
            ["1", "y", "n"],
        )

        self.assertIn("本地 + 远端，更新时将优先使用远端", output)
        self.assertIn("已同步 (1)", output)
        self.assertIn("最新提交: feature v2", output)
        self.assertEqual((self.repo / "sync.txt").read_text(encoding="utf-8"), "v2\n")

    def test_update_integration_branch_syncs_remote_integration_before_merging(self) -> None:
        feature = f"feature_update_target_{TEST_DATE}"
        integration = f"dev_2.1.1_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", feature)
        (self.repo / "update-target.txt").write_text("feature v1\n", encoding="utf-8")
        git(self.repo, "add", "update-target.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.MERGE_TAG} {integration} <- {feature}")
        git(self.repo, "push", "-u", "origin", integration)
        git(self.repo, "checkout", "master")

        other = self.clone_remote_repo("integration-updater")
        git(other, "checkout", "-b", integration, "--track", f"origin/{integration}")
        (other / "remote-integration.txt").write_text("remote integration update\n", encoding="utf-8")
        git(other, "add", "remote-integration.txt")
        git(other, "commit", "-m", "integration remote update")
        git(other, "push", "origin", integration)

        git(self.repo, "checkout", feature)
        (self.repo / "update-target.txt").write_text("feature v2\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "feature v2")
        git(self.repo, "push", "origin", feature)
        git(self.repo, "checkout", "master")

        _, output = run_flow(
            self.repo,
            bm.update_integration_branch,
            ["1", "y", "n"],
        )

        self.assertEqual((self.repo / "remote-integration.txt").read_text(encoding="utf-8"), "remote integration update\n")
        self.assertEqual((self.repo / "update-target.txt").read_text(encoding="utf-8"), "feature v2\n")
        self.assertIn(f"本地分支已同步到远端最新: {integration}", output)

    def test_update_integration_branch_syncs_remote_master_before_compare(self) -> None:
        feature = f"feature_master_sync_{TEST_DATE}"
        integration = f"dev_2.2.0_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", feature)
        (self.repo / "master-sync.txt").write_text("feature\n", encoding="utf-8")
        git(self.repo, "add", "master-sync.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.MERGE_TAG} {integration} <- {feature}")
        git(self.repo, "push", "-u", "origin", integration)
        git(self.repo, "checkout", "master")

        other = self.clone_remote_repo("master-updater")
        git(other, "checkout", "master")
        (other / "README.md").write_text("init\nremote master update\n", encoding="utf-8")
        git(other, "commit", "-am", "master v2")
        git(other, "push", "origin", "master")

        _, output = run_flow(
            self.repo,
            bm.update_integration_branch,
            ["1", "y", "n"],
        )

        self.assertIn("检测到 master 有 1 个新提交", output)
        self.assertIn("已同步最新主干代码: master", output)
        merge_ancestor = subprocess.run(
            ["git", "merge-base", "--is-ancestor", "origin/master", integration],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )
        self.assertEqual(merge_ancestor.returncode, 0, msg=output)

    def test_update_integration_branch_merges_features_before_master(self) -> None:
        feature = f"feature_resolved_master_{TEST_DATE}"
        integration = f"dev_2.2.1_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        (self.repo / "conflict-order.txt").write_text("base\n", encoding="utf-8")
        git(self.repo, "add", "conflict-order.txt")
        git(self.repo, "commit", "-m", "add conflict order base")
        git(self.repo, "push", "origin", "master")

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "conflict-order.txt").write_text("feature v1\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.MERGE_TAG} {integration} <- {feature}")
        git(self.repo, "push", "-u", "origin", integration)

        git(self.repo, "checkout", "master")
        (self.repo / "conflict-order.txt").write_text("master v2\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "master v2")
        git(self.repo, "push", "origin", "master")

        git(self.repo, "checkout", feature)
        git(self.repo, "merge", "master", check=False)
        (self.repo / "conflict-order.txt").write_text("resolved by feature\n", encoding="utf-8")
        git(self.repo, "add", "conflict-order.txt")
        git(self.repo, "commit", "-m", "merge master into feature with resolution")
        git(self.repo, "push", "origin", feature)
        git(self.repo, "checkout", integration)

        result, output = run_flow(
            self.repo,
            bm.update_integration_branch,
            ["1", "y", "n"],
        )

        self.assertTrue(result, msg=output)
        self.assertIn("已同步 (1)", output)
        self.assertIn("主干已是最新: master", output)
        self.assertEqual((self.repo / "conflict-order.txt").read_text(encoding="utf-8"), "resolved by feature\n")

    def test_pull_remote_branch_to_local(self) -> None:
        branch = f"feature_pull_{TEST_DATE}"
        self.create_remote_feature(branch, "pull me")

        _, output = run_flow(
            self.repo,
            bm.pull_remote_branch_to_local,
            ["1", "y"],
        )

        self.assertIn(branch, self.local_branches())
        self.assertIn(f"已将远端分支拉取到本地并切换到: {branch}", output)

    def test_delete_remote_only_branch(self) -> None:
        branch = f"feature_delete_{TEST_DATE}"
        self.create_remote_feature(branch, "delete me")

        _, output = run_flow(
            self.repo,
            lambda: bm.delete_branches(include_remote=True),
            ["1", "y", "y"],
        )

        remote_refs = git(self.repo, "branch", "-r", "--format=%(refname:short)")
        self.assertNotIn(f"origin/{branch}", remote_refs.splitlines())
        self.assertIn("有未合入 master 的提交", output)
        self.assertIn("远端已删除", output)

    def test_delete_remote_only_branch_keeps_it_when_force_is_declined(self) -> None:
        branch = f"feature_delete_keep_{TEST_DATE}"
        self.create_remote_feature(branch, "keep me")

        _, output = run_flow(
            self.repo,
            lambda: bm.delete_branches(include_remote=True),
            ["1", "y", "n"],
        )

        remote_refs = git(self.repo, "branch", "-r", "--format=%(refname:short)")
        self.assertIn(f"origin/{branch}", remote_refs.splitlines())
        self.assertIn(f"已跳过: {branch}", output)

    def test_add_branches_to_integration_syncs_remote_target_and_prefers_remote_feature(self) -> None:
        feature = f"feature_add_remote_{TEST_DATE}"
        integration = f"dev_2.3.0_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "push", "-u", "origin", integration)
        git(self.repo, "checkout", "master")

        other = self.clone_remote_repo("add-integration-updater")
        git(other, "checkout", "-b", integration, "--track", f"origin/{integration}")
        (other / "integration-target.txt").write_text("target remote update\n", encoding="utf-8")
        git(other, "add", "integration-target.txt")
        git(other, "commit", "-m", "integration target update")
        git(other, "push", "origin", integration)

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "add-sync.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "add-sync.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)
        git(self.repo, "checkout", "master")

        other_feature = self.clone_remote_repo("add-feature-updater")
        git(other_feature, "checkout", "-b", feature, "--track", f"origin/{feature}")
        (other_feature / "add-sync.txt").write_text("v2\n", encoding="utf-8")
        git(other_feature, "commit", "-am", "feature v2")
        git(other_feature, "push", "origin", feature)

        _, output = run_flow(
            self.repo,
            bm.add_branches_to_integration,
            ["1", "1", "y", "n"],
        )

        self.assertEqual((self.repo / "integration-target.txt").read_text(encoding="utf-8"), "target remote update\n")
        self.assertEqual((self.repo / "add-sync.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertIn(f"本地分支已同步到远端最新: {integration}", output)

    def test_add_branches_consolidates_tracking_and_description(self) -> None:
        feature_a = f"feature_cons_first_{TEST_DATE}"
        feature_b = f"feature_cons_second_{TEST_DATE}"
        integration = f"dev_5.0.0_cons_{TEST_DATE}"
        self.tag_version("5.0.0")

        run_flow(self.repo, bm.create_feature_branch, ["1", "cons_first", "test1", "n"])
        git(self.repo, "checkout", "master")

        # 创建集成分支，只有一个 feature 可选，all 即选中它
        run_flow(
            self.repo,
            bm.create_integration_branch,
            ["1", "cons", "all", "y", "n"],
        )

        tracking_before = self.tracking_subjects(integration)
        self.assertEqual(len(tracking_before), 1)
        self.assertIn(feature_a, tracking_before[0])
        self.assertNotIn(feature_b, tracking_before[0])

        # 创建第二个 feature
        git(self.repo, "checkout", "master")
        run_flow(self.repo, bm.create_feature_branch, ["1", "cons_second", "test2", "n"])
        git(self.repo, "checkout", "master")

        # 添加第二个 feature 到集成分支（只有一个候选）
        _, output = run_flow(
            self.repo,
            bm.add_branches_to_integration,
            ["1", "1", "y", "n"],
        )

        # DREO-MERGE 应包含两个 feature
        tracking_after = self.tracking_subjects(integration)
        latest_tracking = tracking_after[0]
        self.assertIn(feature_a, latest_tracking)
        self.assertIn(feature_b, latest_tracking)

        # DREO-DESC 应包含两个描述
        desc_subject = git(
            self.repo, "log", integration, "--first-parent", "-F",
            f"--grep={bm.DESC_TAG}", "--pretty=format:%s", "-1",
        )
        self.assertIn("test1", desc_subject)
        self.assertIn("test2", desc_subject)

    def test_show_status_includes_local_and_remote_counts(self) -> None:
        local_feature = f"feature_local_{TEST_DATE}"
        remote_feature = f"feature_remote_{TEST_DATE}"
        local_integration = f"dev_1.0.0_{TEST_DATE}"
        remote_integration = f"dev_2.0.0_{TEST_DATE}"

        git(self.repo, "checkout", "-b", local_feature)
        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", local_integration)
        git(self.repo, "checkout", "master")

        self.create_remote_feature(remote_feature, "remote only feature")
        self.create_remote_integration(remote_integration)

        _, output = run_flow(self.repo, bm.show_status, [])

        self.assertNotIn("分支描述:", output)
        self.assertIn("开发分支: 2（本地：1，远端：1）", output)
        self.assertIn("集成分支: 2（本地：1，远端：1）", output)

    def test_show_status_includes_current_branch_integration_relationships(self) -> None:
        feature_a = f"feature_status_a_{TEST_DATE}"
        feature_b = f"bugfix_status_b_{TEST_DATE}"
        integration = f"dev_6.0.0_{TEST_DATE}"

        git(self.repo, "checkout", "-b", feature_a)
        (self.repo / "status-a.txt").write_text("a\n", encoding="utf-8")
        git(self.repo, "add", "status-a.txt")
        git(self.repo, "commit", "-m", "status feature a")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.DESC_TAG}开发分支说明")

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", feature_b)
        (self.repo / "status-b.txt").write_text("b\n", encoding="utf-8")
        git(self.repo, "add", "status-b.txt")
        git(self.repo, "commit", "-m", "status feature b")

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature_a, "-m", f"Merge branch '{feature_a}' into {integration}")
        git(self.repo, "merge", "--no-ff", feature_b, "-m", f"Merge branch '{feature_b}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.DESC_TAG}集成分支说明")
        git(
            self.repo,
            "commit",
            "--allow-empty",
            "-m",
            f"{bm.MERGE_TAG} {integration} <- {feature_a},{feature_b}",
        )

        git(self.repo, "checkout", feature_a)
        with mock.patch.object(bm.owner_module("run_git"), "run_git", wraps=bm.run_git) as feature_run_git:
            _, feature_output = run_flow(self.repo, bm.show_status, [])
        self.assertIn(f"已被以下集成分支集成: {integration}", feature_output)
        self.assertIn("分支描述: 开发分支说明", feature_output)
        feature_log_calls = [
            call for call in feature_run_git.call_args_list
            if call.args[:4] == (
                "log", "--all", "-F", f"--grep={bm.MERGE_TAG}"
            )
        ]
        self.assertEqual(len(feature_log_calls), 1)

        git(self.repo, "checkout", integration)
        with mock.patch.object(bm.owner_module("run_git"), "run_git", wraps=bm.run_git) as integration_run_git:
            _, integration_output = run_flow(self.repo, bm.show_status, [])
        self.assertIn("分支描述: 集成分支说明", integration_output)
        self.assertIn(
            f"当前集成的开发分支: {feature_a}、{feature_b}",
            integration_output,
        )
        integration_log_calls = [
            call for call in integration_run_git.call_args_list
            if call.args[:4] == (
                "log", "--all", "-F", f"--grep={bm.MERGE_TAG}"
            )
        ]
        self.assertEqual(len(integration_log_calls), 1)

    def test_branch_lists_filter_invalid_remote_names(self) -> None:
        valid_feature = f"feature_valid_{TEST_DATE}"
        valid_integration = f"dev_1.0.0_{TEST_DATE}"

        self.create_remote_feature(valid_feature, "valid feature")
        self.create_remote_integration(valid_integration)
        self.create_remote_integration("dev_automate")
        self.create_remote_integration("release_3.1.0_hec")

        with pushd(self.repo):
            bm.refresh_remote_refs()
            feature_branches = bm.get_feature_branches()
            integration_branches = bm.get_integration_branches()

        self.assertIn(valid_feature, feature_branches)
        self.assertIn(valid_integration, integration_branches)
        self.assertNotIn("dev_automate", integration_branches)
        self.assertNotIn("release_3.1.0_hec", integration_branches)

    def test_pull_remote_branch_to_local_supports_paging(self) -> None:
        branches = [f"feature_page_{i:02d}_202603{i:02d}" for i in range(1, 22)]
        for branch in branches:
            self.create_remote_feature(branch, f"create {branch}")

        target_branch = branches[0]
        _, output = run_flow(
            self.repo,
            bm.pull_remote_branch_to_local,
            ["__DOWN__", "21", "y"],
        )

        self.assertIn(target_branch, self.local_branches())

    def test_pull_remote_branch_to_local_reads_local_branches_once_for_display(self) -> None:
        calls = {"local": 0}

        original_refresh = bm.refresh_remote_refs
        original_get_remote = bm.get_remote_branches
        original_get_local = bm.get_local_branches
        original_select_one = bm.select_one

        def fake_get_local():
            calls["local"] += 1
            return ["master"]

        try:
            bm.owner_module("refresh_remote_refs").refresh_remote_refs = lambda: True
            bm.owner_module("get_remote_branches").get_remote_branches = lambda: ["feature_alpha_20260319", "feature_beta_20260319"]
            bm.owner_module("get_local_branches").get_local_branches = fake_get_local
            bm.owner_module("select_one").select_one = lambda options, prompt="请选择": None

            with pushd(self.repo), contextlib.redirect_stdout(io.StringIO()):
                bm.pull_remote_branch_to_local()
        finally:
            bm.owner_module("refresh_remote_refs").refresh_remote_refs = original_refresh
            bm.owner_module("get_remote_branches").get_remote_branches = original_get_remote
            bm.owner_module("get_local_branches").get_local_branches = original_get_local
            bm.owner_module("select_one").select_one = original_select_one

        self.assertEqual(calls["local"], 1)

    def test_delete_branches_reads_branch_sets_once_for_display(self) -> None:
        calls = {"local": 0, "remote": 0}

        original_get_local = bm.get_local_branches
        original_get_remote = bm.get_remote_branches
        original_select_many = bm.select_many

        def fake_get_local():
            calls["local"] += 1
            return ["master", "feature_alpha_20260319"]

        def fake_get_remote():
            calls["remote"] += 1
            return ["feature_alpha_20260319", "feature_beta_20260319"]

        try:
            bm.owner_module("get_local_branches").get_local_branches = fake_get_local
            bm.owner_module("get_remote_branches").get_remote_branches = fake_get_remote
            bm.owner_module("select_many").select_many = lambda options, prompt="", auto_confirm_single=False: None

            with pushd(self.repo), contextlib.redirect_stdout(io.StringIO()):
                bm.delete_branches(include_remote=True)
        finally:
            bm.owner_module("get_local_branches").get_local_branches = original_get_local
            bm.owner_module("get_remote_branches").get_remote_branches = original_get_remote
            bm.owner_module("select_many").select_many = original_select_many

        # 删除分支页仍会为受保护分支判断读取一次基线分支信息，
        # 这里验证的是“不会按分支数量重复查询”，因此约束为常数次读取。
        self.assertLessEqual(calls["local"], 2)
        self.assertLessEqual(calls["remote"], 2)

    def test_merge_master_to_current_branch(self) -> None:
        feature = f"feature_merge_base_{TEST_DATE}"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "feature.txt").write_text("feature work\n", encoding="utf-8")
        git(self.repo, "add", "feature.txt")
        git(self.repo, "commit", "-m", "feature work")

        git(self.repo, "checkout", "master")
        (self.repo / "master.txt").write_text("master update\n", encoding="utf-8")
        git(self.repo, "add", "master.txt")
        git(self.repo, "commit", "-m", "master update")

        git(self.repo, "checkout", feature)

        _, output = run_flow(
            self.repo,
            bm.merge_master_to_current,
            ["y", "n"],
        )

        merge_result = subprocess.run(
            ["git", "merge-base", "--is-ancestor", "master", feature],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertEqual(merge_result.returncode, 0)
        self.assertIn("合并主干代码成功: master", output)

    def test_prompt_merge_master_for_behind_feature_branch_can_merge_immediately(self) -> None:
        feature = f"feature_startup_prompt_{TEST_DATE}"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "startup-feature.txt").write_text("feature work\n", encoding="utf-8")
        git(self.repo, "add", "startup-feature.txt")
        git(self.repo, "commit", "-m", "feature work")

        git(self.repo, "checkout", "master")
        (self.repo / "startup-master.txt").write_text("master update\n", encoding="utf-8")
        git(self.repo, "add", "startup-master.txt")
        git(self.repo, "commit", "-m", "master update")
        git(self.repo, "push", "origin", "master")
        git(self.repo, "checkout", feature)

        _, output = run_flow(
            self.repo,
            bm.prompt_merge_master_for_behind_feature_branch,
            ["y", "n"],
        )

        self.assertTrue((self.repo / "startup-master.txt").exists())
        self.assertIn(f"检测到当前开发分支 [{feature}] 落后 [master] 1 个提交", output)
        self.assertIn("合并主干代码成功: master", output)

    def test_prompt_merge_master_for_behind_feature_branch_skips_non_feature_branch(self) -> None:
        integration = f"dev_prompt_{TEST_DATE}"

        git(self.repo, "checkout", "-b", integration)
        (self.repo / "integration-startup.txt").write_text("integration work\n", encoding="utf-8")
        git(self.repo, "add", "integration-startup.txt")
        git(self.repo, "commit", "-m", "integration work")

        git(self.repo, "checkout", "master")
        (self.repo / "integration-master.txt").write_text("master update\n", encoding="utf-8")
        git(self.repo, "add", "integration-master.txt")
        git(self.repo, "commit", "-m", "master update")
        git(self.repo, "push", "origin", "master")
        git(self.repo, "checkout", integration)

        result, output = run_flow(
            self.repo,
            bm.prompt_merge_master_for_behind_feature_branch,
            [],
        )

        self.assertFalse(result)
        self.assertFalse((self.repo / "integration-master.txt").exists())
        self.assertNotIn("检测到当前开发分支", output)

    def test_merge_master_to_current_syncs_remote_current_branch(self) -> None:
        feature = f"feature_merge_remote_{TEST_DATE}"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "feature-remote.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "feature-remote.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        other = self.clone_remote_repo("merge-current-updater")
        git(other, "checkout", "-b", feature, "--track", f"origin/{feature}")
        (other / "feature-remote.txt").write_text("v2\n", encoding="utf-8")
        git(other, "commit", "-am", "feature v2")
        git(other, "push", "origin", feature)

        git(self.repo, "checkout", "master")
        (self.repo / "master-current.txt").write_text("master update\n", encoding="utf-8")
        git(self.repo, "add", "master-current.txt")
        git(self.repo, "commit", "-m", "master update")
        git(self.repo, "push", "origin", "master")
        git(self.repo, "checkout", feature)

        _, output = run_flow(
            self.repo,
            bm.merge_master_to_current,
            ["y", "n"],
        )

        self.assertEqual((self.repo / "feature-remote.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertTrue((self.repo / "master-current.txt").exists())
        merge_result = subprocess.run(
            ["git", "merge-base", "--is-ancestor", f"origin/{feature}", feature],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )
        self.assertEqual(merge_result.returncode, 0, msg=output)
        self.assertIn(f"本地分支已同步到远端最新: {feature}", output)

    def test_merge_master_to_current_stops_when_base_cannot_fast_forward(self) -> None:
        feature = f"feature_merge_blocked_{TEST_DATE}"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "feature-blocked.txt").write_text("feature work\n", encoding="utf-8")
        git(self.repo, "add", "feature-blocked.txt")
        git(self.repo, "commit", "-m", "feature work")

        other = self.clone_remote_repo("master-diverged-updater")
        git(other, "checkout", "master")
        (other / "README.md").write_text("init\nremote master update\n", encoding="utf-8")
        git(other, "commit", "-am", "master remote update")
        git(other, "push", "origin", "master")

        git(self.repo, "checkout", "master")
        (self.repo / "local-master.txt").write_text("local master only\n", encoding="utf-8")
        git(self.repo, "add", "local-master.txt")
        git(self.repo, "commit", "-m", "master local update")
        git(self.repo, "checkout", feature)

        before_feature_head = git(self.repo, "rev-parse", feature)
        result, output = run_flow(
            self.repo,
            bm.merge_master_to_current,
            ["y"],
        )
        after_feature_head = git(self.repo, "rev-parse", feature)

        self.assertFalse(result)
        self.assertEqual(before_feature_head, after_feature_head)
        self.assertIn("同步 [master] 到远端最新失败", output)
        self.assertNotIn("合并主干代码成功: master", output)

    def test_merge_release_to_master_uses_remote_latest_and_updates_local_release(self) -> None:
        release = f"release_1.0.1_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", release)
        (self.repo / "release.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "release.txt")
        git(self.repo, "commit", "-m", "release v1")
        git(self.repo, "push", "-u", "origin", release)
        git(self.repo, "checkout", "master")

        other = self.clone_remote_repo("release-updater")
        git(other, "checkout", "-b", release, "--track", f"origin/{release}")
        (other / "release.txt").write_text("v2\n", encoding="utf-8")
        git(other, "commit", "-am", "release v2")
        git(other, "push", "origin", release)

        with mock.patch.object(bm.owner_module("run_git"), "run_git", wraps=bm.run_git) as run_git_mock:
            _, output = run_flow(
                self.repo,
                bm.merge_to_master,
                ["1", "y", "y"],
            )

        self.assertEqual((self.repo / "release.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertEqual(git(self.repo, "show", f"{release}:release.txt"), "v2")
        self.assertEqual(
            git(self.repo, "rev-parse", release),
            git(self.repo, "rev-parse", f"origin/{release}"),
        )
        self.assertIn(f"本地分支已同步到远端最新: {release}", output)
        self.assertEqual(
            git(self.repo, "rev-parse", "1.0.1^{}"),
            git(self.repo, "rev-parse", "master"),
        )
        self.assertEqual(
            git(self.remote, "rev-parse", "refs/tags/1.0.1^{}"),
            git(self.repo, "rev-parse", "master"),
        )
        self.assertIn("已根据发布分支", output)
        self.assertEqual(
            git(self.remote, "rev-parse", "master"),
            git(self.repo, "rev-parse", "master"),
        )
        self.assertTrue(any(
            call.args[:3] == ("push", "--atomic", "origin")
            for call in run_git_mock.call_args_list
        ))
        self.assertIn("[master] 与 Tag [1.0.1] 已原子推送到远端 origin", output)

    def test_merge_release_to_master_skips_when_release_is_already_merged(self) -> None:
        release = f"release_1.0.2_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", release)
        (self.repo / "release-skip.txt").write_text("done\n", encoding="utf-8")
        git(self.repo, "add", "release-skip.txt")
        git(self.repo, "commit", "-m", "release ready")
        git(self.repo, "push", "-u", "origin", release)
        git(self.repo, "checkout", "master")

        _, first_output = run_flow(
            self.repo,
            bm.merge_to_master,
            ["1", "y", "y"],
        )
        first_head = git(self.repo, "rev-parse", "HEAD")

        (self.repo / "after-release.txt").write_text("next\n", encoding="utf-8")
        git(self.repo, "add", "after-release.txt")
        git(self.repo, "commit", "-m", "master after release")
        advanced_head = git(self.repo, "rev-parse", "HEAD")

        _, second_output = run_flow(
            self.repo,
            bm.merge_to_master,
            ["1", "y", "n"],
        )
        second_head = git(self.repo, "rev-parse", "HEAD")

        self.assertIn(f"[{release}] 已成功合并到 master！", first_output)
        self.assertEqual(advanced_head, second_head)
        self.assertEqual(first_head, git(self.repo, "rev-parse", "1.0.2^{}"))
        self.assertIn(f"[{release}] 已合并到 master，已跳过此次操作。", second_output)
        self.assertNotIn(f"[{release}] 已成功合并到 master！", second_output)

    def test_already_merged_fast_forward_release_tags_release_tip(self) -> None:
        release = f"release_1.0.3_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", release)
        (self.repo / "ff-release.txt").write_text("release\n", encoding="utf-8")
        git(self.repo, "add", "ff-release.txt")
        git(self.repo, "commit", "-m", "fast-forward release")
        release_tip = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "push", "-u", "origin", release)

        git(self.repo, "checkout", "master")
        git(self.repo, "merge", "--ff-only", release)
        (self.repo / "after-ff-release.txt").write_text("next\n", encoding="utf-8")
        git(self.repo, "add", "after-ff-release.txt")
        git(self.repo, "commit", "-m", "master after fast-forward release")

        result, output = run_flow(
            self.repo,
            bm.merge_to_master,
            ["1", "y", "n"],
        )

        self.assertTrue(result)
        self.assertEqual(git(self.repo, "rev-parse", "1.0.3^{}"), release_tip)
        self.assertNotEqual(
            git(self.repo, "rev-parse", "1.0.3^{}"),
            git(self.repo, "rev-parse", "master"),
        )
        self.assertIn(f"[{release}] 已合并到 master，已跳过此次操作。", output)

    def test_release_publish_failure_preserves_related_feature_branches(self) -> None:
        feature = f"feature_release_publish_failure_{TEST_DATE}"
        release = f"release_1.0.4_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", feature)
        (self.repo / "publish-failure.txt").write_text("feature\n", encoding="utf-8")
        git(self.repo, "add", "publish-failure.txt")
        git(self.repo, "commit", "-m", "publish failure feature")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", release)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {release}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.MERGE_TAG} {release} <- {feature}")
        git(self.repo, "push", "-u", "origin", release)
        git(self.repo, "checkout", "master")

        with mock.patch.object(bm.owner_module("push_release_refs"), "push_release_refs", return_value=False):
            result, output = run_flow(
                self.repo,
                bm.merge_to_master,
                ["1", "y", "y"],
            )

        self.assertFalse(result)
        self.assertIn(feature, self.local_branches())
        self.assertIn(
            f"origin/{feature}",
            git(self.repo, "branch", "-r", "--format=%(refname:short)").splitlines(),
        )
        self.assertNotIn("是否立即删除这些关联开发分支", output)
        self.assertIn("远端发布失败，已保留关联开发分支", output)

    def test_atomic_release_push_does_not_partially_update_remote(self) -> None:
        tag_name = "atomic-conflict"
        remote_master_before = git(self.remote, "rev-parse", "master")

        git(self.repo, "tag", tag_name, remote_master_before)
        git(self.repo, "push", "origin", f"refs/tags/{tag_name}")
        git(self.repo, "tag", "-d", tag_name)

        (self.repo / "atomic-release.txt").write_text("release\n", encoding="utf-8")
        git(self.repo, "add", "atomic-release.txt")
        git(self.repo, "commit", "-m", "atomic release")
        local_master = git(self.repo, "rev-parse", "master")
        git(self.repo, "tag", tag_name, local_master)

        with pushd(self.repo):
            result = bm.push_release_refs("master", tag_name)

        self.assertFalse(result)
        self.assertEqual(git(self.remote, "rev-parse", "master"), remote_master_before)
        self.assertEqual(
            git(self.remote, "rev-parse", f"refs/tags/{tag_name}^{{}}"),
            remote_master_before,
        )

    def test_release_tag_failure_preserves_related_feature_branches(self) -> None:
        feature = f"feature_release_tag_failure_{TEST_DATE}"
        release = f"release_1.0.5_{TEST_DATE}"

        git(self.repo, "tag", "-a", "1.0.5", "-m", "existing tag")
        git(self.repo, "checkout", "-b", feature)
        (self.repo / "tag-failure.txt").write_text("feature\n", encoding="utf-8")
        git(self.repo, "add", "tag-failure.txt")
        git(self.repo, "commit", "-m", "tag failure feature")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", release)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {release}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.MERGE_TAG} {release} <- {feature}")
        git(self.repo, "push", "-u", "origin", release)
        git(self.repo, "checkout", "master")

        result, output = run_flow(
            self.repo,
            bm.merge_to_master,
            ["1", "y"],
        )

        self.assertFalse(result)
        self.assertIn(feature, self.local_branches())
        self.assertIn(
            f"origin/{feature}",
            git(self.repo, "branch", "-r", "--format=%(refname:short)").splitlines(),
        )
        self.assertNotIn("是否立即删除这些关联开发分支", output)
        self.assertIn("发布 Tag 创建失败，已保留关联开发分支", output)

    def test_merge_release_to_master_can_delete_related_feature_branches(self) -> None:
        feature = f"feature_release_cleanup_{TEST_DATE}"
        release = f"release_1.0.0_{TEST_DATE}"

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", feature)
        (self.repo / "cleanup.txt").write_text("cleanup\n", encoding="utf-8")
        git(self.repo, "add", "cleanup.txt")
        git(self.repo, "commit", "-m", "cleanup feature")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", release)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {release}")
        git(self.repo, "commit", "--allow-empty", "-m", f"{bm.MERGE_TAG} {release} <- {feature}")
        git(self.repo, "push", "-u", "origin", release)
        git(self.repo, "checkout", "master")

        _, output = run_flow(
            self.repo,
            bm.merge_to_master,
            ["1", "y", "y", "y"],
        )

        self.assertNotIn(feature, self.local_branches())
        remote_branches = git(self.repo, "branch", "-r", "--format=%(refname:short)").splitlines()
        self.assertNotIn(f"origin/{feature}", remote_branches)
        self.assertIn("是否立即删除这些关联开发分支", output)

    def test_confirm_reprompts_when_input_is_empty(self) -> None:
        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", f"feature_confirm_{TEST_DATE}")

        result, output = run_flow(
            self.repo,
            lambda: bm.confirm("是否继续"),
            ["", "n"],
        )

        self.assertFalse(result)
        self.assertIn("请输入 y 或 n", output)

    def test_delete_branches_supports_paging(self) -> None:
        branches = [f"feature_delete_page_{i:02d}_202603{i:02d}" for i in range(1, 22)]
        for branch in branches:
            git(self.repo, "checkout", "master")
            git(self.repo, "checkout", "-b", branch)
            (self.repo / f"{branch}.txt").write_text("x\n", encoding="utf-8")
            git(self.repo, "add", f"{branch}.txt")
            git(self.repo, "commit", "-m", f"commit {branch}")

        git(self.repo, "checkout", "master")
        ordered = bm.sort_branches_by_date(branches, limit=len(branches))
        target_branch = ordered[20]

        _, output = run_flow(
            self.repo,
            lambda: bm.delete_branches(include_remote=False),
            ["__DOWN__", "21", "y", "y"],
        )

        self.assertNotIn(target_branch, self.local_branches())
        self.assertIn("当前第 1/2 页", output)

    def test_delete_branches_auto_confirms_single_selection(self) -> None:
        branches = [f"feature_delete_auto_{i:02d}_202603{i:02d}" for i in range(1, 22)]
        for branch in branches:
            git(self.repo, "checkout", "master")
            git(self.repo, "checkout", "-b", branch)
            (self.repo / f"{branch}.txt").write_text("x\n", encoding="utf-8")
            git(self.repo, "add", f"{branch}.txt")
            git(self.repo, "commit", "-m", f"commit {branch}")

        git(self.repo, "checkout", "master")
        ordered = bm.sort_branches_by_date(branches, limit=len(branches))
        target_branch = ordered[9]

        _, output = run_flow(
            self.repo,
            lambda: bm.delete_branches(include_remote=False),
            ["10", "y", "y"],
        )

        self.assertNotIn(target_branch, self.local_branches())
        self.assertIn("将删除以下 1 个分支", output)


if __name__ == "__main__":
    unittest.main()
