"""菜单：集成分支的创建、添加开发分支、更新。"""

from dreo_bm import constants, git_ops, markers, merge, ui


# ─── 功能 2.1：创建集成分支 ───────────────────────────────────────

def _skip_push_if_failed(int_branch, result):
    """存在合并失败的开发分支时不推送，避免把只合了一部分的集成分支发布到远端。"""
    if result and result.get('failed'):
        ui.note(
            f"存在合并失败的开发分支，已跳过推送 [{int_branch}]；处理冲突后可通过「添加新的开发分支」补齐再推送。",
            'warn',
        )
        return True
    return False


def _read_dev_branch_name():
    """dev 分支只输入描述，版本号取远端最新的版本 Tag：dev_<最新版本>_<描述>_<日期>。"""
    remote_tags = git_ops.get_remote_version_tags()
    if remote_tags is None:
        return None
    version = git_ops.latest_version(remote_tags)
    if not version:
        ui.note("远端未找到「数字.数字.数字」格式的版本 Tag，无法确定 dev 分支版本号。", 'error')
        ui.note("请先发布一个版本并打 Tag（如 3.0.0）后再创建 dev 分支。", 'tip')
        return None
    date_suffix = constants.today_str()
    while True:
        desc = ui.read_text_input(
            f"分支描述（将创建: dev_{version}_<描述>_{date_suffix}，直接回车返回）",
            prefix='❯ ',
        )
        if not desc:
            return None
        if not constants.DEV_DESC_RE.match(desc):
            ui.note("描述只能包含字母、数字和连字符，且不能以连字符开头或结尾，请重新输入。", 'warn')
            continue
        return f"dev_{version}_{desc}_{date_suffix}"


def _read_release_branch_name():
    """release 分支只输入版本号（数字.数字.数字），不带描述：release_<版本>_<日期>。"""
    remote_tags = git_ops.get_remote_version_tags()
    if remote_tags is None:
        return None
    latest = git_ops.latest_version(remote_tags)
    if latest:
        ui.note(f"远端当前最新版本: {latest}", 'tip')
    else:
        ui.note("远端暂无「数字.数字.数字」格式的版本 Tag。", 'tip')
    remote_tags = set(remote_tags)
    date_suffix = constants.today_str()
    while True:
        version = ui.read_text_input(
            f"版本号，格式 数字.数字.数字（将创建: release_<版本>_{date_suffix}，直接回车返回）",
            prefix='❯ ',
        )
        if not version:
            return None
        if not constants.VERSION_NUMBER_RE.match(version):
            ui.note("版本号格式必须是 数字.数字.数字（如 3.0.0），不能带描述，请重新输入。", 'warn')
            continue
        # 合入 master 时会以版本号打 Tag，远端或本地已有同名 Tag 都会导致发布失败
        if version in remote_tags:
            ui.note(f"版本 Tag [{version}] 已存在（远端），该版本已发布过，请输入新的版本号。", 'warn')
            continue
        if git_ops.has_tag(version):
            ui.note(f"版本 Tag [{version}] 已存在（本地），请确认后删除本地 Tag 或输入新的版本号。", 'warn')
            continue
        return f"release_{version}_{date_suffix}"


