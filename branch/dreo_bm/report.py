"""分支处理报告：数据收集与事件整理（渲染见 branch_report_templates）。"""

import re
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from branch_report_templates import render_markdown_report, render_html_report

from dreo_bm import constants, git_ops, ui


# ─── 分支报告 ────────────────────────────────────────────────────

REPORT_TRACKING_RE = re.compile(r"^\[DREO-MERGE\]\s+(\S+)\s+<-\s+(.+)$")
REPORT_MERGE_RE = re.compile(r"^Merge (?:remote-tracking )?branch '(.+?)'(?: into (.+))?$")


def report_parse_merge_subject(subject):
    """解析 git 默认合并提交标题，返回 (来源分支, 目标分支)；不是合并标题时返回 None。

    开发分支按「远端优先」合并时，标题为 Merge remote-tracking branch '<remote>/<branch>'，
    这里去掉远端前缀，让报告里的分支名与本地 / 追踪记录一致。
    合并到 master/main 时 git 默认省略 " into <目标>"，此时目标返回 None，由调用方推断。
    """
    match = REPORT_MERGE_RE.match(subject)
    if not match:
        return None
    source, target = match.groups()
    remote_prefix = f"{git_ops.get_default_remote()}/"
    if subject.startswith("Merge remote-tracking branch ") and source.startswith(remote_prefix):
        source = source[len(remote_prefix):]
    return source, target


def parse_git_iso_datetime(value):
    value = value.strip()
    if value.endswith('Z'):
        value = value[:-1] + '+00:00'
    return datetime.fromisoformat(value)


def report_repo_key():
    return str(Path.cwd())


@lru_cache(maxsize=None)
def report_branch_sets(repo_key):
    local = tuple(sorted(git_ops.get_local_branches()))
    remote = tuple(sorted(git_ops.get_remote_branches()))
    return set(local), set(remote)


@lru_cache(maxsize=None)
def report_branch_head_map(repo_key):
    branch_map = {}
    local_branches, remote_branches = report_branch_sets(repo_key)
    all_branches = sorted(local_branches | remote_branches)
    remote = git_ops.get_default_remote()
    for branch in all_branches:
        ref = branch if branch in local_branches else f'{remote}/{branch}'
        ok, output, _ = git_ops.run_git('rev-parse', ref)
        if ok:
            branch_map[branch] = output.strip()
    return branch_map


def report_read_commits(*log_args):
    ok, output, err = git_ops.run_git(
        'log',
        *log_args,
        '--pretty=format:%H%x1f%ad%x1f%s',
        '--date=iso-strict',
    )
    if not ok:
        raise RuntimeError(f"读取 git 日志失败: {err or output}")

    commits = []
    for line in output.splitlines():
        parts = line.split('\x1f', 2)
        if len(parts) != 3:
            continue
        sha, timestamp, subject = parts
        commits.append({
            'sha': sha,
            'timestamp': parse_git_iso_datetime(timestamp),
            'subject': subject,
        })
    return commits


def report_read_commits_with_parents(*log_args):
    ok, output, err = git_ops.run_git(
        'log',
        *log_args,
        '--pretty=format:%H%x1f%P%x1f%ad%x1f%s',
        '--date=iso-strict',
    )
    if not ok:
        raise RuntimeError(f"读取 git 日志失败: {err or output}")

    commits = []
    for line in output.splitlines():
        parts = line.split('\x1f', 3)
        if len(parts) != 4:
            continue
        sha, parents_text, timestamp, subject = parts
        commits.append({
            'sha': sha,
            'parents': [item for item in parents_text.split() if item],
            'timestamp': parse_git_iso_datetime(timestamp),
            'subject': subject,
        })
    return commits


def report_ref_name(branch):
    local_branches, remote_branches = report_branch_sets(report_repo_key())
    if branch in local_branches:
        return branch
    if branch in remote_branches:
        remote = git_ops.get_default_remote()
        return f'{remote}/{branch}'
    return branch


