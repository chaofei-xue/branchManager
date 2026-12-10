#!/usr/bin/env python3
"""
可重复执行的 dreo_branch_manager.py 端到端验证脚本。
"""

from __future__ import annotations

import builtins
import contextlib
import io
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = ROOT / "branch" if (ROOT / "branch").exists() else ROOT
TEST_REPO = ROOT / ".tmp_branch_manager_validation"
TEST_DATE = "20260310"

FEATURE_1 = f"feature_test1_{TEST_DATE}"
FEATURE_2 = f"feature_test2_{TEST_DATE}"
DEV_350 = f"dev_3.5.0_first_{TEST_DATE}"
DEV_351 = f"dev_3.5.1_replay_{TEST_DATE}"
BASELINE_FILE = "BASELINE.md"
BASELINE_TEXT = "来自 master 的新增基线内容\n"
MASTER_README_CONFLICT_TEXT = "master 分支修改 README\n"
RESOLVED_MASTER_README_TEXT = "master 分支修改 README\nfeature test1 修改\nfeature test2 冲突修改\n"
FIRST_SYNC_SUCCESS_BRANCH = None
FIRST_SYNC_FAILED_BRANCH = None

sys.path.insert(0, str(CODE_ROOT))

import dreo_branch_manager as bm


def git(*args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=TEST_REPO,
        text=True,
        capture_output=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} 执行失败\n标准输出:\n{result.stdout}\n标准错误:\n{result.stderr}"
        )
    return result.stdout.strip()


def write_readme(text: str) -> None:
    (TEST_REPO / "README.md").write_text(text, encoding="utf-8")


@contextlib.contextmanager
def pushd(path: Path):
    previous = Path.cwd()
    try:
        path.mkdir(parents=True, exist_ok=True)
        os_chdir(path)
        yield
    finally:
        os_chdir(previous)


def os_chdir(path: Path) -> None:
    import os

    os.chdir(path)


@contextlib.contextmanager
def scripted_input(steps):
    original_input = builtins.input
    iterator = iter(steps)

    def fake_input(prompt: str = "") -> str:
        print(prompt, end="")
        while True:
            try:
                item = next(iterator)
            except StopIteration as exc:
                raise AssertionError(f"出现了未预期的输入提示: {prompt}") from exc
            if callable(item):
                item(prompt)
                continue
            return str(item)

    builtins.input = fake_input
    try:
        yield
    finally:
        builtins.input = original_input


def run_flow(fn, steps) -> tuple[object, str]:
    buffer = io.StringIO()
    with pushd(TEST_REPO), scripted_input(steps), contextlib.redirect_stdout(buffer):
        result = fn()
    return result, buffer.getvalue()


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def log(message: str, verbose: bool) -> None:
    if verbose:
        print(message)


def tracking_subjects(branch_name: str) -> list[str]:
    log = git(
        "log",
        "--all",
        "-F",
        f"--grep={bm.MERGE_TAG} {branch_name} <-",
        "--pretty=format:%s",
    )
    return [line for line in log.splitlines() if line.strip()]


def latest_tracking_subject(branch_name: str) -> str:
    subjects = tracking_subjects(branch_name)
    assert_true(bool(subjects), f"未找到 {branch_name} 的追踪提交")
    return subjects[0]


def tracking_branches(branch_name: str) -> list[str]:
    subject = latest_tracking_subject(branch_name)
    _, branch_list = subject.split("<-", 1)
    return [item.strip() for item in branch_list.split(",") if item.strip()]


def local_branches() -> set[str]:
    return set(git("branch", "--format=%(refname:short)").splitlines())


def integration_choice(branch_name: str) -> str:
    with pushd(TEST_REPO):
        branches = bm.get_integration_branches()
    assert_true(branch_name in branches, f"未找到集成分支: {branch_name}")
    return str(branches.index(branch_name) + 1)


def setup_repo() -> None:
    shutil.rmtree(TEST_REPO, ignore_errors=True)
    TEST_REPO.mkdir(parents=True, exist_ok=True)

    git("init", "-b", "master")
    git("config", "user.name", "Codex Test")
    git("config", "user.email", "codex-test@example.com")
    git("config", "rerere.enabled", "true")

    write_readme("初始内容\n")
    git("add", "README.md")
    git("commit", "-m", "初始化仓库")


def create_feature_branches() -> None:
    _, output = run_flow(bm.create_feature_branch, ["1", "test1", "feature_test1 描述"])
    assert_true(FEATURE_1 in output, "未成功创建 feature_test1 分支")
    assert_true("已记录版本描述: feature_test1 描述" in output, "feature_test1 未写入版本描述")

    git("checkout", "master")
    _, output = run_flow(bm.create_feature_branch, ["1", "test2", "feature_test2 描述"])
    assert_true(FEATURE_2 in output, "未成功创建 feature_test2 分支")
    assert_true("已记录版本描述: feature_test2 描述" in output, "feature_test2 未写入版本描述")

    branches = local_branches()
    assert_true(FEATURE_1 in branches, f"缺少分支 {FEATURE_1}")
    assert_true(FEATURE_2 in branches, f"缺少分支 {FEATURE_2}")


