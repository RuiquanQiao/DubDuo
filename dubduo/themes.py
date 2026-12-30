"""How the interface looks (设置 › 外观): a style (colours, corners, titles) times light or dark, and a text size.
The colours themselves live in web/style.css ([data-look="<style>-<light|dark>"]); here only what the native window needs
before the page has drawn: the colour behind the page while it loads and the thin line around the window (Windows draws
it; the title bar itself is part of the page: web/window.js)."""

# style -> its name, and per mode (window background, window border)
STYLES = {
    "linear": ("Linear", {"light": ("#f8f8f9", "#dcdade"), "dark": ("#0f1011", "#2a2c31")}),
    "notion": ("Notion", {"light": ("#ffffff", "#dddcda"), "dark": ("#191919", "#383836")}),
    "github": ("GitHub", {"light": ("#ffffff", "#d1d9e0"), "dark": ("#0d1117", "#3d444d")}),
    "things": ("Things", {"light": ("#f2f3f4", "#d9dbdd"), "dark": ("#1c1e21", "#3a3e43")}),
    "pi": ("Pi", {"light": ("#fcfcfc", "#d4d4d4"), "dark": ("#1b1b1b", "#3a3a3a")}),
    "classic": ("石墨", {"light": ("#f3f4f6", "#d5d8de"), "dark": ("#151515", "#383838")}),
    "midnight": ("午夜", {"light": ("#edf1f8", "#cdd6e6"), "dark": ("#0f1420", "#2a3347")}),
    "paper": ("纸本", {"light": ("#ebe7e2", "#cfc8bf"), "dark": ("#1d1a17", "#3d3730")}),
}
MODES = ["system", "light", "dark"]
SIZES = ["compact", "standard", "large"]
LAYOUTS = ["stack", "split", "picture"]
DEFAULT = {"style": "linear", "mode": "system", "ui_size": "standard", "editor_layout": "stack"}
LOOKS = {f"{s}-{m}": {"label": label, "dark": m == "dark", "bg": bg, "border": border}
         for s, (label, modes) in STYLES.items() for m, (bg, border) in modes.items()}
_ALLOWED = {"style": STYLES, "mode": MODES, "ui_size": SIZES, "editor_layout": LAYOUTS}


def system_dark():
    """Windows' 'choose your app mode' (dark unless set to light); dark when it can't be read."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except Exception:  # noqa: BLE001  (not Windows, or the value is missing)
        return True


def resolve(style, mode):
    """The look a choice shows: mode 'system' follows Windows."""
    dark = system_dark() if mode not in ("light", "dark") else mode == "dark"
    return f"{style if style in STYLES else DEFAULT['style']}-{'dark' if dark else 'light'}"


def clean(d):
    """The appearance settings present in d, unknown values replaced by the defaults."""
    return {k: d[k] if d[k] in ok else DEFAULT[k] for k, ok in _ALLOWED.items() if k in d}
