"""[DREO-MERGE] / [DREO-DESC] 追踪提交的写入与读取。"""

from dreo_bm import constants, git_ops, ui


# ─── 冲突处理 ────────────────────────────────────────────────────


def write_tracking_commit(int_branch, branches):
    """写一条空提交，记录本次集成的所有开发分支，格式：
    [DREO-MERGE] {int_branch} <- branch1,branch2,...
    """
    msg = f"{constants.MERGE_TAG} {int_branch} <- {','.join(branches)}"
    ok, _, err = git_ops.run_git('commit', '--allow-empty', '-m', msg)
    if not ok:
        ui.note(f"集成记录提交写入失败: {err}", 'warn')
        ui.note("后续“已集成分支”识别可能不完整，请检查 git 用户信息或 hook 配置。", 'tip')
        return False
    return True


def write_description_commit(description, branch_label=None):
    """写一条空提交记录当前分支的描述，格式：[DREO-DESC]<description>。
    description 为空时不写。
    """
    description = (description or '').strip()
    if not description:
        return False
    msg = f"{constants.DESC_TAG}{description}"
    ok, _, err = git_ops.run_git('commit', '--allow-empty', '-m', msg)
    if not ok:
        target = branch_label or git_ops.get_current_branch()
        ui.note(f"分支描述提交写入失败 ({target}): {err}", 'warn')
        ui.note("后续将无法读取该分支的 [DREO-DESC] 描述，请检查 git 用户信息或 hook 配置。", 'tip')
        return False
    return True


def get_branch_description(branch):
    """读取目标分支上最近一条 [DREO-DESC] 描述。
    使用 --first-parent 只遍历分支自身的提交链，避免从合并进来的
    其他分支历史中误读到不属于本分支的描述标签。
    优先读取远端引用，远端不存在再读取本地，未找到时返回空字符串。
    """
    if not branch:
        return ''
    if git_ops.has_remote_branch(branch) or git_ops.has_local_branch(branch):
        ref = git_ops.branch_source_ref(branch)
    else:
        ref = branch
    return get_ref_description(ref)


def get_ref_description(ref):
    """读取指定引用 first-parent 链上最近一条 [DREO-DESC] 描述，未找到时返回空字符串。"""
    ok, log, _ = git_ops.run_git(
        'log', ref, '--first-parent', '-F', f'--grep={constants.DESC_TAG}',
        '--pretty=format:%s', capture=True,
    )
    if not ok:
        return ''
    for line in log.splitlines():
        line = line.strip()
        if line.startswith(constants.DESC_TAG):
            return line[len(constants.DESC_TAG):].strip()
    return ''


def write_integration_description_commit(int_branch, branches):
    """汇总开发分支的 [DREO-DESC] 描述，原样拼接并用逗号隔开，写入集成分支。
    格式：[DREO-DESC]<desc_a>,<desc_b>,...
    所有描述均为空时不写提交。
    """
    if not branches:
        return False
    descs = []
    for branch in branches:
        desc = get_branch_description(branch)
        if desc:
            descs.append(desc)
    if not descs:
        ui.note("所选开发分支均无 [DREO-DESC] 描述，已跳过集成分支描述提交。", 'tip')
        return False
    msg = f"{constants.DESC_TAG}{','.join(descs)}"
    ok, _, err = git_ops.run_git('commit', '--allow-empty', '-m', msg)
    if not ok:
        ui.note(f"集成分支描述提交写入失败: {err}", 'warn')
        return False
    ui.note(f"已写入集成分支描述提交: {int_branch}", 'success')
    return True
