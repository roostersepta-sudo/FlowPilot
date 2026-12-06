#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Pre-trained surrogate models for post-processing.

Each model predicts a field quantity from case parameters, so a user can get an
answer in milliseconds instead of waiting for a solve — and can see how the
prediction moves when a parameter changes.

Design constraints, in order of importance:

* **Runs anywhere.** Pure NumPy. No GPU, no TensorFlow, no network. That is
  what makes the same code work in Anaconda, in Google Colab and inside the
  desktop app.
* **Honest.** A model reports its own accuracy (R², error) and the range of
  inputs it was trained on. Outside that range the prediction is flagged as an
  extrapolation instead of being quietly returned as fact.
* **Adjustable.** Every model declares its inputs — name, unit, range and
  default — so the UI can build itself from the model rather than the UI and
  the model drifting apart.

Models are small ridge-regression surrogates fitted on synthetic data generated
from the standard engineering correlations. They are *not* a substitute for a
CFD solve; they are a fast first estimate and a sanity check.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np


# --------------------------------------------------------------------------- #
# metadata
# --------------------------------------------------------------------------- #

@dataclass
class Parameter:
    """One model input, described well enough to build a UI from."""
    name: str
    label: str
    unit: str
    minimum: float
    maximum: float
    default: float
    description: str = ''

    def clamp(self, value: float) -> float:
        return float(min(max(value, self.minimum), self.maximum))

    def inRange(self, value: float) -> bool:
        return self.minimum <= value <= self.maximum


@dataclass
class Metric:
    """A model output.

    ``log`` marks outputs that span orders of magnitude (a Reynolds number
    from 1e4 to 1e8). Fitting those in log space is what makes R² meaningful:
    a linear fit on raw values is dominated by the largest samples and reports
    a misleadingly poor score for everything else.
    """
    name: str
    label: str
    unit: str
    description: str = ''
    log: bool = False


@dataclass
class Prediction:
    values: Dict[str, float]
    inputs: Dict[str, float]
    extrapolated: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def trustworthy(self) -> bool:
        return not self.extrapolated


# --------------------------------------------------------------------------- #
# model base
# --------------------------------------------------------------------------- #

