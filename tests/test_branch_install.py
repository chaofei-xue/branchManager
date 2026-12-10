#!/usr/bin/env python3
"""
安装器测试。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
CODE_ROOT = ROOT / "branch" if (ROOT / "branch").exists() else ROOT
sys.path.insert(0, str(CODE_ROOT))

import dreo_branch_install as installer


class BranchInstallTest(unittest.TestCase):
    def make_args(self, root: Path) -> argparse.Namespace:
        source = root / "workspace" / "dreo_branch_manager.py"
        operate_source = root / "workspace" / "dreo_branch_operate.py"
        report_template = root / "workspace" / "branch_report_templates.py"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("#!/usr/bin/env python3\nAPP_VERSION = \"0.0.1\"\nprint('v1')\n", encoding="utf-8")
        operate_source.write_text("#!/usr/bin/env python3\nprint('op')\n", encoding="utf-8")
        report_template.write_text("def render_html_report(**kwargs):\n    return 'html'\n\ndef render_markdown_report(**kwargs):\n    return 'md'\n", encoding="utf-8")
        return argparse.Namespace(
            action=None,
            home=root / "home",
            source=source,
            install_dir=None,
            bin_dir=None,
        )

    def test_update_overwrites_installed_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self.make_args(root)

            installer.install_or_update(args, installer.ACTION_INSTALL)
            paths = installer.resolve_paths(args)
            metadata = json.loads(paths["metadata_path"].read_text(encoding="utf-8"))
            self.assertEqual(
                paths["target_script"].read_text(encoding="utf-8"),
                "#!/usr/bin/env python3\nAPP_VERSION = \"0.0.1\"\nprint('v1')\n",
            )
            self.assertEqual(Path(metadata["source_script"]).resolve(), args.source.resolve())
            self.assertEqual(metadata["source_version"], "0.0.1")

            args.source.write_text("#!/usr/bin/env python3\nAPP_VERSION = \"0.0.2\"\nprint('v2')\n", encoding="utf-8")
            installer.install_or_update(args, installer.ACTION_UPDATE)

            self.assertEqual(
                paths["target_script"].read_text(encoding="utf-8"),
                "#!/usr/bin/env python3\nAPP_VERSION = \"0.0.2\"\nprint('v2')\n",
            )
            metadata = json.loads(paths["metadata_path"].read_text(encoding="utf-8"))
            self.assertEqual(metadata["source_version"], "0.0.2")

    def test_uninstall_removes_installed_files_but_keeps_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self.make_args(root)

            installer.install_or_update(args, installer.ACTION_INSTALL)
            paths = installer.resolve_paths(args)

            zshrc = paths["home"] / ".zshrc"
            self.assertTrue(paths["target_script"].exists())
            self.assertTrue(paths["target_report_template"].exists())
            self.assertTrue(paths["metadata_path"].exists())
            self.assertTrue((paths["bin_dir"] / "dreo_branch_manager").exists())
            self.assertTrue((paths["bin_dir"] / "dreo_branch_operate").exists())
            self.assertIn(installer.INSTALL_MARKER, zshrc.read_text(encoding="utf-8"))

            installer.uninstall(args)

            self.assertTrue(args.source.exists())
            self.assertFalse(paths["target_script"].exists())
            self.assertFalse(paths["target_report_template"].exists())
            self.assertFalse(paths["metadata_path"].exists())
            self.assertFalse((paths["bin_dir"] / "dreo_branch_manager").exists())
            self.assertFalse((paths["bin_dir"] / "dreo_branch_operate").exists())
            self.assertNotIn(installer.INSTALL_MARKER, zshrc.read_text(encoding="utf-8"))

    def test_package_is_installed_replaced_and_uninstalled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self.make_args(root)
            package = args.source.with_name("dreo_bm")
            package.mkdir()
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "app_version.py").write_text('APP_VERSION = "2.0.0"\n', encoding="utf-8")
            (package / "old_module.py").write_text("", encoding="utf-8")

            installer.install_or_update(args, installer.ACTION_INSTALL)
            paths = installer.resolve_paths(args)
            metadata = json.loads(paths["metadata_path"].read_text(encoding="utf-8"))
            self.assertEqual(metadata["source_version"], "2.0.0")
            self.assertTrue((paths["target_package"] / "old_module.py").exists())

            (package / "old_module.py").unlink()
            installer.install_or_update(args, installer.ACTION_UPDATE)
            self.assertTrue((paths["target_package"] / "app_version.py").exists())
            self.assertFalse((paths["target_package"] / "old_module.py").exists())

            leftovers = [p.name for p in paths["install_dir"].iterdir() if p.name.startswith(".dreo_bm")]
            self.assertEqual(leftovers, [])

            installer.uninstall(args)
            self.assertFalse(paths["target_package"].exists())
            self.assertTrue(package.exists())

    def test_failed_package_copy_keeps_installed_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = self.make_args(root)
            package = args.source.with_name("dreo_bm")
            package.mkdir()
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "app_version.py").write_text('APP_VERSION = "2.0.0"\n', encoding="utf-8")
            installer.install_or_update(args, installer.ACTION_INSTALL)
            paths = installer.resolve_paths(args)
            installed_script = paths["target_script"].read_text(encoding="utf-8")

            (package / "app_version.py").write_text('APP_VERSION = "2.0.1"\n', encoding="utf-8")
            args.source.write_text("print('new entry')\n", encoding="utf-8")
            with mock.patch.object(installer.shutil, "copytree", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    installer.install_or_update(args, installer.ACTION_UPDATE)

            self.assertEqual(
                (paths["target_package"] / "app_version.py").read_text(encoding="utf-8"),
                'APP_VERSION = "2.0.0"\n',
            )
            self.assertEqual(paths["target_script"].read_text(encoding="utf-8"), installed_script)

    def install_with_package(self, root: Path) -> tuple[argparse.Namespace, Path, dict]:
        args = self.make_args(root)
        package = args.source.with_name("dreo_bm")
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "app_version.py").write_text('APP_VERSION = "2.0.0"\n', encoding="utf-8")
        installer.install_or_update(args, installer.ACTION_INSTALL)
        (package / "app_version.py").write_text('APP_VERSION = "2.0.1"\n', encoding="utf-8")
        return args, package, installer.resolve_paths(args)

    def installed_version(self, paths: dict) -> str:
        return (paths["target_package"] / "app_version.py").read_text(encoding="utf-8")

    def test_failed_package_swap_restores_previous_package(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args, _, paths = self.install_with_package(Path(tmp))
            real_rename = Path.rename

            def flaky_rename(path: Path, target):
                if path.name == ".dreo_bm.new":
                    raise OSError("rename failed")
                return real_rename(path, target)

            with mock.patch.object(Path, "rename", flaky_rename):
                with self.assertRaises(OSError):
                    installer.install_or_update(args, installer.ACTION_UPDATE)

            self.assertEqual(self.installed_version(paths), 'APP_VERSION = "2.0.0"\n')

    def test_update_recovers_package_left_only_in_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args, _, paths = self.install_with_package(Path(tmp))
            _, backup = installer.package_temp_dirs(paths["target_package"])
            paths["target_package"].rename(backup)

            with mock.patch.object(installer.shutil, "copytree", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    installer.install_or_update(args, installer.ACTION_UPDATE)
            self.assertEqual(self.installed_version(paths), 'APP_VERSION = "2.0.0"\n')

            installer.install_or_update(args, installer.ACTION_UPDATE)
            self.assertEqual(self.installed_version(paths), 'APP_VERSION = "2.0.1"\n')
            self.assertFalse(backup.exists())

    def test_uninstall_removes_package_temp_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args, _, paths = self.install_with_package(Path(tmp))
            for leftover in installer.package_temp_dirs(paths["target_package"]):
                leftover.mkdir()

            installer.uninstall(args)

            for leftover in installer.package_temp_dirs(paths["target_package"]):
                self.assertFalse(leftover.exists())

    def test_activation_command_matches_shell(self) -> None:
        bin_dir = Path("/tmp/demo-bin")
        with mock.patch.dict(os.environ, {"SHELL": "/bin/zsh"}, clear=False):
            self.assertEqual(
                installer.activation_command(bin_dir),
                'export PATH="/tmp/demo-bin:$PATH"',
            )
        with mock.patch.dict(os.environ, {"SHELL": "/opt/homebrew/bin/fish"}, clear=False):
            self.assertEqual(
                installer.activation_command(bin_dir),
                'set -gx PATH "/tmp/demo-bin" $PATH',
            )


if __name__ == "__main__":
    unittest.main()
