#!/usr/bin/env python3
"""
模块拆分后的结构约束测试：保证参数模式的 mock 补丁对所有调用方生效。
"""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = ROOT / "branch" if (ROOT / "branch").exists() else ROOT
PACKAGE = CODE_ROOT / "dreo_bm"
sys.path.insert(0, str(CODE_ROOT))

import dreo_branch_manager as bm
import dreo_branch_operate as operate

# dreo_branch_operate.py 在参数模式下替换的交互函数
OPERATE_PATCHED = (
    "select_one",
    "select_many",
    "read_text_input",
    "confirm",
    "offer_push_branch",
    "offer_publish_release",
    "handle_conflict",
    "note",
)


class ModuleLayoutTest(unittest.TestCase):
    def test_package_only_imports_modules_from_dreo_bm(self) -> None:
        """包内只能 `from dreo_bm import <模块>`，导入函数会让补丁失效。"""
        violations = []
        for path in sorted(PACKAGE.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("dreo_bm"):
                    for alias in node.names:
                        target = f"{node.module}.{alias.name}"
                        if not (PACKAGE.parent / (target.replace(".", "/") + ".py")).exists() and \
                                not (PACKAGE.parent / target.replace(".", "/")).is_dir():
                            violations.append(f"{path.name}:{node.lineno} from {node.module} import {alias.name}")
        self.assertEqual(violations, [])

    def test_package_does_not_capture_sibling_functions_at_import_time(self) -> None:
        """模块顶层或函数默认参数里引用 `<模块>.xxx` 会在导入时取走原函数，补丁之后打不到。"""
        violations = []
        for path in sorted(PACKAGE.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            siblings = {
                alias.asname or alias.name
                for node in tree.body
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("dreo_bm")
                for alias in node.names
            }
            eager = []
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    eager.extend(node.decorator_list)
                    eager.extend(d for d in node.args.defaults + node.args.kw_defaults if d is not None)
                elif isinstance(node, ast.ClassDef):
                    eager.extend(node.bases + node.decorator_list)
                elif not isinstance(node, (ast.Import, ast.ImportFrom)):
                    eager.append(node)
            for expr in eager:
                for sub in ast.walk(expr):
                    if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name) and sub.value.id in siblings:
                        violations.append(f"{path.name}:{sub.lineno} {ast.unparse(sub)}")
        self.assertEqual(violations, [])

    def test_operate_patches_reach_every_caller(self) -> None:
        sentinels = {name: object() for name in OPERATE_PATCHED}
        with operate.patched_manager(**sentinels):
            for name, sentinel in sentinels.items():
                self.assertIs(getattr(bm.owner_module(name), name), sentinel, name)
                self.assertIs(getattr(bm, name), sentinel, name)
        for name, sentinel in sentinels.items():
            self.assertIsNot(getattr(bm, name), sentinel, name)

    def test_facade_rejects_direct_assignment(self) -> None:
        with self.assertRaises(AttributeError):
            bm.select_one = lambda *args, **kwargs: None

    def test_install_version_is_read_from_package(self) -> None:
        import dreo_branch_install as installer
        from dreo_bm import app_version

        source = CODE_ROOT / "dreo_branch_manager.py"
        self.assertEqual(installer.extract_app_version(source), app_version.APP_VERSION)


if __name__ == "__main__":
    unittest.main()
