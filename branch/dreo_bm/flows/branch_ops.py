"""菜单：删除分支、拉取远端分支、合并 master 到当前分支。"""

from dreo_bm import git_ops, merge, ui


# ─── 功能 4：删除分支 ────────────────────────────────────────────

def _unmerged_refs(branch, base_ref, check_local, check_remote):
    """返回 branch 在本地 / 远端中尚未合入 base_ref 的引用；没有主干时全部视为未合入。"""
    refs = []
    if check_local:
        refs.append(branch)
    if check_remote:
        refs.append(f"{git_ops.get_default_remote()}/{branch}")
    if not base_ref:
        return refs
    return [
        ref for ref in refs
        if not git_ops.run_git('merge-base', '--is-ancestor', ref, base_ref)[0]
    ]


def _remote_branch_gone(remote, branch):
    """远端确认不存在该分支时返回 True；查询失败（如网络问题）不算不存在。"""
    ok, out, _ = git_ops.run_git('ls-remote', '--heads', remote, f"refs/heads/{branch}")
    return ok and not out


def delete_named_branches(branches, include_remote=False):
    local_branches = set(git_ops.get_local_branches())
    remote_branches = set(git_ops.get_remote_branches()) if include_remote else set()
    current = git_ops.get_current_branch()
    base = git_ops.get_master_branch()
    protected = {current, base}
    # 「已合入」只认主干（远端优先）；不能依赖 git branch -d，它在设置了 upstream 时
    # 只检查是否已推送，未合入主干的提交也会被删掉。
    base_ref = git_ops.branch_source_ref(base) if base else None

    succeeded, failed = [], []
    for branch in branches:
        if branch in protected:
            failed.append(branch)
            ui.note(f"受保护分支，已跳过: {branch}", 'warn')
            continue

        has_local = branch in local_branches
        has_remote = include_remote and branch in remote_branches
        if not has_local and not has_remote:
            failed.append(branch)
            ui.note(f"未找到分支，已跳过: {branch}", 'warn')
            continue

        remote = git_ops.get_default_remote()
        # 记下合入检查时看到的远端提交，删除时作为 lease：远端之后又有新提交就拒绝删除
        remote_sha = git_ops.run_git('rev-parse', f"refs/remotes/{remote}/{branch}")[1] if has_remote else ''
        unmerged = _unmerged_refs(branch, base_ref, has_local, has_remote)
        if unmerged:
            target = base or '主干'
            ui.note(f"[{branch}] 有未合入 {target} 的提交（{', '.join(unmerged)}），无法安全删除。", 'warn')
            if not ui.confirm(f"强制删除 [{branch}]？（未合入 {target} 的提交将丢失）"):
                failed.append(branch)
                print(f"  {ui.icon_slot(ui.UI['skip'], '33')} 已跳过: {branch}")
                continue

        local_deleted = False
        remote_deleted = False

        # 先删远端：远端因 lease / 权限 / 网络被拒时本地分支还在，失败结果与实际一致
        if has_remote:
            rok, _, rerr = git_ops.run_git(
                'push', f"--force-with-lease={branch}:{remote_sha}", remote, '--delete', branch,
            )
            if rok:
                remote_deleted = True
                ui.note(f"远端已删除: {branch}", 'success')
            elif _remote_branch_gone(remote, branch):
                # 远端分支已被别人删除（本地远端引用过期），结果与删除成功一致
                remote_deleted = True
                ui.note(f"远端分支已不存在，视为已删除: {branch}", 'tip')
            else:
                ui.note(f"远端删除失败，本地分支已保留: {rerr}", 'error')
                failed.append(branch)
                continue

        if has_local:
            # 合入检查已在上面完成（或用户已确认强制删除），这里统一用 -D，
            # 避免 -d 按 upstream / HEAD 判断得出与主干无关的结果。
            ok, _, err = git_ops.run_git('branch', '-D', branch)
            if not ok:
                ui.note(f"本地删除失败: {err}", 'error')
                failed.append(f"{branch}（远端已删除，本地删除失败）" if remote_deleted else branch)
                continue
            local_deleted = True
            ui.note(f"本地已删除: {branch}", 'success')

        details = []
        if local_deleted:
            details.append('本地')
        if remote_deleted:
            details.append('远端')
        succeeded.append(f"{branch}（{' + '.join(details)}）")

    rows = []
    if succeeded:
        rows.append(('✅', f"已删除 ({len(succeeded)}): " + ", ".join(succeeded)))
    if failed:
        rows.append(('❌', f"跳过   ({len(failed)}): " + ", ".join(failed)))
    ui.summary_block("删除结果汇总", rows)
    return {'succeeded': succeeded, 'failed': failed}