def create_integration_branch():
    ui.header("创建集成分支")
    git_ops.refresh_remote_refs()

    feature_branches = git_ops.get_feature_branches()
    if not feature_branches:
        ui.note("没有找到开发分支（feature_ / bugfix_ 开头）。", 'error')
        ui.note("请先使用「1. 创建开发分支」。", 'tip')
        return

    base = git_ops.get_master_branch()
    if not base:
        ui.note("未找到 master / main 分支。", 'error')
        return

    ui.section_heading("请选择集成分支用途：")
    env_idx = ui.select_one(
        [
            'dev     — 测试/日常环境集成',
            'release — 预发/生产环境集成',
            'custom  — 自定义分支名（不加前缀与日期）',
        ],
        "集成用途"
    )
    if env_idx is None:
        return False
    env_mode = ['dev', 'release', 'custom'][env_idx]

    if env_mode == 'custom':
        while True:
            int_branch = ui.read_text_input(
                "自定义分支名（将原样使用，不加前缀与日期；直接回车返回）",
                prefix='❯ ',
            )
            if not int_branch:
                return False
            if int_branch in ('master', 'main') or int_branch == base:
                ui.note("不能使用主干分支名，请重新输入。", 'warn')
                continue
            if git_ops.is_managed_feature_branch(int_branch):
                ui.note("该名称符合开发分支命名，请改用「1. 创建开发分支」或更换名称。", 'warn')
                continue
            if not git_ops.is_valid_branch_name(int_branch):
                ui.note("包含非法字符或不符合 Git 规范，请重新输入。", 'warn')
                continue
            break
    elif env_mode == 'dev':
        int_branch = _read_dev_branch_name()
        if not int_branch:
            return False
    else:
        int_branch = _read_release_branch_name()
        if not int_branch:
            return False

    # release 分支新增：选择集成来源方式
    if env_mode == 'release':
        dev_branches = [b for b in git_ops.get_integration_branches() if b.startswith('dev_')]
        if dev_branches:
            ui.section_heading("请选择 release 集成来源：")
            source_idx = ui.select_one([
                '手动选择开发分支',
                '从已有 dev 集成分支继承',
            ], "集成来源")
            if source_idx is None:
                return False
            if source_idx == 1:
                ui.section_heading("请选择要继承的 dev 集成分支：")
                dev_idx = ui.select_one(
                    [git_ops.branch_display_name(b) for b in dev_branches],
                    "dev 集成分支",
                )
                if dev_idx is None:
                    return False
                source_dev = dev_branches[dev_idx]
                inherited = get_merged_feature_branches(source_dev)
                if not inherited:
                    ui.note(f"[{source_dev}] 没有找到任何已集成的开发分支记录。", 'error')
                    return
                local_set = set(git_ops.get_local_branches())
                remote_set = set(git_ops.get_remote_branches())
                available = [b for b in inherited if b in local_set or b in remote_set]
                missing = [b for b in inherited if b not in local_set and b not in remote_set]
                if missing:
                    ui.note(f"以下分支本地与远端均不存在，将跳过: {', '.join(missing)}", 'warn')
                if not available:
                    ui.note("所有继承的开发分支都已不存在，无法继续。", 'error')
                    return
                ui.note(f"从 [{source_dev}] 继承 {len(available)} 个开发分支: {', '.join(available)}", 'success')
                feature_branches = available

    if git_ops.has_local_branch(int_branch):
        ui.note(f"分支 '{int_branch}' 已存在，请使用「2.3 添加新的开发分支」功能。", 'error')
        return

    if git_ops.has_remote_branch(int_branch):
        ui.note(f"检测到同名远端集成分支 [{int_branch}]，将直接拉取到本地继续操作。", 'tip')
        if not git_ops.ensure_local_branch(int_branch, checkout=True):
            return
        result = merge._merge_into_integration(
            int_branch, feature_branches, action_name="合并",
            already_merged=get_merged_feature_branches(int_branch),
        )
        if result and result['succeeded']:
            markers.write_integration_description_commit(int_branch, result['all_merged'])
            if _skip_push_if_failed(int_branch, result):
                return
            git_ops.offer_push_branch(
                int_branch,
                prompt=f"是否将更新后的集成分支 [{int_branch}] 推送到远端？",
            )
        return

    ui.note(f"从最新 {base} 创建集成分支 {int_branch}...", 'info')
    if not merge.checkout_and_update_base(base):
        return
    ok, _, err = git_ops.run_git('checkout', '-b', int_branch)
    if not ok:
        ui.note(f"创建失败: {err}", 'error')
        return
    ui.note(f"已创建集成分支: {int_branch}", 'success')

    result = merge._merge_into_integration(int_branch, feature_branches, action_name="合并")
    if result is not False:
        if result and result.get('succeeded'):
            markers.write_integration_description_commit(int_branch, result['all_merged'])
        if _skip_push_if_failed(int_branch, result):
            return
        git_ops.offer_push_branch(
            int_branch,
            set_upstream=True,
            prompt=f"是否将集成分支 [{int_branch}] 推送到远端？",
        )


