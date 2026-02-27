const liveMarkets = [
  {
    id: "US-PRES-2028",
    venue: "Polymarket",
    name: "US President 2028",
    yesAsk: 0.43,
    yesBid: 0.42,
    noAsk: 0.56,
    noBid: 0.55,
    liquidity: 1680,
    momentum: 34.5,
  },
  {
    id: "FED-RATE-MAY",
    venue: "Kalshi",
    name: "Fed Hike by May",
    yesAsk: 0.36,
    yesBid: 0.35,
    noAsk: 0.63,
    noBid: 0.62,
    liquidity: 980,
    momentum: 20.2,
  },
  {
    id: "BTC-120K-DEC",
    venue: "Polymarket",
    name: "BTC > 120k by Dec",
    yesAsk: 0.29,
    yesBid: 0.28,
    noAsk: 0.7,
    noBid: 0.69,
    liquidity: 2360,
    momentum: 61.7,
  },
  {
    id: "CPI-HOT-NEXT",
    venue: "Kalshi",
    name: "CPI > 3.5% Next Print",
    yesAsk: 0.41,
    yesBid: 0.4,
    noAsk: 0.58,
    noBid: 0.57,
    liquidity: 760,
    momentum: -9.2,
  },
  {
    id: "ETH-ETF-Q3",
    venue: "Polymarket",
    name: "New ETH ETF by Q3",
    yesAsk: 0.54,
    yesBid: 0.53,
    noAsk: 0.45,
    noBid: 0.44,
    liquidity: 840,
    momentum: 14.8,
  },
  {
    id: "GDP-RECESSION",
    venue: "Kalshi",
    name: "US Recession This Year",
    yesAsk: 0.38,
    yesBid: 0.37,
    noAsk: 0.61,
    noBid: 0.6,
    liquidity: 1260,
    momentum: -16.4,
  },
];

