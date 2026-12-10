"""合并与冲突处理，以及集成分支合并的公共步骤。"""

from pathlib import Path

from dreo_bm import git_ops, markers, ui


def handle_conflict(merging_branch, action_label="合并"):
    """引导用户解决合并冲突，返回是否最终成功"""
    ui.header("合并冲突处理", icon=ui.UI['conflict'])
    ui.note(f"{action_label} [{merging_branch}] 时发生冲突。", 'error')
    print(f"\n  {ui.icon_slot('🛠️', '36')} 请在另一个终端中执行以下步骤：")
    print("    1. 编辑冲突文件，删除所有 <<<<<<<, =======, >>>>>>> 标记")
    print("    2. git add <已解决的文件>")
    print("    3. 回到此工具，选择「继续合并」")

    while True:
        ui.sep()
        print(f"  {ui.accent(ui.UI['conflict'] + ' 冲突处理')}")
        print(f"  {ui.accent(' 1.')} 我已解决所有冲突，继续完成合并")
        print(f"  {ui.accent(' 2.')} 放弃此次合并（git merge --abort）")
        choice = ui.read_input("请选择 [1/2]", prefix='> ')

        if choice == '1':
            _, status, _ = git_ops.run_git('status', '--porcelain')
            unresolved = [l for l in status.splitlines()
                          if l[:2] in ('UU', 'AA', 'DD', 'AU', 'UA', 'DU', 'UD')]
            if unresolved:
                ui.note("仍有未解决的冲突文件：", 'error')
                ui.print_list([f.strip() for f in unresolved], icon='•')
                ui.note("请解决全部冲突并 git add 后再继续。", 'warn')
                continue

            ok, _, err = git_ops.run_git('commit', '--no-edit')
            if ok:
                ui.note(f"冲突已解决，{action_label}完成: {merging_branch}", 'success')
                return True
            else:
                ui.note(f"提交失败: {err}", 'error')
                ui.note("请确认所有冲突文件均已 git add。", 'warn')

        elif choice == '2':
            git_ops.run_git('merge', '--abort')
            ui.note(f"已放弃{action_label}: {merging_branch}", 'warn')
            return False
        else:
            ui.note("请输入 1 或 2。", 'warn')


def _has_merge_conflict(stdout, stderr):
    combined = stdout + stderr
    return 'CONFLICT' in combined or '冲突' in combined or git_ops.get_unmerged_files()


def _rerere_enabled():
    """与 git 判断规则一致：显式配置优先；未配置时只要存在 rr-cache 目录即视为开启。"""
    _, enabled, _ = git_ops.run_git('config', '--bool', 'rerere.enabled')
    if enabled in ('true', 'false'):
        return enabled == 'true'
    ok, rr_cache, _ = git_ops.run_git('rev-parse', '--git-path', 'rr-cache')
    return ok and Path(rr_cache).is_dir()


def _rerere_resolved_paths(unmerged):
    """返回确实已被 rerere 自动解决、可以直接 git add 的冲突文件。

    rerere 只处理双方都修改内容的文本冲突；二进制冲突、修改/删除冲突
    即使没有冲突标记也不能视为已解决，否则会静默丢弃其中一方的改动。
    """
    if not _rerere_enabled():
        return []
    _, remaining, _ = git_ops.run_git('rerere', 'remaining')
    remaining = {line.strip() for line in remaining.splitlines() if line.strip()}

    resolved = []
    for path in unmerged:
        if path in remaining:
            continue
        _, stages, _ = git_ops.run_git('ls-files', '-u', '--', path)
        stage_ids = {line.split()[2] for line in stages.splitlines() if len(line.split()) >= 3}
        if not {'2', '3'} <= stage_ids:
            continue
        _, numstat, _ = git_ops.run_git('diff', '--numstat', f':2:{path}', f':3:{path}')
        if not numstat or numstat.startswith('-'):
            continue
        if git_ops.has_conflict_markers(path):
            continue
        resolved.append(path)
    return resolved


def do_merge(source_branch, action_label="合并", display_branch=None):
    """将 source_branch 合并到当前分支，处理冲突。返回是否成功。"""
    current = git_ops.get_current_branch()
    label = display_branch or source_branch
    print(f"\n  {ui.icon_slot(ui.UI['merge'], '36')} {action_label} [{label}] → [{current}] ...")
    ok, out, err = git_ops.run_git('merge', '--no-ff', source_branch)
    if ok:
        ui.note(f"{action_label}成功: {label}", 'success')
        return True
    if _has_merge_conflict(out, err):
        git_ops.run_git('rerere')

        for path in _rerere_resolved_paths(git_ops.get_unmerged_files()):
            git_ops.run_git('add', path)

        still_conflict = git_ops.get_unmerged_files()
        if not still_conflict:
            commit_ok, _, commit_err = git_ops.run_git('commit', '--no-edit')
            if commit_ok:
                ui.note(f"rerere 自动重用了历史解决方案，{action_label}完成: {label}", 'success')
                ui.note("请检查自动解决的文件是否符合预期。", 'tip')
                return True
            ui.note(f"自动提交失败: {commit_err}", 'error')
        return handle_conflict(label, action_label=action_label)
    ui.note(f"{action_label}失败: {err or out}", 'error')
    return False


