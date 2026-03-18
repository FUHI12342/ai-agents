"""Market regime detection using Gaussian Hidden Markov Model.

Classifies market into 3 regimes:
- BULL: High returns, low volatility
- BEAR: Negative returns, high volatility
- SIDEWAYS: Low returns, low volatility (range-bound)

Uses hmmlearn's GaussianHMM with 3 hidden states.
"""
from __future__ import annotations

import numpy as np
from dataclasses import dataclass, asdict
from typing import Dict, Any, Optional, Tuple
from enum import IntEnum


class MarketRegime(IntEnum):
    BULL = 0
    BEAR = 1
    SIDEWAYS = 2


@dataclass(frozen=True)
class RegimeState:
    """Current regime detection state."""

    current_regime: int              # MarketRegime value
    regime_name: str                 # "BULL" / "BEAR" / "SIDEWAYS"
    regime_probability: float        # confidence in current regime
    all_probabilities: Dict[str, float]  # {"BULL": 0.7, "BEAR": 0.1, "SIDEWAYS": 0.2}
    regime_duration: int             # how many candles in current regime
    mean_return_by_regime: Dict[str, float]
    volatility_by_regime: Dict[str, float]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# OHLCV tuple type: (ts_ms, open, high, low, close, volume)
OHLCV = Tuple[int, float, float, float, float, float]