def report_has_ref(branch):
    local_branches, remote_branches = report_branch_sets(report_repo_key())
    return branch in local_branches or branch in remote_branches


def report_normalize_creation_source(branch, base, source):
    if not source:
        return None
    source = source.strip()
    if source == 'HEAD':
        return 'HEAD'
    remote = git_ops.get_default_remote()
    if source.startswith(f'{remote}/'):
        source = source.split('/', 1)[1]
    if source == branch:
        return None
    return source


def report_resolve_creation_source_from_sha(branch, base, sha):
    branch_heads = report_branch_head_map(report_repo_key())
    candidates = []
    for candidate, head_sha in branch_heads.items():
        if candidate == branch:
            continue
        if head_sha.startswith(sha):
            candidates.append(candidate)
    if not candidates:
        return base
    if len(candidates) == 1:
        return candidates[0]
    if base in candidates:
        return base
    return candidates[0]


@lru_cache(maxsize=None)
def _report_branch_source(repo_key, branch, base):
    entry = _report_branch_creation_reflog(repo_key, branch)
    if not entry:
        return None, None
    source = report_normalize_creation_source(branch, base, entry.get('source'))
    if source == 'HEAD':
        source = report_resolve_creation_source_from_sha(branch, base, entry['sha'])
    return source, entry


def report_branch_source(branch, base):
    return _report_branch_source(report_repo_key(), branch, base)


def report_unique_commits_from_source(source, base, branch):
    if not report_has_ref(branch):
        return []
    compare_base = source or base
    return report_first_unique_commits(compare_base, branch)


def report_first_unique_commits(base, branch):
    if not report_has_ref(base) or not report_has_ref(branch):
        return []
    return report_read_commits('--reverse', '--no-merges', f'{report_ref_name(base)}..{report_ref_name(branch)}')


def report_base_first_parent_commits(base):
    return report_read_commits('--reverse', '--first-parent', '--no-merges', base)


def report_base_first_parent_merge_shas(base):
    """主干第一父链上的合并提交；标题省略目标分支时，用于判断是否合入了主干。"""
    return {
        commit['sha']
        for commit in report_read_commits('--first-parent', '--merges', report_ref_name(base))
    }


def report_merge_commits():
    return report_read_commits('--reverse', '--merges', '--all')


def report_tracking_commits():
    return [
        commit for commit in report_read_commits('--reverse', '--all')
        if REPORT_TRACKING_RE.match(commit['subject'])
    ]


def report_merge_base(base, branch):
    if not report_has_ref(base) or not report_has_ref(branch):
        return None
    ok, output, _ = git_ops.run_git('merge-base', report_ref_name(base), report_ref_name(branch))
    return output.strip() if ok and output.strip() else None


def report_commit_descends_from(start_sha, commit_sha):
    if not start_sha or commit_sha == start_sha:
        return True
    ok, _, _ = git_ops.run_git('merge-base', '--is-ancestor', start_sha, commit_sha)
    return ok


def report_sha_matches_branch_line(base, sha):
    base_ref = report_ref_name(base)
    return report_commit_descends_from(sha, base_ref) or report_commit_descends_from(base_ref, sha)


def report_start_commit(base, branches):
    candidate_bases = []
    for branch in branches:
        if branch == base:
            continue
        merge_base = report_merge_base(base, branch)
        if merge_base:
            candidate_bases.append(merge_base)

    if not candidate_bases:
        return None

    for commit in report_base_first_parent_commits(base):
        if commit['sha'] in candidate_bases:
            return commit
    return None


def report_commit_by_sha(sha):
    commits = report_read_commits(sha, '--max-count=1')
    return commits[0] if commits else None


