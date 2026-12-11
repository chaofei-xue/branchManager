"""主菜单与程序入口。"""

import sys

from dreo_bm import git_ops, markers, report, self_update, ui
from dreo_bm.flows import branch_ops, feature, integration, release


# ─── 菜单系统 ────────────────────────────────────────────────────

def show_status():
    current = git_ops.get_current_branch()
    local_set = set(git_ops.get_local_branches())
    remote_set = set(git_ops.get_remote_branches())
    integration_to_features, feature_to_integrations = git_ops.get_integration_relationships()
    integration_branches = git_ops.get_integration_branches(
        local_branches=local_set,
        remote_branches=remote_set,
        tracked_names=integration_to_features,
    )
    features = git_ops.branch_counts(('feature_', 'bugfix_'), git_ops.is_managed_feature_branch, local_set, remote_set)
    integrations = git_ops.branch_counts(('dev_', 'release_'), git_ops.is_managed_integration_branch, local_set, remote_set)
    branch_text = ui.branch_badge(current)
    print()
    rail = ui.accent('▎')
    print(f"  {rail} {ui.muted('当前分支')}")
    print(f"  {rail} {branch_text}")
    description = markers.get_ref_description('HEAD')
    if description:
        print(f"  {rail} 分支描述: {description}")
    if git_ops.is_managed_feature_branch(current):
        related_names = set(feature_to_integrations.get(current, []))
        related = [
            branch for branch in integration_branches
            if branch in related_names
        ]
        if related:
            print(f"  {rail} 已被以下集成分支集成: {'、'.join(related)}")
        else:
            print(f"  {rail} 尚未被任何集成分支集成")
    elif git_ops.is_integration_branch(current, tracked_names=integration_to_features):
        merged_features = integration_to_features.get(current, [])
        if merged_features:
            print(f"  {rail} 当前集成的开发分支: {'、'.join(merged_features)}")
        else:
            print(f"  {rail} 当前未记录已集成的开发分支")
    print()
    print(f"    开发分支: {features['total']}（本地：{features['local']}，远端：{features['remote']}）")
    print(f"    集成分支: {integrations['total']}（本地：{integrations['local']}，远端：{integrations['remote']}）")


def run_submenu(title, items, heading):
    """
    通用二级菜单。items: [(label, fn) 或 (label, fn, options), ...]，options 见 ui.print_menu。
    返回 True 表示正常退出子菜单，False 表示用户选择返回。
    """
    keys = [str(i) for i in range(1, len(items) + 1)] + ['0']
    while True:
        ui.header(title)
        show_status()
        ui.print_menu(heading, items, "返回上一级")

        choice = ui.read_input("", prefix=ui.accent("❯") + " ")
        if choice == '0':
            return False
        if choice in keys[:-1]:
            idx = int(choice) - 1
            print()
            result = items[idx][1]()
            if result is not False:
                ui.read_input("按回车键继续", prefix='')
        else:
            ui.note(f"无效输入，请输入 0-{len(items)}。", 'warn')


def menu_delete():
    return run_submenu("删除分支", [
        ("仅本地",       lambda: branch_ops.delete_branches(include_remote=False),
         {'note': '保留远端分支'}),
        ("本地 + 云端",  lambda: branch_ops.delete_branches(include_remote=True),
         {'warn': True, 'warn_label': True, 'note': '同时删除选中的远端分支'}),
    ], heading="删除范围")


def main():
    print()
    ui.masthead(f'版本: {self_update.current_version_label()}')
    print("  开发分支用于功能开发与缺陷修复，集成分支用于联调、验证与发布。")
    print("  " + ui.muted("建议在干净工作区中使用；重复冲突场景建议开启 rerere。"))

    git_ops.check_git_repo()
    git_ops.check_rerere()
    branch_ops.prompt_merge_master_for_behind_feature_branch()

    main_items = [
        ("创建开发分支（feature / bugfix）",       feature.create_feature_branch, {'group': '开发分支'}),
        ("查看开发分支（描述与所属集成分支）",       feature.view_feature_branch),
        ("创建集成分支",                           integration.create_integration_branch, {'group': '集成分支'}),
        ("添加新的开发分支到集成分支",              integration.add_branches_to_integration),
        ("更新集成分支（同步已集成分支新提交）",     integration.update_integration_branch),
        ("查看集成分支（描述与已集成的开发分支）",   integration.view_integration_branch),
        ("合并 release 分支到 master",             release.merge_to_master),
        ("合并 master 到当前分支",                 branch_ops.merge_master_to_current, {'group': '通用'}),
        ("拉取远端分支到本地",                     branch_ops.pull_remote_branch_to_local),
        ("删除分支",                              menu_delete, {'warn': True}),
        ("生成分支处理报告",                       report.generate_branch_report_menu, {'group': '工具'}),
        ("更新脚本",                              self_update.update_script_menu),
    ]

    while True:
        show_status()
        ui.print_menu("操作菜单", main_items, "退出")

        choice = ui.read_input("", prefix=ui.accent("❯") + " ")
        if choice == '0':
            print("\n  再见！\n")
            sys.exit(0)
        elif choice.isdigit() and 1 <= int(choice) <= len(main_items):
            print()
            result = main_items[int(choice) - 1][1]()
            if result is not False:
                ui.read_input("按回车键返回主菜单", prefix='')
        else:
            ui.note(f"无效输入，请输入 0-{len(main_items)}。", 'warn')


def run():
    try:
        main()
    except KeyboardInterrupt:
        # 普通 input() 被 Ctrl-C 打断时不会换行，先换行再提示，避免挤在输入行上
        print()
        ui.note("已中断，退出脚本。", 'warn')
        sys.exit(130)