class RegimeDetector:
    """HMM-based market regime detector.

    Fits a Gaussian HMM with ``n_regimes`` hidden states on log-return +
    rolling-volatility features derived from daily closing prices.  After
    fitting, HMM states are mapped to the semantic regimes BULL / BEAR /
    SIDEWAYS by ordering the state-wise mean log-return: highest → BULL,
    lowest → BEAR, remainder → SIDEWAYS.

    Parameters
    ----------
    n_regimes : int
        Number of hidden states (default 3).
    lookback : int
        Maximum number of candles to keep for re-fitting (default 252 ≈ 1 year
        of daily bars).
    """

    def __init__(self, n_regimes: int = 3, lookback: int = 252) -> None:
        if n_regimes < 2:
            raise ValueError("n_regimes must be >= 2")
        self.n_regimes = n_regimes
        self.lookback = lookback
        self._model = None  # GaussianHMM instance after fit()
        self._regime_map: Dict[int, MarketRegime] = {}  # hmm_state → MarketRegime
        self._mean_returns: Dict[int, float] = {}
        self._mean_vols: Dict[int, float] = {}

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_features(closes: np.ndarray) -> np.ndarray:
        """Convert closing prices to (log_return, rolling_vol_20) feature matrix."""
        returns = np.diff(np.log(closes))
        n = len(returns)
        vol = np.array(
            [returns[max(0, i - 20): i].std() for i in range(1, n + 1)]
        )
        X = np.column_stack([returns, vol])
        # Drop rows with NaN / Inf (e.g., first vol entry has std([]) = 0 which is fine)
        mask = np.isfinite(X).all(axis=1)
        return X[mask]

    def _map_states_to_regimes(
        self, X: np.ndarray, states: np.ndarray
    ) -> None:
        """Assign HMM state indices to MarketRegime labels by mean return."""
        mean_returns: Dict[int, float] = {}
        mean_vols: Dict[int, float] = {}

        for s in range(self.n_regimes):
            mask_s = states == s
            if mask_s.sum() > 0:
                mean_returns[s] = float(X[mask_s, 0].mean())
                mean_vols[s] = float(X[mask_s, 1].mean())
            else:
                mean_returns[s] = 0.0
                mean_vols[s] = 0.0

        # Sort states by mean return descending
        sorted_states = sorted(
            mean_returns.keys(), key=lambda s: mean_returns[s], reverse=True
        )

        regime_map: Dict[int, MarketRegime] = {
            sorted_states[0]: MarketRegime.BULL,
            sorted_states[-1]: MarketRegime.BEAR,
        }
        for s in sorted_states[1:-1]:
            regime_map[s] = MarketRegime.SIDEWAYS

        self._regime_map = regime_map
        self._mean_returns = mean_returns
        self._mean_vols = mean_vols

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def fit(self, closes: np.ndarray) -> None:
        """Train the HMM on historical closing prices.

        Parameters
        ----------
        closes : np.ndarray
            1-D array of closing prices (chronological order).

        Raises
        ------
        ValueError
            If fewer than 60 data points are provided.
        ImportError
            If hmmlearn is not installed.
        """
        from hmmlearn.hmm import GaussianHMM  # type: ignore

        closes = np.asarray(closes, dtype=float)
        if len(closes) < 60:
            raise ValueError(
                f"Need at least 60 closing prices for regime detection, got {len(closes)}"
            )

        # Use only the most recent lookback candles
        if len(closes) > self.lookback + 1:
            closes = closes[-(self.lookback + 1):]

        X = self._build_features(closes)
        if len(X) < 20:
            raise ValueError(
                "Not enough finite feature rows after preprocessing. "
                f"Got {len(X)} rows."
            )

        model = GaussianHMM(
            n_components=self.n_regimes,
            covariance_type="diag",  # more numerically stable than "full"
            n_iter=300,
            random_state=42,
            tol=1e-4,
        )
        model.fit(X)
        self._model = model

        # Map HMM states to semantic regime labels
        states = model.predict(X)
        self._map_states_to_regimes(X, states)

    def detect(self, closes: np.ndarray) -> RegimeState:
        """Detect the current market regime from recent closing prices.

        Parameters
        ----------
        closes : np.ndarray
            1-D array of closing prices ending at the current bar.

        Returns
        -------
        RegimeState
            Frozen dataclass with regime classification and statistics.

        Raises
        ------
        RuntimeError
            If ``fit()`` has not been called yet.
        """
        if self._model is None:
            raise RuntimeError("Model not fitted. Call fit() first.")

        closes = np.asarray(closes, dtype=float)
        X = self._build_features(closes)

        if len(X) == 0:
            raise ValueError("No valid feature rows after preprocessing closes.")

        # Viterbi decode → state sequence
        _log_prob, state_seq = self._model.decode(X, algorithm="viterbi")
        current_hmm_state = int(state_seq[-1])

        # Posterior probabilities for the last observation
        posteriors = self._model.predict_proba(X)
        current_probs = posteriors[-1]  # shape: (n_regimes,)

        # Map current HMM state → MarketRegime
        regime: MarketRegime = self._regime_map.get(
            current_hmm_state, MarketRegime.SIDEWAYS
        )
        regime_name = regime.name

        # Calculate consecutive duration of the current regime
        duration = 1
        for i in range(len(state_seq) - 2, -1, -1):
            mapped = self._regime_map.get(int(state_seq[i]))
            if mapped == regime:
                duration += 1
            else:
                break

        # Aggregate posterior probabilities to regime names
        all_probs: Dict[str, float] = {}
        for hmm_state, mapped_regime in self._regime_map.items():
            name = mapped_regime.name
            prob = float(current_probs[hmm_state])
            all_probs[name] = all_probs.get(name, 0.0) + prob

        # Annualise mean return (×252) and volatility (×√252)
        mean_ret_by_regime: Dict[str, float] = {
            MarketRegime(v).name: round(self._mean_returns[k] * 252, 4)
            for k, v in self._regime_map.items()
        }
        vol_by_regime: Dict[str, float] = {
            MarketRegime(v).name: round(self._mean_vols[k] * np.sqrt(252), 4)
            for k, v in self._regime_map.items()
        }

        return RegimeState(
            current_regime=int(regime),
            regime_name=regime_name,
            regime_probability=round(float(max(current_probs)), 4),
            all_probabilities={k: round(v, 4) for k, v in all_probs.items()},
            regime_duration=duration,
            mean_return_by_regime=mean_ret_by_regime,
            volatility_by_regime=vol_by_regime,
        )

    @property
    def is_fitted(self) -> bool:
        """True if fit() has been called successfully."""
        return self._model is not None

    def fit_and_detect(self, closes: np.ndarray) -> RegimeState:
        """Convenience: fit on ``closes`` then detect regime from the same data."""
        self.fit(closes)
        return self.detect(closes)
