"""Real EDA toolchain version and Hello World Verilog tests."""

from __future__ import annotations

from backend.eda.iverilog_runner import IcarusRunner
from backend.eda.toolchain import probe_tool_versions


def test_four_eda_tools_report_real_versions() -> None:
    versions = probe_tool_versions()
    assert "icarus" in versions.iverilog.lower()
    assert "icarus" in versions.vvp.lower()
    assert "verilator" in versions.verilator.lower()
    assert "yosys" in versions.yosys.lower()


def test_hello_world_verilog_adder() -> None:
    """Compile and run a minimal 8-bit adder module on real iverilog + vvp."""
    rtl = """`timescale 1ns/1ps
module hello_adder (
    input  wire [7:0] a,
    input  wire [7:0] b,
    output wire [8:0] sum
);
    assign sum = {1'b0, a} + {1'b0, b};
endmodule
"""
    tb = """`timescale 1ns/1ps
module tb_hello_adder;
    reg  [7:0] a, b;
    wire [8:0] sum;
    hello_adder dut(.a(a), .b(b), .sum(sum));
    initial begin
        a = 8'd25; b = 8'd17; #5;
        if (sum === 9'd42) $display("HELLO_WORLD: PASS (%0d + %0d = %0d)", a, b, sum);
        else $display("HELLO_WORLD: FAIL (got %0d)", sum);
        $finish;
    end
endmodule
"""
    runner = IcarusRunner()
    stdout, _, prov = runner.run_raw(rtl, tb)
    assert "HELLO_WORLD: PASS (25 + 17 = 42)" in stdout
    assert len(prov.rtl_sha256) == 64
