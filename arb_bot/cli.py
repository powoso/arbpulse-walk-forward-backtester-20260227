from __future__ import annotations

import argparse
import asyncio
import json
import logging
from pathlib import Path

from arb_bot.backtester import Backtester
from arb_bot.config import Settings, load_config
from arb_bot.connectors import KalshiConnector, PolymarketConnector
from arb_bot.engine import ArbitrageEngine
from arb_bot.logging_utils import setup_logging
from arb_bot.performance import PerformanceTracker
from arb_bot.realtime import RealtimeMarketScanner
from arb_bot.risk import RiskManager
from arb_bot.semantic_analyzer import run_semantic_pipeline

LOGGER = logging.getLogger(__name__)


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()

    if args.command == "semantic-analyze":
        setup_logging(str(args.output_dir))
        summary = run_semantic_pipeline(
            output_dir=args.output_dir,
            metadata_json=args.metadata_json,
            history_csv=args.history,
            polymarket_limit=args.polymarket_limit,
            kalshi_limit=args.kalshi_limit,
            embedding_model=args.embedding_model,
            min_similarity=args.min_similarity,
            top_neighbors=args.top_neighbors,
            max_clusters=args.max_clusters,
            llm_model=args.llm_model,
            llm_api_key_env=args.llm_api_key_env,
            llm_base_url=args.llm_base_url,
            llm_max_pairs=args.llm_max_pairs,
            entry_threshold=args.entry_threshold,
            exit_threshold=args.exit_threshold,
            max_hold_events=args.max_hold_events,
            fee_bps=args.fee_bps,
            top_n=args.top_n,
        )
        LOGGER.info("Semantic pipeline summary: %s", json.dumps(summary))
        return

    if args.command == "walk-forward-backtest":
        setup_logging(str(args.output_dir))
        summary = _run_walk_forward_backtest(args)
        LOGGER.info("Walk-forward backtest summary: %s", json.dumps(summary))
        return

    settings = load_config(args.config)
    setup_logging(settings.bot.log_dir)

    if args.command == "live":
        asyncio.run(_run_live(args, settings))
        return
    if args.command == "backtest":
        asyncio.run(_run_backtest(args, settings))
        return
    if args.command == "scan":
        asyncio.run(_run_scan(args, settings))
        return
    raise RuntimeError(f"Unsupported command: {args.command}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Prediction market arbitrage bot")
    subparsers = parser.add_subparsers(dest="command", required=True)

    live = subparsers.add_parser("live", help="Run live quote streaming + execution")
    live.add_argument("--config", required=True, type=Path)
    live.add_argument(
        "--live-execution",
        action="store_true",
        help="Enable live order placement via configured private APIs",
    )
    live.add_argument(
        "--run-seconds",
        type=float,
        default=None,
        help="Optional runtime limit for live mode",
    )

    backtest = subparsers.add_parser("backtest", help="Run backtest using historical CSV quotes")
    backtest.add_argument("--config", required=True, type=Path)
    backtest.add_argument("--history", required=True, type=Path)
    backtest.add_argument("--log-dir", default="./logs/backtest", type=Path)

    scan = subparsers.add_parser(
        "scan",
        help="Run real-time market scanner (WebSockets + Redis stream + signal ranking)",
    )
    scan.add_argument("--config", required=True, type=Path)
    scan.add_argument(
        "--run-seconds",
        type=float,
        default=None,
        help="Optional runtime limit for scanner mode",
    )

    semantic = subparsers.add_parser(
        "semantic-analyze",
        help="Scrape market metadata, infer relationships, backtest pair logic, and rank candidate trades",
    )
    semantic.add_argument(
        "--metadata-json",
        type=Path,
        default=None,
        help="Optional JSON file of market metadata to use instead of live scraping",
    )
    semantic.add_argument(
        "--history",
        type=Path,
        default=None,
        help="Optional historical quote CSV for relationship strategy backtests",
    )
    semantic.add_argument(
        "--output-dir",
        type=Path,
        default=Path("./logs/semantic"),
        help="Directory to store semantic pipeline outputs",
    )
    semantic.add_argument("--polymarket-limit", type=int, default=250)
    semantic.add_argument("--kalshi-limit", type=int, default=250)
    semantic.add_argument(
        "--embedding-model",
        type=str,
        default="sentence-transformers/all-MiniLM-L6-v2",
    )
    semantic.add_argument("--min-similarity", type=float, default=0.62)
    semantic.add_argument("--top-neighbors", type=int, default=6)
    semantic.add_argument("--max-clusters", type=int, default=12)
    semantic.add_argument(
        "--llm-model",
        type=str,
        default="",
        help="Optional LLM model for pairwise relationship classification (e.g. gpt-4o-mini)",
    )
    semantic.add_argument(
        "--llm-api-key-env",
        type=str,
        default="OPENAI_API_KEY",
        help="Environment variable containing the LLM API key",
    )
    semantic.add_argument(
        "--llm-base-url",
        type=str,
        default="https://api.openai.com/v1/chat/completions",
        help="Base URL for chat completion API",
    )
    semantic.add_argument("--llm-max-pairs", type=int, default=60)
    semantic.add_argument("--entry-threshold", type=float, default=0.06)
    semantic.add_argument("--exit-threshold", type=float, default=0.015)
    semantic.add_argument("--max-hold-events", type=int, default=120)
    semantic.add_argument("--fee-bps", type=float, default=25.0)
    semantic.add_argument("--top-n", type=int, default=20)

    walk_forward = subparsers.add_parser(
        "walk-forward-backtest",
        help="Run walk-forward optimization on historical prediction-market prices",
    )
    walk_forward.add_argument("--history", required=True, type=Path)
    walk_forward.add_argument(
        "--output-dir",
        type=Path,
        default=Path("./logs/walk_forward"),
    )
    walk_forward.add_argument("--timestamp-col", type=str, default="timestamp")
    walk_forward.add_argument("--market-col", type=str, default="market_id")
    walk_forward.add_argument(
        "--price-col",
        type=str,
        default="",
        help="Direct price column; if omitted, midpoint(yes_bid, yes_ask) is used when available",
    )
    walk_forward.add_argument("--yes-bid-col", type=str, default="yes_bid")
    walk_forward.add_argument("--yes-ask-col", type=str, default="yes_ask")
    walk_forward.add_argument("--venue-col", type=str, default="venue")
    walk_forward.add_argument("--venue", type=str, default="")
    walk_forward.add_argument("--market-id", type=str, default="")
    walk_forward.add_argument("--train-size", type=int, default=252)
    walk_forward.add_argument("--test-size", type=int, default=63)
    walk_forward.add_argument("--step-size", type=int, default=63)
    walk_forward.add_argument("--bars-per-year", type=int, default=365)
    walk_forward.add_argument("--fee-bps", type=float, default=2.0)
    walk_forward.add_argument("--lookbacks", type=str, default="20,40,60")
    walk_forward.add_argument("--entry-z-values", type=str, default="1.0,1.5,2.0")
    walk_forward.add_argument("--exit-z-values", type=str, default="0.25,0.5,1.0")
    walk_forward.add_argument("--max-holds", type=str, default="10,20,40")
    walk_forward.add_argument(
        "--objective",
        type=str,
        default="sharpe",
        choices=["sharpe", "annual_return", "calmar"],
    )
    walk_forward.add_argument(
        "--heatmap-x",
        type=str,
        default="lookback",
        choices=["lookback", "entry_z", "exit_z", "max_hold"],
    )
    walk_forward.add_argument(
        "--heatmap-y",
        type=str,
        default="entry_z",
        choices=["lookback", "entry_z", "exit_z", "max_hold"],
    )
    walk_forward.add_argument("--top-n", type=int, default=5)
    return parser


