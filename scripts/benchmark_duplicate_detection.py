"""Benchmark pg_trgm candidate retrieval against the production Python matcher.

Uses an isolated temporary table and deterministic synthetic RU/EN headlines.
No production article data is read or modified.

Run after migrations:
    python -m scripts.benchmark_duplicate_detection --pairs 5000
"""

import argparse
import asyncio
import json
import random
import re
import time
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings
from app.sources.urls import normalize_title, normalized_title_similarity

TRIGRAM_THRESHOLDS = (0.1, 0.2, 0.3)
DEFAULT_TITLE_THRESHOLD = 0.92


@dataclass(frozen=True)
class Pair:
    incoming: str
    candidate: str
    is_duplicate: bool


def make_pairs(count: int, seed: int = 417) -> list[Pair]:
    rng = random.Random(seed)
    english = [
        "Central bank keeps interest rates unchanged after policy meeting",
        "European Commission announces new digital markets regulation",
        "Technology company reports quarterly revenue growth",
        "Oil prices rise after latest OPEC production decision",
        "Government approves new energy infrastructure investment",
    ]
    russian = [
        "Центральный банк сохранил ключевую ставку без изменений",
        "Еврокомиссия представила новые правила цифровых рынков",
        "Технологическая компания сообщила о росте квартальной выручки",
        "Цены на нефть выросли после решения ОПЕК по добыче",
        "Правительство одобрило инвестиции в энергетическую инфраструктуру",
    ]
    bases = english + russian
    pairs: list[Pair] = []
    for index in range(count):
        base = bases[index % len(bases)]
        if rng.random() < 0.65:
            mutation = rng.choice(
                [
                    lambda value: value + " — подробности",
                    lambda value: value.replace("new ", "").replace("новые ", ""),
                    lambda value: value.replace("announces", "announced").replace("сохранил", "оставил"),
                    lambda value: value.upper(),
                    lambda value: re.sub(r"\\s+", " ", value),
                ]
            )
            pairs.append(Pair(mutation(base), base, True))
        else:
            other = bases[(index + rng.randint(1, len(bases) - 1)) % len(bases)]
            pairs.append(Pair(base, other, False))
    return pairs


def python_baseline(
    pairs: list[Pair],
    *,
    similarity_threshold: float = DEFAULT_TITLE_THRESHOLD,
) -> set[tuple[int, int]]:
    """Return paired candidates accepted by the exact production title matcher."""
    return {
        (index, index)
        for index, pair in enumerate(pairs)
        if normalized_title_similarity(
            normalize_title(pair.incoming),
            normalize_title(pair.candidate),
            similarity_threshold,
        ) >= similarity_threshold
    }


async def run(
    pairs_count: int,
    *,
    similarity_threshold: float = DEFAULT_TITLE_THRESHOLD,
) -> dict[str, object]:
    engine = create_async_engine(get_settings().database_url_value)
    pairs = make_pairs(pairs_count)
    baseline_started = time.perf_counter()
    python_matches = python_baseline(
        pairs,
        similarity_threshold=similarity_threshold,
    )
    python_wall_ms = (time.perf_counter() - baseline_started) * 1000

    try:
        async with engine.begin() as connection:
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
            await connection.execute(text("""
                CREATE TEMP TABLE duplicate_benchmark (
                    pair_id integer PRIMARY KEY,
                    candidate_title text NOT NULL
                ) ON COMMIT DROP
            """))
            await connection.execute(
                text("""
                    INSERT INTO duplicate_benchmark (pair_id, candidate_title)
                    VALUES (:pair_id, :candidate)
                """),
                [
                    {"pair_id": index, "candidate": pair.candidate}
                    for index, pair in enumerate(pairs)
                ],
            )
            await connection.execute(text(
                "CREATE INDEX duplicate_benchmark_trgm "
                "ON duplicate_benchmark USING gin (lower(candidate_title) gin_trgm_ops)"
            ))
            await connection.execute(text("ANALYZE duplicate_benchmark"))

            incoming_titles = [pair.incoming for pair in pairs]
            results: dict[str, object] = {}
            total_possible = len(pairs) * len(pairs)
            for trigram_threshold in TRIGRAM_THRESHOLDS:
                await connection.execute(
                    text("SELECT set_config('pg_trgm.similarity_threshold', :value, true)"),
                    {"value": str(trigram_threshold)},
                )
                query_started = time.perf_counter()
                rows = (
                    await connection.execute(
                        text("""
                            WITH inputs AS (
                                SELECT title, ordinality::integer AS input_id
                                FROM unnest(CAST(:incoming_titles AS text[]))
                                     WITH ORDINALITY AS item(title, ordinality)
                            )
                            SELECT inputs.input_id, candidates.pair_id
                            FROM inputs
                            CROSS JOIN LATERAL (
                                SELECT pair_id
                                FROM duplicate_benchmark
                                WHERE lower(candidate_title) % lower(inputs.title)
                            ) AS candidates
                        """),
                        {"incoming_titles": incoming_titles},
                    )
                ).all()
                query_wall_ms = (time.perf_counter() - query_started) * 1000
                retrieved = {(row.input_id - 1, row.pair_id) for row in rows}
                true_positives = python_matches & retrieved
                recall = (
                    len(true_positives) / len(python_matches)
                    if python_matches else 1.0
                )
                results[str(trigram_threshold)] = {
                    "query_wall_ms": round(query_wall_ms, 3),
                    "retrieved_candidates": len(retrieved),
                    "python_match_pairs": len(python_matches),
                    "python_match_recall": round(recall, 4),
                    "candidate_reduction_pct": round(
                        (1 - len(retrieved) / total_possible) * 100, 2
                    ) if total_possible else 0.0,
                }

            await connection.execute(
                text("SELECT set_config('pg_trgm.similarity_threshold', '0.1', true)")
            )
            explain = (
                await connection.execute(
                    text("""
                        EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)
                        SELECT pair_id FROM duplicate_benchmark
                        WHERE lower(candidate_title) % lower(:title)
                    """),
                    {"title": pairs[0].incoming},
                )
            ).scalar_one()
            return {
                "pairs": len(pairs),
                "labelled_duplicate_pairs": sum(pair.is_duplicate for pair in pairs),
                "python_match_threshold": similarity_threshold,
                "python_baseline": {
                    "wall_ms": round(python_wall_ms, 3),
                    "accepted_pairs": len(python_matches),
                    "candidate_comparisons": len(pairs),
                },
                "pg_trgm_prefilter": results,
                "explain_analyze_at_trigram_threshold_0_1": explain,
                "note": (
                    "Recall is measured against the production normalized-title matcher "
                    "for each labelled incoming/candidate pair. Synthetic labels are not "
                    "human-reviewed production truth. pg_trgm remains a candidate prefilter, "
                    "not a replacement for Python verification."
                ),
            }
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=5000)
    parser.add_argument(
        "--similarity-threshold",
        type=float,
        default=DEFAULT_TITLE_THRESHOLD,
        help="Production Python title-similarity threshold (default: 0.92)",
    )
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be positive")
    if not 0 < args.similarity_threshold <= 1:
        parser.error("--similarity-threshold must be in (0, 1]")
    print(json.dumps(
        asyncio.run(run(args.pairs, similarity_threshold=args.similarity_threshold)),
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
