"""Automated tests for ChipAgent deterministic parser, optional Gemini, and FastAPI SSE API."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from backend.agent import GeminiOptionalAdapter, parse_command_deterministic
from backend.main import app


def test_deterministic_parser_verify_repair_synthesize_and_warnings() -> None:
    # 1) Verify command with explicit Turkish coefficients + auto ACC_W info warning
    cmd1, ok1, w1 = parse_command_deterministic("16-bit 8-tap signed FIR, katsayılar 1 2 3 4 4 3 2 1")
    assert ok1
    assert cmd1.intent == "verify"
    assert cmd1.spec.data_w == 16
    assert cmd1.spec.coeffs == [1, 2, 3, 4, 4, 3, 2, 1]
    assert any("ACC_W" in w for w in w1)

    # 2) Repair command in English
    cmd2, ok2, _ = parse_command_deterministic("inject acc_truncation bug and repair it")
    assert ok2
    assert cmd2.intent == "repair"
    assert cmd2.bug_type == "acc_truncation"

    # 3) Negative coeffs with unsigned triggers hardware-aware override warning
    cmd3, ok3, w3 = parse_command_deterministic("12-bit unsigned FIR, coeffs=[-2, 5, 5, -2], shift=2")
    assert ok3
    assert cmd3.spec.signed is True
    assert any("Negative coefficients" in w for w in w3)

    # 4) Synthesis command
    cmd4, ok4, _ = parse_command_deterministic("24-bit 16-tap FIR sentezle, yosys alan raporu")
    assert ok4
    assert cmd4.intent == "synthesize"
    assert cmd4.spec.data_w == 24
    assert len(cmd4.spec.coeffs) == 16


def test_gemini_adapter_silently_disabled_without_key(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    adapter = GeminiOptionalAdapter()
    assert not adapter.is_available
    assert adapter.parse_free_text("tasarla") is None


def test_fastapi_health_toolchain_parse_verify_synthesize() -> None:
    client = TestClient(app)

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["deterministic_mode"] is True

    r_tools = client.get("/toolchain")
    assert r_tools.status_code == 200
    tools = r_tools.json()
    assert "icarus" in tools["iverilog"].lower()
    assert "verilator" in tools["verilator"].lower()
    assert "yosys" in tools["yosys"].lower()

    r_parse = client.post(
        "/parse",
        json={"prompt": "16-bit 8-tap signed FIR, katsayılar 1 2 3 4 4 3 2 1"},
    )
    assert r_parse.status_code == 200
    assert r_parse.json()["parser_mode"] == "deterministic"

    r_verify = client.post("/verify", json={"include_vcd": True})
    assert r_verify.status_code == 200
    v = r_verify.json()
    assert v["verification"]["matched_vectors"] == 256
    assert v["verification"]["total_vectors"] == 256
    assert v["verification"]["lint_report"]["warning_count"] == 0
    assert v["waveform"] is not None

    r_synth = client.post("/synthesize", json={})
    assert r_synth.status_code == 200
    s = r_synth.json()["synthesis"]
    assert s["total_gate_cells"] > 0
    assert s["flip_flop_count"] > 0


def test_fastapi_repair_sse_acc_truncation_reaches_256_of_256() -> None:
    client = TestClient(app)
    events: list[tuple[str, dict]] = []
    with client.stream(
        "POST",
        "/repair",
        json={
            "bug_type": "acc_truncation",
            "include_vcd": True,
            "include_synthesis": True,
            "allow_gemini": False,
        },
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        current_ev = None
        for line in resp.iter_lines():
            if line.startswith("event: "):
                current_ev = line.split("event: ", 1)[1].strip()
            elif line.startswith("data: ") and current_ev:
                events.append((current_ev, json.loads(line.split("data: ", 1)[1])))
                current_ev = None

    names = [e[0] for e in events]
    assert names[0] == "started"
    assert names[-1] == "completed"
    iters = [d for n, d in events if n == "iteration"]
    assert len(iters) >= 2
    assert iters[0]["matched_vectors"] == 206
    assert iters[0]["lint_warnings"] == 8
    assert iters[0]["diagnostic_class"] == "ACC_WIDTH_TRUNCATION"
    assert iters[-1]["matched_vectors"] == 256
    assert iters[-1]["lint_warnings"] == 0
    assert iters[-1]["diagnostic_class"] == "VERIFIED_CLEAN"
    final_data = events[-1][1]
    assert final_data["report"]["converged"] is True
    assert final_data["synthesis"]["total_gate_cells"] > 0