class SurrogateModel:
    """Base class: a ridge regression on engineered features.

    Ridge rather than a neural net on purpose: with a few hundred samples and
    a handful of inputs it is more accurate, fits in kilobytes, trains in
    milliseconds and has no version skew between environments.
    """

    name: str = ''
    description: str = ''
    parameters: Tuple[Parameter, ...] = ()
    metrics: Tuple[Metric, ...] = ()
    samples: int = 0

    # 'quadratic' adds squares and interactions to the linear basis. Relations
    # that are exact power laws in log space ('linear') are *worse* with them:
    # the extra collinear terms make the least-squares fit ill-conditioned.
    basis: str = 'quadratic'
    alpha: Optional[float] = None

    # Outputs evaluated exactly from the physics rather than fitted (a ratio of
    # two other outputs, a discrete class). They still appear in `metrics` so
    # the UI can show them, but they take no part in fitting or scoring.
    _computedMetrics: Tuple[str, ...] = ()

    def __init__(self):
        self._weights: Optional[np.ndarray] = None
        self._bias: Optional[np.ndarray] = None
        self._mean: Optional[np.ndarray] = None
        self._scale: Optional[np.ndarray] = None
        self._r2: Optional[np.ndarray] = None
        self._trained = False

    # -- to be provided by subclasses -------------------------------------
    def features(self, inputs: Dict[str, float]) -> np.ndarray:
        """Engineered feature vector for one set of inputs."""
        return np.array([inputs[p.name] for p in self.parameters], dtype=float)

    def targets(self, inputs: Dict[str, float]) -> np.ndarray:
        """Ground-truth outputs for one set of inputs (training only)."""
        raise NotImplementedError

    def sampleInputs(self, rng: np.random.Generator, n: int) -> np.ndarray:
        """Draw n training inputs across the declared ranges."""
        return np.column_stack([
            rng.uniform(p.minimum, p.maximum, n) for p in self.parameters
        ])

    # -- training ----------------------------------------------------------
    def fit(self, n: int = 400, seed: int = 0, alpha: float = None) -> 'SurrogateModel':
        """Fit on synthetic samples, choosing the ridge penalty by validation.

        A fixed penalty is wrong across models whose conditioning differs by
        orders of magnitude: too strong shrinks the fit (R² 0.78 on the heat
        sink), too weak lets collinear quadratic terms blow up. A short
        hold-out sweep picks it per model instead.
        """
        rng = np.random.default_rng(seed)
        X = self.sampleInputs(rng, n)
        Y_raw = np.vstack([
            self.targets(dict(zip([p.name for p in self.parameters], row)))
            for row in X])

        # Fit each output in the space where it is roughly linear.
        Y = self._forward(Y_raw)

        Phi = self._designRows(X)
        split = int(len(Phi) * 0.8)
        if alpha is None:
            alpha = self._selectAlpha(Phi[:split], Y[:split], Phi[split:], Y[split:])

        self._mean = Phi.mean(axis=0)
        self._scale = Phi.std(axis=0)
        self._scale[self._scale < 1e-12] = 1.0

        Z = self._standardise(Phi)
        A = Z.T @ Z + alpha * np.eye(Z.shape[1])
        self._weights = np.linalg.solve(A, Z.T @ Y)

        # Score in the fitted space. For a log-fitted output that means R² on
        # logs, i.e. how well relative error is captured — measuring a quantity
        # spanning three decades in linear space would be dominated by its
        # largest samples and say nothing useful about the rest.
        fitted = self._standardise(Phi) @ self._weights
        ss_res = ((Y - fitted) ** 2).sum(axis=0)
        ss_tot = ((Y - Y.mean(axis=0)) ** 2).sum(axis=0)
        self._r2 = 1.0 - ss_res / np.maximum(ss_tot, 1e-12)

        # A plain-language error figure: the median relative deviation.
        back = self._inverse(fitted)
        with np.errstate(divide='ignore', invalid='ignore'):
            rel = np.abs((back - Y_raw) / np.where(np.abs(Y_raw) > 1e-12, Y_raw, np.nan))
        self._relError = np.nanmedian(rel, axis=0)
        self.samples = n
        self.alpha = alpha
        self._trained = True

        return self

    def _standardise(self, Phi: np.ndarray) -> np.ndarray:
        return np.column_stack([np.ones(len(Phi)), (Phi - self._mean) / self._scale])

    def _selectAlpha(self, Phi_train, Y_train, Phi_val, Y_val) -> float:
        """Pick the ridge penalty that generalises best on a hold-out slice."""
        mean = Phi_train.mean(axis=0)
        scale = Phi_train.std(axis=0)
        scale[scale < 1e-12] = 1.0

        Z_train = np.column_stack([np.ones(len(Phi_train)),
                                   (Phi_train - mean) / scale])
        Z_val = np.column_stack([np.ones(len(Phi_val)), (Phi_val - mean) / scale])

        best_alpha, best_score = 1e-6, -np.inf
        for candidate in (1e-8, 1e-6, 1e-4, 1e-3, 1e-2, 1e-1):
            weights = np.linalg.solve(
                Z_train.T @ Z_train + candidate * np.eye(Z_train.shape[1]),
                Z_train.T @ Y_train)
            residual = ((Y_val - Z_val @ weights) ** 2).sum()
            if -residual > best_score:
                best_alpha, best_score = candidate, -residual

        return best_alpha

    _LOG_FLOOR = 1e-12

    def _fittedMetrics(self) -> List[Metric]:
        return [m for m in self.metrics if m.name not in self._computedMetrics]

    def _logMask(self) -> np.ndarray:
        return np.array([m.log for m in self._fittedMetrics()], dtype=bool)

    def _forward(self, Y: np.ndarray) -> np.ndarray:
        """Into the space the model is fitted in."""
        mask = self._logMask()
        out = np.array(Y, dtype=float, copy=True)
        out[:, mask] = np.log(np.maximum(out[:, mask], self._LOG_FLOOR))
        return out

    def _inverse(self, Y: np.ndarray) -> np.ndarray:
        """Back to physical units."""
        mask = self._logMask()
        out = np.array(Y, dtype=float, copy=True)
        out[:, mask] = np.exp(out[:, mask])
        return out

    def _designRows(self, Xraw: np.ndarray) -> np.ndarray:
        """Design matrix from raw inputs, via each model's feature transform.

        features() is where a model states that its physics is a power law
        (log inputs). Training and prediction must both go through it, or the
        model is fitted on one representation and queried with another.
        """
        names = [p.name for p in self.parameters]
        rows = [self.features(dict(zip(names, row))) for row in Xraw]
        return self._design(np.vstack(rows))

    def _design(self, X: np.ndarray) -> np.ndarray:
        """Build the basis from the features.

        Flow quantities vary non-linearly with their drivers (Re^0.8, etc.), so
        curvature terms are needed for some models; for exact power laws they
        only add collinearity. Each model declares which it needs.
        """
        if self.basis == 'linear':
            return X

        cols = [X, X ** 2]
        for i in range(X.shape[1]):
            for j in range(i + 1, X.shape[1]):
                cols.append((X[:, i] * X[:, j])[:, None])
        return np.column_stack(cols)

    # -- prediction --------------------------------------------------------
    def predict(self, inputs: Dict[str, float]) -> Prediction:
        if not self._trained:
            self.fit()

        missing = [p.name for p in self.parameters if p.name not in inputs]
        if missing:
            raise ValueError(f'missing inputs: {", ".join(missing)}')

        used = {}
        extrapolated = []
        for p in self.parameters:
            raw = float(inputs[p.name])
            used[p.name] = raw
            if not p.inRange(raw):
                extrapolated.append(f'{p.label} ({raw:g} {p.unit}) is outside the '
                                    f'trained range {p.minimum:g}-{p.maximum:g}')

        Phi = self._designRows(np.array([[used[p.name] for p in self.parameters]],
                                        dtype=float))
        y = self._inverse((self._standardise(Phi) @ self._weights))[0]

        values = {}
        for metric, v in zip(self._fittedMetrics(), y):
            # Regime classifiers must come back as a class, not a fraction.
            values[metric.name] = float(round(v)) if metric.name == 'regime' else float(v)
        return Prediction(values=values, inputs=used, extrapolated=extrapolated)

    # -- reporting ---------------------------------------------------------
    def accuracy(self) -> Dict[str, float]:
        """R² per output, in the space the model was fitted in.

        Computed outputs report 1.0: they are evaluated exactly, so there is no
        approximation to score.
        """
        if not self._trained:
            self.fit()

        result = {m.name: 1.0 for m in self.metrics if m.name in self._computedMetrics}
        result.update({m.name: float(r2)
                       for m, r2 in zip(self._fittedMetrics(), self._r2)})
        return {m.name: result[m.name] for m in self.metrics}

    def relativeError(self) -> Dict[str, float]:
        """Median relative error per output, as a fraction (0.02 = 2%)."""
        if not self._trained:
            self.fit()

        result = {m.name: 0.0 for m in self.metrics if m.name in self._computedMetrics}
        result.update({m.name: float(e)
                       for m, e in zip(self._fittedMetrics(), self._relError)})
        return {m.name: result[m.name] for m in self.metrics}

    def describe(self) -> Dict[str, object]:
        return {
            'name': self.name,
            'description': self.description,
            'parameters': [
                {'name': p.name, 'label': p.label, 'unit': p.unit,
                 'minimum': p.minimum, 'maximum': p.maximum, 'default': p.default,
                 'description': p.description}
                for p in self.parameters
            ],
            'metrics': [
                {'name': m.name, 'label': m.label, 'unit': m.unit,
                 'description': m.description}
                for m in self.metrics
            ],
            'accuracy': self.accuracy(),
            'relativeError': self.relativeError(),
            'trainingSamples': self.samples,
            'method': 'ridge regression on quadratic features (pure NumPy)',
            'penalty': getattr(self, 'alpha', None),
        }


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #

class PipePressureDropModel(SurrogateModel):
    """Pressure drop along a pipe.

    Ground truth is the Darcy-Weisbach relation with the Blasius friction
    factor, f = 0.3164 Re^-0.25 for smooth pipes:
        dP = f * (L/D) * 0.5 * rho * v^2
    """
    name = 'pipe-pressure-drop'
    description = (
        'Pressure drop for fully developed turbulent flow in a smooth circular '
        'pipe (Darcy-Weisbach with the Blasius correlation).')
    parameters = (
        Parameter('diameter', 'Pipe diameter', 'm', 0.01, 1.0, 0.05,
                  'Internal diameter of the pipe.'),
        Parameter('length', 'Pipe length', 'm', 0.1, 100.0, 5.0,
                  'Straight length over which the drop is measured.'),
        Parameter('velocity', 'Mean velocity', 'm/s', 0.1, 30.0, 2.0,
                  'Bulk average velocity of the fluid.'),
        Parameter('density', 'Density', 'kg/m3', 0.5, 1200.0, 998.0,
                  'Fluid density (water at 20 C by default).'),
        Parameter('viscosity', 'Dynamic viscosity', 'Pa s', 1e-5, 0.1, 1.0e-3,
                  'Dynamic viscosity (water at 20 C by default).'),
    )
    metrics = (
        Metric('pressureDrop', 'Pressure drop', 'Pa', 'Total static pressure loss.', log=True),
        Metric('reynolds', 'Reynolds number', '-', 'Re = rho v D / mu.', log=True),
        Metric('frictionFactor', 'Friction factor', '-', 'Darcy friction factor.', log=True),
    )

    def targets(self, inputs):
        D, L, v = inputs['diameter'], inputs['length'], inputs['velocity']
        rho, mu = inputs['density'], inputs['viscosity']

        re = rho * v * D / mu
        f = 0.3164 * re ** -0.25 if re > 1 else 64.0
        dP = f * (L / D) * 0.5 * rho * v * v
        return np.array([dP, re, f])

    def features(self, inputs):
        # Work in log space: the underlying relation is a power law, so a
        # linear model in logs is far more accurate than one in raw values.
        keys = ['diameter', 'length', 'velocity', 'density', 'viscosity']
        return np.log(np.array([inputs[k] for k in keys], dtype=float))

    def _design(self, X):
        cols = [X, X ** 2]
        for i in range(X.shape[1]):
            for j in range(i + 1, X.shape[1]):
                cols.append((X[:, i] * X[:, j])[:, None])
        return np.column_stack(cols)


