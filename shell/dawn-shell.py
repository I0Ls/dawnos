#!/usr/bin/env python3
"""DawnShell — DawnOS 桌面第 0 步：一个能跑起来的最小 Wayland 合成器。

它不是玩具 demo，而是后面所有东西的地基：
    · 窗口（xdg-shell）能映射、能聚焦、能收键盘
    · 输出（显示器）能初始化、能每帧提交
    · Super+Return 能拉起一个终端
    · 之后 layer-shell（island）、模糊、面板 都挂在这个骨架上

运行方式（两种，都不要在 KDE 会话里直接跑裸 DRM）：

    嵌套模式（推荐，边看边改）：
        WLR_BACKENDS=wayland python dawn-shell.py
        # 或者跑在 X11 桌面里： WLR_BACKENDS=x11 python dawn-shell.py

    真机模式（Ctrl+Alt+F3 切到 TTY 之后）：
        python dawn-shell.py

依赖：wlroots 0.17 + pywlroots==0.17.*（版本必须对齐，见 setup-wlroots.sh）
"""

from __future__ import annotations

import ctypes
import glob
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dawnos_common import config

from pywayland.protocol.wayland import WlKeyboard, WlSeat
from pywayland.server import Display, Listener, Signal
from pywayland.server.eventloop import EventLoop

FdMask = EventLoop.FdMask

from wlroots import ffi, lib
from wlroots.helper import build_compositor
from wlroots.util.clock import Timespec
from wlroots.util.edges import Edges
from wlroots.util.log import log_init
from wlroots.wlr_types import (
    Cursor,
    DataDeviceManager,
    Keyboard,
    Output,
    OutputLayout,
    OutputState,
    Scene,
    SceneBuffer,
    SceneNodeType,
    SceneOutput,
    SceneSurface,
    Seat,
    XCursorManager,
    XdgShell,
)
from wlroots.wlr_types.input_device import ButtonState, InputDeviceType
from wlroots.wlr_types.keyboard import KeyboardModifier
from wlroots.wlr_types.xdg_shell import XdgSurface, XdgSurfaceRole

SUPER = KeyboardModifier.LOGO
log = logging.getLogger("dawn-shell")

# ---------------------------------------------------------------------------
# xkbcommon
#
# pywlroots 的 manylinux wheel 自带一份 libxkbcommon（pywlroots.libs/），而
# PyPI 上的 xkbcommon 包会链接系统里另一份同 SONAME 的库。两份库各自创建
# xkb_keymap，再交给 wlroots 用，会直接段错误（指针看着合法，内部结构不兼容）。
# 所以这里统一走 wheel 自带的那一份：ctypes 调用，指针再交给 pywlroots 的 ffi。
# ---------------------------------------------------------------------------
_xkb_lib: ctypes.CDLL | None = None
_xkb_context = None
_keepalive: list = []


def xkb() -> ctypes.CDLL:
    global _xkb_lib, _xkb_context
    if _xkb_lib is None:
        import wlroots as _wlroots

        pattern = os.path.join(
            os.path.dirname(_wlroots.__file__), "..", "pywlroots.libs",
            "libxkbcommon-*.so.0.0.0",
        )
        paths = glob.glob(pattern)
        if not paths:
            raise RuntimeError(f"找不到 wheel 自带的 libxkbcommon：{pattern}")
        x = ctypes.CDLL(paths[0])
        x.xkb_context_new.restype = ctypes.c_void_p
        x.xkb_context_new.argtypes = [ctypes.c_int]
        x.xkb_keymap_new_from_names.restype = ctypes.c_void_p
        x.xkb_keymap_new_from_names.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
        ]
        x.xkb_keysym_from_name.restype = ctypes.c_uint32
        x.xkb_keysym_from_name.argtypes = [ctypes.c_char_p, ctypes.c_int]
        x.xkb_state_key_get_syms.restype = ctypes.c_int
        x.xkb_state_key_get_syms.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32)),
        ]
        _xkb_context = x.xkb_context_new(0)   # XKB_CONTEXT_NO_FLAGS
        if not _xkb_context:
            raise RuntimeError("xkb_context_new 失败")
        _xkb_lib = x
    return _xkb_lib


class XkbKeymap:
    """wlr_keyboard_set_keymap 只要求一个带 ._keymap 的对象。"""

    def __init__(self, ptr: int):
        self._keymap = ffi.cast("struct xkb_keymap *", ptr)


def new_keymap() -> XkbKeymap:
    ptr = xkb().xkb_keymap_new_from_names(_xkb_context, None, 0)
    if not ptr:
        raise RuntimeError("xkb_keymap_new_from_names 失败")
    keymap = XkbKeymap(ptr)
    _keepalive.append(keymap)      # wlroots 可能不额外 ref，别让它被回收
    return keymap


def keysym_from_name(name: str) -> int:
    return xkb().xkb_keysym_from_name(name.encode(), 0)


