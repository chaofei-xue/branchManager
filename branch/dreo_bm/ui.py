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

_ANSI_RE = re.compile(r'\033\[[0-9;]*m')


def paint(text, *codes):
    if not USE_COLOR or not codes:
        return text
    return f"\033[{';'.join(codes)}m{text}\033[0m"


# 深色 / 浅色终端的前景色，以及仅支持基本 ANSI 色的回退样式。
_THEME = {
    'mint': ('5EEAD4', '0F766E', '36'),
    'number': ('93C5FD', '1D4ED8', '34'),
    'muted': ('94A3B8', '475569', '2'),
    'rule': ('475569', '94A3B8', '2'),
    'warn': ('FBBF24', '92400E', '33'),
    'error': ('FDA4AF', '9F1239', '31'),
    'success': ('86EFAC', '166534', '32'),
}


def _light_background():
    """根据 COLORFGBG 判断终端背景是否为浅色；无法判断时返回 None。"""
    background = os.environ.get('COLORFGBG', '').split(';')[-1]
    if not background.isdigit():
        return None
    # 16 色中 7/15 为白色系；256 色中 231 为纯白，245-255 为浅灰。
    value = int(background)
    return value in (7, 15, 231) or 245 <= value <= 255


def tone(text, role, bold=False):
    dark, light, code = _THEME[role]
    background_light = _light_background()
    # 背景未知时用基本 ANSI 色，由终端主题决定实际颜色，避免在浅色背景上用深色主题配色。
    if background_light is not None and os.environ.get('COLORTERM', '').lower() in ('truecolor', '24bit'):
        rgb = light if background_light else dark
        code = '38;2;' + ';'.join(str(value) for value in bytes.fromhex(rgb))
    return paint(text, '1', code) if bold else paint(text, code)


def accent(text):
    return tone(text, 'mint', bold=True)


def muted(text):
    return tone(text, 'muted')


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


def _status_line(message, level):
    styles = {
        'info': ('· 信息', 'number'),
        'success': ('✓ 完成', 'success'),
        'warn': ('! 注意', 'warn'),
        'error': ('× 错误', 'error'),
        'tip': ('› 提示', 'muted'),
    }
    if level not in styles:
        raise ValueError(f"未知的提示级别: {level!r}，可选 {', '.join(styles)}")
    icon, color = styles[level]
    return f"  {tone(icon, color)}  {message}"


def note(message, level='info'):
    print(_status_line(message, level))


def print_list(items, icon='•'):
    for item in items:
        print(f"    {muted(icon)} {style_branch_label(item)}")


class LoadingIndicator:
    def __init__(self, message, frames=None, interval=0.12):
        self.message = message
        self.frames = frames or ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏']
        self.interval = interval
        self.enabled = sys.stdout.isatty()
        self._stop = threading.Event()
        self._thread = None
        self._line = ''

    def _render(self):
        index = 0
        while not self._stop.is_set():
            line = f"  {tone(self.frames[index % len(self.frames)], 'mint')} {self.message}"
            _replace_terminal_line(self._line, line)
            self._line = line
            index += 1
            if self._stop.wait(self.interval):
                break

    def __enter__(self):
        if self.enabled:
            self._thread = threading.Thread(target=self._render, daemon=True)
            self._thread.start()
        else:
            note(self.message + "...")
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.enabled:
            self._stop.set()
            if self._thread:
                self._thread.join(timeout=0.3)
            _replace_terminal_line(self._line, "")
        return False


def summary_block(title, rows):
    section_heading(title)
    for level, text in rows:
        print(_status_line(text, level))


def branch_badge(branch):
    return accent(branch)


def _char_width(char):
    if char == '\t':
        return 4
    # 控制符、组合符、变体选择符、ZWJ 等格式字符不占列宽。
    if unicodedata.category(char) in ('Cc', 'Mn', 'Me', 'Cf'):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1


def _glyph_widths(text):
    """按终端显示的字形返回列宽：ZWJ 连接的字符、零宽字符和肤色修饰符并入前一个字形。"""
    widths = []
    joined = False
    for char in _ANSI_RE.sub('', text):
        width = _char_width(char)
        if widths and (joined or width == 0 or '\U0001F3FB' <= char <= '\U0001F3FF'):
            if char == '\ufe0f':
                widths[-1] = 2  # VS16：按 emoji 样式显示，占两列
        else:
            widths.append(width)
        joined = char == '\u200d'
    return widths


def display_width(text):
    return sum(_glyph_widths(text.rsplit('\n', 1)[-1]))


def wrapped_line_count(text):
    columns = max(shutil.get_terminal_size(fallback=(80, 24)).columns, 1)
    rows, used = 1, 0
    for width in _glyph_widths(text):
        if width and used + width > columns:
            rows += 1
            used = 0
        used += width
    return rows


def _replace_terminal_line(previous_line, line):
    up = wrapped_line_count(previous_line) - 1
    sys.stdout.write("\r")
    if up:
        sys.stdout.write(f"\033[{up}A")
    sys.stdout.write(f"\033[J{line}")
    sys.stdout.flush()


def _raw_input_renderer(prefix, chars):
    previous_line = ''

    def render():
        nonlocal previous_line
        line = f"  {prefix}{''.join(chars)}"
        _replace_terminal_line(previous_line, line)
        previous_line = line

    return render


def clear_screen():
    if sys.stdin.isatty() and sys.stdout.isatty():
        sys.stdout.write("\033[2J\033[H")
        sys.stdout.flush()


def read_input(prompt, prefix='❯ ', redraw=False, echo_label=None):
    prefix = accent(prefix) if prefix == '❯ ' else prefix
    if prompt:
        print(f"\n  {prompt if prefix else muted(prompt)}")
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


