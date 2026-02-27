from __future__ import annotations

import json
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any, Iterable

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

PARAMETER_COLUMNS = ("lookback", "entry_z", "exit_z", "max_hold")
VALID_OBJECTIVES = {"sharpe", "annual_return", "calmar"}


@dataclass(frozen=True)
class StrategyParameters:
    lookback: int
    entry_z: float
    exit_z: float
    max_hold: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "lookback": int(self.lookback),
            "entry_z": float(self.entry_z),
            "exit_z": float(self.exit_z),
            "max_hold": int(self.max_hold),
        }


@dataclass
class WalkForwardRun:
    summary: dict[str, Any]
    fold_results: pd.DataFrame
    search_results: pd.DataFrame
    oos_returns: pd.Series


def build_parameter_grid(
    *,
    lookbacks: Iterable[int],
    entry_z_values: Iterable[float],
    exit_z_values: Iterable[float],
    max_holds: Iterable[int],
) -> list[StrategyParameters]:
    params: list[StrategyParameters] = []
    for lookback, entry_z, exit_z, max_hold in product(
        sorted(set(lookbacks)),
        sorted(set(entry_z_values)),
        sorted(set(exit_z_values)),
        sorted(set(max_holds)),
    ):
        if lookback < 2 or max_hold < 1:
            continue
        if exit_z > entry_z:
            continue
        params.append(
            StrategyParameters(
                lookback=int(lookback),
                entry_z=float(entry_z),
                exit_z=float(exit_z),
                max_hold=int(max_hold),
            )
        )
    if not params:
        raise ValueError("No valid strategy parameter combinations were generated.")
    return params


def load_prediction_market_prices(
    csv_path: str | Path,
    *,
    timestamp_col: str = "timestamp",
    market_col: str = "market_id",
    price_col: str | None = None,
    yes_bid_col: str = "yes_bid",
    yes_ask_col: str = "yes_ask",
    venue_col: str = "venue",
    venue: str | None = None,
    market_id: str | None = None,
) -> pd.DataFrame:
    frame = pd.read_csv(csv_path)
    if timestamp_col not in frame.columns:
        raise ValueError(f"Missing timestamp column: {timestamp_col}")
    if market_col not in frame.columns:
        raise ValueError(f"Missing market column: {market_col}")

    if venue and venue_col in frame.columns:
        frame = frame[frame[venue_col].astype(str) == venue]
    if market_id:
        frame = frame[frame[market_col].astype(str) == market_id]
    if frame.empty:
        raise ValueError("History filter produced an empty dataset.")

    prices = _derive_price_series(
        frame=frame,
        price_col=price_col,
        yes_bid_col=yes_bid_col,
        yes_ask_col=yes_ask_col,
    )
    parsed_ts = pd.to_datetime(frame[timestamp_col], utc=True, errors="coerce")
    normalized = pd.DataFrame(
        {
            "timestamp": parsed_ts,
            "market_id": frame[market_col].astype(str),
            "price": prices,
        }
    )
    normalized = normalized.dropna(subset=["timestamp", "market_id", "price"])
    normalized = normalized.sort_values("timestamp").reset_index(drop=True)
    if normalized.empty:
        raise ValueError("No usable price observations were found after normalization.")
    return normalized


def to_price_panel(price_data: pd.DataFrame) -> pd.DataFrame:
    panel = (
        price_data.pivot_table(
            index="timestamp",
            columns="market_id",
            values="price",
            aggfunc="last",
        )
        .sort_index()
        .sort_index(axis=1)
    )
    panel.index = pd.to_datetime(panel.index, utc=True)
    return panel