const semanticDemo = {
  markets: [
    {
      market_id: "US-PRES-2028-DEM",
      question: "Will the Democratic nominee win the 2028 US Presidential election?",
      venue: "polymarket",
    },
    {
      market_id: "US-PRES-2028-REP",
      question: "Will the Republican nominee win the 2028 US Presidential election?",
      venue: "polymarket",
    },
    {
      market_id: "FED-HIKE-JUNE",
      question: "Will the Federal Reserve raise rates by June?",
      venue: "kalshi",
    },
    {
      market_id: "FED-HIKE-SEP",
      question: "Will the Federal Reserve raise rates by September?",
      venue: "kalshi",
    },
  ],
  clusters: [
    {
      cluster_id: 0,
      size: 2,
      top_terms: ["presidential", "election", "nominee", "democratic", "republican"],
      sample_markets: [
        { market_id: "US-PRES-2028-DEM", question: "Will the Democratic nominee win the 2028 US Presidential election?" },
        { market_id: "US-PRES-2028-REP", question: "Will the Republican nominee win the 2028 US Presidential election?" },
      ],
    },
    {
      cluster_id: 1,
      size: 2,
      top_terms: ["federal", "reserve", "raise", "rates", "june", "september"],
      sample_markets: [
        { market_id: "FED-HIKE-JUNE", question: "Will the Federal Reserve raise rates by June?" },
        { market_id: "FED-HIKE-SEP", question: "Will the Federal Reserve raise rates by September?" },
      ],
    },
  ],
  relationships: [
    {
      market_a_id: "US-PRES-2028-DEM",
      market_b_id: "US-PRES-2028-REP",
      relation_type: "mutual_exclusive",
      semantic_similarity: 0.88,
      confidence: 0.89,
      source: "heuristic",
      rationale: "Different winner candidates for the same election imply exclusivity.",
    },
    {
      market_a_id: "FED-HIKE-JUNE",
      market_b_id: "FED-HIKE-SEP",
      relation_type: "implication_a_to_b",
      semantic_similarity: 0.84,
      confidence: 0.83,
      source: "llm",
      rationale: "A June hike implies at least one hike by September.",
    },
    {
      market_a_id: "US-PRES-2028-DEM",
      market_b_id: "US-PRES-2028-REP",
      relation_type: "semantic_correlation",
      semantic_similarity: 0.88,
      confidence: 0.66,
      source: "heuristic",
      rationale: "Both markets reference the same election event.",
    },
  ],
  candidateTrades: [
    {
      relation_key: "US-PRES-2028-DEM|US-PRES-2028-REP|mutual_exclusive",
      relation_type: "mutual_exclusive",
      score: 0.184,
      edge: 0.121,
      confidence: 0.89,
      semantic_similarity: 0.88,
      market_a_question: "Will the Democratic nominee win the 2028 US Presidential election?",
      market_b_question: "Will the Republican nominee win the 2028 US Presidential election?",
      market_a_price: 0.57,
      market_b_price: 0.55,
      suggested_legs: [
        "SHORT YES: Will the Democratic nominee win the 2028 US Presidential election? [US-PRES-2028-DEM]",
        "SHORT YES: Will the Republican nominee win the 2028 US Presidential election? [US-PRES-2028-REP]",
      ],
      rationale: "Mutually exclusive winners with summed prices above 1.0.",
      backtest_trades: 84,
      backtest_win_rate: 0.68,
      backtest_total_pnl: 2.71,
    },
    {
      relation_key: "FED-HIKE-JUNE|FED-HIKE-SEP|implication_a_to_b",
      relation_type: "implication_a_to_b",
      score: 0.136,
      edge: 0.089,
      confidence: 0.83,
      semantic_similarity: 0.84,
      market_a_question: "Will the Federal Reserve raise rates by June?",
      market_b_question: "Will the Federal Reserve raise rates by September?",
      market_a_price: 0.41,
      market_b_price: 0.51,
      suggested_legs: [
        "LONG YES: Will the Federal Reserve raise rates by June? [FED-HIKE-JUNE]",
        "SHORT YES: Will the Federal Reserve raise rates by September? [FED-HIKE-SEP]",
      ],
      rationale: "September pricing appears too high relative to June implication path.",
      backtest_trades: 73,
      backtest_win_rate: 0.64,
      backtest_total_pnl: 1.94,
    },
  ],
  backtest: {
    total_trades: 157,
    total_pnl: 4.65,
    relation_performance: [
      {
        relation_key: "US-PRES-2028-DEM|US-PRES-2028-REP|mutual_exclusive",
        trades: 84,
        win_rate: 0.68,
        total_pnl: 2.71,
      },
      {
        relation_key: "FED-HIKE-JUNE|FED-HIKE-SEP|implication_a_to_b",
        trades: 73,
        win_rate: 0.64,
        total_pnl: 1.94,
      },
    ],
  },
};

const liveState = {
  feeBps: 25,
  minEdgeBps: 18,
  maxCapitalPerTrade: 600,
  maxExposure: 7000,
  scanCycles: 0,
  opportunitiesSeen: 88,
  lockedProfit: 1824.39,
  avgSlippageBps: 3.2,
  stagedTrades: 2,
  queueLatencyMs: 112,
  pipeline: [
    { stage: "WebSocket Ingest", lag: "41ms", status: "OK" },
    { stage: "Schema Normalize", lag: "16ms", status: "OK" },
    { stage: "Signal Ranking", lag: "27ms", status: "BUSY" },
    { stage: "Webhook Dispatch", lag: "59ms", status: "OK" },
  ],
};

const semanticState = {
  markets: [],
  clusters: [],
  relationships: [],
  candidateTrades: [],
  backtest: null,
  lastSource: "none",
};

const modeButtons = {
  deck: document.querySelector("#deckModeBtn"),
  semantic: document.querySelector("#semanticModeBtn"),
};
const panels = {
  deck: document.querySelector("#deckPanel"),
  semantic: document.querySelector("#semanticPanel"),
};
let activeMode = "deck";

const scannerStatus = document.querySelector("#scannerStatus");
const refreshBtn = document.querySelector("#refreshBtn");

const marketGrid = document.querySelector("#marketGrid");
const signalRows = document.querySelector("#signalRows");
const pipelineList = document.querySelector("#pipelineList");