def delete_branches(include_remote=False):
    mode = "本地 + 云端" if include_remote else "仅本地"
    ui.header(f"删除分支（{mode}）", icon=ui.UI['delete'])
    # 合入检查与远端删除都依赖远端引用，先刷新，避免按过期信息误删或误报失败
    if not git_ops.refresh_remote_refs() and include_remote and git_ops.has_default_remote():
        if not ui.confirm("远端信息刷新失败，是否按本地缓存的远端信息继续删除？"):
            ui.note("已取消。", 'warn')
            return False

    with ui.LoadingIndicator("正在整理可删除分支列表"):
        local_branches = set(git_ops.get_local_branches())
        remote_branches = set(git_ops.get_remote_branches()) if include_remote else set()
        all_branches = sorted(local_branches | remote_branches)
        current = git_ops.get_current_branch()
        base = git_ops.get_master_branch()

        # 排除当前分支和 master/main
        protected = {current, base}
        deletable = [b for b in all_branches if b not in protected]

        if not deletable:
            ui.note("没有可删除的分支。", 'error')
            ui.note(f"当前分支 [{current}] 和 [{base}] 受保护，不可删除。", 'tip')
            return

        # 按类型分组展示，方便选择
        feature_bs = [b for b in deletable if b.startswith('feature_') or b.startswith('bugfix_')]
        int_bs     = [b for b in deletable if b.startswith('dev_') or b.startswith('release_')]
        other_bs   = [b for b in deletable if b not in feature_bs and b not in int_bs]

        # 按分组顺序构建列表，复用分页多选逻辑
        ordered = []
        display_options = []
        groups = [
            ('开发分支', git_ops.sort_branches_by_date(feature_bs, limit=len(feature_bs))),
            ('集成分支', git_ops.sort_branches_by_date(int_bs,     limit=len(int_bs))),
            ('其他分支', other_bs),
        ]
        for group_name, branches in groups:
            for b in branches:
                ordered.append(b)
                display_options.append(f"{group_name}｜{git_ops.format_branch_with_sets(b, local_branches, remote_branches)}")

    ui.note(f"当前分支 [{current}] 和 [{base}] 受保护，不在列表中。", 'tip')
    print(f"  {ui.icon_slot(ui.UI['delete'], '36')} 选择要删除的分支：")
    selected_indices = ui.select_many(
        display_options,
        "多个用逗号分隔；all=全选；0=返回；长列表可用方向键上/下翻页",
    )
    if selected_indices is None:
        return False
    selected = [ordered[i] for i in selected_indices]

    print(f"\n  {ui.icon_slot(ui.UI['records'], '36')} 将删除以下 {len(selected)} 个分支：")
    ui.print_list([git_ops.format_branch_with_sets(branch, local_branches, remote_branches) for branch in selected])
    ui.note("此操作不可恢复，请确认分支代码已合并或不再需要。", 'warn')
    if not ui.confirm("确认删除？"):
        ui.note("已取消。", 'warn')
        return False

    return delete_named_branches(selected, include_remote=include_remote)


# ─── 功能 6：合并 master 到当前分支 ──────────────────────────────

