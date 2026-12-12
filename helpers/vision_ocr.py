import os
import re
import sys
import ctypes
import subprocess
import json
import time
from PIL import Image, ImageDraw, ImageFont

script_dir = os.path.dirname(os.path.abspath(__file__))
OCR_PS1 = os.path.join(script_dir, "run_ocr.ps1")

def capture_desktop_image(output_path=None):
    if not output_path:
        output_path = os.path.join(script_dir, "temp_screenshot.png")

    u32 = ctypes.windll.user32
    g32 = ctypes.windll.gdi32

    w = u32.GetSystemMetrics(0)
    h = u32.GetSystemMetrics(1)

    hdc_s = u32.GetDC(0)
    hdc_m = g32.CreateCompatibleDC(hdc_s)
    hbmp = g32.CreateCompatibleBitmap(hdc_s, w, h)
    g32.SelectObject(hdc_m, hbmp)
    g32.BitBlt(hdc_m, 0, 0, w, h, hdc_s, 0, 0, 0x00CC0020 | 0x40000000)

    class BMIH(ctypes.Structure):
        _fields_ = [
            ('biSize', ctypes.c_uint32),
            ('biWidth', ctypes.c_int32),
            ('biHeight', ctypes.c_int32),
            ('biPlanes', ctypes.c_uint16),
            ('biBitCount', ctypes.c_uint16),
            ('biCompression', ctypes.c_uint32),
            ('biSizeImage', ctypes.c_uint32),
            ('biXPelsPerMeter', ctypes.c_int32),
            ('biYPelsPerMeter', ctypes.c_int32),
            ('biClrUsed', ctypes.c_uint32),
            ('biClrImportant', ctypes.c_uint32),
        ]

    bmi = BMIH()
    bmi.biSize = ctypes.sizeof(BMIH)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32

    buf = ctypes.create_string_buffer(w * h * 4)
    g32.GetDIBits(hdc_m, hbmp, 0, h, buf, ctypes.byref(bmi), 0)

    g32.DeleteObject(hbmp)
    g32.DeleteDC(hdc_m)
    u32.ReleaseDC(0, hdc_s)

    img = Image.frombytes('RGBA', (w, h), buf.raw, 'raw', 'BGRA')
    img_rgb = img.convert('RGB')
    img_rgb.save(output_path)
    return output_path, w, h

