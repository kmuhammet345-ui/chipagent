"""Stage 2 verification script: Yosys scaling, VCD waveform plot, and 3 RTL auto-repairs."""

from __future__ import annotations

import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from backend.eda.vcd_parser import parse_vcd_file
from backend.eda.yosys_runner import YosysRunner
from backend.repair import AutoRepairEngine, inject_bug
from backend.rtl import generate_fir_verilog
from backend.schemas import FIRSpec


def plot_yosys_scaling(reports: list[dict], out_path: Path) -> None:
    labels = [f"{r['data_w']}-bit\n{r['num_taps']}-tap" for r in reports]
    gates = [r["total_gate_cells"] for r in reports]
    ffs = [r["flip_flop_count"] for r in reports]
    combs = [r["combinational_gate_count"] for r in reports]
    x = np.arange(len(labels))
    w = 0.27

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 5.2), dpi=150)
    b1 = ax1.bar(x - w, gates, width=w, color="#1d4ed8", label="Total Gate Cells")
    b2 = ax1.bar(x, combs, width=w, color="#7c3aed", label="Combinational Cells")
    b3 = ax1.bar(x + w, ffs, width=w, color="#059669", label="Flip-Flops (DFF/SDFF)")
    for bars in (b1, b2, b3):
        for bar in bars:
            h = bar.get_height()
            ax1.text(bar.get_x() + bar.get_width() / 2, h + max(gates) * 0.015, f"{int(h)}",
                     ha="center", va="bottom", fontsize=7.5, fontweight="bold")
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=10, fontweight="bold")
    ax1.set_ylabel("Cell Count (Real Yosys synth)", fontsize=10, fontweight="bold")
    ax1.set_title("Synthesized Gate-Level Cell Scaling", fontsize=11, fontweight="bold")
    ax1.grid(axis="y", alpha=0.25)
    ax1.legend(fontsize=8.5)

    wire_bits = [r["num_wire_bits"] for r in reports]
    acc_ws = [r["acc_w"] for r in reports]
    ax2.plot(x, wire_bits, marker="o", lw=2.3, color="#dc2626", label="Total Wire Bits")
    for xi, wb, aw in zip(x, wire_bits, acc_ws):
        ax2.annotate(f"{wb} bits\n(ACC_W={aw})", (xi, wb), textcoords="offset points",
                     xytext=(0, 10), ha="center", fontsize=8.5, fontweight="bold")
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=10, fontweight="bold")
    ax2.set_ylabel("Wire Bits (Real Yosys stat)", fontsize=10, fontweight="bold")
    ax2.set_title("Routing Wire Bits & Accumulator Width", fontsize=11, fontweight="bold")
    ax2.set_ylim(0, max(wire_bits) * 1.25)
    ax2.grid(True, alpha=0.25)
    ax2.legend(fontsize=8.5)

    fig.suptitle(
        "ChipAgent — Stage 2.1: Real Yosys 0.72+162 Synthesis Scaling (Parametric N-Bit FIR)",
        fontsize=12.2,
        fontweight="bold",
        y=0.98,
    )
    plt.tight_layout(rect=(0, 0, 1, 0.94))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def plot_vcd_waveform(vcd_path: Path, out_path: Path) -> dict:
    wf = parse_vcd_file(vcd_path, max_time=260_000)  # first ~260 ns (26 clock cycles @ 10ns)
    order = [s for s in ["clk", "rst_n", "in_valid", "in_data", "out_valid", "out_data"] if s in wf.signals]

    fig, axes = plt.subplots(len(order), 1, figsize=(11.4, 7.2), sharex=True, dpi=150)
    if len(order) == 1:
        axes = [axes]

    t_end_ns = max(wf.end_time / 1000.0, 10.0)
    colors = {
        "clk": "#1d4ed8",
        "rst_n": "#dc2626",
        "in_valid": "#059669",
        "in_data": "#7c3aed",
        "out_valid": "#0891b2",
        "out_data": "#d97706",
    }

    for ax, sig_name in zip(axes, order):
        tr = wf.signals[sig_name]
        times_ns = [pt.time / 1000.0 for pt in tr.transitions]
        vals = [pt.int_val if pt.int_val is not None else 0 for pt in tr.transitions]
        if times_ns:
            times_ns.append(t_end_ns)
            vals.append(vals[-1])
        ax.step(times_ns, vals, where="post", color=colors.get(sig_name, "#0f172a"), lw=1.9)
        if tr.width == 1:
            ax.set_ylim(-0.25, 1.35)
            ax.set_yticks([0, 1])
        else:
            # Annotate a few sample transitions on buses
            for pt in tr.transitions[:14]:
                t_ns = pt.time / 1000.0
                if pt.int_val is not None and pt.int_val != 0:
                    ax.text(t_ns + 0.5, pt.int_val, f"{pt.int_val}", fontsize=6.5, color=colors.get(sig_name, "#0f172a"), va="bottom")
        ax.set_ylabel(f"{sig_name}\n[{tr.width}b]", fontsize=8.8, fontweight="bold", rotation=0, labelpad=42, va="center")
        ax.grid(True, alpha=0.25)

    axes[-1].set_xlabel("Simulation Time (ns) — Real Icarus Verilog waves.vcd", fontsize=10.5, fontweight="bold")
    axes[-1].set_xlim(0, t_end_ns)
    fig.suptitle(
        "ChipAgent — Stage 2.2: Parsed Digital Timing Waveform (stage1_waves.vcd)",
        fontsize=12.2,
        fontweight="bold",
        y=0.98,
    )
    plt.tight_layout(rect=(0.04, 0, 1, 0.95))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)

    return {
        "timescale": wf.timescale,
        "end_time_ps": wf.end_time,
        "signal_counts": {k: len(v.transitions) for k, v in wf.signals.items()},
        "sample_out_data_transitions": [
            pt.model_dump() for pt in wf.signals["out_data"].transitions[:8]
        ] if "out_data" in wf.signals else [],
    }