def merge_master_to_current(skip_confirm=False):
    ui.header("合并 master 到当前分支", icon=ui.UI['sync'])
    git_ops.refresh_remote_refs()

    current = git_ops.get_current_branch()
    base = git_ops.get_master_branch()

    if not base:
        ui.note("未找到 master / main 分支。", 'error')
        return False
    if current == base:
        ui.note(f"当前已在 [{base}]，无需执行此操作。", 'tip')
        return False

    print(f"\n  {ui.icon_slot(ui.UI['merge'], '36')} 操作：[{base}] → [{current}]")
    if not skip_confirm and not ui.confirm("确认执行？"):
        ui.note("已取消。", 'warn')
        return False

    if not git_ops.sync_local_branch_with_remote(current):
        return False

    if not merge.checkout_and_update_base(base):
        return False

    ok, _, err = git_ops.run_git('checkout', current)
    if not git_ops.ensure_git_success(ok, err, f"切换回 [{current}]"):
        return False

    _, ahead, _ = git_ops.run_git('rev-list', '--count', f'{current}..{base}')
    new_commits = int(ahead) if ahead.isdigit() else 0
    if new_commits == 0:
        ui.note(f"[{current}] 已包含最新 {base}，无需合并。", 'tip')
        return True

    print(f"\n  {ui.icon_slot(ui.UI['sync'], '36')} 检测到 {base} 有 {new_commits} 个新提交，将合并到 [{current}] ...")
    if merge.do_merge(base, action_label="合并主干代码"):
        git_ops.offer_push_branch(
            current,
            prompt=f"是否将合并后的当前分支 [{current}] 推送到远端？",
        )
        return True

    ui.note("合并失败或已放弃。", 'error')
    return False


def prompt_merge_master_for_behind_feature_branch():
    current = git_ops.get_current_branch()
    if not git_ops.is_managed_feature_branch(current):
        return False

    git_ops.refresh_remote_refs()
    base = git_ops.get_master_branch()
    if not base or current == base:
        return False

    base_ref = git_ops.branch_source_ref(base)
    _, ahead, _ = git_ops.run_git('rev-list', '--count', f'{current}..{base_ref}')
    new_commits = int(ahead) if ahead.isdigit() else 0
    if new_commits == 0:
        return False

    latest_subject = git_ops.latest_commit_subject(base_ref)
    latest_info = f"；最新提交: {latest_subject}" if latest_subject else ""
    ui.note(f"检测到当前开发分支 [{current}] 落后 [{base}] {new_commits} 个提交{latest_info}。", 'warn')
    if ui.confirm(f"是否现在执行“合并 {base} 到当前分支”？"):
        return merge_master_to_current(skip_confirm=True)

    ui.note("已跳过主干同步提示。", 'tip')
    return False


# ─── 功能 7：拉取远端分支到本地 ──────────────────────────────────

def pull_remote_branch_to_local():
    ui.header("拉取远端分支到本地", icon='📥')
    git_ops.refresh_remote_refs()

    remote_branches = git_ops.get_remote_branches()
    local_branches = set(git_ops.get_local_branches())
    remote_only = [
        branch for branch in remote_branches
        if branch not in local_branches
    ]
    remote_only = git_ops.sort_branches_by_date(remote_only, limit=len(remote_only))

    if not remote_only:
        ui.note("没有检测到仅存在于远端的分支。", 'tip')
        return

    print(f"  {ui.icon_slot(ui.UI['select'], '36')} 请选择要拉取到本地的远端分支：")
    idx = ui.select_one([f"{branch}  [远端]" for branch in remote_only])
    if idx is None:
        return False

    branch = remote_only[idx]
    remote = git_ops.get_default_remote()
    print(f"\n  {ui.icon_slot('📥', '36')} 操作：{remote}/{branch} → 本地 {branch}")
    if not ui.confirm("确认拉取并切换到该分支？"):
        ui.note("已取消。", 'warn')
        return False

    if git_ops.ensure_local_branch(branch, checkout=True):
        ui.note(f"已将远端分支拉取到本地并切换到: {branch}", 'success')
