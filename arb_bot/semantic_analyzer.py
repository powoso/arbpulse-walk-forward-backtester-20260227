from __future__ import annotations

import csv
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class MarketMetadata:
    market_id: str
    venue: str
    question: str
    description: str = ""
    tags: list[str] = field(default_factory=list)
    yes_price: float | None = None
    url: str = ""


@dataclass(slots=True)
class MarketRelationship:
    market_a_id: str
    market_b_id: str
    relation_type: str
    semantic_similarity: float
    confidence: float
    rationale: str
    source: str
    cluster_id: int

    def key(self) -> str:
        return f"{self.market_a_id}|{self.market_b_id}|{self.relation_type}"


@dataclass(slots=True)
class PriceTick:
    ts: datetime
    market_id: str
    yes_mid: float


@dataclass(slots=True)
class OpenPosition:
    relation_key: str
    relation_type: str
    legs: list[tuple[str, int]]
    entry_prices: dict[str, float]
    opened_at: datetime
    events_open: int = 0
    fee_per_leg: float = 0.0025


@dataclass(slots=True)
class RelationPerformance:
    relation_key: str
    relation_type: str
    trades: int = 0
    wins: int = 0
    losses: int = 0
    total_pnl: float = 0.0
    average_pnl: float = 0.0
    win_rate: float = 0.0


@dataclass(slots=True)
class RelationSignal:
    edge: float
    exit_metric: float
    legs: list[tuple[str, int]]


@dataclass(slots=True)
class PairCandidate:
    i: int
    j: int
    similarity: float
    cluster_id: int


def run_semantic_pipeline(
    *,
    output_dir: str | Path,
    metadata_json: str | Path | None = None,
    history_csv: str | Path | None = None,
    polymarket_limit: int = 250,
    kalshi_limit: int = 250,
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2",
    min_similarity: float = 0.62,
    top_neighbors: int = 6,
    max_clusters: int = 12,
    llm_model: str = "",
    llm_api_key_env: str = "OPENAI_API_KEY",
    llm_base_url: str = "https://api.openai.com/v1/chat/completions",
    llm_max_pairs: int = 60,
    entry_threshold: float = 0.06,
    exit_threshold: float = 0.015,
    max_hold_events: int = 120,
    fee_bps: float = 25.0,
    top_n: int = 20,
) -> dict[str, Any]:
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    markets = _load_or_scrape_markets(
        metadata_json=metadata_json,
        polymarket_limit=polymarket_limit,
        kalshi_limit=kalshi_limit,
    )
    markets = _dedupe_markets(markets)
    if len(markets) < 2:
        raise RuntimeError("Semantic analyzer needs at least two markets after ingestion.")

    vectors = _compute_embeddings(markets, embedding_model)
    labels = _cluster_embeddings(vectors, max_clusters=max_clusters)
    similarity = _cosine_similarity(vectors)
    cluster_summary = _summarize_clusters(markets, labels)

    relationships = _infer_relationships(
        markets=markets,
        labels=labels,
        similarity_matrix=similarity,
        min_similarity=min_similarity,
        top_neighbors=top_neighbors,
        llm_model=llm_model,
        llm_api_key_env=llm_api_key_env,
        llm_base_url=llm_base_url,
        llm_max_pairs=llm_max_pairs,
    )

    latest_prices: dict[str, float] = {
        market.market_id: market.yes_price
        for market in markets
        if market.yes_price is not None
    }
    backtest_output: dict[str, Any] | None = None

    if history_csv:
        ticks = _load_history_ticks(Path(history_csv))
        if ticks:
            latest_prices = _latest_prices_from_ticks(ticks)
            backtest_output = _backtest_relationships(
                relationships=relationships,
                ticks=ticks,
                entry_threshold=entry_threshold,
                exit_threshold=exit_threshold,
                max_hold_events=max_hold_events,
                fee_bps=fee_bps,
            )
        else:
            LOGGER.warning("History file had no usable rows: %s", history_csv)

    performance_by_key = _performance_index(backtest_output)
    metadata_by_id = {market.market_id: market for market in markets}
    candidates = _rank_candidate_trades(
        relationships=relationships,
        latest_prices=latest_prices,
        metadata_by_id=metadata_by_id,
        perf_by_key=performance_by_key,
        entry_threshold=entry_threshold,
        top_n=top_n,
    )

    _write_json(output_path / "markets.json", [asdict(market) for market in markets])
    _write_json(output_path / "clusters.json", cluster_summary)
    _write_json(output_path / "relationships.json", [asdict(relationship) for relationship in relationships])
    if backtest_output is not None:
        _write_json(output_path / "backtest.json", backtest_output)
    _write_json(output_path / "candidate_trades.json", candidates)

    summary = {
        "markets": len(markets),
        "relationships": len(relationships),
        "candidate_trades": len(candidates),
        "cluster_count": len(cluster_summary),
        "output_dir": str(output_path),
        "used_history": bool(history_csv),
    }
    if backtest_output is not None:
        summary["backtest_total_pnl"] = backtest_output.get("total_pnl", 0.0)
        summary["backtest_total_trades"] = backtest_output.get("total_trades", 0)
    return summary


