#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Headless logic/model tests for the new DawnOS task manager."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import taskmanager as tm  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor, QPalette  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402


class HelperTests(unittest.TestCase):
    def test_human_bytes(self):
        self.assertEqual(tm.human_bytes(0), "0 B")
        self.assertEqual(tm.human_bytes(1024), "1.0 KiB")
        self.assertEqual(tm.human_bytes(1536), "1.5 KiB")
        self.assertEqual(tm.human_bytes(1024 ** 3), "1.0 GiB")

    def test_human_bytes_decimal(self):
        self.assertEqual(tm.human_bytes(1000, tm.UNIT_DECIMAL), "1.0 KB")
        self.assertEqual(tm.human_bytes(1536, tm.UNIT_DECIMAL), "1.5 KB")
        self.assertEqual(tm.human_bytes(1024 ** 3, tm.UNIT_DECIMAL), "1.1 GB")
        self.assertEqual(tm.human_bytes(1536, tm.UNIT_BINARY), "1.5 KiB")

    def test_uptime_format(self):
        self.assertEqual(tm.format_uptime(59), "0 分钟")
        self.assertEqual(tm.format_uptime(125), "2 分钟")
        self.assertEqual(tm.format_uptime(2 * 3600 + 5 * 60), "2 小时 5 分")
        self.assertEqual(tm.format_uptime(3 * 86400 + 7 * 3600), "3 天 7 小时")

    def test_status_translation(self):
        self.assertEqual(tm.status_text("running"), "运行中")
        self.assertEqual(tm.status_text("sleeping"), "睡眠")
        self.assertEqual(tm.status_text("some-new-state"), "some-new-state")

    def test_cpu_time(self):
        self.assertEqual(tm.format_cpu_time(12), "12 秒")
        self.assertEqual(tm.format_cpu_time(62), "1 分 02 秒")
        self.assertEqual(tm.format_cpu_time(3661), "1 小时 01 分 01 秒")

    def test_asset_present(self):
        self.assertTrue((ROOT / "assets" / "dawnos-taskmanager.svg").is_file())


