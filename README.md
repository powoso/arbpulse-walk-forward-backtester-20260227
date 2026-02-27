# Prediction Market Arbitrage + Semantic Analyzer (Polymarket + Kalshi)

Python toolkit for prediction-market research and execution:

- Live quote polling for Polymarket and Kalshi
- Binary arbitrage detection and paper/live execution paths
- Historical backtesting for quote-driven strategies
- Real-time scanner with EV-based signal ranking
- Semantic analyzer that clusters market text, detects relationship constraints, backtests relationship logic, and ranks candidate trades
- Browser dashboard with two UX modes: `Live Deck` and `Semantic Lab`

## macOS Install (from scratch)

### 1. Prerequisites

```bash
xcode-select --install
```

Install Python 3.11+ (via Homebrew):

```bash
brew install python
```

### 2. Clone + setup

```bash
git clone <your-repo-url> Codex
cd Codex
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Run dashboard UI

```bash
./dashboard/run-macos.sh
```

Open [http://localhost:5173](http://localhost:5173)

## Dashboard UX

The dashboard has two modes:

- `Live Deck`: simulated real-time market scanner surface, signal queue, risk controls, pipeline state, and rolling backtest snapshot
- `Semantic Lab`: import semantic analyzer JSON outputs and inspect candidate trades, relationships, clusters, and backtest quality

To use `Semantic Lab` with real pipeline outputs, run the analyzer first (below), then load files from `logs/semantic/`.

## Semantic Analyzer Pipeline

Generate semantic outputs:

```bash
python3 -m arb_bot semantic-analyze \
  --output-dir ./logs/semantic \
  --history data/sample_history.csv \
  --polymarket-limit 200 \
  --kalshi-limit 200 \
  --embedding-model sentence-transformers/all-MiniLM-L6-v2 \
  --top-n 20
```

Optional LLM classification pass:

```bash
export OPENAI_API_KEY=...
python3 -m arb_bot semantic-analyze \
  --llm-model gpt-4o-mini \
  --llm-api-key-env OPENAI_API_KEY
```

Pipeline outputs:

- `logs/semantic/markets.json`
- `logs/semantic/clusters.json`
- `logs/semantic/relationships.json`
- `logs/semantic/backtest.json` (if `--history` used)
- `logs/semantic/candidate_trades.json`

## Trading + Scanner Commands

Copy config template:

```bash
cp config.example.toml config.toml
```

Run live (paper mode default):

```bash
python3 -m arb_bot live --config config.toml
```

Run live for limited time:

```bash
python3 -m arb_bot live --config config.toml --run-seconds 120
```

Enable live execution:

```bash
python3 -m arb_bot live --config config.toml --live-execution
```

Backtest quote history:

```bash
python3 -m arb_bot backtest --config config.toml --history data/history.csv
```

Walk-forward strategy backtest (parameter optimization + OOS evaluation):

```bash
python3 -m arb_bot walk-forward-backtest \
  --history data/history.csv \
  --output-dir ./logs/walk_forward \
  --train-size 252 \
  --test-size 63 \
  --step-size 63 \
  --lookbacks 20,40,60 \
  --entry-z-values 1.0,1.5,2.0 \
  --exit-z-values 0.25,0.5,1.0 \
  --max-holds 10,20,40
```

Outputs:

- `logs/walk_forward/walk_forward_summary.json`
- `logs/walk_forward/walk_forward_folds.csv`
- `logs/walk_forward/walk_forward_search_surface.csv`
- `logs/walk_forward/walk_forward_oos_returns.csv`
- `logs/walk_forward/deployable_params.json`
- `logs/walk_forward/heatmap_in_sample_sharpe.png`
- `logs/walk_forward/heatmap_oos_sharpe.png`

Run scanner mode:

```bash
python3 -m arb_bot scan --config config.toml
```

## Notes

- Live execution should remain disabled until your private API endpoints/auth are validated.
- Venue APIs evolve; endpoint templates and parsing are configurable.
- YAML config support requires `PyYAML`.