def _load_or_scrape_markets(
    *,
    metadata_json: str | Path | None,
    polymarket_limit: int,
    kalshi_limit: int,
) -> list[MarketMetadata]:
    if metadata_json:
        path = Path(metadata_json)
        return _load_metadata_json(path)

    markets: list[MarketMetadata] = []
    if polymarket_limit > 0:
        markets.extend(_scrape_polymarket(limit=polymarket_limit))
    if kalshi_limit > 0:
        markets.extend(_scrape_kalshi(limit=kalshi_limit))
    return markets


def _load_metadata_json(path: Path) -> list[MarketMetadata]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        rows = payload.get("markets", [])
    elif isinstance(payload, list):
        rows = payload
    else:
        rows = []

    output: list[MarketMetadata] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        market_id = str(row.get("market_id") or row.get("id") or "").strip()
        question = _clean_text(row.get("question") or row.get("title") or "")
        if not market_id or not question:
            continue
        output.append(
            MarketMetadata(
                market_id=market_id,
                venue=str(row.get("venue", "unknown")),
                question=question,
                description=_clean_text(row.get("description", "")),
                tags=_coerce_tags(row.get("tags")),
                yes_price=_coerce_probability(
                    row.get("yes_price", row.get("probability", row.get("yes_probability")))
                ),
                url=str(row.get("url", "")),
            )
        )
    return output


def _scrape_polymarket(*, limit: int) -> list[MarketMetadata]:
    output: list[MarketMetadata] = []
    batch_size = max(1, min(100, limit))
    offset = 0
    endpoint = "https://gamma-api.polymarket.com/markets"

    while len(output) < limit:
        params = {
            "limit": batch_size,
            "offset": offset,
            "active": "true",
            "closed": "false",
        }
        try:
            payload = _request_json(endpoint, params=params, timeout_s=20)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Polymarket scrape failed at offset=%s: %s", offset, exc)
            break

        markets = payload if isinstance(payload, list) else []
        if not markets:
            break
        for row in markets:
            parsed = _parse_polymarket_market(row)
            if parsed is not None:
                output.append(parsed)
                if len(output) >= limit:
                    break
        if len(markets) < batch_size:
            break
        offset += batch_size
    LOGGER.info("Scraped %s Polymarket markets", len(output))
    return output


def _scrape_kalshi(*, limit: int) -> list[MarketMetadata]:
    output: list[MarketMetadata] = []
    batch_size = max(1, min(1000, limit))
    cursor: str | None = None

    candidate_urls = [
        "https://trading-api.kalshi.com/trade-api/v2/markets",
        "https://api.elections.kalshi.com/trade-api/v2/markets",
    ]

    for endpoint in candidate_urls:
        output.clear()
        cursor = None
        while len(output) < limit:
            params = {"limit": batch_size, "status": "open"}
            if cursor:
                params["cursor"] = cursor
            try:
                payload = _request_json(endpoint, params=params, timeout_s=20)
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("Kalshi scrape failed (%s): %s", endpoint, exc)
                output.clear()
                break

            rows = payload.get("markets", []) if isinstance(payload, dict) else []
            if not rows:
                break
            for row in rows:
                parsed = _parse_kalshi_market(row)
                if parsed is not None:
                    output.append(parsed)
                    if len(output) >= limit:
                        break

            cursor = payload.get("cursor") if isinstance(payload, dict) else None
            if not cursor:
                break
        if output:
            LOGGER.info("Scraped %s Kalshi markets from %s", len(output), endpoint)
            return output

    LOGGER.info("Scraped 0 Kalshi markets")
    return []


def _parse_polymarket_market(row: Any) -> MarketMetadata | None:
    if not isinstance(row, dict):
        return None
    market_id = str(
        row.get("id")
        or row.get("conditionId")
        or row.get("market_id")
        or row.get("slug")
        or ""
    ).strip()
    question = _clean_text(row.get("question") or row.get("title") or row.get("name") or "")
    if not market_id or not question:
        return None

    description = _clean_text(
        row.get("description")
        or row.get("shortDescription")
        or row.get("rules")
        or row.get("resolutionSource")
        or ""
    )

    tags = _coerce_tags(row.get("tags"))
    tags.extend(_coerce_tags(row.get("topics")))
    tags = _unique_preserve_order(tags)

    yes_price = _extract_polymarket_probability(row)
    url = str(row.get("url") or row.get("marketUrl") or "")
    return MarketMetadata(
        market_id=market_id,
        venue="polymarket",
        question=question,
        description=description,
        tags=tags,
        yes_price=yes_price,
        url=url,
    )


