"""Real Icarus Verilog (iverilog + vvp) simulation runner using pure-ASCII scratch dirs."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from backend.golden.comparator import compare_vectors
from backend.golden.fir_golden import FIRGoldenModel
from backend.golden.fixed_point import to_signed, to_unsigned
from backend.rtl import generate_fir_testbench, generate_fir_verilog
from backend.schemas import (
    FIRSpec,
    LintReport,
    SimulationProvenance,
    VerificationReport,
)

from .toolchain import EDAToolError, build_eda_env, resolve_oss_cad_root, resolve_tool
from .verilator_runner import VerilatorLinter


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_hex_output(output_file: Path, out_w: int, signed: bool) -> list[int]:
    """Parse hex samples written by Verilog `$fdisplay` into exact Python integers."""
    values: list[int] = []
    for raw_line in output_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip().lower()
        if not line:
            continue
        if "x" in line or "z" in line:
            raise EDAToolError(f"Unknown logic state ('x'/'z') in RTL output: {line}")
        raw_val = int(line, 16)
        values.append(to_signed(raw_val, out_w) if signed else to_unsigned(raw_val, out_w))
    return values


class IcarusRunner:
    """Compiles and simulates Verilog RTL with real iverilog + vvp."""

    def __init__(self, oss_cad_root: str | Path | None = None, timeout_s: float = 30.0) -> None:
        self.oss_cad_root = resolve_oss_cad_root(oss_cad_root)
        self.env = build_eda_env(self.oss_cad_root)
        self.iverilog_cmd = resolve_tool(self.oss_cad_root, "iverilog")
        self.vvp_cmd = resolve_tool(self.oss_cad_root, "vvp")
        self.timeout_s = float(timeout_s)
        self._version_cache: str | None = None

    def get_version(self) -> str:
        if self._version_cache is None:
            proc = subprocess.run(
                self.iverilog_cmd + ["-V"],
                env=self.env,
                capture_output=True,
                text=True,
                timeout=15.0,
                check=False,
            )
            text = (proc.stdout or proc.stderr).strip()
            self._version_cache = text.splitlines()[0].strip() if text else "iverilog (unknown)"
        return self._version_cache

    def run_raw(
        self,
        rtl_source: str,
        tb_source: str,
        extra_files: dict[str, str] | None = None,
        save_vcd_to: Path | None = None,
    ) -> tuple[str, str, SimulationProvenance]:
        """Compile and run arbitrary RTL + TB inside a pure-ASCII temp directory."""
        # Use a guaranteed pure-ASCII temp directory (under ProgramData/Local or C:\Temp)
        ascii_base = Path(self.oss_cad_root).parent / "_chipagent_tmp"
        ascii_base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(ascii_base)) as tmp:
            workdir = Path(tmp)
            rtl_path = workdir / "dut.v"
            tb_path = workdir / "tb.v"
            vvp_path = workdir / "sim.vvp"
            rtl_path.write_text(rtl_source, encoding="utf-8")
            tb_path.write_text(tb_source, encoding="utf-8")
            if extra_files:
                for fname, content in extra_files.items():
                    (workdir / fname).write_text(content, encoding="utf-8")

            comp = subprocess.run(
                self.iverilog_cmd + ["-g2012", "-Wall", "-o", "sim.vvp", "dut.v", "tb.v"],
                cwd=str(workdir),
                env=self.env,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
            )
            if comp.returncode != 0:
                raise EDAToolError(
                    f"iverilog compilation failed (rc={comp.returncode}):\n"
                    f"{comp.stdout}\n{comp.stderr}"
                )

            sim = subprocess.run(
                self.vvp_cmd + ["sim.vvp"],
                cwd=str(workdir),
                env=self.env,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
            )
            if sim.returncode != 0:
                raise EDAToolError(
                    f"vvp simulation failed (rc={sim.returncode}):\n{sim.stdout}\n{sim.stderr}"
                )

            vcd_file = workdir / "waves.vcd"
            if save_vcd_to is not None and vcd_file.is_file():
                save_vcd_to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(vcd_file, save_vcd_to)

            out_file = workdir / "rtl_output.txt"
            rtl_out_text = out_file.read_text(encoding="utf-8") if out_file.is_file() else ""

            prov = SimulationProvenance(
                simulator="iverilog/vvp",
                version=self.get_version(),
                rtl_sha256=_sha256_text(rtl_source),
                tb_sha256=_sha256_text(tb_source),
                timestamp_utc=datetime.now(timezone.utc).isoformat(),
            )
            return sim.stdout, rtl_out_text, prov

    def verify_fir(
        self,
        spec: FIRSpec,
        rtl_override: str | None = None,
        run_lint: bool = True,
        save_vcd_to: Path | None = None,
    ) -> VerificationReport:
        """Execute full bit-exact FIR verification: Golden -> Verilator -> Icarus -> Compare."""
        golden = FIRGoldenModel(spec)
        stimulus = golden.generate_stimulus()
        expected = golden.run(stimulus)

        rtl_source = rtl_override if rtl_override is not None else generate_fir_verilog(spec)
        tb_source = generate_fir_testbench(spec, num_vectors=len(stimulus))

        lint_report: LintReport | None = None
        if run_lint:
            linter = VerilatorLinter(oss_cad_root=self.oss_cad_root)
            lint_report = linter.lint(rtl_source, top_module=spec.name)

        stim_hex = "\n".join(golden.to_hex_lines(stimulus, spec.data_w)) + "\n"
        exp_hex = "\n".join(golden.to_hex_lines(expected, spec.out_w)) + "\n"

        # Run real simulation in pure-ASCII scratch folder
        ascii_base = Path(self.oss_cad_root).parent / "_chipagent_tmp"
        ascii_base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(ascii_base)) as tmp:
            workdir = Path(tmp)
            (workdir / f"{spec.name}.v").write_text(rtl_source, encoding="utf-8")
            (workdir / f"tb_{spec.name}.v").write_text(tb_source, encoding="utf-8")
            (workdir / "stimulus.hex").write_text(stim_hex, encoding="utf-8")
            (workdir / "expected.hex").write_text(exp_hex, encoding="utf-8")

            comp = subprocess.run(
                self.iverilog_cmd
                + ["-g2012", "-Wall", "-o", "sim.vvp", f"{spec.name}.v", f"tb_{spec.name}.v"],
                cwd=str(workdir),
                env=self.env,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
            )
            if comp.returncode != 0:
                raise EDAToolError(
                    f"iverilog compile failed (rc={comp.returncode}):\n{comp.stdout}\n{comp.stderr}"
                )

            sim = subprocess.run(
                self.vvp_cmd + ["sim.vvp"],
                cwd=str(workdir),
                env=self.env,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
            )
            if sim.returncode != 0:
                raise EDAToolError(
                    f"vvp simulation failed (rc={sim.returncode}):\n{sim.stdout}\n{sim.stderr}"
                )

            out_file = workdir / "rtl_output.txt"
            if not out_file.is_file():
                raise EDAToolError("Simulation did not produce rtl_output.txt.")
            actual = _parse_hex_output(out_file, spec.out_w, spec.signed)

            vcd_saved: str | None = None
            vcd_file = workdir / "waves.vcd"
            if save_vcd_to is not None and vcd_file.is_file():
                save_vcd_to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(vcd_file, save_vcd_to)
                vcd_saved = str(save_vcd_to)

        banner = ""
        for line in sim.stdout.splitlines():
            if "SELF_CHECK:" in line:
                banner = line.strip()
                break

        matched, total, mismatches, hint = compare_vectors(
            stimulus, expected, actual, out_w=spec.out_w, signed=spec.signed
        )
        match_pct = (matched / total * 100.0) if total > 0 else 0.0
        passed = matched == total and (lint_report is None or lint_report.passed)

        return VerificationReport(
            spec=spec,
            acc_width=golden.acc_width,
            matched_vectors=matched,
            total_vectors=total,
            match_pct=match_pct,
            passed=passed,
            first_mismatches=mismatches,
            diagnostic_hint=hint,
            self_check_banner=banner,
            lint_report=lint_report,
            provenance=SimulationProvenance(
                simulator="iverilog/vvp",
                version=self.get_version(),
                rtl_sha256=_sha256_text(rtl_source),
                tb_sha256=_sha256_text(tb_source),
                timestamp_utc=datetime.now(timezone.utc).isoformat(),
            ),
            vcd_path=vcd_saved,
        )
