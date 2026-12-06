#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Regression tests for the dark theme's legibility guarantees.

These are deliberately Qt-free: they assert on the theme's *data* (the palette
constants and the stylesheet), so they run in CI and on machines without a
display or OpenGL, which is where a theme regression is easiest to ship
unnoticed. The rendering itself is exercised by the applications.

Run with:  pytest mahi/mahiflow/test/test_theme.py
"""

import re
import sys
from pathlib import Path

import pytest

MAHI = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(MAHI / 'tools'))

from contrast_audit import (AA_NORMAL, AAA_NORMAL, audit, contrast_ratio,  # noqa: E402
                            load_palette, load_qss_pairs, parse_color,
                            relative_luminance)

QSS = MAHI / 'resources' / 'ElegantDark.qss'
LIGHT_QSS = MAHI / 'resources' / 'ElegantLight.qss'
THEME = MAHI / 'libmahi' / 'theme.py'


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
    for main in ('mahiflow/main.py', 'mahimesh/main.py'):
        source = (MAHI / main).read_text(encoding='utf-8')
        assert 'apply_theme(application' in source, f'{main} does not apply the theme'
        assert '#app.setStyleSheet' not in source, f'{main} still has the commented-out stylesheet'


# --------------------------------------------------------------------------- #
# The light theme. Same guarantees, opposite luminance: the audit that catches
# dark-on-dark catches light-on-light, but the two "no light surface" style
# assertions are inverted, so they need their own cases.
# --------------------------------------------------------------------------- #

def test_light_audit_passes():
    results = audit('light')
    failures = [r for r in results['required'] + results['stylesheet']
                if not r['passed'] and not r.get('disabled')]
    assert not failures, (
        'light contrast failures: ' +
        ', '.join(f"{f.get('label') or f.get('selector')} {f['ratio']}:1" for f in failures))


def test_light_primary_text_is_aaa():
    palette = load_palette('LIGHT_')
    for fg, bg in [('TEXT', 'WINDOW'), ('TEXT', 'BASE'), ('TEXT', 'BUTTON')]:
        ratio = contrast_ratio(palette[fg], palette[bg])
        assert ratio >= AAA_NORMAL, f'light {fg} on {bg} is only {ratio:.2f}:1'


def test_light_disabled_text_clears_the_floor_on_every_surface():
    """Disabled text must stay legible on the darkest light surface, not just
    on the window. #8a8a8a looked fine on #f2f2f2 but was 2.7:1 on a button."""
    palette = load_palette('LIGHT_')
    for bg in ('WINDOW', 'BASE', 'BUTTON', 'SURFACE'):
        ratio = contrast_ratio(palette['TEXT_DISABLED'], palette[bg])
        assert ratio >= 3.0, f'light disabled text on {bg} is {ratio:.2f}:1'


def test_light_stylesheet_paints_no_dark_surfaces():
    """The inverse of the dark-theme check: every background must be light.

    Accent fills are the exception, exactly as in the dark theme — text drawn on
    them is checked by the audit instead.
    """
    for selector, fg, bg in load_qss_pairs(LIGHT_QSS):
        colour = parse_color(bg)
        luminance = relative_luminance(colour)
        is_accent = colour == parse_color('#1a56c8')
        assert luminance > 0.55 or is_accent, (
            f'{selector} paints a dark background {bg} (luminance {luminance:.2f})')


def test_light_stylesheet_is_well_formed():
    body = re.sub(r'/\*.*?\*/', '', LIGHT_QSS.read_text(encoding='utf-8'), flags=re.S)
    assert body.count('{') == body.count('}')
    assert len(load_qss_pairs(LIGHT_QSS)) > 10


def test_light_stylesheet_and_palette_agree_on_accent():
    source = THEME.read_text(encoding='utf-8')
    m = re.search(r'LIGHT_ACCENT\s*=\s*QColor\(([^)]*)\)', source)
    r, g, b = (int(x.strip(), 16) for x in m.group(1).split(','))
    accent = '#{:02x}{:02x}{:02x}'.format(r, g, b)

    body = re.sub(r'/\*.*?\*/', '', LIGHT_QSS.read_text(encoding='utf-8'), flags=re.S)
    assert accent in body.lower().replace(' ', ''), (
        f'light palette accent {accent} is not used in the light stylesheet')


def test_both_stylesheets_are_registered_as_resources():
    """A stylesheet that is not in the .qrc cannot be read at runtime."""
    qrc = (MAHI / 'resource.qrc').read_text(encoding='utf-8')
    assert 'ElegantDark.qss' in qrc
    assert 'ElegantLight.qss' in qrc


def test_apply_theme_rejects_unknown_names():
    """A typo in --theme or the settings file must not silently do nothing."""
    source = THEME.read_text(encoding='utf-8')
    assert 'raise ValueError' in source
    assert "THEMES = ('dark', 'light')" in source


def test_theme_choice_is_persisted():
    """Each app stores the choice beside its other preferences."""
    flow = (MAHI / 'mahiflow' / 'coredb' / 'app_settings.py').read_text(encoding='utf-8')
    mesh = (MAHI / 'mahimesh' / 'settings' / 'app_settings.py').read_text(encoding='utf-8')
    for source, name in ((flow, 'MahiFlow'), (mesh, 'MahiMesh')):
        assert 'THEME' in source, f'{name} settings have no theme key'
        assert 'def getTheme' in source and 'def setTheme' in source, name


def test_both_entry_points_read_the_stored_theme():
    for main in ('mahiflow/main.py', 'mahimesh/main.py'):
        source = (MAHI / main).read_text(encoding='utf-8')
        assert 'getTheme()' in source, f'{main} ignores the stored theme'
        assert '--theme' in source, f'{main} has no --theme override'