const opportunitiesCount = document.querySelector("#opportunitiesCount");
const opportunitiesTrend = document.querySelector("#opportunitiesTrend");
const lockedProfit = document.querySelector("#lockedProfit");
const profitTrend = document.querySelector("#profitTrend");
const slippageBps = document.querySelector("#slippageBps");
const slippageTrend = document.querySelector("#slippageTrend");
const queueLatency = document.querySelector("#queueLatency");
const latencyTrend = document.querySelector("#latencyTrend");

const bestEvValue = document.querySelector("#bestEvValue");
const bestMarket = document.querySelector("#bestMarket");
const stagedTrades = document.querySelector("#stagedTrades");

const allocationFill = document.querySelector("#allocationFill");
const allocationLabel = document.querySelector("#allocationLabel");

const activeVenues = document.querySelector("#activeVenues");
const marketsTracked = document.querySelector("#marketsTracked");
const btTrades = document.querySelector("#btTrades");
const btHitRate = document.querySelector("#btHitRate");
const btSharpe = document.querySelector("#btSharpe");
const btDrawdown = document.querySelector("#btDrawdown");
const momentumBias = document.querySelector("#momentumBias");
const confidenceBand = document.querySelector("#confidenceBand");
const backtestSummary = document.querySelector("#backtestSummary");

const scanBtn = document.querySelector("#scanBtn");
const backtestBtn = document.querySelector("#backtestBtn");
const riskForm = document.querySelector("#riskForm");

const maxCapitalInput = document.querySelector("#maxCapitalInput");
const maxExposureInput = document.querySelector("#maxExposureInput");
const minEdgeInput = document.querySelector("#minEdgeInput");

const semanticMarketCount = document.querySelector("#semanticMarketCount");
const semanticClusterCount = document.querySelector("#semanticClusterCount");
const semanticRelationCount = document.querySelector("#semanticRelationCount");
const semanticCandidateCount = document.querySelector("#semanticCandidateCount");

const candidateFileInput = document.querySelector("#candidateFile");
const relationshipsFileInput = document.querySelector("#relationshipsFile");
const clustersFileInput = document.querySelector("#clustersFile");
const marketsFileInput = document.querySelector("#marketsFile");
const backtestFileInput = document.querySelector("#backtestFile");
const loadFilesBtn = document.querySelector("#loadFilesBtn");
const loadDemoBtn = document.querySelector("#loadDemoBtn");
const clearSemanticBtn = document.querySelector("#clearSemanticBtn");
const relationFilter = document.querySelector("#relationFilter");
const relationshipRows = document.querySelector("#relationshipRows");
const tradeCards = document.querySelector("#tradeCards");
const clusterGrid = document.querySelector("#clusterGrid");
const semanticStatus = document.querySelector("#semanticStatus");

const semanticTotalTrades = document.querySelector("#semanticTotalTrades");
const semanticTotalPnl = document.querySelector("#semanticTotalPnl");
const semanticBestRelation = document.querySelector("#semanticBestRelation");
const semanticBestWinRate = document.querySelector("#semanticBestWinRate");
const semanticBacktestSummary = document.querySelector("#semanticBacktestSummary");

const pipelineCommand = document.querySelector("#pipelineCommand");
const copyCommandBtn = document.querySelector("#copyCommandBtn");

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function fmtUsd(value) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 2,
  }).format(value);
}

function fmtPct(value) {
  return `${(value * 100).toFixed(1)}%`;
}

function fmtSigned(value, suffix = "") {
  const sign = value >= 0 ? "+" : "";
  return `${sign}${value.toFixed(1)}${suffix}`;
}

function confidenceLabel(score) {
  if (score >= 0.75) return "High";
  if (score >= 0.45) return "Medium";
  return "Low";
}

function nudge(price, magnitude = 0.012) {
  const drift = (Math.random() - 0.5) * magnitude;
  return clamp(price + drift, 0.02, 0.98);
}

function switchMode(mode) {
  activeMode = mode;
  for (const [key, button] of Object.entries(modeButtons)) {
    button.classList.toggle("is-active", key === mode);
  }
  for (const [key, panel] of Object.entries(panels)) {
    panel.classList.toggle("is-active", key === mode);
  }
}

