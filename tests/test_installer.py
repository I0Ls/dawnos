#!/usr/bin/env python3
"""Unit checks for the DawnOS installer engine (stdlib only)."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


def load_engine():
    root = Path(__file__).resolve().parent.parent
    here = root / "installer" / "dawnos-install.py"
    if not here.exists():
        here = root / "dawnos-install.py"   # flat upload layout on main
    spec = importlib.util.spec_from_file_location("dawn_install", here)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


engine = load_engine()


def opts(**overrides):
    data = dict(hostname="dawnos", user="dawn", timezone="Asia/Shanghai",
                locale="zh_CN.UTF-8", password="good-password",
                swap_mb=4096, root_size_mb=0, components=["island"])
    data.update(overrides)
    return SimpleNamespace(**data)


@unittest.skipUnless(Path("/usr/share/zoneinfo/Asia/Shanghai").is_file(),
                     "needs Linux zoneinfo")
class ValidationTests(unittest.TestCase):
    def test_valid_and_normalized(self):
        o = opts(hostname="  DawnOS-Lab  ", user=" alice_1 ", timezone=" Asia/Shanghai ")
        engine.validate_settings(o)
        self.assertEqual(o.hostname, "DawnOS-Lab")
        self.assertEqual(o.user, "alice_1")
        self.assertEqual(o.timezone, "Asia/Shanghai")

    def test_bad_username(self):
        for name in ("Root", "-bad", "9bad", "a b", "a" * 33, ""):
            with self.subTest(name=name), self.assertRaises(engine.InstallError):
                engine.validate_settings(opts(user=name))

    def test_bad_hostname(self):
        for name in ("-bad", "bad-", "bad..name", "a b", "a" * 64, ""):
            with self.subTest(name=name), self.assertRaises(engine.InstallError):
                engine.validate_settings(opts(hostname=name))

    def test_bad_timezone(self):
        for tz in ("../../etc/passwd", "/etc/passwd", "Not/AZone", ""):
            with self.subTest(tz=tz), self.assertRaises(engine.InstallError):
                engine.validate_settings(opts(timezone=tz))

    def test_bad_password_locale_component_size(self):
        bad = [opts(password=""), opts(password="a:b"), opts(password="a\nb"),
               opts(locale="xx_YY.UTF-8"), opts(components=["alien"]),
               opts(swap_mb=-1), opts(root_size_mb=-1), opts(swap_mb="many")]
        for o in bad:
            with self.subTest(o=o), self.assertRaises(engine.InstallError):
                engine.validate_settings(o)


class HelperTests(unittest.TestCase):
    def test_part_names(self):
        self.assertEqual(engine.part_names("/dev/vda"), ("/dev/vda1", "/dev/vda2"))
        self.assertEqual(engine.part_names("/dev/nvme0n1"),
                         ("/dev/nvme0n1p1", "/dev/nvme0n1p2"))

    def test_update_env_file_preserves_unrelated_keys(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "environment"
            p.write_text("PATH=/usr/bin\nQT_IM_MODULE=ibus\nFOO=bar\n", encoding="utf-8")
            engine.update_env_file(p, {"QT_IM_MODULE": "fcitx",
                                       "XMODIFIERS": "@im=fcitx"})
            self.assertEqual(p.read_text(encoding="utf-8"),
                             "PATH=/usr/bin\nFOO=bar\nQT_IM_MODULE=fcitx\nXMODIFIERS=@im=fcitx\n")


@unittest.skipUnless(sys.platform.startswith("linux") and
                     subprocess.run(["which", "rsync"], capture_output=True).returncode == 0,
                     "needs Linux rsync")
class RsyncProgressTests(unittest.TestCase):
    def test_progress_output_is_translated(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src"
            dst = Path(td) / "dst"
            src.mkdir()
            dst.mkdir()
            (src / "payload.bin").write_bytes(os.urandom(3 * 1024 * 1024))
            rc = engine.run_rsync(src, dst, [])
            self.assertEqual(rc, 0)
            self.assertEqual((src / "payload.bin").read_bytes(),
                             (dst / "payload.bin").read_bytes())


if __name__ == "__main__":
    unittest.main(verbosity=2)