def _extract_polymarket_probability(row: dict[str, Any]) -> float | None:
    direct = _coerce_probability(
        row.get("probability")
        or row.get("yes_price")
        or row.get("yesPrice")
        or row.get("lastTradePrice")
    )
    if direct is not None:
        return direct

    outcomes = row.get("outcomePrices")
    if isinstance(outcomes, str):
        try:
            parsed = json.loads(outcomes)
            outcomes = parsed
        except json.JSONDecodeError:
            outcomes = None
    if isinstance(outcomes, list) and outcomes:
        return _coerce_probability(outcomes[0])
    return None


def _parse_kalshi_market(row: Any) -> MarketMetadata | None:
    if not isinstance(row, dict):
        return None
    market_id = str(row.get("ticker") or row.get("market_id") or row.get("id") or "").strip()
    question = _clean_text(
        row.get("title")
        or row.get("question")
        or row.get("name")
        or row.get("subtitle")
        or ""
    )
    if not market_id or not question:
        return None

    description = _clean_text(
        row.get("subtitle")
        or row.get("event_title")
        or row.get("rules")
        or row.get("description")
        or ""
    )

    tags = _coerce_tags(row.get("tags"))
    for extra_key in ("category", "event_ticker", "series_ticker"):
        value = row.get(extra_key)
        if value:
            tags.append(str(value))
    tags = _unique_preserve_order(tags)

    yes_price = _extract_kalshi_probability(row)
    url = str(row.get("url") or "")
    return MarketMetadata(
        market_id=market_id,
        venue="kalshi",
        question=question,
        description=description,
        tags=tags,
        yes_price=yes_price,
        url=url,
    )


def _extract_kalshi_probability(row: dict[str, Any]) -> float | None:
    candidates = [
        row.get("yes_price"),
        row.get("yes_ask"),
        row.get("yes_bid"),
        row.get("last_price"),
        row.get("last_traded_price"),
    ]
    for candidate in candidates:
        probability = _coerce_probability(candidate)
        if probability is not None:
            return probability
    return None


def _request_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    timeout_s: float = 15.0,
    headers: dict[str, str] | None = None,
    method: str = "GET",
    body: dict[str, Any] | None = None,
) -> Any:
    final_url = url
    if params:
        query = urlencode({k: v for k, v in params.items() if v is not None})
        if query:
            final_url = f"{url}?{query}"

    payload = json.dumps(body).encode("utf-8") if body is not None else None
    request_headers = {"Accept": "application/json"}
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)

    request = Request(final_url, data=payload, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=timeout_s) as response:
            content = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"HTTP {exc.code} for {url}: {detail[:300]}") from exc
    except URLError as exc:
        raise RuntimeError(f"Network error for {url}: {exc}") from exc

    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON response from {url}") from exc


def _dedupe_markets(markets: list[MarketMetadata]) -> list[MarketMetadata]:
    by_id: dict[str, MarketMetadata] = {}
    for market in markets:
        market_id = market.market_id.strip()
        if not market_id or not market.question:
            continue
        existing = by_id.get(market_id)
        if existing is None:
            by_id[market_id] = market
            continue
        if len(market.description) > len(existing.description):
            existing.description = market.description
        if market.yes_price is not None:
            existing.yes_price = market.yes_price
        existing.tags = _unique_preserve_order(existing.tags + market.tags)
    return list(by_id.values())


def _compute_embeddings(markets: list[MarketMetadata], model_name: str):
    try:
        from sentence_transformers import SentenceTransformer
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise RuntimeError(
            "sentence-transformers is required. Install dependencies and try again."
        ) from exc

    texts = [_market_text_blob(market) for market in markets]
    model = SentenceTransformer(model_name)
    vectors = model.encode(texts, normalize_embeddings=True, convert_to_numpy=True)
    return vectors


def _cluster_embeddings(vectors, *, max_clusters: int) -> list[int]:
    try:
        from sklearn.cluster import KMeans
        from sklearn.metrics import silhouette_score
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise RuntimeError("scikit-learn is required for clustering.") from exc

    count = len(vectors)
    if count <= 2:
        return [0 for _ in range(count)]

    upper = max(2, min(max_clusters, count - 1))
    best_labels: list[int] | None = None
    best_score = float("-inf")

    for clusters in range(2, upper + 1):
        try:
            model = KMeans(n_clusters=clusters, n_init=10, random_state=42)
            labels = model.fit_predict(vectors)
            if len(set(labels.tolist())) < 2:
                continue
            score = float(silhouette_score(vectors, labels, metric="cosine"))
            if score > best_score:
                best_score = score
                best_labels = [int(label) for label in labels.tolist()]
        except Exception:  # noqa: BLE001
            continue

    if best_labels is None:
        fallback = KMeans(
            n_clusters=max(2, min(3, count - 1)),
            n_init=10,
            random_state=42,
        )
        labels = fallback.fit_predict(vectors)
        return [int(label) for label in labels.tolist()]

    return best_labels


