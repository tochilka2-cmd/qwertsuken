"""Значки раскладок для трея: qwertsuken/icons/layout-{en,ru,ua}[-off].{svg,png}.

Запуск из корня проекта: python3 packaging/make_layout_icons.py (нужен GdkPixbuf с SVG).
"""
import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402

# код -> (фон, полоса снизу)
STYLES = {"en": ("#1f5fbf", None), "ru": ("#c4342b", None), "ua": ("#0057b7", "#ffd700")}
SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <defs><clipPath id="r"><rect x="1" y="1" width="62" height="62" rx="12"/></clipPath></defs>
  <g clip-path="url(#r)">
    <rect width="64" height="64" fill="{bg}"/>{bar}
  </g>
  <text x="32" y="{y}" font-family="DejaVu Sans, sans-serif" font-weight="bold" font-size="35" fill="{fg}" text-anchor="middle">{text}</text>
</svg>
"""

for code, (bg, bar) in STYLES.items():
    for off in (False, True):
        svg = SVG.format(
            bg="#6b6f76" if off else bg, fg="#d5d8dc" if off else "#ffffff", text=code.upper(),
            y=42 if bar else 45,
            bar=f'\n    <rect y="52" width="64" height="12" fill="{"#a9adb3" if off else bar}"/>' if bar else "")
        base = f"qwertsuken/icons/layout-{code}" + ("-off" if off else "")
        with open(base + ".svg", "w") as f:
            f.write(svg)
        GdkPixbuf.Pixbuf.new_from_file_at_size(base + ".svg", 128, 128).savev(base + ".png", "png", [], [])