def capture_active_window_image(output_path=None, hwnd=None, title_substring=None):
    """
    Captures only the target/active foreground window bounding box instead of the full 4K screen.
    Eliminates vision projector downsampling blur for code, terminals, and web browsers.
    Returns: (output_path, width, height, window_title)
    """
    u32 = ctypes.windll.user32
    g32 = ctypes.windll.gdi32

    if not output_path:
        output_path = os.path.join(script_dir, "temp_window_crop.png")

    target_hwnd = hwnd
    if not target_hwnd and title_substring:
        import win32gui
        def _enum_cb(h, extra):
            if win32gui.IsWindowVisible(h) and title_substring.lower() in win32gui.GetWindowText(h).lower():
                extra.append(h)
        found = []
        win32gui.EnumWindows(_enum_cb, found)
        if found:
            target_hwnd = found[0]

    if not target_hwnd:
        target_hwnd = u32.GetForegroundWindow()

    length = u32.GetWindowTextLengthW(target_hwnd)
    title_buf = ctypes.create_unicode_buffer(length + 1)
    u32.GetWindowTextW(target_hwnd, title_buf, length + 1)
    win_title = title_buf.value or "Active Window"

    class RECT(ctypes.Structure):
        _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                    ('right', ctypes.c_long), ('bottom', ctypes.c_long)]

    rect = RECT()
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    try:
        dwmapi = ctypes.windll.dwmapi
        res = dwmapi.DwmGetWindowAttribute(target_hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect))
        if res != 0:
            u32.GetWindowRect(target_hwnd, ctypes.byref(rect))
    except Exception:
        u32.GetWindowRect(target_hwnd, ctypes.byref(rect))

    w = max(10, rect.right - rect.left)
    h = max(10, rect.bottom - rect.top)

    hdc_s = u32.GetDC(0)
    hdc_m = g32.CreateCompatibleDC(hdc_s)
    hbmp = g32.CreateCompatibleBitmap(hdc_s, w, h)
    g32.SelectObject(hdc_m, hbmp)
    g32.BitBlt(hdc_m, 0, 0, w, h, hdc_s, rect.left, rect.top, 0x00CC0020 | 0x40000000)

    class BMIH(ctypes.Structure):
        _fields_ = [
            ('biSize', ctypes.c_uint32),
            ('biWidth', ctypes.c_int32),
            ('biHeight', ctypes.c_int32),
            ('biPlanes', ctypes.c_uint16),
            ('biBitCount', ctypes.c_uint16),
            ('biCompression', ctypes.c_uint32),
            ('biSizeImage', ctypes.c_uint32),
            ('biXPelsPerMeter', ctypes.c_int32),
            ('biYPelsPerMeter', ctypes.c_int32),
            ('biClrUsed', ctypes.c_uint32),
            ('biClrImportant', ctypes.c_uint32),
        ]

    bmi = BMIH()
    bmi.biSize = ctypes.sizeof(BMIH)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32

    buf = ctypes.create_string_buffer(w * h * 4)
    g32.GetDIBits(hdc_m, hbmp, 0, h, buf, ctypes.byref(bmi), 0)

    g32.DeleteObject(hbmp)
    g32.DeleteDC(hdc_m)
    u32.ReleaseDC(0, hdc_s)

    img = Image.frombytes('RGBA', (w, h), buf.raw, 'raw', 'BGRA')
    img_rgb = img.convert('RGB')
    img_rgb.save(output_path)
    return output_path, w, h, win_title