def _cosine_similarity(vectors):
    try:
        from sklearn.metrics.pairwise import cosine_similarity
    except ModuleNotFoundError as exc:  # pragma: no cover
        raise RuntimeError("scikit-learn is required for similarity computation.") from exc
    return cosine_similarity(vectors)


def _summarize_clusters(markets: list[MarketMetadata], labels: list[int]) -> list[dict[str, Any]]:
    grouped: dict[int, list[MarketMetadata]] = defaultdict(list)
    for market, label in zip(markets, labels, strict=False):
        grouped[label].append(market)

    output: list[dict[str, Any]] = []
    for cluster_id, rows in sorted(grouped.items(), key=lambda item: item[0]):
        token_counter: Counter[str] = Counter()
        for row in rows:
            token_counter.update(_topic_tokens(row.question))
            token_counter.update(_topic_tokens(" ".join(row.tags)))
        output.append(
            {
                "cluster_id": cluster_id,
                "size": len(rows),
                "top_terms": [token for token, _ in token_counter.most_common(10)],
                "sample_markets": [
                    {
                        "market_id": row.market_id,
                        "venue": row.venue,
                        "question": row.question,
                    }
                    for row in rows[:10]
                ],
            }
        )
    return output


def _infer_relationships(
    *,
    markets: list[MarketMetadata],
    labels: list[int],
    similarity_matrix,
    min_similarity: float,
    top_neighbors: int,
    llm_model: str,
    llm_api_key_env: str,
    llm_base_url: str,
    llm_max_pairs: int,
) -> list[MarketRelationship]:
    candidates = _build_pair_candidates(
        labels=labels,
        similarity_matrix=similarity_matrix,
        min_similarity=min_similarity,
        top_neighbors=top_neighbors,
    )
    llm_overrides = _classify_pairs_with_llm(
        markets=markets,
        pair_candidates=candidates,
        llm_model=llm_model,
        llm_api_key_env=llm_api_key_env,
        llm_base_url=llm_base_url,
        llm_max_pairs=llm_max_pairs,
    )

    relationships: list[MarketRelationship] = []
    for candidate in candidates:
        i = candidate.i
        j = candidate.j
        market_a = markets[i]
        market_b = markets[j]
        key = (i, j)

        relation = llm_overrides.get(key)
        source = "llm"
        if relation is None:
            relation = _heuristic_relationship(market_a, market_b, candidate.similarity)
            source = "heuristic"
        if relation is None:
            continue

        relation_type, confidence, rationale = relation
        relationships.append(
            MarketRelationship(
                market_a_id=market_a.market_id,
                market_b_id=market_b.market_id,
                relation_type=relation_type,
                semantic_similarity=round(candidate.similarity, 6),
                confidence=round(confidence, 6),
                rationale=rationale,
                source=source,
                cluster_id=candidate.cluster_id,
            )
        )
    return relationships


def _build_pair_candidates(
    *,
    labels: list[int],
    similarity_matrix,
    min_similarity: float,
    top_neighbors: int,
) -> list[PairCandidate]:
    count = len(labels)
    seen: set[tuple[int, int]] = set()
    candidates: list[PairCandidate] = []
    for i in range(count):
        same_cluster = [
            (j, float(similarity_matrix[i][j]))
            for j in range(count)
            if j != i and labels[j] == labels[i]
        ]
        same_cluster.sort(key=lambda item: item[1], reverse=True)
        for j, similarity in same_cluster[:top_neighbors]:
            if similarity < min_similarity:
                continue
            pair = (i, j) if i < j else (j, i)
            if pair in seen:
                continue
            seen.add(pair)
            candidates.append(
                PairCandidate(
                    i=pair[0],
                    j=pair[1],
                    similarity=similarity,
                    cluster_id=labels[i],
                )
            )
    candidates.sort(key=lambda row: row.similarity, reverse=True)
    return candidates


def _classify_pairs_with_llm(
    *,
    markets: list[MarketMetadata],
    pair_candidates: list[PairCandidate],
    llm_model: str,
    llm_api_key_env: str,
    llm_base_url: str,
    llm_max_pairs: int,
) -> dict[tuple[int, int], tuple[str, float, str]]:
    llm_model = llm_model.strip()
    if not llm_model:
        return {}

    api_key = os.getenv(llm_api_key_env)
    if not api_key:
        LOGGER.info("Skipping LLM relationship pass: %s is not set", llm_api_key_env)
        return {}

    overrides: dict[tuple[int, int], tuple[str, float, str]] = {}
    for candidate in pair_candidates[: max(0, llm_max_pairs)]:
        market_a = markets[candidate.i]
        market_b = markets[candidate.j]
        parsed = _call_llm_pair_classifier(
            llm_base_url=llm_base_url,
            llm_model=llm_model,
            api_key=api_key,
            market_a=market_a,
            market_b=market_b,
            similarity=candidate.similarity,
        )
        if parsed is None:
            continue
        relation_type, confidence, rationale = parsed
        overrides[(candidate.i, candidate.j)] = (relation_type, confidence, rationale)
    return overrides