def keysyms_for(keyboard: Keyboard, keycode: int) -> list[int]:
    """libinput keycode -> xkb keysym 列表"""
    state = int(ffi.cast("uintptr_t", keyboard._ptr.xkb_state))
    if not state:
        return []
    syms = ctypes.POINTER(ctypes.c_uint32)()
    n = xkb().xkb_state_key_get_syms(state, keycode, ctypes.byref(syms))
    if n <= 0:
        return []
    return [syms[i] for i in range(n)]


class DawnShell:
    def __init__(self, display, backend, allocator, renderer, scene, scene_layout,
                 xdg_shell, cursor, cursor_manager, seat, output_layout):
        self.display = display
        self.backend = backend
        self.allocator = allocator
        self.renderer = renderer
        self.scene = scene
        self.scene_layout = scene_layout
        self.xdg_shell = xdg_shell
        self.cursor = cursor
        self.cursor_manager = cursor_manager
        self.seat = seat
        self.output_layout = output_layout

        self.outputs: list[Output] = []
        self.view_nodes: dict[int, object] = {}     # surface id -> scene node
        self.focused = None                          # 当前聚焦的 Surface
        self._listeners: list = []                   # 防止 Listener 被 GC 回收
        self.views: list[dict] = []                  # 所有受管窗口
        self.island_views: list[dict] = []           # island 的窗口 + 角色
        self.island_pill: tuple[int, int, int, int] | None = None
        self.last_normal = None                      # 上一个普通窗口
        self.grab = None                             # Super+拖动
        self.children: list[subprocess.Popen] = []   # 本合成器拉起的组件
        self.popup_trees: list = []                  # 保持 popup scene tree 引用
        self._request_signals: list = []             # xdg_toplevel 的 C 信号
        self._frame_no = 0
        self.next_window_id = 1
        self.ipc_clients: list[socket.socket] = []
        self._ipc_buf: dict[int, bytes] = {}
        self._ipc_sources: dict[int, object] = {}

        self.cfg = config.load()
        self._cfg_mtime = config.mtime()
        self.panel_height = int(self.cfg["panel"]["height"])
        self.island_margin = int(self.cfg["island"]["margin_top"])

        self.display.get_event_loop().add_signal(
            signal.SIGINT, lambda *_: self.display.terminate(), None
        )
        self.display.get_event_loop().add_signal(
            signal.SIGTERM, lambda *_: self.display.terminate(), None
        )
        self.xdg_shell.new_surface_event.add(Listener(self.on_new_xdg_surface))
        self.backend.new_output_event.add(Listener(self.on_new_output))
        self.backend.new_input_event.add(Listener(self.on_new_input))
        self.cursor.motion_event.add(Listener(self.on_cursor_motion))
        self.cursor.button_event.add(Listener(self.on_cursor_button))
        self.cursor.frame_event.add(Listener(self.on_cursor_frame))
        self.seat.request_set_cursor_event.add(Listener(self.on_request_cursor))

        # 配置热更新：不依赖输出帧事件（空闲时没有帧），用事件循环定时器
        self._cfg_timer = self.display.get_event_loop().add_timer(
            self._on_config_timer, None)
        self._cfg_timer.timer_update(1000)

    # ------------------------------------------------------------------ 窗口
    def on_new_xdg_surface(self, listener, xdg_surface: XdgSurface):
        if xdg_surface.role == XdgSurfaceRole.POPUP:
            self._add_popup(xdg_surface)
            return
        if xdg_surface.role != XdgSurfaceRole.TOPLEVEL:
            return
        tree = Scene.xdg_surface_create(self.scene.tree, xdg_surface)
        xdg_surface.data = tree
        node = tree.node
        surface = xdg_surface.surface
        self.view_nodes[id(surface)] = node

        def on_map(_l, _d):
            view = self._register_view(xdg_surface, node)
            log.info("窗口映射 app_id=%r role=%s size=%dx%d",
                     view["app_id"], view["role"],
                     int(surface.current.width or 0),
                     int(surface.current.height or 0))
            self.layout_all()
            if view["role"] in ("normal", "launcher", "settings"):
                self.focus(xdg_surface)
            if view["role"] != "wallpaper":
                self.raise_overlays()
            self._broadcast_windows()

        def on_unmap(_l, _d):
            view = self._view_by_surface(surface)
            if view is not None:
                view["mapped"] = False
            try:
                seat_focused = self.seat.keyboard_state.focused_surface
            except Exception:  # noqa: BLE001
                seat_focused = None
            was_focused = (self.focused == surface or seat_focused == surface)
            if was_focused:
                self.focused = None
                try:
                    self.seat.keyboard_clear_focus()
                except Exception:  # noqa: BLE001
                    pass
            # 先移除 view，再恢复焦点：unmap 期间不能对它的 scene node 做置顶
            self._drop_view(surface, xdg_surface)
            if was_focused:
                self.focus_last_normal()
            self._broadcast_windows()

        def on_destroy(_l, _d):
            self.view_nodes.pop(id(surface), None)
            self._drop_view(surface, xdg_surface)
            try:
                seat_focused = self.seat.keyboard_state.focused_surface
            except Exception:  # noqa: BLE001
                seat_focused = None
            if self.focused == surface or seat_focused == surface:
                self.focused = None
                try:
                    self.seat.keyboard_clear_focus()
                except Exception:  # noqa: BLE001
                    pass
                self.focus_last_normal()
            self._broadcast_windows()

        # Listener 必须留引用，否则被 GC 回收后事件静默失效
        self._listeners += [
            Listener(on_map),
            Listener(on_unmap),
            Listener(on_destroy),
        ]
        surface.map_event.add(self._listeners[-3])
        surface.unmap_event.add(self._listeners[-2])
        xdg_surface.destroy_event.add(self._listeners[-1])
        self._attach_toplevel_signals(xdg_surface)

    def _attach_toplevel_signals(self, xdg_surface: XdgSurface):
        """CSD 标题栏的拖动/缩放走的是 xdg_toplevel.move/resize 请求。
        pywlroots 没包这两个事件，只能直接挂 C 的 wl_signal。"""
        try:
            toplevel = xdg_surface.toplevel
            if toplevel is None:
                return
            for name, cb in (("request_move", self._on_request_move),
                             ("request_resize", self._on_request_resize),
                             ("request_maximize", self._on_request_maximize),
                             ("set_title", self._on_toplevel_changed),
                             ("set_app_id", self._on_toplevel_changed)):
                sig = Signal(ptr=ffi.addressof(toplevel._ptr.events, name))
                listener = Listener(
                    lambda _l, data, x=xdg_surface, f=cb: f(x, data))
                sig.add(listener)
                self._request_signals.append((sig, listener))
        except Exception:  # noqa: BLE001
            log.exception("挂 xdg_toplevel 信号失败")

    def _on_request_move(self, xdg_surface, data):
        view = self._view_by_surface(xdg_surface.surface)
        if view is not None and view["role"] == "normal":
            self._begin_move(view)

    def _on_request_resize(self, xdg_surface, data):
        view = self._view_by_surface(xdg_surface.surface)
        if view is None or view["role"] != "normal":
            return
        edges = []
        try:
            e = int(data.edges)
        except Exception:  # noqa: BLE001
            e = 0
        if e & int(Edges.TOP):
            edges.append("top")
        if e & int(Edges.BOTTOM):
            edges.append("bottom")
        if e & int(Edges.LEFT):
            edges.append("left")
        if e & int(Edges.RIGHT):
            edges.append("right")
        self._begin_resize(view, edges or ["right", "bottom"])

    def _on_request_maximize(self, xdg_surface, data):
        view = self._view_by_surface(xdg_surface.surface)
        if view is not None and view["role"] == "normal":
            self.toggle_maximize(view)

    def _on_toplevel_changed(self, xdg_surface, data):
        self._broadcast_windows()

    def _add_popup(self, xdg_surface: XdgSurface):
        """菜单/右键/候选框都是 xdg popup。挂到父 surface 的 scene tree 下，
        wlroots 自己算相对位置；popup 不参与窗口布局和焦点管理。"""
        try:
            popup = xdg_surface.popup
            parent = popup.parent if popup is not None else None
            parent_tree = getattr(parent, "data", None) if parent is not None else None
            tree = Scene.xdg_surface_create(parent_tree or self.scene.tree,
                                            xdg_surface)
        except Exception:  # noqa: BLE001
            log.exception("popup 创建失败")
            return

        xdg_surface.data = tree
        self.popup_trees.append(tree)

        def on_destroy(_l, _d):
            try:
                self.popup_trees.remove(tree)
            except ValueError:
                pass

        listener = Listener(on_destroy)
        self._listeners.append(listener)
        xdg_surface.destroy_event.add(listener)
        log.info("popup 映射")

    # ------------------------------------------------------------- 窗口策略
    def output_size(self) -> tuple[int, int]:
        for output in self.outputs:
            mode = output.current_mode          # 是 property，不是方法
            if mode and mode.width and mode.height:
                return mode.width, mode.height
        return 1920, 1080

    APP_TITLE = "Dawn Island · 破晓岛"

    def _island_role(self, title: str, w: int, h: int) -> str:
        """island 有多个无边框 toplevel。Wayland 不提供角色字段，
        只能用标题/尺寸做第一版分类；以后可以在 island 侧改成单窗口或 layer-shell。"""
        if title.endswith("电量"):
            return "battery"
        if title.endswith("设置"):
            return "settings"
        if title and title != self.APP_TITLE and title.startswith(self.APP_TITLE):
            return "pill"          # 标题带版本号的那个是主胶囊
        if w == 540 and h == 118:
            return "banner"
        if w == 208 and h == 38:
            return "osd"
        if w == 560:
            return "charge"
        return "other"             # 开场动画 / 节日覆盖层等

    def _app_id(self, xdg_surface: XdgSurface) -> str:
        try:
            toplevel = xdg_surface.toplevel
            return (toplevel.app_id or "") if toplevel else ""
        except Exception:  # noqa: BLE001
            return ""

    def _title(self, xdg_surface: XdgSurface) -> str:
        try:
            toplevel = xdg_surface.toplevel
            return (toplevel.title or "") if toplevel else ""
        except Exception:  # noqa: BLE001
            return ""

    def _role_for(self, xdg_surface: XdgSurface, w: int, h: int) -> str:
        app_id = self._app_id(xdg_surface)
        if app_id == "dawn-island":
            return self._island_role(self._title(xdg_surface), w, h)
        if app_id in ("dawn-wallpaper", "dawn-panel",
                      "dawn-launcher", "dawn-settings"):
            return app_id[5:]
        return "normal"

    def _register_view(self, xdg_surface: XdgSurface, node) -> dict:
        surface = xdg_surface.surface
        existing = self._view_by_surface(surface)
        if existing is not None:
            existing.update({"node": node, "xdg": xdg_surface, "mapped": True})
            return existing
        w = int(surface.current.width or 0)
        h = int(surface.current.height or 0)
        app_id = self._app_id(xdg_surface)
        role = self._role_for(xdg_surface, w, h)
        view = {"surface": surface, "xdg": xdg_surface, "node": node,
                "app_id": app_id, "role": role, "pos": None, "want": None,
                "mapped": True}
        self.views.append(view)
        if role in ("pill", "banner", "osd", "charge", "battery", "other"):
            self.island_views.append(view)
        if role == "normal":
            self.last_normal = xdg_surface
            view["wid"] = self.next_window_id
            self.next_window_id += 1
            ow, oh = self.output_size()
            if w and h:
                # 新窗口从中间偏左上开始，连续开窗略微错开
                n = sum(1 for v in self.views if v["role"] == "normal")
                off = ((n - 1) % 6) * 26
                x = max(0, (ow - w) // 2 + off - 65)
                y = max(0, (oh - self.panel_height - h) // 2 + off - 65)
                self._move_if_needed(view, x, y)
        return view

    def _drop_view(self, surface, xdg_surface=None):
        def keep(view):
            if view["surface"] is surface:
                return False
            if xdg_surface is not None and view.get("xdg") is xdg_surface:
                return False
            return True

        self.views = [v for v in self.views if keep(v)]
        self.island_views = [v for v in self.island_views if keep(v)]
        if self.grab and not keep(self.grab["view"]):
            self.grab = None
        if not any(v["role"] == "pill" for v in self.island_views):
            self.island_pill = None

    def _view_by_surface(self, surface):
        for view in self.views:
            if view["surface"] is surface:
                return view
        return None

    def _view_by_role(self, role: str):
        for view in self.views:
            if view["role"] == role:
                return view
        return None

    def raise_overlays(self):
        """普通窗口之上依次：面板 → 启动器/设置 → 岛。壁纸永远在最底层。
        只碰仍 mapped 的 view，避免在 unmap/destroy 期间触碰已失效的 scene node。"""
        for role in ("panel", "launcher", "settings"):
            view = self._view_by_role(role)
            if view is not None and view.get("mapped"):
                view["node"].raise_to_top()
        for view in self.island_views:
            if view.get("mapped"):
                view["node"].raise_to_top()

    def _on_config_timer(self, _data):
        try:
            if self.poll_config():
                self.layout_all()
                self.raise_overlays()
        finally:
            self._cfg_timer.timer_update(1000)

    def poll_config(self) -> bool:
        m = config.mtime()
        if m == self._cfg_mtime:
            return False
        self._cfg_mtime = m
        self.cfg = config.load()
        self.panel_height = int(self.cfg["panel"]["height"])
        self.island_margin = int(self.cfg["island"]["margin_top"])
        log.info("配置已重新加载：panel=%d island_margin=%d",
                 self.panel_height, self.island_margin)
        return True

    # ------------------------------------------------------------- 任务栏 IPC
    def setup_ipc(self):
        session = os.environ.get("DAWN_SESSION", "default")
        path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"),
                            f"dawn-shell-{session}.sock")
        self._ipc_path = path
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError:
            pass
        self.ipc_server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.ipc_server.setblocking(False)
        self.ipc_server.bind(path)
        self.ipc_server.listen(8)
        self._ipc_accept_source = self.display.get_event_loop().add_fd(
            self.ipc_server.fileno(), self._on_ipc_accept,
            FdMask.WL_EVENT_READABLE)

    def _on_ipc_accept(self, fd, mask, data):
        try:
            conn, _addr = self.ipc_server.accept()
        except BlockingIOError:
            return
        except OSError:
            return
        conn.setblocking(False)
        self.ipc_clients.append(conn)
        cfd = conn.fileno()
        self._ipc_buf[cfd] = b""
        self._ipc_sources[cfd] = self.display.get_event_loop().add_fd(
            cfd, self._on_ipc_read, FdMask.WL_EVENT_READABLE, conn)
        self._broadcast_windows()

    def _on_ipc_read(self, fd, mask, conn):
        try:
            data = conn.recv(4096)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:
            self._ipc_disconnect(conn)
            return
        buf = self._ipc_buf.get(fd, b"") + data
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            if line.strip():
                self._handle_ipc(line)
        self._ipc_buf[fd] = buf

    def _ipc_disconnect(self, conn):
        cfd = conn.fileno()
        try:
            if cfd in self._ipc_sources:
                self._ipc_sources.pop(cfd).remove()
        except Exception:  # noqa: BLE001
            pass
        try:
            conn.close()
        except OSError:
            pass
        try:
            self.ipc_clients.remove(conn)
        except ValueError:
            pass
        self._ipc_buf.pop(cfd, None)

    def _handle_ipc(self, line: bytes):
        try:
            msg = json.loads(line.decode("utf-8", errors="ignore"))
        except Exception:  # noqa: BLE001
            return
        wid = msg.get("id")
        view = next((v for v in self.views if v.get("wid") == wid), None)
        if view is None:
            return
        if msg.get("type") == "activate":
            try:
                self.focus(view["xdg"])
                self.raise_overlays()
            except Exception:  # noqa: BLE001
                pass
        elif msg.get("type") == "close":
            try:
                view["xdg"].send_close()
            except Exception:  # noqa: BLE001
                pass

    def _broadcast_windows(self):
        if not self.ipc_clients:
            return
        wins = []
        for view in self.views:
            if view["role"] != "normal" or not view.get("mapped"):
                continue
            wins.append({
                "id": view.get("wid"),
                "title": self._title(view["xdg"]),
                "app_id": view["app_id"],
                "focused": view["surface"] == self.focused,
            })
        msg = (json.dumps({"type": "windows", "windows": wins},
                          ensure_ascii=False) + "\n").encode("utf-8")
        dead = []
        for conn in list(self.ipc_clients):
            try:
                conn.send(msg)
            except Exception:  # noqa: BLE001
                dead.append(conn)
        for conn in dead:
            self._ipc_disconnect(conn)

    def shutdown_ipc(self):
        msg = b'{"type": "shutdown"}\n'
        for conn in list(self.ipc_clients):
            try:
                conn.send(msg)
            except Exception:  # noqa: BLE001
                pass
            self._ipc_disconnect(conn)
        try:
            self.ipc_server.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            os.unlink(self._ipc_path)
        except OSError:
            pass

    @staticmethod
    def _want_size(view: dict, w: int, h: int) -> bool:
        if view.get("want") == (w, h):
            return False
        view["want"] = (w, h)
        return True

    def layout_all(self):
        ow, oh = self.output_size()

        wallpaper = self._view_by_role("wallpaper")
        if wallpaper is not None:
            if self._want_size(wallpaper, ow, oh):
                log.info("壁纸 configure %dx%d", ow, oh)
                wallpaper["xdg"].set_size(ow, oh)
            self._move_if_needed(wallpaper, 0, 0)
            wallpaper["node"].lower_to_bottom()

        panel = self._view_by_role("panel")
        if panel is not None:
            if self._want_size(panel, ow, self.panel_height):
                log.info("面板 configure %dx%d @ y=%d", ow, self.panel_height,
                         max(0, oh - self.panel_height))
                panel["xdg"].set_size(ow, self.panel_height)
            self._move_if_needed(panel, 0, max(0, oh - self.panel_height))

        for role in ("launcher", "settings"):
            view = self._view_by_role(role)
            if view is None:
                continue
            cur = view["surface"].current
            w, h = int(cur.width or 0), int(cur.height or 0)
            if w and h:
                self._move_if_needed(
                    view, max(0, (ow - w) // 2), max(0, (oh - h) // 2))

        # island 自己按内容伸缩，每帧重算
        self.layout_island()

    def layout_island(self):
        """island 的窗口位置由合成器决定；每帧按当前尺寸重算，跟得上胶囊伸缩。"""
        if not self.island_views:
            return
        ow, oh = self.output_size()
        pill = None
        for view in self.island_views:
            if view["role"] == "pill":
                pill = view
                break

        pill_rect = self.island_pill
        if pill is not None:
            cur = pill["surface"].current
            pw, ph = int(cur.width or 0), int(cur.height or 0)
            if pw and ph:
                px = max(0, (ow - pw) // 2)
                py = self.island_margin
                self._move_if_needed(pill, px, py)
                pill_rect = (px, py, pw, ph)
                self.island_pill = pill_rect

        for view in self.island_views:
            if view is pill:
                continue
            cur = view["surface"].current
            w, h = int(cur.width or 0), int(cur.height or 0)
            if not w or not h:
                continue
            role = view["role"]
            if role in ("banner", "osd", "charge", "battery"):
                x = max(0, (ow - w) // 2)
                y = (pill_rect[1] + pill_rect[3] + 8) if pill_rect else 56
            else:                       # 开场动画 / 节日覆盖层：屏幕居中
                x = max(0, (ow - w) // 2)
                y = max(0, (oh - h) // 2)
            self._move_if_needed(view, x, y)

    @staticmethod
    def _move_if_needed(view: dict, x: int, y: int):
        if view["pos"] != (x, y):
            view["node"].set_position(x, y)
            view["pos"] = (x, y)

    def focus(self, xdg_surface: XdgSurface):
        surface = xdg_surface.surface
        view = self._view_by_surface(surface)
        if view is not None and view["role"] in ("wallpaper", "panel"):
            return                      # 壁纸/面板不抢键盘
        if view is not None and view["role"] == "normal":
            self.last_normal = xdg_surface

        prev = self.seat.keyboard_state.focused_surface
        if prev == surface:
            # 座位已经在这个 surface 上：仍要记住并广播，任务栏才能标成当前窗口
            self.focused = surface
            self._broadcast_windows()
            return
        if prev is not None:
            old = XdgSurface.try_from_surface(prev)
            if old:
                old.set_activated(False)
        xdg_surface.set_activated(True)
        if view is not None:
            view["node"].raise_to_top()
        kb = self.seat.get_keyboard()
        if kb is not None:
            self.seat.keyboard_notify_enter(surface, kb)
        self.focused = surface
        self._broadcast_windows()

    def focus_last_normal(self):
        """启动器/设置关掉后，把键盘还给一个仍然映射着的普通窗口。
        绝不能 focus 刚 unmap 的 surface——wlroots 会段错误。"""
        for view in reversed(self.views):
            if view["role"] != "normal" or not view.get("mapped"):
                continue
            try:
                self.focus(view["xdg"])
                self.raise_overlays()
                return
            except Exception:  # noqa: BLE001
                continue
        self.last_normal = None

    # ------------------------------------------------------------------ 输出
    def on_new_output(self, listener, output: Output):
        output.init_render(self.allocator, self.renderer)
        state = OutputState()
        state.set_enabled(True)
        if mode := output.preferred_mode():
            state.set_mode(mode)
        output.commit(state)
        state.finish()

        self.outputs.append(output)
        log_output = self.output_layout.add_auto(output)
        if not log_output:
            log.warning("输出加入布局失败")
            return

        output.frame_event.add(Listener(self.on_frame))
        scene_output = SceneOutput.create(self.scene, output)
        if self.scene_layout:
            self.scene_layout.add_output(log_output, scene_output)
        log.info("新输出已就绪")

    def on_frame(self, listener, data):
        # 壁纸/面板/岛都会随配置或内容变化，每帧按当前尺寸重算（内部有去重）
        self.layout_all()
        # 每个输出各自提交；以前只提交 outputs[0]，接第二个屏就黑
        now = Timespec.get_monotonic_time()
        for output in self.outputs:
            scene_output = self.scene.get_scene_output(output)
            if scene_output is None:
                continue
            if scene_output.commit():
                scene_output.send_frame_done(now)

    # ------------------------------------------------------------------ 输入
    def on_new_input(self, listener, device):
        if device.type == InputDeviceType.POINTER:
            self.cursor.attach_input_device(device)
            self.cursor_manager.load(1.0)
            self.cursor.set_xcursor(self.cursor_manager, "left_ptr")
        elif device.type == InputDeviceType.KEYBOARD:
            self.setup_keyboard(device)

        caps = WlSeat.capability.pointer
        if self.seat.get_keyboard() is not None:
            caps |= WlSeat.capability.keyboard
        self.seat.set_capabilities(caps)

    def setup_keyboard(self, device):
        keyboard = Keyboard.from_input_device(device)
        keyboard.set_keymap(new_keymap())
        keyboard.set_repeat_info(25, 600)
        self.seat.set_keyboard(keyboard)

        key_listener = Listener(lambda l, e, kb=keyboard: self.on_key(kb, l, e))
        mod_listener = Listener(lambda l, _e, kb=keyboard: self.on_modifiers(kb))
        keyboard.key_event.add(key_listener)
        keyboard.modifiers_event.add(mod_listener)
        self._listeners += [key_listener, mod_listener]

    def on_modifiers(self, keyboard: Keyboard):
        self.seat.set_keyboard(keyboard)
        self.seat.keyboard_notify_modifiers(keyboard.modifiers)

    def on_key(self, keyboard: Keyboard, listener, event):
        if event.state == WlKeyboard.key_state.pressed and (keyboard.modifier & SUPER):
            keycode = event.keycode + 8
            for sym in keysyms_for(keyboard, keycode):
                if self.handle_binding(sym):
                    return
        self.seat.set_keyboard(keyboard)
        self.seat.keyboard_notify_key(event)

    def terminal_command(self) -> str:
        candidates = [os.environ.get("DAWN_TERMINAL"),
                      "foot", "konsole", "kitty", "alacritty", "xterm"]
        for cmd in candidates:
            if cmd and shutil.which(cmd):
                return cmd
        return os.environ.get("DAWN_TERMINAL", "foot")

    def handle_binding(self, keysym: int) -> bool:
        if keysym == keysym_from_name("Return"):
            self.spawn(self.terminal_command())
            return True
        if keysym == keysym_from_name("space"):
            self.spawn_py("desktop/panel/ctl.py", "toggle-launcher")
            return True
        if keysym == keysym_from_name("comma"):
            self.spawn_py("desktop/settings/settings.py")
            return True
        if keysym == keysym_from_name("q"):
            self.close_focused()
            return True
        if keysym == keysym_from_name("f"):
            self.toggle_maximize()
            return True
        if keysym == keysym_from_name("Escape"):
            self.display.terminate()
            return True
        return False

    def close_focused(self):
        if self.focused is None:
            return
        try:
            xdg = XdgSurface.try_from_surface(self.focused)
            if xdg is not None:
                xdg.send_close()
        except Exception:  # noqa: BLE001
            pass

    def spawn(self, cmd):
        """拉起客户端；WAYLAND_DISPLAY 已在 add_socket 时写入环境"""
        if isinstance(cmd, str):
            cmd = [cmd]
        try:
            log.info("启动 %s", " ".join(cmd))
            proc = subprocess.Popen(cmd, env=os.environ.copy())
            self.children.append(proc)
        except FileNotFoundError:
            log.error("找不到可执行文件 %s", cmd[0])

    def spawn_py(self, rel: str, *args):
        self.spawn(["/usr/bin/python3", str(REPO_ROOT / rel), *args])

    def spawn_components(self):
        if not self.cfg["desktop"].get("spawn_components", True):
            return
        self.spawn_py("desktop/wallpaper/wallpaper.py")
        self.spawn_py("desktop/panel/panel.py")

    def terminate_children(self):
        for proc in self.children:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:  # noqa: BLE001
                    pass
        deadline = time.monotonic() + 1.5
        for proc in self.children:
            remain = max(0.0, deadline - time.monotonic())
            try:
                proc.wait(timeout=remain)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        self.children.clear()

    # ------------------------------------------------------------------ 指针
    def surface_at(self, x: float, y: float):
        """布局坐标 -> 该处最上层 surface 及表面内坐标"""
        hit = self.scene.tree.node.node_at(x, y)
        if hit is None:
            return None, 0.0, 0.0
        node, sx, sy = hit
        if node.type != SceneNodeType.BUFFER:
            return None, 0.0, 0.0
        buffer = SceneBuffer.from_node(node)
        if buffer is None:
            return None, 0.0, 0.0
        scene_surface = SceneSurface.from_buffer(buffer)
        if scene_surface is None:
            return None, 0.0, 0.0
        return scene_surface.surface, sx, sy

    BTN_LEFT = 0x110
    BTN_RIGHT = 0x111

    def on_cursor_motion(self, listener, event):
        self.cursor.move(event.delta_x, event.delta_y,
                         input_device=event.pointer.base)

        # Super+左键拖动 / Super+右键改大小
        if self.grab is not None:
            if self.grab.get("mode") == "resize":
                self._do_resize()
            else:
                self._do_move()
            return

        # 不发 pointer enter/motion，客户端永远收不到鼠标，窗口点不动
        surface, sx, sy = self.surface_at(self.cursor.x, self.cursor.y)
        if surface is None:
            self.seat.pointer_clear_focus()
        else:
            self.seat.pointer_notify_enter(surface, sx, sy)
            self.seat.pointer_notify_motion(event.time_msec, sx, sy)

    def _do_move(self):
        view = self.grab["view"]
        x = int(self.cursor.x + self.grab["dx"])
        y = int(self.cursor.y + self.grab["dy"])
        if view["pos"] != (x, y):
            view["node"].set_position(x, y)
            view["pos"] = (x, y)

    def _do_resize(self):
        g = self.grab
        view = g["view"]
        dx = self.cursor.x - g["start"][0]
        dy = self.cursor.y - g["start"][1]
        x, y, w, h = g["geom"]
        edges = g["edges"]

        if "left" in edges:
            x += dx
            w -= dx
        if "right" in edges:
            w += dx
        if "top" in edges:
            y += dy
            h -= dy
        if "bottom" in edges:
            h += dy

        minw, minh = 220, 140
        if w < minw:
            if "left" in edges:
                x -= (minw - w)
            w = minw
        if h < minh:
            if "top" in edges:
                y -= (minh - h)
            h = minh
        x, y = max(0, int(x)), max(0, int(y))
        w, h = int(w), int(h)

        if view["pos"] != (x, y):
            view["node"].set_position(x, y)
            view["pos"] = (x, y)
        if g.get("last") != (w, h):
            g["last"] = (w, h)
            view["xdg"].set_size(w, h)     # 客户端下一次 commit 生效

    def _begin_move(self, view):
        self.focus(view["xdg"])
        self.raise_overlays()
        node = view["node"]
        self.grab = {
            "mode": "move",
            "view": view,
            "dx": node.x - self.cursor.x,
            "dy": node.y - self.cursor.y,
        }

    def _begin_resize(self, view, edges=None):
        cur = view["surface"].current
        w, h = int(cur.width or 0), int(cur.height or 0)
        if not w or not h:
            return
        self.focus(view["xdg"])
        self.raise_overlays()
        node = view["node"]
        x, y = node.x, node.y
        if edges is None:
            m = 14
            edges = []
            if self.cursor.x <= x + m:
                edges.append("left")
            if self.cursor.x >= x + w - m:
                edges.append("right")
            if self.cursor.y <= y + m:
                edges.append("top")
            if self.cursor.y >= y + h - m:
                edges.append("bottom")
            if not edges:
                edges = ["right", "bottom"]
        else:
            edges = list(edges)
        self.grab = {
            "mode": "resize",
            "view": view,
            "edges": edges,
            "start": (self.cursor.x, self.cursor.y),
            "geom": (x, y, w, h),
            "last": (w, h),
        }

    def toggle_maximize(self, view=None):
        if view is None:
            if self.focused is None:
                return
            view = self._view_by_surface(self.focused)
        if view is None or view["role"] != "normal":
            return
        xdg = view["xdg"]
        node = view["node"]
        ow, oh = self.output_size()
        if view.get("maximized"):
            x, y, w, h = view.get("restore") or (60, 60, 800, 600)
            xdg.set_maximized(False)
            node.set_position(int(x), int(y))
            view["pos"] = (int(x), int(y))
            xdg.set_size(int(w), int(h))
            view["maximized"] = False
        else:
            cur = view["surface"].current
            w, h = int(cur.width or 0), int(cur.height or 0)
            view["restore"] = (node.x, node.y, w, h)
            xdg.set_maximized(True)
            node.set_position(0, 0)
            view["pos"] = (0, 0)
            xdg.set_size(ow, max(140, oh - self.panel_height))
            view["maximized"] = True

    def on_cursor_button(self, listener, event):
        kb = self.seat.get_keyboard()
        super_down = bool(kb is not None and (kb.modifier & SUPER))
        alt_down = bool(kb is not None and (kb.modifier & KeyboardModifier.ALT))
        pressed = event.button_state == ButtonState.PRESSED

        if (super_down or alt_down) and self.grab is None and pressed:
            surface, _sx, _sy = self.surface_at(self.cursor.x, self.cursor.y)
            view = self._view_by_surface(surface) if surface else None
            if view is not None and view["role"] == "normal":
                if event.button == self.BTN_LEFT:
                    self._begin_move(view)
                    return
                if event.button == self.BTN_RIGHT and super_down:
                    self._begin_resize(view)
                    return

        if not pressed and self.grab is not None:
            if event.button in (self.BTN_LEFT, self.BTN_RIGHT):
                self.grab = None
                return

        # 单击就聚焦（KDE/GNOME 的默认行为）
        if pressed and event.button == self.BTN_LEFT and not (super_down or alt_down):
            surface, _sx, _sy = self.surface_at(self.cursor.x, self.cursor.y)
            view = self._view_by_surface(surface) if surface else None
            if view is not None and view["role"] in ("normal", "launcher", "settings"):
                self.focus(view["xdg"])
                self.raise_overlays()

        self.seat.pointer_notify_button(event.time_msec, event.button,
                                        event.button_state)
        self.seat.pointer_notify_frame()

    def on_cursor_frame(self, listener, event):
        self.seat.pointer_notify_frame()

    def on_request_cursor(self, listener, event):
        self.cursor.set_surface(event.surface, event.hotspot)


def main() -> int:
    log_init(logging.INFO)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")

    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY") is None):
        log.info("检测到已有显示会话；建议用嵌套模式：WLR_BACKENDS=wayland %s", sys.argv[0])

    with Display() as display:
        _, allocator, renderer, backend, _ = build_compositor(display)
        DataDeviceManager(display)          # 剪贴板；保持引用防止被回收
        xdg_shell = XdgShell(display)

        with (OutputLayout() as output_layout,
              Cursor(output_layout) as cursor,
              XCursorManager(None, 24) as xcursor_manager,
              Seat(display, "seat0") as seat):
            scene = Scene()
            scene_layout = scene.attach_output_layout(output_layout)

            shell = DawnShell(display, backend, allocator, renderer, scene,
                              scene_layout, xdg_shell, cursor, xcursor_manager,
                              seat, output_layout)

            socket = display.add_socket()
            # 关键：把本合成器的 socket 写进环境，否则 Super+Return 拉起的
            # 子进程会继承外层会话（KDE）的 WAYLAND_DISPLAY，连到别处去。
            os.environ["WAYLAND_DISPLAY"] = socket.decode()
            os.environ["DAWN_SESSION"] = socket.decode()
            shell.setup_ipc()
            log.info("Wayland socket: %s", socket.decode())
            log.info("会话：%s，任务栏 IPC：%s", socket.decode(), shell._ipc_path)
            log.info("子进程请用： WAYLAND_DISPLAY=%s <程序>", socket.decode())
            log.info("嵌套运行： WLR_BACKENDS=wayland %s", sys.argv[0])
            log.info("快捷键：Super+Enter 终端 / Super+Space 启动器 / "
                     "Super+, 设置 / Super+Q 关窗 / Super+Esc 退出")

            shell.spawn_components()
            with backend:
                display.run()
            shell.shutdown_ipc()
            shell.terminate_children()
    return 0


if __name__ == "__main__":
    sys.exit(main())