def capture_intelligent_roi(output_path=None, target=None, pad=12):
    """
    Intelligent Region-of-Interest (ROI) Window Cropping for Gemma Vision.
    
    Dynamically identifies the foreground active window (IDE, terminal, browser, dialog),
    applies DPI-aware extended DWM frame rect extraction with safety padding,
    clamps to virtual screen space across multi-monitor setups, and avoids 1440p/4K downsampling blur.
    
    Returns: (output_path, width, height, window_title, is_roi_crop)
    """
    if not output_path:
        output_path = os.path.join(script_dir, "temp_roi_crop.png")

    u32 = ctypes.windll.user32
    g32 = ctypes.windll.gdi32

    # Virtual desktop coordinates (covers all connected monitors)
    SM_XVIRTUALSCREEN = 76
    SM_YVIRTUALSCREEN = 77
    SM_CXVIRTUALSCREEN = 78
    SM_CYVIRTUALSCREEN = 79
    v_left = u32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    v_top = u32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    v_width = u32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    v_height = u32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    v_right = v_left + v_width
    v_bottom = v_top + v_height

    # Check for target window by title or active foreground
    target_hwnd = None
    if target and target.lower() not in ("all", "desktop", "full", "screen", "active", "window", "active_window"):
        try:
            import win32gui
            def _enum_cb(h, extra):
                if win32gui.IsWindowVisible(h) and target.lower() in win32gui.GetWindowText(h).lower():
                    extra.append(h)
            found = []
            win32gui.EnumWindows(_enum_cb, found)
            if found:
                target_hwnd = found[0]
        except Exception:
            pass

    if not target_hwnd:
        target_hwnd = u32.GetForegroundWindow()

    # Verify target window is a real application (not desktop/taskbar or minimized)
    win_title = "Active Application"
    is_valid_app = False
    if target_hwnd:
        length = u32.GetWindowTextLengthW(target_hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        u32.GetWindowTextW(target_hwnd, title_buf, length + 1)
        win_title = title_buf.value or "Active Window"

        class_buf = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(target_hwnd, class_buf, 256)
        class_name = class_buf.value or ""

        # Filter out Progman, WorkerW, Shell_TrayWnd
        if class_name not in ("Progman", "WorkerW", "Shell_TrayWnd") and not u32.IsIconic(target_hwnd):
            is_valid_app = True

    # If not a valid window or target requested full screen, fall back to desktop capture
    if not is_valid_app or (target and target.lower() in ("all", "desktop", "full", "screen")):
        saved_path, w, h = capture_desktop_image(output_path=output_path)
        return saved_path, w, h, "Full Desktop", False

    # Extract DWM extended frame bounds with DPI accuracy
    class RECT(ctypes.Structure):
        _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                    ('right', ctypes.c_long), ('bottom', ctypes.c_long)]

    rect = RECT()
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    try:
        dwmapi = ctypes.windll.dwmapi
        res = dwmapi.DwmGetWindowAttribute(target_hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect))
        if res != 0:
            u32.GetWindowRect(target_hwnd, ctypes.byref(rect))
    except Exception:
        u32.GetWindowRect(target_hwnd, ctypes.byref(rect))

    # Add safety padding to retain window border & title bar clarity
    x1 = max(v_left, rect.left - pad)
    y1 = max(v_top, rect.top - pad)
    x2 = min(v_right, rect.right + pad)
    y2 = min(v_bottom, rect.bottom + pad)

    w = max(50, x2 - x1)
    h = max(50, y2 - y1)

    # Capture ROI bitmap from screen DC
    hdc_s = u32.GetDC(0)
    hdc_m = g32.CreateCompatibleDC(hdc_s)
    hbmp = g32.CreateCompatibleBitmap(hdc_s, w, h)
    g32.SelectObject(hdc_m, hbmp)
    g32.BitBlt(hdc_m, 0, 0, w, h, hdc_s, x1, y1, 0x00CC0020 | 0x40000000)

    class BMIH(ctypes.Structure):
        _fields_ = [
            ('biSize', ctypes.c_uint32),
            ('biWidth', ctypes.c_int32),
            ('biHeight', ctypes.c_int32),
            ('biPlanes', ctypes.c_uint16),
            ('biBitCount', ctypes.c_uint16),
            ('biCompression', ctypes.c_uint32),
            ('biSizeImage', ctypes.c_uint32),
            ('biXPelsPerMeter', ctypes.c_int32),
            ('biYPelsPerMeter', ctypes.c_int32),
            ('biClrUsed', ctypes.c_uint32),
            ('biClrImportant', ctypes.c_uint32),
        ]

    bmi = BMIH()
    bmi.biSize = ctypes.sizeof(BMIH)
    bmi.biWidth = w
    bmi.biHeight = -h
    bmi.biPlanes = 1
    bmi.biBitCount = 32

    buf = ctypes.create_string_buffer(w * h * 4)
    g32.GetDIBits(hdc_m, hbmp, 0, h, buf, ctypes.byref(bmi), 0)

    g32.DeleteObject(hbmp)
    g32.DeleteDC(hdc_m)
    u32.ReleaseDC(0, hdc_s)

    img = Image.frombytes('RGBA', (w, h), buf.raw, 'raw', 'BGRA')
    img_rgb = img.convert('RGB')
    img_rgb.save(output_path)
    return output_path, w, h, win_title, True

