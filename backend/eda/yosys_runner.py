"""Real Yosys synthesis runner returning structured RTL & gate-level cell counts."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time

from backend.golden.fixed_point import compute_acc_width
from backend.rtl import generate_fir_verilog
from backend.schemas import FIRSpec, SynthesisReport

from .toolchain import EDAToolError, build_eda_env, resolve_oss_cad_root, resolve_tool


def _count_flip_flops(cells: dict[str, int]) -> int:
    """Count sequential flip-flop cells across coarse and mapped Yosys cell names."""
    total = 0
    for cell_name, count in cells.items():
        low = cell_name.lower()
        if "dff" in low or "latch" in low:
            total += int(count)
    return total


class YosysRunner:
    """Executes real ``yosys`` synthesis and extracts ``stat -json`` metrics."""

    def __init__(self, oss_cad_root: str | Path | None = None, timeout_s: float = 120.0) -> None:
        self.oss_cad_root = resolve_oss_cad_root(oss_cad_root)
        self.env = build_eda_env(self.oss_cad_root)
        self.yosys_cmd = resolve_tool(self.oss_cad_root, "yosys")
        self.timeout_s = float(timeout_s)
        self._version_cache: str | None = None

    def get_version(self) -> str:
        if self._version_cache is None:
            proc = subprocess.run(
                self.yosys_cmd + ["-V"],
                env=self.env,
                capture_output=True,
                text=True,
                timeout=15.0,
                check=False,
            )
            text = (proc.stdout or proc.stderr).strip()
            self._version_cache = text.splitlines()[0].strip() if text else "yosys (unknown)"
        return self._version_cache

    def synthesize_fir(
        self,
        spec: FIRSpec,
        rtl_override: str | None = None,
    ) -> SynthesisReport:
        """Synthesize a FIR RTL design with real Yosys and return JSON cell statistics."""
        rtl_source = rtl_override if rtl_override is not None else generate_fir_verilog(spec)
        acc_w = compute_acc_width(spec.data_w, spec.coeff_w, len(spec.coeffs))
        return self.synthesize_source(
            rtl_source=rtl_source,
            top_module=spec.name,
            data_w=spec.data_w,
            num_taps=len(spec.coeffs),
            acc_w=acc_w,
        )

    def synthesize_source(
        self,
        rtl_source: str,
        top_module: str,
        data_w: int = 16,
        num_taps: int = 8,
        acc_w: int = 35,
    ) -> SynthesisReport:
        """Run ``proc; opt; stat -json`` and ``synth; stat -json`` on arbitrary Verilog."""
        script = (
            f"read_verilog {top_module}.v; "
            f"hierarchy -check -top {top_module}; "
            "proc; opt; "
            "tee -q -o rtl_stat.json stat -json; "
            f"synth -top {top_module}; "
            "tee -q -o gate_stat.json stat -json"
        )

        ascii_base = Path(self.oss_cad_root).parent / "_chipagent_tmp"
        ascii_base.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(dir=str(ascii_base)) as tmp:
            workdir = Path(tmp)
            (workdir / f"{top_module}.v").write_text(rtl_source, encoding="utf-8")

            proc = subprocess.run(
                self.yosys_cmd + ["-q", "-p", script],
                cwd=str(workdir),
                env=self.env,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                check=False,
            )
            if proc.returncode != 0:
                raise EDAToolError(
                    f"Yosys synthesis failed (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}"
                )

            rtl_json_path = workdir / "rtl_stat.json"
            gate_json_path = workdir / "gate_stat.json"
            if not rtl_json_path.is_file() or not gate_json_path.is_file():
                raise EDAToolError("Yosys did not emit expected stat JSON files.")

            rtl_data = json.loads(rtl_json_path.read_text(encoding="utf-8"))
            gate_data = json.loads(gate_json_path.read_text(encoding="utf-8"))

        elapsed_s = time.perf_counter() - t0
        rtl_design = rtl_data.get("design", {})
        gate_design = gate_data.get("design", {})

        rtl_cells: dict[str, int] = {
            k: int(v) for k, v in rtl_design.get("num_cells_by_type", {}).items()
        }
        gate_cells: dict[str, int] = {
            k: int(v) for k, v in gate_design.get("num_cells_by_type", {}).items()
        }
        total_rtl = int(rtl_design.get("num_cells", sum(rtl_cells.values())))
        total_gate = int(gate_design.get("num_cells", sum(gate_cells.values())))
        ff_count = _count_flip_flops(gate_cells)
        comb_count = max(0, total_gate - ff_count)
        num_wire_bits = int(gate_design.get("num_wire_bits", 0))

        return SynthesisReport(
            module_name=top_module,
            data_w=data_w,
            num_taps=num_taps,
            acc_w=acc_w,
            yosys_version=self.get_version(),
            yosys_script=script,
            rtl_cells=rtl_cells,
            gate_cells=gate_cells,
            total_rtl_cells=total_rtl,
            total_gate_cells=total_gate,
            flip_flop_count=ff_count,
            combinational_gate_count=comb_count,
            num_wire_bits=num_wire_bits,
            elapsed_s=round(elapsed_s, 3),
            rtl_sha256=hashlib.sha256(rtl_source.encode("utf-8")).hexdigest(),
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
        )
