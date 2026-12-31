"""Closed-loop automatic RTL diagnosis and targeted patching engine.

Reads REAL Verilator lint logs, REAL Icarus Verilog compilation/simulation
outputs, and REAL bit-exact vector comparator diffs — diagnoses the exact root
cause, applies a targeted source patch to the RTL, and re-verifies until
``matched_vectors == total_vectors`` AND ``lint_warnings == 0``.
"""

from __future__ import annotations

import hashlib
import re
from typing import Callable

from backend.eda.iverilog_runner import IcarusRunner
from backend.eda.toolchain import EDAToolError
from backend.eda.verilator_runner import VerilatorLinter
from backend.golden.fixed_point import compute_acc_width
from backend.schemas import (
    FIRSpec,
    LintReport,
    RepairIteration,
    RepairReport,
    VerificationReport,
)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _diagnose_rtl_bug(
    spec: FIRSpec,
    rtl: str,
    verify_rep: VerificationReport,
    lint_rep: LintReport,
) -> tuple[str, str]:
    """Classify the root cause from real EDA lint, comparator diff, and RTL inspection."""
    acc_w = compute_acc_width(spec.data_w, spec.coeff_w, len(spec.coeffs))
    prod_w = spec.data_w + spec.coeff_w
    hint = verify_rep.diagnostic_hint

    # 1) Check out_valid pipeline latency mismatch
    if (
        "OFF_BY_ONE_LATENCY" in hint
        or "LENGTH_MISMATCH" in hint
        or "out_valid_d1" in rtl
    ) and re.search(r"out_valid\s*<=\s*out_valid_d1", rtl):
        return (
            "OUT_VALID_LATENCY_MISMATCH",
            "Comparator detected output stream shift/length mismatch; RTL contains extra pipeline register 'out_valid_d1' delaying out_valid by 1 cycle relative to out_data.",
        )

    # 2) Check accumulator bit-width truncation
    m_acc = re.search(r"wire\s+(?:signed\s+)?\[(\d+):0\]\s+acc;", rtl)
    actual_acc_w = (int(m_acc.group(1)) + 1) if m_acc else acc_w
    has_prod_slice = bool(re.search(r"prod_\d+\[\d+:0\]", rtl))
    if actual_acc_w < acc_w or has_prod_slice:
        return (
            "ACC_WIDTH_TRUNCATION",
            f"Accumulator width in RTL is {actual_acc_w} bits (minimum overflow-free width is {acc_w} bits for {spec.data_w}x{spec.coeff_w}x{len(spec.coeffs)}-tap FIR); Verilator warnings={lint_rep.warning_count}.",
        )

    # 3) Check missing signed arithmetic / sign-extension bug
    if spec.signed:
        has_unsigned_prod = bool(re.search(r"wire\s+\[\d+:0\]\s+prod_0;", rtl))
        has_logical_shift = "assign shifted = acc >> " in rtl
        has_zero_ext = bool(re.search(r"\{\d+'d0,\s*(?:in_data|shift_reg|prod_0)", rtl))
        if has_unsigned_prod or has_logical_shift or has_zero_ext or "SIGN_MISMATCH" in hint:
            return (
                "MISSING_SIGNED_ARITH",
                f"Signed FIR spec uses unsigned wires/zero-extension or logical '>>' shift (prod_w={prod_w}, matched={verify_rep.matched_vectors}/{verify_rep.total_vectors}); negative operands fail.",
            )

    return (
        "UNKNOWN_MISMATCH",
        f"Unclassified mismatch: {hint} (lint warnings={lint_rep.warning_count}, errors={lint_rep.error_count}).",
    )