# ─── 功能 2.3：添加新的开发分支到集成分支 ────────────────────────

def add_branches_to_integration():
    ui.header("添加新的开发分支到集成分支")
    git_ops.refresh_remote_refs()

    int_branches = git_ops.get_integration_branches()
    if not int_branches:
        ui.note("没有找到集成分支，请先创建。", 'error')
        return

    ui.section_heading("请选择目标集成分支：")
    idx = ui.select_one([git_ops.branch_display_name(branch) for branch in int_branches])
    if idx is None:
        return False
    int_branch = int_branches[idx]

    # 已集成的分支
    already = get_merged_feature_branches(int_branch)
    already_set = set(already)
    all_features = git_ops.get_feature_branches()
    candidates = [b for b in all_features if b not in already_set]

    if not candidates:
        ui.note(f"所有开发分支均已集成到 [{int_branch}]，无可添加的分支。", 'tip')
        return

    if already:
        ui.note(f"已集成: {', '.join(already)}", 'info')

    result = merge._merge_into_integration(
        int_branch, candidates, action_name="添加",
        already_merged=already,
    )
    if result and result['succeeded']:
        markers.write_integration_description_commit(int_branch, result['all_merged'])
        if _skip_push_if_failed(int_branch, result):
            return result
        git_ops.offer_push_branch(
            int_branch,
            prompt=f"是否将更新后的集成分支 [{int_branch}] 推送到远端？",
        )
    return result


# ─── 功能 3：同步更新集成分支 ────────────────────────────────────

def get_merged_feature_branches(int_branch):
    """通过 DREO-MERGE 标志位查找曾被集成到该分支的所有开发分支
    格式: [DREO-MERGE] {int_branch} <- branch1,branch2,...
    """
    integration_to_features, _ = git_ops.get_integration_relationships()
    return list(integration_to_features.get(int_branch, []))


