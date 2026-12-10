"""分支命名规则、追踪标签等常量。"""

import re
from datetime import date


def today_str():
    return date.today().strftime('%Y%m%d')

MANAGED_BRANCH_PATTERNS = {
    'feature': re.compile(r'^(feature|bugfix)_[^/]+_\d{8}$'),
    'integration': re.compile(r'^(dev|release)_[^/]+_\d{8}$'),
}

# 版本号固定为「数字.数字.数字」，release 分支名与发布 Tag 都用它。
# 只认 ASCII 数字（\d 会匹配全角、阿拉伯-印度数字等），各段不允许前导零（03.0.0 与 3.0.0 会被当成不同版本）；
# 用 \Z 而不是 $，避免末尾带换行的参数通过校验。
_VERSION_PART = r'(?:0|[1-9][0-9]*)'
VERSION_NUMBER_RE = re.compile(rf'\A{_VERSION_PART}\.{_VERSION_PART}\.{_VERSION_PART}\Z')
# dev 分支描述：字母、数字、连字符，不以连字符开头或结尾；不含下划线，保证「版本_描述_日期」可拆分
DEV_DESC_RE = re.compile(r'\A[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\Z')

MERGE_TAG = '[DREO-MERGE]'
DESC_TAG = '[DREO-DESC]'
