"""Real Yosys synthesis scaling and real VCD parser tests."""

from __future__ import annotations

from pathlib import Path

from backend.eda.iverilog_runner import IcarusRunner
from backend.eda.vcd_parser import parse_vcd_file
from backend.eda.yosys_runner import YosysRunner
from backend.schemas import FIRSpec


def test_yosys_synthesis_scales_monotonically() -> None:
    """Real Yosys cell counts and flip-flops must grow from 8b/4t to 16b/8t."""
    ys = YosysRunner(timeout_s=120.0)
    rep_small = ys.synthesize_fir(
        FIRSpec(name="fir_8b_4t", data_w=8, coeff_w=8, out_w=8, coeffs=[1, 2, 2, 1], out_shift=2)
    )
    rep_med = ys.synthesize_fir(
        FIRSpec(
            name="fir_16b_8t",
            data_w=16,
            coeff_w=16,
            out_w=16,
            coeffs=[1, 2, 3, 4, 4, 3, 2, 1],
            out_shift=4,
        )
    )
    assert rep_small.total_gate_cells > 0
    assert rep_small.flip_flop_count > 0
    assert rep_med.total_gate_cells > rep_small.total_gate_cells
    assert rep_med.flip_flop_count > rep_small.flip_flop_count
    assert "yosys" in rep_med.yosys_version.lower()


def test_vcd_parser_extracts_real_dut_signals(tmp_path: Path) -> None:
    """Run real Icarus Verilog, emit waves.vcd, and verify structured signal parsing."""
    vcd_path = tmp_path / "test_waves.vcd"
    spec = FIRSpec(
        name="fir_vcd_test",
        data_w=16,
        coeff_w=16,
        out_w=16,
        coeffs=[1, 2, 3, 4, 4, 3, 2, 1],
        out_shift=4,
        num_vectors=32,
    )
    runner = IcarusRunner()
    rep = runner.verify_fir(spec, run_lint=False, save_vcd_to=vcd_path)
    assert rep.passed
    assert vcd_path.is_file()

    wf = parse_vcd_file(vcd_path)
    for sig in ("clk", "rst_n", "in_valid", "in_data", "out_valid", "out_data"):
        assert sig in wf.signals, f"Missing signal {sig}"
        assert len(wf.signals[sig].transitions) >= 2
    assert wf.end_time > 0