def fuse_screen_image_and_ocr(image_path: str) -> str:
    """
    Extracts text from image using Windows Native OCR and formats a clean text overview
    with center (x, y) click coordinates to accompany the visual frame for 100% accuracy.
    """
    words = extract_screen_words(image_path)
    if not words:
        return ""
    sorted_words = sorted(words, key=lambda w: (w["y"] // 22, w["x"]))
    text_lines = []
    current_line = []
    last_y_bucket = None

    def _format_line(line_words):
        txt = " ".join(item["text"] for item in line_words)
        x_min = min(item["x"] for item in line_words)
        x_max = max(item["x"] + item["w"] for item in line_words)
        y_min = min(item["y"] for item in line_words)
        y_max = max(item["y"] + item["h"] for item in line_words)
        cx = (x_min + x_max) // 2
        cy = (y_min + y_max) // 2
        return f'{txt} [center: ({cx}, {cy})]'

    for w in sorted_words:
        y_bucket = w["y"] // 22
        if last_y_bucket is not None and y_bucket != last_y_bucket:
            text_lines.append(_format_line(current_line))
            current_line = [w]
        else:
            current_line.append(w)
        last_y_bucket = y_bucket

    if current_line:
        text_lines.append(_format_line(current_line))

    snippet = "\n".join(text_lines[:30])
    return f"\n[Native OCR Text & Clickable Coordinates]:\n{snippet}\n"

def extract_screen_words(image_path):
    """
    Runs Windows Native OCR on an image and returns a list of detected words with coordinates:
    [{"text": word, "x": x, "y": y, "w": w, "h": h, "cx": x+w/2, "cy": y+h/2}]
    """
    if not os.path.exists(image_path):
        return []

    try:
        cmd = [
            "powershell", "-ExecutionPolicy", "Bypass",
            "-File", OCR_PS1,
            "-ImagePath", image_path
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        lines = proc.stdout.splitlines()

        words = []
        for line in lines:
            line_str = line.strip()
            if "|" in line_str:
                parts = line_str.split("|")
                if len(parts) >= 5:
                    w_text = parts[0].strip()
                    try:
                        x = int(parts[1])
                        y = int(parts[2])
                        w = int(parts[3])
                        h = int(parts[4])
                        words.append({
                            "text": w_text,
                            "x": x,
                            "y": y,
                            "w": w,
                            "h": h,
                            "cx": x + (w // 2),
                            "cy": y + (h // 2)
                        })
                    except Exception:
                        pass
        return words
    except Exception as e:
        print(f"[OCR Error]: {e}", file=sys.stderr)
        return []

def find_target_click_coordinates(target_text, words):
    """Searches OCR results for target_text (single word or multi-word phrase) and returns best (x, y) center coordinates."""
    if not target_text or not words:
        return None, "No target text or OCR words provided."

    def _norm(s: str) -> str:
        return re.sub(r"[^\w\s]", "", s.lower()).strip()

    target_clean = _norm(target_text)
    if not target_clean:
        target_clean = target_text.lower().strip()
    target_tokens = [t for t in target_clean.split() if t]

    # 1. Exact single-word match
    if len(target_tokens) == 1:
        tok = target_tokens[0]
        for w in words:
            if _norm(w["text"]) == tok:
                return (w["cx"], w["cy"]), f"Found exact match '{w['text']}' at ({w['cx']}, {w['cy']})"

    # Group words into horizontal lines for accurate multi-word button matching (e.g. "Create New World", "Create New")
    sorted_words = sorted(words, key=lambda w: (w["y"] // 22, w["x"]))
    lines = []
    cur_line = []
    last_bucket = None
    for w in sorted_words:
        b = w["y"] // 22
        if last_bucket is not None and abs(b - last_bucket) > 1:
            lines.append(cur_line)
            cur_line = [w]
        else:
            cur_line.append(w)
        last_bucket = b
    if cur_line:
        lines.append(cur_line)

    # 2. Contiguous multi-word phrase match on the same line
    if len(target_tokens) >= 1:
        for line_words in lines:
            norm_line = [_norm(w["text"]) for w in line_words]
            n = len(target_tokens)
            for i in range(len(line_words) - n + 1):
                if norm_line[i:i + n] == target_tokens:
                    span = line_words[i:i + n]
                    cx = (min(w["x"] for w in span) + max(w["x"] + w["w"] for w in span)) // 2
                    cy = (min(w["y"] for w in span) + max(w["y"] + w["h"] for w in span)) // 2
                    matched_str = " ".join(w["text"] for w in span)
                    return (cx, cy), f"Found phrase match '{matched_str}' at ({cx}, {cy})"

    # 3. Line substring / token overlap match (handles 'Create New World' matching button 'Create New' or vice versa)
    best_span = None
    best_score = 0.0
    sig_tokens = [t for t in target_tokens if len(t) >= 2] or target_tokens
    for line_words in lines:
        line_str = " ".join(_norm(w["text"]) for w in line_words).strip()
        if not line_str:
            continue
        if target_clean in line_str or (len(line_str) >= 4 and line_str in target_clean):
            matched_words = [w for w in line_words if _norm(w["text"]) in sig_tokens or any(t in _norm(w["text"]) for t in sig_tokens)]
            span = matched_words if matched_words else line_words
            score = len(span) / max(1, len(line_words)) + 1.0
            if score > best_score:
                best_score = score
                best_span = span
        else:
            matched_words = [w for w in line_words if _norm(w["text"]) in sig_tokens]
            if len(matched_words) >= max(1, len(sig_tokens) - 1) and len(sig_tokens) >= 2:
                score = len(matched_words) / float(len(sig_tokens))
                if score > best_score:
                    best_score = score
                    best_span = matched_words

    if best_span:
        cx = (min(w["x"] for w in best_span) + max(w["x"] + w["w"] for w in best_span)) // 2
        cy = (min(w["y"] for w in best_span) + max(w["y"] + w["h"] for w in best_span)) // 2
        matched_str = " ".join(w["text"] for w in best_span)
        return (cx, cy), f"Found button match '{matched_str}' at ({cx}, {cy})"

    # 4. Partial single-word substring match (require word length >= 3 to prevent matching 'a' or 'in')
    for w in words:
        w_clean = _norm(w["text"])
        if len(w_clean) >= 3 and (target_clean in w_clean or w_clean in target_clean):
            return (w["cx"], w["cy"]), f"Found partial match '{w['text']}' at ({w['cx']}, {w['cy']})"

    return None, f"Target text '{target_text}' not found on screen."

def draw_visual_grid(image_path, output_grid_path=None, grid_size=150):
    """Draws a numbered coordinate grid over screenshot for Gemma's vision model."""
    if not output_grid_path:
        output_grid_path = os.path.join(script_dir, "temp_grid_screenshot.png")

    img = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(img)
    w, h = img.size

    # Draw vertical grid lines
    for x in range(0, w, grid_size):
        draw.line([(x, 0), (x, h)], fill=(255, 0, 0), width=1)
        for y in range(0, h, grid_size):
            draw.text((x + 4, y + 4), f"({x},{y})", fill=(255, 255, 0))

    # Draw horizontal grid lines
    for y in range(0, h, grid_size):
        draw.line([(0, y), (w, y)], fill=(255, 0, 0), width=1)

    img.save(output_grid_path)
    return output_grid_path

def verify_screen_change(before_image_path, after_image_path, min_diff_percent=0.005):
    """
    Compares two screenshots to visually verify if a mouse click / desktop action produced UI change.
    Returns: (is_changed: bool, diff_percent: float, summary_msg: str)
    """
    if not os.path.exists(before_image_path) or not os.path.exists(after_image_path):
        return False, 0.0, "Screen verification skipped: screenshot file(s) missing."

    try:
        from PIL import ImageChops, ImageStat
        img1 = Image.open(before_image_path).convert("RGB")
        img2 = Image.open(after_image_path).convert("RGB")

        if img1.size != img2.size:
            img2 = img2.resize(img1.size)

        diff = ImageChops.difference(img1, img2)
        stat = ImageStat.Stat(diff)
        sum_channel_diff = sum(stat.sum)
        total_pixels = img1.size[0] * img1.size[1] * 3 * 255.0

        diff_percent = (sum_channel_diff / total_pixels) if total_pixels > 0 else 0.0
        is_changed = diff_percent >= min_diff_percent

        if is_changed:
            msg = f"Visual verification SUCCESS: Desktop UI changed by {diff_percent * 100:.2f}% following action."
        else:
            msg = f"Visual verification NOTICE: Desktop UI minimal change ({diff_percent * 100:.2f}% variation)."

        return is_changed, diff_percent, msg
    except Exception as e:
        return False, 0.0, f"Visual verification error: {e}"

