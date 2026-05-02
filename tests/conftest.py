from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from forensics.llm_client import LLMClient
from forensics.models import (
    SpanRecord,
    StepStatus,
    TraceRecord,
)
from forensics.storage import TraceStore


@pytest.fixture
def store(tmp_path: Path) -> TraceStore:
    return TraceStore(tmp_path / "f.sqlite3", tmp_path / "traces")


def make_span(
    *,
    span_id: str,
    trace_id: str,
    name: str,
    status: StepStatus = StepStatus.OK,
    confidence: float | None = 0.9,
    duration_ms: int = 50,
    output: dict | None = None,
    input_: dict | None = None,
) -> SpanRecord:
    started = datetime.now(UTC)
    return SpanRecord(
        span_id=span_id,
        trace_id=trace_id,
        name=name,
        started_at=started,
        ended_at=started,
        duration_ms=duration_ms,
        status=status,
        confidence=confidence,
        input=input_ or {},
        output=output or {},
    )


def make_trace(*, trace_id: str = "t1", spans: list[SpanRecord] | None = None) -> TraceRecord:
    started = datetime.now(UTC)
    spans_list = spans or [
        make_span(span_id="s1", trace_id=trace_id, name="intake",
                  input_={"raw_text": "hello"}, output={"raw_text": "hello"}),
        make_span(span_id="s2", trace_id=trace_id, name="extraction"),
        make_span(span_id="s3", trace_id=trace_id, name="classification",
                  output={"label": "billing"}),
        make_span(span_id="s4", trace_id=trace_id, name="summarization"),
    ]
    return TraceRecord(
        trace_id=trace_id,
        started_at=started,
        ended_at=started,
        duration_ms=200,
        status=StepStatus.OK,
        spans=spans_list,
        final_output={"summary": "ok"},
    )


def make_llm_client(handler) -> LLMClient:
    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return LLMClient(api_key="test", client=transport, max_retries=0)


def chat_response(content: str, prompt_tokens: int = 5, completion_tokens: int = 5) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        },
    )
