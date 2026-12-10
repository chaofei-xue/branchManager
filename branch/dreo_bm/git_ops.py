"""Git 底层操作：执行命令、远端识别、分支查询与同步。"""

import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from dreo_bm import constants, ui


def is_valid_branch_name(name):
    ok, _, _ = run_git('check-ref-format', '--branch', name, capture=True)
    return ok


# ─── Git 基础操作 ────────────────────────────────────────────────

def run_git(*args, capture=True):
    """执行 git 命令，返回 (success, stdout, stderr)"""
    try:
        result = subprocess.run(
            ['git'] + list(args),
            capture_output=capture,
            text=True
        )
        return result.returncode == 0, result.stdout.strip(), result.stderr.strip()
    except FileNotFoundError:
        ui.note("未找到 git 命令，请确认 git 已安装。", 'error')
        sys.exit(1)


def ensure_git_success(ok, err, action):
    """统一处理关键 git 操作失败场景。"""
    if ok:
        return True
    ui.note(f"{action}失败: {err or '未知错误'}", 'error')
    return False


@lru_cache(maxsize=1)
def get_default_remote():
    ok, out, _ = run_git('remote')
    if not ok or not out:
        return 'origin'
    remotes = [line.strip() for line in out.splitlines() if line.strip()]
    return 'origin' if 'origin' in remotes else (remotes[0] if remotes else 'origin')


def has_default_remote():
    remote = get_default_remote()
    ok, _, _ = run_git('remote', 'get-url', remote)
    return ok


def has_origin_remote():
    """兼容参数化脚本的旧调用名。"""
    return has_default_remote()


def offer_push_branch(branch, set_upstream=False, prompt=None):
    if not has_default_remote():
        ui.note(f"未检测到 {get_default_remote()} 远端，已跳过推送。", 'tip')
        return False

    message = prompt or f"是否立即推送 [{branch}] 到远端？"
    if not ui.confirm(message):
        ui.note("已跳过远端推送。", 'warn')
        return False

    with ui.LoadingIndicator(f"正在推送分支 [{branch}] 到远端"):
        remote = get_default_remote()
        if set_upstream:
            ok, _, err = run_git('push', '-u', remote, branch)
        else:
            ok, _, err = run_git('push', remote, branch)

    if ok:
        ui.note(f"已推送到远端: {branch}", 'success')
        return True

    ui.note(f"推送失败: {err}", 'error')
    return False


def check_git_repo():
    ok, _, _ = run_git('rev-parse', '--is-inside-work-tree')
    if not ok:
        ui.note("当前目录不是 git 仓库，请在 git 仓库目录中运行此工具。", 'error')
        sys.exit(1)


def check_rerere():
    """检查 rerere 是否开启，未开启则自动在当前仓库启用。"""
    _, val, _ = run_git('config', '--local', 'rerere.enabled')
    if val != 'true':
        print()
        ui.note("检测到当前仓库未开启 rerere（冲突记忆）功能。", 'tip')
        print("  已为当前仓库自动开启；同一冲突手动解决一次后，后续可自动复用解决方案。")
        ok, _, err = run_git('config', '--local', 'rerere.enabled', 'true')
        if ok:
            ui.note("rerere 已自动开启。", 'success')
        else:
            ui.note(f"自动开启 rerere 失败: {err}", 'warn')


def get_current_branch():
    _, branch, _ = run_git('rev-parse', '--abbrev-ref', 'HEAD')
    return branch


def get_local_branches():
    _, output, _ = run_git('branch', '--format=%(refname:short)')
    return [b.strip() for b in output.splitlines() if b.strip()]


def get_remote_branches():
    if not has_default_remote():
        return []
    ok, output, _ = run_git('branch', '-r', '--format=%(refname:short)')
    if not ok:
        return []

    branches = []
    remote = get_default_remote()
    for line in output.splitlines():
        name = line.strip()
        if not name or name.endswith('/HEAD'):
            continue
        if name.startswith(f'{remote}/'):
            branches.append(name.split('/', 1)[1])
    return branches


def is_managed_feature_branch(branch):
    return bool(constants.MANAGED_BRANCH_PATTERNS['feature'].match(branch))


def is_managed_integration_branch(branch):
    return bool(constants.MANAGED_BRANCH_PATTERNS['integration'].match(branch))