def create_initial_integration() -> None:
    # dev 分支版本号取最新的版本 Tag（本脚本中读取本地 Tag，见 run_validation）
    git("tag", "3.5.0", "master")
    _, output = run_flow(bm.create_integration_branch, ["1", "first", "all", "y"])
    assert_true(DEV_350 in output, "未成功创建初始集成分支")
    assert_true(DEV_350 in local_branches(), f"缺少分支 {DEV_350}")
    assert_true(
        f"已写入集成分支描述提交: {DEV_350}" in output,
        "集成分支应聚合开发分支的 [DREO-DESC] 写入描述提交",
    )
    latest_subject = git("log", "-1", "--pretty=format:%s", DEV_350)
    assert_true(
        latest_subject == f"{bm.DESC_TAG}feature_test1 描述,feature_test2 描述"
        or latest_subject == f"{bm.DESC_TAG}feature_test2 描述,feature_test1 描述",
        f"集成分支描述提交格式不正确: {latest_subject}",
    )


def advance_master_after_integration() -> None:
    git("checkout", "master")
    (TEST_REPO / BASELINE_FILE).write_text(BASELINE_TEXT, encoding="utf-8")
    git("add", BASELINE_FILE)
    git("commit", "-m", "master 新增基线文件")


def create_conflicting_commits() -> None:
    git("checkout", FEATURE_1)
    write_readme("feature test1 修改\n")
    git("commit", "-am", "feature_test1 修改 README")

    git("checkout", FEATURE_2)
    write_readme("feature test2 冲突修改\n")
    git("commit", "-am", "feature_test2 以不同方式修改 README")


def update_and_abort_conflict() -> None:
    global FIRST_SYNC_SUCCESS_BRANCH, FIRST_SYNC_FAILED_BRANCH
    previous_subjects = tracking_subjects(DEV_350)
    _, output = run_flow(bm.update_integration_branch, [integration_choice(DEV_350), "y", "2"])
    success_branch = next((branch for branch in (FEATURE_1, FEATURE_2) if f"已同步 (1): {branch}" in output), None)
    failed_branch = next((branch for branch in (FEATURE_1, FEATURE_2) if f"失败   (1): {branch}" in output), None)
    assert_true(success_branch is not None, "未正确报告本次成功同步的开发分支")
    assert_true(failed_branch is not None, "未正确报告本次放弃合并的开发分支")
    assert_true("已跳过主干同步: master" in output, "开发分支同步失败时不应继续同步 master")
    FIRST_SYNC_SUCCESS_BRANCH = success_branch
    FIRST_SYNC_FAILED_BRANCH = failed_branch
    assert_true(
        tracking_subjects(DEV_350) == previous_subjects,
        "更新已有集成分支时不应新增追踪提交",
    )
    git("checkout", DEV_350)
    assert_true(not (TEST_REPO / BASELINE_FILE).exists(), "开发分支未完整同步时不应提前同步 master")


def resolve_current_conflict(_prompt: str) -> None:
    write_readme("feature test1 修改\nfeature test2 冲突修改\n")
    git("add", "README.md")


def update_and_resolve_conflict() -> None:
    previous_subjects = tracking_subjects(DEV_350)
    _, output = run_flow(bm.update_integration_branch, [integration_choice(DEV_350), "y", resolve_current_conflict, "1"])
    assert_true("冲突已解决，合并完成" in output, "手动解决冲突路径未完成")
    assert_true(FIRST_SYNC_SUCCESS_BRANCH is not None and FIRST_SYNC_FAILED_BRANCH is not None, "首次同步结果未记录")
    assert_true(f"无变更 (1): {FIRST_SYNC_SUCCESS_BRANCH}" in output, "首次已同步分支本应在第二次更新时被跳过")
    assert_true("已同步最新主干代码: master" in output, "开发分支全部处理完成后应同步 master")
    assert_true(
        tracking_subjects(DEV_350) == previous_subjects,
        "手动解决更新冲突后不应新增追踪提交",
    )
    git("checkout", DEV_350)
    assert_true(
        (TEST_REPO / "README.md").read_text(encoding="utf-8")
        == "feature test1 修改\nfeature test2 冲突修改\n",
        "解决冲突后的 README 内容不正确",
    )
    assert_true((TEST_REPO / BASELINE_FILE).exists(), "集成分支未同步 master 的新增文件")
    assert_true(
        (TEST_REPO / BASELINE_FILE).read_text(encoding="utf-8") == BASELINE_TEXT,
        "集成分支中的 master 基线文件内容不正确",
    )


