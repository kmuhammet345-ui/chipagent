"""Orchestrator consuming existing golden, rtl, eda, and repair modules untouched."""

from __future__ import annotations

from pathlib import Path
import random
import tempfile
from typing import Callable, Literal

from backend.eda.iverilog_runner import IcarusRunner
from backend.eda.toolchain import probe_tool_versions, resolve_oss_cad_root
from backend.eda.vcd_parser import parse_vcd_file
from backend.eda.yosys_runner import YosysRunner
from backend.repair import AutoRepairEngine, inject_bug
from backend.rtl import generate_fir_testbench, generate_fir_verilog
from backend.schemas import (
    ParseResponse,
    RepairFinalPayload,
    RepairIteration,
    RepairRequest,
    SynthesizeRequest,
    SynthesizeResponse,
    ToolVersions,
    VCDWaveform,
    VerifyRequest,
    VerifyResponse,
)

from .deterministic_parser import parse_command_deterministic
from .gemini_optional import GeminiOptionalAdapter

ConcreteBug = Literal["missing_signed", "acc_truncation", "out_valid_latency"]
ALL_BUGS: tuple[ConcreteBug, ...] = ("missing_signed", "acc_truncation", "out_valid_latency")


class ChipAgentOrchestrator:
    """Connects parser, EDA runners, and closed-loop repair without rewriting them."""

    def __init__(self) -> None:
        self.oss_cad_root = resolve_oss_cad_root()
        self.runner = IcarusRunner(oss_cad_root=self.oss_cad_root)
        self.yosys = YosysRunner(oss_cad_root=self.oss_cad_root)
        self.repair_engine = AutoRepairEngine(oss_cad_root=str(self.oss_cad_root))
        self.gemini = GeminiOptionalAdapter()

    def get_toolchain(self) -> ToolVersions:
        return probe_tool_versions(self.oss_cad_root)

    def parse_prompt(self, prompt: str, allow_gemini: bool = True) -> ParseResponse:
        cmd, is_complete, warnings = parse_command_deterministic(prompt)
        mode: Literal["deterministic", "gemini"] = "deterministic"

        if not is_complete and allow_gemini and self.gemini.is_available:
            gem_cmd = self.gemini.parse_free_text(prompt)
            if gem_cmd is not None:
                cmd = gem_cmd
                mode = "gemini"
                is_complete = True
                warnings.append("Free-text prompt refined via optional Gemini API layer.")

        return ParseResponse(
            command=cmd,
            parser_mode=mode,
            is_complete=is_complete,
            warnings=warnings,
            gemini_enabled=self.gemini.is_available,
        )

    def _run_verify_with_vcd(
        self,
        spec,
        rtl_override: str | None = None,
        include_vcd: bool = True,
        max_vcd_time_ps: int = 300_000,
    ) -> tuple[object, VCDWaveform | None]:
        if not include_vcd:
            rep = self.runner.verify_fir(spec, rtl_override=rtl_override, run_lint=True)
            return rep, None

        ascii_base = self.oss_cad_root.parent / "_chipagent_tmp"
        ascii_base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(ascii_base)) as tmp:
            vcd_file = Path(tmp) / "waves.vcd"
            rep = self.runner.verify_fir(
                spec, rtl_override=rtl_override, run_lint=True, save_vcd_to=vcd_file
            )
            wf = parse_vcd_file(vcd_file, max_time=max_vcd_time_ps) if vcd_file.is_file() else None
            return rep, wf

    def verify(self, req: VerifyRequest) -> VerifyResponse:
        rtl = generate_fir_verilog(req.spec)
        tb = generate_fir_testbench(req.spec, num_vectors=req.spec.num_vectors)
        rep, wf = self._run_verify_with_vcd(
            req.spec,
            rtl_override=rtl,
            include_vcd=req.include_vcd,
            max_vcd_time_ps=req.max_vcd_time_ps,
        )
        return VerifyResponse(
            spec=req.spec,
            rtl=rtl,
            testbench=tb,
            verification=rep,  # type: ignore[arg-type]
            waveform=wf,
            warnings=[],
        )

    def resolve_repair_request(
        self, req: RepairRequest
    ) -> tuple[ConcreteBug, object, Literal["deterministic", "gemini"], list[str]]:
        spec = req.spec
        parser_mode: Literal["deterministic", "gemini"] = "deterministic"
        warnings: list[str] = []
        bug_choice = req.bug_type

        if req.prompt:
            parsed = self.parse_prompt(req.prompt, allow_gemini=req.allow_gemini)
            spec = parsed.command.spec
            parser_mode = parsed.parser_mode
            warnings = parsed.warnings
            if parsed.command.bug_type is not None:
                bug_choice = parsed.command.bug_type

        resolved_bug: ConcreteBug = (
            random.choice(ALL_BUGS) if bug_choice == "random" else bug_choice
        )
        return resolved_bug, spec, parser_mode, warnings

    def repair(
        self,
        req: RepairRequest,
        on_iteration: Callable[[RepairIteration], None] | None = None,
        resolved_bug_override: ConcreteBug | None = None,
        resolved_spec_override=None,
        parser_mode: Literal["deterministic", "gemini"] = "deterministic",
        warnings: list[str] | None = None,
    ) -> RepairFinalPayload:
        if resolved_bug_override is not None and resolved_spec_override is not None:
            resolved_bug = resolved_bug_override
            spec = resolved_spec_override
            warn_list = list(warnings or [])
        else:
            resolved_bug, spec, parser_mode, warn_list = self.resolve_repair_request(req)

        clean_rtl = generate_fir_verilog(spec)
        faulty_rtl = inject_bug(clean_rtl, spec, resolved_bug)
        report = self.repair_engine.repair(
            spec=spec,
            faulty_rtl=faulty_rtl,
            bug_name=resolved_bug,
            max_iterations=req.max_iterations,
            on_iteration=on_iteration,
        )

        waveform: VCDWaveform | None = None
        if req.include_vcd and report.converged:
            _, waveform = self._run_verify_with_vcd(
                spec,
                rtl_override=report.repaired_rtl,
                include_vcd=True,
                max_vcd_time_ps=260_000,
            )

        synthesis = (
            self.yosys.synthesize_fir(spec, rtl_override=report.repaired_rtl)
            if req.include_synthesis
            else None
        )

        ai_commentary: str | None = None
        if req.allow_gemini and self.gemini.is_available:
            ai_commentary = self.gemini.generate_repair_commentary(report)

        return RepairFinalPayload(
            bug_type_resolved=resolved_bug,
            spec=spec,
            parser_mode=parser_mode,
            warnings=warn_list,
            report=report,
            waveform=waveform,
            synthesis=synthesis,
            ai_commentary=ai_commentary,
            gemini_enabled=self.gemini.is_available,
        )

    def synthesize(self, req: SynthesizeRequest) -> SynthesizeResponse:
        rtl = req.rtl_override if req.rtl_override else generate_fir_verilog(req.spec)
        synth = self.yosys.synthesize_fir(req.spec, rtl_override=rtl)
        return SynthesizeResponse(spec=req.spec, rtl=rtl, synthesis=synth)
