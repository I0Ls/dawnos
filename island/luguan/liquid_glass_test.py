import sys
import time
import math
import ctypes
import argparse
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import glfw
from OpenGL.GL import *

import luguan
from luguan import (
    Context, Tensor, Stream, liquid_glass, image_blur, matmul, vector_add,
    transpose, parallel_for, batch_collision_check, conv2d,
    reduce_sum, reduce_max, reduce_min, reduce_mean, reduce_prod,
    elementwise_add, elementwise_sub, elementwise_mul, elementwise_div,
    elementwise_sin, elementwise_cos, elementwise_tan, elementwise_atan,
    elementwise_atan2, elementwise_abs, elementwise_floor, elementwise_clip,
    elementwise_pow, elementwise_sqrt, elementwise_exp, elementwise_log,
    ShapeError, GLException,
)
from lg_font import FONT8X8

PANEL_W = 380            
BG_W, BG_H = 960, 540    




VERT_SRC = """
#version 430 core
layout(location = 0) in vec2 a_pos;
layout(location = 1) in vec2 a_uv;
uniform vec2 u_res;   // 窗口分辨率
uniform vec4 u_quad;  // 屏幕坐标 (x, y, w, h)，y 向下
uniform vec4 u_uv;    // uv 矩形 (u0, v0, du, dv)
out vec2 v_uv;
void main() {
    vec2 p = u_quad.xy + a_pos * u_quad.zw;
    vec2 ndc = vec2(p.x / u_res.x * 2.0 - 1.0, 1.0 - p.y / u_res.y * 2.0);
    gl_Position = vec4(ndc, 0.0, 1.0);
    v_uv = u_uv.xy + a_pos * u_uv.zw;
}
"""

FRAG_SRC = """
#version 430 core
in vec2 v_uv;
uniform sampler2D u_tex;
uniform int u_usetex;  // 0=纯色 1=纹理采样
uniform vec4 u_color;
out vec4 fragColor;
void main() {
    if (u_usetex == 1) {
        fragColor = texture(u_tex, v_uv) * u_color;
    } else {
        fragColor = u_color;
    }
}
"""


def compile_program(vsrc, fsrc):
    v = glCreateShader(GL_VERTEX_SHADER)
    glShaderSource(v, vsrc)
    glCompileShader(v)
    if not glGetShaderiv(v, GL_COMPILE_STATUS):
        raise RuntimeError("vert: " + glGetShaderInfoLog(v).decode())
    f = glCreateShader(GL_FRAGMENT_SHADER)
    glShaderSource(f, fsrc)
    glCompileShader(f)
    if not glGetShaderiv(f, GL_COMPILE_STATUS):
        raise RuntimeError("frag: " + glGetShaderInfoLog(f).decode())
    p = glCreateProgram()
    glAttachShader(p, v)
    glAttachShader(p, f)
    glLinkProgram(p)
    if not glGetProgramiv(p, GL_LINK_STATUS):
        raise RuntimeError("link: " + glGetProgramInfoLog(p).decode())
    glDeleteShader(v)
    glDeleteShader(f)
    return p


def make_quad_vao():
    vao = glGenVertexArrays(1)
    glBindVertexArray(vao)
    data = np.array([0, 0, 0, 0, 1, 0, 1, 0, 0, 1, 0, 1, 1, 1, 1, 1], np.float32)
    vbo = glGenBuffers(1)
    glBindBuffer(GL_ARRAY_BUFFER, vbo)
    glBufferData(GL_ARRAY_BUFFER, data.nbytes, data, GL_STATIC_DRAW)
    stride = 16
    glEnableVertexAttribArray(0)
    glVertexAttribPointer(0, 2, GL_FLOAT, False, stride, ctypes.c_void_p(0))
    glEnableVertexAttribArray(1)
    glVertexAttribPointer(1, 2, GL_FLOAT, False, stride, ctypes.c_void_p(8))
    glBindVertexArray(0)
    return vao


def make_font_texture():
    codes = list(range(32, 127))
    w, h = len(codes) * 8, 8
    buf = bytearray(w * h)
    for gi, code in enumerate(codes):
        rows = FONT8X8.get(code, (0,) * 8)
        for r in range(8):
            b = rows[r] if r < len(rows) else 0
            for c in range(8):
                if b & (0x80 >> c):
                    buf[r * w + gi * 8 + c] = 255
    tex = glGenTextures(1)
    glBindTexture(GL_TEXTURE_2D, tex)
    glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
    glTexImage2D(GL_TEXTURE_2D, 0, GL_R8, w, h, 0, GL_RED, GL_UNSIGNED_BYTE, bytes(buf))
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
    return tex, w, h


def downscale(img, scale):
    """双线性下采样背景图（scipy 可用则用，否则最邻近降级）"""
    if scale >= 1.0:
        return img
    try:
        from scipy import ndimage
        h, w = img.shape[:2]
        ny, nx = max(1, int(round(h * scale))), max(1, int(round(w * scale)))
        return ndimage.zoom(img, (ny / h, nx / w, 1.0), order=1).astype(np.float32)
    except Exception:
        step = int(round(1.0 / scale))
        step = max(1, step)
        return img[::step, ::step]