def update_integration_branch():
    ui.header("同步更新集成分支", subtitle="先合并开发分支，再同步主干")
    git_ops.refresh_remote_refs()

    int_branches = git_ops.get_integration_branches()
    if not int_branches:
        ui.note("没有找到集成分支（dev_ / release_ 或带集成记录的自定义分支）。", 'error')
        return

    # 选择要更新的集成分支
    ui.section_heading("请选择要同步更新的集成分支：")
    idx = ui.select_one([git_ops.branch_display_name(branch) for branch in int_branches])
    if idx is None:
        return False
    int_branch = int_branches[idx]

    # 通过标志位查找曾被集成的开发分支
    ui.note(f"正在查找 [{int_branch}] 的集成记录...", 'info')
    merged_branches = get_merged_feature_branches(int_branch)

    if not merged_branches:
        ui.note("未找到任何集成记录。", 'error')
        ui.note(f"仅识别通过本工具合并（含 {constants.MERGE_TAG} 标志）的分支。", 'tip')
        return

    local_set = set(git_ops.get_local_branches())
    remote_set = set(git_ops.get_remote_branches())
    existing = [b for b in merged_branches if b in local_set or b in remote_set]
    missing  = [b for b in merged_branches if b not in local_set and b not in remote_set]

    ui.section_heading(f"检测到以下开发分支曾被集成到 [{int_branch}]：")
    branch_lines = []
    for b in merged_branches:
        if b in remote_set and b in local_set:
            tag = ' [本地 + 远端，更新时将优先使用远端]'
        elif b in remote_set:
            tag = ' [仅远端存在，更新时将直接使用远端]'
        elif b in local_set:
            tag = ' [仅本地存在]'
        else:
            tag = ' [本地与远端均不存在，将跳过]'
        branch_lines.append(f"{b}{tag}")
    ui.print_list(branch_lines)

    if not existing:
        ui.note("所有已集成的开发分支都已删除或不可用，本次无可同步内容，已跳过。", 'warn')
        ui.summary_block("同步结果汇总", [
            ('tip', f"无可同步的已集成开发分支: {int_branch}"),
            ('info', f"当前所在集成分支: {git_ops.get_current_branch()}"),
        ])
        return True
    if missing:
        ui.note(f"{len(missing)} 个分支本地不存在，将跳过。", 'warn')

    ui.note(f"将先对以上 {len(existing)} 个分支执行 re-merge，只引入新增提交；完成后再同步主干。", 'info')
    if not ui.confirm("确认同步？"):
        ui.note("已取消。", 'warn')
        return False

    base = git_ops.get_master_branch()
    if not base:
        ui.note("未找到 master / main 分支。", 'error')
        return

    if not git_ops.sync_local_branch_with_remote(int_branch):
        ui.summary_block("同步结果汇总", [
            ('error', f"集成分支同步失败，已停止后续操作: {int_branch}"),
            ('info', f"当前所在集成分支: {git_ops.get_current_branch()}"),
        ])
        return False

    ok, _, err = git_ops.run_git('checkout', int_branch)
    if not git_ops.ensure_git_success(ok, err, f"切换到 [{int_branch}]"):
        return False

    succeeded, failed, skipped = [], [], []
    for branch in existing:
        if branch not in local_set and branch in remote_set:
            if not git_ops.ensure_local_branch(branch):
                failed.append(branch)
                continue
            local_set.add(branch)
        elif branch not in local_set and branch not in remote_set:
            failed.append(branch)
            continue
        source_ref = git_ops.branch_source_ref(branch)
        _, ahead, _ = git_ops.run_git('rev-list', '--count', f'{int_branch}..{source_ref}')
        new_commits = int(ahead) if ahead.isdigit() else 0

        if new_commits == 0:
            ui.note(f"[{branch}] 无新增提交，跳过。", 'warn')
            skipped.append(branch)
            continue

        latest_subject = git_ops.latest_commit_subject(source_ref)
        latest_info = f"；最新提交: {latest_subject}" if latest_subject else ""
        ui.note(f"[{branch}] 有 {new_commits} 个新提交{latest_info}，执行合并...", 'info')
        if merge.do_merge(source_ref, display_branch=branch):
            succeeded.append(branch)
        else:
            failed.append(branch)

    base_sync_status = 'skipped_due_to_failed'
    if failed:
        ui.note("存在开发分支同步失败，已跳过主干同步，避免在未完整合并开发分支时继续叠加变更。", 'warn')
    else:
        base_sync_status = merge.sync_base_into_integration(int_branch, base, sync_integration=False)

    rows = []
    if base_sync_status == 'success':
        rows.append(('success', f"已同步最新主干代码: {base}"))
    elif base_sync_status == 'skipped':
        rows.append(('info', f"主干已是最新: {base}"))
    elif base_sync_status == 'failed':
        rows.append(('error', f"主干同步失败: {base} -> {int_branch}"))
    elif base_sync_status == 'skipped_due_to_failed':
        rows.append(('tip', f"已跳过主干同步: {base}"))
    if succeeded:
        rows.append(('success', f"已同步 ({len(succeeded)}): " + ", ".join(succeeded)))
    if skipped:
        rows.append(('tip', f"无变更 ({len(skipped)}): " + ", ".join(skipped)))
    if failed:
        rows.append(('error', f"失败   ({len(failed)}): " + ", ".join(failed)))
    rows.append(('info', f"当前所在集成分支: {git_ops.get_current_branch()}"))
    ui.summary_block("同步结果汇总", rows)

    if base_sync_status in ('failed', 'skipped_due_to_failed'):
        return False

    if base_sync_status == 'success' or succeeded:
        git_ops.offer_push_branch(
            int_branch,
            prompt=f"是否将同步后的集成分支 [{int_branch}] 推送到远端？",
        )
    return True