def _call_llm_pair_classifier(
    *,
    llm_base_url: str,
    llm_model: str,
    api_key: str,
    market_a: MarketMetadata,
    market_b: MarketMetadata,
    similarity: float,
) -> tuple[str, float, str] | None:
    prompt = (
        "Classify relationship between two binary prediction markets.\n"
        "Allowed labels: none, semantic_correlation, mutual_exclusive, implication_a_to_b, implication_b_to_a.\n"
        "Return strict JSON with keys relation, confidence, rationale.\n"
        "Use implication_a_to_b only if A being true logically implies B true.\n"
        "Use implication_b_to_a only if B implies A.\n"
        f"Semantic similarity score: {similarity:.4f}\n"
        "Market A:\n"
        f"- question: {market_a.question}\n"
        f"- description: {market_a.description}\n"
        f"- tags: {', '.join(market_a.tags)}\n"
        "Market B:\n"
        f"- question: {market_b.question}\n"
        f"- description: {market_b.description}\n"
        f"- tags: {', '.join(market_b.tags)}\n"
    )
    payload = {
        "model": llm_model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": "You are a precise prediction market analyst."},
            {"role": "user", "content": prompt},
        ],
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = _request_json(
            llm_base_url,
            method="POST",
            body=payload,
            headers=headers,
            timeout_s=45,
        )
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning(
            "LLM classifier failed for pair %s/%s: %s",
            market_a.market_id,
            market_b.market_id,
            exc,
        )
        return None

    choices = response.get("choices", []) if isinstance(response, dict) else []
    if not choices:
        return None
    content = choices[0].get("message", {}).get("content", "")
    parsed = _parse_llm_json(content)
    if parsed is None:
        return None

    relation = str(parsed.get("relation", "none")).strip().lower()
    confidence = _clamp(_safe_float(parsed.get("confidence"), 0.5), 0.0, 1.0)
    rationale = _clean_text(parsed.get("rationale", ""))
    if relation == "none":
        return None
    if relation not in {
        "semantic_correlation",
        "mutual_exclusive",
        "implication_a_to_b",
        "implication_b_to_a",
    }:
        return None
    if not rationale:
        rationale = "LLM relationship classification."
    return relation, confidence, rationale


def _parse_llm_json(content: str) -> dict[str, Any] | None:
    content = content.strip()
    if not content:
        return None
    try:
        parsed = json.loads(content)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", content, flags=re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _heuristic_relationship(
    market_a: MarketMetadata,
    market_b: MarketMetadata,
    similarity: float,
) -> tuple[str, float, str] | None:
    mutual = _mutual_exclusive_heuristic(market_a.question, market_b.question)
    if mutual:
        return "mutual_exclusive", min(0.9, 0.55 + similarity * 0.4), mutual

    implication = _implication_heuristic(market_a.question, market_b.question)
    if implication is not None:
        relation_type, rationale = implication
        return relation_type, min(0.9, 0.5 + similarity * 0.45), rationale

    if similarity >= 0.74:
        return (
            "semantic_correlation",
            min(0.85, 0.45 + similarity * 0.5),
            "High semantic overlap from embedding similarity.",
        )
    return None


def _mutual_exclusive_heuristic(question_a: str, question_b: str) -> str | None:
    parsed_a = _extract_win_pattern(question_a)
    parsed_b = _extract_win_pattern(question_b)
    if parsed_a is None or parsed_b is None:
        return None
    candidate_a, event_a = parsed_a
    candidate_b, event_b = parsed_b
    if event_a == event_b and candidate_a != candidate_b:
        return "Different winner candidates for the same event suggest mutual exclusivity."
    return None


def _extract_win_pattern(question: str) -> tuple[str, str] | None:
    normalized = _normalize_question(question)
    pattern = re.compile(r"^will ([a-z0-9 .'\-]+?) win ([a-z0-9 .'\-]+)\??$")
    match = pattern.match(normalized)
    if not match:
        return None
    candidate = " ".join(match.group(1).split())
    event = " ".join(match.group(2).split())
    return candidate, event


