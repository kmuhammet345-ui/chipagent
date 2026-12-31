"""Real Verilator static lint runner (--lint-only -Wall)."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import tempfile

from backend.schemas import LintReport

from .toolchain import build_eda_env, resolve_oss_cad_root, resolve_tool


class VerilatorLinter:
    """Runs real ``verilator --lint-only -Wall`` inside a pure-ASCII temp directory."""

    def __init__(self, oss_cad_root: str | Path | None = None, timeout_s: float = 30.0) -> None:
        self.oss_cad_root = resolve_oss_cad_root(oss_cad_root)
        self.env = build_eda_env(self.oss_cad_root)
        self.verilator_cmd = resolve_tool(self.oss_cad_root, "verilator")
        self.timeout_s = float(timeout_s)
        self._version_cache: str | None = None

    def get_version(self) -> str:
        if self._version_cache is None:
            proc = subprocess.run(
                self.verilator_cmd + ["--version"],
                env=self.env,
                capture_output=True,
                text=True,
                timeout=15.0,
                check=False,
            )
            text = (proc.stdout or proc.stderr).strip()
            self._version_cache = text.splitlines()[0].strip() if text else "verilator (unknown)"
        return self._version_cache

    def lint(self, rtl_source: str, top_module: str = "fir_filter") -> LintReport:
        """Lint Verilog source with ``--lint-only -Wall`` and parse warnings/errors."""
        ascii_base = Path(self.oss_cad_root).parent / "_chipagent_tmp"
        ascii_base.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(ascii_base)) as tmp:
            workdir = Path(tmp)
            rtl_path = workdir / f"{top_module}.v"
            rtl_path.write_text(rtl_source, encoding="utf-8")

            proc = subprocess.run(
                self.verilator_cmd
                + ["--lint-only", "-Wall", "--top-module", top_module, f"{top_module}.v"],
                cwd=str(workdir),
                env=self.env,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
            )

        combined = "\n".join(p for p in (proc.stdout, proc.stderr) if p).strip()
        warnings: list[str] = []
        errors: list[str] = []
        for line in combined.splitlines():
            s = line.strip()
            if re.match(r"^%Warning", s):
                warnings.append(s)
            elif re.match(r"^%Error", s) and "Exiting due to" not in s:
                errors.append(s)

        passed = proc.returncode == 0 and len(warnings) == 0 and len(errors) == 0
        return LintReport(
            tool="verilator",
            version=self.get_version(),
            passed=passed,
            warning_count=len(warnings),
            error_count=len(errors),
            warnings=warnings,
            errors=errors,
            raw_output=combined,
        )