def _apply_targeted_patch(spec: FIRSpec, rtl: str, diag_class: str) -> tuple[str, str]:
    """Apply a minimal targeted patch matching ``diag_class`` directly on ``rtl``."""
    data_w = spec.data_w
    coeff_w = spec.coeff_w
    out_w = spec.out_w
    prod_w = data_w + coeff_w
    acc_w = compute_acc_width(data_w, coeff_w, len(spec.coeffs))
    ext_w = acc_w - prod_w

    if diag_class == "OUT_VALID_LATENCY_MISMATCH":
        patched = rtl
        patched = re.sub(r"\s*reg\s+out_valid_d1;\n+", "\n", patched)
        patched = re.sub(r"\s*out_valid_d1\s*<=\s*1'b[01];\n", "\n", patched)
        patched = re.sub(
            r"(else if \(in_valid\) begin[\s\S]*?)out_valid\s*<=\s*out_valid_d1;",
            r"\1out_valid <= 1'b1;",
            patched,
        )
        patched = re.sub(
            r"(else begin\s*\n\s*)out_valid\s*<=\s*out_valid_d1;",
            r"\1out_valid <= 1'b0;",
            patched,
        )
        # Clean extra blank spacing in reset/update lines
        patched = re.sub(r"out_valid\s+<=\s+1'b0;", "out_valid <= 1'b0;", patched)
        patched = re.sub(r"out_data\s+<=\s+quantized;", "out_data  <= quantized;", patched)
        return (
            patched,
            "Removed extra 'out_valid_d1' delay register and aligned 'out_valid <= 1'b1' with 'out_data <= quantized' on the same clock edge.",
        )

    if diag_class == "ACC_WIDTH_TRUNCATION":
        patched = rtl
        # Widen acc and shifted back to full overflow-free ACC_W
        patched = re.sub(
            r"wire\s+signed\s+\[\d+:0\]\s+acc;",
            f"wire signed [{acc_w-1}:0] acc;",
            patched,
        )
        patched = re.sub(
            r"wire\s+signed\s+\[\d+:0\]\s+shifted;",
            f"wire signed [{acc_w-1}:0] shifted;",
            patched,
        )
        # Replace truncated product slices inside acc summation with full sign-extended prod_i
        def _widen_acc(m: re.Match[str]) -> str:
            terms = list(dict.fromkeys(re.findall(r"prod_\d+", m.group(1))))
            if ext_w == 0:
                expr = " + ".join(terms)
            elif spec.signed:
                expr = " + ".join(
                    f"$signed({{{{{ext_w}{{{t}[{prod_w-1}]}}}}, {t}}})" for t in terms
                )
            else:
                expr = " + ".join(f"{{{ext_w}'d0, {t}}}" for t in terms)
            return f"assign acc = {expr};"

        patched = re.sub(r"assign acc = ([^;]+);", _widen_acc, patched)

        # Widen OUT_MAX / OUT_MIN saturation bounds to ACC_W
        if spec.signed:
            hi_fill = acc_w - out_w + 1
            out_max_expr = f"{{{hi_fill}'d0, {{{out_w-1}{{1'b1}}}}}}"
            out_min_expr = f"{{{{{hi_fill}{{1'b1}}}}, {{{out_w-1}{{1'b0}}}}}}"
            patched = re.sub(
                r"localparam signed \[\d+:0\] OUT_MAX = \$signed\([^;]+;",
                f"localparam signed [{acc_w-1}:0] OUT_MAX = $signed({out_max_expr});",
                patched,
            )
            patched = re.sub(
                r"localparam signed \[\d+:0\] OUT_MIN = \$signed\([^;]+;",
                f"localparam signed [{acc_w-1}:0] OUT_MIN = $signed({out_min_expr});",
                patched,
            )
        return (
            patched,
            f"Widened accumulator, shift stage, and saturation bounds to overflow-free ACC_W={acc_w} bits and replaced truncated product slices with full sign-extended {prod_w}-bit products.",
        )

    if diag_class == "MISSING_SIGNED_ARITH":
        patched = rtl
        # Restore signed wires for prod_i, acc, shifted, localparams, and quantized
        patched = re.sub(
            r"wire\s+\[(\d+:0)\]\s+(prod_\d+|acc|shifted);",
            r"wire signed [\1] \2;",
            patched,
        )
        # Restore signed operand extension in prod_i multiplications
        patched = re.sub(
            rf"\{{{coeff_w}'d0,\s*(in_data|shift_reg\[\d+\]|shift_reg_0)\}}",
            rf"$signed({{{{{coeff_w}{{\1[{data_w-1}]}}}}, \1}})",
            patched,
        )
        patched = re.sub(
            rf"\{{{data_w}'d0,\s*(COEFF_\d+)\}}",
            rf"$signed({{{{{data_w}{{\1[{coeff_w-1}]}}}}, \1}})",
            patched,
        )
        # Restore sign extension for products summed into acc
        if ext_w > 0:
            patched = re.sub(
                rf"\{{{ext_w}'d0,\s*(prod_\d+)\}}",
                rf"$signed({{{{{ext_w}{{\1[{prod_w-1}]}}}}, \1}})",
                patched,
            )
        # Restore arithmetic right shift (>>>)
        patched = patched.replace("assign shifted = acc >> ", "assign shifted = acc >>> ")
        # Restore signed saturation constants and quantized reg
        patched = re.sub(
            r"localparam\s+\[(\d+:0)\]\s+(OUT_MAX|OUT_MIN)\s*=\s*(\{[^;]+);",
            r"localparam signed [\1] \2 = $signed(\3);",
            patched,
        )
        patched = re.sub(
            r"reg\s+\[(\d+:0)\]\s+quantized;",
            r"reg signed [\1] quantized;",
            patched,
        )
        return (
            patched,
            "Restored 'signed' qualifiers, explicit two's-complement sign-extension on multiplier/accumulator operands, arithmetic right shift '>>>', and signed saturation comparisons.",
        )

    return rtl, "No automatic patch rule matched this diagnostic class."


