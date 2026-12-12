"""Display a frozen Windows desktop and return the color clicked as hex."""

import ctypes
import sys
import tkinter as tk
from ctypes import wintypes

from PIL import ImageGrab, ImageTk


def pick_color():
    user32 = ctypes.windll.user32
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    left, top = (user32.GetSystemMetrics(index) for index in (76, 77))
    root = tk.Tk(className='V6ScreenColorPicker')
    root.withdraw()
    try:
        desktop = ImageGrab.grab(all_screens=True).convert('RGB')
        width, height = desktop.size
        root.title('V6 Screen Color Picker')
        root.overrideredirect(True)
        root.attributes('-topmost', True)
        root.geometry(f'{width}x{height}+0+0')
        canvas = tk.Canvas(root, highlightthickness=0, borderwidth=0, cursor='crosshair')
        canvas.pack(fill='both', expand=True)
        image = ImageTk.PhotoImage(desktop, master=root)
        canvas.create_image(0, 0, image=image, anchor='nw')
        selected = None

        def choose(event):
            nonlocal selected
            x, y = event.x, event.y
            if 0 <= x < width and 0 <= y < height:
                selected = '#'+''.join(f'{channel:02x}' for channel in desktop.getpixel((x, y)))
                root.quit()

        canvas.bind('<ButtonRelease-1>', choose)
        root.bind('<Escape>', lambda _event: root.quit())
        root.bind('<ButtonRelease-3>', lambda _event: root.quit())
        root.protocol('WM_DELETE_WINDOW', root.quit)
        root.deiconify()
        root.update_idletasks()
        # Tk geometry treats negative offsets as offsets from the opposite edge.
        # Use screen coordinates for monitors left of or above the primary one.
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *([ctypes.c_int]*4), wintypes.UINT]
        handle = user32.GetParent(root.winfo_id()) or root.winfo_id()
        user32.SetWindowPos(handle, wintypes.HWND(-1), left, top, width, height, 0x0040)
        root.focus_force()
        root.mainloop()
        return selected
    finally:
        root.destroy()


if __name__ == '__main__':
    color = pick_color()
    if color:
        sys.stdout.write(color+'\n')
