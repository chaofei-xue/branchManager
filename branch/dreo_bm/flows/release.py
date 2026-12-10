"""菜单：release 打 tag 与合并集成分支到 master。"""

import re

from dreo_bm import git_ops, merge, ui
from dreo_bm.flows import branch_ops, integration


# ─── 功能 5：合并发布分支回 master ───────────────────────────────

def release_tag_from_branch(release_branch):
    """从 release_<版本>_<YYYYMMDD> 分支名提取 Tag 名。"""
    match = re.fullmatch(r'release_(.+)_\d{8}', release_branch)
    return match.group(1) if match else ''


def create_release_tag(release_branch, target_ref='HEAD'):
    """为发布提交创建版本 Tag，返回 Tag 名。"""
    tag_name = release_tag_from_branch(release_branch)
    if not tag_name:
        ui.note(f"无法从发布分支 [{release_branch}] 提取版本号，未创建 Tag。", 'error')
        return None

    ok, _, err = git_ops.run_git('check-ref-format', f'refs/tags/{tag_name}')
    if not ok:
        ui.note(f"提取到的版本号 [{tag_name}] 不是有效的 Git Tag 名称: {err}", 'error')
        return None

    ok, target_sha, err = git_ops.run_git('rev-parse', f'{target_ref}^{{commit}}')
    if not ok:
        ui.note(f"无法解析 Tag 目标提交 [{target_ref}]: {err}", 'error')
        return None

    tag_exists, tag_sha, _ = git_ops.run_git(
        'rev-parse', '-q', '--verify', f'refs/tags/{tag_name}^{{commit}}'
    )
    if tag_exists:
        if tag_sha != target_sha:
            ui.note(
                f"Tag [{tag_name}] 已存在但指向其他提交，未覆盖现有 Tag。",
                'error',
            )
            return None
        ui.note(f"Tag [{tag_name}] 已存在且指向当前发布提交，跳过重复创建。", 'tip')
    else:
        ok, _, err = git_ops.run_git('tag', tag_name, target_sha)
        if not ok:
            ui.note(f"创建 Tag [{tag_name}] 失败: {err}", 'error')
            return None
        ui.note(f"已根据发布分支 [{release_branch}] 创建 Tag: {tag_name}", 'success')

    return tag_name


def push_release_refs(base, tag_name):
    """原子推送主干与发布 Tag，确保远端不会只更新其中一个引用。"""
    if not git_ops.has_default_remote():
        ui.note(f"未检测到 {git_ops.get_default_remote()} 远端，无法发布主干与 Tag。", 'error')
        return False

    remote = git_ops.get_default_remote()
    base_ref = f'refs/heads/{base}'
    tag_ref = f'refs/tags/{tag_name}'
    with ui.LoadingIndicator(f"正在原子推送 [{base}] 与 Tag [{tag_name}] 到远端"):
        ok, _, err = git_ops.run_git(
            'push',
            '--atomic',
            remote,
            f'{base_ref}:{base_ref}',
            f'{tag_ref}:{tag_ref}',
        )
    if not ok:
        ui.note(f"[{base}] 与 Tag [{tag_name}] 原子推送失败: {err}", 'error')
        return False

    ui.note(f"[{base}] 与 Tag [{tag_name}] 已原子推送到远端 {remote}。", 'success')
    return True


def offer_publish_release(base, tag_name):
    """询问是否将主干与 Tag 一并原子推送；None 表示主动跳过。"""
    if not git_ops.has_default_remote():
        ui.note(f"未检测到 {git_ops.get_default_remote()} 远端，已保留本地主干与 Tag。", 'tip')
        return None
    if not ui.confirm(f"是否将 [{base}] 与 Tag [{tag_name}] 原子推送到远端？"):
        ui.note(f"已跳过远端发布，本地保留 [{base}] 与 Tag [{tag_name}]。", 'warn')
        return None
    return push_release_refs(base, tag_name)


