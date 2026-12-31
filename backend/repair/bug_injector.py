"""Realistic Verilog RTL bug injector for benchmarking closed-loop auto-repair."""

from __future__ import annotations

import re
from typing import Literal

from backend.golden.fixed_point import compute_acc_width
from backend.schemas import FIRSpec

BugType = Literal["missing_signed", "acc_truncation", "out_valid_latency"]


def inject_bug(rtl_source: str, spec: FIRSpec, bug_type: BugType) -> str:
    """Inject one realistic hardware bug into a valid ChipAgent FIR RTL module."""
    if bug_type == "missing_signed":
        # Classic Verilog bug: unsigned multiplication & logical right-shift inside signed datapath
        broken = rtl_source
        broken = re.sub(
            r"wire\s+signed\s+\[(\d+:0)\]\s+(prod_\d+|acc|shifted);",
            r"wire [\1] \2;",
            broken,
        )
        broken = re.sub(
            r"\$signed\(\{\{(\d+)\{([A-Za-z0-9_\[\]]+)\[\d+\]\}\},\s*([A-Za-z0-9_\[\]]+)\}\)",
            r"{\1'd0, \3}",
            broken,
        )
        broken = re.sub(
            r"\$signed\(\{\{(\d+)\{(prod_\d+)\[\d+\]\}\},\s*(prod_\d+)\}\)",
            r"{\1'd0, \3}",
            broken,
        )
        broken = broken.replace("assign shifted = acc >>>", "assign shifted = acc >>")
        # Also make OUT_MAX / OUT_MIN / quantized unsigned-compare style for true unsigned bug
        broken = broken.replace(
            "localparam signed [", "localparam ["
        ).replace(
            "reg signed [", "reg ["
        )
        broken = re.sub(r"\$signed\((\{[^;]+\})\);", r"\1;", broken)
        if broken == rtl_source:
            raise ValueError("Failed to inject 'missing_signed' bug into RTL.")
        return broken

    if bug_type == "acc_truncation":
        # Realistic bit-width sizing bug: shrink accumulator to OUT_W + 2 bits, truncating products!
        acc_w = compute_acc_width(spec.data_w, spec.coeff_w, len(spec.coeffs))
        trunc_w = min(acc_w - 6, max(spec.out_w + 2, 18))
        if trunc_w >= acc_w:
            raise ValueError(f"Cannot shrink acc_w={acc_w} to trunc_w={trunc_w}")
        broken = rtl_source
        broken = broken.replace(
            f"wire signed [{acc_w-1}:0] acc;",
            f"wire signed [{trunc_w-1}:0] acc;",
        )
        broken = broken.replace(
            f"wire signed [{acc_w-1}:0] shifted;",
            f"wire signed [{trunc_w-1}:0] shifted;",
        )
        # Truncate every extended product term down to [trunc_w-1:0] inside acc assignment
        def _trunc_acc_line(m: re.Match[str]) -> str:
            terms = list(dict.fromkeys(re.findall(r"prod_\d+", m.group(1))))
            sliced = " + ".join(f"$signed({t}[{trunc_w-1}:0])" for t in terms)
            return f"assign acc = {sliced};"

        broken = re.sub(r"assign acc = ([^;]+);", _trunc_acc_line, broken)
        # Shrink OUT_MAX / OUT_MIN to trunc_w bits so it compiles cleanly under iverilog
        hi_fill = trunc_w - spec.out_w + 1
        out_max_new = f"{{{hi_fill}'d0, {{{spec.out_w-1}{{1'b1}}}}}}"
        out_min_new = f"{{{{{hi_fill}{{1'b1}}}}, {{{spec.out_w-1}{{1'b0}}}}}}"
        broken = re.sub(
            rf"localparam signed \[{acc_w-1}:0\] OUT_MAX = \$signed\([^;]+;",
            f"localparam signed [{trunc_w-1}:0] OUT_MAX = $signed({out_max_new});",
            broken,
        )
        broken = re.sub(
            rf"localparam signed \[{acc_w-1}:0\] OUT_MIN = \$signed\([^;]+;",
            f"localparam signed [{trunc_w-1}:0] OUT_MIN = $signed({out_min_new});",
            broken,
        )
        if broken == rtl_source:
            raise ValueError("Failed to inject 'acc_truncation' bug into RTL.")
        return broken

    if bug_type == "out_valid_latency":
        # Realistic control/datapath mismatch: extra 1-cycle register on out_valid only
        broken = rtl_source
        broken = broken.replace(
            "    output reg                   out_valid,",
            "    output reg                   out_valid,",
        )
        # Declare delayed valid reg before always @(posedge clk)
        broken = broken.replace(
            "    always @(posedge clk) begin",
            "    reg out_valid_d1;\n\n    always @(posedge clk) begin",
            1,
        )
        broken = broken.replace(
            "            out_valid <= 1'b0;\n            out_data",
            "            out_valid_d1 <= 1'b0;\n            out_valid    <= 1'b0;\n            out_data",
        )
        broken = broken.replace(
            "            out_valid <= 1'b1;\n            out_data  <= quantized;",
            "            out_valid_d1 <= 1'b1;\n            out_valid    <= out_valid_d1;\n            out_data     <= quantized;",
        )
        broken = broken.replace(
            "        end else begin\n            out_valid <= 1'b0;\n        end",
            "        end else begin\n            out_valid_d1 <= 1'b0;\n            out_valid    <= out_valid_d1;\n        end",
        )
        if broken == rtl_source or "out_valid_d1" not in broken:
            raise ValueError("Failed to inject 'out_valid_latency' bug into RTL.")
        return broken

    raise ValueError(f"Unknown bug_type: {bug_type}")
