"""End-to-end real Icarus Verilog + Verilator bit-exact FIR verification tests."""

from __future__ import annotations

from backend.eda.iverilog_runner import IcarusRunner
from backend.schemas import FIRSpec


def test_fir_16bit_8tap_symmetric_bitexact_and_lint_clean() -> None:
    """16-bit 8-tap signed symmetric FIR: 256/256 bit-exact match + 0 Verilator warnings."""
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
    runner = IcarusRunner()
    report = runner.verify_fir(spec, run_lint=True)

    assert report.lint_report is not None
    assert report.lint_report.warning_count == 0, report.lint_report.raw_output
    assert report.lint_report.error_count == 0, report.lint_report.raw_output
    assert report.lint_report.passed
    assert report.matched_vectors == 256
    assert report.total_vectors == 256
    assert report.match_pct == 100.0
    assert report.passed
    assert "SELF_CHECK: PASS" in report.self_check_banner


def test_fir_12bit_4tap_negative_coeffs_bitexact_and_lint_clean() -> None:
    """12-bit 4-tap signed FIR with negative taps: 256/256 bit-exact + 0 Verilator warnings."""
    spec = FIRSpec(
        name="fir_filter_neg",
        data_w=12,
        coeff_w=12,
        out_w=12,
        coeffs=[-2, 5, 5, -2],
        out_shift=2,
        signed=True,
        saturate=True,
        num_vectors=256,
        seed=1337,
    )
    runner = IcarusRunner()
    report = runner.verify_fir(spec, run_lint=True)

    assert report.lint_report is not None
    assert report.lint_report.warning_count == 0, report.lint_report.raw_output
    assert report.lint_report.error_count == 0, report.lint_report.raw_output
    assert report.matched_vectors == 256
    assert report.total_vectors == 256
    assert report.passed
