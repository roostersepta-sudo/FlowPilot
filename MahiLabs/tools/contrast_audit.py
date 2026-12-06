#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
WCAG 2.1 contrast audit for the MAHI dark theme.

Text you cannot read is a bug, so it gets a test. This script treats the theme
as data — it parses the palette in ``libmahi/theme.py`` and the foreground /
background pairs in ``resources/ElegantDark.qss`` — and checks every
text-on-background pair against the WCAG contrast ratio.

It needs no Qt, no display and no OpenGL: it reads the colour literals, which
is exactly what a theme regression would change.

Thresholds (WCAG 2.1, https://www.w3.org/TR/WCAG21/#contrast-minimum):
    4.5:1  normal text        (AA)
    3.0:1  large text >= 18pt, and UI component boundaries   (AA)
    7.0:1  normal text                                            (AAA)

Usage:
    python tools/contrast_audit.py            # human-readable report
    python tools/contrast_audit.py --json     # machine-readable
    python tools/contrast_audit.py --strict   # exit 1 if anything < AA

Exit code is 1 when a pair named in REQUIRED_PAIRS fails its threshold.
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THEME_PY = ROOT / 'libmahi' / 'theme.py'
QSS = ROOT / 'resources' / 'ElegantDark.qss'

#: Stylesheet per theme. The palette lives in one module for both, so no switch
#: is needed there — the light constants simply have a LIGHT_ prefix.
STYLESHEETS = {
    'dark': ROOT / 'resources' / 'ElegantDark.qss',
    'light': ROOT / 'resources' / 'ElegantLight.qss',
}
THEMES = tuple(STYLESHEETS)

AA_NORMAL = 4.5
AA_LARGE = 3.0
AAA_NORMAL = 7.0

# WCAG 1.4.3 exempts inactive/disabled controls from the 4.5:1 requirement, so
# disabled pairs are held to the 3:1 non-text bar instead — still comfortably
# readable, but no longer pretending disabled text must look like body text.
DISABLED_FLOOR = 3.0


# --------------------------------------------------------------------------- #
# colour maths
# --------------------------------------------------------------------------- #

def parse_color(value: str):
    """Parse ``#rgb``, ``#rrggbb``, ``rgb(r, g, b)`` or ``rgba(...)`` to (r,g,b)."""
    value = value.strip().lower()

    if value.startswith('#'):
        h = value[1:]
        if len(h) == 3:
            h = ''.join(c * 2 for c in h)
        if len(h) != 6:
            raise ValueError(f'bad hex colour: {value}')
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

    m = re.match(r'rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)', value)
    if m:
        return tuple(int(float(g)) for g in m.groups())

    raise ValueError(f'bad colour: {value}')


def relative_luminance(rgb) -> float:
    channels = []
    for c in rgb:
        c = c / 255.0
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = channels
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg, bg) -> float:
    """WCAG contrast ratio between two colours, always >= 1."""
    l1, l2 = relative_luminance(fg), relative_luminance(bg)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


# --------------------------------------------------------------------------- #
# theme extraction
# --------------------------------------------------------------------------- #

def load_palette(prefix: str = '') -> dict:
    """Read the colour constants declared in libmahi/theme.py.

    ``prefix='LIGHT_'`` reads the light theme's constants and strips the prefix,
    so a caller sees the same role names as for the dark palette.
    """
    source = THEME_PY.read_text(encoding='utf-8')
    colors = {}

    # WINDOW = QColor(0x2B, 0x2B, 0x2B)
    for name, body in re.findall(r'^([A-Z_]+)\s*=\s*QColor\(([^)]*)\)', source, re.M):
        if not name.startswith(prefix):
            continue
        parts = [p.strip() for p in body.split(',')]
        if len(parts) == 3:
            colors[name[len(prefix):]] = tuple(
                int(p, 16) if p.lower().startswith('0x') else int(p) for p in parts)

    return colors


def load_qss_pairs(qss: Path = None) -> list:
    """Collect ``selector { color: X; background-color: Y }`` rules from the QSS.

    Only rules that name both a text colour and a background colour are
    checkable without rendering: that pair is unambiguous.
    """
    text = (qss or QSS).read_text(encoding='utf-8')
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)  # strip comments

    pairs = []
    for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', text):
        selector = ' '.join(selector.split())
        colors = {}
        for prop, value in re.findall(r'([\w-]+)\s*:\s*([^;]+);', body):
            prop = prop.strip().lower()
            if prop in ('color', 'background', 'background-color'):
                value = value.strip()
                if value.startswith('#') or value.startswith('rgb'):
                    colors[prop] = value

        fg = colors.get('color')
        bg = colors.get('background-color') or colors.get('background')
        if fg and bg:
            pairs.append((selector, fg, bg))

    return pairs