def run_walk_forward_backtest(
    *,
    history_csv: str | Path,
    output_dir: str | Path,
    lookbacks: Iterable[int],
    entry_z_values: Iterable[float],
    exit_z_values: Iterable[float],
    max_holds: Iterable[int],
    train_size: int,
    test_size: int,
    step_size: int | None = None,
    bars_per_year: int = 365,
    fee_bps: float = 2.0,
    objective: str = "sharpe",
    timestamp_col: str = "timestamp",
    market_col: str = "market_id",
    price_col: str | None = None,
    yes_bid_col: str = "yes_bid",
    yes_ask_col: str = "yes_ask",
    venue_col: str = "venue",
    venue: str | None = None,
    market_id: str | None = None,
    heatmap_x: str = "lookback",
    heatmap_y: str = "entry_z",
    top_n: int = 5,
) -> dict[str, Any]:
    params = build_parameter_grid(
        lookbacks=lookbacks,
        entry_z_values=entry_z_values,
        exit_z_values=exit_z_values,
        max_holds=max_holds,
    )
    price_data = load_prediction_market_prices(
        history_csv,
        timestamp_col=timestamp_col,
        market_col=market_col,
        price_col=price_col,
        yes_bid_col=yes_bid_col,
        yes_ask_col=yes_ask_col,
        venue_col=venue_col,
        venue=venue,
        market_id=market_id,
    )
    panel = to_price_panel(price_data)

    walk_forward = WalkForwardBacktester(
        price_panel=panel,
        parameter_grid=params,
        train_size=train_size,
        test_size=test_size,
        step_size=step_size or test_size,
        bars_per_year=bars_per_year,
        fee_bps=fee_bps,
        objective=objective,
    )
    run = walk_forward.run()
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    fold_path = out_dir / "walk_forward_folds.csv"
    search_path = out_dir / "walk_forward_search_surface.csv"
    summary_path = out_dir / "walk_forward_summary.json"
    returns_path = out_dir / "walk_forward_oos_returns.csv"
    deployable_path = out_dir / "deployable_params.json"

    run.fold_results.to_csv(fold_path, index=False)
    run.search_results.to_csv(search_path, index=False)
    run.oos_returns.rename("oos_return").to_frame().to_csv(returns_path, index=True)

    deployable = build_deployable_parameter_sets(run.fold_results, top_n=top_n)
    with deployable_path.open("w", encoding="utf-8") as handle:
        json.dump(deployable, handle, indent=2)

    heatmaps = generate_heatmaps(
        search_results=run.search_results,
        fold_results=run.fold_results,
        output_dir=out_dir,
        x_param=heatmap_x,
        y_param=heatmap_y,
    )

    summary = {
        **run.summary,
        "input_rows": int(len(price_data)),
        "markets": int(price_data["market_id"].nunique()),
        "outputs": {
            "fold_results_csv": str(fold_path),
            "search_surface_csv": str(search_path),
            "oos_returns_csv": str(returns_path),
            "summary_json": str(summary_path),
            "deployable_params_json": str(deployable_path),
            "heatmaps": heatmaps,
        },
    }
    with summary_path.open("w", encoding="utf-8") as handle:
        json.dump(_to_builtin(summary), handle, indent=2)
    return _to_builtin(summary)