function computeSignals() {
  return liveMarkets
    .map((market) => {
      const longCombined = market.yesAsk + market.noAsk;
      const shortCombined = market.yesBid + market.noBid;
      const longNet = 1 - longCombined - longCombined * (liveState.feeBps / 10000);
      const shortNet = shortCombined - 1 - shortCombined * (liveState.feeBps / 10000);
      const longEdgeBps = (longNet / Math.max(0.0001, longCombined)) * 10000;
      const shortEdgeBps = shortNet * 10000;
      const direction = longEdgeBps >= shortEdgeBps ? "LONG_BOTH" : "SHORT_BOTH";
      const edgeBps = Math.max(longEdgeBps, shortEdgeBps);
      if (edgeBps < liveState.minEdgeBps) return null;

      const liquidityContracts = Math.floor(market.liquidity / 16);
      const capitalPerContract = direction === "LONG_BOTH" ? longCombined : 1;
      const capContracts = Math.floor(liveState.maxCapitalPerTrade / Math.max(0.1, capitalPerContract));
      const exposureContracts = Math.floor(liveState.maxExposure / Math.max(0.1, capitalPerContract));
      const contracts = Math.max(1, Math.min(liquidityContracts, capContracts, exposureContracts, 260));

      const imbalance =
        (market.yesBid + market.noBid - market.yesAsk - market.noAsk) /
        Math.max(0.0001, market.yesBid + market.noBid + market.yesAsk + market.noAsk);
      const momentum = market.momentum;
      const confidence = clamp(
        0.52 * clamp(contracts / 150, 0, 1) +
          0.33 * clamp(Math.abs(momentum) / 190, 0, 1) +
          0.15 * clamp(Math.abs(imbalance), 0, 1),
        0,
        1
      );
      const expectedValue = (edgeBps / 10000) * contracts * (1 + confidence);

      return {
        id: market.id,
        venue: market.venue,
        name: market.name,
        direction,
        edgeBps,
        momentum,
        imbalance,
        contracts,
        expectedValue,
        confidence,
      };
    })
    .filter(Boolean)
    .sort((a, b) => b.expectedValue - a.expectedValue)
    .slice(0, 8);
}

function renderMarkets() {
  marketGrid.innerHTML = liveMarkets
    .map((market) => {
      const pressure = clamp(
        ((market.yesBid + market.noBid) / Math.max(0.001, market.yesAsk + market.noAsk)) * 55,
        6,
        100
      );
      return `
        <article class="market-card">
          <div class="market-head">
            <h3>${market.name}</h3>
            <span class="venue-tag">${market.venue}</span>
          </div>
          <p class="market-meta">${market.id} - Liq ${market.liquidity} - Momentum ${fmtSigned(market.momentum, "bps")}</p>
          <div class="book-grid">
            <div class="book-cell">
              <small>YES Ask / Bid</small>
              <strong>${fmtPct(market.yesAsk)} / ${fmtPct(market.yesBid)}</strong>
            </div>
            <div class="book-cell">
              <small>NO Ask / Bid</small>
              <strong>${fmtPct(market.noAsk)} / ${fmtPct(market.noBid)}</strong>
            </div>
          </div>
          <div class="bar"><span style="width:${pressure.toFixed(1)}%"></span></div>
        </article>
      `;
    })
    .join("");
}

function edgeClass(edgeBps) {
  if (edgeBps >= 115) return "value-hot";
  if (edgeBps >= 70) return "value-good";
  return "value-warn";
}

