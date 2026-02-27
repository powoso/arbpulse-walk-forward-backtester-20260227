# ArbPulse Studio Dashboard

Frontend UI for this project.

## Modes

- `Live Deck`: real-time style scanner, signal queue, risk controls, and operational telemetry
- `Semantic Lab`: loads semantic analyzer outputs and displays ranked trades, relationship matrix, clusters, and backtest quality

## Run on macOS

```bash
cd /Volumes/ExternalSSD/Codex
./dashboard/run-macos.sh
```

Open [http://localhost:5173](http://localhost:5173)

Stop server with `Ctrl+C`.

## Manual run

```bash
cd /Volumes/ExternalSSD/Codex/dashboard
python3 -m http.server 5173
```

## Semantic Lab file inputs

Use JSON files created by:

```bash
python3 -m arb_bot semantic-analyze --output-dir ./logs/semantic --history data/sample_history.csv --top-n 20
```

Load these files in the UI:

- `candidate_trades.json` (required)
- `relationships.json`
- `clusters.json`
- `markets.json`
- `backtest.json`
