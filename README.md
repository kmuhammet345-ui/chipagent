# ChipAgent

**ChipAgent** is an autonomous digital RTL design, bit-exact verification, and closed-loop auto-repair system that generates parametric synthesizable Verilog **FIR filters**, validates every design against a strictly integer Python/NumPy golden model on real **Icarus Verilog** and **Verilator**, and reports real gate/flip-flop scaling via **Yosys**. In real `iverilog/vvp` + `Verilator 5.055` testing, a silent accumulator bit-truncation fault (`acc_truncation`) still passed **`206/256` (`80.47%`)** of test vectors—only failing on large signals with **`8` Verilator `-Wall` warnings**—yet ChipAgent diagnosed `ACC_WIDTH_TRUNCATION`, widened the accumulator and product paths to overflow-free `ACC_W = 35` bits, and recovered **`256/256` (`100.0%`) bit-exact match with `0` warnings** in **`2` iterations**. Every match count, warning, VCD transition, and synthesis cell number comes strictly from real OSS CAD Suite execution with SHA-256 RTL provenance—zero fabricated metrics, and 100% functional in **deterministic mode without any LLM API key**.

---

## System Architecture

```mermaid
flowchart TD
    U["User Prompt / Spec (TR/EN Text or JSON)"] --> P["Deterministic Regex Parser (Default, Zero API Key)"]
    P -->|"Ambiguous Free Text (Optional)"| G["Gemini API Layer (google-genai, Optional)"]
    P -->|"FIRSpec / RepairRequest JSON"| O["ChipAgent Orchestrator"]
    G -->|"FIRSpec / RepairRequest JSON"| O

    O --> GEN["Parametric Verilog RTL + Self-Checking TB Generator"]
    O --> GOLD["Bit-Exact Integer FIRGoldenModel (Pure int, Zero Float)"]

    subgraph LOOP["Closed-Loop Verification & Auto-Repair Engine"]
        GEN -->|"fir_filter.v + tb_fir_filter.v"| SIM["Real iverilog 14.0 / vvp Simulation"]
        GEN -->|"Static Analysis"| LINT["Real Verilator 5.055 (--lint-only -Wall)"]
        SIM -->|"rtl_output.txt + waves.vcd"| CMP["Vector-by-Vector Comparator"]
        GOLD -->|"expected.hex (256 vectors)"| CMP
        CMP -->|"SSE Event: iteration"| API["FastAPI Backend (/verify, /synthesize, /repair SSE)"]
        CMP -->|"Mismatch or Lint Warnings"| DIAG["Root-Cause Diagnoser & Targeted RTL Patcher"]
        DIAG -->|"Patched Verilog RTL"| SIM
    end

    SIM -->|"waves.vcd"| VCD["VCD Waveform Parser (6 Digital Channels)"]
    DIAG -->|"256/256, 0 Warnings"| YOS["Real Yosys 0.72+ Synthesis (synth; stat -json)"]
    VCD --> API
    YOS --> API
```

### Key Engineering Decisions
- **Pure Integer Bit-Exact Golden Model (Zero Float):** `FIRGoldenModel` mirrors two's-complement hardware semantics exactly—signed extension, overflow-free `ACC_W` sizing, arithmetic right shift, and saturation—eliminating floating-point rounding drift during verification.
- **Deterministic-First Architecture:** A rule/regex parser converts Turkish and English hardware commands (e.g., `16-bit 8-tap signed FIR`, `acc_truncation`) directly into Pydantic v2 `FIRSpec` / `RepairRequest` models with zero API key required. The **Google Gemini API** is strictly optional for free-text parsing and post-repair commentary.
- **Evidence-Driven Closed-Loop Repair:** Rather than rewriting RTL blindly, `auto_repair.py` combines `iverilog` compile status, `Verilator -Wall` warning counts, and comparator mismatch signatures to classify root causes (`ACC_WIDTH_TRUNCATION`, `MISSING_SIGNED_ARITH`, `OUT_VALID_LATENCY_MISMATCH`) and apply targeted patches until **`256/256 (0 warnings)`** is verified.

---

## Validation Results

> All numbers below come strictly from real **OSS CAD Suite (`2026-12-31`)** executions verified by automated `pytest` tests (`17 passed`).

### Installed EDA Toolchain (Pure ASCII Path)

| Tool | Exact Version Output |
| :--- | :--- |
| **`iverilog` / `vvp`** | `Icarus Verilog version 14.0 (devel) (s20260301-1878-g3d9bdcc7e-dirty)` |
| **`verilator`** | `Verilator 5.055 devel rev v5.054-727-g9921a88d4 (mod)` |
| **`yosys`** | `Yosys 0.72+162 (git sha1 4d3a41fae, Release, GNU /usr/bin/x86_64-w64-mingw32-g++ 15.2.1)` |

---

### 1. Stage 1 — Bit-Exact Parametric N-bit FIR Verification

| Configuration | Coefficients | `ACC_W` | `out_shift` | Matched / Total | Verilator `-Wall` |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **16-bit / 8-tap Signed Symmetric** | `[1, 2, 3, 4, 4, 3, 2, 1]` | `35 bit` | `4` | **`256/256 (100.0%)`** | **`0 warnings`** |
| **12-bit / 4-tap Negative Coeffs** | `[-2, 5, 5, -2]` | `26 bit` | `2` | **`256/256 (100.0%)`** | **`0 warnings`** |

---

### 2. Stage 2.1 — Real Yosys Gate & Flip-Flop Scaling (`synth -top <top>; stat -json`)

