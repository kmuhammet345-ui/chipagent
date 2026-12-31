"""Pydantic v2 data models for ChipAgent RTL specs, verification, and lint reports."""

from __future__ import annotations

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