class WalkForwardBacktester:
    def __init__(
        self,
        *,
        price_panel: pd.DataFrame,
        parameter_grid: Iterable[StrategyParameters],
        train_size: int,
        test_size: int,
        step_size: int,
        bars_per_year: int,
        fee_bps: float,
        objective: str,
    ) -> None:
        if objective not in VALID_OBJECTIVES:
            raise ValueError(f"Unsupported objective: {objective}. Use one of {sorted(VALID_OBJECTIVES)}")
        if train_size < 2 or test_size < 1:
            raise ValueError("train_size must be >= 2 and test_size must be >= 1.")
        if step_size < 1:
            raise ValueError("step_size must be >= 1.")

        self.price_panel = price_panel.sort_index()
        self.parameter_grid = list(parameter_grid)
        self.train_size = int(train_size)
        self.test_size = int(test_size)
        self.step_size = int(step_size)
        self.bars_per_year = int(bars_per_year)
        self.fee_bps = float(fee_bps)
        self.objective = objective

    def run(self) -> WalkForwardRun:
        timestamps = self.price_panel.index
        fold_rows: list[dict[str, Any]] = []
        search_frames: list[pd.DataFrame] = []
        oos_segments: list[pd.Series] = []

        start = 0
        fold = 1
        while True:
            train_end = start + self.train_size
            test_end = train_end + self.test_size
            if test_end > len(timestamps):
                break

            train_panel = self.price_panel.iloc[start:train_end]
            if train_panel.empty:
                break

            best_params, best_is_metrics, search_df = self._optimize_fold(train_panel=train_panel, fold=fold)
            search_frames.append(search_df)

            warmup_bars = max(best_params.lookback + 2, 2)
            warmup_start = max(0, train_end - warmup_bars)
            oos_panel = self.price_panel.iloc[warmup_start:test_end]

            oos_returns_full, _ = run_panel_backtest(
                price_panel=oos_panel,
                params=best_params,
                fee_bps=self.fee_bps,
            )
            test_index = self.price_panel.index[train_end:test_end]
            oos_returns = oos_returns_full.reindex(test_index).fillna(0.0)
            oos_metrics = compute_performance_metrics(
                returns=oos_returns,
                bars_per_year=self.bars_per_year,
            )

            fold_row: dict[str, Any] = {
                "fold": fold,
                "train_start": timestamps[start].isoformat(),
                "train_end": timestamps[train_end - 1].isoformat(),
                "test_start": timestamps[train_end].isoformat(),
                "test_end": timestamps[test_end - 1].isoformat(),
                **best_params.as_dict(),
            }
            for key, value in best_is_metrics.items():
                fold_row[f"is_{key}"] = value
            for key, value in oos_metrics.items():
                fold_row[f"oos_{key}"] = value
            fold_rows.append(fold_row)
            oos_segments.append(oos_returns.rename(f"fold_{fold}"))

            start += self.step_size
            fold += 1

        if not fold_rows:
            raise ValueError(
                "No walk-forward folds were generated. Lower train/test sizes or provide more history."
            )

        fold_results = pd.DataFrame(fold_rows)
        search_results = (
            pd.concat(search_frames, ignore_index=True)
            if search_frames
            else pd.DataFrame(columns=["fold", *PARAMETER_COLUMNS, "objective_score"])
        )
        if oos_segments:
            combined = pd.concat(oos_segments).sort_index()
            oos_returns = combined.groupby(level=0).mean().sort_index()
        else:
            oos_returns = pd.Series(dtype=float)

        oos_metrics = compute_performance_metrics(returns=oos_returns, bars_per_year=self.bars_per_year)
        robustness_metrics = compute_robustness_metrics(fold_results)
        summary = {
            "fold_count": int(len(fold_results)),
            "objective": self.objective,
            "parameter_grid_size": int(len(self.parameter_grid)),
            "oos_performance": oos_metrics,
            "robustness": robustness_metrics,
        }
        return WalkForwardRun(
            summary=_to_builtin(summary),
            fold_results=fold_results,
            search_results=search_results,
            oos_returns=oos_returns,
        )

    def _optimize_fold(
        self,
        *,
        train_panel: pd.DataFrame,
        fold: int,
    ) -> tuple[StrategyParameters, dict[str, float], pd.DataFrame]:
        search_rows: list[dict[str, Any]] = []
        best_params: StrategyParameters | None = None
        best_metrics: dict[str, float] | None = None
        best_score = -np.inf

        for params in self.parameter_grid:
            returns, turnover = run_panel_backtest(
                price_panel=train_panel,
                params=params,
                fee_bps=self.fee_bps,
            )
            metrics = compute_performance_metrics(returns=returns, bars_per_year=self.bars_per_year)
            metrics["avg_turnover"] = float(turnover.mean()) if not turnover.empty else 0.0
            metrics["total_turnover"] = float(turnover.sum()) if not turnover.empty else 0.0

            score = float(metrics.get(self.objective, np.nan))
            if not np.isfinite(score):
                score = -np.inf

            search_rows.append(
                {
                    "fold": fold,
                    **params.as_dict(),
                    **metrics,
                    "objective_score": score,
                }
            )
            if score > best_score:
                best_score = score
                best_params = params
                best_metrics = metrics

        if best_params is None or best_metrics is None:
            fallback = self.parameter_grid[0]
            fallback_returns, fallback_turnover = run_panel_backtest(
                price_panel=train_panel,
                params=fallback,
                fee_bps=self.fee_bps,
            )
            best_params = fallback
            best_metrics = compute_performance_metrics(returns=fallback_returns, bars_per_year=self.bars_per_year)
            best_metrics["avg_turnover"] = float(fallback_turnover.mean()) if not fallback_turnover.empty else 0.0
            best_metrics["total_turnover"] = float(
                fallback_turnover.sum()
            ) if not fallback_turnover.empty else 0.0
        return best_params, best_metrics, pd.DataFrame(search_rows)


