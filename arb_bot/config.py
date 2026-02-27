from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]

try:
    import yaml  # type: ignore[import-untyped]
except ModuleNotFoundError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]


@dataclass(slots=True)
class RateLimitConfig:
    max_requests: int = 10
    per_seconds: float = 1.0


@dataclass(slots=True)
class ScannerVenueConfig:
    enabled: bool = False
    ws_url: str = ""
    parser: str = "generic"
    subscribe: list[dict[str, Any] | str] = field(default_factory=list)
    market_aliases: dict[str, str] = field(default_factory=dict)
    tick_size: float = 0.01
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)


@dataclass(slots=True)
class ScannerConfig:
    enabled: bool = False
    queue_size: int = 5000
    top_n: int = 10
    min_expected_value: float = 0.0
    momentum_window_s: float = 120.0
    liquidity_target_contracts: int = 150
    taker_fee_bps: float = 25.0
    signal_cooldown_s: float = 5.0
    reconnect_initial_backoff_s: float = 1.0
    reconnect_max_backoff_s: float = 30.0
    redis_url: str = "redis://localhost:6379/0"
    redis_tick_stream: str = "prediction:ticks"
    redis_signal_stream: str = "prediction:signals"
    redis_maxlen: int = 50_000
    webhook_url: str = ""
    webhook_timeout_s: float = 5.0
    webhook_retries: int = 3
    webhook_backoff_s: float = 0.5
    webhook_rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    auto_trade: bool = False
    trade_rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    venues: dict[str, ScannerVenueConfig] = field(default_factory=dict)


@dataclass(slots=True)
class MarketConfig:
    market_id: str
    yes_token_id: str | None = None
    no_token_id: str | None = None


@dataclass(slots=True)
class VenueConfig:
    enabled: bool = False
    public_base_url: str = ""
    private_base_url: str = ""
    quote_mode: str = "single_book"
    orderbook_endpoint: str = "/book"
    orderbook_endpoint_template: str = "/markets/{market_id}/orderbook"
    execution_endpoint: str = "/orders"
    api_key_env: str | None = None
    api_secret_env: str | None = None
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    markets: list[MarketConfig] = field(default_factory=list)


@dataclass(slots=True)
class BotConfig:
    poll_interval_ms: int = 1000
    min_net_edge_bps: float = 15.0
    min_liquidity_contracts: int = 1
    max_capital_per_trade: float = 100.0
    max_total_exposure: float = 1000.0
    max_open_positions: int = 50
    max_position_contracts: int = 50
    max_daily_loss: float = 500.0
    taker_fee_bps: float = 25.0
    short_margin_per_contract: float = 1.0
    paper_slippage_bps: float = 5.0
    request_timeout_s: float = 10.0
    retry_attempts: int = 3
    retry_backoff_s: float = 0.35
    log_dir: str = "./logs"
    starting_cash: float = 10000.0
    min_trade_interval_ms: int = 250


@dataclass(slots=True)
class Settings:
    bot: BotConfig = field(default_factory=BotConfig)
    venues: dict[str, VenueConfig] = field(default_factory=dict)
    scanner: ScannerConfig = field(default_factory=ScannerConfig)


def _as_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_market(market: Any) -> MarketConfig:
    if isinstance(market, str):
        return MarketConfig(market_id=market)
    if isinstance(market, dict):
        return MarketConfig(
            market_id=str(market.get("market_id", "")),
            yes_token_id=market.get("yes_token_id"),
            no_token_id=market.get("no_token_id"),
        )
    raise ValueError(f"Unsupported market config: {market!r}")


def _parse_rate_limit(data: dict[str, Any] | None) -> RateLimitConfig:
    if not data:
        return RateLimitConfig()
    return RateLimitConfig(
        max_requests=_as_int(data.get("max_requests"), 10),
        per_seconds=_as_float(data.get("per_seconds"), 1.0),
    )


def _parse_venue(data: dict[str, Any]) -> VenueConfig:
    markets = [_parse_market(m) for m in data.get("markets", [])]
    return VenueConfig(
        enabled=bool(data.get("enabled", False)),
        public_base_url=str(data.get("public_base_url", "")),
        private_base_url=str(data.get("private_base_url", "")),
        quote_mode=str(data.get("quote_mode", "single_book")),
        orderbook_endpoint=str(data.get("orderbook_endpoint", "/book")),
        orderbook_endpoint_template=str(
            data.get("orderbook_endpoint_template", "/markets/{market_id}/orderbook")
        ),
        execution_endpoint=str(data.get("execution_endpoint", "/orders")),
        api_key_env=data.get("api_key_env"),
        api_secret_env=data.get("api_secret_env"),
        rate_limit=_parse_rate_limit(data.get("rate_limit")),
        markets=markets,
    )


def _parse_scanner_venue(data: dict[str, Any]) -> ScannerVenueConfig:
    raw_subscribe = data.get("subscribe", [])
    subscribe: list[dict[str, Any] | str] = []
    if isinstance(raw_subscribe, list):
        for entry in raw_subscribe:
            if isinstance(entry, (dict, str)):
                subscribe.append(entry)
    elif isinstance(raw_subscribe, (dict, str)):
        subscribe.append(raw_subscribe)

    market_aliases = data.get("market_aliases", {}) or {}
    aliases = {
        str(source): str(target)
        for source, target in market_aliases.items()
        if target is not None
    } if isinstance(market_aliases, dict) else {}

    return ScannerVenueConfig(
        enabled=bool(data.get("enabled", False)),
        ws_url=str(data.get("ws_url", "")),
        parser=str(data.get("parser", "generic")),
        subscribe=subscribe,
        market_aliases=aliases,
        tick_size=max(0.0001, _as_float(data.get("tick_size"), 0.01)),
        rate_limit=_parse_rate_limit(data.get("rate_limit")),
    )


