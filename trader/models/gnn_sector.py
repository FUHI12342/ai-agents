"""Graph Neural Network for sector/asset correlation analysis.

Uses pure PyTorch (no torch-geometric dependency).
Builds a correlation graph between assets and propagates information
to detect lead-lag relationships and sector momentum.

GPU: RTX 4070 Ti Super
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# PyTorch optional import
# ---------------------------------------------------------------------------
_torch = None
_nn = None


def _get_torch():
    global _torch, _nn
    if _torch is None:
        import torch
        import torch.nn as nn
        _torch = torch
        _nn = nn
    return _torch, _nn


# ---------------------------------------------------------------------------
# Dataclasses (frozen = immutable)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AssetRelation:
    source: str
    target: str
    correlation: float
    lead_lag_days: int   # positive = source leads target
    strength: str        # "strong", "moderate", "weak"


@dataclass(frozen=True)
class SectorAnalysis:
    assets: List[str]
    adjacency_matrix: List[List[float]]        # correlation-based
    lead_lag_pairs: List[AssetRelation]
    sector_momentum: Dict[str, float]          # asset -> momentum score
    recommended_weights: Dict[str, float]      # asset -> weight


# ---------------------------------------------------------------------------
# Pure-PyTorch GAT layer
# ---------------------------------------------------------------------------

class GraphAttentionLayer:
    """Single GAT layer using pure PyTorch (nn.Module subclass)."""

    def __new__(cls, *args, **kwargs):
        torch, nn = _get_torch()
        return _GraphAttentionLayerImpl(*args, **kwargs)


def _make_gat_layer(in_features: int, out_features: int, n_heads: int = 4, dropout: float = 0.1):
    """Factory that defers torch import."""
    torch, nn = _get_torch()

    class _GraphAttentionLayerImpl(nn.Module):
        def __init__(self):
            super().__init__()
            self.n_heads = n_heads
            self.head_dim = max(out_features // n_heads, 1)
            actual_out = self.head_dim * n_heads

            self.W = nn.Linear(in_features, actual_out, bias=False)
            # attention coefficients: (1, n_heads, 2*head_dim)
            self.attn = nn.Parameter(torch.zeros(1, n_heads, 2 * self.head_dim))
            nn.init.xavier_uniform_(self.attn.view(1, -1).unsqueeze(0))
            self.leaky_relu = nn.LeakyReLU(0.2)
            self.dropout = nn.Dropout(dropout)

        def forward(self, x, adj):
            """
            x:   (n_nodes, in_features)
            adj: (n_nodes, n_nodes)  correlation-based weights
            Returns: (n_nodes, actual_out)
            """
            n = x.size(0)
            h = self.W(x)                                           # (n, actual_out)
            h = h.view(n, self.n_heads, self.head_dim)              # (n, H, d)

            # Attention: e_ij = LeakyReLU( a^T [h_i || h_j] )
            h_i = h.unsqueeze(1).expand(n, n, self.n_heads, self.head_dim)   # (n,n,H,d)
            h_j = h.unsqueeze(0).expand(n, n, self.n_heads, self.head_dim)   # (n,n,H,d)
            cat_ij = torch.cat([h_i, h_j], dim=-1)                 # (n,n,H,2d)

            # attn: (1, H, 2d) -> broadcast over (n,n,H,2d)
            e = (cat_ij * self.attn).sum(dim=-1)                    # (n,n,H)
            e = self.leaky_relu(e)

            # Mask with adjacency (zero = no edge)
            mask = (adj == 0).unsqueeze(-1).expand_as(e)            # (n,n,H)
            e = e.masked_fill(mask, float("-inf"))

            alpha = torch.softmax(e, dim=1)                         # (n,n,H)
            # Replace nan rows (isolated nodes) with uniform
            alpha = torch.nan_to_num(alpha, nan=0.0)
            alpha = self.dropout(alpha)

            # Aggregate
            # h_j: (n,n,H,d) weighted by alpha: (n,n,H,1)
            out = (alpha.unsqueeze(-1) * h.unsqueeze(0)).sum(dim=1) # (n,H,d)
            out = out.view(n, self.n_heads * self.head_dim)          # (n, actual_out)
            return out

    return _GraphAttentionLayerImpl()


def _make_asset_gnn(n_features: int = 10, hidden: int = 32, out: int = 16, n_heads: int = 4):
    """2-layer GAT for asset relationship modeling."""
    torch, nn = _get_torch()

    class _AssetGNNImpl(nn.Module):
        def __init__(self):
            super().__init__()
            self.gat1 = _make_gat_layer(n_features, hidden, n_heads)
            self.gat2 = _make_gat_layer(hidden, out, n_heads)
            actual_out = (out // n_heads) * n_heads
            self.predictor = nn.Linear(actual_out, 1)

        def forward(self, x, adj):
            h = torch.relu(self.gat1(x, adj))
            h = self.gat2(h, adj)
            return torch.sigmoid(self.predictor(h))   # (n_nodes, 1)

    return _AssetGNNImpl()


# Public aliases that work without pre-importing torch
class GraphAttentionLayer(object):
    """Proxy – call _make_gat_layer instead."""
    pass


class AssetGNN(object):
    """Proxy – call _make_asset_gnn instead."""
    pass


# ---------------------------------------------------------------------------
# Sector Analyzer
# ---------------------------------------------------------------------------

class SectorAnalyzer:
    """Analyze inter-asset relationships using GNN."""

    def __init__(self, device: str = "auto"):
        try:
            torch, _ = _get_torch()
            if device == "auto":
                self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
            else:
                self.device = torch.device(device)
        except ImportError:
            self.device = None
        self._model = None

    # ------------------------------------------------------------------
    # Graph construction
    # ------------------------------------------------------------------

    def build_correlation_graph(
        self,
        returns: Dict[str, np.ndarray],
        threshold: float = 0.3,
    ) -> np.ndarray:
        """Build adjacency matrix from return correlations.

        Only keeps edges where |correlation| > threshold.
        Returns: (n_assets, n_assets) float ndarray.
        """
        assets = list(returns.keys())
        n = len(assets)
        adj = np.zeros((n, n), dtype=np.float32)

        for i, a in enumerate(assets):
            for j, b in enumerate(assets):
                if i == j:
                    continue
                ra, rb = returns[a], returns[b]
                min_len = min(len(ra), len(rb))
                if min_len < 5:
                    continue
                ra_trim = ra[-min_len:]
                rb_trim = rb[-min_len:]
                if np.std(ra_trim) == 0 or np.std(rb_trim) == 0:
                    continue
                corr = float(np.corrcoef(ra_trim, rb_trim)[0, 1])
                if np.isnan(corr):
                    continue
                if abs(corr) > threshold:
                    adj[i, j] = corr  # signed weight

        return adj

    # ------------------------------------------------------------------
    # Lead-lag detection
    # ------------------------------------------------------------------

    def detect_lead_lag(
        self,
        returns: Dict[str, np.ndarray],
        max_lag: int = 5,
    ) -> List[AssetRelation]:
        """Detect lead-lag relationships using cross-correlation."""
        assets = list(returns.keys())
        relations: List[AssetRelation] = []

        for i, a in enumerate(assets):
            for j, b in enumerate(assets):
                if i >= j:
                    continue
                ra, rb = returns[a], returns[b]
                min_len = min(len(ra), len(rb))
                if min_len < max_lag + 10:
                    continue
                ra_t = ra[-min_len:]
                rb_t = rb[-min_len:]

                # cross-correlation at each lag (-max_lag .. +max_lag)
                best_lag = 0
                best_corr = 0.0
                for lag in range(-max_lag, max_lag + 1):
                    if lag == 0:
                        x, y = ra_t, rb_t
                    elif lag > 0:
                        x = ra_t[:-lag]
                        y = rb_t[lag:]
                    else:
                        x = ra_t[-lag:]
                        y = rb_t[:lag]
                    if len(x) < 5:
                        continue
                    if np.std(x) == 0 or np.std(y) == 0:
                        continue
                    c = float(np.corrcoef(x, y)[0, 1])
                    if np.isnan(c):
                        continue
                    if abs(c) > abs(best_corr):
                        best_corr = c
                        best_lag = lag

                if abs(best_corr) < 0.2:
                    continue  # no meaningful relationship

                abs_c = abs(best_corr)
                strength = "strong" if abs_c > 0.6 else ("moderate" if abs_c > 0.4 else "weak")

                # positive lag means a leads b
                if best_lag >= 0:
                    relations.append(AssetRelation(
                        source=a, target=b,
                        correlation=best_corr,
                        lead_lag_days=best_lag,
                        strength=strength,
                    ))
                else:
                    relations.append(AssetRelation(
                        source=b, target=a,
                        correlation=best_corr,
                        lead_lag_days=-best_lag,
                        strength=strength,
                    ))

        return relations

    # ------------------------------------------------------------------
    # GNN feature propagation
    # ------------------------------------------------------------------

    def _run_gnn(
        self,
        adj: np.ndarray,
        features: np.ndarray,
    ) -> np.ndarray:
        """Run 2-layer GAT and return node embeddings as numpy array."""
        try:
            torch, nn = _get_torch()
        except ImportError:
            logger.warning("PyTorch not available – skipping GNN propagation")
            return features

        n_assets, n_feat = features.shape
        if n_assets < 2:
            return features

        model = _make_asset_gnn(
            n_features=n_feat,
            hidden=max(n_feat * 2, 16),
            out=max(n_feat, 8),
            n_heads=min(4, n_feat),
        )
        model.eval()
        model.to(self.device)

        x_t = torch.tensor(features, dtype=torch.float32, device=self.device)
        a_t = torch.tensor(adj, dtype=torch.float32, device=self.device)

        with torch.no_grad():
            scores = model(x_t, a_t).squeeze(-1).cpu().numpy()  # (n_assets,)

        return scores

    # ------------------------------------------------------------------
    # Sector momentum & weight recommendation
    # ------------------------------------------------------------------

    @staticmethod
    def _compute_momentum(returns: Dict[str, np.ndarray]) -> Dict[str, float]:
        """Simple multi-horizon momentum score per asset."""
        momentum: Dict[str, float] = {}
        for asset, ret in returns.items():
            if len(ret) < 20:
                momentum[asset] = 0.0
                continue
            r1 = float(np.mean(ret[-5:]))
            r2 = float(np.mean(ret[-10:]))
            r3 = float(np.mean(ret[-20:]))
            # weighted average: short-term counts most
            momentum[asset] = 0.5 * r1 + 0.3 * r2 + 0.2 * r3
        return momentum

    @staticmethod
    def _momentum_to_weights(momentum: Dict[str, float]) -> Dict[str, float]:
        """Convert momentum scores to portfolio weights via softmax-style."""
        assets = list(momentum.keys())
        if not assets:
            return {}
        scores = np.array([momentum[a] for a in assets], dtype=np.float64)
        # Shift to positive, then normalize
        scores -= scores.min()
        total = scores.sum()
        if total == 0:
            weights = np.full(len(assets), 1.0 / len(assets))
        else:
            weights = scores / total
        return {a: float(w) for a, w in zip(assets, weights)}

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def analyze(self, price_data: Dict[str, np.ndarray]) -> SectorAnalysis:
        """Full analysis pipeline.

        Args:
            price_data: asset -> 1-D array of close prices (oldest first).

        Returns:
            SectorAnalysis dataclass (immutable).
        """
        assets = list(price_data.keys())

        # 1. Compute log returns
        returns: Dict[str, np.ndarray] = {}
        for asset, prices in price_data.items():
            if len(prices) < 2:
                returns[asset] = np.zeros(1)
                continue
            p = np.asarray(prices, dtype=np.float64)
            p = np.where(p <= 0, np.nan, p)  # guard against zero/negative
            ret = np.diff(np.log(np.where(np.isnan(p), 1.0, p)))
            ret = np.nan_to_num(ret, nan=0.0)
            returns[asset] = ret

        # 2. Build correlation graph
        adj = self.build_correlation_graph(returns, threshold=0.3)

        # 3. Detect lead-lag
        lead_lag_pairs = self.detect_lead_lag(returns, max_lag=5)

        # 4. Build node features for GNN
        #    Features per asset: [mean_ret, std_ret, skew, momentum_5d,
        #                         momentum_20d, adj_degree, max_corr,
        #                         recent_vol, ret_sign, adj_sum]
        n = len(assets)
        features = np.zeros((n, 10), dtype=np.float32)
        for i, asset in enumerate(assets):
            ret = returns[asset]
            if len(ret) >= 5:
                features[i, 0] = float(np.mean(ret))
                features[i, 1] = float(np.std(ret))
                if len(ret) >= 3:
                    from scipy.stats import skew as _skew
                    features[i, 2] = float(_skew(ret))
                features[i, 3] = float(np.mean(ret[-5:]))
                features[i, 4] = float(np.mean(ret[-min(20, len(ret)):]))
            features[i, 5] = float(np.sum(adj[i] != 0))          # degree
            max_c = float(np.max(np.abs(adj[i]))) if n > 1 else 0.0
            features[i, 6] = max_c
            features[i, 7] = float(np.std(ret[-min(20, len(ret)):])) if len(ret) >= 5 else 0.0
            features[i, 8] = float(np.sign(np.mean(ret[-5:]))) if len(ret) >= 5 else 0.0
            features[i, 9] = float(np.sum(adj[i]))

        # 5. Run GNN for feature propagation
        gnn_scores_raw = self._run_gnn(adj, features)
        # gnn_scores_raw may be (n,) probability scores or (n, n_feat) embeddings
        if gnn_scores_raw.ndim == 1:
            gnn_scores = gnn_scores_raw
        else:
            gnn_scores = gnn_scores_raw.mean(axis=-1)

        # 6. Compute sector momentum
        raw_momentum = self._compute_momentum(returns)
        # Blend GNN signal with raw momentum
        sector_momentum: Dict[str, float] = {}
        for i, asset in enumerate(assets):
            gnn_signal = float(gnn_scores[i]) if i < len(gnn_scores) else 0.5
            raw_m = raw_momentum.get(asset, 0.0)
            # GNN score is 0-1, convert to -0.5..+0.5 deviation
            sector_momentum[asset] = 0.6 * raw_m + 0.4 * (gnn_signal - 0.5) * 0.01

        # 7. Recommend weights
        recommended_weights = self._momentum_to_weights(sector_momentum)

        return SectorAnalysis(
            assets=assets,
            adjacency_matrix=adj.tolist(),
            lead_lag_pairs=lead_lag_pairs,
            sector_momentum=sector_momentum,
            recommended_weights=recommended_weights,
        )
