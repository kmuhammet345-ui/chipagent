"""Closed-loop automatic RTL repair tests for all 3 realistic injected bugs."""

from __future__ import annotations

import pytest

from backend.repair import AutoRepairEngine, BugType, inject_bug
from backend.rtl import generate_fir_verilog
from backend.schemas import FIRSpec


@pytest.mark.parametrize(
    ("bug_type", "expected_diag"),
    [
        ("missing_signed", "MISSING_SIGNED_ARITH"),
        ("acc_truncation", "ACC_WIDTH_TRUNCATION"),
        ("out_valid_latency", "OUT_VALID_LATENCY_MISMATCH"),
    ],
)
def test_auto_repair_fixes_injected_bug_to_256_of_256(
    bug_type: BugType,
    expected_diag: str,
) -> None:
    spec = FIRSpec(
        name="fir_filter",
        data_w=16,
        coeff_w=16,
        out_w=16,
        coeffs=[1, 2, 3, 4, 4, 3, 2, 1],
        out_shift=4,
        signed=True,
        saturate=True,
        num_vectors=256,
        seed=42,
    )
    clean_rtl = generate_fir_verilog(spec)
    faulty_rtl = inject_bug(clean_rtl, spec, bug_type)

    engine = AutoRepairEngine()
    rep = engine.repair(spec, faulty_rtl, bug_name=bug_type, max_iterations=5)

    # Confirm the injected bug truly broke real Icarus simulation before repair
    assert rep.initial_matched < rep.total_vectors
    assert rep.history[0].diagnostic_class == expected_diag

    # Confirm closed-loop repair converged to 256/256 (100%) and 0 Verilator warnings
    assert rep.converged
    assert rep.final_matched == 256
    assert rep.total_vectors == 256
    assert rep.final_lint_warnings == 0
    assert rep.iterations_taken >= 2