def run_panel_backtest(
    *,
    price_panel: pd.DataFrame,
    params: StrategyParameters,
    fee_bps: float,
) -> tuple[pd.Series, pd.Series]:
    if price_panel.empty:
        return pd.Series(dtype=float), pd.Series(dtype=float)

    market_returns: list[pd.Series] = []
    market_turnover: list[pd.Series] = []
    for market_id in price_panel.columns:
        simulated = simulate_mean_reversion(
            prices=price_panel[market_id],
            params=params,
            fee_bps=fee_bps,
        )
        if simulated.empty:
            continue
        market_returns.append(simulated["net_return"].rename(str(market_id)))
        market_turnover.append(simulated["turnover"].rename(str(market_id)))

    if not market_returns:
        empty = pd.Series(0.0, index=price_panel.index, dtype=float)
        return empty, empty

    returns_df = pd.concat(market_returns, axis=1).sort_index()
    turnover_df = pd.concat(market_turnover, axis=1).sort_index()

    portfolio_returns = returns_df.mean(axis=1, skipna=True).fillna(0.0)
    portfolio_turnover = turnover_df.mean(axis=1, skipna=True).fillna(0.0)
    return portfolio_returns, portfolio_turnover


def simulate_mean_reversion(
    *,
    prices: pd.Series,
    params: StrategyParameters,
    fee_bps: float,
) -> pd.DataFrame:
    series = prices.astype(float).ffill().dropna()
    if series.empty:
        return pd.DataFrame(columns=["price", "position", "turnover", "net_return"])

    rolling_mean = series.rolling(window=params.lookback, min_periods=params.lookback).mean()
    rolling_std = (
        series.rolling(window=params.lookback, min_periods=params.lookback).std(ddof=0).replace(0.0, np.nan)
    )
    zscore = ((series - rolling_mean) / rolling_std).replace([np.inf, -np.inf], np.nan)

    positions = np.zeros(len(series), dtype=float)
    hold_bars = 0
    z_values = zscore.to_numpy()

    for idx in range(1, len(series)):
        prev_pos = positions[idx - 1]
        z = z_values[idx]
        next_pos = prev_pos

        if prev_pos == 0.0:
            hold_bars = 0
            if np.isfinite(z):
                if z <= -params.entry_z:
                    next_pos = 1.0
                    hold_bars = 1
                elif z >= params.entry_z:
                    next_pos = -1.0
                    hold_bars = 1
        elif prev_pos > 0.0:
            hold_bars += 1
            if (np.isfinite(z) and z >= -params.exit_z) or hold_bars >= params.max_hold:
                next_pos = 0.0
                hold_bars = 0
        else:
            hold_bars += 1
            if (np.isfinite(z) and z <= params.exit_z) or hold_bars >= params.max_hold:
                next_pos = 0.0
                hold_bars = 0

        positions[idx] = next_pos

    position = pd.Series(positions, index=series.index, dtype=float, name="position")
    price_change = series.diff().fillna(0.0)
    turnover = position.diff().abs().fillna(position.abs())
    fees = turnover * (fee_bps / 10_000.0)
    pnl = position.shift(1).fillna(0.0) * price_change
    net_return = pnl - fees

    return pd.DataFrame(
        {
            "price": series,
            "zscore": zscore,
            "position": position,
            "turnover": turnover,
            "net_return": net_return,
        }
    )


