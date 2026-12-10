#!/usr/bin/env python3
"""
参数化操作入口测试。
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = ROOT / "branch" if (ROOT / "branch").exists() else ROOT
OPERATE = CODE_ROOT / "dreo_branch_operate.py"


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


class BranchOperateTest(unittest.TestCase):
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
        # dev 集成分支版本号取远端最新的版本 Tag
        git(self.repo, "tag", "9.9.9")
        git(self.repo, "push", "origin", "9.9.9")

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_operate_updates_integration_branch_by_name(self) -> None:
        feature = "feature_demo_20260319"
        integration = "dev_3.6.0_20260319"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "demo.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "demo.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"[DREO-MERGE] {integration} <- {feature}")
        git(self.repo, "push", "-u", "origin", integration)

        git(self.repo, "checkout", feature)
        (self.repo / "demo.txt").write_text("v2\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "feature v2")
        git(self.repo, "push", "origin", feature)

        git(self.repo, "checkout", "master")
        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "2", integration],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stdout + "\n" + result.stderr)
        self.assertIn("已同步 (1)", result.stdout)
        self.assertIn("执行结果: 成功", result.stdout)
        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"))

        ancestor = subprocess.run(
            ["git", "merge-base", "--is-ancestor", feature, integration],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )
        self.assertEqual(ancestor.returncode, 0)

    def test_operate_updates_integration_branch_and_pushes_when_requested(self) -> None:
        feature = "feature_push_20260319"
        integration = "dev_3.6.1_20260319"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "push.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "push.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"[DREO-MERGE] {integration} <- {feature}")
        git(self.repo, "push", "-u", "origin", integration)

        git(self.repo, "checkout", feature)
        (self.repo / "push.txt").write_text("v2\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "feature v2")
        git(self.repo, "push", "origin", feature)

        git(self.repo, "checkout", "master")
        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "2", integration, "--push"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stdout + "\n" + result.stderr)
        self.assertIn("已推送到远端", result.stdout)
        self.assertIn("执行结果: 成功", result.stdout)
        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"))

    def test_operate_create_feature_fails_fast_when_local_branch_exists(self) -> None:
        branch = f"feature_test1_{date.today().strftime('%Y%m%d')}"
        git(self.repo, "checkout", "-b", branch)
        git(self.repo, "checkout", "master")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "1", "feature", "test1", "master"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"分支 '{branch}' 已存在", result.stdout + result.stderr)
        self.assertIn("执行结果: 失败", result.stdout + result.stderr)
        self.assertTrue((result.stdout + result.stderr).strip().endswith("DREO_RESULT=FAILED"))

    def test_operate_fails_fast_when_merge_conflict_occurs(self) -> None:
        feature = "feature_conflict_20260319"
        integration = "dev_3.6.0_20260319"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "conflict.txt").write_text("base\n", encoding="utf-8")
        git(self.repo, "add", "conflict.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"[DREO-MERGE] {integration} <- {feature}")
        (self.repo / "conflict.txt").write_text("integration edit\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "integration edit")
        git(self.repo, "push", "-u", "origin", integration)

        git(self.repo, "checkout", feature)
        (self.repo / "conflict.txt").write_text("feature v2\n", encoding="utf-8")
        git(self.repo, "commit", "-am", "feature v2")
        git(self.repo, "push", "origin", feature)
        git(self.repo, "checkout", "master")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "2", integration],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertNotEqual(result.returncode, 0, msg=result.stdout + "\n" + result.stderr)
        self.assertIn("参数模式已自动终止并执行 git merge --abort", result.stdout)
        self.assertIn("执行结果: 失败", result.stdout)
        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"))

        merge_head = subprocess.run(
            ["git", "rev-parse", "-q", "--verify", "MERGE_HEAD"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )
        self.assertNotEqual(merge_head.returncode, 0)

    def make_conflicting_features(
        self, path: str, content_a: bytes, content_b: bytes, base: bytes = b"\x00base\n"
    ) -> tuple[str, str]:
        (self.repo / path).write_bytes(base)
        git(self.repo, "add", path)
        git(self.repo, "commit", "-m", f"add {path}")
        git(self.repo, "push", "origin", "master")
        branches = []
        for name, content in (("a", content_a), ("b", content_b)):
            branch = f"feature_{name}_20260319"
            git(self.repo, "checkout", "-b", branch, "master")
            (self.repo / path).write_bytes(content)
            git(self.repo, "commit", "-am", f"edit {name}")
            git(self.repo, "push", "-u", "origin", branch)
            branches.append(branch)
        git(self.repo, "checkout", "master")
        return branches[0], branches[1]

    def test_operate_binary_conflict_is_not_auto_resolved(self) -> None:
        git(self.repo, "config", "rerere.enabled", "true")
        feature_a, feature_b = self.make_conflicting_features("image.bin", b"\x00A\n", b"\x00B\n")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", "dev", "demo", feature_a, feature_b],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )
        output = result.stdout + "\n" + result.stderr

        self.assertNotEqual(result.returncode, 0, msg=output)
        self.assertNotIn("rerere 自动重用了历史解决方案", output)
        self.assertIn(f"合并 [{feature_b}] 发生冲突", output)
        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"))
        integration = f"dev_9.9.9_demo_{date.today().strftime('%Y%m%d')}"
        merged_log = git(self.repo, "log", "--format=%s", integration)
        self.assertNotIn(f"origin/{feature_b}", merged_log)

    def remote_has_branch(self, branch: str) -> bool:
        return bool(git(self.repo, "ls-remote", "--heads", "origin", branch))

    def test_operate_create_integration_does_not_push_when_a_branch_fails(self) -> None:
        feature_a, feature_b = self.make_conflicting_features("conflict.txt", b"A\n", b"B\n", base=b"base\n")
        integration = f"dev_9.9.9_demo_{date.today().strftime('%Y%m%d')}"

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", "dev", "demo", feature_a, feature_b, "--push"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertIn("已跳过推送", result.stdout)
        self.assertFalse(self.remote_has_branch(integration))

    def test_operate_add_branches_does_not_push_when_a_branch_fails(self) -> None:
        feature_a, feature_b = self.make_conflicting_features("conflict.txt", b"A\n", b"B\n", base=b"base\n")
        integration = f"dev_9.9.9_demo_{date.today().strftime('%Y%m%d')}"
        created = subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", "dev", "demo", feature_a, "--push"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )
        self.assertTrue(created.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=created.stdout)
        remote_before = git(self.repo, "rev-parse", f"origin/{integration}")
        feature_c = "feature_c_20260319"
        git(self.repo, "checkout", "-b", feature_c, "master")
        (self.repo / "clean.txt").write_text("c\n", encoding="utf-8")
        git(self.repo, "add", "clean.txt")
        git(self.repo, "commit", "-m", "clean c")
        git(self.repo, "push", "-u", "origin", feature_c)
        git(self.repo, "checkout", "master")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "3", integration, feature_b, feature_c, "--push"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertIn(f"合并成功: {feature_c}", result.stdout)
        git(self.repo, "fetch", "origin")
        self.assertEqual(git(self.repo, "rev-parse", f"origin/{integration}"), remote_before)

    def make_unmerged_local_branch(self) -> str:
        branch = "feature_unpushed_20260319"
        git(self.repo, "checkout", "-b", branch)
        (self.repo / "work.txt").write_text("unpushed\n", encoding="utf-8")
        git(self.repo, "add", "work.txt")
        git(self.repo, "commit", "-m", "unpushed work")
        git(self.repo, "checkout", "master")
        return branch

    def test_operate_delete_keeps_unmerged_branch_without_force(self) -> None:
        branch = self.make_unmerged_local_branch()

        result = subprocess.run(
            [sys.executable, str(OPERATE), "7", "1", branch],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", branch).strip(" *"), branch)

    def test_operate_delete_force_removes_unmerged_branch(self) -> None:
        branch = self.make_unmerged_local_branch()

        result = subprocess.run(
            [sys.executable, str(OPERATE), "7", "1", branch, "--force"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", branch), "")

    def test_operate_create_integration_on_existing_remote_keeps_previous_records(self) -> None:
        features = []
        for name in ("a", "b"):
            created = subprocess.run(
                [sys.executable, str(OPERATE), "1", "feature", name, "master", "--desc", f"desc_{name}", "--push"],
                cwd=self.repo,
                text=True,
                capture_output=True,
            )
            self.assertTrue(created.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=created.stdout)
            features.append(f"feature_{name}_{date.today().strftime('%Y%m%d')}")
            git(self.repo, "checkout", "master")
        integration = f"dev_9.9.9_demo_{date.today().strftime('%Y%m%d')}"
        first = subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", "dev", "demo", features[0], "--push"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )
        self.assertTrue(first.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=first.stdout)
        git(self.repo, "checkout", "master")
        git(self.repo, "branch", "-D", integration)

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", "dev", "demo", features[1]],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        subjects = git(self.repo, "log", "--format=%s", integration).splitlines()
        self.assertEqual(subjects[0], "[DREO-DESC]desc_a,desc_b")
        self.assertEqual(subjects[1], f"[DREO-MERGE] {integration} <- {features[0]},{features[1]}")

    def test_operate_push_uses_default_remote_name(self) -> None:
        git(self.repo, "remote", "rename", "origin", "upstream")
        result = subprocess.run(
            [sys.executable, str(OPERATE), "1", "feature", "remote", "master", "--desc", "d", "--push"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        branch = f"feature_remote_{date.today().strftime('%Y%m%d')}"
        self.assertTrue(git(self.repo, "ls-remote", "--heads", "upstream", branch))

    def make_pushed_feature(self, name: str, merge_into_master: bool) -> str:
        branch = f"feature_{name}_20260319"
        git(self.repo, "checkout", "-b", branch, "master")
        (self.repo / f"{name}.txt").write_text(f"{name}\n", encoding="utf-8")
        git(self.repo, "add", f"{name}.txt")
        git(self.repo, "commit", "-m", f"{name} work")
        git(self.repo, "push", "-u", "origin", branch)
        git(self.repo, "checkout", "master")
        if merge_into_master:
            git(self.repo, "merge", "--no-ff", "--no-edit", branch)
            git(self.repo, "push", "origin", "master")
        return branch

    def run_delete(self, *extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(OPERATE), "7", "2", *extra],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

    def test_operate_delete_keeps_pushed_branch_not_merged_into_master(self) -> None:
        branch = self.make_pushed_feature("pushed", merge_into_master=False)

        result = self.run_delete(branch)

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", branch).strip(" *"), branch)
        self.assertTrue(self.remote_has_branch(branch))

    def test_operate_delete_keeps_remote_only_branch_not_merged_into_master(self) -> None:
        branch = self.make_pushed_feature("remote_only", merge_into_master=False)
        git(self.repo, "branch", "-D", branch)

        result = self.run_delete(branch)

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertTrue(self.remote_has_branch(branch))

    def test_operate_delete_removes_branch_merged_into_master_without_force(self) -> None:
        branch = self.make_pushed_feature("merged", merge_into_master=True)

        result = self.run_delete(branch)

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", branch), "")
        self.assertFalse(self.remote_has_branch(branch))

    def test_operate_delete_fails_when_remote_rejects_deletion(self) -> None:
        branch = self.make_pushed_feature("deny", merge_into_master=True)
        git(self.remote, "config", "receive.denyDeletes", "true")

        result = self.run_delete(branch)

        self.assertNotEqual(result.returncode, 0, msg=result.stdout)
        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertIn("远端删除失败", result.stdout)
        self.assertTrue(self.remote_has_branch(branch))
        self.assertEqual(git(self.repo, "branch", "--list", branch).strip(" *"), branch)

    def push_from_other_clone(self, branch: str) -> None:
        """模拟其他人往远端分支推送新提交，本仓库的远端引用随之过期。"""
        other = self.root / "other"
        git(self.root, "clone", str(self.remote), str(other))
        git(other, "config", "user.name", "Other")
        git(other, "config", "user.email", "other@example.com")
        git(other, "checkout", branch)
        (other / "other.txt").write_text("other\n", encoding="utf-8")
        git(other, "add", "other.txt")
        git(other, "commit", "-m", "other work")
        git(other, "push", "origin", branch)

    def test_operate_delete_refreshes_remote_before_merge_check(self) -> None:
        branch = self.make_pushed_feature("stale", merge_into_master=True)
        self.push_from_other_clone(branch)

        result = self.run_delete(branch)

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        # 刷新后合入检查就能发现远端新提交，不会走到删除；本地分支也必须还在
        self.assertIn("有未合入", result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", branch).strip(" *"), branch)
        self.assertTrue(self.remote_has_branch(branch))

    def test_operate_delete_fails_when_remote_refresh_fails(self) -> None:
        branch = self.make_pushed_feature("offline", merge_into_master=True)
        git(self.repo, "remote", "set-url", "origin", str(self.root / "missing.git"))

        result = self.run_delete(branch)

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertIn("拉取远端分支引用失败", result.stdout)
        self.assertNotIn("远端删除失败", result.stdout)
        self.assertNotIn("本地已删除", result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", branch).strip(" *"), branch)

    def test_operate_delete_treats_remote_deleted_by_others_as_deleted(self) -> None:
        branch = self.make_pushed_feature("gone", merge_into_master=True)
        other = self.root / "other"
        git(self.root, "clone", str(self.remote), str(other))
        git(other, "push", "origin", "--delete", branch)

        result = self.run_delete(branch)

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", branch), "")

    def test_delete_named_branches_keeps_remote_with_new_commits_via_lease(self) -> None:
        branch = self.make_pushed_feature("lease", merge_into_master=True)
        self.push_from_other_clone(branch)
        script = (
            "import sys; sys.path.insert(0, sys.argv[1]);"
            "from dreo_bm.flows import branch_ops;"
            "r = branch_ops.delete_named_branches([sys.argv[2]], include_remote=True);"
            "print('FAILED=' + ','.join(r['failed']))"
        )

        # 直接调用、不刷新远端引用：合入检查按过期的 origin/<分支> 判定为已合入，由 lease 拦住远端删除
        result = subprocess.run(
            [sys.executable, "-c", script, str(CODE_ROOT), branch],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertIn(f"FAILED={branch}", result.stdout, msg=result.stdout + result.stderr)
        self.assertTrue(self.remote_has_branch(branch))
        # 先删远端：远端被拒时本地分支保留
        self.assertEqual(git(self.repo, "branch", "--list", branch).strip(" *"), branch)

    def run_create_integration(self, *params: str) -> subprocess.CompletedProcess:
        feature = "feature_naming_20260319"
        if not git(self.repo, "branch", "--list", feature):
            self.make_pushed_feature("naming", merge_into_master=False)
        return subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", *params, feature],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

    def test_operate_create_dev_uses_highest_version_tag(self) -> None:
        # 按数字比较取最大（9.10.0 > 9.9.9），忽略非「数字.数字.数字」格式的 Tag
        # 带前导零的 Tag（099.0.0）也不算版本号
        for tag in ("9.10.0", "v99.0.0", "99.0.0-rc1", "099.0.0"):
            git(self.repo, "tag", tag)
            git(self.repo, "push", "origin", tag)

        result = self.run_create_integration("dev", "login")

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        self.assertEqual(
            git(self.repo, "branch", "--list", "dev_*", "--format=%(refname:short)"),
            f"dev_9.10.0_login_{date.today().strftime('%Y%m%d')}",
        )

    def test_operate_create_dev_fails_without_version_tag(self) -> None:
        git(self.repo, "push", "origin", "--delete", "9.9.9")
        git(self.repo, "tag", "v1.0.0")
        git(self.repo, "push", "origin", "v1.0.0")

        result = self.run_create_integration("dev", "login")

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        # 本地仍有 9.9.9，但远端已删除，不能使用
        self.assertIn("远端未找到「数字.数字.数字」格式的版本 Tag", result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", "dev_*"), "")

    def test_operate_create_dev_rejects_invalid_description(self) -> None:
        # 以连字符开头的描述在参数模式会被 argparse 当作选项拒绝，交互模式用例覆盖
        for desc in ("9.9.9", "login_v2", "login-", "登录", "login\n"):
            with self.subTest(desc=desc):
                result = self.run_create_integration("dev", desc)

                self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
                self.assertIn("描述只能包含字母、数字和连字符", result.stdout)
                self.assertEqual(git(self.repo, "branch", "--list", "dev_*"), "")
                git(self.repo, "checkout", "master")

    def test_operate_create_release_accepts_only_version_number(self) -> None:
        for version in ("3.0.0_login", "v3.0.0", "3.0", "3.0.0.1", "login", "3.0.0\n", "03.0.0", "٣.٠.٠"):
            with self.subTest(version=version):
                result = self.run_create_integration("release", version)

                self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
                self.assertIn("版本号格式必须是 数字.数字.数字", result.stdout)
                self.assertEqual(git(self.repo, "branch", "--list", "release_*"), "")
                git(self.repo, "checkout", "master")

        result = self.run_create_integration("release", "3.0.0")

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        self.assertEqual(
            git(self.repo, "branch", "--list", "release_*", "--format=%(refname:short)"),
            f"release_3.0.0_{date.today().strftime('%Y%m%d')}",
        )

    def test_operate_create_dev_ignores_local_only_version_tag(self) -> None:
        # 本地打了更大的版本 Tag 但未推送（如 5 不带 --push），不能被当作最新版本
        git(self.repo, "tag", "10.0.0")

        result = self.run_create_integration("dev", "login")

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        self.assertEqual(
            git(self.repo, "branch", "--list", "dev_*", "--format=%(refname:short)"),
            f"dev_9.9.9_login_{date.today().strftime('%Y%m%d')}",
        )

    def test_operate_create_integration_fails_when_remote_tags_unreadable(self) -> None:
        feature = self.make_pushed_feature("naming", merge_into_master=False)
        git(self.repo, "remote", "set-url", "origin", str(self.root / "missing.git"))

        for params in (("dev", "login"), ("release", "3.0.0")):
            with self.subTest(params=params):
                result = subprocess.run(
                    [sys.executable, str(OPERATE), "2", "1", *params, feature],
                    cwd=self.repo,
                    text=True,
                    capture_output=True,
                )

                self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
                self.assertIn("读取远端 Tag 失败", result.stdout)
                self.assertEqual(git(self.repo, "branch", "--list", "dev_*", "release_*"), "")

    def test_operate_create_integration_fails_without_remote(self) -> None:
        feature = self.make_pushed_feature("naming", merge_into_master=False)
        git(self.repo, "remote", "remove", "origin")

        for params in (("dev", "login"), ("release", "3.0.0")):
            with self.subTest(params=params):
                result = subprocess.run(
                    [sys.executable, str(OPERATE), "2", "1", *params, feature],
                    cwd=self.repo,
                    text=True,
                    capture_output=True,
                )

                self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
                self.assertIn("未配置远端仓库", result.stdout)
                self.assertEqual(git(self.repo, "branch", "--list", "dev_*", "release_*"), "")

    def test_operate_create_release_rejects_version_tagged_only_on_remote(self) -> None:
        # 别人已发布 3.0.0 并推送 Tag，本地尚未拉取，也必须拒绝
        other = self.root / "other"
        git(self.root, "clone", str(self.remote), str(other))
        git(other, "tag", "3.0.0")
        git(other, "push", "origin", "3.0.0")
        self.assertFalse(git(self.repo, "tag", "--list", "3.0.0"))

        result = self.run_create_integration("release", "3.0.0")

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertIn("版本 Tag [3.0.0] 已存在（远端）", result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", "release_*"), "")

    def test_operate_create_release_rejects_released_version(self) -> None:
        result = self.run_create_integration("release", "9.9.9")

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertIn("版本 Tag [9.9.9] 已存在（远端）", result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", "release_*"), "")

        # 只在本地打了 Tag（未推送）也拒绝，否则合入 master 打 Tag 时会失败
        git(self.repo, "tag", "10.0.0")
        result = self.run_create_integration("release", "10.0.0")

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertIn("版本 Tag [10.0.0] 已存在（本地）", result.stdout)
        self.assertEqual(git(self.repo, "branch", "--list", "release_*"), "")

    def test_operate_reuses_rerere_resolution_when_enabled_implicitly(self) -> None:
        (self.repo / ".git" / "rr-cache").mkdir()
        feature_a, feature_b = self.make_conflicting_features("conflict.txt", b"A\n", b"B\n", base=b"base\n")
        git(self.repo, "checkout", "-b", "rerere_seed", feature_a)
        git(self.repo, "merge", feature_b, check=False)
        (self.repo / "conflict.txt").write_text("resolved\n", encoding="utf-8")
        git(self.repo, "add", "conflict.txt")
        git(self.repo, "commit", "--no-edit")
        git(self.repo, "checkout", "master")
        git(self.repo, "branch", "-D", "rerere_seed")
        self.assertEqual(git(self.repo, "config", "--get", "rerere.enabled", check=False), "")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", "dev", "demo", feature_a, feature_b],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"), msg=result.stdout)
        self.assertIn("rerere 自动重用了历史解决方案", result.stdout)
        self.assertEqual((self.repo / "conflict.txt").read_text(encoding="utf-8"), "resolved\n")

    def test_operate_does_not_reuse_rerere_when_explicitly_disabled(self) -> None:
        (self.repo / ".git" / "rr-cache").mkdir()
        git(self.repo, "config", "rerere.enabled", "false")
        feature_a, feature_b = self.make_conflicting_features("conflict.txt", b"A\n", b"B\n", base=b"base\n")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", "dev", "demo", feature_a, feature_b],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=FAILED"), msg=result.stdout)
        self.assertNotIn("rerere 自动重用了历史解决方案", result.stdout)

    def test_operate_update_succeeds_when_tracked_branches_were_deleted(self) -> None:
        feature = "feature_deleted_20260319"
        integration = "dev_3.6.0_20260319"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "deleted.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "deleted.txt")
        git(self.repo, "commit", "-m", "feature v1")
        git(self.repo, "push", "-u", "origin", feature)

        git(self.repo, "checkout", "master")
        git(self.repo, "checkout", "-b", integration)
        git(self.repo, "merge", "--no-ff", feature, "-m", f"Merge branch '{feature}' into {integration}")
        git(self.repo, "commit", "--allow-empty", "-m", f"[DREO-MERGE] {integration} <- {feature}")
        git(self.repo, "push", "-u", "origin", integration)

        git(self.repo, "checkout", "master")
        git(self.repo, "branch", "-D", feature)
        git(self.repo, "push", "origin", "--delete", feature)

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "2", integration],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stdout + "\n" + result.stderr)
        self.assertIn("所有已集成的开发分支都已删除或不可用", result.stdout)
        self.assertIn("执行结果: 成功", result.stdout)
        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"))

    def test_operate_merge_release_creates_and_pushes_version_tag(self) -> None:
        release = "release_3.6.0_20260319"

        git(self.repo, "checkout", "-b", release)
        (self.repo / "release.txt").write_text("release\n", encoding="utf-8")
        git(self.repo, "add", "release.txt")
        git(self.repo, "commit", "-m", "release ready")
        git(self.repo, "push", "-u", "origin", release)
        git(self.repo, "checkout", "master")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "5", release, "--push"],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stdout + "\n" + result.stderr)
        master_head = git(self.repo, "rev-parse", "master")
        self.assertEqual(git(self.repo, "rev-parse", "3.6.0^{}"), master_head)
        self.assertEqual(git(self.remote, "rev-parse", "master"), master_head)
        self.assertEqual(git(self.remote, "rev-parse", "refs/tags/3.6.0^{}"), master_head)
        self.assertIn("[master] 与 Tag [3.6.0] 已原子推送到远端 origin", result.stdout)
        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"))

    def test_operate_merge_release_without_push_keeps_master_and_tag_local(self) -> None:
        release = "release_3.6.1_20260319"
        remote_master_before = git(self.remote, "rev-parse", "master")

        git(self.repo, "checkout", "-b", release)
        (self.repo / "local-release.txt").write_text("release\n", encoding="utf-8")
        git(self.repo, "add", "local-release.txt")
        git(self.repo, "commit", "-m", "local release ready")
        git(self.repo, "push", "-u", "origin", release)
        git(self.repo, "checkout", "master")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "5", release],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stdout + "\n" + result.stderr)
        self.assertEqual(
            git(self.repo, "rev-parse", "3.6.1^{}"),
            git(self.repo, "rev-parse", "master"),
        )
        self.assertEqual(git(self.remote, "rev-parse", "master"), remote_master_before)
        self.assertEqual(
            git(self.remote, "show-ref", "--verify", "refs/tags/3.6.1", check=False),
            "",
        )
        self.assertIn("Tag [3.6.1] 仅保留在本地", result.stdout)
        self.assertTrue(result.stdout.strip().endswith("DREO_RESULT=SUCCESS"))

    def test_operate_create_custom_integration_branch(self) -> None:
        feature = f"feature_customop_{date.today().strftime('%Y%m%d')}"
        custom_branch = "staging/qa-build"

        git(self.repo, "checkout", "-b", feature)
        (self.repo / "custom.txt").write_text("v1\n", encoding="utf-8")
        git(self.repo, "add", "custom.txt")
        git(self.repo, "commit", "-m", "feature custom")
        git(self.repo, "commit", "--allow-empty", "-m", "[DREO-DESC]自定义集成测试")
        git(self.repo, "push", "-u", "origin", feature)
        git(self.repo, "checkout", "master")

        result = subprocess.run(
            [sys.executable, str(OPERATE), "2", "1", "custom", custom_branch, feature],
            cwd=self.repo,
            text=True,
            capture_output=True,
        )

        self.assertEqual(result.returncode, 0, msg=result.stdout + "\n" + result.stderr)
        self.assertIn(f"已创建集成分支: {custom_branch}", result.stdout)
        self.assertIn("执行结果: 成功", result.stdout)
        branches = set(git(self.repo, "branch", "--format=%(refname:short)").splitlines())
        self.assertIn(custom_branch, branches)


if __name__ == "__main__":
    unittest.main()