def _implication_heuristic(question_a: str, question_b: str) -> tuple[str, str] | None:
    threshold_a = _extract_threshold_rule(question_a)
    threshold_b = _extract_threshold_rule(question_b)
    if threshold_a is None or threshold_b is None:
        return None

    signature_a = _topic_signature(question_a)
    signature_b = _topic_signature(question_b)
    if signature_a != signature_b:
        return None

    direction_a, value_a = threshold_a
    direction_b, value_b = threshold_b
    if direction_a != direction_b:
        return None

    if direction_a == "ge":
        if value_a > value_b:
            return "implication_a_to_b", "Higher threshold event A implies lower threshold event B."
        if value_b > value_a:
            return "implication_b_to_a", "Higher threshold event B implies lower threshold event A."
        return None
    if direction_a == "le":
        if value_a < value_b:
            return "implication_a_to_b", "Lower upper-bound event A implies looser upper-bound event B."
        if value_b < value_a:
            return "implication_b_to_a", "Lower upper-bound event B implies looser upper-bound event A."
    return None


def _extract_threshold_rule(question: str) -> tuple[str, float] | None:
    normalized = _normalize_question(question)
    patterns = [
        (r"(?:at least|>=|greater than or equal to|over|above|more than)\s*(-?\d+(?:\.\d+)?)", "ge"),
        (r"(?:at most|<=|less than or equal to|under|below|less than)\s*(-?\d+(?:\.\d+)?)", "le"),
    ]
    for pattern, direction in patterns:
        match = re.search(pattern, normalized)
        if match:
            return direction, _safe_float(match.group(1), 0.0)
    return None


def _topic_signature(question: str) -> str:
    tokens = [token for token in _topic_tokens(question) if not token.isdigit()]
    comparator_words = {"at", "least", "most", "over", "under", "above", "below", "more", "less"}
    filtered = [token for token in tokens if token not in comparator_words]
    return " ".join(filtered[:14])


def _load_history_ticks(path: Path) -> list[PriceTick]:
    output: list[PriceTick] = []
    with path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            market_id = str(row.get("market_id") or row.get("ticker") or "").strip()
            if not market_id:
                continue
            mid = _extract_yes_mid(row)
            if mid is None:
                continue
            ts = _parse_timestamp(row.get("timestamp"))
            output.append(PriceTick(ts=ts, market_id=market_id, yes_mid=mid))
    output.sort(key=lambda tick: tick.ts)
    return output


def _extract_yes_mid(row: dict[str, str]) -> float | None:
    yes_bid = _coerce_probability(row.get("yes_bid"))
    yes_ask = _coerce_probability(row.get("yes_ask"))
    if yes_bid is not None and yes_ask is not None and yes_bid > 0 and yes_ask > 0:
        return round((yes_bid + yes_ask) / 2.0, 6)

    direct = _coerce_probability(
        row.get("yes_mid")
        or row.get("yes_price")
        or row.get("probability")
        or row.get("last_price")
    )
    if direct is not None:
        return round(direct, 6)
    return None


def _parse_timestamp(raw: str | None) -> datetime:
    if raw is None:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.fromtimestamp(float(raw), tz=timezone.utc)
        except ValueError:
            return datetime.now(timezone.utc)


def _latest_prices_from_ticks(ticks: list[PriceTick]) -> dict[str, float]:
    latest: dict[str, float] = {}
    for tick in ticks:
        latest[tick.market_id] = tick.yes_mid
    return latest