def get_integration_relationships():
    """一次扫描全部追踪提交，构建集成分支与开发分支的双向关系。"""
    _, log, _ = run_git(
        'log', '--all', '-F', f'--grep={constants.MERGE_TAG}', '--pretty=format:%s'
    )
    integration_to_features = {}
    feature_to_integrations = {}
    marker = f"{constants.MERGE_TAG} "
    separator = ' <- '

    for line in log.splitlines():
        if not line.startswith(marker):
            continue
        rest = line[len(marker):]
        if separator not in rest:
            continue
        integration, branch_list = rest.split(separator, 1)
        integration = integration.strip()
        if not integration:
            continue

        features = integration_to_features.setdefault(integration, [])
        for branch in branch_list.split(','):
            branch = branch.strip()
            if not branch:
                continue
            if branch not in features:
                features.append(branch)
            integrations = feature_to_integrations.setdefault(branch, [])
            if integration not in integrations:
                integrations.append(integration)

    return integration_to_features, feature_to_integrations


def get_tracked_integration_branch_names():
    """通过 [DREO-MERGE] 记录识别曾作为集成分支使用的分支名（含自定义命名）。"""
    integration_to_features, _ = get_integration_relationships()
    return set(integration_to_features)


def refresh_remote_refs():
    if not has_default_remote():
        return False
    remote = get_default_remote()
    with ui.LoadingIndicator("正在刷新远端分支信息"):
        ok, _, err = run_git('fetch', remote, '--prune')
    if not ok:
        ui.note(f"拉取远端分支引用失败，继续使用本地缓存的远端信息: {err}", 'warn')
        return False
    return True


def get_remote_version_tags():
    """直接读取远端的「数字.数字.数字」Tag，不看本地 Tag（本地可能有未推送或远端已删除的 Tag）。

    没有远端或查询失败时报错并返回 None，调用方应中止，不能退回本地 Tag。
    """
    if not has_default_remote():
        ui.note("未配置远端仓库，无法确定远端最新版本 Tag。", 'error')
        return None
    remote = get_default_remote()
    with ui.LoadingIndicator("正在读取远端 Tag"):
        ok, out, err = run_git('ls-remote', '--tags', '--refs', remote)
    if not ok:
        ui.note(f"读取远端 Tag 失败: {err or '未知错误'}", 'error')
        return None
    tags = []
    for line in out.splitlines():
        _, _, ref = line.partition('\t')
        ref = ref.strip()
        if not ref.startswith('refs/tags/'):
            continue
        name = ref[len('refs/tags/'):]
        if constants.VERSION_NUMBER_RE.match(name):
            tags.append(name)
    return tags


def latest_version(versions):
    """按数字比较取最大版本号（3.10.0 > 3.9.0）；列表为空时返回空字符串。"""
    return max(versions, key=lambda v: tuple(int(part) for part in v.split('.')), default='')


def has_tag(tag):
    ok, _, _ = run_git('rev-parse', '-q', '--verify', f'refs/tags/{tag}')
    return ok


def has_local_branch(branch):
    return branch in set(get_local_branches())


def has_remote_branch(branch):
    return branch in set(get_remote_branches())


def branch_available(branch):
    return has_local_branch(branch) or has_remote_branch(branch)


def branch_display_name(branch):
    if not has_local_branch(branch) and has_remote_branch(branch):
        return f"{branch}  [远端]"
    return branch


def branch_location_label(branch):
    local = has_local_branch(branch)
    remote = has_remote_branch(branch)
    if local and remote:
        return '本地 + 远端'
    if local:
        return '仅本地'
    if remote:
        return '仅远端'
    return '不存在'


def format_branch_with_location(branch):
    return f"{branch}  [{branch_location_label(branch)}]"


def format_branch_with_sets(branch, local_branches, remote_branches):
    local = branch in local_branches
    remote = branch in remote_branches
    if local and remote:
        label = '本地 + 远端'
    elif local:
        label = '仅本地'
    elif remote:
        label = '仅远端'
    else:
        label = '不存在'
    return f"{branch}  [{label}]"


def branch_source_ref(branch):
    """同步/合并时优先使用远端分支，避免本地分支落后导致漏合并。"""
    remote = get_default_remote()
    return f"{remote}/{branch}" if has_remote_branch(branch) else branch