function renderSignals() {
  const signals = computeSignals();
  if (signals.length === 0) {
    signalRows.innerHTML = `
      <tr>
        <td colspan="7">No candidates above ${liveState.minEdgeBps.toFixed(1)} bps.</td>
      </tr>
    `;
    bestEvValue.textContent = fmtUsd(0);
    bestMarket.textContent = "n/a";
    allocationFill.style.width = "0%";
    allocationLabel.textContent = "No active recommendation.";
    confidenceBand.textContent = "Low";
    return;
  }

  signalRows.innerHTML = signals
    .map((signal) => {
      return `
        <tr>
          <td class="market-cell">
            <strong>${signal.name}</strong>
            <span>${signal.venue} - ${signal.id}</span>
          </td>
          <td>${signal.direction}</td>
          <td><span class="value-pill ${edgeClass(signal.edgeBps)}">${signal.edgeBps.toFixed(1)} bps</span></td>
          <td>${fmtSigned(signal.momentum, " bps")}</td>
          <td>${fmtSigned(signal.imbalance * 100, "%")}</td>
          <td>${signal.contracts}</td>
          <td>${fmtUsd(signal.expectedValue)}</td>
        </tr>
      `;
    })
    .join("");

  const best = signals[0];
  bestEvValue.textContent = fmtUsd(best.expectedValue);
  bestMarket.textContent = best.id;
  confidenceBand.textContent = confidenceLabel(best.confidence);

  const allocationPct = clamp((best.contracts * 100) / Math.max(1, Math.floor(liveState.maxExposure / 0.95)), 5, 100);
  allocationFill.style.width = `${allocationPct.toFixed(1)}%`;
  allocationLabel.textContent = `Queue ${best.contracts} contracts on ${best.id} (${best.direction}, ${best.edgeBps.toFixed(1)} bps).`;
}

function renderPipeline() {
  pipelineList.innerHTML = liveState.pipeline
    .map((item) => {
      const statusClass =
        item.status === "OK" ? "state-ok" : item.status === "BUSY" ? "state-busy" : "state-warn";
      return `
        <article class="pipeline-item">
          <div>
            <strong>${item.stage}</strong>
            <span>Lag ${item.lag}</span>
          </div>
          <span class="pipeline-state ${statusClass}">${item.status}</span>
        </article>
      `;
    })
    .join("");
}

function renderStats() {
  opportunitiesCount.textContent = String(liveState.opportunitiesSeen);
  opportunitiesTrend.textContent = `${fmtSigned(1.8 + Math.random() * 4, "%")}`;
  lockedProfit.textContent = fmtUsd(liveState.lockedProfit);
  profitTrend.textContent = `${fmtSigned(0.9 + Math.random() * 2.4, "%")}`;
  slippageBps.textContent = `${liveState.avgSlippageBps.toFixed(1)} bps`;
  slippageTrend.textContent = fmtSigned(Math.random() * 1.8, " bps");
  queueLatency.textContent = `${Math.round(liveState.queueLatencyMs)} ms`;
  latencyTrend.textContent = liveState.queueLatencyMs < 120 ? "stable" : "watch";
  scannerStatus.textContent = liveState.scanCycles % 11 === 0 ? "Scanner Syncing" : "Scanner Live";

  stagedTrades.textContent = String(liveState.stagedTrades);
  activeVenues.textContent = String(new Set(liveMarkets.map((market) => market.venue)).size);
  marketsTracked.textContent = String(liveMarkets.length);
}

function renderBacktestSnapshot() {
  const positiveMomentum = liveMarkets.filter((m) => m.momentum >= 0).length;
  momentumBias.textContent =
    positiveMomentum > liveMarkets.length / 2
      ? "Long Bias"
      : positiveMomentum === liveMarkets.length / 2
        ? "Balanced"
        : "Short Bias";
}

function runBacktestAnimation() {
  backtestBtn.disabled = true;
  backtestBtn.textContent = "Backtesting...";
  let step = 0;
  const steps = 20;
  const startTrades = 58 + Math.floor(Math.random() * 12);
  const endTrades = startTrades + 70 + Math.floor(Math.random() * 35);
  const timer = setInterval(() => {
    step += 1;
    const progress = step / steps;
    const trades = Math.round(startTrades + (endTrades - startTrades) * progress);
    const hitRate = 61 + Math.random() * 20;
    const sharpe = 1.1 + progress * 1.9 + Math.random() * 0.16;
    const drawdown = 4.9 - progress * 2 + Math.random() * 0.6;

    btTrades.textContent = String(trades);
    btHitRate.textContent = `${hitRate.toFixed(1)}%`;
    btSharpe.textContent = sharpe.toFixed(2);
    btDrawdown.textContent = `${Math.max(1.2, drawdown).toFixed(2)}%`;
    backtestSummary.textContent = `Processed ${(progress * 100).toFixed(0)}% of historical quote windows...`;

    if (step >= steps) {
      clearInterval(timer);
      backtestBtn.disabled = false;
      backtestBtn.textContent = "Run Backtest";
      backtestSummary.textContent = "Backtest complete. Signal quality improved after risk constraints.";
      liveState.lockedProfit += 50 + Math.random() * 140;
      renderStats();
    }
  }, 120);
}

