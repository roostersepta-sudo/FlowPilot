#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Tests for the ML prediction layer.

These run headless — pure NumPy, no Qt widgets, no display — so they work in
CI, in Anaconda and in Colab.

The important assertions are not "the code runs" but:
  * the surrogates agree with closed-form physics the models never saw;
  * every model is accurate enough to be worth showing;
  * predictions outside the trained range are flagged, not returned as fact;
  * the comparison against simulated results tells the truth about why it
    cannot compare when there are no results.
"""

import json
import math
import sys
from pathlib import Path

import pytest

BARAM = Path(__file__).resolve().parents[3]   # test/ -> ml/ -> flowpilot/ -> baram/
sys.path.insert(0, str(BARAM))

from flowpilot.ml import models, service  # noqa: E402


# --------------------------------------------------------------------------- #
# registry
# --------------------------------------------------------------------------- #

def test_bundled_model_count():
    all_models = service.listModels()
    assert len(all_models) >= 10, 'the post-processing section advertises ten models'


def test_every_model_is_well_described():
    """The UI is built from this metadata, so it must be complete."""
    for spec in service.listModels():
        assert spec['name']
        assert spec['description']
        assert spec['parameters'], f"{spec['name']} has no parameters"
        assert spec['metrics'], f"{spec['name']} has no outputs"

        for p in spec['parameters']:
            assert p['label'] and p['unit'] is not None
            assert p['minimum'] < p['maximum']
            assert p['minimum'] <= p['default'] <= p['maximum'], \
                f"{spec['name']}.{p['name']} default is outside its own range"

        for m in spec['metrics']:
            assert m['label'] and m['unit'] is not None


def test_model_names_are_unique():
    names = [s['name'] for s in service.listModels()]
    assert len(names) == len(set(names))


# --------------------------------------------------------------------------- #
# accuracy — the point of the layer
# --------------------------------------------------------------------------- #

def test_all_models_are_accurate():
    """No model ships with an R² below 0.95.

    A surrogate that is not accurate is worse than no surrogate: it produces a
    confident wrong answer.
    """
    failures = {}
    for model in models.all_models():
        worst = min(model.accuracy().values())
        if worst < 0.95:
            failures[model.name] = round(worst, 3)
    assert not failures, f'models below the accuracy bar: {failures}'


def test_relative_error_is_reported():
    for model in models.all_models():
        errors = model.relativeError()
        assert errors
        # Median relative error under 15% is the bar for a usable estimate.
        assert max(errors.values()) < 0.15, \
            f'{model.name} median error {errors}'


# --------------------------------------------------------------------------- #
# physics — checked against independent closed forms
# --------------------------------------------------------------------------- #

def test_pipe_pressure_drop_matches_darcy_weisbach():
    """Hand-computed Darcy-Weisbach with Blasius, independent of the model."""
    D, L, v, rho, mu = 0.05, 5.0, 3.0, 998.0, 1e-3

    re = rho * v * D / mu
    f = 0.3164 * re ** -0.25
    expected = f * (L / D) * 0.5 * rho * v * v

    result = service.predict('pipe-pressure-drop', {
        'diameter': D, 'length': L, 'velocity': v, 'density': rho, 'viscosity': mu})

    assert result['values']['reynolds'] == pytest.approx(re, rel=1e-3)
    assert result['values']['pressureDrop'] == pytest.approx(expected, rel=1e-2)


def test_nusselt_matches_dittus_boelter():
    re, pr, k, D = 5e4, 7.0, 0.6, 0.05
    expected_nu = 0.023 * re ** 0.8 * pr ** 0.4
    expected_h = expected_nu * k / D

    result = service.predict('pipe-nusselt', {
        'reynolds': re, 'prandtl': pr, 'diameter': D, 'conductivity': k})

    assert result['values']['nusselt'] == pytest.approx(expected_nu, rel=1e-2)
    assert result['values']['h'] == pytest.approx(expected_h, rel=2e-2)


def test_boundary_layer_matches_turbulent_correlation():
    v, x, nu = 10.0, 0.5, 1.5e-5
    rex = v * x / nu
    expected_delta_mm = 0.37 * x / rex ** 0.2 * 1000.0

    result = service.predict('boundary-layer', {
        'velocity': v, 'length': x, 'kinematicViscosity': nu})

    assert result['values']['thickness'] == pytest.approx(expected_delta_mm, rel=1e-2)


def test_airfoil_lift_matches_thin_airfoil_theory():
    aoa, ar, cd0, e = 4.0, 7.0, 0.012, 0.85
    cl = 2.0 * math.pi * math.radians(aoa) / (1.0 + 2.0 / ar)
    expected_ld = abs(cl) / (cd0 + cl * cl / (math.pi * ar * e))

    result = service.predict('airfoil-lift', {
        'aoa': aoa, 'aspectRatio': ar, 'cd0': cd0, 'oswald': e})

    assert result['values']['cl'] == pytest.approx(cl, rel=2e-2)
    assert result['values']['ldRatio'] == pytest.approx(expected_ld, rel=5e-2)


# --------------------------------------------------------------------------- #
# honesty about range
# --------------------------------------------------------------------------- #

def test_prediction_inside_range_is_trustworthy():
    result = service.predict('pipe-pressure-drop', {'velocity': 3.0})
    assert result['trustworthy'] is True
    assert result['warnings'] == []


def test_prediction_outside_range_is_flagged():
    result = service.predict('pipe-pressure-drop', {'velocity': 500.0})
    assert result['trustworthy'] is False
    assert any('outside the trained range' in w for w in result['warnings'])


def test_partial_inputs_fall_back_to_defaults():
    result = service.predict('airfoil-lift', {})
    assert result['trustworthy'] is True
    assert set(result['inputs']) == {'aoa', 'aspectRatio', 'cd0', 'oswald'}


def test_unknown_input_is_rejected_with_the_available_names():
    with pytest.raises(Exception) as exc:
        service.predict('airfoil-lift', {'notARealParameter': 1})
    assert 'notARealParameter' in str(exc.value)


def test_non_numeric_input_is_rejected():
    with pytest.raises(Exception):
        service.predict('airfoil-lift', {'aoa': 'steep'})


def test_unknown_model_lists_alternatives():
    with pytest.raises(KeyError) as exc:
        models.get('no-such-model')
    assert 'pipe-pressure-drop' in str(exc.value)


# --------------------------------------------------------------------------- #
# simulated results
# --------------------------------------------------------------------------- #

@pytest.fixture
def solvedCase(tmp_path):
    """A minimal case directory with one solved time and a pressure field."""
    (tmp_path / '0').mkdir()
    (tmp_path / '1').mkdir()
    (tmp_path / '1' / 'p').write_text("""FoamFile
{
    class       volScalarField;
    object      p;
}
internalField   nonuniform List<scalar>
5
(
1000
1100
1200
1300
1400
)
;
""")
    return tmp_path


def test_simulated_times_are_found(solvedCase):
    assert service.simulatedTimes(solvedCase) == [0.0, 1.0]


def test_field_statistics_are_parsed(solvedCase):
    stats = service.fieldStatistics(solvedCase, 'pressure')
    assert stats['average'] == pytest.approx(1200.0)
    assert stats['min'] == 1000.0
    assert stats['max'] == 1400.0


def test_compare_reports_a_deviation(solvedCase):
    result = service.compareWithResults(
        'pipe-pressure-drop', 'pressureDrop', solvedCase,
        {'diameter': 0.05, 'length': 5.0, 'velocity': 3.0}, variable='pressure')

    assert result['comparable'] is True
    assert result['simulated'] == pytest.approx(1200.0)
    assert result['relativeDeviation'] is not None


def test_compare_without_results_explains_itself(tmp_path):
    """No results must be an explanation, not a silent empty comparison."""
    result = service.compareWithResults(
        'pipe-pressure-drop', 'pressureDrop', tmp_path, {}, variable='pressure')

    assert result['comparable'] is False
    assert 'No solved time directories' in result['reason']


def test_compare_with_only_the_initial_condition_says_which_field_is_missing(tmp_path):
    """A case with 0/ but no solved time is a distinct, worth-distinguishing case.

    ``0/`` is the initial condition, not a result, so the comparison cannot run
    and must say why rather than pretend there was nothing to compare.
    """
    (tmp_path / '0').mkdir()
    result = service.compareWithResults(
        'pipe-pressure-drop', 'pressureDrop', tmp_path, {}, variable='pressure')

    assert result['comparable'] is False
    assert 'pressure' in result['reason']


def test_compare_rejects_a_metric_the_model_does_not_produce(solvedCase):
    with pytest.raises(Exception) as exc:
        service.compareWithResults(
            'pipe-pressure-drop', 'notAMetric', solvedCase, {})
    assert 'it produces' in str(exc.value)


# --------------------------------------------------------------------------- #
# portability
# --------------------------------------------------------------------------- #

def test_colab_notebook_is_valid(tmp_path):
    path = service.exportColabNotebook(tmp_path / 'nested' / 'playground.ipynb')
    assert path.is_file()

    notebook = json.loads(path.read_text())
    assert notebook['nbformat'] == 4
    assert notebook['cells'], 'notebook has no cells'

    code = '\n'.join(''.join(c['source']) for c in notebook['cells']
                     if c['cell_type'] == 'code')
    assert 'import numpy' in code
    assert 'ipywidgets' in code, 'Colab support means sliders, not just text'

    # The notebook must open with "which model fits your case", not with ten
    # models and a blank form.
    assert 'CASE = {' in code
    firstCode = next(c for c in notebook['cells'] if c['cell_type'] == 'code')
    assert 'CASE' in ''.join(firstCode['source'])


def test_colab_export_creates_missing_directories(tmp_path):
    target = tmp_path / 'a' / 'b' / 'c' / 'nb.ipynb'
    assert service.exportColabNotebook(target).is_file()


def test_environment_info_is_reported():
    info = service.environmentInfo()
    assert info['python']
    assert info['models'] >= 10


def test_models_need_nothing_but_numpy():
    """Portability claim: the model module imports no sklearn/torch/tf."""
    source = (BARAM / 'flowpilot' / 'ml' / 'models.py').read_text(encoding='utf-8')
    for forbidden in ('import torch', 'import tensorflow', 'import sklearn'):
        assert forbidden not in source, f'models.py must stay dependency-light ({forbidden})'


# --------------------------------------------------------------------------- #
# desktop page contract
#
# The page needs a Qt app and a GPU driver to render, which no test environment
# has. Rather than skip it entirely — leaving the most user-facing part of this
# feature unverified — check the contract it relies on: every service function
# it names must exist, and every model must supply the fields it renders.
# --------------------------------------------------------------------------- #

PAGE = BARAM / 'mahiflow' / 'view' / 'results' / 'ml' / 'ml_prediction_page.py'


def test_page_calls_only_real_service_functions():
    import ast
    tree = ast.parse(PAGE.read_text())
    called = {node.attr for node in ast.walk(tree)
              if isinstance(node, ast.Attribute)
              and isinstance(node.value, ast.Name)
              and node.value.id == 'service'}
    assert called, 'the page does not call the service at all'
    for name in sorted(called):
        assert callable(getattr(service, name, None)), \
            f'page calls service.{name}, which does not exist'


def test_every_model_supplies_what_the_page_renders():
    # The page builds a slider and a spin box per parameter and a row per metric.
    for spec in service.listModels():
        assert spec['parameters'], spec['name']
        assert spec['metrics'], spec['name']
        for parameter in spec['parameters']:
            assert parameter['minimum'] < parameter['maximum'], \
                f"{spec['name']}.{parameter['name']} has an empty range"
            assert 'default' in parameter
            assert 'unit' in parameter
        assert 'accuracy' in spec
        assert 'relativeError' in spec


def test_first_metric_is_always_predicted():
    # The page calls compareWithResults() with model.metrics[0].name, so that
    # first metric has to come back in the prediction.
    for spec in service.listModels():
        metric = spec['metrics'][0]['name']
        assert metric in service.predict(spec['name'], {})['values'], spec['name']


def test_every_notebook_cell_runs(tmp_path):
    """Run the generated notebook the way Colab would.

    A notebook that is valid JSON but raises on the third cell is not a working
    artifact. The widget cell is allowed to degrade (ipywidgets may be
    missing); every other cell has to execute.
    """
    import contextlib
    import io

    path = service.exportColabNotebook(tmp_path / 'playground.ipynb')
    notebook = json.loads(path.read_text())

    namespace = {}
    executed = 0
    for index, cell in enumerate(notebook['cells']):
        if cell['cell_type'] != 'code':
            continue
        assert cell['source'], f'cell {index} is empty'
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(''.join(cell['source']), f'<cell {index}>', 'exec'), namespace)
        executed += 1

    assert executed >= 5, f'only {executed} code cells ran'
    assert 'MODELS' in namespace
    assert 'PARAMS' in namespace