def sync_local_branch_with_remote(branch):
    """确保本地分支已可用，并在远端存在时尽量同步到远端最新。"""
    if not ensure_local_branch(branch):
        return False

    if not has_remote_branch(branch):
        return True

    current = get_current_branch()
    restore_branch = current != branch
    if restore_branch:
        ok, _, err = run_git('checkout', branch)
        if not ensure_git_success(ok, err, f"切换到 [{branch}]"):
            return False

    remote = get_default_remote()
    with ui.LoadingIndicator(f"正在同步 [{branch}] 到远端最新提交"):
        ok, out, err = run_git('pull', '--ff-only', remote, branch)

    success = True
    if ok:
        ui.note(f"本地分支已同步到远端最新: {branch}", 'success')
    else:
        ui.note(f"同步本地分支 [{branch}] 到远端最新失败: {err or out}", 'error')
        ui.note(f"请先处理本地 [{branch}] 与 {remote}/{branch} 的分叉后再重试。", 'tip')
        success = False

    if restore_branch:
        ok, _, err = run_git('checkout', current)
        if not ensure_git_success(ok, err, f"切回 [{current}]"):
            return False

    return success


def latest_commit_subject(ref):
    ok, output, _ = run_git('log', '-1', '--pretty=format:%s', ref)
    return output.strip() if ok else ''


def branch_counts(prefixes, validator, local_branches=None, remote_branches=None):
    local_s = set(local_branches) if local_branches is not None else set(get_local_branches())
    remote_s = set(remote_branches) if remote_branches is not None else set(get_remote_branches())
    local_m = {b for b in local_s if b.startswith(prefixes) and validator(b)}
    remote_m = {b for b in remote_s if b.startswith(prefixes) and validator(b)}
    return {
        'local': len(local_m),
        'remote': len(remote_m),
        'total': len(local_m | remote_m),
    }


def ensure_local_branch(branch, checkout=False):
    if has_local_branch(branch):
        if checkout:
            ok, _, err = run_git('checkout', branch)
            return ensure_git_success(ok, err, f"切换到 [{branch}]")
        return True

    if not has_remote_branch(branch):
        ui.note(f"未找到分支: {branch}", 'error')
        return False

    remote = get_default_remote()
    if checkout:
        ok, _, err = run_git('checkout', '-b', branch, '--track', f'{remote}/{branch}')
        if ensure_git_success(ok, err, f"从远端创建并切换到 [{branch}]"):
            ui.note(f"已从远端创建本地跟踪分支: {branch}", 'success')
            return True
        return False

    ok, _, err = run_git('branch', '--track', branch, f'{remote}/{branch}')
    if ensure_git_success(ok, err, f"从远端创建本地分支 [{branch}]"):
        ui.note(f"已从远端创建本地跟踪分支: {branch}", 'success')
        return True
    return False


def get_feature_branches():
    branches = {
        b for b in get_local_branches() + get_remote_branches()
        if is_managed_feature_branch(b)
    }
    return sort_branches_by_date(list(branches), limit=len(branches))


def get_integration_branches(local_branches=None, remote_branches=None, tracked_names=None):
    local = set(local_branches) if local_branches is not None else set(get_local_branches())
    remote = set(remote_branches) if remote_branches is not None else set(get_remote_branches())
    all_branches = local | remote
    tracked = set(tracked_names) if tracked_names is not None else get_tracked_integration_branch_names()
    base = 'master' if 'master' in all_branches else ('main' if 'main' in all_branches else None)
    branches = {
        b for b in all_branches
        if (
            is_managed_integration_branch(b)
            or (b in tracked and not is_managed_feature_branch(b) and b != base)
        )
    }
    return sort_branches_by_date(list(branches), limit=len(branches))


def sort_branches_by_date(branches, limit=10):
    """按分支名末尾的 yyyyMMdd 日期倒序排序，最多返回 limit 条"""
    def extract_date(b):
        suffix = b.rsplit('_', 1)[-1]
        return suffix if (len(suffix) == 8 and suffix.isdigit()) else '00000000'
    return sorted(branches, key=extract_date, reverse=True)[:limit]


def get_master_branch():
    branches = set(get_local_branches() + get_remote_branches())
    return 'master' if 'master' in branches else ('main' if 'main' in branches else None)


def is_integration_branch(branch, tracked_names=None):
    if branch.startswith('dev_') or branch.startswith('release_'):
        return True
    if is_managed_feature_branch(branch):
        return False
    tracked = tracked_names if tracked_names is not None else get_tracked_integration_branch_names()
    return branch in tracked


def get_unmerged_files():
    ok, output, _ = run_git('diff', '--name-only', '--diff-filter=U')
    if not ok:
        return []
    return [line.strip() for line in output.splitlines() if line.strip()]


def has_conflict_markers(path):
    try:
        text = Path(path).read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return True
    return any(marker in text for marker in ('<<<<<<<', '=======', '>>>>>>>'))
