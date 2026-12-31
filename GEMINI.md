# ChipAgent — Persistent Project Rules (GEMINI.md)

## 1. Zero-Fabrication Hardware Verification Invariant
- NEVER fabricate simulation waveforms, vector match counts, Verilator lint outputs, or Yosys synthesis cell counts.
- Every verification result MUST originate from real `iverilog`/`vvp`, `verilator`, and `yosys` executions with SHA-256 provenance of the RTL and testbench files.

## 2. Strictly Bit-Exact Fixed-Point Integer Golden Model (No Floats)
- The Python/NumPy golden reference model MUST use exact integer / fixed-point two's-complement arithmetic (explicit bit-widths, sign extension, accumulator sizing `ACC_W = DATA_W + COEFF_W + ceil(log2(max(2, TAPS)))`, arithmetic right-shift, wrap/saturation).
- NEVER use floating-point (`float32`/`float64`) for bit-exact RTL comparison.
- Every verification run MUST compare RTL outputs against golden outputs vector-by-vector and report exact `matched / total` counts.

## 3. Clean, Synthesizable, Lint-Clean Parametric Verilog & ASCII Paths
- Generated Verilog RTL must be parametric, synthesizable (no latches, synchronous active-low reset `rst_n`), and pass `verilator --lint-only -Wall` with zero warnings.
- Install EDA toolchains and execute temporary compilations/simulations in pure ASCII, space-free directories on Windows to avoid Unicode/space path failures.

## 4. Deterministic-First Architecture & Optional Gemini Layer
- Deterministic specification parsing and deterministic closed-loop RTL repair are the mandatory default backbone (100% functional without any LLM API key).
- Google Gemini API (`google-genai`) is strictly an optional layer that silently disables itself when `GEMINI_API_KEY` is absent.

## 5. Milestones, Testing & Educational Summaries
- Validate every stage with automated `pytest` tests executing real EDA tools and mark each stage with a dedicated Git commit and tag (`stage1-*`, `stage2-*`, `stage3-*`, `stage4-*`).
- End every milestone with a 2–3 sentence explanation tailored to a 1st-year Electrical-Electronics Engineering student for interview readiness.
