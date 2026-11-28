import atexit
import ctypes
import math as m
import os
import random
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkf
import wave
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageTk

SIZE = 7
FPS = 60
# Slow, smooth rotation speed matching Download (80).mp4
LOGO_OMEGA = 0.58
T_HANDS_IN = 1.6

rng = random.Random(21)

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

try:
    ctypes.windll.winmm.timeBeginPeriod(1)
except Exception:
    pass


def _restore_timer():
    try:
        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass


atexit.register(_restore_timer)


# ==============================================================================
# AUDIO ENGINE: Auto-detects any .mp3 in the script's folder (Zero Dependencies)
# ==============================================================================
def _mci_cmd(cmd):
    buf = ctypes.create_unicode_buffer(256)
    rc = ctypes.windll.winmm.mciSendStringW(cmd, buf, 255, 0)
    return rc, buf.value


def _find_mp3_in_own_folder():
    """Checks the exact directory this .py file lives in (and 1 subfolder deep) for any .mp3."""
    own_dir = os.path.dirname(os.path.abspath(__file__))

    # 1. Scan the exact folder containing this .py file
    mp3s = []
    for fname in os.listdir(own_dir):
        if not fname.startswith("_") and fname.lower().endswith(".mp3"):
            full_path = os.path.join(own_dir, fname)
            if os.path.isfile(full_path):
                mp3s.append(full_path)

    # 2. If none found at top level, check 1 subfolder deep (helpful when cloned from GitHub)
    if not mp3s:
        for entry in os.listdir(own_dir):
            sub = os.path.join(own_dir, entry)
            if os.path.isdir(sub) and not entry.startswith("."):
                for fname in os.listdir(sub):
                    if not fname.startswith("_") and fname.lower().endswith(".mp3"):
                        full_path = os.path.join(sub, fname)
                        if os.path.isfile(full_path):
                            mp3s.append(full_path)

    if mp3s:
        mp3s.sort(key=lambda p: os.path.getsize(p), reverse=True)
        return mp3s[0]
    return None


def audio_worker(stop_evt, manual_restart_evt, auto_reset_callback):
    if os.name != "nt":
        return

    mp3_path = _find_mp3_in_own_folder()
    if not mp3_path:
        print("No .mp3 file found in:", os.path.dirname(os.path.abspath(__file__)))
        return

    alias = "py_creation_bgm"
    _mci_cmd(f"close {alias}")
    rc, _ = _mci_cmd(f'open "{mp3_path}" type mpegvideo alias {alias}')
    if rc != 0:
        print("Could not play MP3:", mp3_path)
        return

    _mci_cmd(f"set {alias} time format milliseconds")
    _, len_str = _mci_cmd(f"status {alias} length")
    try:
        total_ms = int(len_str.strip())
    except ValueError:
        total_ms = 0

    while not stop_evt.is_set():
        manual_restart_evt.clear()
        _mci_cmd(f"play {alias} from 0")
        t0 = time.perf_counter()

        finished_naturally = True
        while True:
            if stop_evt.is_set() or manual_restart_evt.is_set():
                finished_naturally = False
                break
            _, pos_str = _mci_cmd(f"status {alias} position")
            try:
                pos_ms = int(pos_str.strip())
            except ValueError:
                pos_ms = 0

            if total_ms > 0 and pos_ms >= (total_ms - 120) and (time.perf_counter() - t0) > 1.0:
                break
            time.sleep(0.04)

        if stop_evt.is_set():
            break

        if finished_naturally:
            auto_reset_callback()

    _mci_cmd(f"close {alias}")
# ==============================================================================
# COMPACT WINDOW SETUP (Matches @buildmeri's floating window size)
# ==============================================================================
root = tk.Tk()
root.title("For You")
root.resizable(True, True)
root.minsize(520, 240)

stop_event = threading.Event()
restart_event = threading.Event()
audio_restart_event = threading.Event()


def cleanup():
    stop_event.set()
    _restore_timer()
    try:
        root.destroy()
    except Exception:
        pass


root.bind("<Escape>", lambda e: cleanup())
root.protocol("WM_DELETE_WINDOW", cleanup)

fams = set(tkf.families())
MONO = next(
    (
        f
        for f in (
            "Cascadia Mono",
            "Consolas",
            "Courier New",
            "DejaVu Sans Mono",
            "Courier",
        )
        if f in fams
    ),
    "Courier",
)
scr_w = root.winfo_screenwidth()
scr_h = root.winfo_screenheight()
fnt = tkf.Font(root=root, family=MONO, size=SIZE, weight="bold")
CH = fnt.metrics("linespace")
CW = fnt.measure("M")

INIT_ROWS = 30
INIT_COLS = int(INIT_ROWS * CH * 2.15 / CW)
INIT_W, INIT_H = INIT_COLS * CW, INIT_ROWS * CH
root.geometry(
    f"{INIT_W}x{INIT_H}+{(scr_w - INIT_W) // 2}+{max(0, (scr_h - INIT_H) // 2 - 30)}"
)