def _parse_scanner(data: dict[str, Any]) -> ScannerConfig:
    venues_raw = data.get("venues", {}) or {}
    venues = {
        name: _parse_scanner_venue(venue_data)
        for name, venue_data in venues_raw.items()
        if isinstance(venue_data, dict)
    } if isinstance(venues_raw, dict) else {}

    return ScannerConfig(
        enabled=bool(data.get("enabled", False)),
        queue_size=max(100, _as_int(data.get("queue_size"), 5000)),
        top_n=max(1, _as_int(data.get("top_n"), 10)),
        min_expected_value=_as_float(data.get("min_expected_value"), 0.0),
        momentum_window_s=max(5.0, _as_float(data.get("momentum_window_s"), 120.0)),
        liquidity_target_contracts=max(1, _as_int(data.get("liquidity_target_contracts"), 150)),
        taker_fee_bps=max(0.0, _as_float(data.get("taker_fee_bps"), 25.0)),
        signal_cooldown_s=max(0.0, _as_float(data.get("signal_cooldown_s"), 5.0)),
        reconnect_initial_backoff_s=max(0.1, _as_float(data.get("reconnect_initial_backoff_s"), 1.0)),
        reconnect_max_backoff_s=max(
            0.5,
            _as_float(data.get("reconnect_max_backoff_s"), 30.0),
        ),
        redis_url=str(data.get("redis_url", "redis://localhost:6379/0")),
        redis_tick_stream=str(data.get("redis_tick_stream", "prediction:ticks")),
        redis_signal_stream=str(data.get("redis_signal_stream", "prediction:signals")),
        redis_maxlen=max(1_000, _as_int(data.get("redis_maxlen"), 50_000)),
        webhook_url=str(data.get("webhook_url", "")),
        webhook_timeout_s=max(0.1, _as_float(data.get("webhook_timeout_s"), 5.0)),
        webhook_retries=max(1, _as_int(data.get("webhook_retries"), 3)),
        webhook_backoff_s=max(0.0, _as_float(data.get("webhook_backoff_s"), 0.5)),
        webhook_rate_limit=_parse_rate_limit(data.get("webhook_rate_limit")),
        auto_trade=bool(data.get("auto_trade", False)),
        trade_rate_limit=_parse_rate_limit(data.get("trade_rate_limit")),
        venues=venues,
    )


def _parse_bot(data: dict[str, Any]) -> BotConfig:
    return BotConfig(
        poll_interval_ms=_as_int(data.get("poll_interval_ms"), 1000),
        min_net_edge_bps=_as_float(data.get("min_net_edge_bps"), 15.0),
        min_liquidity_contracts=_as_int(data.get("min_liquidity_contracts"), 1),
        max_capital_per_trade=_as_float(data.get("max_capital_per_trade"), 100.0),
        max_total_exposure=_as_float(data.get("max_total_exposure"), 1000.0),
        max_open_positions=_as_int(data.get("max_open_positions"), 50),
        max_position_contracts=_as_int(data.get("max_position_contracts"), 50),
        max_daily_loss=_as_float(data.get("max_daily_loss"), 500.0),
        taker_fee_bps=_as_float(data.get("taker_fee_bps"), 25.0),
        short_margin_per_contract=_as_float(data.get("short_margin_per_contract"), 1.0),
        paper_slippage_bps=_as_float(data.get("paper_slippage_bps"), 5.0),
        request_timeout_s=_as_float(data.get("request_timeout_s"), 10.0),
        retry_attempts=_as_int(data.get("retry_attempts"), 3),
        retry_backoff_s=_as_float(data.get("retry_backoff_s"), 0.35),
        log_dir=str(data.get("log_dir", "./logs")),
        starting_cash=_as_float(data.get("starting_cash"), 10000.0),
        min_trade_interval_ms=_as_int(data.get("min_trade_interval_ms"), 250),
    )


def load_config(path: str | Path) -> Settings:
    cfg_path = Path(path)
    raw = _read_config(cfg_path)
    bot_cfg = _parse_bot(raw.get("bot", {}))
    venues_cfg = {
        name: _parse_venue(venue_data)
        for name, venue_data in (raw.get("venues", {}) or {}).items()
    }
    scanner_cfg = _parse_scanner(raw.get("scanner", {}) or {})
    return Settings(bot=bot_cfg, venues=venues_cfg, scanner=scanner_cfg)


def _read_config(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")

    if suffix in {".toml"}:
        if tomllib is None:
            raise RuntimeError("TOML config requires Python 3.11+")
        parsed = tomllib.loads(text)
        return parsed if isinstance(parsed, dict) else {}

    if suffix in {".json"}:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}

    if suffix in {".yaml", ".yml"}:
        if yaml is None:
            raise RuntimeError(
                "YAML config requires PyYAML. Use TOML/JSON config or install PyYAML."
            )
        parsed = yaml.safe_load(text) or {}
        return parsed if isinstance(parsed, dict) else {}

    # Auto-detect fallback for unknown extension.
    if tomllib is not None:
        try:
            parsed = tomllib.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except Exception:  # noqa: BLE001
            pass
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    if yaml is not None:
        parsed = yaml.safe_load(text) or {}
        if isinstance(parsed, dict):
            return parsed
    raise RuntimeError(f"Unsupported config format: {path}")
