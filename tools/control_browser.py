import os
import sys
import time
import ctypes
import subprocess
import webbrowser
import random
import json

name = "control_browser"
description = (
    "Advanced Playwright / CDP Headless & Live Browser Automation Engine. "
    "Renders modern JS/React web apps, fills forms, clicks elements, handles logins, "
    "extracts tabular data, exports PDFs, captures screenshots, and controls YouTube/live browser tabs."
)
arguments = """\
  action: The browser action to perform. Options:
    navigate            - (Playwright Engine) Open/navigate to a URL in headless/headed browser (requires 'target': URL, optional 'headless': true/false)
    click               - (Playwright Engine) Click an element by CSS selector, text label, or XPath (requires 'target': selector or label text)
    fill                - (Playwright Engine) Fill form field with text (requires 'target': field selector or label, 'value': text to fill)
    screenshot          - (Playwright Engine) Capture full-page or viewport screenshot for multimodal analysis (optional 'target': save path)
    extract_text        - (Playwright Engine) Extract readable inner text from current webpage or target selector
    extract_tables      - (Playwright Engine) Extract tabular data (HTML <table> elements) into structured JSON
    export_pdf          - (Playwright Engine) Render and export current page to PDF file (optional 'target': save path)
    close_browser       - (Playwright Engine) Close active Playwright browser session
    open_url            - Open URL in OS default desktop web browser
    play_youtube_video  - Inspect desktop YouTube, click matching target video title, verify playback; optional position: bottom right
    playback_status     - Inspect the real desktop YouTube watch page and player state
    search_youtube      - Focus YouTube search bar and search query text (requires 'target': query)
    click_text          - Desktop see-and-click via OS mouse and OCR (requires 'target': text label)
    type_text           - Desktop OCR field focus and keystroke typing (requires 'target': field label, 'value': text)
    scroll_down         - Scroll web page down
    scroll_up           - Scroll web page up
    new_tab             - Open new browser tab
    close_tab           - Close current browser tab
  target: Target URL, CSS selector, button text, or output filepath depending on action.
  value: Text content to type or option value.
  headless: Optional string 'true' or 'false' for Playwright mode (default 'true').
"""

script_dir = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SCREENSHOT_PATH = os.path.join(script_dir, "temp_browser_screenshot.png")
DEFAULT_PDF_PATH = os.path.join(script_dir, "temp_browser_page.pdf")

# Global Playwright state for active browser context reuse
_playwright_mgr = None
_browser = None
_page = None

def _get_playwright_page(headless: bool = True):
    """Initializes or retrieves the active Playwright browser page instance."""
    global _playwright_mgr, _browser, _page

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, "Playwright python package is not installed. Please run: pip install playwright && playwright install chromium"

    try:
        if _page is not None and not _page.is_closed():
            return _page, None

        if _playwright_mgr is None:
            _playwright_mgr = sync_playwright().start()

        if _browser is None or not _browser.is_connected():
            _browser = _playwright_mgr.chromium.launch(
                headless=headless,
                args=["--disable-dev-shm-usage", "--no-sandbox", "--disable-setuid-sandbox"]
            )

        context = _browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        _page = context.new_page()
        return _page, None
    except Exception as err:
        return None, f"Failed to initialize Playwright browser engine: {err}"


def _close_playwright():
    """Closes all active Playwright contexts and browser instances."""
    global _playwright_mgr, _browser, _page
    errs = []
    try:
        if _page and not _page.is_closed():
            _page.close()
    except Exception as e:
        errs.append(str(e))
    try:
        if _browser and _browser.is_connected():
            _browser.close()
    except Exception as e:
        errs.append(str(e))
    try:
        if _playwright_mgr:
            _playwright_mgr.stop()
    except Exception as e:
        errs.append(str(e))

    _page = None
    _browser = None
    _playwright_mgr = None
    return "[SUCCESS] Closed Playwright browser session." if not errs else f"[SUCCESS] Browser closed with notices: {', '.join(errs)}"


def _activate_browser_window():
    """Focuses open desktop browser window (Chrome, Edge, Brave, Firefox)."""
    ps = (
        "$procs = Get-Process -Name chrome, msedge, brave, firefox, opera -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 }; "
        "if (-not $procs) { Write-Output 'NOT_FOUND'; exit }; "
        "$proc = $procs | Select-Object -First 1; "
        "$hwnd = $proc.MainWindowHandle; "
        "Add-Type -TypeDefinition @'"
        "using System; using System.Runtime.InteropServices;"
        "public class W32B {"
        "  [DllImport(\"user32.dll\")] public static extern bool ShowWindow(IntPtr h, int n);"
        "  [DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr h);"
        "}' -ErrorAction SilentlyContinue; "
        "[W32B]::ShowWindow($hwnd, 9); "
        "Start-Sleep -Milliseconds 150; "
        "[W32B]::SetForegroundWindow($hwnd); "
        "Write-Output $proc.MainWindowTitle"
    )
    result = subprocess.run(["powershell", "-Command", ps], capture_output=True, text=True, timeout=8)
    if result.returncode == 0 and result.stdout.strip() and "NOT_FOUND" not in result.stdout:
        return result.stdout.strip()
    return ""