class PreferenceTests(unittest.TestCase):
    def test_defaults_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "nested" / "settings.json"
            self.assertEqual(tm.load_preferences(path), tm.Preferences())
            wanted = tm.Preferences(theme=tm.THEME_LIGHT, units=tm.UNIT_DECIMAL)
            self.assertTrue(tm.save_preferences(wanted, path))
            self.assertEqual(json.loads(path.read_text("utf-8"))["units"], "decimal")
            self.assertEqual(tm.load_preferences(path), wanted)

    def test_corrupt_or_invalid_values_fall_back(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "settings.json"
            path.write_text("{ not json", encoding="utf-8")
            self.assertEqual(tm.load_preferences(path), tm.Preferences())
            path.write_text(json.dumps({"theme": "neon", "units": "decimal"}), encoding="utf-8")
            prefs = tm.load_preferences(path)
            self.assertEqual(prefs.theme, tm.THEME_DARK)
            self.assertEqual(prefs.units, tm.UNIT_DECIMAL)
            path.write_text("[]", encoding="utf-8")
            self.assertEqual(tm.load_preferences(path), tm.Preferences())

    def test_unwritable_path_reports_failure(self):
        with tempfile.TemporaryDirectory() as td:
            blocker = Path(td) / "not-a-directory"
            blocker.write_text("x", encoding="utf-8")
            self.assertFalse(tm.save_preferences(tm.Preferences(), blocker / "settings.json"))


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.model = tm.ProcessModel()
        self.model.set_rows([
            tm.ProcessRow(10, "alpha", 2.0, 90 * 1024 ** 2, 1.0, "sleeping", "alice"),
            tm.ProcessRow(2, "python", 50.0, 2 * 1024 ** 2, 3.0, "running", "alice"),
            tm.ProcessRow(300, "beta", 9.0, 100, 0.0, "zombie", "root"),
        ])
        self.proxy = tm.ProcessFilterProxy()
        self.proxy.setSourceModel(self.model)

    def test_columns_and_display(self):
        self.assertEqual(self.model.columnCount(), 6)
        self.assertEqual(self.model.data(self.model.index(0, 2)), "2.0 %")
        # numeric raw sort value, not the displayed string
        self.assertEqual(self.model.data(self.model.index(1, 2), Qt.ItemDataRole.UserRole), 50.0)
        self.assertEqual(self.model.data(self.model.index(0, 3)), "90.0 MiB")

    def test_numeric_cpu_sort_desc(self):
        self.proxy.sort(2, Qt.SortOrder.DescendingOrder)
        got = [self.proxy.data(self.proxy.index(row, 1)) for row in range(self.proxy.rowCount())]
        self.assertEqual(got, ["2", "300", "10"])

    def test_memory_sort_is_numeric_not_text(self):
        self.proxy.sort(3, Qt.SortOrder.DescendingOrder)
        got = [self.proxy.data(self.proxy.index(row, 1)) for row in range(self.proxy.rowCount())]
        # 90 MiB > 2 MiB > 100 bytes. Lexicographic text order would be wrong.
        self.assertEqual(got, ["10", "2", "300"])

    def test_search_name_user_and_multiple_tokens(self):
        self.proxy.set_query("PYTHON")
        self.assertEqual(self.proxy.rowCount(), 1)
        self.assertEqual(self.proxy.data(self.proxy.index(0, 1)), "2")
        self.proxy.set_query("alice sleeping")
        self.assertEqual(self.proxy.rowCount(), 1)
        self.assertEqual(self.proxy.data(self.proxy.index(0, 1)), "10")
        self.proxy.set_query("nobody")
        self.assertEqual(self.proxy.rowCount(), 0)
        self.proxy.set_query("")
        self.assertEqual(self.proxy.rowCount(), 3)

    def test_search_pid_and_status(self):
        self.proxy.set_query("300")
        self.assertEqual(self.proxy.rowCount(), 1)
        self.proxy.set_query("僵尸")
        self.assertEqual(self.proxy.rowCount(), 1)
        self.assertEqual(self.proxy.data(self.proxy.index(0, 1)), "300")

    def test_units_update_display_and_keep_numeric_sort(self):
        self.model.set_units(tm.UNIT_DECIMAL)
        self.assertEqual(self.model.data(self.model.index(0, 3)), "94.4 MB")
        self.proxy.sort(3, Qt.SortOrder.DescendingOrder)
        got = [self.proxy.data(self.proxy.index(row, 1)) for row in range(self.proxy.rowCount())]
        self.assertEqual(got, ["10", "2", "300"])

    def test_theme_changes_foreground_colors(self):
        self.model.set_theme(tm.THEMES[tm.THEME_LIGHT])
        hot = self.model.data(self.model.index(1, 2), Qt.ItemDataRole.ForegroundRole)
        self.assertEqual(QColor(hot).name(), tm.THEMES[tm.THEME_LIGHT].amber)
        self.model.set_theme(tm.THEMES[tm.THEME_DARK])
        hot = self.model.data(self.model.index(1, 2), Qt.ItemDataRole.ForegroundRole)
        self.assertEqual(QColor(hot).name(), tm.THEMES[tm.THEME_DARK].amber)


class SampleTests(unittest.TestCase):
    def test_live_sample_contains_sane_system_and_process_data(self):
        worker = tm.MonitorWorker(0.5)
        snap = worker.sample()
        self.assertGreater(len(snap.processes), 1)
        self.assertGreater(snap.memory_total, 0)
        self.assertGreaterEqual(snap.memory_percent, 0)
        self.assertGreaterEqual(snap.disk_percent, 0)
        self.assertTrue(all(p.pid != 0 for p in snap.processes))
        me = next((p for p in snap.processes if p.pid == os.getpid()), None)
        self.assertIsNotNone(me, "own process should be visible")


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dawnos-taskmanager-test-")
        self.settings_path = Path(self.temp.name) / "settings.json"
        self.window = tm.TaskManagerWindow(2.0, settings_path=self.settings_path)
        self.window.worker.stop()  # deterministic: tests push synthetic snapshots

    def tearDown(self):
        self.window.close()
        self.temp.cleanup()

    @staticmethod
    def snapshot():
        return tm.SystemSnapshot(
            timestamp=time.time(), cpu_total=25.0, cpu_per_core=[10.0, 20.0],
            memory_percent=50.0, memory_used=512 * 1024 ** 2,
            memory_total=1024 ** 3, memory_available=512 * 1024 ** 2,
            swap_percent=10.0, disk_percent=50.0,
            disk_used=4 * 1024 ** 3, disk_total=8 * 1024 ** 3,
            processes=[
                tm.ProcessRow(10, "alpha", 2.0, 90 * 1024 ** 2, 1.0, "sleeping", "alice"),
                tm.ProcessRow(2, "python", 90.0, 100 * 1024 ** 2, 3.0, "running", "alice"),
            ],
            swap_used=100 * 1024 ** 2, swap_total=1024 ** 3,
        )

    def test_defaults_pages_and_focus_shortcut_target(self):
        self.assertEqual(self.window.theme.key, tm.THEME_DARK)
        self.assertEqual(self.window.units, tm.UNIT_BINARY)
        self.assertEqual(self.window.current_page, "home")
        self.window._focus_search()
        self.assertEqual(self.window.current_page, "processes")
        self.assertEqual(self.window.page_title.text(), "进程")
        self.window._set_page("settings")
        self.assertEqual(self.window.page_title.text(), "设置")

    def test_theme_and_units_apply_immediately_and_persist(self):
        w = self.window
        w.update_snapshot(self.snapshot())
        self.assertEqual(w.model.data(w.model.index(0, 3)), "90.0 MiB")
        self.assertIn("MiB", w.memory_card.usage.text())
        self.assertIn("逻辑核心", w.cpu_card.subtitle.text())
        self.assertIn("GiB", w.disk_card.subtitle.text())
        self.assertIn("MiB", w.top_card.rows[0].mem.text())
        self.assertEqual(w._theme_choices[tm.THEME_DARK].property("selected"), "true")
        self.assertEqual(w._theme_choices[tm.THEME_LIGHT].property("selected"), "false")

        # Emitting the card signals exercises the same path as a mouse click.
        w._theme_choices[tm.THEME_LIGHT].clicked.emit()
        self.assertEqual(w.theme.key, tm.THEME_LIGHT)
        self.assertEqual(w._theme_choices[tm.THEME_LIGHT].property("selected"), "true")
        self.assertEqual(self.app.palette().color(QPalette.ColorRole.Window).name(), "#f4f6fb")
        # The table header viewport is a native subcontrol: the palette must be
        # light too, not only the QSS.
        self.assertEqual(self.app.palette().color(QPalette.ColorRole.Base).name(), "#ffffff")
        hot = w.model.data(w.model.index(1, 2), Qt.ItemDataRole.ForegroundRole)
        self.assertEqual(QColor(hot).name(), tm.THEMES[tm.THEME_LIGHT].red)

        w.unit_choices[tm.UNIT_DECIMAL].clicked.emit()
        self.assertEqual(w.units, tm.UNIT_DECIMAL)
        self.assertEqual(w.unit_choices[tm.UNIT_DECIMAL].property("selected"), "true")
        self.assertEqual(w.model.data(w.model.index(0, 3)), "94.4 MB")
        self.assertIn("MB", w.memory_card.usage.text())
        self.assertIn("GB", w.disk_card.subtitle.text())
        self.assertIn("MB", w.top_card.rows[0].mem.text())
        self.assertEqual(tm.load_preferences(self.settings_path),
                         tm.Preferences(theme=tm.THEME_LIGHT, units=tm.UNIT_DECIMAL))
        self.assertIn("已保存", w.settings_note.text())

    def test_settings_fall_back_to_default_on_bad_file(self):
        self.window.close()
        self.settings_path.write_text('{"theme":"neon","units":"stone"}', encoding="utf-8")
        self.window = tm.TaskManagerWindow(2.0, settings_path=self.settings_path)
        self.window.worker.stop()
        self.assertEqual(self.window.theme.key, tm.THEME_DARK)
        self.assertEqual(self.window.units, tm.UNIT_BINARY)

    def test_detail_text_uses_selected_units(self):
        binary = tm.ProcessDetailDialog._describe(os.getpid(), tm.UNIT_BINARY)
        decimal = tm.ProcessDetailDialog._describe(os.getpid(), tm.UNIT_DECIMAL)
        self.assertIn("常驻内存", binary)
        self.assertIn("常驻内存", decimal)
        self.assertNotEqual(binary, decimal)


if __name__ == "__main__":
    unittest.main()