async def _run_live(args: argparse.Namespace, settings: Settings) -> None:
    connectors = []
    for venue_name, venue_cfg in settings.venues.items():
        if not venue_cfg.enabled:
            continue
        if venue_name == "polymarket":
            connectors.append(PolymarketConnector(venue_cfg, settings.bot))
        elif venue_name == "kalshi":
            connectors.append(KalshiConnector(venue_cfg, settings.bot))
        else:
            LOGGER.warning("Skipping unsupported venue config: %s", venue_name)

    risk = RiskManager(settings.bot)
    performance = PerformanceTracker(settings.bot.log_dir)
    engine = ArbitrageEngine(
        bot_cfg=settings.bot,
        connectors=connectors,
        risk=risk,
        performance=performance,
        paper_mode=not args.live_execution,
        settle_immediately=False,
    )
    await engine.run_live(run_seconds=args.run_seconds)
    LOGGER.info("Final summary: %s", json.dumps(performance.summary()))


async def _run_backtest(args: argparse.Namespace, settings: Settings) -> None:
    backtester = Backtester(
        bot_cfg=settings.bot,
        history_csv=args.history,
        log_dir=str(args.log_dir),
    )
    summary = await backtester.run()
    LOGGER.info("Backtest summary: %s", json.dumps(summary))