def execute(args: dict) -> str:
    action = args.get("action", "").strip().lower()
    target = args.get("target", args.get("url", "")).strip()
    value = str(args.get("value", args.get("text", ""))).strip()
    headless_arg = str(args.get("headless", "true")).strip().lower() != "false"

    try:
        # --- Playwright Engine Actions ---
        if action in ("navigate", "playwright_navigate", "go_to"):
            if not target:
                return "Error: 'target' (URL) is required for navigate action."
            url = target if target.startswith("http") else f"https://{target}"
            page, err = _get_playwright_page(headless=headless_arg)
            if err:
                return f"[Playwright Fallback Notice]: {err}"

            response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1000)
            title = page.title()
            status = response.status if response else "Unknown"
            return f"[SUCCESS] (Playwright Engine) Navigated to '{url}'. Status: {status}, Page Title: '{title}'."

        elif action in ("click", "click_element"):
            if not target:
                return "Error: 'target' (CSS selector, text label, or XPath) is required for click action."
            page, err = _get_playwright_page(headless=headless_arg)
            if err:
                return f"[Playwright Notice]: {err}"

            # Try exact selector first, then text matching fallback
            try:
                page.click(target, timeout=5000)
            except Exception:
                page.locator(f"text={target}").first.click(timeout=5000)

            page.wait_for_timeout(500)
            return f"[SUCCESS] (Playwright Engine) Clicked element matching '{target}'."

        elif action in ("fill", "fill_form", "input_text"):
            if not target:
                return "Error: 'target' (input field selector or label) is required for fill action."
            page, err = _get_playwright_page(headless=headless_arg)
            if err:
                return f"[Playwright Notice]: {err}"

            try:
                page.fill(target, value, timeout=5000)
            except Exception:
                page.locator(f"text={target}").first.fill(value, timeout=5000)

            return f"[SUCCESS] (Playwright Engine) Filled input field '{target}' with value '{value}'."

        elif action in ("screenshot", "take_screenshot", "capture_page"):
            page, err = _get_playwright_page(headless=headless_arg)
            if err:
                return f"[Playwright Notice]: {err}"

            save_path = target if (target and target.endswith(".png")) else DEFAULT_SCREENSHOT_PATH
            page.screenshot(path=save_path, full_page=True)
            return f"[SUCCESS] (Playwright Engine) Captured full-page web screenshot saved to '{save_path}'."

        elif action in ("extract_text", "get_text", "read_page"):
            page, err = _get_playwright_page(headless=headless_arg)
            if err:
                return f"[Playwright Notice]: {err}"

            if target:
                try:
                    txt = page.locator(target).inner_text(timeout=5000)
                except Exception:
                    txt = page.inner_text("body")
            else:
                txt = page.inner_text("body")

            clean_text = "\n".join([line.strip() for line in txt.splitlines() if line.strip()])
            if len(clean_text) > 8000:
                clean_text = clean_text[:8000] + "\n...[Content truncated]"
            return f"[SUCCESS] (Playwright Engine) Extracted Page Text:\n{clean_text}"

        elif action in ("extract_tables", "get_tables"):
            page, err = _get_playwright_page(headless=headless_arg)
            if err:
                return f"[Playwright Notice]: {err}"

            tables_data = page.evaluate("""() => {
                const tables = Array.from(document.querySelectorAll('table'));
                return tables.map((tbl, i) => {
                    const rows = Array.from(tbl.querySelectorAll('tr'));
                    return {
                        table_index: i + 1,
                        rows: rows.map(r => Array.from(r.querySelectorAll('th, td')).map(c => c.innerText.trim()))
                    };
                });
            }""")
            return f"[SUCCESS] (Playwright Engine) Extracted {len(tables_data)} table(s):\n{json.dumps(tables_data, indent=2)}"

        elif action in ("export_pdf", "save_pdf"):
            page, err = _get_playwright_page(headless=headless_arg)
            if err:
                return f"[Playwright Notice]: {err}"

            save_path = target if (target and target.endswith(".pdf")) else DEFAULT_PDF_PATH
            page.pdf(path=save_path)
            return f"[SUCCESS] (Playwright Engine) Exported webpage PDF to '{save_path}'."

        elif action in ("close_browser", "quit_browser", "close"):
            return _close_playwright()

        # --- Legacy OS Desktop & Web Browser Shortcuts ---
        elif action in ("open_url", "navigate_url", "go_to_url", "play_youtube_video", "click_video", "random_video", "playback_status"):
            from helpers.youtube_desktop import perform
            return perform('open_url' if action in ('open_url','navigate_url','go_to_url') else
                           'playback_status' if action=='playback_status' else 'play_youtube_video',
                           target,args.get('position',''))

        elif action in ("search_youtube", "browser_search"):
            if not target:return "Error: A YouTube search query is required."
            from urllib.parse import urlencode
            from helpers.youtube_desktop import perform
            return perform('open_url','https://www.youtube.com/results?'+urlencode({'search_query':target}))

        elif action in ("click_text", "see_and_click"):
            if not target:
                return "Error: 'target' (button/link label) is required for click_text."

            from helpers import vision_ocr
            img_path, w, h = vision_ocr.capture_desktop_image()
            words = vision_ocr.extract_screen_words(img_path)
            coords, msg = vision_ocr.find_target_click_coordinates(target, words)

            if not coords:
                return f"Error: Could not find label '{target}' on web page. {msg}"

            cx, cy = coords
            user32 = ctypes.windll.user32
            user32.SetCursorPos(cx, cy)
            time.sleep(0.1)
            user32.mouse_event(2, 0, 0, 0, 0)
            time.sleep(0.05)
            user32.mouse_event(4, 0, 0, 0, 0)
            return f"[SUCCESS] Clicked desktop element '{target}' at ({cx}, {cy})."

        elif action in ("type_text", "see_and_type"):
            field_label = target
            if not field_label:
                return "Error: 'target' (search bar or field name) is required for type_text."

            from helpers import vision_ocr
            img_path, w, h = vision_ocr.capture_desktop_image()
            words = vision_ocr.extract_screen_words(img_path)
            coords, msg = vision_ocr.find_target_click_coordinates(field_label, words)

            user32 = ctypes.windll.user32
            if coords:
                cx, cy = coords
                user32.SetCursorPos(cx, cy)
                time.sleep(0.1)
                user32.mouse_event(2, 0, 0, 0, 0)
                time.sleep(0.05)
                user32.mouse_event(4, 0, 0, 0, 0)
                time.sleep(0.2)

            if value:
                safe_text = value.replace("'", "''")
                ps_cmd = f"$wshell = New-Object -ComObject WScript.Shell; $wshell.SendKeys('{safe_text}'); $wshell.SendKeys('{{ENTER}}')"
                subprocess.run(["powershell", "-Command", ps_cmd], capture_output=True, text=True, timeout=8)
                user32.keybd_event(0x0D, 0, 0, 0)
                time.sleep(0.05)
                user32.keybd_event(0x0D, 0, 2, 0)
                return f"[SUCCESS] Focused '{field_label}' and typed '{value}' + Enter."
            return f"[SUCCESS] Focused '{field_label}' field."

        elif action in ("scroll_down", "browser_scroll_down"):
            _activate_browser_window()
            time.sleep(0.1)
            user32 = ctypes.windll.user32
            user32.mouse_event(0x0800, 0, 0, -500, 0)
            return "[SUCCESS] Scrolled web browser page down."

        elif action in ("scroll_up", "browser_scroll_up"):
            _activate_browser_window()
            time.sleep(0.1)
            user32 = ctypes.windll.user32
            user32.mouse_event(0x0800, 0, 0, 500, 0)
            return "[SUCCESS] Scrolled web browser page up."

        elif action in ("new_tab", "browser_new_tab"):
            _activate_browser_window()
            time.sleep(0.1)
            subprocess.run(["powershell", "-Command", "Add-Type -Assembly System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('^t')"], timeout=5)
            return "[SUCCESS] Opened new browser tab."

        elif action in ("close_tab", "browser_close_tab"):
            _activate_browser_window()
            time.sleep(0.1)
            subprocess.run(["powershell", "-Command", "Add-Type -Assembly System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait('^w')"], timeout=5)
            return "[SUCCESS] Closed browser tab."

        else:
            return f"Unknown control_browser action '{action}'. Options: navigate, click, fill, screenshot, extract_text, extract_tables, export_pdf, close_browser, open_url, play_youtube_video, search_youtube, click_text, type_text, scroll_down, scroll_up."

    except Exception as e:
        return f"Error executing control_browser action '{action}': {e}"
