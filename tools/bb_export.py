#!/usr/bin/env python3
"""Export palettes as bb app themes (bb theme CSS, light + dark).

Reads <slug>/desktop/<slug>.app-theme.json (colours) and <slug>/theme.spec.json
(ANSI terminal colours), and writes <out>/<slug>/theme.css. The default <out>
is bb's custom-theme directory (`bb theme dir`), so the themes show up in
Settings → Appearance and `bb theme list`; nothing is activated. Palettes with
a matching Shiki theme also get a theme.json naming it, for code and diffs.

bb reads themes from the data dir of the machine its *server* runs on. When
that is another host, export with --out and copy the folders there.

    tools/bb_export.py tokyonight-storm catppuccin-frappe   # install these
    tools/bb_export.py --all --out /tmp/bb-themes           # all, elsewhere
    bb theme set tokyonight-storm                           # then activate

A slug that is also a bb built-in id (dracula, gruvbox) installs as rain-<slug>.

Token model: bb derives its neutral ramp from --canvas / --ink and its focus
and selection tints from --primary; see bb's theming reference (bb-cli skill,
references/theming.md).
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))
from build_theme import Resolver, contrast, mix  # noqa: E402

# Bundled Shiki themes (https://shiki.style/themes) for code blocks and diffs:
# slug prefix -> (dark, light). Unlisted palettes keep bb's Pierre default.
CODE_THEMES = {
    "catppuccin-frappe": ("catppuccin-frappe", "catppuccin-latte"),
    "catppuccin-macchiato": ("catppuccin-macchiato", "catppuccin-latte"),
    "catppuccin-mocha": ("catppuccin-mocha", "catppuccin-latte"),
    "dracula": ("dracula", "pierre-light"),
    "everforest-dark": ("everforest-dark", "everforest-light"),
    "gruvbox": ("gruvbox-dark-medium", "gruvbox-light-medium"),
    "kanagawa-dragon": ("kanagawa-dragon", "kanagawa-lotus"),
    "kanagawa-wave": ("kanagawa-wave", "kanagawa-lotus"),
    "librekai": ("monokai", "pierre-light"),
    "nord": ("nord", "pierre-light"),
    "rose-pine-moon": ("rose-pine-moon", "rose-pine-dawn"),
    "rose-pine": ("rose-pine", "rose-pine-dawn"),
    "solarized-osaka": ("solarized-dark", "solarized-light"),
    "tokyonight": ("tokyo-night", "pierre-light"),
}


def code_theme(slug):
    best = max((k for k in CODE_THEMES if slug == k or slug.startswith(k + "-")), key=len, default=None)
    return CODE_THEMES.get(best)


# bb's built-in theme ids win over a custom folder of the same name.
BUILTIN_IDS = {"default", "nord", "dracula", "solarized", "gruvbox", "catppuccin"}


def theme_id(slug):
    return f"rain-{slug}" if slug in BUILTIN_IDS else slug


MIN_TEXT = 4.5  # body-size text that carries meaning
MIN_SUBTLE = 3.0  # hints, placeholders, settled machinery text


def legible(colour, bg, toward, floor):
    """`colour`, nudged toward `toward` until it reaches `floor` contrast on `bg`.
    Text tiers move toward the ink; hues move toward black or white so a
    warning stays amber rather than turning the colour of the ink."""
    c, t = colour, 0.0
    while contrast(c, bg) < floor and t < 1:
        t = round(t + 0.05, 2)
        c = mix(colour, toward, t)
    return c


def on(fill, a, b):
    return a if contrast(fill, a) >= contrast(fill, b) else b


def block(app, ansi):
    bg, ink = app["background"], app["text"]
    pole = on(bg, "#000000", "#FFFFFF")  # black on a light canvas, white on a dark one
    sec = legible(app.get("text_secondary", mix(ink, bg, 0.3)), bg, ink, MIN_TEXT)
    sub = legible(app.get("text_muted", mix(ink, bg, 0.42)), bg, ink, MIN_SUBTLE)
    danger = app.get("danger", "#E5484D")
    warning = app.get("warning", app.get("state", "#E0AF68"))
    positive = app.get("positive", "#46A758")
    link = app.get("link", app["accent"])
    v = {
        "--canvas": bg,
        "--ink": ink,
        "--primary": app["accent"],
        "--primary-foreground": app.get("on_accent", on(app["accent"], bg, ink)),
        "--muted-foreground": sec,
        "--subtle-foreground": sub,
        "--readback-foreground": mix(sec, sub, 0.5),
        "--destructive": danger,
        "--destructive-foreground": app.get("on_danger", on(danger, bg, ink)),
        "--destructive-text": legible(danger, bg, pole, MIN_TEXT),
        "--warning": warning,
        "--warning-text": legible(warning, bg, pole, MIN_TEXT),
        "--attention": app.get("state", warning),
        "--success": positive,
        "--diff-added": positive,
        "--diff-removed": danger,
        "--file-accent": legible(link, bg, pole, MIN_TEXT),
    }
    if "panel" in app:  # tinted sidebar instead of bb's canvas/ink mix
        v["--sidebar"] = app["panel"]
    if "raised" in app:
        v["--popover"] = app["raised"]
    for i, c in enumerate(ansi):
        v[f"--ansi-{i}"] = c
        v[f"--ansi-bg-fg-{i}"] = on(c, "#000000", "#FFFFFF")
    return "\n".join(f"  {k}: {c};" for k, c in v.items())


def resolve_ansi(palette, refs):
    if not palette or not refs:
        return []
    R = Resolver(palette, None)
    return [R(r)[0][:7] for r in refs]


def css(slug):
    app = json.loads((ROOT / slug / "desktop" / f"{slug}.app-theme.json").read_text())
    spec = json.loads((ROOT / slug / "theme.spec.json").read_text())
    if app.get("mode", "dark") != "dark":
        raise SystemExit(f"{slug}: expected a dark app-theme at the top level")
    dark = block(app, resolve_ansi(spec["palette"], spec.get("ansi")))
    head = (f"/* {app['name']} for bb: generated by rain-themes tools/bb_export.py\n"
            f"   from {slug}/desktop/{slug}.app-theme.json. Edit the spec, not this file. */\n")
    light = app.get("light")
    if not light:  # dark-only palette: light mode keeps bb's default look
        return head + f".dark {{\n{dark}\n}}\n"
    lspec = spec.get("light", {})
    lblock = block(light, resolve_ansi(lspec.get("palette"), lspec.get("ansi")))
    return head + f":root,\n.light {{\n{lblock}\n}}\n.dark {{\n{dark}\n}}\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("slugs", nargs="*")
    ap.add_argument("--all", action="store_true", help="every palette with an app-theme")
    ap.add_argument("--out", help="theme directory (default: `bb theme dir`)")
    a = ap.parse_args()
    slugs = sorted(p.parent.name for p in ROOT.glob("*/theme.spec.json")) if a.all else a.slugs
    if not slugs:
        ap.error("name at least one slug, or --all")
    out = Path(a.out) if a.out else Path(subprocess.run(
        ["bb", "theme", "dir"], check=True, capture_output=True, text=True).stdout.strip())
    for slug in slugs:
        d = out / theme_id(slug)
        d.mkdir(parents=True, exist_ok=True)
        (d / "theme.css").write_text(css(slug))
        code = code_theme(slug)
        if code:
            (d / "theme.json").write_text(json.dumps(
                {"codeTheme": {"dark": code[0], "light": code[1]}}, indent=2) + "\n")
        print(f"{slug}: {d / 'theme.css'}")
        if theme_id(slug) != slug:
            print(f"  (installed as {theme_id(slug)}: bb has a built-in '{slug}')")


if __name__ == "__main__":
    main()
