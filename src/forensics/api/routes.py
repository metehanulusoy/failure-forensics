"""HTTP routes: run pipeline, list/query traces, analyze, flag."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..analyzer import analyze_trace
from ..models import (
    EvalCase,
    FailureFlag,
    RootCauseAnalysis,
    TraceRecord,
)
from ..pipeline import run_pipeline

if TYPE_CHECKING:
    from .app import AppState

router = APIRouter(prefix="/v1")


class RunRequest(BaseModel):
    document_id: str = Field(min_length=1)
    raw_text: str = Field(min_length=1)
    trace_id: str | None = None


class RunResponse(BaseModel):
    trace: TraceRecord
    final_summary: str | None


@router.post("/runs", response_model=RunResponse, tags=["pipeline"])
async def create_run(req: RunRequest, request: Request) -> RunResponse:
    state: AppState = cast("AppState", request.app.state.app_state)
    final, trace = await run_pipeline(
        state.pipeline,
        document_id=req.document_id,
        raw_text=req.raw_text,
        trace_id=req.trace_id,
    )
    state.store.save_trace(trace)
    return RunResponse(trace=trace, final_summary=final.summary if final else None)


@router.get("/traces", tags=["traces"])
async def list_traces(
    request: Request, limit: int = 50, only_flagged: bool = False
) -> list[dict[str, object]]:
    state: AppState = cast("AppState", request.app.state.app_state)
    return state.store.list_traces(limit=limit, only_flagged=only_flagged)


@router.get("/traces/{trace_id}", response_model=TraceRecord, tags=["traces"])
async def get_trace(trace_id: str, request: Request) -> TraceRecord:
    state: AppState = cast("AppState", request.app.state.app_state)
    trace = state.store.get_trace(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"trace not found: {trace_id}")
    return trace


@router.post(
    "/traces/{trace_id}/analyze",
    response_model=RootCauseAnalysis,
    tags=["analysis"],
)
async def analyze(trace_id: str, request: Request) -> RootCauseAnalysis:
    state: AppState = cast("AppState", request.app.state.app_state)
    trace = state.store.get_trace(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"trace not found: {trace_id}")
    analysis = await analyze_trace(
        trace, client=state.pipeline.client, judge_model=state.judge_model
    )
    state.store.save_analysis(analysis)
    return analysis


@router.get(
    "/traces/{trace_id}/analysis",
    response_model=RootCauseAnalysis,
    tags=["analysis"],
)
async def get_existing_analysis(trace_id: str, request: Request) -> RootCauseAnalysis:
    state: AppState = cast("AppState", request.app.state.app_state)
    analysis = state.store.get_analysis(trace_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="no analysis stored for that trace")
    return analysis


@router.post("/traces/{trace_id}/flag", tags=["feedback"])
async def flag_trace(
    trace_id: str, flag: FailureFlag, request: Request
) -> dict[str, object]:
    state: AppState = cast("AppState", request.app.state.app_state)
    if flag.trace_id != trace_id:
        raise HTTPException(
            status_code=400,
            detail=f"path trace_id={trace_id} disagrees with body trace_id={flag.trace_id}",
        )
    try:
        eval_case = state.store.flag_and_promote_to_eval(flag)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "flagged": True,
        "eval_case_created": eval_case is not None,
        "eval_case_id": eval_case.case_id if eval_case else None,
    }


@router.get("/eval/cases", response_model=list[EvalCase], tags=["feedback"])
async def list_eval_cases(request: Request, limit: int = 100) -> list[EvalCase]:
    state: AppState = cast("AppState", request.app.state.app_state)
    return state.store.list_eval_cases(limit=limit)