class AutoRepairEngine:
    """Closed-loop RTL verification, diagnosis, patching, and re-verification engine."""

    def __init__(self, oss_cad_root: str | None = None) -> None:
        self.runner = IcarusRunner(oss_cad_root=oss_cad_root)
        self.linter = VerilatorLinter(oss_cad_root=oss_cad_root)

    def repair(
        self,
        spec: FIRSpec,
        faulty_rtl: str,
        bug_name: str = "custom",
        max_iterations: int = 5,
        on_iteration: Callable[[RepairIteration], None] | None = None,
    ) -> RepairReport:
        """Iteratively lint, simulate, diagnose, and patch ``faulty_rtl`` until 100% clean."""
        current_rtl = faulty_rtl
        history: list[RepairIteration] = []
        last_verify: VerificationReport | None = None
        initial_matched = 0
        initial_lint_warnings = 0

        for it in range(1, max_iterations + 1):
            lint_rep = self.linter.lint(current_rtl, top_module=spec.name)
            try:
                verify_rep = self.runner.verify_fir(
                    spec, rtl_override=current_rtl, run_lint=False
                )
                verify_rep.lint_report = lint_rep
                compile_ok = True
            except EDAToolError as exc:
                # Surface compilation error inside iteration history cleanly
                record = RepairIteration(
                    iteration=it,
                    rtl_sha256=_sha256(current_rtl),
                    lint_warnings=lint_rep.warning_count,
                    lint_errors=lint_rep.error_count + 1,
                    matched_vectors=0,
                    total_vectors=spec.num_vectors,
                    match_pct=0.0,
                    diagnostic_class="COMPILE_ERROR",
                    diagnosis_summary=str(exc)[:300],
                    patch_applied="Halted: unrecoverable compile error.",
                    compile_ok=False,
                )
                history.append(record)
                if on_iteration is not None:
                    on_iteration(record)
                break

            last_verify = verify_rep
            if it == 1:
                initial_matched = verify_rep.matched_vectors
                initial_lint_warnings = lint_rep.warning_count

            fully_clean = (
                verify_rep.matched_vectors == verify_rep.total_vectors
                and lint_rep.warning_count == 0
                and lint_rep.error_count == 0
            )
            if fully_clean:
                record = RepairIteration(
                    iteration=it,
                    rtl_sha256=_sha256(current_rtl),
                    lint_warnings=0,
                    lint_errors=0,
                    matched_vectors=verify_rep.matched_vectors,
                    total_vectors=verify_rep.total_vectors,
                    match_pct=verify_rep.match_pct,
                    diagnostic_class="VERIFIED_CLEAN",
                    diagnosis_summary="100% bit-exact match verified on Icarus Verilog with 0 Verilator -Wall warnings.",
                    patch_applied="None (verification passed).",
                    compile_ok=True,
                )
                history.append(record)
                if on_iteration is not None:
                    on_iteration(record)
                break

            diag_class, diag_summary = _diagnose_rtl_bug(spec, current_rtl, verify_rep, lint_rep)
            patched_rtl, patch_desc = _apply_targeted_patch(spec, current_rtl, diag_class)

            record = RepairIteration(
                iteration=it,
                rtl_sha256=_sha256(current_rtl),
                lint_warnings=lint_rep.warning_count,
                lint_errors=lint_rep.error_count,
                matched_vectors=verify_rep.matched_vectors,
                total_vectors=verify_rep.total_vectors,
                match_pct=verify_rep.match_pct,
                diagnostic_class=diag_class,
                diagnosis_summary=diag_summary,
                patch_applied=patch_desc,
                compile_ok=compile_ok,
            )
            history.append(record)
            if on_iteration is not None:
                on_iteration(record)

            if patched_rtl == current_rtl:
                break
            current_rtl = patched_rtl

        assert last_verify is not None, "Repair loop did not complete any simulation."
        final_lint_w = last_verify.lint_report.warning_count if last_verify.lint_report else 0
        converged = (
            last_verify.matched_vectors == last_verify.total_vectors
            and final_lint_w == 0
            and (last_verify.lint_report.error_count == 0 if last_verify.lint_report else True)
        )

        return RepairReport(
            bug_name=bug_name,
            initial_matched=initial_matched,
            final_matched=last_verify.matched_vectors,
            total_vectors=last_verify.total_vectors,
            initial_lint_warnings=initial_lint_warnings,
            final_lint_warnings=final_lint_w,
            converged=converged,
            iterations_taken=len(history),
            history=history,
            initial_rtl=faulty_rtl,
            repaired_rtl=current_rtl,
            final_verification=last_verify,
        )
