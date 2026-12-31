"""FastAPI backend for ChipAgent (REST + real-time SSE RTL auto-repair stream)."""

from __future__ import annotations

import asyncio
import json
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from backend.agent import ChipAgentOrchestrator
from backend.schemas import (
    ParseRequest,
    ParseResponse,
    RepairIteration,
    RepairRequest,
    SynthesizeRequest,
    SynthesizeResponse,
    ToolVersions,
    VerifyRequest,
    VerifyResponse,
)

app = FastAPI(
    title="ChipAgent API",
    version="0.3.0",
    description=(
        "Autonomous digital RTL design, bit-exact verification, closed-loop auto-repair, "
        "and Yosys synthesis API backed by Icarus Verilog 14.0, Verilator 5.055, and Yosys 0.72+. "
        "100% functional in deterministic mode without any API key."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

orchestrator = ChipAgentOrchestrator()


def _sse_event(event_name: str, data: dict) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.get("/health", tags=["system"])
def health() -> dict:
    """Report deterministic-mode readiness, OSS CAD Suite root, and optional Gemini flag."""
    return {
        "status": "ok",
        "deterministic_mode": True,
        "gemini_enabled": orchestrator.gemini.is_available,
        "oss_cad_root": str(orchestrator.oss_cad_root),
        "supported_bugs": ["missing_signed", "acc_truncation", "out_valid_latency", "random"],
    }


@app.get("/toolchain", response_model=ToolVersions, tags=["system"])
def toolchain() -> ToolVersions:
    """Return real version strings from iverilog, vvp, verilator, and yosys."""
    try:
        return orchestrator.get_toolchain()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/parse", response_model=ParseResponse, tags=["agent"])
def parse_prompt(req: ParseRequest) -> ParseResponse:
    """Parse TR/EN hardware design, synthesis, or bug-repair prompt (deterministic-first)."""
    return orchestrator.parse_prompt(req.prompt, allow_gemini=req.allow_gemini)


@app.post("/verify", response_model=VerifyResponse, tags=["verification"])
def verify(req: VerifyRequest) -> VerifyResponse:
    """Generate parametric FIR RTL + golden model and verify on real iverilog/vvp + Verilator."""
    try:
        return orchestrator.verify(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/synthesize", response_model=SynthesizeResponse, tags=["synthesis"])
def synthesize(req: SynthesizeRequest) -> SynthesizeResponse:
    """Run real Yosys synthesis and return RTL/gate-level FF, cell, and wire statistics."""
    try:
        return orchestrator.synthesize(req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/repair", tags=["repair"])
async def repair_stream(req: RepairRequest) -> StreamingResponse:
    """Inject a realistic RTL bug and stream closed-loop diagnosis/patch/re-verify via SSE."""
    resolved_bug, spec, parser_mode, warnings = orchestrator.resolve_repair_request(req)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, dict] | None] = asyncio.Queue()

    def _on_iteration(it: RepairIteration) -> None:
        loop.call_soon_threadsafe(
            queue.put_nowait,
            ("iteration", it.model_dump()),
        )

    def _run_worker() -> None:
        try:
            payload = orchestrator.repair(
                req=req,
                on_iteration=_on_iteration,
                resolved_bug_override=resolved_bug,
                resolved_spec_override=spec,
                parser_mode=parser_mode,
                warnings=warnings,
            )
            loop.call_soon_threadsafe(
                queue.put_nowait,
                ("completed", payload.model_dump()),
            )
        except Exception as exc:
            loop.call_soon_threadsafe(
                queue.put_nowait,
                ("error", {"message": str(exc)}),
            )
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    async def event_generator() -> AsyncGenerator[str, None]:
        yield _sse_event(
            "started",
            {
                "bug_type_resolved": resolved_bug,
                "parser_mode": parser_mode,
                "spec": spec.model_dump(),
                "warnings": warnings,
                "gemini_enabled": orchestrator.gemini.is_available,
            },
        )
        worker_task = asyncio.create_task(asyncio.to_thread(_run_worker))
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                ev_name, data = item
                yield _sse_event(ev_name, data)
        finally:
            await worker_task

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