| Configuration | Module | `ACC_W` | RTL Cells | Flip-Flops (FF) | Comb Gates | Total Gate Cells | Wire Bits | Runtime |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **8-bit / 4-tap** | `fir_8b_4t` | `18b` | `13` (`0 $mul`) | **`33`** | `140` | **`173`** | `284` | `0.83 s` |
| **16-bit / 8-tap** | `fir_16b_8t` | `35b` | `23` (`2 $mul`) | **`129`** | `864` | **`993`** | `1,338` | `1.11 s` |
| **24-bit / 16-tap** | `fir_24b_16t` | `52b` | `43` (`6 $mul`) | **`385`** | `2,999` | **`3,384`** | `4,283` | `1.72 s` |

![Stage 2 Yosys Scaling](outputs/stage2_yosys_scaling.png)

---

### 3. Stage 2.2 — Real VCD Waveform Extraction (`waves.vcd`, `timescale: 1ps`)

Extracted directly from the first `260 ns` of Icarus Verilog `stage1_waves.vcd`:

| Signal | Width / Type | Transitions | Observed Behavior |
| :--- | :---: | :---: | :--- |
| **`clk`** | `1 bit unsigned` | `53` | Periodic clock toggling across `0–260 ns` |
| **`rst_n`** | `1 bit unsigned` | `2` | Active-low reset deassertion |
| **`in_valid`** | `1 bit unsigned` | `2` | Input stream enable |
| **`in_data`** | `16 bit signed` | `4` | Step input to `1024` (`0x0400`) at `200 ns` |
| **`out_valid`** | `1 bit unsigned` | `3` | Valid handshake aligned with pipeline latency |
| **`out_data`** | `16 bit signed` | `8` | Step response staircase `0 → 64 → 192 → 384 → 640 → 896 → 1088` (`0x0440`) |

![Stage 2 VCD Waveform](outputs/stage2_vcd_waveform.png)

---

### 4. Stage 2.3 & Stage 3 — Closed-Loop Auto-Repair (`3/3` Scenarios Converged)

| Injected Fault | Initial Matched | Initial Lint | Diagnosed Root Cause | Iterations | Final Matched | Final Lint |
| :--- | :---: | :---: | :--- | :---: | :---: | :---: |
| **`acc_truncation`** | **`206/256 (80.47%)`** | **`8 warnings`** | `ACC_WIDTH_TRUNCATION` | `2` | **`256/256 (100.0%)`** | **`0 warnings`** |
| **`missing_signed`** | `0/256 (0.00%)` | `0 warnings` | `MISSING_SIGNED_ARITH` | `2` | **`256/256 (100.0%)`** | **`0 warnings`** |
| **`out_valid_latency`** | `0/256 (0.00%)` | `0 warnings` | `OUT_VALID_LATENCY_MISMATCH` | `2` | **`256/256 (100.0%)`** | **`0 warnings`** |

---

## Live Demo

Interactive **React + Vite + Plotly.js** studio consuming the FastAPI REST and live SSE endpoints with zero backend edits and zero fabricated data—every match count, waveform edge, Verilog line, and Yosys bar originates from real OSS CAD Suite runs:

![ChipAgent Live Web UI Demo](outputs/chipagent_demo.gif)

*Walkthrough (6 frames, `1280×720` capture): Landing hero card with live toolchain pills → `acc_truncation` live SSE recovery (`206/256, 8 warn → 256/256, 0 warn`) → `missing_signed` recovery (`0/256 → 256/256`) → 6-channel real `waves.vcd` timing diagram → syntax-highlighted Verilog RTL viewer with live clipboard copy feedback → 3-config real Yosys scaling bar chart & table.*

**3-Tab Engineering Workflow:**
- **Verify & Auto-Repair (Default):** Features a one-click **`acc_truncation`** hero card spotlighting the `80.47%` silent overflow failure (`206/256, 8 warn → ACC_WIDTH_TRUNCATION → 256/256, 0 warn`), mode selector pills (`acc_truncation`, `missing_signed`, `out_valid_latency`, `Clean`), KPI strip, live SSE iteration timeline cards, and dual-axis Plotly convergence chart.
- **Waveform Viewer:** Renders real `waves.vcd` JSON traces as a 6-channel logic-analyzer timing diagram (`clk`, `rst_n`, `in_valid`, `in_data`, `out_valid`, `out_data`) with step transitions and numeric bus labels plus a signal metadata table.
- **RTL & Yosys Synthesis:** Provides a syntax-highlighted Verilog viewer with line numbers, **Repaired / Buggy RTL** toggle, accessible clipboard copy (`role="status"`), `.v` download, and a live 3-config Yosys scaling comparison calling `POST /synthesize` for `8-bit/4-tap`, `16-bit/8-tap`, and `24-bit/16-tap`.
- **System Theme & Accessibility:** Automatically follows OS light/dark preference (`color-scheme: light dark`) with a System/Light/Dark override, single-row accessible tabs (`aria-selected`), and responsive layout.

Read the full [Technical Report (PDF-ready)](TECHNICAL_REPORT.md) for methodology, bit-exact golden model, and validation details.

---

## Quick Start (Backend + Frontend)

```powershell
# Terminal 1 — FastAPI Backend (Icarus Verilog + Verilator + Yosys)
cd chipagent
.\.venv\Scripts\uvicorn.exe backend.main:app --reload --port 8000

# Terminal 2 — React + Vite + Plotly.js Frontend
cd chipagent\frontend
npm install
npm run dev
```

Open the web studio at `http://127.0.0.1:5173` and Swagger UI at `http://127.0.0.1:8000/docs`.

### Environment Variables (`.env`)
- `OSS_CAD_SUITE_PATH`: Path to the OSS CAD Suite directory (defaults to `C:\Users\M.ahmet\AppData\Local\Programs\oss-cad-suite`).
- `GEMINI_API_KEY`: **Optional.** Leave unset to run 100% deterministically. When set, enables free-text NL parsing and post-repair engineering commentary via `google-genai`.

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
