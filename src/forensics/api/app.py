"""FastAPI application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI

from ..llm_client import LLMClient
from ..pipeline import Pipeline
from ..storage import TraceStore
from .routes import router


@dataclass
class AppState:
    pipeline: Pipeline
    store: TraceStore
    judge_model: str


def create_app(state: AppState) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
        try:
            yield
        finally:
            await state.pipeline.client.aclose()
            if isinstance(state.pipeline.client, LLMClient):
                pass  # already closed above

    app = FastAPI(
        title="failure-forensics",
        version="0.1.0",
        description="Multi-step AI pipeline observability with LLM-driven root-cause analysis.",
        lifespan=lifespan,
    )
    app.state.app_state = state
    app.include_router(router)

    @app.get("/health", tags=["meta"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
