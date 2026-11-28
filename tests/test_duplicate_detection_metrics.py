import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.repositories.duplicates import record_duplicate_candidates_for_articles


class FakeResult:
    def __init__(self, values):
        self.values = values

    def __iter__(self):
        return iter(self.values)

    def all(self):
        return self.values


@pytest.mark.asyncio
async def test_duplicate_detection_logs_stage_timings_without_article_content(caplog):
    article_id = uuid4()
    candidate_id = uuid4()
    source_id = uuid4()
    incoming = SimpleNamespace(
        id=article_id,
        source_id=source_id,
        title="PRIVATE INCOMING HEADLINE",
        canonical_url="https://example.com/story",
        content_hash=None,
    )
    candidate = SimpleNamespace(
        id=candidate_id,
        source_id=uuid4(),
        title="PRIVATE CANDIDATE HEADLINE",
        canonical_url="https://example.com/story",
        content_hash=None,
    )
    session = SimpleNamespace(
        scalars=AsyncMock(side_effect=[FakeResult([candidate]), FakeResult([])])
    )

    with caplog.at_level(logging.INFO, logger="app.repositories.duplicates"):
        created = await record_duplicate_candidates_for_articles(session, [incoming])

    assert created == 0
    assert "Duplicate detection completed" in caplog.text
    assert "incoming_articles=1" in caplog.text
    assert "candidates=1" in caplog.text
    assert "candidate_comparisons=1" in caplog.text
    assert "candidate_query_ms=" in caplog.text
    assert "comparison_ms=" in caplog.text
    assert "insert_ms=" in caplog.text
    assert "PRIVATE" not in caplog.text