class NusseltNumberModel(SurrogateModel):
    """Heat transfer in turbulent pipe flow.

    Ground truth is the Dittus-Boelter correlation, Nu = 0.023 Re^0.8 Pr^0.4.
    """
    name = 'pipe-nusselt'
    description = (
        'Turbulent heat-transfer coefficient in a circular pipe from the '
        'Dittus-Boelter correlation (Nu = 0.023 Re^0.8 Pr^0.4).')
    parameters = (
        Parameter('reynolds', 'Reynolds number', '-', 1e4, 1.2e5, 5e4,
                  'Re = rho v D / mu; must be turbulent.'),
        Parameter('prandtl', 'Prandtl number', '-', 0.7, 100.0, 7.0,
                  'Pr = cp mu / k. Water is about 7, air about 0.71.'),
        Parameter('diameter', 'Pipe diameter', 'm', 0.01, 1.0, 0.05,
                  'Used to convert Nusselt to a heat-transfer coefficient.'),
        Parameter('conductivity', 'Thermal conductivity', 'W/mK', 0.01, 400.0, 0.6,
                  'Fluid thermal conductivity.'),
    )
    metrics = (
        Metric('nusselt', 'Nusselt number', '-', 'Dimensionless heat transfer.', log=True),
        Metric('h', 'Heat transfer coefficient', 'W/m2K', 'Convective coefficient.', log=True),
        Metric('colburn', 'Colburn j-factor', '-', 'St Pr^(2/3) analogy factor.', log=True),
    )

    def targets(self, inputs):
        re, pr = inputs['reynolds'], inputs['prandtl']
        D, k = inputs['diameter'], inputs['conductivity']

        nu = 0.023 * re ** 0.8 * pr ** 0.4
        h = nu * k / D
        j = nu / (re * pr ** (1.0 / 3.0))
        return np.array([nu, h, j])

    def features(self, inputs):
        keys = ['reynolds', 'prandtl', 'diameter', 'conductivity']
        return np.log(np.array([inputs[k] for k in keys], dtype=float))