# ─── 集成分支公共：选分支并合并 ──────────────────────────────────

def _merge_into_integration(int_branch, candidates, action_name="合并",
                            already_merged=None):
    """将 candidates 中用户选中的分支合并到 int_branch，写追踪提交。

    already_merged: 已集成到该集成分支的开发分支列表（用于合并写入完整的
    DREO-MERGE / DREO-DESC，使追加操作与一次性创建的结果一致）。
    """
    sorted_c = git_ops.sort_branches_by_date(candidates, limit=len(candidates))
    total = len(candidates)
    print(f"\n  {ui.icon_slot(ui.UI['feature_branch'], '36')} 选择要{action_name}到 [{int_branch}] 的开发分支（共 {total} 个，已按时间倒序排序）：")
    display_options = [git_ops.branch_display_name(branch) for branch in sorted_c]
    indices = ui.select_many(display_options)
    if indices is None:
        return False
    selected = [sorted_c[i] for i in indices]

    print(f"\n  {ui.icon_slot(ui.UI['merge'], '36')} 将{action_name}以下分支 → [{int_branch}]：")
    ui.print_list([git_ops.branch_display_name(branch) for branch in selected])
    if not ui.confirm(f"确认执行{action_name}？"):
        ui.note("已取消。", 'warn')
        return False

    if not git_ops.sync_local_branch_with_remote(int_branch):
        return False

    if not git_ops.ensure_local_branch(int_branch, checkout=True):
        return False

    succeeded, failed = [], []
    for branch in selected:
        source_ref = git_ops.branch_source_ref(branch)
        if git_ops.has_remote_branch(branch) and not git_ops.has_local_branch(branch):
            if not git_ops.ensure_local_branch(branch):
                failed.append(branch)
                continue
        elif source_ref == branch and not git_ops.ensure_local_branch(branch):
            failed.append(branch)
            continue
        if do_merge(source_ref, display_branch=branch):
            succeeded.append(branch)
        else:
            failed.append(branch)

    all_merged = list(dict.fromkeys(list(already_merged or []) + succeeded))
    if succeeded:
        markers.write_tracking_commit(int_branch, all_merged)

    rows = []
    if succeeded:
        rows.append(('✅', f"成功 ({len(succeeded)}): " + ", ".join(succeeded)))
    if failed:
        rows.append(('❌', f"跳过 ({len(failed)}): " + ", ".join(failed)))
    rows.append((ui.UI['integration_branch'], f"当前所在集成分支: {git_ops.get_current_branch()}"))
    ui.summary_block(f"{action_name}结果汇总", rows)
    return {
        'selected': selected,
        'succeeded': succeeded,
        'failed': failed,
        'all_merged': all_merged,
    }


def checkout_and_update_base(base):
    print(f"\n  {ui.icon_slot(ui.UI['checkout'], '36')} 切换到 {base}，同步最新代码...")
    if not git_ops.ensure_local_branch(base, checkout=True):
        return False
    if not git_ops.has_remote_branch(base):
        return True
    remote = git_ops.get_default_remote()
    with ui.LoadingIndicator(f"正在同步 {base} 最新代码"):
        ok, out, err = git_ops.run_git('pull', '--ff-only', remote, base)
    if not ok:
        ui.note(f"同步 [{base}] 到远端最新失败: {err or out}", 'error')
        ui.note(f"请先处理本地 [{base}] 与 {remote}/{base} 的分叉后再重试。", 'tip')
        return False
    return True


def sync_base_into_integration(int_branch, base, sync_integration=True):
    if not checkout_and_update_base(base):
        return 'failed'

    if sync_integration and not git_ops.sync_local_branch_with_remote(int_branch):
        return 'failed'

    ok, _, err = git_ops.run_git('checkout', int_branch)
    if not git_ops.ensure_git_success(ok, err, f"切换到 [{int_branch}]"):
        return 'failed'

    _, ahead, _ = git_ops.run_git('rev-list', '--count', f'{int_branch}..{base}')
    new_commits = int(ahead) if ahead.isdigit() else 0
    if new_commits == 0:
        ui.note(f"[{int_branch}] 已包含最新 {base}，无需同步主干代码。", 'tip')
        return 'skipped'

    print(f"\n  {ui.icon_slot(ui.UI['sync'], '36')} 检测到 {base} 有 {new_commits} 个新提交，同步到 [{int_branch}] ...")
    if do_merge(base, action_label="同步主干代码"):
        return 'success'
    return 'failed'