function simulateTick() {
  for (const market of liveMarkets) {
    market.yesAsk = nudge(market.yesAsk);
    market.yesBid = clamp(market.yesAsk - (0.01 + Math.random() * 0.02), 0.01, 0.97);
    market.noAsk = clamp(1 - market.yesBid - Math.random() * 0.02, 0.01, 0.98);
    market.noBid = clamp(market.noAsk - (0.01 + Math.random() * 0.02), 0.01, 0.97);
    market.liquidity = Math.max(260, Math.round(market.liquidity + (Math.random() - 0.5) * 160));
    market.momentum = clamp(market.momentum + (Math.random() - 0.5) * 16, -170, 170);
  }

  liveState.scanCycles += 1;
  liveState.opportunitiesSeen += Math.round(Math.random() * 2);
  liveState.avgSlippageBps = clamp(liveState.avgSlippageBps + (Math.random() - 0.5) * 0.25, 1.1, 8.4);
  liveState.lockedProfit += Math.random() * 4.8;
  liveState.queueLatencyMs = clamp(liveState.queueLatencyMs + (Math.random() - 0.5) * 25, 70, 210);
  liveState.stagedTrades = clamp(liveState.stagedTrades + Math.round((Math.random() - 0.5) * 2), 0, 9);

  for (const stage of liveState.pipeline) {
    const lagMs = Math.round(clamp(Number(stage.lag.replace("ms", "")) + (Math.random() - 0.5) * 22, 8, 190));
    stage.lag = `${lagMs}ms`;
    if (lagMs > 135) {
      stage.status = "WARN";
    } else if (lagMs > 60) {
      stage.status = "BUSY";
    } else {
      stage.status = "OK";
    }
  }

  renderMarkets();
  renderSignals();
  renderPipeline();
  renderStats();
  renderBacktestSnapshot();
}

function applyRiskSettings(event) {
  event.preventDefault();
  liveState.maxCapitalPerTrade = Math.max(50, Number(maxCapitalInput.value) || 600);
  liveState.maxExposure = Math.max(500, Number(maxExposureInput.value) || 7000);
  liveState.minEdgeBps = Math.max(1, Number(minEdgeInput.value) || 18);
  renderSignals();
}

function readJsonFile(file) {
  return new Promise((resolve, reject) => {
    if (!file) {
      resolve(null);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const parsed = JSON.parse(String(reader.result));
        resolve(parsed);
      } catch (error) {
        reject(new Error(`Invalid JSON in ${file.name}`));
      }
    };
    reader.onerror = () => {
      reject(new Error(`Unable to read ${file.name}`));
    };
    reader.readAsText(file);
  });
}

function setSemanticData({ markets, clusters, relationships, candidateTrades, backtest }, sourceLabel) {
  semanticState.markets = Array.isArray(markets) ? markets : [];
  semanticState.clusters = Array.isArray(clusters) ? clusters : [];
  semanticState.relationships = Array.isArray(relationships) ? relationships : [];
  semanticState.candidateTrades = Array.isArray(candidateTrades) ? candidateTrades : [];
  semanticState.backtest = backtest && typeof backtest === "object" ? backtest : null;
  semanticState.lastSource = sourceLabel;
  renderSemantic();
}