@lru_cache(maxsize=None)
def _report_branch_creation_reflog(repo_key, branch):
    ok, output, err = git_ops.run_git('reflog', 'show', '--date=iso-strict', branch)
    if not ok:
        return None

    entries = []
    for line in output.splitlines():
        match = re.match(r'^([0-9a-f]+)\s+.+@\{(.+?)\}:\s+(.+)$', line)
        if not match:
            continue
        sha, timestamp_text, action = match.groups()
        source = None
        action_match = re.match(r'^branch: Created from (.+)$', action)
        if action_match:
            source = action_match.group(1).strip()
        entries.append({
            'sha': sha,
            'timestamp': parse_git_iso_datetime(timestamp_text),
            'action': action,
            'source': source,
        })

    for entry in reversed(entries):
        if entry['action'].startswith('branch: Created from'):
            return entry
    return entries[-1] if entries else None


def report_branch_creation_reflog(branch):
    return _report_branch_creation_reflog(report_repo_key(), branch)


def report_current_branch_merge_commits(current, start_sha):
    revision = f'{start_sha}..{current}' if start_sha else current
    return report_read_commits_with_parents('--reverse', '--merges', '--first-parent', revision)


def report_current_branch_no_merge_commits(current, start_sha):
    revision = f'{start_sha}..{current}' if start_sha else current
    return report_read_commits('--reverse', '--first-parent', '--no-merges', revision)


def report_resolve_parent_source(base, current, parent_sha):
    if report_sha_matches_branch_line(base, parent_sha):
        return base

    candidates = []
    for branch, head_sha in report_branch_head_map(report_repo_key()).items():
        if branch in (base, current):
            continue
        if head_sha == parent_sha:
            candidates.append(branch)
    return candidates[0] if candidates else None


def report_tracking_commits_for_branch(branch, start_sha=None):
    if branch and not git_ops.is_integration_branch(branch):
        return []

    revision = f'{start_sha}..{branch}' if start_sha else branch
    ok, output, err = git_ops.run_git(
        'log',
        '--reverse',
        revision,
        '-F',
        f'--grep={constants.MERGE_TAG}',
        '--pretty=format:%H%x1f%ad%x1f%s',
        '--date=iso-strict',
    )
    if not ok:
        raise RuntimeError(f"读取分支追踪提交失败: {err or output}")

    results = []
    for line in output.splitlines():
        parts = line.split('\x1f', 2)
        if len(parts) != 3:
            continue
        sha, timestamp, subject = parts
        if REPORT_TRACKING_RE.match(subject):
            results.append({
                'sha': sha,
                'timestamp': parse_git_iso_datetime(timestamp),
                'subject': subject,
            })
    return results


