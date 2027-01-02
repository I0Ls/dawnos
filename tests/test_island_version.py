#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for Dawn Island's APT-based version check (no network required)."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "island" / "dawn_island.py"
spec = importlib.util.spec_from_file_location("dawn_island_version_test", MODULE_PATH)
island = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = island
spec.loader.exec_module(island)


INDEX = """Package: dawnos-island
Version: 1.0.0beta1+r5-1
Architecture: all
Description: old version

Package: dawnos-taskmanager
Version: 1.1.0+prism1-1
Architecture: all

Package: dawnos-island
Version: 1.0.0beta2+r6-1
Architecture: all
Description: current version
"""


class VersionCheckTests(unittest.TestCase):
    def test_app_version_is_beta2(self):
        self.assertEqual(island.APP_VERSION, "beta2")
        self.assertEqual(island.version_text(), "vbeta2")

    def test_parse_versions_ignores_other_packages(self):
        self.assertEqual(
            island.parse_apt_package_versions(INDEX),
            ["1.0.0beta1+r5-1", "1.0.0beta2+r6-1"],
        )

    def test_latest_package_chooses_newest_retained_version(self):
        # The APT repository deliberately keeps old versions in Packages.
        self.assertEqual(island.latest_island_package(INDEX), "1.0.0beta2+r6-1")
        self.assertIsNone(island.latest_island_package(""))

    def test_app_version_from_debian_version(self):
        self.assertEqual(island.app_version_from_package("1.0.0beta2+r6-1"), "beta2")
        self.assertEqual(island.app_version_from_package("1.0.0beta10+r7-2"), "beta10")
        self.assertEqual(island.app_version_from_package("2.0.0+r8-1"), "2.0.0")

    def test_newer_version_comparison(self):
        self.assertFalse(island.version_is_newer("beta2", "beta2"))
        self.assertTrue(island.version_is_newer("beta3", "beta2"))
        self.assertTrue(island.version_is_newer("beta10", "beta2"))
        self.assertFalse(island.version_is_newer("beta1", "beta2"))
        # Full Debian versions are accepted too.
        self.assertTrue(island.version_is_newer("1.0.0beta3+r7-1", "beta2"))
        self.assertFalse(island.version_is_newer("1.0.0beta2+r6-1", "beta2"))


if __name__ == "__main__":
    unittest.main()