async function loadSemanticFromFiles() {
  try {
    const [candidateJson, relationshipsJson, clustersJson, marketsJson, backtestJson] = await Promise.all([
      readJsonFile(candidateFileInput.files[0]),
      readJsonFile(relationshipsFileInput.files[0]),
      readJsonFile(clustersFileInput.files[0]),
      readJsonFile(marketsFileInput.files[0]),
      readJsonFile(backtestFileInput.files[0]),
    ]);

    if (!Array.isArray(candidateJson)) {
      semanticStatus.textContent = "Please provide candidate_trades.json (array format).";
      return;
    }

    setSemanticData(
      {
        markets: Array.isArray(marketsJson) ? marketsJson : [],
        clusters: Array.isArray(clustersJson) ? clustersJson : [],
        relationships: Array.isArray(relationshipsJson) ? relationshipsJson : [],
        candidateTrades: candidateJson,
        backtest: backtestJson,
      },
      "files"
    );

    semanticStatus.textContent = `Loaded semantic bundle from selected files (${candidateJson.length} candidates).`;
  } catch (error) {
    semanticStatus.textContent = error instanceof Error ? error.message : "Failed to load semantic files.";
  }
}

function renderTradeCards() {
  if (!semanticState.candidateTrades.length) {
    tradeCards.innerHTML = '<p class="empty">No candidate trades loaded yet.</p>';
    return;
  }

  tradeCards.innerHTML = semanticState.candidateTrades
    .slice(0, 30)
    .map((trade) => {
      const legs = Array.isArray(trade.suggested_legs) ? trade.suggested_legs : [];
      const score = Number(trade.score || 0);
      const edge = Number(trade.edge || 0);
      const winRate = Number(trade.backtest_win_rate || 0);
      return `
        <article class="trade-card">
          <div class="trade-head">
            <h3>${trade.relation_type || "unknown"}</h3>
            <span class="trade-score">score ${score.toFixed(4)}</span>
          </div>
          <div class="trade-meta">
            <span class="meta-chip">edge ${(edge * 100).toFixed(2)}%</span>
            <span class="meta-chip">confidence ${(Number(trade.confidence || 0) * 100).toFixed(1)}%</span>
            <span class="meta-chip">win ${(winRate * 100).toFixed(1)}%</span>
          </div>
          <ul class="legs">
            ${legs.map((leg) => `<li>${leg}</li>`).join("") || "<li>No suggested legs found.</li>"}
          </ul>
          <p class="trade-rationale">${trade.rationale || "No rationale provided."}</p>
        </article>
      `;
    })
    .join("");
}

function renderRelationshipTable() {
  const selectedType = relationFilter.value;
  const rows = semanticState.relationships.filter((row) => {
    if (selectedType === "all") return true;
    return String(row.relation_type || "") === selectedType;
  });

  if (!rows.length) {
    relationshipRows.innerHTML = '<tr><td colspan="6">No relationships to display.</td></tr>';
    return;
  }

  relationshipRows.innerHTML = rows
    .slice(0, 120)
    .map((row) => {
      return `
        <tr>
          <td class="pair-cell">
            <strong>${row.market_a_id || "?"}</strong>
            <span>${row.market_b_id || "?"}</span>
          </td>
          <td><span class="value-pill value-good">${row.relation_type || "unknown"}</span></td>
          <td>${Number(row.semantic_similarity || 0).toFixed(3)}</td>
          <td>${(Number(row.confidence || 0) * 100).toFixed(1)}%</td>
          <td>${row.source || "n/a"}</td>
          <td>${row.rationale || "-"}</td>
        </tr>
      `;
    })
    .join("");
}

function renderClusters() {
  if (!semanticState.clusters.length) {
    clusterGrid.innerHTML = '<p class="empty">No clusters loaded.</p>';
    return;
  }

  clusterGrid.innerHTML = semanticState.clusters
    .slice(0, 30)
    .map((cluster) => {
      const terms = Array.isArray(cluster.top_terms) ? cluster.top_terms : [];
      const samples = Array.isArray(cluster.sample_markets) ? cluster.sample_markets : [];
      return `
        <article class="cluster-card">
          <div class="cluster-top">
            <strong>Cluster ${cluster.cluster_id}</strong>
            <span>${cluster.size || samples.length || 0} markets</span>
          </div>
          <div class="term-row">
            ${terms.slice(0, 8).map((term) => `<span class="term">${term}</span>`).join("")}
          </div>
          <ul class="sample-markets">
            ${samples
              .slice(0, 3)
              .map((sample) => `<li>${sample.question || sample.market_id || "unknown market"}</li>`)
              .join("")}
          </ul>
        </article>
      `;
    })
    .join("");
}