def collect_report_events():
    base = git_ops.get_master_branch() or git_ops.get_current_branch()
    current = git_ops.get_current_branch()
    branches = git_ops.get_local_branches()

    if current != base:
        current_source, create_entry = report_branch_source(current, base)
        current_compare_base = current_source or base
        start_sha = report_merge_base(current_compare_base, current)
        start_commit = report_commit_by_sha(start_sha) if start_sha else None
        events = []
        seen = set()
        merged_sources = []
        tracked_sources = []
        tracked_source_events = {}
        has_current_create_event = False

        if create_entry or start_commit:
            if create_entry:
                create_timestamp = create_entry['timestamp']
                create_sha = create_entry['sha']
            else:
                create_timestamp = start_commit['timestamp']
                create_sha = start_commit['sha']
            if create_entry and current_source:
                events.append({
                    'timestamp': create_timestamp,
                    'sha': create_sha,
                    'kind': 'create_branch',
                    'description': f"从 {current_source} 拉出 {current}",
                    'branch': current,
                    'source': current_source,
                    'target': current,
                })
                has_current_create_event = True
            if start_commit:
                seen.add(('current', start_commit['sha']))

        current_commits = report_current_branch_no_merge_commits(current, start_sha)
        for index, commit in enumerate(current_commits):
            if REPORT_TRACKING_RE.match(commit['subject']):
                continue
            key = ('current', commit['sha'])
            if key in seen:
                continue
            seen.add(key)
            if not has_current_create_event and index == 0:
                description = f"从 {current_compare_base} 拉出 {current}，并提交 {commit['subject']}"
                source_branch = current_compare_base
            else:
                description = f"{current} 提交 {commit['subject']}"
                source_branch = ''
            events.append({
                'timestamp': commit['timestamp'],
                'sha': commit['sha'],
                'kind': 'branch_commit',
                'description': description,
                'branch': current,
                'source': source_branch,
                'target': current if source_branch else '',
            })

        for commit in report_current_branch_merge_commits(current, start_sha):
            parsed = report_parse_merge_subject(commit['subject'])
            if parsed:
                source, target = parsed
                target = target or current
                if target != current:
                    continue
            else:
                if len(commit.get('parents', [])) < 2:
                    continue
                source = report_resolve_parent_source(base, current, commit['parents'][1])
                target = current
                if not source:
                    continue
            merged_sources.append(source)
            events.append({
                'timestamp': commit['timestamp'],
                'sha': commit['sha'],
                'kind': 'merge',
                'description': f"将 {source} 合入 {target}",
                'branch': '',
                'source': source,
                'target': target,
            })

        tracking_commits = report_tracking_commits_for_branch(current, start_sha)
        for commit in tracking_commits:
            match = REPORT_TRACKING_RE.match(commit['subject'])
            if not match:
                continue
            target, sources = match.groups()
            for source in [item.strip() for item in sources.split(',') if item.strip()]:
                if source not in tracked_sources:
                    tracked_sources.append(source)
                tracked_source_events.setdefault(source, {
                    'timestamp': commit['timestamp'],
                    'sha': commit['sha'],
                    'target': target,
                })

        source_branches = []
        for branch in merged_sources + tracked_sources:
            if branch not in source_branches and branch not in (base, current):
                source_branches.append(branch)

        for branch in source_branches:
            branch_source, branch_create_entry = report_branch_source(branch, base)
            branch_compare_base = branch_source or base
            unique_commits = report_unique_commits_from_source(branch_source, base, branch)
            for index, commit in enumerate(unique_commits):
                key = ('branch', branch, commit['sha'])
                if key in seen:
                    continue
                seen.add(key)
                desc = (
                    f"从 {branch_compare_base} 拉出 {branch}，并提交 {commit['subject']}"
                    if index == 0 else
                    f"{branch} 提交 {commit['subject']}"
                )
                events.append({
                    'timestamp': commit['timestamp'],
                    'sha': commit['sha'],
                    'kind': 'branch_commit',
                    'description': desc,
                    'branch': branch,
                    'source': branch_compare_base if index == 0 else '',
                    'target': branch if index == 0 else '',
                })

            if not unique_commits:
                merge_base_sha = report_merge_base(branch_compare_base, branch)
                base_commit = report_commit_by_sha(merge_base_sha) if merge_base_sha else None
                if branch_create_entry or base_commit:
                    events.append({
                        'timestamp': branch_create_entry['timestamp'] if branch_create_entry else base_commit['timestamp'],
                        'sha': branch_create_entry['sha'] if branch_create_entry else base_commit['sha'],
                        'kind': 'create_branch',
                        'description': f"从 {branch_compare_base} 拉出 {branch}",
                        'branch': branch,
                        'source': branch_compare_base,
                        'target': branch,
                    })
                if branch in tracked_source_events and branch not in merged_sources:
                    skip_info = tracked_source_events[branch]
                    events.append({
                        'timestamp': skip_info['timestamp'],
                        'sha': skip_info['sha'],
                        'kind': 'skip_merge',
                        'description': f"{branch} 与 {skip_info['target']} 一致，跳过合并",
                        'branch': '',
                        'source': branch,
                        'target': skip_info['target'],
                    })

        for commit in tracking_commits:
            match = REPORT_TRACKING_RE.match(commit['subject'])
            if not match:
                continue
            target, sources = match.groups()
            events.append({
                'timestamp': commit['timestamp'],
                'sha': commit['sha'],
                'kind': 'tracking',
                'description': f"写入追踪提交 {commit['subject']}",
                'branch': '',
                'source': sources,
                'target': target,
            })

        first_merge_time = None
        for event in events:
            if event['kind'] == 'merge':
                first_merge_time = event['timestamp']
                break
        if first_merge_time:
            for event in events:
                if event['kind'] == 'create_branch' and event['branch'] == current and event['timestamp'] >= first_merge_time:
                    event['timestamp'] = first_merge_time - timedelta(seconds=1)

        events.sort(key=lambda item: (item['timestamp'], item['sha'], item['kind']))
        return events

    start_commit = report_start_commit(base, branches)
    start_sha = start_commit['sha'] if start_commit else None
    seen = set()
    events = []

    if start_commit:
        key = ('base', start_commit['sha'])
        seen.add(key)
        events.append({
            'timestamp': start_commit['timestamp'],
            'sha': start_commit['sha'],
            'kind': 'base_commit',
            'description': f"{base} 提交 {start_commit['subject']}",
            'branch': base,
            'source': '',
            'target': '',
        })

    for commit in report_base_first_parent_commits(base):
        if start_sha and not report_commit_descends_from(start_sha, commit['sha']):
            continue
        key = ('base', commit['sha'])
        if key in seen:
            continue
        seen.add(key)
        events.append({
            'timestamp': commit['timestamp'],
            'sha': commit['sha'],
            'kind': 'base_commit',
            'description': f"{base} 提交 {commit['subject']}",
            'branch': base,
            'source': '',
            'target': '',
        })

    for branch in branches:
        if branch == base or git_ops.is_integration_branch(branch):
            continue
        branch_source, _ = report_branch_source(branch, base)
        branch_compare_base = branch_source or base
        for index, commit in enumerate(report_unique_commits_from_source(branch_source, base, branch)):
            if start_sha and not report_commit_descends_from(start_sha, commit['sha']):
                continue
            key = ('branch', branch, commit['sha'])
            if key in seen:
                continue
            seen.add(key)
            desc = (
                f"从 {branch_compare_base} 拉出 {branch}，并提交 {commit['subject']}"
                if index == 0 else
                f"{branch} 提交 {commit['subject']}"
            )
            events.append({
                'timestamp': commit['timestamp'],
                'sha': commit['sha'],
                'kind': 'branch_commit',
                'description': desc,
                'branch': branch,
                'source': branch_compare_base if index == 0 else '',
                'target': branch if index == 0 else '',
            })

    base_merge_shas = None
    for commit in report_merge_commits():
        if start_sha and not report_commit_descends_from(start_sha, commit['sha']):
            continue
        parsed = report_parse_merge_subject(commit['subject'])
        if not parsed:
            continue
        source, target = parsed
        if target is None:
            if base_merge_shas is None:
                base_merge_shas = report_base_first_parent_merge_shas(base)
            if commit['sha'] not in base_merge_shas:
                continue
            target = base
        events.append({
            'timestamp': commit['timestamp'],
            'sha': commit['sha'],
            'kind': 'merge',
            'description': f"将 {source} 合入 {target}",
            'branch': '',
            'source': source,
            'target': target,
        })

    for commit in report_tracking_commits():
        if start_sha and not report_commit_descends_from(start_sha, commit['sha']):
            continue
        match = REPORT_TRACKING_RE.match(commit['subject'])
        if not match:
            continue
        target, sources = match.groups()
        events.append({
            'timestamp': commit['timestamp'],
            'sha': commit['sha'],
            'kind': 'tracking',
            'description': f"写入追踪提交 {commit['subject']}",
            'branch': '',
            'source': sources,
            'target': target,
        })

    events.sort(key=lambda item: (item['timestamp'], item['sha'], item['kind']))
    return events