# ─── 功能 2.4：查看集成分支 ──────────────────────────────────────

def view_description_ref(int_branch, local_branches, remote_branches):
    """选择读取描述的引用，返回 (引用, 本地未推送的提交数)。

    开发分支列表来自 git log --all，包含本地未推送的追踪提交；描述也要读同一份历史，
    否则「添加开发分支」后未推送时，列表里有新分支、描述里却没有。
    本地包含远端全部提交（领先或相同）时读本地，其余情况（仅远端、本地落后、分叉）读远端。
    """
    has_local = int_branch in local_branches
    remote_ref = f"{git_ops.get_default_remote()}/{int_branch}" if int_branch in remote_branches else None
    if not remote_ref:
        return int_branch, 0
    if not has_local:
        return remote_ref, 0
    if not git_ops.run_git('merge-base', '--is-ancestor', remote_ref, int_branch)[0]:
        return remote_ref, 0
    _, ahead, _ = git_ops.run_git('rev-list', '--count', f'{remote_ref}..{int_branch}')
    return int_branch, int(ahead) if ahead.isdigit() else 0


def branch_row(branch, prefix, local_branches, remote_branches, prominent=False):
    """打印一行分支名，行尾标注本地 / 远端位置；放不下时位置换到下一行。"""
    formatted = git_ops.format_branch_with_sets(branch, local_branches, remote_branches)
    location = ui.muted(formatted[len(branch):].strip())
    name = ui.branch_badge(branch) if prominent else branch
    left = f"{prefix}{name}"
    if ui.display_width(left) + 2 + ui.display_width(location) <= ui.content_width() + 2:
        print(f"{left}  {location}")
    else:
        print(f"{left}\n      {location}")


def view_integration_branch():
    """查看集成分支的描述（最新 [DREO-DESC]）与已集成的开发分支（[DREO-MERGE] 记录）。"""
    ui.header("查看集成分支")
    git_ops.refresh_remote_refs()

    # 本地 / 远端分支只查询一次，列表与位置标注都复用，避免每个分支都单独执行 git
    local_branches = set(git_ops.get_local_branches())
    remote_branches = set(git_ops.get_remote_branches())
    int_branches = git_ops.get_integration_branches(local_branches, remote_branches)
    if not int_branches:
        ui.note("没有找到集成分支（dev_ / release_ 或带集成记录的自定义分支）。", 'error')
        return

    ui.section_heading("请选择要查看的集成分支：")
    idx = ui.select_one([
        f"{branch}  [远端]" if branch not in local_branches and branch in remote_branches else branch
        for branch in int_branches
    ])
    if idx is None:
        return False
    int_branch = int_branches[idx]

    desc_ref, unpushed = view_description_ref(int_branch, local_branches, remote_branches)
    description = markers.get_ref_description(desc_ref)
    features = get_merged_feature_branches(int_branch)

    print()
    branch_row(int_branch, f"  {ui.accent('▎')} {ui.muted('集成分支:')} ",
               local_branches, remote_branches, prominent=True)
    print(f"    {ui.muted('描述:')}     {description or ui.muted('未记录描述')}")
    if unpushed:
        ui.note(f"本地有 {unpushed} 个提交未推送到远端，以下内容按本地显示。", 'tip')

    if features:
        ui.section_heading(f"已集成开发分支（{len(features)}）:")
        for branch in features:
            branch_row(branch, f"    {ui.muted('-')} ", local_branches, remote_branches)
    else:
        print(f"\n    {ui.muted('已集成开发分支: 未记录已集成的开发分支')}")
    return True
