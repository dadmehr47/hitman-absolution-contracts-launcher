"""Make the window title bar follow the user's Windows theme (dark/light and accent colour)."""
import sys


def _reg(path, name):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except Exception:
        return None


def apply(win):
    """Call on a window after it exists. Does nothing on other systems or old Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        dwm = ctypes.windll.dwmapi

        dark = ctypes.c_int(1 if _reg(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                                      "AppsUseLightTheme") == 0 else 0)
        for attr in (20, 19):  # dark title bar (new and old attribute numbers)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), 4)

        accent = _reg(r"Software\Microsoft\Windows\DWM", "AccentColor")
        if _reg(r"Software\Microsoft\Windows\DWM", "ColorPrevalence") == 1 and accent is not None:
            r, g, b = accent & 255, (accent >> 8) & 255, (accent >> 16) & 255
            color = ctypes.c_int(r | (g << 8) | (b << 16))
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), 4)  # title bar colour (Windows 11)
            text = ctypes.c_int(0x000000 if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else 0xFFFFFF)
            dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), 4)  # title text colour

        # ask Windows to redraw the title bar
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x37)
    except Exception:
        pass