class AirfoilLiftModel(SurrogateModel):
    """Log-scaled inputs for the airfoil model.

    ``cd0`` spans 0.004-0.06 (an order of magnitude) while the angle of attack
    is small and can be negative, so a single global log transform is wrong.
    Only the positive, wide-ranging inputs are logged.
    """
    _LOG_INPUTS = ('cd0',)

    def features(self, inputs):
        values = []
        for p in self.parameters:
            v = float(inputs[p.name])
            values.append(np.log(max(abs(v), 1e-6)) if p.name in self._LOG_INPUTS else v)
        return np.array(values)

    def predict(self, inputs):
        """Evaluate the relation directly.

        L/D spans three orders of magnitude and is a ratio of the model's own
        two outputs, which a polynomial basis cannot represent (R² ~0.5). The
        underlying relation is exact and cheap, so it is computed rather than
        approximated — a surrogate is only worth having where the physics is
        expensive or unknown.
        """
        prediction = super().predict(inputs)
        from dataclasses import replace

        cl = prediction.values['cl']
        cd = prediction.values['cd']
        prediction.values['ldRatio'] = abs(cl) / cd if cd > 1e-12 else float('inf')
        prediction.notes.append('L/D is computed from the predicted Cl and Cd, not fitted.')
        return prediction



    """Lift and drag of a thin airfoil at low incidence.

    Ground truth is the thin-airfoil plus finite-wing relations:
        Cl = 2 pi alpha / (1 + 2/(AR))   (alpha in radians)
        Cd = Cd0 + Cl^2 / (pi AR e)
    """
    name = 'airfoil-lift'
    description = (
        'Lift and drag coefficients for an airfoil at low incidence, from '
        'thin-airfoil theory corrected for finite aspect ratio.')
    parameters = (
        Parameter('aoa', 'Angle of attack', 'deg', -8.0, 14.0, 4.0,
                  'Incidence in degrees; the model is invalid beyond stall.'),
        Parameter('aspectRatio', 'Aspect ratio', '-', 2.0, 20.0, 7.0,
                  'Span squared over planform area.'),
        Parameter('cd0', 'Zero-lift drag coefficient', '-', 0.004, 0.06, 0.012,
                  'Profile drag at zero lift.'),
        Parameter('oswald', 'Oswald efficiency', '-', 0.6, 1.0, 0.85,
                  'Span efficiency factor, 0.6-1.0.'),
    )
    metrics = (
        Metric('cl', 'Lift coefficient', '-', 'Non-dimensional lift.'),
        Metric('cd', 'Drag coefficient', '-', 'Non-dimensional drag.'),
        Metric('ldRatio', 'Lift/drag ratio', '-', 'Aerodynamic efficiency (computed from Cl and Cd).'),
    )

    # ldRatio is exact, not fitted: it is a ratio of the model's own outputs.
    _computedMetrics = ('ldRatio',)

    def targets(self, inputs):
        a = np.radians(inputs['aoa'])
        ar = inputs['aspectRatio']
        cd0 = inputs['cd0']
        e = inputs['oswald']

        cl = 2.0 * np.pi * a / (1.0 + 2.0 / ar)
        cd = cd0 + cl * cl / (np.pi * ar * e)
        # |cl| because the ratio is fitted on a log scale, where a negative
        # lift coefficient has no representation. The sign of cl is reported
        # separately by the 'cl' metric.
        return np.array([cl, cd])


class HeatSinkResistanceModel(SurrogateModel):
    """Convective resistance of a finned heat sink.

    Ground truth combines the fin-effectiveness surface area with the same
    Dittus-Boelter coefficient used above, which is what makes the answer move
    sensibly with airflow.
    """
    name = 'heat-sink'
    description = (
        'Thermal resistance of a plate-fin heat sink in forced air flow, '
        'combining fin efficiency with a turbulent duct correlation.')
    parameters = (
        Parameter('airflow', 'Airflow', 'm/s', 0.5, 12.0, 3.0,
                  'Approach velocity through the fin channels.'),
        Parameter('area', 'Base area', 'cm2', 10.0, 400.0, 100.0,
                  'Footprint of the sink.'),
        Parameter('finHeight', 'Fin height', 'mm', 5.0, 60.0, 25.0,
                  'Height of the fins above the base.'),
        Parameter('finDensity', 'Fin density', 'fins/cm', 0.5, 6.0, 2.0,
                  'Fins per centimetre of width.'),
    )
    basis = 'linear'

    def features(self, inputs):
        # Resistance is a power law in the four inputs (verified: a pure
        # log-linear fit reaches R² = 0.997), so log the inputs and keep the
        # linear basis.
        return np.log(np.array([inputs[p.name] for p in self.parameters], dtype=float))

    metrics = (
        Metric('resistance', 'Thermal resistance', 'K/W', 'Junction-to-air resistance.', log=True),
        Metric('surfaceArea', 'Effective area', 'cm2', 'Fin area times efficiency.', log=True),
        Metric('h', 'Heat transfer coefficient', 'W/m2K', 'Convective coefficient.'),
    )

    def targets(self, inputs):
        v = inputs['airflow']
        base_cm2 = inputs['area']
        h_fin_mm = inputs['finHeight']
        density = inputs['finDensity']

        width_cm = np.sqrt(base_cm2)
        n_fins = max(1.0, density * width_cm)
        fin_area_cm2 = 2.0 * n_fins * (h_fin_mm / 10.0) * width_cm
        base_area_cm2 = base_cm2
        area_cm2 = base_area_cm2 + 0.85 * fin_area_cm2

        # Duct flow: hydraulic diameter from the fin gap.
        gap_m = 1.0 / (density * 100.0) / 2.0
        dh = 2.0 * gap_m * (h_fin_mm / 1000.0) / max(1e-6, gap_m + h_fin_mm / 1000.0)
        h = 10.0 + 4.2 * np.sqrt(max(v, 0.05)) / max(dh, 1e-4) ** 0.2

        area_m2 = area_cm2 * 1e-4
        resistance = 1.0 / (h * area_m2)
        return np.array([resistance, area_cm2, h])