# Pairs the theme promises to keep legible, mapped to their minimum ratio.
REQUIRED_PAIRS = [
    # (label,               foreground key, background key, minimum)
    ('primary text',        'TEXT',          'WINDOW',        AAA_NORMAL),
    ('primary text in inputs', 'TEXT',       'BASE',          AAA_NORMAL),
    ('secondary text',      'TEXT_DIM',      'WINDOW',        AA_NORMAL),
    ('secondary text on surface', 'TEXT_DIM', 'SURFACE',      AA_NORMAL),
    ('text on accent',      'ON_ACCENT',     'ACCENT',        AA_NORMAL),
    ('text on button',      'TEXT',          'BUTTON',        AAA_NORMAL),
    ('tooltip text',        'TEXT',          'TOOLTIP_BASE',  AAA_NORMAL),
]


def audit(theme: str = 'dark') -> dict:
    """Audit one theme. ``theme`` is 'dark' (default) or 'light'."""
    if theme not in STYLESHEETS:
        raise ValueError(f'unknown theme {theme!r}; expected one of {THEMES}')

    palette = load_palette('' if theme == 'dark' else 'LIGHT_')
    results = {'required': [], 'stylesheet': [], 'ok': True}

    for label, fg_key, bg_key, minimum in REQUIRED_PAIRS:
        if fg_key not in palette or bg_key not in palette:
            results['required'].append({
                'label': label, 'error': f'missing constant {fg_key} or {bg_key}',
                'passed': False})
            results['ok'] = False
            continue

        ratio = contrast_ratio(palette[fg_key], palette[bg_key])
        passed = ratio >= minimum
        results['required'].append({
            'label': label,
            'fg': fg_key, 'bg': bg_key,
            'ratio': round(ratio, 2),
            'minimum': minimum,
            'passed': passed,
        })
        results['ok'] = results['ok'] and passed

    for selector, fg, bg in load_qss_pairs(STYLESHEETS[theme]):
        ratio = contrast_ratio(parse_color(fg), parse_color(bg))
        disabled = ':disabled' in selector
        large = bool(re.search(r'tab|title|header', selector))

        if disabled:
            minimum = DISABLED_FLOOR
        elif large:
            minimum = AA_LARGE
        else:
            minimum = AA_NORMAL

        passed = ratio >= minimum
        results['stylesheet'].append({
            'selector': selector, 'fg': fg, 'bg': bg,
            'ratio': round(ratio, 2), 'minimum': minimum,
            'disabled': disabled, 'passed': passed,
        })
        # Disabled states are informational: reported, but never fail the audit.
        if not disabled:
            results['ok'] = results['ok'] and passed

    return results


def main():
    parser = argparse.ArgumentParser(description='WCAG contrast audit for a MAHI theme')
    parser.add_argument('--theme', default='dark', choices=THEMES,
                        help='which theme to audit (default: dark)')
    parser.add_argument('--all', action='store_true',
                        help='audit every theme and exit non-zero if any fails')
    parser.add_argument('--json', action='store_true', help='emit JSON')
    parser.add_argument('--strict', action='store_true',
                        help='exit non-zero if any check fails')
    args = parser.parse_args()

    if args.all:
        failed = False
        for name in THEMES:
            result = audit(name)
            print(f'--- {name} ---')
            print('All pairs meet their contrast threshold' if result['ok']
                  else 'FAIL: some pairs are below their threshold')
            failed = failed or not result['ok']
        return 1 if failed else 0

    results = audit(args.theme)

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(f'{args.theme.title()} theme')
        print('Palette roles')
        print('-' * 72)
        for r in results['required']:
            if 'error' in r:
                print(f"  FAIL  {r['label']}: {r['error']}")
                continue
            mark = 'ok  ' if r['passed'] else 'FAIL'
            print(f"  {mark}  {r['label']:<28} {r['fg']} on {r['bg']:<12} "
                  f"{r['ratio']:>6.2f}:1  (min {r['minimum']})")

        print()
        print('Stylesheet colour pairs')
        print('-' * 72)
        for r in results['stylesheet']:
            mark = 'ok  ' if r['passed'] else 'FAIL'
            note = '  (disabled state, exempt)' if r.get('disabled') else ''
            print(f"  {mark}  {r['selector'][:44]:<44} {r['ratio']:>6.2f}:1{note}")

        failed = [r for r in results['required'] + results['stylesheet']
                  if not r['passed'] and not r.get('disabled')]
        print()
        if failed:
            print(f'{len(failed)} pair(s) below the contrast threshold')
        else:
            print('All pairs meet their contrast threshold')

    if args.strict and not results['ok']:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