def compute_performance_metrics(returns: pd.Series, *, bars_per_year: int) -> dict[str, float]:
    clean = returns.fillna(0.0).astype(float)
    if clean.empty:
        return {
            "total_return": 0.0,
            "annual_return": 0.0,
            "annual_volatility": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "max_drawdown": 0.0,
            "calmar": 0.0,
            "win_rate": 0.0,
            "periods": 0.0,
        }

    total_return = float(clean.sum())
    annual_return = float(clean.mean() * bars_per_year)
    annual_vol = float(clean.std(ddof=0) * np.sqrt(bars_per_year))
    sharpe = float(annual_return / annual_vol) if annual_vol > 0.0 else 0.0

    downside_std = float(clean[clean < 0.0].std(ddof=0))
    downside_vol = downside_std * np.sqrt(bars_per_year)
    sortino = float(annual_return / downside_vol) if downside_vol > 0.0 else 0.0

    equity_curve = clean.cumsum()
    drawdown = equity_curve - equity_curve.cummax()
    max_drawdown = float(drawdown.min()) if not drawdown.empty else 0.0
    calmar = float(annual_return / abs(max_drawdown)) if max_drawdown < 0.0 else 0.0

    active_periods = clean[clean != 0.0]
    win_rate = float((active_periods > 0.0).mean()) if not active_periods.empty else 0.0

    return {
        "total_return": total_return,
        "annual_return": annual_return,
        "annual_volatility": annual_vol,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown": max_drawdown,
        "calmar": calmar,
        "win_rate": win_rate,
        "periods": float(clean.shape[0]),
    }


def compute_robustness_metrics(fold_results: pd.DataFrame) -> dict[str, float]:
    if fold_results.empty:
        return {}

    param_key = fold_results[list(PARAMETER_COLUMNS)].apply(
        lambda row: json.dumps(_to_builtin(row.to_dict()), sort_keys=True),
        axis=1,
    )
    selection_dist = param_key.value_counts(normalize=True)
    top_selection_share = float(selection_dist.iloc[0]) if not selection_dist.empty else 0.0

    if len(selection_dist) > 1:
        entropy = float(-(selection_dist * np.log(selection_dist)).sum())
        max_entropy = float(np.log(len(selection_dist)))
        selection_stability = float(1.0 - (entropy / max_entropy))
    else:
        selection_stability = 1.0

    sharpe_decay = float((fold_results["is_sharpe"] - fold_results["oos_sharpe"]).mean())
    return {
        "positive_oos_fold_ratio": float((fold_results["oos_total_return"] > 0.0).mean()),
        "oos_sharpe_positive_ratio": float((fold_results["oos_sharpe"] > 0.0).mean()),
        "median_oos_sharpe": float(fold_results["oos_sharpe"].median()),
        "median_oos_return": float(fold_results["oos_total_return"].median()),
        "mean_is_to_oos_sharpe_decay": sharpe_decay,
        "top_selection_share": top_selection_share,
        "selection_stability": selection_stability,
        "unique_selected_parameter_sets": float(selection_dist.shape[0]),
    }


def build_deployable_parameter_sets(fold_results: pd.DataFrame, *, top_n: int) -> dict[str, Any]:
    if fold_results.empty:
        return {"champion_params": {}, "top_parameter_sets": []}

    grouped = (
        fold_results.groupby(list(PARAMETER_COLUMNS), dropna=False)
        .agg(
            selection_count=("fold", "count"),
            mean_oos_sharpe=("oos_sharpe", "mean"),
            median_oos_sharpe=("oos_sharpe", "median"),
            mean_oos_total_return=("oos_total_return", "mean"),
            mean_is_sharpe=("is_sharpe", "mean"),
        )
        .reset_index()
    )
    grouped["selection_rate"] = grouped["selection_count"] / float(len(fold_results))
    grouped = grouped.sort_values(
        ["selection_count", "mean_oos_sharpe", "mean_oos_total_return"],
        ascending=[False, False, False],
    )

    champion = _to_builtin(grouped.iloc[0][list(PARAMETER_COLUMNS)].to_dict())
    top_sets = _to_builtin(grouped.head(top_n).to_dict(orient="records"))
    return {
        "champion_params": champion,
        "top_parameter_sets": top_sets,
    }


