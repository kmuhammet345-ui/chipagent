"""Synthesizable, Verilator -Wall-clean parametric N-bit FIR Verilog generator."""

from __future__ import annotations

from backend.golden.fixed_point import compute_acc_width, mask_bits
from backend.schemas import FIRSpec


def _verilog_const(value: int, width: int, signed: bool) -> str:
    """Format an integer constant with explicit Verilog bit-width and sign."""
    masked = mask_bits(value, width)
    prefix = "s" if signed else ""
    return f"{width}'{prefix}h{masked:0{(width + 3) // 4}x}"


def generate_fir_verilog(spec: FIRSpec) -> str:
    """Generate a clean, synthesizable, Verilator -Wall-clean parametric FIR module.

    Contract:
        - Synchronous active-low reset ``rst_n``.
        - On each posedge ``clk`` where ``in_valid`` is asserted:
            * ``in_data`` enters tap 0 and previous taps shift down.
            * Combinational exact-width MAC computes ``acc`` in ``ACC_W`` bits.
            * Output is arithmetically shifted by ``OUT_SHIFT``, saturated (or
              wrapped) to ``OUT_W`` bits, and registered onto ``out_data`` with
              ``out_valid <= 1'b1``.
        - When ``in_valid`` is low, ``out_valid <= 1'b0``.
    """
    num_taps = len(spec.coeffs)
    data_w = spec.data_w
    coeff_w = spec.coeff_w
    out_w = spec.out_w
    prod_w = data_w + coeff_w
    acc_w = compute_acc_width(data_w, coeff_w, num_taps)
    ext_w = acc_w - prod_w
    sign_kw = "signed " if spec.signed else ""
    shift_op = ">>>" if spec.signed else ">>"

    # Build coefficient localparams with exact bit-width and sign encoding
    coeff_lines = [
        f"    localparam {sign_kw}[{coeff_w-1}:0] COEFF_{i} = {_verilog_const(c, coeff_w, spec.signed)};"
        for i, c in enumerate(spec.coeffs)
    ]

    # Shift register tap wires feeding MAC on the active clock edge (matches golden model)
    tap_decls = [f"    reg  {sign_kw}[{data_w-1}:0] shift_reg [0:{num_taps-2}];"]
    if num_taps == 2:
        tap_decls = [f"    reg  {sign_kw}[{data_w-1}:0] shift_reg_0;"]

    # Explicit sign/zero extension helper expression for products -> ACC_W
    def _extend_prod(expr_name: str) -> str:
        if ext_w == 0:
            return expr_name
        fill = f"{{{ext_w}{{{expr_name}[{prod_w-1}]}}}}" if spec.signed else f"{ext_w}'d0"
        return f"$signed({{{fill}, {expr_name}}})" if spec.signed else f"{{{fill}, {expr_name}}}"

    prod_decls = []
    prod_assigns = []
    acc_terms = []
    for i in range(num_taps):
        sample_expr = "in_data" if i == 0 else (
            "shift_reg_0" if num_taps == 2 else f"shift_reg[{i-1}]"
        )
        # Explicit operand extension to PROD_W avoids Verilator WIDTHEXPAND warnings
        if spec.signed:
            s_ext = f"$signed({{{{{coeff_w}{{{sample_expr}[{data_w-1}]}}}}, {sample_expr}}})"
            c_ext = f"$signed({{{{{data_w}{{COEFF_{i}[{coeff_w-1}]}}}}, COEFF_{i}}})"
            prod_decls.append(f"    wire signed [{prod_w-1}:0] prod_{i};")
            prod_assigns.append(f"    assign prod_{i} = {s_ext} * {c_ext};")
        else:
            s_ext = f"{{{coeff_w}'d0, {sample_expr}}}"
            c_ext = f"{{{data_w}'d0, COEFF_{i}}}"
            prod_decls.append(f"    wire [{prod_w-1}:0] prod_{i};")
            prod_assigns.append(f"    assign prod_{i} = {s_ext} * {c_ext};")
        acc_terms.append(_extend_prod(f"prod_{i}"))

    # Balanced-style summation in ACC_W bits
    acc_sum_expr = " + ".join(acc_terms)

    # Shift & saturate / wrap logic with explicit ACC_W-wide bounds (zero lint warnings)
    if spec.saturate:
        if spec.signed:
            hi_fill = acc_w - out_w + 1
            out_max_expr = f"{{{hi_fill}'d0, {{{out_w-1}{{1'b1}}}}}}"
            out_min_expr = f"{{{{{hi_fill}{{1'b1}}}}, {{{out_w-1}{{1'b0}}}}}}"
            quant_block = f"""    localparam signed [{acc_w-1}:0] OUT_MAX = $signed({out_max_expr});
    localparam signed [{acc_w-1}:0] OUT_MIN = $signed({out_min_expr});

    reg signed [{out_w-1}:0] quantized;
    always @(*) begin
        if (shifted > OUT_MAX) begin
            quantized = OUT_MAX[{out_w-1}:0];
        end else if (shifted < OUT_MIN) begin
            quantized = OUT_MIN[{out_w-1}:0];
        end else begin
            quantized = shifted[{out_w-1}:0];
        end
    end"""
        else:
            hi_fill = acc_w - out_w
            out_max_expr = f"{{{hi_fill}'d0, {{{out_w}{{1'b1}}}}}}"
            quant_block = f"""    localparam [{acc_w-1}:0] OUT_MAX = {out_max_expr};

    reg [{out_w-1}:0] quantized;
    always @(*) begin
        if (shifted > OUT_MAX) begin
            quantized = OUT_MAX[{out_w-1}:0];
        end else begin
            quantized = shifted[{out_w-1}:0];
        end
    end"""
    else:
        quant_block = f"""    wire {sign_kw}[{out_w-1}:0] quantized;
    assign quantized = shifted[{out_w-1}:0];"""

    # Shift register sequential update
    if num_taps == 2:
        reset_lines = ["            shift_reg_0 <= {DATA_W{1'b0}};".replace("DATA_W", str(data_w))]
        update_lines = ["            shift_reg_0 <= in_data;"]
    else:
        reset_lines = [
            f"            for (k = 0; k < {num_taps - 1}; k = k + 1) begin",
            f"                shift_reg[k] <= {{{data_w}{{1'b0}}}};",
            "            end",
        ]
        update_lines = [
            "            shift_reg[0] <= in_data;",
            f"            for (k = 1; k < {num_taps - 1}; k = k + 1) begin",
            "                shift_reg[k] <= shift_reg[k - 1];",
            "            end",
        ]

    # Mark unused upper bits of shifted explicitly so Verilator -Wall raises 0 UNUSEDSIGNAL warnings
    unused_upper_note = ""
    if not spec.saturate and acc_w > out_w:
        unused_upper_note = f"\n    /* verilator lint_off UNUSEDSIGNAL */\n    wire _unused_ok = &{{1'b0, shifted[{acc_w-1}:{out_w}]}};\n    /* verilator lint_on UNUSEDSIGNAL */"

    loop_idx_decl = "" if num_taps == 2 else "    integer k;\n"

    # Suppress Verilator's benign split-bit slice notice on product upper bits? No—we use full prod_i!
    rtl = f"""// Generated by ChipAgent (parametric, synthesizable, Verilator -Wall clean)
// Config: DATA_W={data_w}, COEFF_W={coeff_w}, OUT_W={out_w}, ACC_W={acc_w}, TAPS={num_taps}, OUT_SHIFT={spec.out_shift}, SIGNED={int(spec.signed)}, SAT={int(spec.saturate)}
`timescale 1ns/1ps

module {spec.name} (
    input  wire                  clk,
    input  wire                  rst_n,
    input  wire                  in_valid,
    input  wire {sign_kw}[{data_w-1}:0] in_data,
    output reg                   out_valid,
    output reg  {sign_kw}[{out_w-1}:0] out_data
);

{chr(10).join(coeff_lines)}

{chr(10).join(tap_decls)}

{chr(10).join(prod_decls)}
{chr(10).join(prod_assigns)}

    wire {sign_kw}[{acc_w-1}:0] acc;
    assign acc = {acc_sum_expr};

    wire {sign_kw}[{acc_w-1}:0] shifted;
    assign shifted = acc {shift_op} {spec.out_shift};
{unused_upper_note}

{quant_block}

{loop_idx_decl}    always @(posedge clk) begin
        if (!rst_n) begin
            out_valid <= 1'b0;
            out_data  <= {{{out_w}{{1'b0}}}};
{chr(10).join(reset_lines)}
        end else if (in_valid) begin
{chr(10).join(update_lines)}
            out_valid <= 1'b1;
            out_data  <= quantized;
        end else begin
            out_valid <= 1'b0;
        end
    end

endmodule
"""
    return rtl
