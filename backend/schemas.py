"""Pydantic v2 data models for ChipAgent RTL specs, verification, and lint reports."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class FIRSpec(BaseModel):
    """Parametric fixed-point N-bit FIR filter hardware specification."""

    name: str = Field(default="fir_filter", description="Top-level Verilog module name.")
    data_w: int = Field(default=16, ge=4, le=32, description="Input sample bit width.")
    coeff_w: int = Field(default=16, ge=4, le=32, description="Tap coefficient bit width.")
    out_w: int = Field(default=16, ge=4, le=32, description="Output sample bit width.")
    coeffs: list[int] = Field(
        default_factory=lambda: [1, 2, 3, 4, 4, 3, 2, 1],
        min_length=2,
        max_length=64,
        description="Integer tap coefficients in fixed-point representation.",
    )
    out_shift: int = Field(default=4, ge=0, le=32, description="Arithmetic right shift before output.")
    signed: bool = Field(default=True, description="Two's-complement signed arithmetic when True.")
    saturate: bool = Field(default=True, description="Clamp overflow to output bounds when True; wrap when False.")
    num_vectors: int = Field(default=256, ge=16, le=4096, description="Number of stimulus vectors.")
    seed: int = Field(default=42, description="Deterministic PRNG seed for test vector generation.")


class ToolVersions(BaseModel):
    """Real version strings reported by the installed OSS CAD Suite binaries."""

    oss_cad_root: str
    iverilog: str
    vvp: str
    verilator: str
    yosys: str


class SimulationProvenance(BaseModel):
    """Provenance metadata proving verification executed on real EDA tools."""

    simulator: str = Field(default="iverilog/vvp")
    version: str
    rtl_sha256: str
    tb_sha256: str
    timestamp_utc: str


class LintReport(BaseModel):
    """Structured Verilator static lint report (--lint-only -Wall)."""

    tool: str = "verilator"
    version: str
    passed: bool
    warning_count: int
    error_count: int
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    raw_output: str = ""


class MismatchDetail(BaseModel):
    """Single vector discrepancy between golden integer model and RTL output."""

    vector_index: int
    input_sample: int
    expected: int
    actual: int
    expected_hex: str
    actual_hex: str


class VerificationReport(BaseModel):
    """Complete bit-exact verification result for a generated FIR RTL design."""

    spec: FIRSpec
    acc_width: int
    matched_vectors: int
    total_vectors: int
    match_pct: float
    passed: bool
    first_mismatches: list[MismatchDetail] = Field(default_factory=list)
    diagnostic_hint: str
    self_check_banner: str
    lint_report: LintReport | None = None
    provenance: SimulationProvenance
    vcd_path: str | None = None


class SynthesisReport(BaseModel):
    """Real Yosys synthesis cell and wire statistics for a Verilog module."""

    module_name: str
    data_w: int
    num_taps: int
    acc_w: int
    yosys_version: str
    yosys_script: str
    rtl_cells: dict[str, int]
    gate_cells: dict[str, int]
    total_rtl_cells: int
    total_gate_cells: int
    flip_flop_count: int
    combinational_gate_count: int
    num_wire_bits: int
    elapsed_s: float
    rtl_sha256: str
    timestamp_utc: str


class VCDTransition(BaseModel):
    """Single timestamped signal value transition extracted from a real VCD file."""

    time: int
    raw: str
    int_val: int | None = None
    hex_val: str | None = None


class VCDSignalTrace(BaseModel):
    """Full transition trace for one digital signal from real VCD output."""

    name: str
    scope: str
    width: int
    signed: bool
    transitions: list[VCDTransition]


class VCDWaveform(BaseModel):
    """Structured digital waveform parsed from an Icarus Verilog waves.vcd file."""

    timescale: str
    end_time: int
    signals: dict[str, VCDSignalTrace]


class RepairIteration(BaseModel):
    """Single closed-loop verification & repair step logged for transparency / SSE."""

    iteration: int
    rtl_sha256: str
    lint_warnings: int
    lint_errors: int
    matched_vectors: int
    total_vectors: int
    match_pct: float
    diagnostic_class: str
    diagnosis_summary: str
    patch_applied: str
    compile_ok: bool = True


class RepairReport(BaseModel):
    """End-to-end result of closed-loop automatic RTL bug diagnosis & patching."""

    bug_name: str
    initial_matched: int
    final_matched: int
    total_vectors: int
    initial_lint_warnings: int
    final_lint_warnings: int
    converged: bool
    iterations_taken: int
    history: list[RepairIteration]
    initial_rtl: str
    repaired_rtl: str
    final_verification: VerificationReport


IntentType = Literal["verify", "repair", "synthesize"]
BugChoice = Literal["missing_signed", "acc_truncation", "out_valid_latency", "random"]


class ParsedDesignCommand(BaseModel):
    """Structured hardware command produced by deterministic-first or optional Gemini parser."""

    intent: IntentType = "verify"
    spec: FIRSpec
    bug_type: BugChoice | None = None
    parser_mode: Literal["deterministic", "gemini"] = "deterministic"
    raw_input: str = ""


class ParseRequest(BaseModel):
    """Request payload for POST /parse."""

    prompt: str = Field(..., min_length=2)
    allow_gemini: bool = Field(
        default=True,
        description="Allow optional Gemini fallback for ambiguous free-text when GEMINI_API_KEY is set.",
    )


class ParseResponse(BaseModel):
    """Response payload from deterministic-first hardware parser."""

    command: ParsedDesignCommand
    parser_mode: Literal["deterministic", "gemini"]
    is_complete: bool
    warnings: list[str] = Field(default_factory=list)
    gemini_enabled: bool = False


class VerifyRequest(BaseModel):
    """Request payload for POST /verify."""

    spec: FIRSpec = Field(default_factory=FIRSpec)
    include_vcd: bool = Field(default=True, description="Parse real waves.vcd for waveform viewer.")
    max_vcd_time_ps: int = Field(default=300_000, ge=10_000)


class VerifyResponse(BaseModel):
    """Full verification result including real RTL, testbench, lint, match count, and VCD."""

    spec: FIRSpec
    rtl: str
    testbench: str
    verification: VerificationReport
    waveform: VCDWaveform | None = None
    warnings: list[str] = Field(default_factory=list)


class RepairRequest(BaseModel):
    """Request payload for POST /repair (SSE live auto-repair stream)."""

    bug_type: BugChoice = Field(
        default="acc_truncation",
        description="Fault to inject and auto-repair (or 'random').",
    )
    spec: FIRSpec = Field(default_factory=FIRSpec)
    prompt: str | None = Field(default=None, description="Optional natural-language override prompt.")
    max_iterations: int = Field(default=5, ge=2, le=10)
    include_vcd: bool = Field(default=True)
    include_synthesis: bool = Field(default=True)
    allow_gemini: bool = Field(default=True)


class RepairFinalPayload(BaseModel):
    """Final SSE 'completed' payload containing real repaired RTL, stats, and waveform."""

    bug_type_resolved: Literal["missing_signed", "acc_truncation", "out_valid_latency"]
    spec: FIRSpec
    parser_mode: Literal["deterministic", "gemini"]
    warnings: list[str] = Field(default_factory=list)
    report: RepairReport
    waveform: VCDWaveform | None = None
    synthesis: SynthesisReport | None = None
    ai_commentary: str | None = None
    gemini_enabled: bool = False


class SynthesizeRequest(BaseModel):
    """Request payload for POST /synthesize."""

    spec: FIRSpec = Field(default_factory=FIRSpec)
    rtl_override: str | None = Field(default=None, description="Optional explicit Verilog source.")


class SynthesizeResponse(BaseModel):
    """Real Yosys synthesis report + RTL source."""

    spec: FIRSpec
    rtl: str
    synthesis: SynthesisReport
