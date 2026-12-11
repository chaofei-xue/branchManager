"""安装元信息与脚本自更新。"""

import json
import subprocess
import sys
from pathlib import Path

from dreo_bm import app_version, ui


INSTALL_METADATA_FILE = "dreo_branch_manager_meta.json"
# 入口脚本位于包的上一级目录；元信息文件与安装器都以它为基准定位。
ENTRY_SCRIPT = Path(__file__).resolve().parent.parent / "dreo_branch_manager.py"


def install_metadata_path():
    return ENTRY_SCRIPT.with_name(INSTALL_METADATA_FILE)


def load_install_metadata():
    path = install_metadata_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {}


def current_version_label():
    metadata = load_install_metadata()
    version = str(metadata.get('source_version') or '').strip()
    return version or app_version.APP_VERSION


def run_git_in_repo(repo, *args):
    result = subprocess.run(
        ['git', *args],
        cwd=repo,
        text=True,
        capture_output=True,
    )
    return result.returncode == 0, result.stdout.strip(), result.stderr.strip()


def git_output_in_repo(repo, *args):
    ok, out, _ = run_git_in_repo(repo, *args)
    return out if ok else ''


def resolve_script_update_source():
    current_script = ENTRY_SCRIPT
    candidates = []
    metadata = load_install_metadata()
    if metadata:
        candidates.append({
            'repo': metadata.get('source_repo', ''),
            'branch': metadata.get('source_repo_branch', ''),
            'remote_name': metadata.get('source_remote_name', ''),
            'source_script': metadata.get('source_script', ''),
            'install_script': metadata.get('source_install_script', ''),
        })

    local_install = current_script.with_name('dreo_branch_install.py')
    local_repo = git_output_in_repo(current_script.parent, 'rev-parse', '--show-toplevel')
    if local_install.exists() and local_repo:
        candidates.append({
            'repo': local_repo,
            'branch': git_output_in_repo(current_script.parent, 'rev-parse', '--abbrev-ref', 'HEAD'),
            'remote_name': 'origin' if git_output_in_repo(current_script.parent, 'remote', 'get-url', 'origin') else '',
            'source_script': str(current_script),
            'install_script': str(local_install),
        })

    for item in candidates:
        repo = Path(str(item.get('repo') or '')).expanduser()
        source_script = Path(str(item.get('source_script') or '')).expanduser()
        install_script = Path(str(item.get('install_script') or '')).expanduser()
        if repo.is_dir() and source_script.is_file() and install_script.is_file():
            return {
                'repo': repo,
                'branch': str(item.get('branch') or '').strip(),
                'remote_name': str(item.get('remote_name') or '').strip(),
                'source_script': source_script,
                'install_script': install_script,
            }
    return None


def update_script_menu():
    ui.header("更新脚本")
    source = resolve_script_update_source()
    if not source:
        ui.note("未找到脚本源码仓库信息，无法自动更新。请先重新执行安装器。", 'error')
        return False

    repo = source['repo']
    branch = source['branch']
    remote_name = source['remote_name']
    source_script = source['source_script']
    install_script = source['install_script']

    if not branch or branch == 'HEAD':
        ui.note("源码仓库当前不在可更新的本地分支上，无法自动更新。", 'error')
        return False
    if not remote_name:
        ui.note("源码仓库未配置可用远端，无法自动更新。", 'error')
        return False

    ui.section_heading("更新来源")
    print(f"    {ui.muted('源码仓库:')} {repo}")
    print(f"    {ui.muted('更新分支:')} {ui.branch_badge(branch)}")
    with ui.LoadingIndicator("正在从脚本仓库拉取最新代码"):
        ok, _, err = run_git_in_repo(repo, 'fetch', remote_name)
        if not ok:
            ui.note(f"拉取远端信息失败: {err}", 'error')
            return False
        ok, _, err = run_git_in_repo(repo, 'pull', '--ff-only', remote_name, branch)
        if not ok:
            ui.note(f"更新源码仓库失败: {err}", 'error')
            return False

    with ui.LoadingIndicator("正在更新已安装脚本"):
        result = subprocess.run(
            [sys.executable, str(install_script), '--action', 'update', '--source', str(source_script)],
            text=True,
            capture_output=True,
        )
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode != 0:
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        ui.note("安装器更新失败。", 'error')
        return False

    ui.note(f"当前版本: {current_version_label()}", 'success')
    ui.note("脚本已更新，重新启动后可使用新版本。", 'tip')
    return True
