#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ML prediction page (Results → ML Predictions).

Lets a user pick one of the pre-trained models, adjust its parameters with
ordinary controls (a slider paired with a spin box, so coarse and precise entry
both work), and see the prediction, its accuracy and — where the case has solved
results — how far it is from the simulation.

The top of the page recommends models for the open case: each row says how well
the model fits (0-100), why, and offers to apply it with the case's own values
already filled in. The page opens on the best fit, so the first thing a user
sees is a model that applies to their problem rather than an alphabetical list.

The page builds itself from each model's declared parameters. Nothing here
hardcodes a parameter list: adding a model in ``flowpilot/ml/models.py`` makes
it appear in this UI with correct labels, units, ranges and defaults. That is
what keeps the form and the physics from drifting apart.

The widgets are constructed in code rather than from a .ui file on purpose:
the number and names of the controls are not known until runtime.
"""

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout,
                               QFrame, QGroupBox, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QSlider,
                               QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from flowpilot.ml import models, service
from mahiflow.coredb.project import Project
from mahiflow.view.widgets.content_page import ContentPage

logger = logging.getLogger(__name__)

# Sliders are integers; this is the resolution used across the parameter range.
SLIDER_STEPS = 1000


class ParameterRow(QWidget):
    """One model input: label, slider, spin box, unit — kept in sync.

    Both controls are shown because they serve different jobs: the slider makes
    it obvious how sensitive the answer is to a parameter, the spin box lets a
    user type an exact value. Binding them to one value means neither can drift.
    """

    def __init__(self, parameter, parent=None):
        super().__init__(parent)

        self._parameter = parameter
        self._value = parameter.default

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, SLIDER_STEPS)
        self._slider.setSizePolicy(QSizePolicy.Policy.Expanding,
                                   QSizePolicy.Policy.Fixed)

        self._spin = QDoubleSpinBox()
        self._spin.setDecimals(_decimals(parameter))
        self._spin.setRange(parameter.minimum, parameter.maximum)
        # A step of 1 in the last decimal place: doubling is the natural gesture
        # for a quantity that spans decades.
        self._spin.setSingleStep(_step(parameter))
        self._spin.setKeyboardTracking(False)
        self._spin.setMinimumWidth(110)

        self._unit = QLabel(parameter.unit)
        self._unit.setMinimumWidth(48)

        layout.addWidget(self._slider, 1)
        layout.addWidget(self._spin)
        layout.addWidget(self._unit)

        self._slider.valueChanged.connect(self._sliderMoved)
        self._spin.valueChanged.connect(self._spinChanged)

        if parameter.description:
            self.setToolTip(parameter.description)

        self.setValue(parameter.default)

    # -- value -------------------------------------------------------------
    def value(self) -> float:
        return self._value

    def setValue(self, value: float):
        value = self._parameter.clamp(value)
        self._value = value

        self._spin.blockSignals(True)
        self._spin.setValue(value)
        self._spin.blockSignals(False)

        self._slider.blockSignals(True)
        self._slider.setValue(self._toSlider(value))
        self._slider.blockSignals(False)

    def _toSlider(self, value: float) -> int:
        span = self._parameter.maximum - self._parameter.minimum
        if span <= 0:
            return 0
        return int(round((value - self._parameter.minimum) / span * SLIDER_STEPS))

    def _fromSlider(self, position: int) -> float:
        span = self._parameter.maximum - self._parameter.minimum
        return self._parameter.minimum + (position / SLIDER_STEPS) * span

    # -- signals -----------------------------------------------------------
    def _sliderMoved(self, position: int):
        self.setValue(self._fromSlider(position))
        self._notify()

    def _spinChanged(self, value: float):
        self.setValue(value)
        self._notify()

    def _notify(self):
        page = self.parent()
        while page is not None and not isinstance(page, MLPredictionPage):
            page = page.parent()
        if page is not None:
            page.parameterChanged()


def _decimals(parameter) -> int:
    span = parameter.maximum - parameter.minimum
    if span < 1:
        return 4
    if span < 100:
        return 3
    return 2


def _step(parameter) -> float:
    span = parameter.maximum - parameter.minimum
    return max(span / 100.0, 10 ** (-_decimals(parameter)))


class MLPredictionPage(ContentPage):
    def __init__(self, parent):
        super().__init__(parent)

        self._rows = {}
        self._model = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # -- heading -------------------------------------------------------
        title = QLabel(self.tr('ML Predictions'))
        title.setStyleSheet('font-size: 12pt; font-weight: bold;')
        layout.addWidget(title)

        self._subtitle = QLabel(
            self.tr('Predict results from case parameters without running a solver. '
                    'Every model reports its own accuracy; values outside its '
                    'trained range are flagged.'))
        self._subtitle.setWordWrap(True)
        self._subtitle.setStyleSheet('color: palette(placeholder-text);')
        layout.addWidget(self._subtitle)

        # -- recommendation -----------------------------------------------
        self._recommendationBox = QGroupBox(
            self.tr('Recommended for this case'))
        recommendationLayout = QVBoxLayout(self._recommendationBox)

        self._caseSummary = QLabel()
        self._caseSummary.setWordWrap(True)
        recommendationLayout.addWidget(self._caseSummary)

        self._recommendTable = QTableWidget(0, 3)
        self._recommendTable.setHorizontalHeaderLabels(
            [self.tr('Model'), self.tr('Fit'), self.tr('Why')])
        self._recommendTable.verticalHeader().setVisible(False)
        self._recommendTable.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        self._recommendTable.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers)
        self._recommendTable.setMaximumHeight(170)
        self._recommendTable.horizontalHeader().setStretchLastSection(True)
        self._recommendTable.setColumnWidth(0, 190)
        self._recommendTable.setColumnWidth(1, 54)
        recommendationLayout.addWidget(self._recommendTable)

        buttons = QHBoxLayout()
        self._useRecommendationButton = QPushButton(
            self.tr('Use this model with the case values'))
        self._useRecommendationButton.setToolTip(
            self.tr('Select the recommended model and fill in every parameter '
                    'the case can supply.'))
        buttons.addWidget(self._useRecommendationButton)

        self._showExternal = QCheckBox(self.tr('Include models that need install'))
        self._showExternal.setChecked(True)
        self._showExternal.setToolTip(
            self.tr('NVIDIA PhysicsNeMo, DeepMind MeshGraphNets, FNO and DeepXDE '
                    'are listed with the command that installs them. They are '
                    'not bundled.'))
        buttons.addWidget(self._showExternal)
        buttons.addStretch(1)
        recommendationLayout.addLayout(buttons)

        self._recommendationNotes = QLabel()
        self._recommendationNotes.setWordWrap(True)
        self._recommendationNotes.setStyleSheet('color: palette(placeholder-text);')
        recommendationLayout.addWidget(self._recommendationNotes)

        layout.addWidget(self._recommendationBox)

        self._recommendations = []

        # -- model chooser -------------------------------------------------
        chooser = QHBoxLayout()
        chooser.addWidget(QLabel(self.tr('Model')))

        self._modelCombo = QComboBox()
        self._modelCombo.setMinimumWidth(320)
        chooser.addWidget(self._modelCombo, 1)

        self._resetButton = QPushButton(self.tr('Reset to defaults'))
        chooser.addWidget(self._resetButton)

        self._caseButton = QPushButton(self.tr('Use case values'))
        self._caseButton.setToolTip(
            self.tr('Fill parameters from the open case where a matching '
                    'setting exists.'))
        chooser.addWidget(self._caseButton)

        layout.addLayout(chooser)

        self._description = QLabel()
        self._description.setWordWrap(True)
        layout.addWidget(self._description)

        # -- parameters and results, side by side --------------------------
        body = QHBoxLayout()
        body.setSpacing(12)

        parameterBox = QGroupBox(self.tr('Parameters'))
        parameterBoxLayout = QVBoxLayout(parameterBox)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        self._formHost = QWidget()
        self._form = QFormLayout(self._formHost)
        self._form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self._form.setContentsMargins(4, 4, 4, 4)
        self._form.setSpacing(8)

        scroll.setWidget(self._formHost)
        parameterBoxLayout.addWidget(scroll)

        body.addWidget(parameterBox, 3)

        resultsBox = QGroupBox(self.tr('Prediction'))
        resultsLayout = QVBoxLayout(resultsBox)

        self._results = QFormLayout()
        self._results.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        resultsLayout.addLayout(self._results)

        self._accuracyLabel = QLabel()
        self._accuracyLabel.setWordWrap(True)
        self._accuracyLabel.setStyleSheet('color: palette(placeholder-text);')
        resultsLayout.addWidget(self._accuracyLabel)

        resultsLayout.addStretch(1)

        self._compareButton = QPushButton(self.tr('Compare with results'))
        self._compareButton.setToolTip(
            self.tr('Compare this prediction with the field statistics of the '
                    'solved results in the open case.'))
        resultsLayout.addWidget(self._compareButton)

        self._comparisonLabel = QLabel()
        self._comparisonLabel.setWordWrap(True)
        resultsLayout.addWidget(self._comparisonLabel)

        body.addWidget(resultsBox, 2)

        layout.addLayout(body, 1)

        # -- footer --------------------------------------------------------
        self._statusLabel = QLabel()
        self._statusLabel.setWordWrap(True)
        layout.addWidget(self._statusLabel)

        self._connectSignalsSlots()
        self._loadModels()
        self._refreshRecommendations()

    # -- construction ------------------------------------------------------
    def _connectSignalsSlots(self):
        self._modelCombo.currentIndexChanged.connect(self._modelChanged)
        self._resetButton.clicked.connect(self._reset)
        self._caseButton.clicked.connect(self._useCaseValues)
        self._compareButton.clicked.connect(self._compare)
        self._useRecommendationButton.clicked.connect(self._useRecommendation)
        self._showExternal.toggled.connect(self._refreshRecommendations)

    def _refreshRecommendations(self):
        """Rank the models against the open case and show the result."""
        session = _caseSession(Project.instance())
        includeExternal = self._showExternal.isChecked()

        try:
            result = service.recommendModels(session, includeExternal=includeExternal)
        except Exception as e:
            logger.exception('recommendation failed')
            self._caseSummary.setText(self.tr(f'Could not read the case: {e}'))
            return

        self._recommendations = result['recommendations']

        profile = result['profile']
        self._caseSummary.setText(self._describeProfile(profile))

        table = self._recommendTable
        table.setRowCount(0)
        for recommendation in self._recommendations:
            row = table.rowCount()
            table.insertRow(row)

            name = QTableWidgetItem(recommendation['displayName'])
            if not recommendation['available']:
                name.setToolTip(self.tr(
                    'Not bundled. Install with: {cmd}')
                    .format(cmd=recommendation.get('requires') or ''))
            table.setItem(row, 0, name)

            score = QTableWidgetItem(str(recommendation['score']))
            score.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setItem(row, 1, score)

            table.setItem(row, 2, QTableWidgetItem(self._whyText(recommendation)))

        if self._recommendations:
            table.selectRow(0)
            self._applyRecommendedModel(self._recommendations[0], useCaseValues=True)

        self._recommendationNotes.setText(' '.join(result['notes']))

    @staticmethod
    def _whyText(recommendation):
        """The one reason worth showing in the table's "Why" column.

        Not simply the first reason: for a model that applies, the first reason
        is usually a partial class match ("covers cfd, and also fea"), which
        says less than the point where the fit actually lost marks. Show the
        biggest loss for an imperfect fit, and the biggest gain for a perfect
        one. Reasons carrying 0 points are remarks (the steady-state warning),
        so they are shown when present because they change how to read the fit.
        """
        reasons = recommendation.get('reasons') or []
        if not reasons:
            return ''

        remarks = [t for t, points in reasons
                   if points == 0 and t.startswith(('steady-state', 'does not apply'))]
        if remarks:
            return remarks[0]

        if recommendation.get('score', 0) >= 100:
            best = max(reasons, key=lambda r: r[1])
        else:
            best = min(reasons, key=lambda r: r[1])

        return best[0]

    def _describeProfile(self, profile):
        """One sentence about the case, in the terms the ranking uses."""
        parts = [profile.get('solverKind', 'unknown')]
        parts.append('transient' if profile.get('transient') else 'steady')
        if profile.get('turbulenceModel'):
            parts.append(profile['turbulenceModel'])
        if profile.get('multiphase'):
            parts.append('multiphase')
        if profile.get('energy'):
            parts.append('with energy')
        classes = profile.get('classes') or []
        if classes:
            parts.append('/'.join(classes))

        text = self.tr('This case is: ') + ', '.join(parts) + '.'
        if not profile.get('boundaryTypes'):
            text += ' ' + self.tr(
                'No boundaries were found, so the internal/external distinction '
                'could not be made.')
        return text

    def _useRecommendation(self):
        row = self._recommendTable.currentRow()
        if 0 <= row < len(self._recommendations):
            self._applyRecommendedModel(self._recommendations[row], useCaseValues=True)

    def _applyRecommendedModel(self, recommendation, useCaseValues=False):
        """Select a recommended model in the chooser below."""
        if not recommendation['available']:
            # It is a suggestion to install something, not something to run.
            self._statusLabel.setText(self.tr(
                '{name} is not bundled. To use it: {cmd}')
                .format(name=recommendation['displayName'],
                        cmd=recommendation.get('requires') or ''))
            return

        index = self._modelCombo.findData(recommendation['name'])
        if index < 0:
            return

        self._modelCombo.setCurrentIndex(index)
        if useCaseValues:
            self._useCaseValues()

    def _loadModels(self):
        self._modelCombo.blockSignals(True)
        for spec in service.listModels():
            self._modelCombo.addItem(spec['name'], spec['name'])
        self._modelCombo.blockSignals(False)

        if self._modelCombo.count():
            self._modelChanged(0)

    def _clearForm(self):
        while self._form.rowCount():
            self._form.removeRow(0)
        self._rows = {}

    def _buildForm(self, spec):
        self._clearForm()

        for parameter in spec['parameters']:
            row = ParameterRow(_ParameterView(parameter))
            self._rows[parameter['name']] = row
            self._form.addRow(parameter['label'], row)

    # -- behaviour ---------------------------------------------------------
    def _modelChanged(self, index):
        name = self._modelCombo.itemData(index)
        if not name:
            return

        self._model = models.get(name)
        spec = self._model.describe()

        self._description.setText(spec['description'])
        self._buildForm(spec)
        self._comparisonLabel.clear()
        self._update()

    def _reset(self):
        if self._model is None:
            return
        for parameter in self._model.parameters:
            self._rows[parameter.name].setValue(parameter.default)
        self._update()

    def _useCaseValues(self):
        if self._model is None:
            return

        project = Project.instance()
        session = _caseSession(project)

        try:
            suggested = service.suggestInputs(self._model.name, session)
        except Exception as e:  # never let a missing case break the page
            logger.debug('could not read case values: %s', e)
            self._statusLabel.setText(
                self.tr('No open case to read values from; keeping current values.'))
            return

        for name, value in suggested.items():
            if name in self._rows:
                self._rows[name].setValue(value)

        self._update()
        self._statusLabel.setText(
            self.tr('Filled the parameters that the open case defines.'))

    def parameterChanged(self):
        self._update()

    def _inputs(self):
        return {name: row.value() for name, row in self._rows.items()}

    def _update(self):
        if self._model is None:
            return

        try:
            result = service.predict(self._model.name, self._inputs())
        except Exception as e:
            logger.exception('prediction failed')
            self._statusLabel.setText(self.tr(f'Prediction failed: {e}'))
            return

        # -- results -------------------------------------------------------
        while self._results.rowCount():
            self._results.removeRow(0)

        for metric in self._model.metrics:
            value = result['values'].get(metric.name)
            if value is None:
                continue

            label = QLabel(f'{_format(value)} {metric.unit}'.rstrip())
            label.setStyleSheet('font-weight: bold;')
            label.setToolTip(metric.description)
            self._results.addRow(metric.label, label)

        # -- accuracy ------------------------------------------------------
        errors = result.get('relativeError', {})
        worst = max(errors.values()) if errors else 0.0
        self._accuracyLabel.setText(
            self.tr('Model accuracy: worst median error {worst:.1%} '
                    '(ridge regression on {samples} samples).')
            .format(worst=worst, samples=self._model.samples))

        # -- extrapolation -------------------------------------------------
        if result['trustworthy']:
            self._statusLabel.setText(
                self.tr('All parameters are inside the model\'s trained range.'))
        else:
            self._statusLabel.setText(
                self.tr('Outside the trained range: ')
                + '; '.join(result['warnings']))

    def _compare(self):
        if self._model is None:
            return

        project = Project.instance()
        if not project.opened:
            self._comparisonLabel.setText(
                self.tr('Open a case with solved results to compare.'))
            return

        metric = self._model.metrics[0].name
        variable = 'pressure' if metric in ('pressureDrop', 'resistance') else 'velocity'

        try:
            result = service.compareWithResults(
                self._model.name, metric, project.path,
                self._inputs(), variable=variable)
        except Exception as e:
            logger.exception('comparison failed')
            self._comparisonLabel.setText(self.tr(f'Comparison failed: {e}'))
            return

        if not result.get('comparable'):
            self._comparisonLabel.setText(result.get('reason', ''))
            return

        deviation = result['relativeDeviation']
        if deviation is None:
            text = self.tr('Simulated {simulated:.4g}; predicted {predicted:.4g} (no '
                           'relative figure: simulated value is zero).')
        else:
            text = self.tr('Simulated {simulated:.4g}, predicted {predicted:.4g} — '
                           'deviation {dev:+.1%}.')

        self._comparisonLabel.setText(text.format(
            simulated=result['simulated'], predicted=result['predicted'],
            dev=deviation if deviation is not None else 0.0))

    # -- page protocol -----------------------------------------------------
    async def save(self):
        # Predictions are not part of the case; nothing to persist.
        return True


class _ParameterView:
    """Adapts the model's Parameter dataclass to plain attribute access.

    The page is handed dicts by the service (it is serialisable over HTTP), but
    ParameterRow wants an object. This keeps one small seam instead of
    duplicating the field names.
    """

    def __init__(self, data: dict):
        self.name = data['name']
        self.label = data['label']
        self.unit = data['unit']
        self.minimum = data['minimum']
        self.maximum = data['maximum']
        self.default = data['default']
        self.description = data.get('description', '')

    def clamp(self, value):
        return float(min(max(value, self.minimum), self.maximum))


def _format(value: float) -> str:
    if value == 0:
        return '0'
    if abs(value) >= 1e5 or abs(value) < 1e-3:
        return f'{value:.3e}'
    return f'{value:.4g}'


def _caseSession(project):
    """The open case as a read-only CaseSession, or None.

    Reuses the API's session wrapper so the page and the servers read settings
    through the same code.
    """
    try:
        if not project.opened:
            return None

        from flowpilot.session import CaseSession

        session = CaseSession(str(project.path), read_only=True)
        session._db = None
        # The case is already loaded by the application; give the wrapper that
        # database rather than loading a second copy.
        from mahiflow.coredb import coredb
        session._db = coredb.CoreDB()
        session._path = project.path
        return session
    except Exception as e:
        logger.debug('no case session: %s', e)
        return None
