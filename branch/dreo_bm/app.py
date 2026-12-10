"""主菜单与程序入口。"""

import sys

from dreo_bm import git_ops, report, self_update, ui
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
    branch_text = ui.paint(current, '1', '37')
    print()
    print(f"  {ui.icon_slot(ui.UI['current_branch'], '32')} 当前分支: {branch_text}")
    if git_ops.is_managed_feature_branch(current):
        related_names = set(feature_to_integrations.get(current, []))
        related = [
            branch for branch in integration_branches
            if branch in related_names
        ]
        if related:
            print(f"     已被以下集成分支集成: {'、'.join(related)}")
        else:
            print("     尚未被任何集成分支集成")
    elif git_ops.is_integration_branch(current, tracked_names=integration_to_features):
        merged_features = integration_to_features.get(current, [])
        if merged_features:
            print(f"     当前集成的开发分支: {'、'.join(merged_features)}")
        else:
            print("     当前未记录已集成的开发分支")
    print()
    print(f"     开发分支: {features['total']}（本地：{features['local']}，远端：{features['remote']}）")
    print(f"     集成分支: {integrations['total']}（本地：{integrations['local']}，远端：{integrations['remote']}）")


def run_submenu(title, items):
    """
    通用二级菜单。items: [(label, fn), ...]，fn=None 表示返回。
    返回 True 表示正常退出子菜单，False 表示用户选择返回。
    """
    keys = [str(i) for i in range(1, len(items) + 1)] + ['0']
    while True:
        show_status()
        ui.sep()
        print(f"  {ui.accent(ui.UI['menu'] + ' ' + title)}")
        for i, (label, _) in enumerate(items, 1):
            print(f"  {ui.accent(f'{i:>2}.')} {label}")
        print(f"  {ui.muted(' 0.')} 返回上一级")
        ui.sep()

        choice = ui.read_input("", prefix='> ')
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


def menu_integration():
    return run_submenu("集成分支管理", [
        ("创建集成分支",                   integration.create_integration_branch),
        ("更新集成分支（同步已集成分支新提交）", integration.update_integration_branch),
        ("添加新的开发分支到集成分支",        integration.add_branches_to_integration),
        ("查看集成分支（描述与已集成的开发分支）", integration.view_integration_branch),
    ])


def menu_delete():
    return run_submenu("删除分支", [
        ("仅本地",       lambda: branch_ops.delete_branches(include_remote=False)),
        ("本地 + 云端",  lambda: branch_ops.delete_branches(include_remote=True)),
    ])


def main():
    print()
    ui.sep('━')
    print(f"  {ui.accent(ui.UI['app'] + '  Dreo 分支管理工具')}")
    print(f"  版本: {ui.paint(self_update.current_version_label(), '1', '33')}")
    print("  开发分支用于功能开发与缺陷修复，集成分支用于联调、验证与发布。")
    print("  建议在干净工作区中使用；重复冲突场景建议开启 rerere。")
    ui.sep('━')

    git_ops.check_git_repo()
    git_ops.check_rerere()
    branch_ops.prompt_merge_master_for_behind_feature_branch()

    main_items = [
        ("创建开发分支（feature / bugfix）", feature.create_feature_branch),
        ("集成分支管理（测试 / 生产）",      menu_integration),
        ("拉取远端分支到本地",               branch_ops.pull_remote_branch_to_local),
        ("合并 master 到当前分支",           branch_ops.merge_master_to_current),
        ("合并集成分支到 master",            release.merge_to_master),
        ("更新脚本",                        self_update.update_script_menu),
        ("生成分支处理报告",                 report.generate_branch_report_menu),
        ("删除分支",                        menu_delete),
    ]

    while True:
        show_status()
        ui.sep()
        print(f"  {ui.accent(ui.UI['menu'] + ' 主菜单')}")
        for i, (label, _) in enumerate(main_items, 1):
            print(f"  {ui.accent(f'{i:>2}.')} {label}")
        print(f"  {ui.muted(' 0.')} 退出")
        ui.sep()

        choice = ui.read_input("", prefix='> ')
        if choice == '0':
            print(f"\n  {ui.icon_slot('👋', '36')} 再见！\n")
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
        print(f"\n  {ui.icon_slot(ui.UI['interrupt'], '33')} 已中断，退出脚本。\n")
        sys.exit(130)