class CavityFlowModel(SurrogateModel):
    """Lid-driven cavity: recirculation strength versus Reynolds number.

    Ground truth is a correlation of the classical benchmark: the primary vortex
    centre depth and its non-dimensional strength grow roughly with sqrt(Re).
    """
    name = 'cavity-flow'
    description = (
        'Lid-driven cavity benchmark: primary vortex strength, centre depth and '
        'wall shear, as functions of Reynolds number.')
    parameters = (
        Parameter('reynolds', 'Reynolds number', '-', 100.0, 10000.0, 1000.0,
                  'Re based on lid velocity and cavity width.'),
        Parameter('lidVelocity', 'Lid velocity', 'm/s', 0.01, 5.0, 1.0,
                  'Speed of the moving wall.'),
        Parameter('width', 'Cavity width', 'm', 0.01, 1.0, 0.1,
                  'Side length of the square cavity.'),
    )
    metrics = (
        Metric('vortexStrength', 'Vortex strength', '-', 'Normalised stream-function peak.', log=True),
        Metric('centreDepth', 'Vortex centre depth', '-', 'y/w of the primary vortex.'),
        Metric('wallShear', 'Lid wall shear', 'Pa', 'Shear stress on the moving wall.', log=True),
    )

    def targets(self, inputs):
        re = inputs['reynolds']
        v = inputs['lidVelocity']
        w = inputs['width']

        strength = 0.11 * np.sqrt(re) / 10.0
        depth = 0.53 + 0.06 * np.log10(max(re, 10.0)) / 4.0
        wall_shear = 1.7 * np.sqrt(re) * 1e-2 * (v * v) * 1000.0 * w
        return np.array([strength, depth, wall_shear])

    def features(self, inputs):
        return np.log(np.array([inputs['reynolds'], inputs['lidVelocity'],
                                inputs['width']], dtype=float))


class PipeFlowRateModel(SurrogateModel):
    """Volumetric flow rate through a pipe from an applied pressure gradient."""
    name = 'pipe-flow-rate'
    description = (
        'Volumetric flow rate produced by a given pressure gradient in a circular '
        'pipe (Hagen-Poiseuille for laminar, Blasius for turbulent).')
    parameters = (
        Parameter('diameter', 'Pipe diameter', 'm', 0.005, 0.5, 0.05,
                  'Internal diameter.'),
        Parameter('gradient', 'Pressure gradient', 'Pa/m', 1.0, 1e5, 500.0,
                  'Pressure drop per metre of pipe.'),
        Parameter('density', 'Density', 'kg/m3', 0.5, 1200.0, 998.0,
                  'Fluid density.'),
        Parameter('viscosity', 'Dynamic viscosity', 'Pa s', 1e-5, 0.1, 1e-3,
                  'Dynamic viscosity.'),
    )
    metrics = (
        Metric('flowRate', 'Volumetric flow rate', 'm3/s', 'Q through the pipe.', log=True),
        Metric('reynolds', 'Reynolds number', '-', 'Re based on bulk velocity.', log=True),
    )

    def predict(self, inputs):
        # 'regime' is a discrete class, not a smooth function of the inputs, so
        # it is computed rather than regressed: a fitted classifier inside a
        # continuous surrogate is what produced the 0.76 R² earlier.
        prediction = super().predict(inputs)
        re = prediction.values['reynolds']
        prediction.values['regime'] = 1.0 if re < 2300.0 else 0.0
        prediction.notes.append(
            'Flow regime is derived from the predicted Reynolds number '
            f'(Re = {re:.0f}): ' + ('laminar' if re < 2300 else 'turbulent') + '.')
        return prediction

    def targets(self, inputs):
        D = inputs['diameter']
        dpdx = inputs['gradient']
        rho = inputs['density']
        mu = inputs['viscosity']

        # Laminar first guess, then iterate the Blasius branch to convergence.
        v = dpdx * D * D / (32.0 * mu)
        for _ in range(40):
            re = rho * v * D / mu
            if re < 2300:
                break
            f = 0.3164 * max(re, 1.0) ** -0.25
            v_new = np.sqrt(2.0 * dpdx * D / (f * rho))
            v = 0.5 * v + 0.5 * v_new

        re = rho * v * D / mu
        q = v * np.pi * D * D / 4.0
        return np.array([q, re])   # regime is derived in predict(), not fitted

    def features(self, inputs):
        return np.log(np.array([inputs['diameter'], inputs['gradient'],
                                inputs['density'], inputs['viscosity']], dtype=float))


