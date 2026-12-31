"""Stage 1 verification script: tool versions, Hello World, Verilator lint, 256/256 FIR."""

from __future__ import annotations

import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.eda.iverilog_runner import IcarusRunner
from backend.eda.toolchain import probe_tool_versions
from backend.rtl import generate_fir_verilog
from backend.schemas import FIRSpec


def main() -> None:
    out_dir = PROJECT_ROOT / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=== 1) REAL OSS CAD SUITE TOOL VERSIONS ===")
    versions = probe_tool_versions()
    print(json.dumps(versions.model_dump(), indent=2))

    print("\n=== 2) HELLO WORLD VERILOG SIMULATION ===")
    runner = IcarusRunner()
    hw_rtl = """`timescale 1ns/1ps
module hello_adder (
    input  wire [7:0] a,
    input  wire [7:0] b,
    output wire [8:0] sum
);
    assign sum = {1'b0, a} + {1'b0, b};
endmodule
"""
    hw_tb = """`timescale 1ns/1ps
module tb_hello_adder;
    reg  [7:0] a, b;
    wire [8:0] sum;
    hello_adder dut(.a(a), .b(b), .sum(sum));
    initial begin
        a = 8'd25; b = 8'd17; #5;
        $display("HELLO_WORLD: %0d + %0d = %0d", a, b, sum);
        $finish;
    end
endmodule
"""
    hw_out, _, _ = runner.run_raw(hw_rtl, hw_tb)
    print(hw_out.strip())

    print("\n=== 3) 16-BIT 8-TAP SIGNED FIR BIT-EXACT VERIFICATION (256 VECTORS) ===")
    spec1 = FIRSpec(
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
    rtl1 = generate_fir_verilog(spec1)
    (out_dir / "stage1_fir_filter.v").write_text(rtl1, encoding="utf-8")
    rep1 = runner.verify_fir(spec1, run_lint=True, save_vcd_to=out_dir / "stage1_waves.vcd")
    print(json.dumps(rep1.model_dump(), indent=2))

    print("\n=== 4) 12-BIT 4-TAP SIGNED FIR (NEGATIVE COEFFS, 256 VECTORS) ===")
    spec2 = FIRSpec(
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
    rep2 = runner.verify_fir(spec2, run_lint=True)
    print(json.dumps({
        "matched": f"{rep2.matched_vectors}/{rep2.total_vectors}",
        "match_pct": rep2.match_pct,
        "acc_width": rep2.acc_width,
        "lint_warnings": rep2.lint_report.warning_count if rep2.lint_report else None,
        "lint_errors": rep2.lint_report.error_count if rep2.lint_report else None,
        "self_check_banner": rep2.self_check_banner,
    }, indent=2))


if __name__ == "__main__":
    main()