def _backtest_relationships(
    *,
    relationships: list[MarketRelationship],
    ticks: list[PriceTick],
    entry_threshold: float,
    exit_threshold: float,
    max_hold_events: int,
    fee_bps: float,
) -> dict[str, Any]:
    fee_per_leg = max(0.0, fee_bps) / 10_000.0
    open_positions: dict[str, OpenPosition] = {}
    latest_prices: dict[str, float] = {}

    by_market: dict[str, list[MarketRelationship]] = defaultdict(list)
    for relationship in relationships:
        by_market[relationship.market_a_id].append(relationship)
        by_market[relationship.market_b_id].append(relationship)

    perf: dict[str, RelationPerformance] = {
        relation.key(): RelationPerformance(
            relation_key=relation.key(),
            relation_type=relation.relation_type,
        )
        for relation in relationships
    }

    closed_trades: list[dict[str, Any]] = []
    for tick in ticks:
        latest_prices[tick.market_id] = tick.yes_mid
        related = by_market.get(tick.market_id, [])
        for relation in related:
            price_a = latest_prices.get(relation.market_a_id)
            price_b = latest_prices.get(relation.market_b_id)
            if price_a is None or price_b is None:
                continue

            signal = _relationship_signal(relation, price_a, price_b)
            if signal is None:
                continue

            key = relation.key()
            position = open_positions.get(key)
            if position is None:
                if signal.edge < entry_threshold:
                    continue
                open_positions[key] = OpenPosition(
                    relation_key=key,
                    relation_type=relation.relation_type,
                    legs=signal.legs,
                    entry_prices={
                        relation.market_a_id: price_a,
                        relation.market_b_id: price_b,
                    },
                    opened_at=tick.ts,
                    fee_per_leg=fee_per_leg,
                )
                continue

            position.events_open += 1
            should_close = signal.exit_metric <= exit_threshold or position.events_open >= max_hold_events
            if not should_close:
                continue

            pnl = _position_pnl(position, latest_prices)
            result = perf[key]
            _apply_pnl(result, pnl)
            closed_trades.append(
                {
                    "relation_key": key,
                    "closed_at": tick.ts.isoformat(),
                    "events_open": position.events_open,
                    "pnl": round(pnl, 6),
                }
            )
            del open_positions[key]

    final_ts = ticks[-1].ts if ticks else datetime.now(timezone.utc)
    for key, position in list(open_positions.items()):
        if any(market_id not in latest_prices for market_id, _ in position.legs):
            continue
        pnl = _position_pnl(position, latest_prices)
        result = perf[key]
        _apply_pnl(result, pnl)
        closed_trades.append(
            {
                "relation_key": key,
                "closed_at": final_ts.isoformat(),
                "events_open": position.events_open,
                "pnl": round(pnl, 6),
            }
        )
        del open_positions[key]

    relation_perf_rows = []
    total_pnl = 0.0
    total_trades = 0
    for row in perf.values():
        if row.trades > 0:
            row.average_pnl = round(row.total_pnl / row.trades, 6)
            row.win_rate = round(row.wins / row.trades, 6)
        row.total_pnl = round(row.total_pnl, 6)
        total_pnl += row.total_pnl
        total_trades += row.trades
        relation_perf_rows.append(asdict(row))
    relation_perf_rows.sort(key=lambda row: row["total_pnl"], reverse=True)

    return {
        "total_pnl": round(total_pnl, 6),
        "total_trades": total_trades,
        "relation_performance": relation_perf_rows,
        "closed_trades": closed_trades[:4000],
    }


def _apply_pnl(result: RelationPerformance, pnl: float) -> None:
    result.trades += 1
    result.total_pnl += pnl
    if pnl >= 0:
        result.wins += 1
    else:
        result.losses += 1


def _position_pnl(position: OpenPosition, latest_prices: dict[str, float]) -> float:
    gross = 0.0
    for market_id, side in position.legs:
        entry = position.entry_prices[market_id]
        close = latest_prices[market_id]
        if side > 0:
            gross += close - entry
        else:
            gross += entry - close
    fees = len(position.legs) * position.fee_per_leg * 2.0
    return gross - fees


def _relationship_signal(
    relation: MarketRelationship,
    price_a: float,
    price_b: float,
) -> RelationSignal | None:
    relation_type = relation.relation_type
    if relation_type == "implication_a_to_b":
        edge = price_a - price_b
        if edge <= 0:
            return RelationSignal(edge=0.0, exit_metric=0.0, legs=[(relation.market_a_id, -1), (relation.market_b_id, 1)])
        return RelationSignal(
            edge=edge,
            exit_metric=max(0.0, edge),
            legs=[(relation.market_a_id, -1), (relation.market_b_id, 1)],
        )

    if relation_type == "implication_b_to_a":
        edge = price_b - price_a
        if edge <= 0:
            return RelationSignal(edge=0.0, exit_metric=0.0, legs=[(relation.market_b_id, -1), (relation.market_a_id, 1)])
        return RelationSignal(
            edge=edge,
            exit_metric=max(0.0, edge),
            legs=[(relation.market_b_id, -1), (relation.market_a_id, 1)],
        )

    if relation_type == "mutual_exclusive":
        edge = (price_a + price_b) - 1.0
        if edge <= 0:
            return RelationSignal(
                edge=0.0,
                exit_metric=0.0,
                legs=[(relation.market_a_id, -1), (relation.market_b_id, -1)],
            )
        return RelationSignal(
            edge=edge,
            exit_metric=max(0.0, edge),
            legs=[(relation.market_a_id, -1), (relation.market_b_id, -1)],
        )

    if relation_type == "semantic_correlation":
        spread = price_a - price_b
        edge = abs(spread)
        if spread >= 0:
            legs = [(relation.market_a_id, -1), (relation.market_b_id, 1)]
        else:
            legs = [(relation.market_a_id, 1), (relation.market_b_id, -1)]
        return RelationSignal(edge=edge, exit_metric=abs(spread), legs=legs)

    return None


