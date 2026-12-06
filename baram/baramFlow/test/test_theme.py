#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Regression tests for the dark theme's legibility guarantees.

These are deliberately Qt-free: they assert on the theme's *data* (the palette
constants and the stylesheet), so they run in CI and on machines without a
display or OpenGL, which is where a theme regression is easiest to ship
unnoticed. The rendering itself is exercised by the applications.

Run with:  pytest baram/baramFlow/test/test_theme.py
"""

import re
import sys
from pathlib import Path

import pytest

BARAM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BARAM / 'tools'))

from contrast_audit import (AA_NORMAL, AAA_NORMAL, audit, contrast_ratio,  # noqa: E402
                            load_palette, load_qss_pairs, parse_color,
                            relative_luminance)

QSS = BARAM / 'resources' / 'ElegantDark.qss'
THEME = BARAM / 'libbaram' / 'theme.py'


def test_audit_passes():
    """Every non-disabled text/background pair meets its WCAG threshold."""
    results = audit()
    failures = [r for r in results['required'] + results['stylesheet']
                if not r['passed'] and not r.get('disabled')]
    assert not failures, (
        'contrast failures: ' +
        ', '.join(f"{f.get('label') or f.get('selector')} "
                  f"{f['ratio']}:1 (min {f['minimum']})" for f in failures))


def test_primary_text_is_aaa():
    """Body text is comfortably above AAA, not merely at the AA floor."""
    palette = load_palette()
    for fg, bg in [('TEXT', 'WINDOW'), ('TEXT', 'BASE'), ('TEXT', 'BUTTON')]:
        ratio = contrast_ratio(palette[fg], palette[bg])
        assert ratio >= AAA_NORMAL, f'{fg} on {bg} is only {ratio:.2f}:1'


def test_accent_carries_white_text():
    """Selection colour must keep white text readable — this was a real bug.

    The original accent (#3d7eff) gave white text only 3.73:1, below AA, which
    is why the accent was darkened to #2f6fe4.
    """
    palette = load_palette()
    ratio = contrast_ratio(palette['ON_ACCENT'], palette['ACCENT'])
    assert ratio >= AA_NORMAL, f'white on accent is {ratio:.2f}:1'
    assert palette['ACCENT'] != (0x3D, 0x7E, 0xFF), 'the old low-contrast accent is back'


def test_no_black_on_dark_disabled_buttons():
    """The old stylesheet painted disabled buttons black-on-dark.

    Regression guard for the specific defect: a `color: rgb(0,0,0)` paired with
    a dark gradient.
    """
    body = re.sub(r'/\*.*?\*/', '', QSS.read_text(encoding='utf-8'), flags=re.S)
    assert 'color: rgb(0, 0, 0)' not in body
    assert 'color:rgb(0,0,0)' not in body


def test_no_hardcoded_light_surfaces():
    """No rule may paint a light background — that defeats the dark theme.

    Measured by luminance, not by channel value: a saturated accent like
    #2f6fe4 has a high blue channel but is dark in perceived lightness, and is
    exactly the kind of fill a selection needs.
    """
    for selector, fg, bg in load_qss_pairs():
        luminance = relative_luminance(parse_color(bg))
        assert luminance < 0.45, (
            f'{selector} paints a light background {bg} (luminance {luminance:.2f})')


def test_stylesheet_is_well_formed():
    text = QSS.read_text(encoding='utf-8')
    body = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    assert body.count('{') == body.count('}'), 'unbalanced braces in the stylesheet'
    assert len(load_qss_pairs()) > 10, 'stylesheet lost most of its rules'


def test_stylesheet_and_palette_agree_on_accent():
    """The QSS literals and the palette constants must not drift apart."""
    source = THEME.read_text(encoding='utf-8')
    m = re.search(r'ACCENT\s*=\s*QColor\(([^)]*)\)', source)
    r, g, b = (int(x.strip(), 16) for x in m.group(1).split(','))
    accent = '#{:02x}{:02x}{:02x}'.format(r, g, b)

    body = re.sub(r'/\*.*?\*/', '', QSS.read_text(encoding='utf-8'), flags=re.S)
    assert accent in body.lower().replace(' ', ''), (
        f'palette accent {accent} is not used in the stylesheet — the two have drifted')


def test_both_entry_points_apply_the_theme():
    """A theme that is never installed is the bug we started from."""
    for main in ('baramFlow/main.py', 'baramMesh/main.py'):
        source = (BARAM / main).read_text(encoding='utf-8')
        assert 'apply_theme(application)' in source, f'{main} does not apply the theme'
        assert '#app.setStyleSheet' not in source, f'{main} still has the commented-out stylesheet'
