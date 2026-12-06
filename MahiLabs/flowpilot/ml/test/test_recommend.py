#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Tests for model recommendation.

The point of recommending a model is to stop a user picking one that does not
apply, so these tests are mostly about the cases where the answer must be "no":
a duct correlation on an aerofoil, a steady correlation on a 5,000-step
transient, a heat-transfer model on a case with no energy equation.
"""

import sys
from pathlib import Path

import pytest

BARAM = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(BARAM))

from flowpilot.ml import recommend  # noqa: E402


def _profile(**kwargs):
    profile = recommend.CaseProfile()
    for key, value in kwargs.items():
        setattr(profile, key, value)
    return profile


def _scores(profile, **kwargs):
    return {r['name']: r for r in recommend.recommend(profile, **kwargs)['recommendations']}


# --------------------------------------------------------------------------- #
# the inventory itself
# --------------------------------------------------------------------------- #

def test_inventory_passes_its_own_validation():
    problems = recommend.validateInventory()
    assert not problems, problems


def test_inventory_is_well_formed():
    for entry in recommend.INVENTORY + recommend.EXTERNAL + recommend.DATASETS:
        assert entry['name']
        assert entry['classes'], entry['name']
        assert entry['kind'] in ('bundled', 'external', 'dataset')
        for key in ('classes', 'solverTypes', 'regimes', 'turbulence', 'phases'):
            assert isinstance(entry.get(key), (list, tuple)), (entry['name'], key)


def test_external_models_say_what_they_need():
    # Listing a model the application cannot run is only fair if the entry says
    # how to run it.
    for entry in recommend.EXTERNAL:
        assert entry.get('requires'), entry['name']
        assert entry.get('url'), entry['name']
        assert entry.get('why'), entry['name']


def test_bundled_models_all_exist():
    from flowpilot.ml import models

    for entry in recommend.INVENTORY:
        assert models.get(entry['name']), entry['name']


def test_every_bundled_model_is_listed():
    from flowpilot.ml import models

    listed = {entry['name'] for entry in recommend.INVENTORY}
    for model in models.all_models():
        assert model.name in listed, f'{model.name} is not in the inventory'


def test_steady_correlations_are_not_marked_transient():
    # These models answer "what is the steady state?". Marking them transient
    # would rank them confidently on cases they cannot follow.
    for entry in recommend.INVENTORY:
        assert 'transient' not in entry['regimes'], entry['name']


# --------------------------------------------------------------------------- #
# applicability — the answer has to be "no" sometimes
# --------------------------------------------------------------------------- #

def test_heat_transfer_model_needs_an_energy_equation():
    without = _scores(_profile(timeSteps=1, energy=False))
    assert 'pipe-nusselt' not in without

    withEnergy = _scores(_profile(timeSteps=1, energy=True))
    assert 'pipe-nusselt' in withEnergy


def test_duct_correlation_does_not_apply_to_external_flow():
    external = _scores(_profile(timeSteps=1,
                                boundaryTypes=['farFieldRiemann', 'wall']))
    assert 'duct-friction' not in external
    assert 'airfoil-lift' in external


def test_aerofoil_model_does_not_apply_to_internal_flow():
    internal = _scores(_profile(timeSteps=1,
                                boundaryTypes=['velocityInlet', 'pressureOutlet', 'wall']))
    assert 'airfoil-lift' not in internal
    assert 'pipe-pressure-drop' in internal


def test_multiphase_beats_single_phase_models_for_a_vof_case():
    scores = _scores(_profile(timeSteps=1, multiphase=True))
    # pump-power declares multiphase support; the single-phase-only ones do not.
    assert scores['pump-power']['score'] >= 70


# --------------------------------------------------------------------------- #
# transient cases point at learned simulators, not correlations
# --------------------------------------------------------------------------- #

def test_transient_case_is_not_won_by_a_steady_correlation():
    result = recommend.recommend(_profile(timeSteps=5000, transient=True,
                                          turbulenceModel='LES',
                                          boundaryTypes=['farFieldRiemann', 'wall']))
    bundled = [r for r in result['recommendations'] if r['kind'] == 'bundled']
    assert bundled, 'bundled models should still be offered'
    assert all(r['score'] <= 60 for r in bundled), \
        [r['name'] for r in bundled if r['score'] > 60]

    assert any(r['kind'] == 'external' for r in result['recommendations'][:3])


def test_transient_note_explains_the_limitation():
    result = recommend.recommend(_profile(timeSteps=1000, transient=True))
    assert any('transient' in note.lower() for note in result['notes'])


def test_steady_case_prefers_bundled_models():
    result = recommend.recommend(_profile(timeSteps=1,
                                          boundaryTypes=['farFieldRiemann', 'wall']))
    top = result['recommendations'][0]
    assert top['kind'] == 'bundled'
    assert top['score'] >= 85


# --------------------------------------------------------------------------- #
# the explanation has to be usable
# --------------------------------------------------------------------------- #

def test_every_recommendation_explains_its_score():
    result = recommend.recommend(_profile(timeSteps=1, energy=True))
    for rec in result['recommendations']:
        assert rec['reasons'], rec['name']
        for text, points in rec['reasons']:
            assert isinstance(text, str) and text
            assert isinstance(points, int)


def test_score_never_exceeds_one_hundred():
    for profile in (_profile(), _profile(timeSteps=1, energy=True, multiphase=True),
                    _profile(timeSteps=10, transient=True, hasSolidRegion=True,
                             energy=True)):
        for rec in recommend.recommend(profile)['recommendations']:
            assert 0 <= rec['score'] <= 100, (rec['name'], rec['score'])


def test_an_unreadable_case_degrades_instead_of_raising():
    profile = _profile()
    profile.missing.append('settings')
    result = recommend.recommend(profile)
    assert result['recommendations']
    assert any('Could not read' in note for note in result['notes'])


def test_an_empty_case_still_answers():
    result = recommend.recommend(recommend.CaseProfile())
    assert result['recommendations']
    assert result['counts']['bundled'] == len(recommend.INVENTORY)


def test_inventory_lists_everything_without_a_case():
    inventory = recommend.describeInventory()
    assert len(inventory['bundled']) == len(recommend.INVENTORY)
    assert len(inventory['external']) == len(recommend.EXTERNAL)
    assert len(inventory['datasets']) == len(recommend.DATASETS)


def test_external_models_are_marked_unavailable():
    result = recommend.recommend(_profile(timeSteps=1))
    for rec in result['recommendations']:
        assert rec['available'] == (rec['kind'] == 'bundled')


# --------------------------------------------------------------------------- #
# reading a real case
#
# The profile reader is the part most likely to rot: it depends on where the
# configuration keeps its solver type, turbulence model and time-step count.
# These tests open a real case on disk and check the facts it extracts.
# --------------------------------------------------------------------------- #

@pytest.fixture
def caseSession(tmp_path):
    """A saved case, opened the way the API and the desktop app open one."""
    import os
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

    pytest.importorskip('resource_rc')      # generated by pyside6-rcc
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])
    assert app is not None

    from mahiflow.coredb import coredb
    from mahiflow.coredb.app_settings import AppSettings
    from flowpilot.session import CaseSession

    AppSettings.setup('mahiflow-test')

    coredb.destroy()
    db = coredb.createDB()
    db.saveAs(str(tmp_path / 'configuration.h5'))
    coredb.destroy()

    session = CaseSession(tmp_path).open()
    yield session
    session.close()


def test_profile_of_a_real_case(caseSession):
    profile = recommend.profileFromSession(caseSession)

    # The default case is a transient, 1,000-step, k-epsilon run.
    assert profile.solverType == 'pressureBased'
    assert profile.isTransient
    assert profile.timeSteps == 1000
    assert profile.turbulenceModel == 'k-epsilon'
    assert profile.missing == []


def test_real_case_ranks_learned_simulators_first(caseSession):
    result = recommend.recommend(recommend.profileFromSession(caseSession))
    # A 1,000-step transient is not what a steady correlation answers.
    assert result['recommendations'][0]['kind'] == 'external'
    assert any('transient' in note.lower() for note in result['notes'])


def test_service_recommends_from_a_session(caseSession):
    from flowpilot.ml import service

    result = service.recommendModels(caseSession)
    assert result['profile']['timeSteps'] == 1000
    assert result['recommendations']

    inventory = service.modelInventory()
    assert len(inventory['bundled']) == 10


def test_service_accepts_an_explicit_profile():
    from flowpilot.ml import service

    result = service.recommendModels(None, profile={
        'solverType': 'pressureBased', 'transient': False, 'timeSteps': 1,
        'energy': True, 'boundaryTypes': ['velocityInlet', 'pressureOutlet', 'wall'],
    })
    assert result['profile']['energy'] is True
    assert result['recommendations'][0]['kind'] == 'bundled'


def test_suggested_inputs_say_where_they_came_from(caseSession):
    from flowpilot.ml import service

    detailed = service.suggestInputsDetailed('pipe-pressure-drop', caseSession)
    assert set(detailed['inputs']) == {'diameter', 'length', 'velocity',
                                       'density', 'viscosity'}
    # A default template does describe its material, so density and viscosity
    # come from the case even though they are the material's defaults.
    assert 'density' in detailed['fromCase']
    for name in detailed['fromCase']:
        assert detailed['sources'][name]


def test_suggested_inputs_without_a_case_are_all_defaults():
    from flowpilot.ml import service

    detailed = service.suggestInputsDetailed('pipe-pressure-drop', None)
    assert detailed['fromCase'] == []
    assert detailed['unfilled']


def test_generated_notebook_ranks_like_the_application(tmp_path):
    """The Colab notebook has to reach the same verdict as the app.

    The notebook cannot import MahiFlow, so it reimplements the scoring in a
    cell. If the two disagree, a user gets one answer on the desktop and another
    on Colab — worse than either being wrong on its own.
    """
    import json

    from flowpilot.ml import service

    notebook = json.loads(
        service.exportColabNotebook(tmp_path / 'nb.ipynb').read_text())
    assert notebook['nbformat'] == 4

    source = ''.join(notebook['cells'][2]['source'])
    namespace = {}
    exec(compile(source, '<notebook>', 'exec'), namespace)

    ranked = namespace['ranked']
    scores = {entry['name']: entry['score'] for entry in ranked}

    # The notebook defaults to a steady internal case with no energy equation.
    app = recommend.recommend(_profile(
        timeSteps=1, turbulenceModel='k-epsilon', energy=False,
        boundaryTypes=['velocityInlet', 'pressureOutlet', 'wall']))
    appScores = {r['name']: r['score'] for r in app['recommendations']}

    for name, appScore in appScores.items():
        assert name in scores, f'{name} missing from the notebook ranking'
        # Weights differ slightly (the notebook summarises turbulence and phase)
        # so allow a margin, but the verdict must agree.
        assert abs(scores[name] - appScore) <= 20, \
            f'{name}: notebook {scores[name]} vs app {appScore}'

    # And the heat-transfer models must be excluded in both.
    assert 'pipe-nusselt' not in scores
    assert 'pipe-nusselt' not in appScores


# --------------------------------------------------------------------------- #
# Reason text. The scores were tested from the start; the sentences beside them
# were not, which let "covers cfd, not " reach the UI with nothing after "not".
# --------------------------------------------------------------------------- #

def _rankedReasonText():
    """Every reason string produced for a real case, with a healthy spread."""
    texts = []
    for profile in _profilesForTextChecks():
        result = recommend.recommend(profile, includeExternal=True)
        for entry in result['recommendations']:
            for text, points in entry['reasons']:
                texts.append((entry['name'], text, points))
    return texts


def _profilesForTextChecks():
    steady = recommend.CaseProfile()
    transient = recommend.CaseProfile()
    transient.transient = True
    transient.timeSteps = 5000
    transient.turbulenceModel = 'les'
    multiphase = recommend.CaseProfile()
    multiphase.multiphase = True
    multiphase.phases = ['water', 'air']
    empty = recommend.CaseProfile()
    empty.solverType = 'unknown'
    return [steady, transient, multiphase, empty]


def test_no_reason_ends_with_a_dangling_phrase():
    """'covers cfd, not ' -- a list joined after "not" that was empty."""
    bad = [(name, text) for name, text, _ in _rankedReasonText()
           if text.rstrip().endswith((' not', ' and', ' also', ',', ':'))]
    assert bad == [], f'reason text ends mid-phrase: {bad}'


def test_no_reason_has_an_empty_clause():
    """"covers cfd, , heatTransfer" or similar from joining an empty list."""
    bad = [(name, text) for name, text, _ in _rankedReasonText()
           if '  ' in text or ', ,' in text or text.strip() == '']
    assert bad == [], f'reason text has an empty clause: {bad}'


def test_a_model_that_covers_the_case_and_more_says_so():
    """The case is a subset of the model's classes: the old code said
    "covers cfd, not " because nothing was missing from the case."""
    points, text = recommend._classMatch(['cfd', 'fea'], ['cfd'])

    assert points == 0.5
    assert 'fea' in text, 'the extra physics should be named'
    assert text.rstrip().endswith('fea')


def test_every_reason_is_a_readable_sentence():
    for name, text, _ in _rankedReasonText():
        assert text[0].isalpha() or text[0].isdigit(), f'{name}: {text!r}'
        assert text == text.strip(), f'{name}: leading/trailing space in {text!r}'