def read_text_input(prompt, prefix='❯ '):
    prefix = accent(prefix) if prefix == '❯ ' else prefix
    label, _, help_text = prompt.partition("（")
    print(f"\n  {paint(label, '1')}")
    if help_text:
        print(f"    {muted(help_text.rstrip('）'))}")
    if not (sys.stdin.isatty() and sys.stdout.isatty() and termios and tty):
        return input(f"  {prefix}").strip()

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    decoder = codecs.getincrementaldecoder('utf-8')()
    chars = []

    render = _raw_input_renderer(prefix, chars)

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
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write("\r\n")
        sys.stdout.flush()

    return ''.join(chars).strip()


def read_menu_input(prompt="", prefix='❯ '):
    prefix = accent(prefix) if prefix == '❯ ' else prefix
    if prompt:
        print(f"\n  {prompt}")
    if not (sys.stdin.isatty() and sys.stdout.isatty() and termios and tty):
        return input(f"  {prefix}").strip()

    import select as _select

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    decoder = codecs.getincrementaldecoder('utf-8')()
    chars = []

    render = _raw_input_renderer(prefix, chars)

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
                            sys.stdout.write("\r\033[2K")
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
        sys.stdout.write("\r\n")
        sys.stdout.flush()

    return ''.join(chars).strip()


# ─── 终端 UI 工具 ─────────────────────────────────────────────────

def content_width():
    return max(0, min(72, shutil.get_terminal_size(fallback=(80, 24)).columns - 3))


def sep(char='─', width=72):
    print("  " + tone(char * min(width, content_width()), 'rule'))


def paired_line(left, right):
    gap = content_width() - display_width(left) - display_width(right)
    if gap >= 3:
        print(f"  {left}{' ' * gap}{right}")
    else:
        print(f"  {left}\n  {right}")


def masthead(detail):
    paired_line(paint('DREO  /  分支管理', '1'), muted(detail))
    sep('━')


def header(title, subtitle=None):
    print()
    paired_line(accent(title), muted('DREO  /  分支管理'))
    sep('━')
    if subtitle:
        print(f"  {muted(subtitle)}")


def section_heading(title):
    rule = '─' * max(0, content_width() - display_width(title) - 2)
    suffix = "  " + tone(rule, "rule") if rule else ""
    print(f"\n  {paint(title, '1')}{suffix}")


def style_branch_label(label):
    # Git 分支名不能含空格或左方括号；位置说明只显示在行尾。
    name, sep, location = label.rpartition(' [')
    if sep and location.endswith(']'):
        return name + ' ' + muted('[' + location)
    return label


def print_route(source, target):
    section_heading("操作对象")
    print(f"    {muted('来源')}  {source}")
    print(f"    {muted('目标')}  {branch_badge(target)}")


def print_option(number, label, role='number', digits=1):
    key = f"[{number}]".ljust(digits + 2)
    print(f"    {tone(key, role, bold=True)}  {style_branch_label(label)}")


def print_menu(heading, items, back_label):
    """打印菜单。items: [(label, fn) 或 (label, fn, options), ...]，样式由菜单项自带的 options 决定：

    - group: 在该项之前显示的分组标题
    - warn: 编号用警示色（危险操作）
    - warn_label: 名称也用警示色
    - note: 在该项下方显示的说明
    """
    section_heading(heading)
    digits = len(str(len(items)))
    indent = ' ' * (digits + 8)  # 与编号后的名称对齐
    for number, item in enumerate(items, 1):
        label = item[0]
        options = item[2] if len(item) > 2 else {}
        if options.get('group'):
            print(f"\n    {muted(options['group'])}")
        name, _, detail = label.partition('（')
        row = tone(name, 'warn') if options.get('warn_label') else name
        if detail:
            detail = muted(detail.rstrip('）'))
            spacing = max(2, 22 - display_width(name))
            if len(indent) - 2 + display_width(name) + spacing + display_width(detail) <= content_width():
                row += ' ' * spacing + detail
            else:
                row += '\n' + indent + detail
        print_option(number, row, 'warn' if options.get('warn') else 'number', digits=digits)
        if options.get('note'):
            print(f"{indent}{muted(options['note'])}")
    print()
    sep()
    paired_line(f"  {muted('[0]'.ljust(digits + 2))}  {back_label}", muted('输入编号后按回车'))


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
            print_option(i, opt, digits=len(str(len(options))))
        print_option(0, "返回上一级", role="muted", digits=len(str(len(options))))
        if len(options) > PAGE_SIZE:
            print(f"  {muted(f'当前第 {page + 1}/{total_pages} 页，方向键上/下翻页；输入编号后回车确认')}")

        raw = read_menu_input(f"{prompt} [0-{len(options)}]", prefix='❯ ') if len(options) > PAGE_SIZE else read_input(f"{prompt} [0-{len(options)}]", prefix='❯ ')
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
            print_option(i, opt, digits=len(str(len(options))))
        print(f"\n  {muted(prompt)}")
        if len(options) > PAGE_SIZE:
            print(f"  {muted(f'当前第 {page + 1}/{total_pages} 页，方向键上/下翻页；输入编号后回车确认（多个用逗号分隔）')}")

        raw = read_menu_input("", prefix='❯ ') if len(options) > PAGE_SIZE else read_input("", prefix='❯ ')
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
        answer = read_input(f"{prompt} {muted('(y/n)')}", prefix='❯ ').strip().lower()
        if answer in ('y', 'n'):
            return answer == 'y'
        note("请输入 y 或 n。", 'warn')