BG_U8 = (0, 0, 0)
BG_ARR = np.array(BG_U8, dtype=np.uint8)


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def ease(t):
    t = clamp(t)
    return t * t * (3.0 - 2.0 * t)


def mix(a, b, k):
    return (
        a[0] + (b[0] - a[0]) * k,
        a[1] + (b[1] - a[1]) * k,
        a[2] + (b[2] - a[2]) * k,
    )


def ramp_lut_u8(stops, n=256):
    out = np.zeros((n, 3), dtype=np.uint8)
    for i in range(n):
        v = i / (n - 1)
        for k in range(len(stops) - 1):
            a, ca = stops[k]
            b, cb = stops[k + 1]
            if v <= b:
                c = mix(ca, cb, (v - a) / (b - a))
                out[i] = (
                    int(clamp(c[0]) * 255),
                    int(clamp(c[1]) * 255),
                    int(clamp(c[2]) * 255),
                )
                break
    return out


pil_font = None
for fname in ("consolab.ttf", "consola.ttf", "courbd.ttf", "cour.ttf"):
    try:
        pil_font = ImageFont.truetype(fname, int(CH * 0.95))
        break
    except Exception:
        continue
if pil_font is None:
    try:
        pil_font = ImageFont.truetype(MONO, int(CH * 0.95))
    except Exception:
        pil_font = ImageFont.load_default()

glyph_masks = {}
for i in range(32, 127):
    im = Image.new("L", (CW, CH), 0)
    d = ImageDraw.Draw(im)
    d.text((CW / 2, CH / 2), chr(i), font=pil_font, anchor="mm", fill=255)
    arr = np.array(im)
    ys, xs = np.where(arr > 95)
    glyph_masks[chr(i)] = (ys.astype(np.int32), xs.astype(np.int32))

cv = tk.Canvas(
    root,
    width=INIT_W,
    height=INIT_H,
    bg="#000000",
    highlightthickness=0,
)
cv.pack(fill="both", expand=True)

PY_BLUE_LUT = ramp_lut_u8(
    [
        (0.00, (0.10, 0.22, 0.36)),
        (0.35, (0.20, 0.42, 0.65)),
        (0.70, (0.31, 0.58, 0.84)),
        (1.00, (0.52, 0.76, 0.96)),
    ]
)

PY_YELLOW_LUT = ramp_lut_u8(
    [
        (0.00, (0.32, 0.25, 0.05)),
        (0.35, (0.68, 0.54, 0.12)),
        (0.70, (0.96, 0.82, 0.22)),
        (1.00, (1.00, 0.95, 0.48)),
    ]
)

# High-contrast 7-stop Renaissance Fresco Skin LUT (deep umber crevices -> warm ochre -> sunlit ivory)
SKIN_LUT = ramp_lut_u8(
    [
        (0.00, (0.15, 0.09, 0.06)),
        (0.18, (0.32, 0.21, 0.14)),
        (0.36, (0.52, 0.36, 0.24)),
        (0.56, (0.72, 0.54, 0.38)),
        (0.76, (0.87, 0.71, 0.54)),
        (0.90, (0.96, 0.84, 0.69)),
        (1.00, (1.00, 0.95, 0.86)),
    ]
)

LOGO_CHARS = np.array(list(".-~:/=1379#%@8"))
HAND_CHARS = ".,-~:;=/1379#%@8"


# ==============================================================================
# EXACT PYTHON LOGO RASTERIZER (True Curved Snake Silhouette)
# ==============================================================================
def _cubic_bezier(p0, p1, p2, p3, steps=40):
    pts = []
    for i in range(steps + 1):
        t = i / float(steps)
        u = 1.0 - t
        x = (
            u**3 * p0[0]
            + 3 * u * u * t * p1[0]
            + 3 * u * t * t * p2[0]
            + t**3 * p3[0]
        )
        y = (
            u**3 * p0[1]
            + 3 * u * u * t * p1[1]
            + 3 * u * t * t * p2[1]
            + t**3 * p3[1]
        )
        pts.append((x, y))
    return pts


