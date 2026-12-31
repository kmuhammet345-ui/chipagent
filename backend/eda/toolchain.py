"""OSS CAD Suite discovery, environment construction, and version probing."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

from backend.schemas import ToolVersions

DEFAULT_OSS_CAD_ROOT = Path(r"C:\Users\M.ahmet\AppData\Local\Programs\oss-cad-suite")


class EDAToolError(RuntimeError):
    """Raised when an open-source EDA binary is missing or fails to execute."""


def resolve_oss_cad_root(explicit_root: str | Path | None = None) -> Path:
    """Locate the pure-ASCII OSS CAD Suite directory."""
    candidates: list[Path] = []
    if explicit_root is not None:
        candidates.append(Path(explicit_root))
    env_root = os.getenv("OSS_CAD_SUITE_PATH")
    if env_root:
        candidates.append(Path(env_root))
    candidates.append(DEFAULT_OSS_CAD_ROOT)

    for c in candidates:
        if (c / "bin").is_dir():
            return c.resolve()

    raise EDAToolError(
        "OSS CAD Suite directory not found. Set OSS_CAD_SUITE_PATH or install to "
        f"{DEFAULT_OSS_CAD_ROOT}."
    )


def build_eda_env(oss_cad_root: Path) -> dict[str, str]:
    """Construct subprocess env matching OSS CAD Suite's environment.bat."""
    env = os.environ.copy()
    bin_dir = str(oss_cad_root / "bin")
    lib_dir = str(oss_cad_root / "lib")
    share_dir = oss_cad_root / "share"

    env["PATH"] = os.pathsep.join([bin_dir, lib_dir, env.get("PATH", "")])
    env["YOSYSHQ_ROOT"] = str(oss_cad_root)
    if (share_dir / "verilator").is_dir():
        env["VERILATOR_ROOT"] = str(share_dir / "verilator")
    if (share_dir / "yosys").is_dir():
        env["YOSYS_LIB"] = str(share_dir / "yosys")
    return env


def resolve_tool(oss_cad_root: Path, name: str) -> list[str]:
    """Return executable command list for a tool inside OSS CAD Suite."""
    bin_dir = oss_cad_root / "bin"
    # On Windows OSS CAD Suite, prefer the native compiled verilator_bin.exe
    if name == "verilator":
        vbin = bin_dir / "verilator_bin.exe"
        if vbin.is_file():
            return [str(vbin)]
    for suffix in (".exe", ".bat", ".cmd"):
        cand = bin_dir / f"{name}{suffix}"
        if cand.is_file():
            return [str(cand)]
    found = shutil.which(name, path=str(bin_dir))
    if found:
        return [found]
    raise EDAToolError(f"Tool '{name}' not found inside {bin_dir}")


def _first_line(cmd: list[str], env: dict[str, str]) -> str:
    proc = subprocess.run(
        cmd,
        env=env,
        capture_output=True,
        text=True,
        timeout=15.0,
        check=False,
    )
    out = (proc.stdout or proc.stderr).strip()
    if not out:
        raise EDAToolError(f"Command {cmd} returned empty output (rc={proc.returncode}).")
    return out.splitlines()[0].strip()


def probe_tool_versions(oss_cad_root: str | Path | None = None) -> ToolVersions:
    """Query real version banners for iverilog, vvp, verilator, and yosys."""
    root = resolve_oss_cad_root(oss_cad_root)
    env = build_eda_env(root)

    iv_cmd = resolve_tool(root, "iverilog") + ["-V"]
    vvp_cmd = resolve_tool(root, "vvp") + ["-V"]
    vl_cmd = resolve_tool(root, "verilator") + ["--version"]
    ys_cmd = resolve_tool(root, "yosys") + ["-V"]

    return ToolVersions(
        oss_cad_root=str(root),
        iverilog=_first_line(iv_cmd, env),
        vvp=_first_line(vvp_cmd, env),
        verilator=_first_line(vl_cmd, env),
        yosys=_first_line(ys_cmd, env),
    )