def _performance_index(backtest_output: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not backtest_output:
        return {}
    perf_rows = backtest_output.get("relation_performance", [])
    output: dict[str, dict[str, Any]] = {}
    for row in perf_rows:
        if isinstance(row, dict):
            key = str(row.get("relation_key", ""))
            if key:
                output[key] = row
    return output


def _rank_candidate_trades(
    *,
    relationships: list[MarketRelationship],
    latest_prices: dict[str, float],
    metadata_by_id: dict[str, MarketMetadata],
    perf_by_key: dict[str, dict[str, Any]],
    entry_threshold: float,
    top_n: int,
) -> list[dict[str, Any]]:
    ranked: list[dict[str, Any]] = []
    for relation in relationships:
        price_a = latest_prices.get(relation.market_a_id)
        price_b = latest_prices.get(relation.market_b_id)
        if price_a is None or price_b is None:
            continue

        signal = _relationship_signal(relation, price_a, price_b)
        if signal is None or signal.edge <= 0:
            continue
        if signal.edge < (entry_threshold / 2.0):
            continue

        relation_key = relation.key()
        perf = perf_by_key.get(relation_key, {})
        trades = int(perf.get("trades", 0) or 0)
        win_rate = _safe_float(perf.get("win_rate"), 0.5) if trades > 0 else 0.5
        total_pnl = _safe_float(perf.get("total_pnl"), 0.0) if trades > 0 else 0.0

        confidence_weight = 0.6 + relation.confidence * 0.8
        sample_weight = 1.0 + math.log1p(max(0, trades)) * 0.2
        outcome_weight = 1.0 + max(-0.3, min(0.5, win_rate - 0.5))
        pnl_weight = 1.0 + max(-0.3, min(0.4, total_pnl))
        score = signal.edge * confidence_weight * sample_weight * outcome_weight * pnl_weight

        market_a = metadata_by_id.get(relation.market_a_id)
        market_b = metadata_by_id.get(relation.market_b_id)
        ranked.append(
            {
                "score": round(score, 6),
                "edge": round(signal.edge, 6),
                "relation_key": relation_key,
                "relation_type": relation.relation_type,
                "confidence": relation.confidence,
                "semantic_similarity": relation.semantic_similarity,
                "market_a_id": relation.market_a_id,
                "market_b_id": relation.market_b_id,
                "market_a_question": market_a.question if market_a else relation.market_a_id,
                "market_b_question": market_b.question if market_b else relation.market_b_id,
                "market_a_price": round(price_a, 6),
                "market_b_price": round(price_b, 6),
                "suggested_legs": _format_legs(signal.legs, metadata_by_id),
                "rationale": relation.rationale,
                "backtest_trades": trades,
                "backtest_win_rate": round(win_rate, 6),
                "backtest_total_pnl": round(total_pnl, 6),
            }
        )

    ranked.sort(key=lambda row: row["score"], reverse=True)
    return ranked[: max(0, top_n)]


def _format_legs(legs: list[tuple[str, int]], metadata_by_id: dict[str, MarketMetadata]) -> list[str]:
    output: list[str] = []
    for market_id, side in legs:
        action = "LONG YES" if side > 0 else "SHORT YES"
        question = metadata_by_id.get(market_id).question if market_id in metadata_by_id else market_id
        output.append(f"{action}: {question} [{market_id}]")
    return output


def _market_text_blob(market: MarketMetadata) -> str:
    tag_blob = ", ".join(market.tags)
    return (
        f"Question: {market.question}\n"
        f"Description: {market.description}\n"
        f"Tags: {tag_blob}\n"
        f"Venue: {market.venue}"
    )


def _coerce_tags(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw.strip()] if raw.strip() else []
    output: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                token = item.strip()
                if token:
                    output.append(token)
            elif isinstance(item, dict):
                token = str(item.get("name") or item.get("label") or item.get("tag") or "").strip()
                if token:
                    output.append(token)
    return output


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    text = re.sub(r"\s+", " ", text)
    return text


def _coerce_probability(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        token = value.strip()
        if not token:
            return None
        token = token.rstrip("%")
        try:
            numeric = float(token)
        except ValueError:
            return None
    else:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None

    if numeric > 1.0:
        numeric = numeric / 100.0
    return round(_clamp(numeric, 0.0, 1.0), 6)


def _safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def _unique_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        token = value.strip()
        if not token or token in seen:
            continue
        seen.add(token)
        output.append(token)
    return output


def _normalize_question(question: str) -> str:
    lowered = _clean_text(question).lower()
    lowered = re.sub(r"[%,$]", "", lowered)
    return lowered


def _topic_tokens(text: str) -> list[str]:
    stop_words = {
        "the",
        "a",
        "an",
        "to",
        "of",
        "in",
        "on",
        "by",
        "for",
        "and",
        "or",
        "be",
        "is",
        "are",
        "will",
        "with",
        "this",
        "that",
        "from",
        "at",
        "as",
        "it",
    }
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [token for token in tokens if token not in stop_words and len(token) > 2]


def _write_json(path: Path, payload: Any) -> None:
    serialized = json.dumps(payload, indent=2, ensure_ascii=True)
    path.write_text(serialized + "\n", encoding="utf-8")