def _build_python_logo_maps(tex_size=256):
    im_blue = Image.new("L", (tex_size, tex_size), 0)
    draw_b = ImageDraw.Draw(im_blue)

    def to_px(pt):
        return (
            (pt[0] + 10.0) / 20.0 * tex_size,
            (pt[1] + 10.0) / 20.0 * tex_size,
        )

    poly_pts = []
    poly_pts += _cubic_bezier((-4.4, -5.8), (-4.4, -9.2), (4.4, -9.2), (4.4, -5.8), 40)
    poly_pts += [(4.4, -2.2)]
    poly_pts += _cubic_bezier((4.4, -2.2), (4.4, 0.2), (1.8, -0.1), (0.0, 0.0), 30)
    poly_pts += _cubic_bezier((0.0, 0.0), (-1.8, 0.1), (-4.4, 0.2), (-4.4, 2.2), 30)
    poly_pts += [(-4.4, 4.4)]
    poly_pts += _cubic_bezier((-4.4, 4.4), (-7.8, 4.4), (-9.1, 2.6), (-9.1, 0.0), 30)
    poly_pts += _cubic_bezier((-9.1, 0.0), (-9.1, -3.2), (-7.6, -4.4), (-4.4, -4.4), 30)
    poly_pts += [(-0.2, -4.4), (-0.2, -4.85), (-4.4, -4.85)]

    draw_b.polygon([to_px(p) for p in poly_pts], fill=255)

    ex, ey = to_px((-2.0, -6.5))
    er = (1.02 / 20.0) * tex_size
    draw_b.ellipse((ex - er, ey - er, ex + er, ey + er), fill=0)

    im_yellow = im_blue.rotate(180)

    bevel_b = np.array(
        im_blue.filter(ImageFilter.GaussianBlur(radius=tex_size * 0.025)),
        dtype=np.float32,
    ) / 255.0
    bevel_y = np.array(
        im_yellow.filter(ImageFilter.GaussianBlur(radius=tex_size * 0.025)),
        dtype=np.float32,
    ) / 255.0

    glow_b = np.array(
        im_blue.filter(ImageFilter.GaussianBlur(radius=tex_size * 0.045)),
        dtype=np.float32,
    ) / 255.0
    glow_y = np.array(
        im_yellow.filter(ImageFilter.GaussianBlur(radius=tex_size * 0.045)),
        dtype=np.float32,
    ) / 255.0
    seam_glow = np.sqrt(glow_b * glow_y)

    mask_b = np.array(im_blue) > 127
    mask_y = np.array(im_yellow) > 127
    return mask_b, mask_y, bevel_b, bevel_y, seam_glow


TEX_N = 256
MASK_BLUE, MASK_YELLOW, BEV_BLUE, BEV_YELLOW, SEAM_GLOW = _build_python_logo_maps(TEX_N)


# ==============================================================================
# ULTRA-DETAILED RENAISSANCE HANDS (Muscles, Tendons, Veins, Knuckles & Nails)
# Format: (x1, y1, x2, y2, r1, r2, depth_layer, group_id, brightness_mul)
# ==============================================================================
RAW_HAND_LEFT = [
    # 1. Forearm & Brachioradialis Muscle Belly + Ulna Shadow Core
    (-98.0, 3.2, -62.0, 0.8, 6.2, 5.2, 0.10, 0, 0.92),
    (-86.0, 0.2, -54.0, -1.3, 3.2, 2.5, 0.22, 0, 1.08),  # Top forearm extensor highlight ridge
    (-78.0, 4.8, -46.0, 2.2, 3.4, 2.6, 0.04, 0, 0.56),   # Deep flexor underside shadow
    (-62.0, 0.8, -33.0, -1.5, 5.1, 3.6, 0.16, 0, 0.98),
    # 2. Wrist Process (Radial Styloid & Ulnar Head)
    (-35.0, -1.6, -27.0, -2.1, 3.4, 3.1, 0.26, 1, 1.06),
    (-33.0, 1.2, -22.0, 1.9, 3.0, 2.8, 0.06, 1, 0.62),
    # 3. Dorsal Hand & Metacarpal Arch + Thenar Eminence (Thumb Pad)
    (-27.0, -2.1, -16.5, -2.3, 3.6, 3.4, 0.28, 1, 1.07),
    (-16.5, -2.3, -8.5, -1.5, 3.4, 2.6, 0.32, 1, 1.10),
    (-23.5, 1.4, -14.0, 3.2, 3.2, 2.7, 0.33, 2, 0.88),   # Fleshy thumb base (thenar muscle)
    (-17.5, 2.2, -10.0, 2.6, 2.8, 2.2, 0.08, 1, 0.52),   # Deep palm hollow shadow
    # 4. Thumb (3 Phalanges + Thumbnail)
    (-20.5, 2.0, -13.2, 3.9, 2.15, 1.72, 0.36, 2, 0.94),
    (-13.2, 3.9, -6.5, 4.4, 1.72, 1.32, 0.39, 2, 0.98),
    (-6.5, 4.4, -1.4, 4.1, 1.32, 0.92, 0.42, 2, 0.94),
    # 5. Index Finger (Iconic relaxed Adam droop: Proximal, Middle, Distal)
    (-8.5, -1.6, -2.0, -0.9, 1.45, 1.22, 0.46, 3, 1.14),
    (-2.0, -0.9, 3.1, 0.7, 1.22, 1.00, 0.49, 3, 1.10),
    (3.1, 0.7, 6.9, 2.5, 1.00, 0.74, 0.52, 3, 1.06),
    # 6. Middle Finger (Slightly behind and lower than index)
    (-8.2, -0.4, -1.5, 1.4, 1.38, 1.14, 0.24, 4, 0.88),
    (-1.5, 1.4, 2.6, 3.7, 1.14, 0.92, 0.24, 4, 0.84),
    (2.6, 3.7, 5.1, 5.6, 0.92, 0.68, 0.24, 4, 0.78),
    # 7. Ring Finger (Gracefully curled into midground shadow)
    (-9.6, 0.9, -4.1, 3.2, 1.28, 1.05, 0.08, 5, 0.72),
    (-4.1, 3.2, -0.9, 5.7, 1.05, 0.84, 0.08, 5, 0.68),
    (-0.9, 5.7, 0.9, 7.3, 0.84, 0.64, 0.08, 5, 0.62),
    # 8. Pinky Finger (Tucked deepest in warm shadow)
    (-11.8, 2.0, -7.2, 4.6, 1.12, 0.90, -0.06, 6, 0.58),
    (-7.2, 4.6, -4.9, 6.8, 0.90, 0.70, -0.06, 6, 0.54),
    (-4.9, 6.8, -3.5, 8.1, 0.70, 0.54, -0.06, 6, 0.50),
]

