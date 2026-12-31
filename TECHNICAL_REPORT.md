# ChipAgent: Deterministic-First Bit-Exact RTL Verification, Closed-Loop Auto-Repair, and Yosys Synthesis for Parametric Digital Filters

**Author:** Muhammet — Department of Electrical & Electronics Engineering  
**Repository:** [https://github.com/kmuhammet345-ui/chipagent](https://github.com/kmuhammet345-ui/chipagent)  
**EDA Toolchain:** OSS CAD Suite `2026-12-31` (`Icarus Verilog 14.0`, `Verilator 5.055`, `Yosys 0.72+162`)  
**Release Provenance:** Validated across Stages 1–4 (`stage1-fir-bitexact` through `stage4-web-ui-demo`), `17` passing `pytest` tests, SHA-256 RTL provenance  
**Date:** January 2027

---

## 1. Abstract

ChipAgent is an autonomous digital hardware design, verification, and closed-loop repair system that generates parametric synthesizable Verilog **FIR filters**, validates every module against a strictly integer (zero-float) Python/NumPy golden reference model on real **Icarus Verilog** and **Verilator `-Wall`**, and measures real gate/flip-flop scaling via **Yosys**. When static lint or vector-by-vector simulation uncovers a discrepancy, ChipAgent fuses compiler status, warning counts, comparator mismatch signatures, and RTL structural checks to diagnose the root cause, apply a targeted source patch, and re-verify until both bit-exact equivalence and zero lint warnings are achieved. On a realistic silent accumulator bit-truncation fault (`acc_truncation`) that still passed **`206/256` (`80.47%`)** of test vectors while emitting **`8` Verilator `-Wall` warnings**, ChipAgent diagnosed `ACC_WIDTH_TRUNCATION`, widened the accumulator and product paths to overflow-free **`ACC_W = 35` bits**, and recovered **`256/256` (`100.0%`) bit-exact match with `0` warnings** in **`2` iterations**. The entire parsing, verification, repair, synthesis, and FastAPI SSE / React visualization pipeline runs 100% deterministically without requiring any LLM API key.

---

## 2. Motivation: Why Silent Bit-Width Bugs Threaten Digital Verification

Catastrophic digital hardware faults—such as syntax errors, inverted resets, or 1-cycle pipeline shifts yielding `0/256` matches—announce themselves immediately during basic bring-up. In contrast, **silent bit-width and arithmetic-overflow bugs** are far more insidious because designs behave *almost correctly* under ordinary test inputs.

Consider a signed `16-bit`, `8-tap` FIR filter whose accumulator is mistakenly sized at `18` bits instead of the overflow-free `35` bits required by worst-case multiplication and summation. On zero-settle cycles, unit impulses, and moderate step inputs, every partial sum stays comfortably inside `[-2^{17}, 2^{17}-1]`. As a result, a shallow smoke test observes clean step responses and passes **`206` out of `256` vectors (`80.47%`)**—failing exclusively when high-amplitude alternating rails or full-range pseudo-random vectors trigger silent two's-complement wrap-around inside the accumulator.

In real ASIC and FPGA projects, escaping such a corner-case overflow past pre-silicon verification can corrupt downstream DSP pipelines, force costly firmware workarounds, or—in fixed-function silicon—trigger an entire mask respin and tape-out schedule slip. Catching silent faults reliably requires **three defenses operating together**: (1) a zero-float bit-exact integer reference model matching hardware wrap/saturation rules, (2) corner-stressed stimulus covering full dynamic range, and (3) strict static lint (`Verilator --lint-only -Wall`) combined with automated closed-loop remediation.

---

## 3. System Architecture

ChipAgent decouples hardware specification parsing, RTL/testbench synthesis, golden reference modeling, real EDA execution, closed-loop repair, and live browser visualization into modular stages connected by Pydantic v2 schemas:

```mermaid
flowchart TD
    U["User Spec / Prompt (TR/EN Text or JSON)"] --> P["Deterministic Regex Parser (Default, Zero API Key)"]
    P -->|"Ambiguous Free Text (Optional)"| G["Optional Gemini API Layer (google-genai)"]
    P -->|"FIRSpec / RepairRequest JSON"| O["ChipAgent Orchestrator"]
    G -->|"FIRSpec / RepairRequest JSON"| O

    O --> GEN["Parametric Verilog RTL & Self-Checking TB Generator"]
    O --> GOLD["Bit-Exact Integer FIRGoldenModel (Pure int, Zero Float)"]

    subgraph LOOP["Closed-Loop Verification & Auto-Repair Engine"]
        GEN -->|"fir_filter.v + tb_fir_filter.v"| SIM["Real Icarus Verilog 14.0 / vvp Simulation"]
        GEN -->|"Static Analysis"| LINT["Real Verilator 5.055 (--lint-only -Wall)"]
        SIM -->|"rtl_output.txt + waves.vcd"| CMP["Vector-by-Vector Comparator"]
        GOLD -->|"expected.hex (256 vectors)"| CMP
        CMP -->|"SSE Event: iteration"| API["FastAPI Backend (/verify, /synthesize, /repair SSE)"]
        CMP -->|"Mismatch or Lint Warnings"| DIAG["Root-Cause Diagnoser & Targeted RTL Patcher"]
        DIAG -->|"Patched Verilog RTL"| SIM
    end

    SIM -->|"waves.vcd"| VCD["VCD Waveform Parser (6 Digital Channels)"]
    DIAG -->|"256/256 & 0 Warnings"| YOS["Real Yosys 0.72+ Synthesis (synth; stat -json)"]
    VCD --> API
    YOS --> API
    API -->|"REST + Server-Sent Events"| UI["React + Vite + Plotly.js Studio (3 Tabs)"]
```

### Key Architectural Principles

- **Pure-ASCII Windows EDA Isolation:** All OSS CAD Suite invocations (`iverilog`, `vvp`, `verilator_bin.exe`, `yosys`) run under a space-free ASCII path (`C:\Users\M.ahmet\AppData\Local\Programs\oss-cad-suite`) with isolated temporary build directories and `SHA-256` RTL provenance tracking.
- **Deterministic-First, LLM-Optional:** Semi-structured Turkish/English commands map deterministically to `FIRSpec` and `RepairRequest` without network access. The optional `google-genai` layer activates only when `GEMINI_API_KEY` is configured, solely for ambiguous free-text translation and post-repair commentary.
- **Zero-Edit UI Integration:** The React + Vite + Plotly.js frontend (`Verify & Auto-Repair`, `Waveform Viewer`, `RTL & Yosys Synthesis`) consumes `/health`, `/toolchain`, `/verify`, `/synthesize`, and streaming `/repair` SSE events without modifying any backend verification module.

---

## 4. Methodology

### 4.1 Overflow-Free Accumulator Sizing (`ACC_W`)

To eliminate internal wrap-around for arbitrary tap counts and coefficient magnitudes, `compute_acc_width` (`backend/golden/fixed_point.py`) and `generate_fir_verilog` (`backend/rtl/fir_generator.py`) enforce exact worst-case binary bit-growth sizing:

$$
\text{PROD\_W} = \text{DATA\_W} + \text{COEFF\_W}
$$

$$
\text{GUARD\_BITS} = \left\lceil \log_2\!\left(\max(2,\; \text{NUM\_TAPS})\right) \right\rceil
$$

$$
\text{ACC\_W} = \text{DATA\_W} + \text{COEFF\_W} + \text{GUARD\_BITS}, \qquad
\text{EXT\_W} = \text{ACC\_W} - \text{PROD\_W}
$$

For the default `16-bit`, `8-tap` signed FIR (`[1, 2, 3, 4, 4, 3, 2, 1]`), $\text{PROD\_W} = 32$, $\text{GUARD\_BITS} = \lceil \log_2(8) \rceil = 3$, and $\text{ACC\_W} = 35\text{ bits}$. Every operand entering a multiplier is explicitly sign-extended to `PROD_W`, every product `prod_i` is explicitly sign-extended by `EXT_W` bits to `ACC_W` before summation, the accumulator undergoes arithmetic right shift (`>>> OUT_SHIFT`), and saturation comparisons use explicit `ACC_W`-wide signed bounds (`OUT_MAX`, `OUT_MIN`). This structural discipline guarantees **0 Verilator `-Wall` `WIDTHEXPAND`/`WIDTHTRUNC` warnings** on generated RTL.

### 4.2 Bit-Exact Integer Golden Model & Comparator

`FIRGoldenModel` (`backend/golden/fir_golden.py`) executes strictly with arbitrary-precision Python `int` arithmetic and explicit bit masks—**zero floating-point operations** appear anywhere in the reference datapath. Each run synthesizes a deterministic 256-vector stimulus composed of five sections:

1. **Reset Settle:** `4` zero samples.
2. **Impulse Response:** Unit impulse (`1`) followed by `NUM_TAPS + 3` trailing zeros.
3. **Step Burst:** `16` positive step samples (scaled by `1 << (DATA_W - 6)` for signed designs, e.g., `1024` at `16-bit`) followed by `4` zeros.
4. **Min/Max Rail Stress:** `16` alternating extreme bounds (`hi`, `lo`) explicitly designed to trigger accumulator overflow and saturation boundaries.
5. **Full-Range PRBS:** Remaining samples (`205` for `8-tap`, `256` total) drawn uniformly across `[lo, hi]` with deterministic `numpy.random.default_rng(seed=42)`.

Stimulus and expected outputs exchange via Verilog `$readmemh` hex files. `compare_vectors` (`backend/golden/comparator.py`) performs exact sample-by-sample comparison and classifies failure signatures into `EXACT_MATCH`, `LENGTH_MISMATCH`, `OFF_BY_ONE_LATENCY` (triggered when $\ge 90\%$ of vectors match at a $\pm 1$-cycle shift), `SIGN_MISMATCH` (positive samples pass while negative samples fail), or `VALUE_MISMATCH`.

### 4.3 Closed-Loop Diagnosis & Targeted RTL Patching

`AutoRepairEngine` (`backend/repair/auto_repair.py`) executes a deterministic evidence-driven loop (up to `max_iterations = 5`). On each iteration, it runs **both** `Verilator --lint-only -Wall` and `iverilog/vvp` simulation against the golden model. The loop exits with `VERIFIED_CLEAN` **only** when:

$$
\text{matched\_vectors} = \text{total\_vectors} \;\land\; \text{lint\_warnings} = 0 \;\land\; \text{lint\_errors} = 0
$$

Otherwise, `_diagnose_rtl_bug` evaluates a priority ladder fusing lint counts, comparator hints, and RTL structural patterns, dispatching the matching minimal patch in `_apply_targeted_patch`:

| Priority | `diagnostic_class` | Detection Evidence | Targeted Minimal Patch |
| :---: | :--- | :--- | :--- |
| 1 | `OUT_VALID_LATENCY_MISMATCH` | `OFF_BY_ONE_LATENCY` / `LENGTH_MISMATCH` hint plus extra `out_valid <= out_valid_d1` register | Remove `out_valid_d1` register and align `out_valid <= 1'b1` with `out_data <= quantized` |
| 2 | `ACC_WIDTH_TRUNCATION` | Declared `acc` width `< ACC_W` or truncated `prod_i[...]` slices in summation | Widen `acc`, `shifted`, `OUT_MAX`, and `OUT_MIN` to `ACC_W` and restore full sign-extended `prod_i` |
| 3 | `MISSING_SIGNED_ARITH` | Unsigned `prod_0`/`acc`/`shifted` wires, zero-extension, logical `>>`, or `SIGN_MISMATCH` hint | Restore `signed` qualifiers, two's-complement sign extension, arithmetic `>>>`, and signed bounds |
| — | `COMPILE_ERROR` / `UNKNOWN_MISMATCH` | Unrecoverable `iverilog` failure or unclassified signature | Halt cleanly and surface real compiler/comparator diagnostic log |

---

## 5. Experimental Validation Results

All results below originate strictly from real **OSS CAD Suite (`2026-12-31`)** executions verified by automated `pytest` tests (`17 passed`) and live Stage 4 SSE browser tests.

### 5.1 Installed EDA Toolchain

| Tool | Exact Version Output |
| :--- | :--- |
| **`iverilog` / `vvp`** | `Icarus Verilog version 14.0 (devel) (s20260301-1878-g3d9bdcc7e-dirty)` |
| **`verilator`** | `Verilator 5.055 devel rev v5.054-727-g9921a88d4 (mod)` |
| **`yosys`** | `Yosys 0.72+162 (git sha1 4d3a41fae, Release, GNU /usr/bin/x86_64-w64-mingw32-g++ 15.2.1)` |

### 5.2 Stage 1 — Bit-Exact Parametric N-bit FIR Verification

| Configuration | Coefficients | `ACC_W` | `out_shift` | Matched / Total | Verilator `-Wall` |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **16-bit / 8-tap Signed Symmetric** | `[1, 2, 3, 4, 4, 3, 2, 1]` | `35 bit` | `4` | **`256/256 (100.0%)`** | **`0 warnings`** |
| **12-bit / 4-tap Negative Coeffs** | `[-2, 5, 5, -2]` | `26 bit` | `2` | **`256/256 (100.0%)`** | **`0 warnings`** |

### 5.3 Stage 2.1 — Real Yosys Gate & Flip-Flop Scaling (`synth -top <top>; stat -json`)

| Configuration | Module | `ACC_W` | RTL Cells | Flip-Flops (FF) | Comb Gates | Total Gate Cells | Wire Bits | Runtime |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **8-bit / 4-tap** | `fir_8b_4t` | `18b` | `13` (`0 $mul`) | **`33`** | `140` | **`173`** | `284` | `0.83 s` |
| **16-bit / 8-tap** | `fir_16b_8t` | `35b` | `23` (`2 $mul`) | **`129`** | `864` | **`993`** | `1,338` | `1.11 s` |
| **24-bit / 16-tap** | `fir_24b_16t` | `52b` | `43` (`6 $mul`) | **`385`** | `2,999` | **`3,384`** | `4,283` | `1.72 s` |

Total gate area grows super-linearly (`173 -> 993 -> 3,384`, a **`19.6×`** increase from `8-bit/4-tap` to `24-bit/16-tap`), reflecting simultaneous growth in tap count, multiplier bit-width, and overflow-free accumulator registers.

![Stage 2 Yosys Scaling](outputs/stage2_yosys_scaling.png)

### 5.4 Stage 2.2 — Real VCD Waveform Extraction (`waves.vcd`, `timescale: 1ps`)

Extracted directly from the first `260 ns` of Icarus Verilog `outputs/stage1_waves.vcd`:

| Signal | Width / Type | Transitions | Observed Behavior |
| :--- | :---: | :---: | :--- |
| **`clk`** | `1 bit unsigned` | `53` | Periodic clock toggling across `0–260 ns` |
| **`rst_n`** | `1 bit unsigned` | `2` | Active-low reset deassertion |
| **`in_valid`** | `1 bit unsigned` | `2` | Input stream enable |
| **`in_data`** | `16 bit signed` | `4` | Step input to `1024` (`0x0400`) at `200 ns` |
| **`out_valid`** | `1 bit unsigned` | `3` | Valid handshake aligned with 1-cycle registered output |
| **`out_data`** | `16 bit signed` | `8` | Step response staircase `0 -> 64 -> 192 -> 384 -> 640 -> 896 -> 1088` (`0x0440`) |

![Stage 2 VCD Waveform](outputs/stage2_vcd_waveform.png)

### 5.5 Stage 2.3 & Stage 3 — Closed-Loop Auto-Repair (`3/3` Scenarios Converged)

> **Key Finding — Silent Accumulator Truncation (`206/256`, `80.47%` → `256/256`, `100.0%`):**  
> Injecting `acc_truncation` shrinks the accumulator from `35` bits to `18` bits (`trunc_w = min(acc_w - 6, max(out_w + 2, 18))`) and truncates each product term to `[17:0]`. Crucially, the buggy RTL **still compiles cleanly in `iverilog` and passes `206/256` vectors (`80.47%`)**—failing only on high-amplitude sums while raising **`8` Verilator `-Wall` warnings**. ChipAgent correlated the `8` lint warnings, comparator `VALUE_MISMATCH` signature, and RTL width check to classify **`ACC_WIDTH_TRUNCATION`**, widened `acc`, `shifted`, `OUT_MAX`, and `OUT_MIN` back to **`35` bits** with full sign-extended `32-bit` products, and verified **`256/256 (100.0%)` bit-exact equivalence with `0` warnings** in **`2` iterations** (Yosys post-repair: **`993` gate cells, `129` FF, `1,338` wire bits**; RTL SHA-256 `9db904b224ed -> 8b850cdf80c7`).

| Injected Fault | Initial Matched | Initial Lint | Diagnosed Root Cause | Iterations | Final Matched | Final Lint |
| :--- | :---: | :---: | :--- | :---: | :---: | :---: |
| **`acc_truncation`** | **`206/256 (80.47%)`** | **`8 warnings`** | `ACC_WIDTH_TRUNCATION` | `2` | **`256/256 (100.0%)`** | **`0 warnings`** |
| **`missing_signed`** | `0/256 (0.00%)` | `0 warnings` | `MISSING_SIGNED_ARITH` | `2` | **`256/256 (100.0%)`** | **`0 warnings`** |
| **`out_valid_latency`** | `0/256 (0.00%)` | `0 warnings` | `OUT_VALID_LATENCY_MISMATCH` | `2` | **`256/256 (100.0%)`** | **`0 warnings`** |

Live interactive verification of the same pipeline in the Stage 4 web UI is documented in `outputs/chipagent_demo.gif`.

---

## 6. Real-World Semiconductor Industry Impact

In modern ASIC and SoC development, **Design Verification (DV)** routinely accounts for **50–70%** of total pre-silicon engineering effort. Unlike software defects that can be patched after deployment via over-the-air updates, a functional RTL bug that escapes into a fabricated chip requires redesigning photolithography masks, triggering a multi-million-dollar respin and months of lost market window. Consequently, industry flows demand exhaustive correlation between golden reference models, corner-stressed simulation regressions, and strict static lint sign-off prior to tape-out.

Notice that in the `missing_signed` and `out_valid_latency` benchmarks above, **Verilator emitted `0` warnings** even while `0/256` vectors matched—proving that lint alone cannot replace functional simulation. Conversely, in `acc_truncation`, a naive partial testbench omitting rail-to-rail vectors could miss the `50` failing samples while lint warnings alone might be dismissed as benign. ChipAgent demonstrates how automated **evidence-fused verification and repair**—combining bit-exact golden modeling, multi-tool EDA execution, and deterministic patch synthesis with `SHA-256` provenance—catches faults that evade any single check and reduces manual debug cycles without introducing opaque, unverified AI edits into production RTL.

---

## 7. Limitations and Future Work

ChipAgent's current MVP deliberately prioritizes end-to-end rigor over breadth, leaving clear boundaries for future development:

- **Single Supported RTL Architecture:** Only parametric synchronous FIR filters (`2`–`64` taps, `4`–`32` bits) are currently generated and repaired. General DSP blocks (IIR filters, CIC decimators, FFT butterflies), finite-state machines (FSMs), and bus interfaces (`AXI-Stream`, `SPI`, `UART`) are not yet supported.
- **No Physical Place-and-Route or Bitstream Generation:** Yosys executes technology-independent synthesis (`synth; stat -json`) to report generic gate and flip-flop counts. Vendor/open-source **place-and-route (`nextpnr`)**, static timing analysis (STA), critical-path $F_{\max}$ closure, and FPGA bitstream loading (`icepack` / Vivado) are not yet integrated.
- **Fault Scope & Single Clock Domain:** Current rule-based repair handles three high-impact arithmetic/pipeline bugs (`acc_truncation`, `missing_signed`, `out_valid_latency`) in a single clock domain. Harder industrial fault classes—including **Clock Domain Crossing (CDC)** metastability, asynchronous reset synchronization glitches, and multi-cycle FSM deadlocks—require formal and structural checks beyond vector simulation.

Planned extensions include: (1) adding `nextpnr` + target FPGA device synthesis (e.g., Lattice iCE40 / ECP5) for real LUT4/BRAM/DSP utilization and $F_{\max}$ timing reports; (2) integrating formal equivalence checking (`SymbiYosys` / `eqy`) to prove equivalence across all $2^{\text{DATA\_W}}$ inputs rather than finite regressions; (3) expanding RTL generation to multi-module pipelined datapaths with CDC synchronizer verification; and (4) evaluating LLM-generated patches strictly inside the same `iverilog` + `Verilator` + golden-model acceptance sandbox.

---

## 8. References

1. **Tsinghua University — AI-Agent Chip Design & Verification Research (General Reference):** *Vibe-Attention* and related LLM/agent-driven RTL generation, simulation feedback, and hardware verification studies exploring autonomous hardware engineering workflows.
2. **Williams, S.:** *Icarus Verilog (`iverilog` / `vvp`) — Open-Source IEEE 1364 Verilog Simulation and Synthesis Tool (v14.0).* [https://steveicarus.github.io/iverilog/](https://steveicarus.github.io/iverilog/)
3. **Snyder, W.:** *Verilator — Open-Source Verilog/SystemVerilog Simulator and Static Linter (`--lint-only -Wall`, v5.055).* [https://www.veripool.org/verilator/](https://www.veripool.org/verilator/)
4. **Wolf, C. / YosysHQ:** *Yosys Open SYnthesis Suite & OSS CAD Suite (v0.72+).* [https://github.com/YosysHQ/yosys](https://github.com/YosysHQ/yosys)
5. **Harris, D. M. & Harris, S. L.:** *Digital Design and Computer Architecture* — Synchronous RTL pipelines, two's-complement arithmetic, and synthesis fundamentals.
6. **Lyons, R. G.:** *Understanding Digital Signal Processing* — Fixed-point FIR filtering, worst-case bit growth, and accumulator overflow prevention.
