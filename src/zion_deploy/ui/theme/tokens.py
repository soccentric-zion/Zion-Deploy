"""Design tokens: macOS light appearance. One accent colour (system blue); green/orange/red are for state only."""
from __future__ import annotations

LIGHT = {
    "bg": "#F5F5F7",          # window content
    "toolbar": "#ECECEE",     # top bar, status bar
    "surface": "#FFFFFF",     # cards, inputs, log views
    "border": "#D1D1D6",
    "divider": "#D1D1D6",
    "text": "#1D1D1F", "text2": "#6E6E73", "text3": "#A1A1A6",
    "accent": "#007AFF", "accent_hi": "#2D8CFF", "accent_lo": "#0067D6", "on_accent": "#FFFFFF",
    "hover": "#EFEFF4", "pressed": "#E3E3E8", "track": "#E3E3E8", "icon": "#8E8E93",
    "ok": "#248A3D", "warn": "#B25000", "danger": "#D70015",
    "ok_bg": "#E6F4EA", "warn_bg": "#FFF3DF", "danger_bg": "#FDEBEC", "info_bg": "#E8F1FF",
    "log_bg": "#FFFFFF", "log_text": "#1D1D1F", "log_sys": "#8E8E93", "log_err": "#D70015", "log_warn": "#B25000",
    "log_ok": "#248A3D",
}

# Fixed type scale (px): caption 12, body 13, section 14-16, title 20.
FONT_FAMILIES = [".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue", "Segoe UI", "Ubuntu", "Cantarell",
                 "Noto Sans", "DejaVu Sans", "sans-serif"]
MONO_FAMILIES = ["SF Mono", "Menlo", "Consolas", "DejaVu Sans Mono", "Liberation Mono", "monospace"]
BASE_PX = 13

# 8 px grid
S1, S2, S3, S4, S6 = 8, 12, 16, 24, 32