function renderSemanticBacktest() {
  const backtest = semanticState.backtest;
  if (!backtest || typeof backtest !== "object") {
    semanticTotalTrades.textContent = "0";
    semanticTotalPnl.textContent = fmtUsd(0);
    semanticBestRelation.textContent = "n/a";
    semanticBestWinRate.textContent = "0%";
    semanticBacktestSummary.textContent = "Load backtest.json for performance diagnostics.";
    return;
  }

  const totalTrades = Number(backtest.total_trades || 0);
  const totalPnl = Number(backtest.total_pnl || 0);
  const relationPerf = Array.isArray(backtest.relation_performance) ? backtest.relation_performance : [];
  const best = relationPerf
    .slice()
    .sort((a, b) => Number(b.total_pnl || 0) - Number(a.total_pnl || 0))[0];

  semanticTotalTrades.textContent = String(totalTrades);
  semanticTotalPnl.textContent = fmtUsd(totalPnl);
  semanticBestRelation.textContent = best ? String(best.relation_key || "n/a") : "n/a";
  semanticBestWinRate.textContent = best ? `${(Number(best.win_rate || 0) * 100).toFixed(1)}%` : "0%";

  if (!best) {
    semanticBacktestSummary.textContent = "Backtest loaded with no relation-level performance rows.";
    return;
  }

  semanticBacktestSummary.textContent = `Best relationship generated ${fmtUsd(Number(best.total_pnl || 0))} across ${Number(best.trades || 0)} trades.`;
}

function renderSemanticKPIs() {
  semanticMarketCount.textContent = String(semanticState.markets.length);
  semanticClusterCount.textContent = String(semanticState.clusters.length);
  semanticRelationCount.textContent = String(semanticState.relationships.length);
  semanticCandidateCount.textContent = String(semanticState.candidateTrades.length);
}

function renderSemantic() {
  renderSemanticKPIs();
  renderTradeCards();
  renderRelationshipTable();
  renderClusters();
  renderSemanticBacktest();
}

function clearSemantic() {
  setSemanticData(
    {
      markets: [],
      clusters: [],
      relationships: [],
      candidateTrades: [],
      backtest: null,
    },
    "clear"
  );
  candidateFileInput.value = "";
  relationshipsFileInput.value = "";
  clustersFileInput.value = "";
  marketsFileInput.value = "";
  backtestFileInput.value = "";
  semanticStatus.textContent = "Semantic view cleared.";
}

function copyPipelineCommand() {
  const text = String(pipelineCommand.textContent || "").trim();
  navigator.clipboard
    .writeText(text)
    .then(() => {
      semanticStatus.textContent = "Pipeline command copied.";
    })
    .catch(() => {
      semanticStatus.textContent = "Clipboard write failed. Copy manually from the command box.";
    });
}

modeButtons.deck.addEventListener("click", () => switchMode("deck"));
modeButtons.semantic.addEventListener("click", () => switchMode("semantic"));

scanBtn.addEventListener("click", () => {
  for (let i = 0; i < 4; i += 1) {
    setTimeout(simulateTick, i * 110);
  }
});
refreshBtn.addEventListener("click", simulateTick);
backtestBtn.addEventListener("click", runBacktestAnimation);
riskForm.addEventListener("submit", applyRiskSettings);

loadFilesBtn.addEventListener("click", loadSemanticFromFiles);
loadDemoBtn.addEventListener("click", () => {
  setSemanticData(semanticDemo, "demo");
  semanticStatus.textContent = "Loaded built-in semantic demo data.";
});
clearSemanticBtn.addEventListener("click", clearSemantic);
relationFilter.addEventListener("change", renderRelationshipTable);
copyCommandBtn.addEventListener("click", copyPipelineCommand);

renderMarkets();
renderSignals();
renderPipeline();
renderStats();
renderBacktestSnapshot();
runBacktestAnimation();
setInterval(simulateTick, 2600);

setSemanticData(semanticDemo, "demo");
semanticStatus.textContent = "Loaded built-in semantic demo data.";
