"""终端 UI：着色、提示、输入、分页选择、确认。"""

import atexit
import codecs
import os
import re
import shutil
import sys
import threading
import unicodedata
from pathlib import Path


try:
    import termios
    import tty
except ImportError:  # pragma: no cover
    termios = None
    tty = None


def _restore_tty():
    if termios and tty and sys.stdin.isatty():
        os.system('stty sane 2>/dev/null')


atexit.register(_restore_tty)


USE_COLOR = sys.stdout.isatty() and os.environ.get('TERM', '') != 'dumb'
PAGE_SIZE = 20

UI = {
    'app': '🌿',
    'section': '🧭',
    'menu': '📚',
    'current_branch': '📍',
    'feature_branch': '🌱',
    'integration_branch': '🧩',
    'create_feature': '🌱',
    'create_integration': '🧩',
    'sync': '🔄',
    'merge': '🔀',
    'release': '🚀',
    'delete': '🧹',
    'conflict': '🚧',
    'type': '🔖',
    'select': '🎯',
    'status': '📊',
    'records': '📋',
    'report': '📝',
    'pinned': '📌',
    'build': '🏗️',
    'checkout': '🔄',
    'skip': '⏭️',
    'back': '↩️',
    'interrupt': '🛑',
}

_ANSI_RE = re.compile(r'\033\[[0-9;]*m')


def paint(text, *codes):
    if not USE_COLOR or not codes:
        return text
    return f"\033[{';'.join(codes)}m{text}\033[0m"


def accent(text):
    return paint(text, '1', '36')


def muted(text):
    return paint(text, '2')


def icon_slot(icon, color='36', width=2):
    padding = ' ' * max(0, width - display_width(icon))
    return f"{paint(icon, color)}{padding}"


def terminal_link(path, label=None):
    try:
        target = Path(path).resolve().as_uri()
    except ValueError:
        return str(path)

    text = label or str(path)
    if not sys.stdout.isatty():
        return str(path)
    hyperlink = f"\033]8;;{target}\033\\{text}\033]8;;\033\\"
    return paint(hyperlink, '4', '34')


def note(message, level='info'):
    styles = {
        'info': ('🔹', '36'),
        'success': ('✅', '32'),
        'warn': ('🚧', '33'),
        'error': ('🚫', '31'),
        'tip': ('💡', '35'),
    }
    icon, color = styles.get(level, styles['info'])
    print(f"  {icon_slot(icon, color)} {message}")


def print_list(items, icon='•'):
    for item in items:
        print(f"    {icon} {item}")


class LoadingIndicator:
    def __init__(self, message, frames=None, interval=0.12):
        self.message = message
        self.frames = frames or ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏']
        self.interval = interval
        self.enabled = sys.stdout.isatty()
        self._stop = threading.Event()
        self._thread = None
        self._width = 0

    def _render(self):
        index = 0
        while not self._stop.is_set():
            line = f"  {self.frames[index % len(self.frames)]} {self.message}"
            self._width = max(self._width, display_width(line))
            print(f"\r{line}", end='', flush=True)
            index += 1
            if self._stop.wait(self.interval):
                break

    def __enter__(self):
        if self.enabled:
            self._thread = threading.Thread(target=self._render, daemon=True)
            self._thread.start()
        else:
            print(f"  {icon_slot(UI['sync'], '36')} {self.message}...")
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.enabled:
            self._stop.set()
            if self._thread:
                self._thread.join(timeout=0.3)
            clear = ' ' * max(self._width, display_width(self.message) + 4)
            print(f"\r{clear}\r", end='', flush=True)
        return False


def summary_block(title, rows):
    print()
    sep()
    print(f"  {accent(UI['status'] + ' ' + title)}")
    for icon, text in rows:
        print(f"  {icon} {text}")


def branch_badge(branch):
    return paint(branch, '1', '37')


def display_width(text):
    text = _ANSI_RE.sub('', text)
    width = 0
    for char in text:
        if char == '\n':
            width = 0
            continue
        if char == '\t':
            width += 4
            continue
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1
    return width