def rerere_replay() -> None:
    git("tag", "3.5.1", "master")
    _, output = run_flow(bm.create_integration_branch, ["1", "replay", "all", "y"])
    assert_true(
        "rerere 自动重用了历史解决方案" in output,
        "未输出 rerere 自动复用提示",
    )
    git("checkout", DEV_351)
    assert_true(
        (TEST_REPO / "README.md").read_text(encoding="utf-8")
        == "feature test1 修改\nfeature test2 冲突修改\n",
        "rerere 重放后未恢复预期的 README 内容",
    )
    assert_true(
        set(tracking_branches(DEV_351)) == {FEATURE_1, FEATURE_2},
        "rerere 重放后，追踪提交应记录两个分支",
    )


def advance_master_with_readme_conflict() -> None:
    git("checkout", "master")
    write_readme(MASTER_README_CONFLICT_TEXT)
    git("commit", "-am", "master 修改 README 制造主干同步冲突")


def update_and_abort_master_conflict() -> None:
    previous_subjects = tracking_subjects(DEV_350)
    _, output = run_flow(bm.update_integration_branch, [integration_choice(DEV_350), "y", "2"])
    assert_true(f"主干同步失败: master -> {DEV_350}" in output, "主干冲突后未正确报告同步失败")
    assert_true("已放弃同步主干代码: master" in output, "主干冲突放弃路径未生效")
    assert_true(tracking_subjects(DEV_350) == previous_subjects, "仅主干同步失败时不应新增开发分支追踪提交")
    assert_true(git("diff", "--name-only", "--diff-filter=U") == "", "放弃主干同步冲突后仍存在未解决冲突文件")
    git("checkout", DEV_350)
    assert_true(
        (TEST_REPO / "README.md").read_text(encoding="utf-8")
        == "feature test1 修改\nfeature test2 冲突修改\n",
        "放弃主干同步冲突后，集成分支 README 不应被改写",
    )


def resolve_master_conflict(_prompt: str) -> None:
    write_readme(RESOLVED_MASTER_README_TEXT)
    git("add", "README.md")


def update_and_resolve_master_conflict() -> None:
    previous_subjects = tracking_subjects(DEV_350)
    _, output = run_flow(bm.update_integration_branch, [integration_choice(DEV_350), "y", resolve_master_conflict, "1"])
    assert_true("冲突已解决，同步主干代码完成: master" in output, "主干冲突手动解决路径未完成")
    assert_true("无变更 (2):" in output, "主干冲突解决后应汇总 2 个无变更开发分支")
    assert_true(FEATURE_1 in output and FEATURE_2 in output, "主干冲突解决后两个开发分支都应被标记为无变更")
    assert_true(tracking_subjects(DEV_350) == previous_subjects, "仅同步主干代码时不应新增开发分支追踪提交")
    git("checkout", DEV_350)
    readme_text = (TEST_REPO / "README.md").read_text(encoding="utf-8")
    assert_true(
        all(part in readme_text for part in [
            "master 分支修改 README",
            "feature test1 修改",
            "feature test2 冲突修改",
        ]) and '<<<<<<<' not in readme_text and '>>>>>>>' not in readme_text,
        "主干冲突解决后的 README 内容不正确或仍包含冲突标记",
    )


def run_validation(verbose: bool = True) -> Path:
    global FIRST_SYNC_SUCCESS_BRANCH, FIRST_SYNC_FAILED_BRANCH
    original_today_str = bm.today_str
    bm.owner_module("today_str").today_str = lambda: TEST_DATE
    # 验证仓库是纯本地仓库（无远端），创建 dev 时的「远端版本 Tag」改为读取本地 Tag；
    # 远端 Tag 规则由单元测试覆盖
    original_remote_tags = bm.get_remote_version_tags
    bm.owner_module("get_remote_version_tags").get_remote_version_tags = (
        lambda: git("tag", "--list").split()
    )
    FIRST_SYNC_SUCCESS_BRANCH = None
    FIRST_SYNC_FAILED_BRANCH = None
    try:
        log(f"[1/8] 准备临时测试仓库: {TEST_REPO}", verbose)
        setup_repo()

        log("[2/8] 创建开发分支", verbose)
        create_feature_branches()

        log("[3/8] 创建初始集成分支", verbose)
        create_initial_integration()

        log("[4/8] 推进 master 后制造冲突提交，并验证放弃合并路径", verbose)
        advance_master_after_integration()
        create_conflicting_commits()
        update_and_abort_conflict()

        log("[5/8] 手动解决冲突并验证更新路径", verbose)
        update_and_resolve_conflict()

        log("[6/8] 重放同一冲突并验证 rerere 自动解决", verbose)
        rerere_replay()

        log("[7/8] 让 master 修改 README，并验证主干同步冲突的放弃路径", verbose)
        advance_master_with_readme_conflict()
        update_and_abort_master_conflict()

        log("[8/8] 手动解决主干同步冲突，并验证不会误写开发分支追踪提交", verbose)
        update_and_resolve_master_conflict()

        log("\n验证通过。", verbose)
        log(f"临时测试仓库保留在: {TEST_REPO}", verbose)
        return TEST_REPO
    finally:
        bm.owner_module("today_str").today_str = original_today_str
        bm.owner_module("get_remote_version_tags").get_remote_version_tags = original_remote_tags


def main() -> int:
    run_validation(verbose=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