# Fine surface anatomy for Left Hand: Extensor tendons, dorsal veins, knuckles & nails
DETAIL_LEFT = [
    # Extensor tendons & dorsal veins across back of hand (x1, y1, x2, y2, width, boost)
    ("ridge", -28.0, -1.8, -9.0, -1.6, 0.65, 0.14),
    ("ridge", -25.0, -0.9, -8.6, -0.5, 0.55, 0.10),
    ("ridge", -22.0, 0.1, -9.8, 0.8, 0.50, 0.08),
    ("ridge", -52.0, -0.4, -31.0, -1.5, 0.75, 0.11),  # Forearm cephalic vein
    # Interdigital web shadows & palm creases (negative boost = deep shadow crease)
    ("crease", -9.0, -0.9, -3.5, 0.4, 0.65, -0.24),
    ("crease", -9.2, 0.3, -4.5, 2.1, 0.65, -0.24),
    ("crease", -10.8, 1.5, -6.8, 3.6, 0.60, -0.22),
    ("crease", -18.5, 1.5, -11.5, 2.8, 0.80, -0.26),  # Deep thenar crease above thumb
    # Knuckle swells & sunlit fingernails (cx, cy, radius, boost)
    ("bump", -8.5, -1.6, 1.35, 0.16),   # Index MCP knuckle highlight
    ("bump", -2.0, -0.9, 0.95, 0.12),   # Index PIP joint highlight
    ("bump", 6.3, 2.1, 0.72, 0.24),     # Index fingernail highlight
    ("bump", -1.9, 4.0, 0.75, 0.18),    # Thumbnail highlight
    ("bump", 4.7, 5.2, 0.65, 0.16),     # Middle fingernail
]

RAW_HAND_RIGHT = [
    # 1. Forearm & Active Extensor Musculature entering from right
    (98.0, 1.8, 56.0, 0.4, 6.0, 4.7, 0.10, 0, 0.95),
    (82.0, -0.8, 46.0, -1.2, 3.0, 2.4, 0.22, 0, 1.08),  # Upper forearm highlight ridge
    (76.0, 3.6, 44.0, 2.0, 3.2, 2.5, 0.04, 0, 0.58),    # Underside forearm shadow
    (56.0, 0.4, 28.5, -0.8, 4.6, 3.6, 0.18, 0, 1.02),
    # 2. Dorsal Palm & Prominent Metacarpal Knuckle Bridge
    (28.5, -0.8, 14.5, -1.8, 3.8, 3.4, 0.28, 1, 1.08),
    (26.0, 1.8, 14.8, 2.4, 3.2, 2.7, 0.06, 1, 0.62),    # Palm underside shadow
    (14.5, -1.8, 6.8, -2.3, 3.4, 2.4, 0.34, 1, 1.12),
    # 3. Index Finger (Commanding horizontal reach toward the Python logo)
    (6.8, -2.4, -1.1, -2.6, 1.46, 1.22, 0.50, 3, 1.16),
    (-1.1, -2.6, -6.9, -2.5, 1.22, 1.00, 0.52, 3, 1.13),
    (-6.9, -2.5, -11.4, -2.1, 1.00, 0.76, 0.55, 3, 1.09),
    # 4. Middle Finger (Angled diagonally below index)
    (7.4, -0.7, 0.8, 0.9, 1.40, 1.16, 0.26, 4, 0.92),
    (0.8, 0.9, -4.1, 2.8, 1.16, 0.94, 0.26, 4, 0.88),
    (-4.1, 2.8, -7.0, 4.5, 0.94, 0.72, 0.26, 4, 0.82),
    # 5. Thumb (Tucked beneath palm, angled down-left)
    (18.0, 2.1, 10.4, 4.9, 2.05, 1.60, 0.16, 2, 0.76),
    (10.4, 4.9, 4.8, 6.9, 1.60, 1.22, 0.16, 2, 0.72),
    (4.8, 6.9, 0.9, 7.9, 1.22, 0.88, 0.16, 2, 0.68),
    # 6. Ring Finger (Curled in foreground cascade)
    (9.2, 0.8, 3.5, 3.2, 1.32, 1.08, 0.32, 5, 0.94),
    (3.5, 3.2, -0.5, 5.8, 1.08, 0.86, 0.32, 5, 0.88),
    (-0.5, 5.8, -2.7, 7.5, 0.86, 0.68, 0.32, 5, 0.82),
    # 7. Pinky Finger (Outer-right curled finger)
    (11.6, 2.1, 6.8, 4.9, 1.16, 0.94, 0.36, 6, 0.96),
    (6.8, 4.9, 3.8, 7.6, 0.94, 0.74, 0.36, 6, 0.90),
    (3.8, 7.6, 2.0, 9.2, 0.74, 0.58, 0.36, 6, 0.84),
]