def find_release_merge_commit(release_ref, base):
    """查找直接合并 release 的提交；快进历史返回 release 尖端。"""
    ok, output, _ = git_ops.run_git(
        'rev-list',
        '--first-parent',
        '--ancestry-path',
        '--reverse',
        f'{release_ref}..{base}',
    )
    if not ok or not output:
        return release_ref

    candidate = output.splitlines()[0]
    parent_ok, first_parent, _ = git_ops.run_git('rev-parse', f'{candidate}^1')
    if not parent_ok:
        return release_ref

    release_on_first_parent, _, _ = git_ops.run_git(
        'merge-base', '--is-ancestor', release_ref, first_parent
    )
    return release_ref if release_on_first_parent else candidate


def merge_to_master():
    ui.header("合并发布分支回 master（基线写入）", icon=ui.UI['release'])
    git_ops.refresh_remote_refs()

    release_branches = [b for b in git_ops.get_integration_branches() if b.startswith('release_')]
    if not release_branches:
        ui.note("没有找到发布分支（release_ 开头）。", 'error')
        return

    base = git_ops.get_master_branch()
    if not base:
        ui.note("未找到 master / main 分支。", 'error')
        return

    print(f"  {ui.icon_slot(ui.UI['select'], '36')} 选择要合并到 [{base}] 的发布分支：")
    idx = ui.select_one([git_ops.branch_display_name(branch) for branch in release_branches])
    if idx is None:
        return False
    release_branch = release_branches[idx]

    print(f"\n  {ui.icon_slot(ui.UI['merge'], '36')} 操作：[{release_branch}] → [{base}]")
    if not ui.confirm("确认执行？"):
        ui.note("已取消。", 'warn')
        return False

    if not merge.checkout_and_update_base(base):
        return False

    if not git_ops.sync_local_branch_with_remote(release_branch):
        return

    release_ref = git_ops.branch_source_ref(release_branch)
    already_merged, _, _ = git_ops.run_git('merge-base', '--is-ancestor', release_ref, base)
    if already_merged:
        ui.note(f"[{release_branch}] 已合并到 {base}，已跳过此次操作。", 'tip')
        tag_target = find_release_merge_commit(release_ref, base)
        tag_name = create_release_tag(release_branch, tag_target)
        if not tag_name:
            return False
        return offer_publish_release(base, tag_name) is not False

    if merge.do_merge(release_ref, display_branch=release_branch):
        _, log, _ = git_ops.run_git('log', '--oneline', '-5')
        ui.note(f"[{release_branch}] 已成功合并到 {base}！", 'success')
        print(f"\n  {ui.icon_slot(ui.UI['records'], '36')} 最近提交记录：")
        ui.print_list(log.splitlines())
        tag_name = create_release_tag(release_branch, base)
        if not tag_name:
            ui.note("发布 Tag 创建失败，已保留关联开发分支。", 'error')
            return False

        publish_result = offer_publish_release(base, tag_name)
        if publish_result is False:
            ui.note("远端发布失败，已保留关联开发分支。", 'error')
            return False

        related_features = [
            branch for branch in integration.get_merged_feature_branches(release_branch)
            if git_ops.is_managed_feature_branch(branch)
        ]
        if publish_result is None:
            if related_features:
                ui.note("主干与 Tag 尚未发布到远端，已保留关联开发分支。", 'tip')
            return True

        if related_features:
            print(f"\n  {ui.icon_slot(ui.UI['delete'], '36')} 检测到 [{release_branch}] 关联以下开发分支：")
            ui.print_list([git_ops.format_branch_with_location(branch) for branch in related_features])
            if ui.confirm("是否立即删除这些关联开发分支？（本地 + 远端）"):
                deleted = branch_ops.delete_named_branches(related_features, include_remote=True)
                if deleted['failed']:
                    ui.note(f"部分关联开发分支未删除: {', '.join(deleted['failed'])}", 'warn')
            else:
                ui.note("已保留关联开发分支，不做删除。", 'tip')
        else:
            ui.note(f"未检测到 [{release_branch}] 的关联开发分支记录。", 'tip')
        return True
    else:
        ui.note("合并失败或已放弃。", 'error')
        return False