def build_branch_report_markdown():
    repo = Path.cwd().resolve()
    base = git_ops.get_master_branch() or git_ops.get_current_branch()
    current = git_ops.get_current_branch()
    events = collect_report_events()
    branches = report_branch_order(base, git_ops.get_local_branches(), events, current=current)
    start_sha = report_merge_base(base, current) if current != base else None
    generated_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    tracking_commits = report_tracking_commits_for_branch(current, start_sha) if current != base else report_tracking_commits()

    return render_markdown_report(
        repo=repo,
        generated_at=generated_at,
        base=base,
        current=current,
        branches=branches,
        events=events,
        tracking_commits=tracking_commits,
    )


def report_branch_order(base, branches, events, current=None):
    if current and current != base:
        names = {base, current}
    else:
        names = set(branches)
    for event in events:
        if event['branch']:
            names.add(event['branch'])
        if event['source']:
            for item in str(event['source']).split(','):
                item = item.strip()
                if item:
                    names.add(item)
        if event['target']:
            names.add(event['target'])

    ordered = []
    if base in names:
        ordered.append(base)
        names.remove(base)

    groups = [
        sorted([b for b in names if b.startswith(('feature_', 'bugfix_'))]),
        git_ops.sort_branches_by_date([b for b in names if b.startswith(('dev_', 'release_'))], limit=len(names)),
        sorted([b for b in names if b not in ordered and not b.startswith(('feature_', 'bugfix_', 'dev_', 'release_'))]),
    ]
    for group in groups:
        for branch in group:
            if branch not in ordered:
                ordered.append(branch)
    return ordered