DETAIL_RIGHT = [
    # Taut extensor tendons & dorsal veins along God's right hand
    ("ridge", 26.0, -1.0, 7.0, -2.3, 0.65, 0.15),
    ("ridge", 24.0, 0.0, 7.6, -0.6, 0.55, 0.11),
    ("ridge", 22.0, 1.0, 9.4, 0.9, 0.50, 0.09),
    ("ridge", 50.0, -0.3, 28.0, -0.9, 0.75, 0.11),
    # Deep finger-separation shadow creases
    ("crease", 7.2, -1.5, 0.2, -0.8, 0.65, -0.25),
    ("crease", 8.2, 0.1, 2.2, 2.0, 0.65, -0.24),
    ("crease", 10.4, 1.5, 5.2, 3.9, 0.60, -0.22),
    ("crease", 17.5, 1.8, 10.5, 3.8, 0.80, -0.26),
    # Knuckle highlights & bright fingernails
    ("bump", 6.8, -2.4, 1.40, 0.17),    # Prominent index knuckle
    ("bump", -1.1, -2.6, 0.95, 0.13),   # Index PIP joint
    ("bump", -10.8, -2.1, 0.74, 0.25),  # Pointing index fingernail
    ("bump", -6.5, 4.2, 0.66, 0.16),    # Middle fingernail
    ("bump", 1.4, 7.7, 0.68, 0.14),     # Thumbnail
]


def _seg_dist(lx, ly, x1, y1, x2, y2):
    vx, vy = x2 - x1, y2 - y1
    l2 = vx * vx + vy * vy + 1e-9
    t = clamp(((lx - x1) * vx + (ly - y1) * vy) / l2)
    return m.hypot(lx - (x1 + vx * t), ly - (y1 + vy * t))


def _eval_hand_point(px, py, segments, details, anchor_x, anchor_y, scale):
    """Evaluates 3D sculpted hand anatomy at sub-pixel (px, py)."""
    best_score = -1e9
    best_I = -1.0
    best_edge_ch = None

    # Local hand coordinates for anatomical detail overlays
    lx = (px - anchor_x) / scale
    ly = (py - anchor_y) / scale

    for x1, y1, x2, y2, r1, r2, depth, grp, bmul in segments:
        vx, vy = x2 - x1, y2 - y1
        l2 = vx * vx + vy * vy + 1e-9
        t_seg = clamp(((lx - x1) * vx + (ly - y1) * vy) / l2)
        cx_p = x1 + vx * t_seg
        cy_p = y1 + vy * t_seg
        rad = r1 + (r2 - r1) * t_seg

        dx, dy = lx - cx_p, ly - cy_p
        dist = m.hypot(dx, dy)
        if dist <= rad:
            ulen = m.hypot(vx, vy) + 1e-9
            nx_p, ny_p = -vy / ulen, vx / ulen
            if ny_p > 0:
                nx_p, ny_p = -nx_p, -ny_p

            # Cross-sectional cylinder coordinate (-1 = sunlit top ridge, +1 = bottom shadow)
            v_norm = (dx * nx_p + dy * ny_p) / (rad + 1e-6)
            nz = m.sqrt(max(0.0, 1.0 - v_norm * v_norm))

            # Dramatic Michelangelo top-lit chiaroscuro + warm subsurface bounce on underside
            top_light = 0.54 * max(0.0, -v_norm) + 0.46 * nz
            rim_highlight = 0.18 * (max(0.0, -v_norm) ** 3)
            bounce_light = 0.08 * max(0.0, v_norm)
            base_lit = clamp(0.14 + top_light + rim_highlight + bounce_light)

            # Phalangeal joint knuckle swell (brighter on top of joint, crease shadow underneath)
            joint_prox = m.exp(-((t_seg - 0.94) / 0.13) ** 2)
            joint_mod = 1.0 + joint_prox * (-0.18 * v_norm - 0.06)

            lit = clamp(base_lit * bmul * joint_mod)

            score = depth + nz * 0.20
            if score > best_score:
                best_score = score
                best_I = lit
                if dist > rad * 0.81:
                    slope = vx * vy
                    best_edge_ch = (
                        "/"
                        if slope < -0.15
                        else ("-" if abs(vy) < abs(vx) * 0.38 else "\\")
                    )
                else:
                    best_edge_ch = None

    if best_I < 0.0:
        return None

    # Apply anatomical surface details (tendons, veins, interdigital creases, fingernails)
    detail_delta = 0.0
    for item in details:
        kind = item[0]
        if kind in ("ridge", "crease"):
            _, x1, y1, x2, y2, w_d, boost = item
            d_line = _seg_dist(lx, ly, x1, y1, x2, y2)
            if d_line < w_d:
                w_k = (1.0 - d_line / w_d) ** 1.5
                detail_delta += boost * w_k
        elif kind == "bump":
            _, bx, by, brad, boost = item
            d_b = m.hypot(lx - bx, ly - by)
            if d_b < brad:
                w_k = (1.0 - (d_b / brad) ** 2)
                detail_delta += boost * w_k

    best_I = clamp(best_I + detail_delta)
    return best_I, best_edge_ch


