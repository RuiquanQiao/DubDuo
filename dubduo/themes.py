"""Interface themes and text sizes (settings 'theme', 'ui_size'). The colours themselves live in web/style.css
([data-look=…]); here only what the native window needs before the page has drawn: whether the look is dark,
the colour behind the page while it loads, and the colour of the thin line around the window (Windows draws it; the
title bar itself is part of the page: web/window.js)."""

# look id -> window background, window border as #rrggbb, dark
LOOKS = {
    "graphite": {"label": "石墨", "dark": True, "bg": "#151515", "border": "#383838"},
    "midnight": {"label": "午夜", "dark": True, "bg": "#0f1420", "border": "#2a3347"},
    "daylight": {"label": "日光", "dark": False, "bg": "#f3f4f6", "border": "#d5d8de"},
    "paper": {"label": "纸本", "dark": False, "bg": "#ebe7e2", "border": "#cfc8bf"},
}
THEMES = ["system", *LOOKS]  # "system": 石墨 or 日光, as Windows is set (dark or light apps)
SIZES = ["compact", "standard", "large"]


def system_dark():
    """Windows' 'choose your app mode' (dark unless set to light); dark when it can't be read."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except Exception:  # noqa: BLE001  (not Windows, or the value is missing)
        return True


def resolve(theme):
    """The look a theme preference shows: 'system' follows Windows; an unknown value falls back to 石墨."""
    if theme == "system":
        return "graphite" if system_dark() else "daylight"
    return theme if theme in LOOKS else "graphite"


def clean(theme, size):
    return (theme if theme in THEMES else "graphite"), (size if size in SIZES else "standard")