def build_branch_report_html():
    repo = Path.cwd().resolve()
    base = git_ops.get_master_branch() or git_ops.get_current_branch()
    current = git_ops.get_current_branch()
    events = collect_report_events()
    branches = report_branch_order(base, git_ops.get_local_branches(), events, current=current)
    start_sha = report_merge_base(base, current) if current != base else None
    generated_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    feature_counts = git_ops.branch_counts(('feature_', 'bugfix_'), git_ops.is_managed_feature_branch)
    integration_counts = git_ops.branch_counts(('dev_', 'release_'), git_ops.is_managed_integration_branch)
    tracking_commits = report_tracking_commits_for_branch(current, start_sha) if current != base else report_tracking_commits()

    return render_html_report(
        repo=repo,
        generated_at=generated_at,
        base=base,
        current=current,
        branches=branches,
        events=events,
        tracking_commits=tracking_commits,
        feature_counts=feature_counts,
        integration_counts=integration_counts,
        all_tracking_count=len(report_tracking_commits()),
    )


def build_branch_report():
    return build_branch_report_markdown()


def clear_report_cache():
    report_branch_sets.cache_clear()
    report_branch_head_map.cache_clear()
    _report_branch_source.cache_clear()
    _report_branch_creation_reflog.cache_clear()


def generate_branch_report(output_path=None):
    clear_report_cache()
    output = Path(output_path) if output_path else Path.cwd() / 'branch_merge_report.md'
    if output.suffix.lower() == '.html':
        content = build_branch_report_html()
    else:
        content = build_branch_report_markdown()
    output.write_text(content, encoding='utf-8')
    return output.resolve()


def generate_branch_report_menu():
    ui.header("生成分支处理报告")
    ui.note("将根据当前仓库的提交历史、merge 记录和追踪提交生成报告。", 'info')
    html_output = generate_branch_report(Path.cwd() / 'branch_merge_report.html')
    md_output = generate_branch_report(Path.cwd() / 'branch_merge_report.md')
    ui.section_heading("报告文件")
    ui.note(f"HTML 报告已生成: {ui.terminal_link(html_output)}", 'success')
    ui.note(f"Markdown 报告已生成: {ui.terminal_link(md_output)}", 'success')
    ui.note("HTML 报告包含可视化时间线和分支流转图，建议优先查看。", 'tip')
