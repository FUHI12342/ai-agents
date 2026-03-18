"""Walk-Forward Validation + Monte Carlo for all major strategies.

Usage:
    python scripts/run_walk_forward.py

Results saved to: C:\\ai-data\\trader\\reports\\walk_forward_results.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd

# ---------------------------------------------------------------------------
# パス設定
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parent.parent.parent  # ai-agents/
sys.path.insert(0, str(REPO_ROOT))

DATA_DIR = Path(r"C:\ai-data\trader\data")
REPORT_DIR = Path(r"C:\ai-data\trader\reports")

# ---------------------------------------------------------------------------
# インポート
# ---------------------------------------------------------------------------
from trader.paper_engine import OHLCV
from trader.paper_engine_v2 import run_backtest
from trader.evaluation.walk_forward import walk_forward_analysis
from trader.evaluation.monte_carlo import monte_carlo_simulation

# ---------------------------------------------------------------------------
# CSV 読み込み（CryptoDataDownload 形式: 1行目はURL、2行目がヘッダ、Unix降順）
# ---------------------------------------------------------------------------

def load_csv_as_ohlcv(csv_path: Path) -> Tuple[pd.DataFrame, List[OHLCV]]:
    """
    CSVを読み込み、DataFrame（日付昇順インデックス）とOHLCVリストを返す。
    列: Unix, Date, Symbol, Open, High, Low, Close, Volume BTC, Volume USDT, tradecount
    """
    df = pd.read_csv(csv_path, skiprows=1, header=0)
    df["Unix"] = df["Unix"].astype(int)
    # 降順 → 昇順に反転
    df = df.sort_values("Unix", ascending=True).reset_index(drop=True)
    df["Date"] = pd.to_datetime(df["Date"])
    df = df.set_index("Date")

    ohlcv: List[OHLCV] = [
        (int(row["Unix"]), float(row["Open"]), float(row["High"]),
         float(row["Low"]), float(row["Close"]), float(row["Volume BTC"]))
        for _, row in df.iterrows()
    ]
    return df, ohlcv


# ---------------------------------------------------------------------------
# walk_forward 用コールバック生成
# ---------------------------------------------------------------------------

def make_strategy_fn(strategy_name: str):
    """strategy_fn(data, params, capital, fee) -> dict を返すファクトリ。"""
    def strategy_fn(
        data: pd.DataFrame,
        params: Dict[str, Any],
        capital: float,
        fee: float,
    ) -> Dict[str, Any]:
        # DataFrame を OHLCV リストに変換
        if "Unix" in data.columns:
            ohlcv = [
                (int(row["Unix"]), float(row["Open"]), float(row["High"]),
                 float(row["Low"]), float(row["Close"]), float(row["Volume BTC"]))
                for _, row in data.iterrows()
            ]
        else:
            # インデックスが Date の場合（walk_forward からは slice で来る）
            ohlcv = [
                (int(row["Unix"]), float(row["Open"]), float(row["High"]),
                 float(row["Low"]), float(row["Close"]), float(row["Volume BTC"]))
                for _, row in data.iterrows()
            ]

        if len(ohlcv) < 30:
            return {"return_pct": 0.0, "sharpe_ratio": 0.0, "max_drawdown_pct": 0.0}

        try:
            result = run_backtest(
                ohlcv=ohlcv,
                strategy_name=strategy_name,
                params=params,
                initial_cash=capital,
                fee_rate=fee,
                slippage_bps=5.0,
                symbol="BTC/USDT",
            )
            return {
                "return_pct": result.total_return_pct,
                "sharpe_ratio": result.sharpe_ratio,
                "max_drawdown_pct": result.max_drawdown_pct,
                # トレードリターン（モンテカルロ用）
                "_trades": result.trades,
            }
        except Exception as e:
            print(f"    [WARN] backtest error ({strategy_name}): {e}")
            return {"return_pct": 0.0, "sharpe_ratio": 0.0, "max_drawdown_pct": 0.0}

    return strategy_fn


def make_optimize_fn(strategy_name: str, param_grid: List[Dict[str, Any]]):
    """optimize_fn(data, capital, fee) -> best_params を返すファクトリ。"""
    strategy_fn = make_strategy_fn(strategy_name)

    def optimize_fn(
        data: pd.DataFrame,
        capital: float,
        fee: float,
    ) -> Dict[str, Any]:
        if not param_grid:
            # グリッドなし → デフォルトをそのまま返す
            from trader.strategies import get_strategy
            return get_strategy(strategy_name).get_default_params()

        best_params = param_grid[0]
        best_return = float("-inf")

        for params in param_grid:
            res = strategy_fn(data, params, capital, fee)
            if res["return_pct"] > best_return:
                best_return = res["return_pct"]
                best_params = params

        return best_params

    return optimize_fn


# ---------------------------------------------------------------------------
# パラメータグリッド定義
# ---------------------------------------------------------------------------

def build_param_grids() -> Dict[str, List[Dict[str, Any]]]:
    """戦略ごとのパラメータグリッドを返す。"""
    ma_cross_grid = [
        {"ma_short": s, "ma_long": l}
        for s in [10, 20, 30]
        for l in [50, 100, 150]
        if s < l
    ]

    atr_grid = [
        {"sma_period": 20, "atr_period": 14, "atr_multiplier": m, "trail_atr_multiplier": m}
        for m in [1.5, 2.0, 2.5]
    ]

    return {
        "ma_cross": ma_cross_grid,
        "macd_rsi": [],          # デフォルトのみ
        "bb_rsi_adx": [],        # デフォルトのみ
        "atr_breakout": atr_grid,
        "ensemble": [],          # デフォルトのみ
    }


# ---------------------------------------------------------------------------
# モンテカルロ用トレードリターン取得
# ---------------------------------------------------------------------------

def get_trade_returns(ohlcv: List[OHLCV], strategy_name: str, params: Dict[str, Any]) -> List[float]:
    """最終的なパラメータで全期間バックテストし、トレードリターンリストを返す。"""
    if len(ohlcv) < 30:
        return []
    try:
        result = run_backtest(
            ohlcv=ohlcv,
            strategy_name=strategy_name,
            params=params,
            initial_cash=10_000.0,
            fee_rate=0.0005,
            slippage_bps=5.0,
        )
        # BUY/SELL ペアからトレードリターンを計算
        trade_returns: List[float] = []
        buy_price = None
        for t in result.trades:
            if t.side == "BUY":
                buy_price = t.price
            elif t.side == "SELL" and buy_price is not None and buy_price > 0:
                trade_returns.append((t.price / buy_price) - 1.0)
                buy_price = None
        return trade_returns
    except Exception:
        return []


# ---------------------------------------------------------------------------
# メイン処理
# ---------------------------------------------------------------------------

def main() -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    symbols = {
        "BTCUSDT": DATA_DIR / "Binance_BTCUSDT_d.csv",
        "ETHUSDT": DATA_DIR / "Binance_ETHUSDT_d.csv",
    }

    strategies_to_run = ["ma_cross", "macd_rsi", "bb_rsi_adx", "atr_breakout", "ensemble"]
    param_grids = build_param_grids()

    all_results: Dict[str, Any] = {}

    print("=" * 70)
    print("Walk-Forward Validation + Monte Carlo")
    print("IS=730d | OOS=180d | step=90d | capital=10,000 | fee=0.05%")
    print("=" * 70)

    for sym, csv_path in symbols.items():
        print(f"\n[{sym}] Loading data from {csv_path} …")
        if not csv_path.exists():
            print(f"  ERROR: file not found, skipping.")
            continue

        df, ohlcv = load_csv_as_ohlcv(csv_path)
        print(f"  Loaded {len(ohlcv)} daily candles ({df.index[0].date()} to {df.index[-1].date()})")

        all_results[sym] = {}

        for strat in strategies_to_run:
            print(f"\n  [{strat}] Running walk-forward …")

            grid = param_grids[strat]
            optimize_fn = make_optimize_fn(strat, grid)
            strategy_fn = make_strategy_fn(strat)

            try:
                wf_result = walk_forward_analysis(
                    data=df,
                    strategy_fn=strategy_fn,
                    optimize_fn=optimize_fn,
                    in_sample_days=730,
                    out_of_sample_days=180,
                    step_days=90,
                    initial_capital=10_000.0,
                    fee_rate=0.0005,
                    min_walks=3,
                )
            except ValueError as e:
                print(f"    SKIP: {e}")
                all_results[sym][strat] = {"error": str(e)}
                continue

            # モンテカルロ（最後のウォークの最良パラメータを使用）
            if wf_result.walks:
                best_params_last = wf_result.walks[-1]["best_params"]
            else:
                from trader.strategies import get_strategy
                best_params_last = get_strategy(strat).get_default_params()

            trade_returns = get_trade_returns(ohlcv, strat, best_params_last)
            mc_result = monte_carlo_simulation(
                trade_returns=trade_returns,
                num_simulations=1000,
                initial_capital=10_000.0,
            )

            # 結果表示
            print(f"    Walks:             {wf_result.num_walks}")
            print(f"    IS avg return:     {wf_result.in_sample_avg_return:+.2f}%")
            print(f"    OOS avg return:    {wf_result.out_of_sample_avg_return:+.2f}%")
            print(f"    OOS Sharpe avg:    {wf_result.oos_sharpe_avg:.3f}")
            print(f"    OOS MaxDD avg:     {wf_result.oos_max_dd_avg:.2f}%")
            print(f"    Consistency ratio: {wf_result.consistency_ratio:.0%}")
            print(f"    Degradation ratio: {wf_result.degradation_ratio:.2f}")
            print(f"    Significant (p<.05): {wf_result.is_statistically_significant}  (p={wf_result.p_value:.4f})")
            print(f"    MC trades:         {mc_result.num_simulations} sims / {len(trade_returns)} trades")
            print(f"    MC mean return:    {mc_result.mean_return_pct:+.2f}%")
            print(f"    MC P(loss):        {mc_result.probability_of_loss:.0%}")
            print(f"    MC 5th pct:        {mc_result.percentile_5:+.2f}%")
            print(f"    MC 95th pct:       {mc_result.percentile_95:+.2f}%")

            all_results[sym][strat] = {
                "walk_forward": wf_result.to_dict(),
                "monte_carlo": mc_result.to_dict(),
            }

    # ---------------------------------------------------------------------------
    # サマリーテーブル
    # ---------------------------------------------------------------------------
    print("\n")
    print("=" * 70)
    print("SUMMARY TABLE")
    print(f"{'Symbol':<10} {'Strategy':<14} {'Walks':>5} {'IS%':>7} {'OOS%':>7} {'Sharpe':>7} {'MaxDD%':>8} {'Consist':>8} {'Sig':>5}")
    print("-" * 70)

    for sym, strat_results in all_results.items():
        for strat, res in strat_results.items():
            if "error" in res:
                print(f"{sym:<10} {strat:<14} {'ERROR':>5}")
                continue
            wf = res["walk_forward"]
            sig = "YES" if wf["is_statistically_significant"] else "no"
            print(
                f"{sym:<10} {strat:<14} {wf['num_walks']:>5} "
                f"{wf['in_sample_avg_return']:>+7.2f} "
                f"{wf['out_of_sample_avg_return']:>+7.2f} "
                f"{wf['oos_sharpe_avg']:>7.3f} "
                f"{wf['oos_max_dd_avg']:>8.2f} "
                f"{wf['consistency_ratio']:>7.0%}  "
                f"{sig:>5}"
            )

    # ---------------------------------------------------------------------------
    # JSON 保存
    # ---------------------------------------------------------------------------
    out_path = REPORT_DIR / "walk_forward_results.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(all_results, f, indent=2, ensure_ascii=False)

    print(f"\nResults saved → {out_path}")


if __name__ == "__main__":
    main()