def main() -> None:
    out_dir = PROJECT_ROOT / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) Real Yosys Synthesis Scaling
    print("=== 1) REAL YOSYS SYNTHESIS SCALING ===")
    ys = YosysRunner(timeout_s=120.0)
    configs = [
        FIRSpec(name="fir_8b_4t", data_w=8, coeff_w=8, out_w=8, coeffs=[1, 2, 2, 1], out_shift=2, signed=True),
        FIRSpec(name="fir_16b_8t", data_w=16, coeff_w=16, out_w=16, coeffs=[1, 2, 3, 4, 4, 3, 2, 1], out_shift=4, signed=True),
        FIRSpec(
            name="fir_24b_16t",
            data_w=24,
            coeff_w=24,
            out_w=24,
            coeffs=[1, 1, 2, 2, 3, 4, 5, 6, 6, 5, 4, 3, 2, 2, 1, 1],
            out_shift=6,
            signed=True,
        ),
    ]
    synth_results = []
    for cfg in configs:
        rep = ys.synthesize_fir(cfg)
        synth_results.append({
            "module_name": rep.module_name,
            "data_w": rep.data_w,
            "num_taps": rep.num_taps,
            "acc_w": rep.acc_w,
            "total_rtl_cells": rep.total_rtl_cells,
            "rtl_cells": rep.rtl_cells,
            "total_gate_cells": rep.total_gate_cells,
            "flip_flop_count": rep.flip_flop_count,
            "combinational_gate_count": rep.combinational_gate_count,
            "num_wire_bits": rep.num_wire_bits,
            "elapsed_s": rep.elapsed_s,
            "yosys_version": rep.yosys_version,
        })
    print(json.dumps(synth_results, indent=2))
    plot_yosys_scaling(synth_results, out_dir / "stage2_yosys_scaling.png")

    # 2) Real VCD Parsing & Digital Waveform Plot
    print("\n=== 2) REAL VCD WAVEFORM PARSING ===")
    vcd_summary = plot_vcd_waveform(out_dir / "stage1_waves.vcd", out_dir / "stage2_vcd_waveform.png")
    print(json.dumps(vcd_summary, indent=2))

    # 3) Closed-Loop Auto-Repair on 3 Realistic Bugs
    print("\n=== 3) CLOSED-LOOP AUTO-REPAIR BENCHMARK (3 REALISTIC BUGS) ===")
    base_spec = FIRSpec(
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
    clean_rtl = generate_fir_verilog(base_spec)
    engine = AutoRepairEngine()
    repair_summaries = []
    for bug in ("missing_signed", "acc_truncation", "out_valid_latency"):
        faulty = inject_bug(clean_rtl, base_spec, bug)
        rep = engine.repair(base_spec, faulty, bug_name=bug, max_iterations=5)
        repair_summaries.append({
            "bug_name": rep.bug_name,
            "initial_matched": f"{rep.initial_matched}/{rep.total_vectors}",
            "final_matched": f"{rep.final_matched}/{rep.total_vectors}",
            "initial_lint_warnings": rep.initial_lint_warnings,
            "final_lint_warnings": rep.final_lint_warnings,
            "converged": rep.converged,
            "iterations_taken": rep.iterations_taken,
            "history": [
                {
                    "iteration": h.iteration,
                    "matched": f"{h.matched_vectors}/{h.total_vectors}",
                    "match_pct": round(h.match_pct, 2),
                    "lint_warnings": h.lint_warnings,
                    "diagnostic_class": h.diagnostic_class,
                    "patch_applied": h.patch_applied,
                }
                for h in rep.history
            ],
        })
    print(json.dumps(repair_summaries, indent=2))


if __name__ == "__main__":
    main()
