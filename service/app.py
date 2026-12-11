"""HTTP service around the triage agent, with Prometheus metrics.

The load tests in guruambati/llm-performance-lab drive this service.

    uvicorn service.app:app --port 8080
    MODEL_LATENCY_MS=120 uvicorn service.app:app   # simulate model think time per step

Run a single worker when load testing: each worker process keeps its own metrics registry.
"""
from __future__ import annotations

import os
import random
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

from triage_agent.agent import run_agent
from triage_agent.models import ReferencePolicy
from triage_agent.tools import _reports

app = FastAPI(title="Detonation triage agent")

REQUESTS = Counter("triage_requests_total", "Triage requests", ["status"])
VERDICTS = Counter("triage_verdicts_total", "Verdicts returned", ["verdict"])
LATENCY = Histogram("triage_latency_seconds", "End-to-end triage latency",
                    buckets=(0.01, 0.025, 0.05, 0.075, 0.1, 0.125, 0.15, 0.2,
                             0.25, 0.3, 0.4, 0.5, 0.75, 1, 2, 5))
STEPS = Histogram("triage_tool_steps", "Tool calls per triage", buckets=(1, 2, 3, 4, 5, 6, 8))
TOKENS = Counter("triage_tokens_total", "Estimated tokens", ["direction"])


class JitteredPolicy(ReferencePolicy):
    """Reference policy with lognormal think time, so load tests see realistic tails."""

    def __init__(self, mean_ms: float):
        super().__init__()
        self.mean_ms = mean_ms

    def next_action(self, state):
        if self.mean_ms > 0:
            time.sleep(random.lognormvariate(0, 0.5) * self.mean_ms / 1000)
        return super().next_action(state)


class TriageRequest(BaseModel):
    sample_id: str


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "samples": len(_reports())}


@app.get("/v1/samples")
def samples() -> list[str]:
    return sorted(_reports())


@app.post("/v1/triage")
def triage(req: TriageRequest) -> dict:
    if req.sample_id not in _reports():
        REQUESTS.labels("not_found").inc()
        raise HTTPException(status_code=404, detail="unknown sample_id")
    model = JitteredPolicy(float(os.environ.get("MODEL_LATENCY_MS", "0")))
    with LATENCY.time():
        traj = run_agent(req.sample_id, model)
    if traj.final is None:
        REQUESTS.labels("agent_error").inc()
        raise HTTPException(status_code=500, detail=traj.error)
    REQUESTS.labels("ok").inc()
    VERDICTS.labels(traj.final["verdict"]).inc()
    STEPS.observe(len(traj.steps))
    TOKENS.labels("input").inc(traj.input_tokens)
    TOKENS.labels("output").inc(traj.output_tokens)
    return {"sample_id": req.sample_id, **traj.final, "steps": len(traj.steps),
            "latency_ms": round(traj.latency_ms, 2)}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)