def generate_background(W=BG_W, H=BG_H):
    """程序化生成彩色背景，给玻璃折射提供内容"""
    y, x = np.mgrid[0:H, 0:W]
    r = np.clip(0.5 + 0.5 * np.sin(x / 70.0 + 1.2), 0, 1)
    g = np.clip(0.5 + 0.5 * np.sin((x + y) / 110.0), 0, 1)
    b = np.clip(0.5 + 0.5 * np.sin(y / 60.0 + 0.5) + 0.15 * np.sin(x / 160.0), 0, 1)
    img = np.stack([r, g, b], axis=-1).astype(np.float32)

    spots = [
        (180, 120, 120, (1.00, 0.55, 0.35)),
        (760, 420, 130, (0.35, 0.60, 1.00)),
        (500, 90, 90, (0.55, 1.00, 0.65)),
        (250, 430, 100, (0.90, 0.40, 0.80)),
        (820, 120, 90, (0.30, 0.90, 0.90)),
    ]
    for (sx, sy, sr, col) in spots:
        d = np.sqrt((x - sx) ** 2 + (y - sy) ** 2)
        m = np.exp(-(d * d) / (2.0 * sr * sr))[..., None]
        img = img + m * np.array(col, dtype=np.float32) * 0.5

    chk = ((x // 40 + y // 40) % 2).astype(np.float32)[..., None]
    img = img * (0.94 + 0.06 * chk)

    vx = (x - W / 2) / (W / 2)
    vy = (y - H / 2) / (H / 2)
    vig = 1.0 - 0.35 * np.clip(np.sqrt(vx * vx + vy * vy), 0, 1)[..., None]
    img = img * vig

    return np.clip(img, 0, 1).astype(np.float32)


# ============================== 极简 IMGUI ==============================

class UI:
    """极简立即模式 UI：按钮 / 复选框 / 滑动条 / 文字，纯 OpenGL 绘制"""

    SCALE = 1.5  # 文字放大倍率（8px 位图 * 1.5 = 12px）

    def __init__(self, prog, vao, font_tex, font_w):
        self.prog, self.vao = prog, vao
        self.font_tex, self.font_w = font_tex, font_w
        self.u_res = glGetUniformLocation(prog, 'u_res')
        self.u_quad = glGetUniformLocation(prog, 'u_quad')
        self.u_uv = glGetUniformLocation(prog, 'u_uv')
        self.u_color = glGetUniformLocation(prog, 'u_color')
        self.u_usetex = glGetUniformLocation(prog, 'u_usetex')
        self.res = (1280, 840)
        self._mx = self._my = 0
        self._down = False
        self._prev_down = False
        self._drag = None      # 正在拖动的控件 id
        self._armed = set()    # 按下的按钮
        self._next_id = 0

    def begin(self, res, mx, my, down):
        self.res = res
        self._mx, self._my = mx, my
        self._prev_down = self._down
        self._down = down
        if not down:
            self._drag = None

    def _bind(self):
        glUseProgram(self.prog)
        glBindVertexArray(self.vao)
        glUniform2f(self.u_res, self.res[0], self.res[1])

    def _quad(self, x, y, w, h, color, tex=None, uv=(0, 0, 1, 1)):
        self._bind()
        glUniform4f(self.u_quad, x, y, w, h)
        glUniform4f(self.u_uv, *uv)
        glUniform4f(self.u_color, *color)
        if tex is None:
            glUniform1i(self.u_usetex, 0)
            glBindTexture(GL_TEXTURE_2D, 0)
        else:
            glUniform1i(self.u_usetex, 1)
            glBindTexture(GL_TEXTURE_2D, tex)
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4)

    def rect(self, x, y, w, h, color):
        self._quad(x, y, w, h, color)

    def border(self, x, y, w, h, color, t=1):
        self.rect(x, y, w, t, color)
        self.rect(x, y + h - t, w, t, color)
        self.rect(x, y, t, h, color)
        self.rect(x + w - t, y, t, h, color)

    def text(self, x, y, s, color=(0.9, 0.95, 1.0, 1.0), scale=SCALE):
        cs = 8 * scale
        for ch in s:
            c = ord(ch)
            if 32 <= c < 127:
                gi = c - 32
                u0 = gi * 8 / self.font_w
                u1 = (gi * 8 + 8) / self.font_w
                self._quad(x, y, cs, cs, color, self.font_tex, (u0, 0, u1 - u0, 1.0))
                x += cs
            else:
                x += cs

    def text_w(self, s, scale=SCALE):
        return len(s) * 8 * scale

    def _hit(self, x, y, w, h):
        return x <= self._mx <= x + w and y <= self._my <= y + h

    def _button_logic(self, x, y, w, h):
        cid = self._next_id
        self._next_id += 1
        hover = self._hit(x, y, w, h)
        clicked = False
        if self._down and hover:
            self._armed.add(cid)
        elif not self._down:
            if cid in self._armed and hover:
                clicked = True
            self._armed.discard(cid)
        return clicked

    def button(self, x, y, w, h, label, active=False):
        hover = self._hit(x, y, w, h)
        clicked = self._button_logic(x, y, w, h)
        if active:
            col = (0.30, 0.62, 0.85, 1.0)
        elif hover and self._down:
            col = (0.10, 0.20, 0.34, 1.0)
        elif hover:
            col = (0.20, 0.36, 0.54, 1.0)
        else:
            col = (0.15, 0.26, 0.40, 1.0)
        self.rect(x, y, w, h, col)
        self.border(x, y, w, h, (0.35, 0.70, 1.0, 0.6), 1)
        tw = self.text_w(label)
        self.text(x + w / 2 - tw / 2, y + (h - 8 * self.SCALE) / 2, label, (1, 1, 1, 1))
        return clicked

    def checkbox(self, x, y, label, checked):
        clicked = self._button_logic(x, y, 16, 16)
        if clicked:
            checked = not checked
        self.border(x, y, 16, 16, (0.5, 0.7, 0.9, 0.8), 1)
        if checked:
            self.rect(x + 4, y + 4, 8, 8, (0.35, 0.85, 0.95, 1.0))
        self.text(x + 22, y + 2, label, (0.85, 0.9, 0.95, 1.0))
        return checked

    def slider(self, x, y, w, label, value, vmin, vmax, step=None, fmt="{:.2f}"):
        cid = self._next_id
        self._next_id += 1
        track_y = y + 16
        th = 10
        knob = 12
        if self._drag == cid:
            t = (self._mx - x) / w
            value = vmin + t * (vmax - vmin)
        elif self._down and self._hit(x, y, 24, w):
            self._drag = cid
            t = (self._mx - x) / w
            value = vmin + t * (vmax - vmin)
        value = max(vmin, min(vmax, value))
        if step:
            value = round(value / step) * step
            value = max(vmin, min(vmax, value))
        self.text(x, y, label, (0.85, 0.9, 0.95, 1.0))
        vs = fmt.format(value)
        vw = self.text_w(vs)
        self.text(x + w - vw, y, vs, (0.45, 0.95, 0.85, 1.0))
        self.rect(x, track_y, w, th, (0.16, 0.20, 0.28, 1.0))
        t = 0.0 if vmax <= vmin else (value - vmin) / (vmax - vmin)
        if t > 0:
            self.rect(x, track_y, t * w, th, (0.22, 0.62, 0.85, 1.0))
        self.border(x, track_y, w, th, (0.3, 0.4, 0.55, 0.7), 1)
        kx = x + t * w
        self.rect(kx - knob / 2, track_y + th / 2 - knob / 2, knob, knob, (0.92, 0.96, 1.0, 1.0))
        self.border(kx - knob / 2, track_y + th / 2 - knob / 2, knob, knob, (0.5, 0.8, 1.0, 0.9), 1)
        return value

    def label(self, x, y, s, color=(0.7, 0.8, 0.9, 1.0), scale=SCALE):
        self.text(x, y, s, color, scale)


# ============================== 应用主体 ==============================

class LGApp:
    def __init__(self, frames=0, no_vsync=False):
        self.frames = frames
        self.no_vsync = no_vsync
        self.mx = self.my = 0
        self.down = False
        self._down_prev = False
        self._scroll = 0.0
        self._canvas_drag = None
        self.frame = 0
        self.fps = 0.0
        self.stream_check = False
        self._s = None
        self._sbufs = {}
        self.status = ("ready", (0.6, 0.8, 1.0, 1.0))

    # ---------- 生命周期 ----------

    def setup(self):
        glfw.init()
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 4)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        self.window = glfw.create_window(1280, 840, "LuGuan - Liquid Glass Test", None, None)
        if not self.window:
            raise RuntimeError("glfw window create failed")
        glfw.make_context_current(self.window)
        glfw.swap_interval(0 if self.no_vsync else 1)

        # 复用窗口 GL 上下文创建 luguan Context（并开启 profiler）
        self.ctx = Context(reuse_context=True, enable_profiler=True)
        self.ctx.print_info()

        # 背景
        self.bg = generate_background()
        self.bg_w, self.bg_h = self.bg.shape[1], self.bg.shape[0]
        self.scale = 0.6
        self.work_scale = 0.0
        self._rework()

        # 渲染资源
        self.prog = compile_program(VERT_SRC, FRAG_SRC)
        self.vao = make_quad_vao()
        self.font_tex, self.font_w, _ = make_font_texture()
        self.ui = UI(self.prog, self.vao, self.font_tex, self.font_w)

        self.img_tex = glGenTextures(1)
        glBindTexture(GL_TEXTURE_2D, self.img_tex)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)

        glfw.set_cursor_pos_callback(self.window, self._on_cursor)
        glfw.set_mouse_button_callback(self.window, self._on_button)
        glfw.set_scroll_callback(self.window, self._on_scroll)
        glfw.set_key_callback(self.window, self._on_key)

        self.reset()
        self.status = ("OK | drag panels on canvas | Space play/pause | R reset | B bench | ESC quit",
                       (0.6, 0.8, 1.0, 1.0))

        # 启动时跑一遍全功能自检
        try:
            self.self_test(verbose=True)
        except Exception as e:
            print("[SELFTEST] 异常:", e)

    def close(self):
        try:
            self.ctx.cleanup()   # 打印 profiler 报告 + 清缓存/缓冲池
        finally:
            try:
                glfw.destroy_window(self.window)
            except Exception:
                pass
            glfw.terminate()

    # ---------- GLFW 回调 ----------

    def _on_cursor(self, win, x, y):
        self.mx, self.my = x, y

    def _on_button(self, win, btn, action, mods):
        if btn == glfw.MOUSE_BUTTON_LEFT:
            self.down = (action == glfw.PRESS)
            if not self.down:
                self._canvas_drag = None

    def _on_scroll(self, win, xoff, yoff):
        self._scroll += yoff * 30.0

    def _on_key(self, win, key, scancode, action, mods):
        if action != glfw.PRESS:
            return
        if key == glfw.KEY_ESCAPE:
            glfw.set_window_should_close(win, True)
        elif key == glfw.KEY_SPACE:
            self.playing = not self.playing
        elif key == glfw.KEY_R:
            self.reset()
        elif key == glfw.KEY_B:
            self.run_bench()

    # ---------- 状态 ----------

    def reset(self):
        self.playing = True
        self.speed = 1.0
        self.time = 0.0
        self.scale = 0.6
        self.panels = [
            dict(x=70, y=90, w=540, h=380, blur_radius=5, distortion=0.40,
                 thickness=0.60, highlight=0.80, corner_radius=30,
                 opacity=0.92, dispersion=0.60,
                 fresnel=0.95, specular=0.90, gloss=0.40,
                 inner_shadow=0.30, env_reflect=0.18, tint=0.12, drop_shadow=0.45),
            dict(x=660, y=170, w=250, h=290, blur_radius=4, distortion=0.55,
                 thickness=0.55, highlight=0.75, corner_radius=40,
                 opacity=0.90, dispersion=0.75,
                 fresnel=1.00, specular=1.00, gloss=0.35,
                 inner_shadow=0.35, env_reflect=0.20, tint=0.14, drop_shadow=0.5),
        ]
        self.selected = 0

    def add_panel(self):
        if len(self.panels) >= 4:
            self.status = ("max 4 panels", (0.95, 0.6, 0.3, 1.0))
            return
        src = self.panels[self.selected]
        p = dict(src)
        p['x'] = min(self.bg_w - p['w'] - 20, p['x'] + 60)
        p['y'] = min(self.bg_h - p['h'] - 20, p['y'] + 60)
        p['w'] = max(60, p['w'] * 0.7)
        p['h'] = max(60, p['h'] * 0.7)
        self.panels.append(p)
        self.selected = len(self.panels) - 1
        self.status = ("panel %d added" % (self.selected + 1), (0.4, 0.9, 0.5, 1.0))

    def remove_panel(self):
        if len(self.panels) <= 1:
            self.status = ("need >= 1 panel", (0.95, 0.6, 0.3, 1.0))
            return
        self.panels.pop(self.selected)
        self.selected = max(0, self.selected - 1)
        self.status = ("panel removed", (0.4, 0.9, 0.5, 1.0))

    def _rework(self):
        if self.work_scale == self.scale:
            return
        self.work_scale = self.scale
        self.work_img = downscale(self.bg, self.scale)

    def _panels_now(self):
        """把 UI 态面板（背景像素坐标）缩放到工作分辨率"""
        panels = []
        for p in self.panels:
            panels.append(dict(
                x=p['x'] * self.work_scale, y=p['y'] * self.work_scale,
                w=p['w'] * self.work_scale, h=p['h'] * self.work_scale,
                blur_radius=int(round(p['blur_radius'])),
                distortion=p['distortion'], thickness=p['thickness'],
                highlight=p['highlight'], corner_radius=p['corner_radius'],
                opacity=p['opacity'], dispersion=p['dispersion'],
                fresnel=p.get('fresnel', 0.9), specular=p.get('specular', 0.8),
                gloss=p.get('gloss', 0.35), inner_shadow=p.get('inner_shadow', 0.25),
                env_reflect=p.get('env_reflect', 0.15), tint=p.get('tint', 0.1),
                drop_shadow=p.get('drop_shadow', 0.4),
            ))
        return panels

    def set_status(self, s, ok=True):
        self.status = (s, (0.3, 0.9, 0.5, 1.0) if ok else (0.95, 0.4, 0.4, 1.0))

    # ---------- 每帧 ----------

    def _frame(self, dt):
        self.fps = self.fps * 0.9 + (1.0 / max(dt, 1e-5)) * 0.1

        fbw, fbh = glfw.get_framebuffer_size(self.window)
        ww, wh = glfw.get_window_size(self.window)
        mfx = self.mx * fbw / ww if ww else 0.0
        mfy = self.my * fbh / wh if wh else 0.0
        self.ui.begin((fbw, fbh), mfx, mfy, self.down)

        glViewport(0, 0, fbw, fbh)

        if self.playing:
            self.time += dt * self.speed
        self._rework()

        # ---- 画布拖拽（在画布区按住左键移动玻璃面板）----
        region_w = max(fbw - PANEL_W, 1)
        region_h = fbh
        sfit = min(region_w / self.bg_w, region_h / self.bg_h)
        dw, dh = self.bg_w * sfit, self.bg_h * sfit
        offx, offy = (region_w - dw) / 2, (region_h - dh) / 2
        if mfx < fbw - PANEL_W:
            img_x = (mfx - offx) / dw * self.bg_w
            img_y = (mfy - offy) / dh * self.bg_h
            if self.down and not self._down_prev:
                hit = None
                for i in range(len(self.panels) - 1, -1, -1):
                    p = self.panels[i]
                    if p['x'] <= img_x <= p['x'] + p['w'] and p['y'] <= img_y <= p['y'] + p['h']:
                        hit = i
                        break
                if hit is not None:
                    self.selected = hit
                    self._canvas_drag = (hit, img_x - self.panels[hit]['x'], img_y - self.panels[hit]['y'])
            elif self.down and self._canvas_drag:
                i, dx, dy = self._canvas_drag
                p = self.panels[i]
                p['x'] = max(0.0, min(self.bg_w - p['w'], img_x - dx))
                p['y'] = max(0.0, min(self.bg_h - p['h'], img_y - dy))
        self._down_prev = self.down

        # ---- 每帧 Stream 链（勾选后演示 GPU 链式流）----
        if self.stream_check:
            self.stream_tick()

        # ---- 液态玻璃 GPU 计算（严格 GL 错误检查）----
        try:
            with self.ctx.error_check():
                res = liquid_glass(self.ctx, self.work_img, self._panels_now(), self.time)
        except GLException as e:
            self.set_status("GL error: %s" % e, ok=False)
            res = self.work_img.copy()
        except ShapeError as e:
            self.set_status("ShapeError: %s" % e, ok=False)
            res = self.work_img.copy()

        u8 = np.clip(res * 255.0, 0, 255).astype(np.uint8)
        glBindTexture(GL_TEXTURE_2D, self.img_tex)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGB8, u8.shape[1], u8.shape[0], 0,
                     GL_RGB, GL_UNSIGNED_BYTE, u8)

        glClearColor(0.03, 0.04, 0.07, 1.0)
        glClear(GL_COLOR_BUFFER_BIT)

        # ---- 绘制背景图（留白画布）----
        self.ui._quad(offx, offy, dw, dh, (1, 1, 1, 1), self.img_tex, (0, 0, 1, 1))

        # 面板轮廓
        for i, p in enumerate(self.panels):
            sx = offx + p['x'] / self.bg_w * dw
            sy = offy + p['y'] / self.bg_h * dh
            sw = p['w'] / self.bg_w * dw
            sh = p['h'] / self.bg_h * dh
            col = (0.35, 0.85, 0.95, 0.95) if i == self.selected else (0.7, 0.8, 0.9, 0.35)
            self.ui.border(sx, sy, sw, sh, col, 2 if i == self.selected else 1)

        self.ui.label(offx, region_h - 16,
                      "Drag panel on canvas | Space play/pause | R reset | B bench | scroll menu | ESC quit",
                      (0.6, 0.7, 0.8, 0.9), 1.2)

        # ---- UI 面板（半透明 + 滚动裁剪）----
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        self._draw_ui_panel(fbw, fbh)
        glDisable(GL_BLEND)

    def run(self):
        last = time.perf_counter()
        while not glfw.window_should_close(self.window):
            now = time.perf_counter()
            dt = max(now - last, 0.0001)
            last = now
            glfw.poll_events()
            if self.frames and self.frame >= self.frames:
                break
            self.frame += 1
            self._frame(dt)
            glfw.swap_buffers(self.window)
        self.close()

    # ---------- 右侧 UI 面板 ----------

    def _draw_ui_panel(self, fbw, fbh):
        x0 = fbw - PANEL_W
        ui = self.ui
        ui.rect(x0, 0, PANEL_W, fbh, (0.075, 0.10, 0.16, 0.96))
        ui.rect(x0, 0, 1, fbh, (0.3, 0.45, 0.65, 0.5))

        glEnable(GL_SCISSOR_TEST)
        glScissor(x0, 0, PANEL_W, fbh)
        y = 8 + self._scroll

        # 标题
        ui.label(x0 + 12, y, "Liquid Glass v3.1", (0.55, 0.9, 1.0, 1.0), 2.0)
        y += 30
        ui.label(x0 + 12, y, "luguan v%s  (Apple-style)" % luguan.__version__,
                 (0.5, 0.6, 0.75, 1.0), 1.2)
        y += 22

        # 面板选择
        ui.label(x0 + 12, y, "Panels", (0.7, 0.8, 0.95, 1.0), 1.3)
        y += 20
        bw = (PANEL_W - 24 - 3 * 6) / 4.0
        for i in range(4):
            bx = x0 + 12 + i * (bw + 6)
            if i < len(self.panels):
                if ui.button(bx, y, bw, 26, "P%d" % (i + 1), active=(i == self.selected)):
                    self.selected = i
            else:
                ui.rect(bx, y, bw, 26, (0.08, 0.10, 0.15, 1.0))
                ui.border(bx, y, bw, 26, (0.2, 0.28, 0.4, 0.5), 1)
                ui.label(bx + bw / 2 - 6, y + 7, "-", (0.35, 0.45, 0.6, 1.0), 1.3)
        y += 34

        # 动作按钮（4 列网格）
        acts = [
            ("Add", self.add_panel), ("Remove", self.remove_panel),
            ("Pause" if self.playing else "Play", self._toggle_play),
            ("Reset", self.reset),
            ("Bench", self.run_bench), ("SelfTest", self.self_test),
            ("Info", self._info), ("ShapeErr", self._shape_err_demo),
            ("Preset A", lambda: self.preset(0)),
            ("Preset B", lambda: self.preset(1)),
            ("Preset C", lambda: self.preset(2)),
            ("Stream", self._stream_demo),
        ]
        for idx, (lab, fn) in enumerate(acts):
            r, c = idx // 4, idx % 4
            bx = x0 + 12 + c * (bw + 6)
            by = y + r * 32
            if ui.button(bx, by, bw, 26, lab):
                fn()
        y += (len(acts) + 3) // 4 * 32 + 6

        # 选中面板参数
        p = self.panels[self.selected]
        ui.label(x0 + 12, y, "Panel P%d params" % (self.selected + 1), (0.7, 0.8, 0.95, 1.0), 1.3)
        y += 20
        sw = PANEL_W - 24
        p['x'] = ui.slider(x0 + 12, y, sw, "X", p['x'], 0, self.bg_w - 1, step=1, fmt="{:.0f}")
        y += 30
        p['y'] = ui.slider(x0 + 12, y, sw, "Y", p['y'], 0, self.bg_h - 1, step=1, fmt="{:.0f}")
        y += 30
        p['w'] = ui.slider(x0 + 12, y, sw, "W", p['w'], 20, self.bg_w, step=1, fmt="{:.0f}")
        y += 30
        p['h'] = ui.slider(x0 + 12, y, sw, "H", p['h'], 20, self.bg_h, step=1, fmt="{:.0f}")
        y += 30
        p['corner_radius'] = ui.slider(x0 + 12, y, sw, "Corner", p['corner_radius'], 0, 90, step=1, fmt="{:.0f}")
        y += 30
        p['distortion'] = ui.slider(x0 + 12, y, sw, "Distortion", p['distortion'], 0, 1, fmt="{:.2f}")
        y += 30
        p['thickness'] = ui.slider(x0 + 12, y, sw, "Thickness", p['thickness'], 0, 1, fmt="{:.2f}")
        y += 30
        p['highlight'] = ui.slider(x0 + 12, y, sw, "Highlight", p['highlight'], 0, 1, fmt="{:.2f}")
        y += 30
        p['opacity'] = ui.slider(x0 + 12, y, sw, "Opacity", p['opacity'], 0, 1, fmt="{:.2f}")
        y += 30
        p['dispersion'] = ui.slider(x0 + 12, y, sw, "Dispersion", p['dispersion'], 0, 1, fmt="{:.2f}")
        y += 30
        p['blur_radius'] = ui.slider(x0 + 12, y, sw, "Blur", p['blur_radius'], 0, 10, step=1, fmt="{:.0f}")
        y += 30

        # Glass (Apple)
        ui.label(x0 + 12, y, "Glass (Apple)", (0.65, 0.9, 1.0, 1.0), 1.3)
        y += 20
        p['fresnel'] = ui.slider(x0 + 12, y, sw, "Fresnel", p['fresnel'], 0, 2, fmt="{:.2f}")
        y += 30
        p['specular'] = ui.slider(x0 + 12, y, sw, "Specular", p['specular'], 0, 2, fmt="{:.2f}")
        y += 30
        p['gloss'] = ui.slider(x0 + 12, y, sw, "Gloss", p['gloss'], 0, 1, fmt="{:.2f}")
        y += 30
        p['inner_shadow'] = ui.slider(x0 + 12, y, sw, "InnerShadow", p['inner_shadow'], 0, 1, fmt="{:.2f}")
        y += 30
        p['env_reflect'] = ui.slider(x0 + 12, y, sw, "EnvReflect", p['env_reflect'], 0, 1, fmt="{:.2f}")
        y += 30
        p['tint'] = ui.slider(x0 + 12, y, sw, "Tint", p['tint'], 0, 1, fmt="{:.2f}")
        y += 30
        p['drop_shadow'] = ui.slider(x0 + 12, y, sw, "DropShadow", p['drop_shadow'], 0, 1, fmt="{:.2f}")
        y += 30

        # 全局
        ui.label(x0 + 12, y, "Global", (0.7, 0.8, 0.95, 1.0), 1.3)
        y += 20
        self.speed = ui.slider(x0 + 12, y, sw, "Speed", self.speed, 0, 4, fmt="{:.2f}")
        y += 30
        old_scale = self.scale
        self.scale = ui.slider(x0 + 12, y, sw, "RenderScale", self.scale, 0.25, 1.0, fmt="{:.2f}")
        y += 30
        if self.scale != old_scale:
            self._rework()
        self.stream_check = ui.checkbox(x0 + 12, y, "Stream chain every frame", self.stream_check)
        y += 24

        # 信息
        ui.label(x0 + 12, y, "Info", (0.7, 0.8, 0.95, 1.0), 1.3)
        y += 20
        ui.label(x0 + 12, y, "FPS %5.1f   |   LG %5.2f ms" % (self.fps, self.ctx.last_time_ms),
                 (0.85, 0.9, 0.95, 1.0), 1.2)
        y += 18
        pool_total = sum(len(v) for v in self.ctx._buffer_pool.values())
        ui.label(x0 + 12, y, "Shaders %d  |  Pool %d" % (len(self.ctx._shader_cache), pool_total),
                 (0.85, 0.9, 0.95, 1.0), 1.2)
        y += 18
        stxt, scol = self.status
        max_chars = int((PANEL_W - 24) / (8 * 1.2))
        stxt = stxt if len(stxt) <= max_chars else stxt[:max_chars]
        ui.label(x0 + 12, fbh - 18, stxt, scol, 1.2)

        glDisable(GL_SCISSOR_TEST)

        # 滚动范围约束
        content_h = y - 8 - self._scroll
        self._scroll = min(self._scroll, 0.0)
        self._scroll = max(self._scroll, fbh - content_h - 12)

    def _toggle_play(self):
        self.playing = not self.playing

    def _info(self):
        self.ctx.print_info()
        self.set_status("context info printed to console")

    def preset(self, idx):
        APPLE = dict(fresnel=0.95, specular=0.9, gloss=0.4,
                     inner_shadow=0.3, env_reflect=0.18, tint=0.12, drop_shadow=0.45)
        if idx == 0:  # 双面板
            self.panels = [
                dict(x=70, y=90, w=540, h=380, blur_radius=5, distortion=0.40,
                     thickness=0.60, highlight=0.80, corner_radius=30,
                     opacity=0.92, dispersion=0.60, **APPLE),
                dict(x=660, y=170, w=250, h=290, blur_radius=4, distortion=0.55,
                     thickness=0.55, highlight=0.75, corner_radius=40,
                     opacity=0.90, dispersion=0.75, **APPLE),
            ]
        elif idx == 1:  # 三面板
            self.panels = [
                dict(x=50, y=80, w=420, h=300, blur_radius=6, distortion=0.5,
                     thickness=0.6, highlight=0.8, corner_radius=18,
                     opacity=0.92, dispersion=0.6, **APPLE),
                dict(x=540, y=60, w=360, h=280, blur_radius=5, distortion=0.4,
                     thickness=0.5, highlight=0.7, corner_radius=30,
                     opacity=0.9, dispersion=0.5, **APPLE),
                dict(x=320, y=330, w=520, h=180, blur_radius=4, distortion=0.6,
                     thickness=0.45, highlight=0.75, corner_radius=24,
                     opacity=0.9, dispersion=0.8, **APPLE),
            ]
        else:  # 单大面板
            self.panels = [
                dict(x=110, y=60, w=740, h=420, blur_radius=7, distortion=0.55,
                     thickness=0.6, highlight=0.85, corner_radius=44,
                     opacity=0.92, dispersion=0.75, **APPLE),
            ]
        self.selected = 0
        self.set_status("preset %s applied" % "ABC"[idx])

    # ---------- Stream 演示 ----------

    def stream_tick(self):
        n = 1 << 18
        if self._s is None:
            self._s = self.ctx.create_stream()
            self._sbufs['a'] = self.ctx.create_buffer(np.zeros(n, np.float32))
            self._sbufs['b'] = self.ctx.empty_buffer((n,))
            self._sbufs['c'] = self.ctx.empty_buffer((n,))
            self._sbufs['d'] = self.ctx.empty_buffer((n,))
            self._sbufs['o'] = self.ctx.empty_buffer(((n + 255) // 256,))
            self._ramp = np.linspace(0, 6.283185, n, dtype=np.float32)
        a = self._sbufs['a']
        a_np = np.sin(self.time * 2.0 + self._ramp).astype(np.float32)
        a.write(a_np)
        s = self._s
        s.elementwise_sin(a, self._sbufs['b'])
        s.elementwise_mul(self._sbufs['b'], a, self._sbufs['c'])
        s.elementwise_add(self._sbufs['c'], a, self._sbufs['d'])
        s.reduce_sum(self._sbufs['d'], self._sbufs['o'])
        s.wait()
        self._stream_val = float(self._sbufs['o'].read().sum())
        # CPU 参考：完整复现 GPU 链 sin(a)*a + a
        self._stream_ref = float((np.sin(a_np) * a_np + a_np).astype(np.float32).sum())
        return self._stream_val

    def _stream_demo(self):
        t0 = time.perf_counter()
        v = self.stream_tick()
        ms = (time.perf_counter() - t0) * 1000
        self.set_status("Stream chain sin*mul+add+reduce OK: sum=%.4f  %.2f ms" % (v, ms))

    # ---------- 基准 ----------

    def run_bench(self):
        ctx = self.ctx
        v = np.random.rand(1024).astype(np.float32)
        a = np.random.rand(256, 256).astype(np.float32)

        def timeit(fn, it):
            fn()  # warmup
            t0 = time.perf_counter()
            for _ in range(it):
                fn()
            return (time.perf_counter() - t0) * 1000 / it

        m_vec = timeit(lambda: vector_add(ctx, v, v), 200)
        m_mat = timeit(lambda: matmul(ctx, a, a), 20)
        m_red = timeit(lambda: reduce_sum(ctx, v), 100)
        blk = np.random.rand(128, 128, 3).astype(np.float32) * 0.5
        m_blur = timeit(lambda: image_blur(ctx, blk, 4), 10)
        m_lg = timeit(lambda: liquid_glass(ctx, self.work_img, self._panels_now(), self.time), 5)

        # Tensor 读回
        t0 = time.perf_counter()
        tv = Tensor(ctx, v)
        ts = tv.sum().numpy()
        m_ten = (time.perf_counter() - t0) * 1000

        line = ("BENCH vector_add %.4f ms | matmul %.4f | reduce %.4f | blur %.4f | LG %.4f | Tensor %.4f"
                % (m_vec, m_mat, m_red, m_blur, m_lg, m_ten))
        print("=" * 70)
        print("[BENCHMARK] luguan on", getattr(ctx, '_gpu_name', '?'))
        print("  vector_add (1024)  : %8.4f ms" % m_vec)
        print("  matmul  (256x256)  : %8.4f ms" % m_mat)
        print("  reduce_sum (1024)  : %8.4f ms" % m_red)
        print("  image_blur 128x128 : %8.4f ms" % m_blur)
        print("  liquid_glass %dx%d : %8.4f ms" % (self.work_img.shape[1], self.work_img.shape[0], m_lg))
        print("  Tensor sum         : %8.4f ms" % m_ten)
        print("=" * 70)
        self.set_status("bench done, see console | LG avg %.3f ms" % m_lg)

    # ---------- 错误处理演示 ----------

    def _shape_err_demo(self):
        try:
            elementwise_add(self.ctx, np.zeros(4, np.float32), np.zeros(8, np.float32))
            self.set_status("no ShapeError raised?!", ok=False)
        except ShapeError as e:
            self.set_status("ShapeError caught: %s" % e)
        except Exception as e:
            self.set_status("unexpected: %s: %s" % (type(e).__name__, e), ok=False)

    # ---------- 全功能自检 ----------

    def self_test(self, verbose=False):
        ctx = self.ctx
        ctx.finish()
        results = []

        def check(name, fn):
            try:
                fn()
                results.append((name, True, ""))
            except Exception as e:
                results.append((name, False, "%s: %s" % (type(e).__name__, e)))

        def close(a, b, tol=1e-3):
            return np.allclose(np.asarray(a, np.float64), np.asarray(b, np.float64),
                               atol=tol, rtol=tol)

        # 基础向量/逐元素
        v = np.random.rand(4096).astype(np.float32)
        w = np.random.rand(4096).astype(np.float32)
        check("vector_add", lambda: self._assert(close(vector_add(ctx, v, w), v + w)))
        check("elementwise_sin", lambda: self._assert(close(elementwise_sin(ctx, v), np.sin(v), 1e-3)))
        check("elementwise_cos", lambda: self._assert(close(elementwise_cos(ctx, v), np.cos(v), 1e-3)))
        check("elementwise_tan", lambda: self._assert(close(elementwise_tan(ctx, v), np.tan(v), 1e-3)))
        check("elementwise_atan2", lambda: self._assert(close(elementwise_atan2(ctx, v, w), np.arctan2(v, w), 1e-3)))
        check("elementwise_abs", lambda: self._assert(close(elementwise_abs(ctx, v), np.abs(v))))
        check("elementwise_floor", lambda: self._assert(close(elementwise_floor(ctx, v * 3), np.floor(v * 3))))
        check("elementwise_clip", lambda: self._assert(close(elementwise_clip(ctx, v, 0.2, 0.8), np.clip(v, 0.2, 0.8))))
        check("elementwise_pow", lambda: self._assert(close(elementwise_pow(ctx, v, 2.0), v ** 2, 1e-3)))

        # 归约
        check("reduce_sum", lambda: self._assert(close(reduce_sum(ctx, v), np.sum(v), 1e-3)))
        check("reduce_max", lambda: self._assert(close(reduce_max(ctx, v), np.max(v))))
        check("reduce_min", lambda: self._assert(close(reduce_min(ctx, v), np.min(v))))
        check("reduce_mean", lambda: self._assert(close(reduce_mean(ctx, v), np.mean(v), 1e-3)))
        check("reduce_sum(axis=-1)", lambda: self._assert(
            close(reduce_sum(ctx, v.reshape(64, 64), axis=-1), v.reshape(64, 64).sum(axis=-1), 1e-3)))

        # 矩阵
        A = np.random.rand(64, 64).astype(np.float32)
        B = np.random.rand(64, 64).astype(np.float32)
        check("matmul", lambda: self._assert(close(matmul(ctx, A, B), A @ B, 1e-2)))
        check("transpose", lambda: self._assert(close(transpose(ctx, A), A.T)))

        # 图像
        img = (np.random.rand(64, 64, 3) * 0.5).astype(np.float32)
        check("image_blur", lambda: self._assert(np.isfinite(image_blur(ctx, img, 2)).all()))
        ker = np.array([[1, 0, -1], [1, 0, -1], [1, 0, -1]], np.float32)
        check("conv2d", lambda: self._assert(np.isfinite(conv2d(ctx, img, ker, padding=1)).all()))
        pans = [dict(x=10, y=10, w=40, h=30, blur_radius=2, distortion=0.3,
                     thickness=0.5, highlight=0.6, corner_radius=8,
                     opacity=0.9, dispersion=0.5)]
        small = (np.random.rand(96, 64, 3) * 0.5).astype(np.float32)
        check("liquid_glass", lambda: self._assert(np.isfinite(liquid_glass(ctx, small, pans, 1.0)).all()))

        # 游戏/物理
        obs = [(1, 1, 2, 2), (5, 5, 1, 1)]
        check("batch_collision", lambda: self._assert(
            batch_collision_check(ctx, (0, 0, 3, 3), obs) == True and
            batch_collision_check(ctx, (10, 10, 1, 1), obs) == False))

        # parallel_for
        pdata = np.ones(1024, np.float32)
        code = "uint idx = gl_GlobalInvocationID.x; if (idx < N) { c[idx] = a[idx] * 2.0; }"
        check("parallel_for", lambda: self._assert(close(parallel_for(ctx, pdata, code), pdata * 2.0)))

        # Tensor
        check("Tensor ops", lambda: self._assert(
            close((Tensor(ctx, v) * 2 + 1).numpy(), v * 2 + 1, 1e-3)))

        # Stream 链
        def _stream_ok():
            self._stream_demo()
            diff = abs(self._stream_val - self._stream_ref)
            return diff <= max(1.0, abs(self._stream_ref) * 1e-3)
        check("Stream chain", lambda: self._assert(_stream_ok()))

        # 错误处理
        def _err():
            try:
                elementwise_add(ctx, np.zeros(4), np.zeros(8))
            except ShapeError:
                return
            raise AssertionError("ShapeError not raised")
        check("ShapeError", _err)

        passed = sum(1 for _, ok, _ in results if ok)
        total = len(results)
        print("=" * 70)
        print("[SELFTEST] %d/%d passed" % (passed, total))
        for name, ok, msg in results:
            print("  [%s] %s %s" % ("PASS" if ok else "FAIL", name, msg))
        print("=" * 70)
        self.set_status("selftest %d/%d passed" % (passed, total), ok=(passed == total))
        return passed == total

    @staticmethod
    def _assert(cond):
        if not cond:
            raise AssertionError("mismatch")


def main():
    ap = argparse.ArgumentParser(description="Luguan liquid glass interactive test")
    ap.add_argument("--frames", type=int, default=0, help="auto-exit after N frames (0 = run until closed)")
    ap.add_argument("--no-vsync", action="store_true", help="disable vsync")
    args = ap.parse_args()

    app = LGApp(frames=args.frames, no_vsync=args.no_vsync)
    try:
        app.setup()
        app.run()
    except Exception as e:
        import traceback
        traceback.print_exc()
        try:
            app.ctx.cleanup()
        except Exception:
            pass
        try:
            glfw.terminate()
        except Exception:
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