def _eval_hand_cell_supersampled(px, py, segments, details, anchor_x, anchor_y, scale):
    """2x2 sub-cell supersampling for sharp finger separation and smooth anatomical shading."""
    samples = []
    edge_ch = None
    for oy in (-0.23 * CH, 0.23 * CH):
        for ox in (-0.23 * CW, 0.23 * CW):
            res = _eval_hand_point(
                px + ox, py + oy, segments, details, anchor_x, anchor_y, scale
            )
            if res is not None:
                samples.append(res[0])
                if res[1] is not None:
                    edge_ch = res[1]

    if not samples:
        return None

    avg_I = sum(samples) / len(samples)
    # Soft anti-aliased edge falloff when a cell only partially covers a finger edge
    coverage = (len(samples) / 4.0) ** 0.25
    final_I = clamp(avg_I * coverage)
    is_silhouette_border = len(samples) < 4 or edge_ch is not None
    return final_I, (edge_ch if is_silhouette_border else None)


# ==============================================================================
# DYNAMIC VIEWPORT & RESIZE ENGINE
# ==============================================================================
view_lock = threading.Lock()
pending_size = [None]
VP = {}


def rebuild_viewport(new_w, new_h):
    cols = max(40, new_w // CW)
    rows = max(18, new_h // CH)
    w, h = cols * CW, rows * CH
    s = h / 520.0

    glyph_offs = {
        ch: (ys * w + xs) for ch, (ys, xs) in glyph_masks.items()
    }
    cell_base = np.array(
        [[r * (CH * w) + c * CW for c in range(cols)] for r in range(rows)],
        dtype=np.int32,
    )

    rng_local = random.Random(21)
    hs = np.array(
        [[rng_local.random() for _ in range(cols)] for _ in range(rows)],
        dtype=np.float32,
    )

    hand_scale = min(w / 245.0, h / 105.0)
    cy = h * 0.50
    left_anchor_x = w * 0.305
    right_anchor_x = w * 0.725

    hand_l = []
    hand_r = []
    n_hchars = len(HAND_CHARS)
    for r in range(rows):
        py = (r + 0.5) * CH
        for c in range(cols):
            px = (c + 0.5) * CW
            res_l = _eval_hand_cell_supersampled(
                px, py, RAW_HAND_LEFT, DETAIL_LEFT, left_anchor_x, cy, hand_scale
            )
            if res_l is not None:
                I, edge_ch = res_l
                hval = float(hs[r, c])
                I_c = clamp(I * (0.95 + 0.10 * hval))
                ch = (
                    edge_ch
                    if (edge_ch and I_c < 0.72)
                    else HAND_CHARS[int(I_c * (n_hchars - 0.01))]
                )
                col_u8 = tuple(int(v) for v in SKIN_LUT[int(I_c * 255)])
                hand_l.append((r, c, ch, col_u8, hval))

            res_r = _eval_hand_cell_supersampled(
                px, py, RAW_HAND_RIGHT, DETAIL_RIGHT, right_anchor_x, cy, hand_scale
            )
            if res_r is not None:
                I, edge_ch = res_r
                hval = float(hs[r, c])
                I_c = clamp(I * (0.95 + 0.10 * hval))
                ch = (
                    edge_ch
                    if (edge_ch and I_c < 0.72)
                    else HAND_CHARS[int(I_c * (n_hchars - 0.01))]
                )
                col_u8 = tuple(int(v) for v in SKIN_LUT[int(I_c * 255)])
                hand_r.append((r, c, ch, col_u8, hval))

    logo_r = min(w * 0.0105, h * 0.0205)
    grid_r, grid_c = np.meshgrid(
        np.arange(rows, dtype=np.float32),
        np.arange(cols, dtype=np.float32),
        indexing="ij",
    )
    scr_x = ((grid_c + 0.5) * CW - w * 0.5) / logo_r
    scr_y = ((grid_r + 0.5) * CH - cy) / logo_r

    f_buf = np.empty((h, w, 3), dtype=np.uint8)
    f_buf[:] = BG_ARR
    b0 = Image.core.new_block("RGB", (w, h))
    b1 = Image.core.new_block("RGB", (w, h))

    return {
        "W": w,
        "H": h,
        "COLS": cols,
        "ROWS": rows,
        "S": s,
        "CX": w * 0.5,
        "CY": cy,
        "LOGO_R": logo_r,
        "SCR_X": scr_x,
        "SCR_Y": scr_y,
        "glyph_offs": glyph_offs,
        "CELL_BASE": cell_base,
        "HS": hs,
        "HAND_L": hand_l,
        "HAND_R": hand_r,
        "frame_buf": f_buf,
        "frame_buf_flat": f_buf.reshape(-1, 3),
        "blocks": [b0, b1],
        "wrapped": [Image.Image()._new(b0), Image.Image()._new(b1)],
        "buf_idx": 0,
    }


VP.update(rebuild_viewport(INIT_W, INIT_H))
photo = ImageTk.PhotoImage(Image.fromarray(VP["frame_buf"]))
canvas_img_id = cv.create_image(0, 0, image=photo, anchor="nw")
ready_frame = [None]
frame_lock = threading.Lock()


def on_configure(event):
    if event.widget is cv:
        if abs(event.width - VP["W"]) >= CW or abs(event.height - VP["H"]) >= CH:
            pending_size[0] = (event.width, event.height)


cv.bind("<Configure>", on_configure)

frame = [0]
state = {"t0": time.perf_counter(), "last": 0.0}


def _sample_logo_2d(x_arr, y_arr):
    u = ((x_arr + 10.0) * (TEX_N / 20.0)).astype(np.int32)
    v = ((y_arr + 10.0) * (TEX_N / 20.0)).astype(np.int32)
    in_bounds = (u >= 0) & (u < TEX_N) & (v >= 0) & (v < TEX_N)
    u_c = np.clip(u, 0, TEX_N - 1)
    v_c = np.clip(v, 0, TEX_N - 1)

    hit_b = in_bounds & MASK_BLUE[v_c, u_c]
    hit_y = in_bounds & MASK_YELLOW[v_c, u_c]
    bev_b = BEV_BLUE[v_c, u_c]
    bev_y = BEV_YELLOW[v_c, u_c]
    glow = SEAM_GLOW[v_c, u_c]
    return hit_b, hit_y, bev_b, bev_y, glow


def render(t, dt):
    frame[0] += 1
    W = VP["W"]
    H = VP["H"]
    COLS = VP["COLS"]
    ROWS = VP["ROWS"]
    SCR_X = VP["SCR_X"]
    SCR_Y = VP["SCR_Y"]
    HS = VP["HS"]
    CELL_BASE = VP["CELL_BASE"]
    glyph_offs = VP["glyph_offs"]
    frame_buf = VP["frame_buf"]
    frame_buf_flat = VP["frame_buf_flat"]

    by_ch = {}

    def _add_cell(r, c, ch, col_u8):
        lst = by_ch.get(ch)
        if lst is None:
            by_ch[ch] = ([int(CELL_BASE[r, c])], [col_u8])
        else:
            lst[0].append(int(CELL_BASE[r, c]))
            lst[1].append(col_u8)

    # 1. Render Left (Adam) and Right (God) hands
    pin = ease(t / T_HANDS_IN)
    slide_cols = int((1.0 - pin) * (COLS * 0.14))

    for r, c, ch, col_u8, hval in VP["HAND_L"]:
        cc = c - slide_cols
        if 0 <= cc < COLS:
            fade = clamp(pin * 1.25 - hval * 0.15)
            c_faded = (
                int(col_u8[0] * fade),
                int(col_u8[1] * fade),
                int(col_u8[2] * fade),
            )
            _add_cell(r, cc, ch, c_faded)

    for r, c, ch, col_u8, hval in VP["HAND_R"]:
        cc = c + slide_cols
        if 0 <= cc < COLS:
            fade = clamp(pin * 1.25 - hval * 0.15)
            c_faded = (
                int(col_u8[0] * fade),
                int(col_u8[1] * fade),
                int(col_u8[2] * fade),
            )
            _add_cell(r, cc, ch, c_faded)

    # 2. 3D Extruded Python Logo Ray-Caster
    ang = t * LOGO_OMEGA
    ca, sa = m.cos(ang), m.sin(ang)
    depth = 1.65

    mask_bbox = (np.abs(SCR_X) < 10.5) & (np.abs(SCR_Y) < 10.5)
    br, bc = np.where(mask_bbox)
    sx_b = SCR_X[br, bc]
    sy_b = SCR_Y[br, bc]
    hs_b = HS[br, bc]

    best_z = np.full(len(br), -1e9, dtype=np.float32)
    best_snake = np.zeros(len(br), dtype=np.int32)
    best_lum = np.zeros(len(br), dtype=np.float32)
    best_glow = np.zeros(len(br), dtype=np.float32)

    n_slices = 17
    for z_obj in np.linspace(-depth, depth, n_slices):
        if abs(ca) > 0.14:
            x_obj = (sx_b - z_obj * sa) / ca
            z_world = -x_obj * sa + z_obj * ca
            hit_b, hit_y, bev_b, bev_y, glow = _sample_logo_2d(x_obj, sy_b)
            hit = hit_b | hit_y

            nearer = hit & (z_world > best_z)
            if np.any(nearer):
                best_z = np.where(nearer, z_world, best_z)
                sn_id = np.where(hit_b, 1, 2)
                best_snake = np.where(nearer, sn_id, best_snake)

                is_face = abs(z_obj) >= (depth - 0.16)
                bev = np.where(hit_b, bev_b, bev_y)
                face_lum = (0.72 + 0.24 * abs(ca)) * (0.65 + 0.35 * bev)
                side_lum = 0.44 + 0.20 * abs(sa)
                lum_layer = np.where(is_face, face_lum, side_lum)
                best_lum = np.where(nearer, lum_layer, best_lum)
                best_glow = np.where(nearer, glow, best_glow)
        else:
            for x_try in np.linspace(-9.4, 9.4, 35):
                z_try = (sx_b - x_try * ca) / (sa if abs(sa) > 1e-4 else 1.0)
                in_slab = np.abs(z_try) <= depth
                if not np.any(in_slab):
                    continue
                hit_b, hit_y, _, _, _ = _sample_logo_2d(
                    np.full_like(sy_b, x_try), sy_b
                )
                hit_b &= in_slab
                hit_y &= in_slab
                hit = hit_b | hit_y
                z_world = -x_try * sa + z_try * ca
                nearer = hit & (z_world > best_z)
                if np.any(nearer):
                    best_z = np.where(nearer, z_world, best_z)
                    best_snake = np.where(nearer, np.where(hit_b, 1, 2), best_snake)
                    best_lum = np.where(nearer, 0.54, best_lum)

    hit_indices = np.where(best_snake > 0)[0]
    n_lchars = len(LOGO_CHARS)
    for idx_h in hit_indices:
        rr = int(br[idx_h])
        cc = int(bc[idx_h])
        sn = int(best_snake[idx_h])
        L = float(best_lum[idx_h])
        gl = float(best_glow[idx_h])
        hval = float(hs_b[idx_h])

        L_j = clamp(L * (0.94 + 0.10 * hval))
        ch = str(LOGO_CHARS[int(L_j * (n_lchars - 0.01))])
        lut_i = min(255, max(0, int(L_j * 255)))
        base_col = PY_BLUE_LUT[lut_i] if sn == 1 else PY_YELLOW_LUT[lut_i]
        r0, g0, b0 = int(base_col[0]), int(base_col[1]), int(base_col[2])

        if sn == 1 and gl > 0.12:
            g_k = clamp((gl - 0.12) * 1.4)
            col_u8 = (
                min(255, max(0, int(r0 + (255 - r0) * g_k))),
                min(255, max(0, int(g0 + (235 - g0) * g_k))),
                min(255, max(0, int(b0 + (115 - b0) * g_k))),
            )
        else:
            col_u8 = (r0, g0, b0)

        _add_cell(rr, cc, ch, col_u8)

    # 3. Vectorized NumPy glyph blitter
    frame_buf_flat[:] = BG_ARR
    for ch, (bases, cols) in by_ch.items():
        offs = glyph_offs.get(ch)
        if offs is None or len(offs) == 0:
            continue
        K = len(offs)
        flat_idx = (
            np.array(bases, dtype=np.int32)[:, None] + offs[None, :]
        ).ravel()
        color_arr = np.repeat(np.array(cols, dtype=np.uint8), K, axis=0)
        frame_buf_flat[flat_idx] = color_arr

    idx = VP["buf_idx"]
    img_update = Image.frombuffer("RGB", (W, H), frame_buf, "raw", "RGB", 0, 1)
    img_update.im.convert_into(VP["blocks"][idx])
    with frame_lock:
        ready_frame[0] = (VP["wrapped"][idx], W, H)
    VP["buf_idx"] = 1 - idx


def _reset_animation_clock():
    state["t0"] = time.perf_counter()
    state["last"] = 0.0
    frame[0] = 0
    rng.seed(21)


def do_manual_restart():
    _reset_animation_clock()
    audio_restart_event.set()


def restart(_=None):
    restart_event.set()


root.bind("r", restart)
root.bind("R", restart)


def animation_worker():
    state["t0"] = time.perf_counter()
    state["last"] = 0.0
    target_dt = 1.0 / FPS
    while not stop_event.is_set():
        if pending_size[0] is not None:
            nw, nh = pending_size[0]
            pending_size[0] = None
            with view_lock:
                VP.update(rebuild_viewport(nw, nh))

        if restart_event.is_set():
            restart_event.clear()
            do_manual_restart()

        t0 = time.perf_counter()
        t = t0 - state["t0"]
        dt = clamp(t - state["last"], 0.0, 0.1)
        state["last"] = t

        try:
            with view_lock:
                render(t, dt)
        except Exception:
            if stop_event.is_set():
                break
            raise

        el = time.perf_counter() - t0
        rem = max(0.001, target_dt - el)
        time.sleep(rem)


worker_thread = threading.Thread(target=animation_worker, daemon=True)
worker_thread.start()

aud_thread = threading.Thread(
    target=audio_worker,
    args=(stop_event, audio_restart_event, _reset_animation_clock),
    daemon=True,
)
aud_thread.start()


def tick():
    global photo
    if stop_event.is_set():
        return
    try:
        item = None
        with frame_lock:
            if ready_frame[0] is not None:
                item = ready_frame[0]
                ready_frame[0] = None
        if item is not None:
            frm, fw, fh = item
            if photo.width() != fw or photo.height() != fh:
                photo = ImageTk.PhotoImage(Image.new("RGB", (fw, fh)))
                cv.itemconfig(canvas_img_id, image=photo)
            photo.paste(frm)
        root.after(8, tick)
    except tk.TclError:
        pass


root.after(8, tick)
root.mainloop()