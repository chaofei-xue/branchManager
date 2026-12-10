"""分支命名规则、追踪标签等常量。"""

import re
from datetime import date


def today_str():
    return date.today().strftime('%Y%m%d')

MANAGED_BRANCH_PATTERNS = {
    'feature': re.compile(r'^(feature|bugfix)_[^/]+_\d{8}$'),
    'integration': re.compile(r'^(dev|release)_[^/]+_\d{8}$'),
}

MERGE_TAG = '[DREO-MERGE]'
DESC_TAG = '[DREO-DESC]'