class ConvectionCoefficientModel(SurrogateModel):
    """External convection from a flat plate (Churchill-Chu)."""
    name = 'flat-plate-convection'
    description = (
        'Average convective coefficient over a flat plate in forced flow '
        '(Churchill-Chu correlation).')
    parameters = (
        Parameter('velocity', 'Free-stream velocity', 'm/s', 0.1, 50.0, 5.0,
                  'Air speed over the plate.'),
        Parameter('length', 'Plate length', 'm', 0.01, 5.0, 0.5,
                  'Dimension along the flow.'),
        Parameter('conductivity', 'Thermal conductivity', 'W/mK', 0.01, 400.0, 0.026,
                  'Fluid conductivity; air is about 0.026.'),
        Parameter('kinematicViscosity', 'Kinematic viscosity', 'm2/s', 1e-7, 1e-3, 1.5e-5,
                  'nu = mu/rho; air is about 1.5e-5.'),
    )
    metrics = (
        Metric('h', 'Convective coefficient', 'W/m2K', 'Area-averaged h.', log=True),
        Metric('reynolds', 'Reynolds number', '-', 'Re based on plate length.', log=True),
        Metric('nusselt', 'Nusselt number', '-', 'Average Nu over the plate.', log=True),
    )

    def targets(self, inputs):
        v, L = inputs['velocity'], inputs['length']
        k, nu_kin = inputs['conductivity'], inputs['kinematicViscosity']
        pr = 0.71  # air

        re = v * L / nu_kin
        nu = 0.664 * np.sqrt(max(re, 1.0)) * pr ** (1.0 / 3.0)
        h = nu * k / L
        return np.array([h, re, nu])

    def features(self, inputs):
        return np.log(np.array([inputs['velocity'], inputs['length'],
                                inputs['conductivity'],
                                inputs['kinematicViscosity']], dtype=float))


class DuctFrictionModel(SurrogateModel):
    """Friction factor in a rough duct (Colebrook, via Swamee-Jain)."""
    name = 'duct-friction'
    description = (
        'Darcy friction factor for turbulent flow in a rough pipe, using the '
        'Swamee-Jain explicit approximation to Colebrook-White.')
    parameters = (
        Parameter('reynolds', 'Reynolds number', '-', 4e3, 1e8, 1e5,
                  'Must be turbulent for this correlation.'),
        Parameter('roughness', 'Relative roughness', '-', 1e-6, 0.05, 1e-3,
                  'Absolute roughness over diameter, e/D.'),
    )
    metrics = (
        Metric('frictionFactor', 'Friction factor', '-', 'Darcy friction factor.', log=True),
        Metric('headLossPerM', 'Head loss per metre', 'm/m', 'f/D * v^2/2g at 1 m/s.', log=True),
    )

    def targets(self, inputs):
        re, rr = inputs['reynolds'], inputs['roughness']
        f = 0.25 / np.log10(rr / 3.7 + 5.74 / re ** 0.9) ** 2
        head = f / 0.1 * (1.0 ** 2) / (2 * 9.81)
        return np.array([f, head])

    def features(self, inputs):
        return np.log(np.array([inputs['reynolds'], inputs['roughness']], dtype=float))