async def _run_scan(args: argparse.Namespace, settings: Settings) -> None:
    if not settings.scanner.enabled:
        LOGGER.warning("scanner.enabled=false in config; running anyway because scan command was requested")

    scanner = RealtimeMarketScanner(
        scanner_cfg=settings.scanner,
        alert_callback=lambda signal: LOGGER.info(
            "signal market=%s ev=%.6f arb_score=%.2f momentum_bps=%.2f imbalance=%.3f",
            signal.market_id,
            signal.expected_value,
            signal.arbitrage_score,
            signal.momentum_bps,
            signal.liquidity_imbalance,
        ),
    )
    await scanner.run(run_seconds=args.run_seconds)


def _run_walk_forward_backtest(args: argparse.Namespace) -> dict[str, object]:
    from arb_bot.walk_forward_backtester import run_walk_forward_backtest

    lookbacks = _parse_int_list(args.lookbacks)
    entry_z_values = _parse_float_list(args.entry_z_values)
    exit_z_values = _parse_float_list(args.exit_z_values)
    max_holds = _parse_int_list(args.max_holds)
    return run_walk_forward_backtest(
        history_csv=args.history,
        output_dir=args.output_dir,
        lookbacks=lookbacks,
        entry_z_values=entry_z_values,
        exit_z_values=exit_z_values,
        max_holds=max_holds,
        train_size=args.train_size,
        test_size=args.test_size,
        step_size=args.step_size,
        bars_per_year=args.bars_per_year,
        fee_bps=args.fee_bps,
        objective=args.objective,
        timestamp_col=args.timestamp_col,
        market_col=args.market_col,
        price_col=args.price_col or None,
        yes_bid_col=args.yes_bid_col,
        yes_ask_col=args.yes_ask_col,
        venue_col=args.venue_col,
        venue=args.venue or None,
        market_id=args.market_id or None,
        heatmap_x=args.heatmap_x,
        heatmap_y=args.heatmap_y,
        top_n=args.top_n,
    )


def _parse_int_list(raw: str) -> list[int]:
    values = [item.strip() for item in raw.split(",") if item.strip()]
    if not values:
        raise ValueError("Expected a non-empty comma-separated integer list.")
    return [int(item) for item in values]


def _parse_float_list(raw: str) -> list[float]:
    values = [item.strip() for item in raw.split(",") if item.strip()]
    if not values:
        raise ValueError("Expected a non-empty comma-separated float list.")
    return [float(item) for item in values]


if __name__ == "__main__":
    main()
