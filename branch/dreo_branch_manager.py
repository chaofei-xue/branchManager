#!/usr/bin/env python3
"""
Dreo 分支管理工具（交互式入口）

业务代码位于同目录的 dreo_bm 包中，本文件只负责启动，并作为兼容层：
`import dreo_branch_manager as bm` 后，`bm.xxx` 会实时转发到 xxx 所在的模块。

注意：不能对本模块打补丁（mock.patch.object(bm, ...) / bm.xxx = ...），
因为调用方都通过 `<模块>.xxx` 引用，补丁必须打在 owner_module(name) 上。
"""

import importlib
import sys
import types

MODULE_NAMES = (
    'dreo_bm.app_version',
    'dreo_bm.constants',
    'dreo_bm.ui',
    'dreo_bm.git_ops',
    'dreo_bm.markers',
    'dreo_bm.merge',
    'dreo_bm.report',
    'dreo_bm.self_update',
    'dreo_bm.flows.feature',
    'dreo_bm.flows.integration',
    'dreo_bm.flows.release',
    'dreo_bm.flows.branch_ops',
    'dreo_bm.app',
)

_owners = None


def _defined_names(module):
    """模块自身定义的名字（排除导入进来的模块、函数和类）。"""
    names = set()
    for name, value in vars(module).items():
        if name.startswith('__') or isinstance(value, types.ModuleType):
            continue
        if isinstance(value, (types.FunctionType, type)) or hasattr(value, '__wrapped__'):
            if getattr(value, '__module__', None) != module.__name__:
                continue
        names.add(name)
    return names


def _owner_map():
    global _owners
    if _owners is None:
        owners = {}
        for module_name in MODULE_NAMES:
            module = importlib.import_module(module_name)
            for name in _defined_names(module):
                if name in owners:
                    raise RuntimeError(f"{name} 同时定义在 {owners[name].__name__} 和 {module_name}")
                owners[name] = module
        _owners = owners
    return _owners


def owner_module(name):
    """返回定义 name 的模块；对业务函数打补丁时应打在这个模块上。"""
    try:
        return _owner_map()[name]
    except KeyError:
        raise AttributeError(f"dreo_bm 中没有定义 {name!r}") from None


class _Facade(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return getattr(owner_module(name), name)

    def __setattr__(self, name, value):
        if not name.startswith('__') and name in _owner_map():
            raise AttributeError(
                f"不能在 dreo_branch_manager 上替换 {name}，请改为对 "
                f"{owner_module(name).__name__}.{name} 打补丁"
            )
        super().__setattr__(name, value)


def run():
    from dreo_bm import app
    app.run()


if __name__ == '__main__':
    run()
else:
    sys.modules[__name__].__class__ = _Facade