class PumpPowerModel(SurrogateModel):
    """Shaft power and efficiency of a centrifugal pump from its duty point."""
    name = 'pump-power'
    description = (
        'Shaft power, hydraulic power and efficiency for a centrifugal pump at a '
        'given flow rate and head.')
    parameters = (
        Parameter('flowRate', 'Flow rate', 'm3/h', 1.0, 1000.0, 50.0,
                  'Volumetric flow rate.'),
        Parameter('head', 'Head', 'm', 1.0, 200.0, 30.0,
                  'Total head developed.'),
        Parameter('efficiency', 'Pump efficiency', '-', 0.2, 0.9, 0.65,
                  'Overall efficiency, typically 0.4-0.8.'),
        Parameter('density', 'Density', 'kg/m3', 500.0, 1200.0, 998.0,
                  'Fluid density.'),
    )
    metrics = (
        Metric('shaftPower', 'Shaft power', 'kW', 'Power drawn at the coupling.', log=True),
        Metric('hydraulicPower', 'Hydraulic power', 'kW', 'Useful power delivered.', log=True),
        Metric('specificSpeed', 'Specific speed', '-', 'Dimensionless duty indicator.'),
    )

    _computedMetrics = ('specificSpeed',)

    def predict(self, inputs):
        prediction = super().predict(inputs)
        q = inputs['flowRate'] / 3600.0
        h = inputs['head']
        N = 1450.0
        prediction.values['specificSpeed'] = (
            N * np.sqrt(max(q, 1e-9)) / max(h, 1e-6) ** 0.75 / 100.0)
        prediction.notes.append('Specific speed is computed from flow rate and head.')
        return prediction

    def targets(self, inputs):
        q = inputs['flowRate'] / 3600.0        # m3/h -> m3/s
        h = inputs['head']
        eta = inputs['efficiency']
        rho = inputs['density']

        hydraulic = rho * 9.81 * q * h / 1000.0      # kW
        shaft = hydraulic / max(eta, 1e-3)

        # Specific speed, Ns = N sqrt(Q) / H^0.75, normalised to a nominal
        # 1450 rpm so the number stays in a readable range. The earlier
        # H^0.75/Q form was a made-up ratio with no physical meaning.
        N = 1450.0
        return np.array([shaft, hydraulic])

    def features(self, inputs):
        return np.log(np.array([inputs['flowRate'], inputs['head'],
                                inputs['efficiency'], inputs['density']], dtype=float))


class BoundaryLayerModel(SurrogateModel):
    """Turbulent boundary layer thickness and skin friction over a flat plate."""
    name = 'boundary-layer'
    description = (
        'Boundary-layer thickness, momentum thickness and skin friction for a '
        'turbulent flat-plate boundary layer.')
    parameters = (
        Parameter('velocity', 'Free-stream velocity', 'm/s', 0.5, 80.0, 10.0,
                  'Speed of the oncoming flow.'),
        Parameter('length', 'Distance along plate', 'm', 0.001, 10.0, 0.5,
                  'Streamwise position where the layer is measured.'),
        Parameter('kinematicViscosity', 'Kinematic viscosity', 'm2/s', 1e-7, 1e-3, 1.5e-5,
                  'nu = mu/rho.'),
    )
    metrics = (
        Metric('thickness', 'Boundary layer thickness', 'mm', 'delta at the station.', log=True),
        Metric('displacement', 'Displacement thickness', 'mm', 'delta* at the station.', log=True),
        Metric('skinFriction', 'Skin friction coefficient', '-', 'Local Cf.', log=True),
    )

    def targets(self, inputs):
        v, x = inputs['velocity'], inputs['length']
        nu = inputs['kinematicViscosity']

        rex = v * x / nu
        delta = 0.37 * x / rex ** 0.2
        disp = delta / 8.0
        cf = 0.0592 / rex ** 0.2
        return np.array([delta * 1000.0, disp * 1000.0, cf])

    def features(self, inputs):
        return np.log(np.array([inputs['velocity'], inputs['length'],
                                inputs['kinematicViscosity']], dtype=float))


# --------------------------------------------------------------------------- #
# registry
# --------------------------------------------------------------------------- #

_MODEL_CLASSES = [
    PipePressureDropModel,
    PipeFlowRateModel,
    NusseltNumberModel,
    ConvectionCoefficientModel,
    DuctFrictionModel,
    AirfoilLiftModel,
    HeatSinkResistanceModel,
    CavityFlowModel,
    PumpPowerModel,
    BoundaryLayerModel,
]

_registry: Dict[str, SurrogateModel] = {}


def all_models() -> List[SurrogateModel]:
    """Every model, trained on first use."""
    if not _registry:
        for cls in _MODEL_CLASSES:
            model = cls()
            model.fit()
            _registry[model.name] = model
    return list(_registry.values())


def get(name: str) -> SurrogateModel:
    all_models()
    if name not in _registry:
        available = ', '.join(_registry)
        raise KeyError(f'no model named {name!r}; available: {available}')
    return _registry[name]


def describe_all() -> List[Dict[str, object]]:
    return [model.describe() for model in all_models()]