def wrapped_line_count(text):
    columns = max(shutil.get_terminal_size(fallback=(80, 24)).columns, 20)
    width = max(display_width(text), 1)
    return max((width - 1) // columns + 1, 1)


def clear_screen():
    if sys.stdin.isatty() and sys.stdout.isatty():
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()


def read_input(prompt, prefix='> ', redraw=False, echo_label=None):
    if prompt:
        print(f"\n  {prompt}")
    raw = input(f"  {prefix}")
    value = raw.strip()
    if sys.stdin.isatty() and sys.stdout.isatty():
        # 某些终端/输入法组合在编辑中文或特殊字符时会留下错误回显，
        # 这里按实际显示宽度回退并清理所有被输入内容占用的物理行后再重绘。
        rows = wrapped_line_count(f"  {prefix}{raw}")
        for _ in range(rows):
            sys.stdout.write("\033[1A\r\033[2K")
        sys.stdout.write(f"  {prefix}{value}\n")
        sys.stdout.flush()
        if redraw:
            clear_screen()
            if echo_label:
                note(f"{echo_label}: {value or '（空）'}", 'info')
    return value


# raw 模式下误读的字节可推回，供后续 stdin 读取复用
_stdin_pushback = bytearray()


def _stdin_read(fd, n=1):
    if _stdin_pushback:
        take = min(n, len(_stdin_pushback))
        data = bytes(_stdin_pushback[:take])
        del _stdin_pushback[:take]
        if take == n:
            return data
        rest = os.read(fd, n - take)
        return data + (rest or b'')
    return os.read(fd, n)


def _drain_escape_sequence(fd):
    """读取并丢弃 ESC 后续字节，非阻塞方式避免挂起。"""
    import select as _select
    for _ in range(8):
        ready, _, _ = _select.select([fd], [], [], 0.05)
        if not ready:
            break
        _stdin_read(fd, 1)


def _drain_crlf_newline(fd):
    """raw 模式下回车可能是 \\r\\n：消费 \\r 后丢弃紧随的 \\n。

    部分终端（Windows 风格 CRLF、部分 IDE/远程终端）会在一次回车时发送两个字节。
    若不丢弃残留 \\n，下一次输入会立刻读到空行，表现为“需要按两次回车”。
    """
    import select as _select
    if _stdin_pushback:
        if _stdin_pushback[0:1] == b'\n':
            del _stdin_pushback[0]
        return
    ready, _, _ = _select.select([fd], [], [], 0.05)
    if not ready:
        return
    nxt = _stdin_read(fd, 1)
    if nxt and nxt != b'\n':
        _stdin_pushback.extend(nxt)


def read_text_input(prompt, prefix='> '):
    print(f"\n  {prompt}")
    if not (sys.stdin.isatty() and sys.stdout.isatty() and termios and tty):
        return input(f"  {prefix}").strip()

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    decoder = codecs.getincrementaldecoder('utf-8')()
    chars = []

    def render():
        sys.stdout.write("\r\033[2K")
        sys.stdout.write(f"  {prefix}{''.join(chars)}")
        sys.stdout.flush()

    try:
        tty.setraw(fd)
        render()
        while True:
            chunk = _stdin_read(fd, 1)
            if not chunk:
                break
            if chunk in (b'\r', b'\n'):
                if chunk == b'\r':
                    _drain_crlf_newline(fd)
                break
            if chunk == b'\x03':
                raise KeyboardInterrupt
            if chunk in (b'\x7f', b'\b'):
                if chars:
                    chars.pop()
                    render()
                continue
            if chunk == b'\x1b':
                _drain_escape_sequence(fd)
                continue

            text = decoder.decode(chunk, final=False)
            if text:
                chars.append(text)
                render()
        sys.stdout.write("\n")
        sys.stdout.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    return ''.join(chars).strip()


def read_menu_input(prompt="", prefix='> '):
    if prompt:
        print(f"\n  {prompt}")
    if not (sys.stdin.isatty() and sys.stdout.isatty() and termios and tty):
        return input(f"  {prefix}").strip()

    import select as _select

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    decoder = codecs.getincrementaldecoder('utf-8')()
    chars = []

    def render():
        sys.stdout.write("\r\033[2K")
        sys.stdout.write(f"  {prefix}{''.join(chars)}")
        sys.stdout.flush()

    try:
        tty.setraw(fd)
        render()
        while True:
            chunk = _stdin_read(fd, 1)
            if not chunk:
                break
            if chunk in (b'\r', b'\n'):
                if chunk == b'\r':
                    _drain_crlf_newline(fd)
                sys.stdout.write("\n")
                sys.stdout.flush()
                return ''.join(chars).strip()
            if chunk == b'\x03':
                raise KeyboardInterrupt
            if chunk in (b'\x7f', b'\b'):
                if chars:
                    chars.pop()
                    render()
                continue
            if chunk == b'\x1b':
                ready, _, _ = _select.select([fd], [], [], 0.05)
                if ready or _stdin_pushback:
                    seq = _stdin_read(fd, 1)
                    if seq == b'[':
                        ready2, _, _ = _select.select([fd], [], [], 0.05)
                        if ready2 or _stdin_pushback:
                            code = _stdin_read(fd, 1)
                            sys.stdout.write("\r\033[2K\n")
                            sys.stdout.flush()
                            if code == b'A':
                                return '__UP__'
                            if code == b'B':
                                return '__DOWN__'
                    _drain_escape_sequence(fd)
                render()
                continue

            text = decoder.decode(chunk, final=False)
            if text:
                chars.append(text)
                render()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    return ''.join(chars).strip()


# ─── 终端 UI 工具 ─────────────────────────────────────────────────

def sep(char='─', width=72):
    print(muted(char * width))


def header(title, icon=None, subtitle=None):
    icon = icon or UI['section']
    print()
    print(f"  {accent(f'{icon}  {title}')}")
    sep('━')
    if subtitle:
        print(f"  {subtitle}")
        sep()


def page_window(options, page, page_size=PAGE_SIZE):
    total_pages = max((len(options) - 1) // page_size + 1, 1)
    page = max(0, min(page, total_pages - 1))
    start = page * page_size
    end = min(start + page_size, len(options))
    return page, total_pages, start, end, options[start:end]


def select_one(options, prompt="请选择"):
    """单选，返回 0-based 索引；输入 0 返回 None（返回上一级）"""
    if not options:
        note("没有可选项。", 'warn')
        return None

    page = 0
    while True:
        page, total_pages, start, end, window = page_window(options, page)
        for i, opt in enumerate(window, start + 1):
            print(f"  {accent(f'{i:>2}.')} {opt}")
        print(f"  {muted(' 0.')} 返回上一级")
        if len(options) > PAGE_SIZE:
            print(f"  {muted(f' 当前第 {page + 1}/{total_pages} 页，方向键上/下翻页；输入编号后回车确认')}")

        raw = read_menu_input(f"{prompt} [0-{len(options)}]", prefix='> ') if len(options) > PAGE_SIZE else read_input(f"{prompt} [0-{len(options)}]", prefix='> ')
        if raw == '0':
            return None
        if raw == '__DOWN__':
            page = 0 if page + 1 >= total_pages else page + 1
            continue
        if raw == '__UP__':
            page = total_pages - 1 if page == 0 else page - 1
            continue
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw) - 1
        note(f"无效输入，请输入 0 到 {len(options)} 之间的数字。", 'warn')


def select_many(options, prompt="请选择（多个用逗号分隔，all=全选，0=返回）", auto_confirm_single=False):
    """多选，返回 0-based 索引列表；输入 0 返回 None（返回上一级）。

    输入合法编号后一次回车即确认（短/长列表行为一致）。
    跨页多选请用逗号分隔绝对编号（如 1,21）或 all。
    auto_confirm_single 保留兼容旧调用，行为与默认一致。
    """
    if not options:
        note("没有可选项。", 'warn')
        return None

    page = 0
    while True:
        page, total_pages, start, end, window = page_window(options, page)
        for i, opt in enumerate(window, start + 1):
            print(f"  {accent(f'{i:>2}.')} {opt}")
        print(f"\n  {icon_slot(UI['menu'], '36')} {prompt}")
        if len(options) > PAGE_SIZE:
            print(f"  {muted(f' 当前第 {page + 1}/{total_pages} 页，方向键上/下翻页；输入编号后回车确认（多个用逗号分隔）')}")

        raw = read_menu_input("", prefix='> ') if len(options) > PAGE_SIZE else read_input("", prefix='> ')
        if raw == '0':
            return None
        if raw.lower() == 'all':
            return list(range(len(options)))
        if raw == '__DOWN__':
            page = 0 if page + 1 >= total_pages else page + 1
            continue
        if raw == '__UP__':
            page = total_pages - 1 if page == 0 else page - 1
            continue
        if raw == '':
            note("请至少选择一个选项。", 'warn')
            continue

        parts = [p.strip() for p in raw.split(',')]
        indices, valid = [], True
        for p in parts:
            if p.isdigit() and 1 <= int(p) <= len(options):
                idx = int(p) - 1
                if idx not in indices:
                    indices.append(idx)
            else:
                note(f"无效输入: '{p}'，请重新输入。", 'warn')
                valid = False
                break
        if valid and indices:
            return indices
        if valid:
            note("请至少选择一个选项。", 'warn')


def confirm(prompt):
    while True:
        answer = read_input(f"{prompt} (y/n)", prefix='> ').strip().lower()
        if answer in ('y', 'n'):
            return answer == 'y'
        note("请输入 y 或 n。", 'warn')
