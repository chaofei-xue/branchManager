"""菜单：创建 / 查看开发分支。"""

from dreo_bm import constants, git_ops, markers, merge, ui
from dreo_bm.flows import integration


# ─── 功能 1：创建开发分支 ─────────────────────────────────────────

def create_feature_branch():
    ui.header("创建开发分支")
    git_ops.refresh_remote_refs()

    master_branch = git_ops.get_master_branch()
    if not master_branch:
        ui.note("未找到 master / main 分支，请先初始化仓库。", 'error')
        return
    current_branch = git_ops.get_current_branch()

    base = master_branch
    if current_branch != master_branch:
        ui.section_heading("请选择分支基线：")
        base_idx = ui.select_one([
            f'{master_branch}  — 推荐',
            f'{current_branch}  — 不建议',
        ], "分支基线")
        if base_idx is None:
            return False
        base = [master_branch, current_branch][base_idx]
        if base == current_branch:
            ui.note(f"将基于当前分支 [{current_branch}] 创建新开发分支。", 'warn')
            ui.note("新分支会继承当前分支的全部代码，可能增加后续集成和报告阅读成本。", 'tip')
            if not ui.confirm("确认继续使用当前分支作为基线？"):
                ui.note("已取消。", 'warn')
                return False
    else:
        ui.note(f"当前分支就是 [{master_branch}]，将直接基于它创建。", 'tip')

    # 选择分支类型
    ui.section_heading("请选择分支类型：")
    type_idx = ui.select_one(['feature  — 新功能开发', 'bugfix   — 缺陷修复'], "分支类型")
    if type_idx is None:
        return False
    branch_type = ['feature', 'bugfix'][type_idx]

    # 输入分支名称
    date_suffix = constants.today_str()
    while True:
        name = ui.read_text_input(
            f"分支名称（最终: {branch_type}_<名称>_{date_suffix}，直接回车返回）",
            prefix='❯ ',
        )
        if not name:
            return False
        branch_name = f"{branch_type}_{name}_{date_suffix}"
        if not git_ops.is_valid_branch_name(branch_name):
            ui.note("分支名称包含非法字符或不符合 Git 规范，请重新输入。", 'warn')
            continue
        if git_ops.has_local_branch(branch_name):
            ui.note(f"分支 '{branch_name}' 已存在，请换一个名称。", 'error')
            continue
        break

    while True:
        description = ui.read_text_input(
            "版本描述（用于标记此分支用途，如：登录开发）",
            prefix='❯ ',
        )
        if description:
            break
        ui.note("版本描述不能为空，请输入。", 'warn')

    if git_ops.has_remote_branch(branch_name):
        ui.note(f"检测到同名远端分支 [{branch_name}]，将直接拉取到本地。", 'tip')
        if not git_ops.ensure_local_branch(branch_name, checkout=True):
            return
        ui.note("远端已有同名分支，将沿用其历史，已跳过新写入版本描述提交。", 'tip')
        return

    # 切换到 base 并更新
    if base == master_branch:
        if not merge.checkout_and_update_base(base):
            return
    else:
        ok, _, err = git_ops.run_git('checkout', base)
        if not ok:
            ui.note(f"切换到基线分支失败: {err}", 'error')
            return

    # 创建新分支
    ok, _, err = git_ops.run_git('checkout', '-b', branch_name)
    if ok:
        ui.note(f"已创建并切换到: {branch_name}  (基于 {base})", 'success')
        if markers.write_description_commit(description, branch_label=branch_name):
            ui.note(f"已记录版本描述: {description}", 'success')
        git_ops.offer_push_branch(
            branch_name,
            set_upstream=True,
            prompt=f"是否将新开发分支 [{branch_name}] 推送到远端？",
        )
    else:
        ui.note(f"创建分支失败: {err}", 'error')


# ─── 功能 1.2：查看开发分支 ──────────────────────────────────────

def view_feature_branch():
    """查看开发分支的描述（最新 [DREO-DESC]）与集成了它的集成分支（[DREO-MERGE] 记录）。"""
    ui.header("查看开发分支")
    git_ops.refresh_remote_refs()

    local_branches = set(git_ops.get_local_branches())
    remote_branches = set(git_ops.get_remote_branches())
    feature_branches = git_ops.sort_branches_by_date([
        b for b in local_branches | remote_branches if git_ops.is_managed_feature_branch(b)
    ], limit=None)
    if not feature_branches:
        ui.note("没有找到开发分支（feature_ / bugfix_）。", 'error')
        return

    ui.section_heading("请选择要查看的开发分支：")
    idx = ui.select_one([
        f"{branch}  [远端]" if branch not in local_branches else branch
        for branch in feature_branches
    ])
    if idx is None:
        return False
    branch = feature_branches[idx]

    desc_ref, unpushed = integration.view_description_ref(branch, local_branches, remote_branches)
    description = markers.get_ref_description(desc_ref)
    # 与主菜单状态栏一致：只显示仍存在（本地或远端）的集成分支，按日期倒序
    integration_to_features, feature_to_integrations = git_ops.get_integration_relationships()
    related = set(feature_to_integrations.get(branch, []))
    int_branches = [
        b for b in git_ops.get_integration_branches(local_branches, remote_branches, integration_to_features)
        if b in related
    ]

    print()
    integration.branch_row(branch, f"  {ui.accent('▎')} {ui.muted('开发分支:')} ",
                           local_branches, remote_branches, prominent=True)
    print(f"    {ui.muted('描述:')}     {description or ui.muted('未记录描述')}")
    if unpushed:
        ui.note(f"本地有 {unpushed} 个提交未推送到远端，以下内容按本地显示。", 'tip')

    if int_branches:
        ui.section_heading(f"所属集成分支（{len(int_branches)}）:")
        for int_branch in int_branches:
            integration.branch_row(int_branch, f"    {ui.muted('-')} ", local_branches, remote_branches)
    else:
        print(f"\n    {ui.muted('所属集成分支: 尚未被任何集成分支集成')}")
    return True