def generate_heatmaps(
    *,
    search_results: pd.DataFrame,
    fold_results: pd.DataFrame,
    output_dir: Path,
    x_param: str,
    y_param: str,
) -> list[str]:
    heatmaps: list[str] = []
    is_path = output_dir / "heatmap_in_sample_sharpe.png"
    oos_path = output_dir / "heatmap_oos_sharpe.png"

    if save_performance_heatmap(
        source=search_results,
        x_col=x_param,
        y_col=y_param,
        value_col="sharpe",
        out_path=is_path,
        title=f"In-Sample Sharpe ({y_param} vs {x_param})",
    ):
        heatmaps.append(str(is_path))
    if save_performance_heatmap(
        source=fold_results,
        x_col=x_param,
        y_col=y_param,
        value_col="oos_sharpe",
        out_path=oos_path,
        title=f"OOS Sharpe ({y_param} vs {x_param})",
    ):
        heatmaps.append(str(oos_path))
    return heatmaps


def save_performance_heatmap(
    *,
    source: pd.DataFrame,
    x_col: str,
    y_col: str,
    value_col: str,
    out_path: Path,
    title: str,
) -> bool:
    required = {x_col, y_col, value_col}
    if source.empty or not required.issubset(source.columns):
        return False

    table = source.pivot_table(index=y_col, columns=x_col, values=value_col, aggfunc="mean")
    if table.empty:
        return False

    table = table.sort_index().sort_index(axis=1)
    matrix = table.to_numpy(dtype=float)
    fig_width = max(6.0, 1.1 * len(table.columns))
    fig_height = max(4.0, 0.9 * len(table.index))
    fig, ax = plt.subplots(figsize=(fig_width, fig_height))

    image = ax.imshow(matrix, cmap="RdYlGn", aspect="auto")
    ax.set_title(title)
    ax.set_xlabel(x_col)
    ax.set_ylabel(y_col)
    ax.set_xticks(np.arange(len(table.columns)))
    ax.set_yticks(np.arange(len(table.index)))
    ax.set_xticklabels([str(value) for value in table.columns], rotation=45, ha="right")
    ax.set_yticklabels([str(value) for value in table.index])

    if matrix.size <= 100:
        for row in range(matrix.shape[0]):
            for col in range(matrix.shape[1]):
                value = matrix[row, col]
                if np.isnan(value):
                    continue
                ax.text(col, row, f"{value:.2f}", ha="center", va="center", fontsize=8)

    fig.colorbar(image, ax=ax, label=value_col)
    fig.tight_layout()
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return True


def _derive_price_series(
    *,
    frame: pd.DataFrame,
    price_col: str | None,
    yes_bid_col: str,
    yes_ask_col: str,
) -> pd.Series:
    if price_col and price_col in frame.columns:
        return pd.to_numeric(frame[price_col], errors="coerce")
    if yes_bid_col in frame.columns and yes_ask_col in frame.columns:
        yes_bid = pd.to_numeric(frame[yes_bid_col], errors="coerce")
        yes_ask = pd.to_numeric(frame[yes_ask_col], errors="coerce")
        return (yes_bid + yes_ask) / 2.0

    fallback_cols = ("price", "close", "last")
    for candidate in fallback_cols:
        if candidate in frame.columns:
            return pd.to_numeric(frame[candidate], errors="coerce")
    raise ValueError(
        "Unable to infer a price column. Provide --price-col or yes bid/ask columns."
    )


def _to_builtin(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _to_builtin(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_to_builtin(item) for item in value]
    if isinstance(value, tuple):
        return [_to_builtin(item) for item in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and (np.isnan(value) or np.isinf(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    return value
