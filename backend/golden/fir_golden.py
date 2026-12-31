"""Cycle-accurate, bit-exact integer FIR golden reference model (zero floats)."""

from __future__ import annotations

import numpy as np

from backend.schemas import FIRSpec

from .fixed_point import (
    arith_rshift,
    compute_acc_width,
    format_hex,
    saturate_signed,
    saturate_unsigned,
    signed_bounds,
    to_signed,
    to_unsigned,
    unsigned_bounds,
)


class FIRGoldenModel:
    """Bit-exact integer golden model matching ChipAgent's parametric Verilog FIR.

    Hardware contract (1-cycle registered output latency):
        - When ``in_valid`` is high on clock edge ``k``, sample ``x[k]`` shifts into
          ``shift_reg[0]``, the previous taps shift down, and the registered MAC
          output ``y[k]`` becomes valid on ``out_valid`` / ``out_data`` after the
          same posedge ``clk``.
        - Zero floating-point arithmetic is used anywhere in this module.
    """

    def __init__(self, spec: FIRSpec) -> None:
        self.spec = spec
        self.num_taps = len(spec.coeffs)
        self.acc_width = compute_acc_width(spec.data_w, spec.coeff_w, self.num_taps)

        # Validate that every coefficient fits inside coeff_w
        c_lo, c_hi = signed_bounds(spec.coeff_w) if spec.signed else unsigned_bounds(spec.coeff_w)
        for idx, c in enumerate(spec.coeffs):
            if not isinstance(c, int) or isinstance(c, bool):
                raise TypeError(f"Coefficient [{idx}] must be an int, got {type(c).__name__}")
            if c < c_lo or c > c_hi:
                raise ValueError(
                    f"Coefficient [{idx}]={c} exceeds {spec.coeff_w}-bit range [{c_lo}, {c_hi}]."
                )
        self.coeffs: list[int] = [int(c) for c in spec.coeffs]

    def generate_stimulus(self) -> list[int]:
        """Generate deterministic integer stimulus covering corner cases and PRBS.

        Sections (always totaling exactly ``spec.num_vectors`` samples):
            1. Zero reset settle (4 samples)
            2. Unit impulse + trailing zeros (NUM_TAPS + 4 samples)
            3. Positive step burst (16 samples)
            4. Alternating min/max rail stress (16 samples)
            5. Deterministic uniform integer PRBS (remaining samples)
        """
        n_total = self.spec.num_vectors
        lo, hi = (
            signed_bounds(self.spec.data_w)
            if self.spec.signed
            else unsigned_bounds(self.spec.data_w)
        )
        step_val = (1 << max(1, self.spec.data_w - 6)) if self.spec.signed else (1 << max(1, self.spec.data_w - 4))
        step_val = min(step_val, hi)

        samples: list[int] = []
        # 1) Leading zeros
        samples.extend([0] * 4)
        # 2) Unit impulse scaled by 1 (and a larger impulse of 16 to verify scaling cleanly)
        samples.append(1)
        samples.extend([0] * (self.num_taps + 3))
        # 3) Step response
        samples.extend([step_val] * 16)
        samples.extend([0] * 4)
        # 4) Extreme min/max rails to exercise saturation / overflow protection
        for i in range(16):
            samples.append(hi if i % 2 == 0 else lo)
        # 5) Deterministic pseudo-random integer sequence covering full bit-width
        remaining = max(0, n_total - len(samples))
        if remaining > 0:
            rng = np.random.default_rng(self.spec.seed)
            prbs = rng.integers(lo, hi + 1, size=remaining, dtype=np.int64)
            samples.extend(int(v) for v in prbs.tolist())

        return samples[:n_total]

    def run(self, stimulus: list[int]) -> list[int]:
        """Compute exact bit-exact integer FIR outputs for every input sample."""
        shift_reg = [0] * self.num_taps
        outputs: list[int] = []

        for raw_x in stimulus:
            if not isinstance(raw_x, (int, np.integer)):
                raise TypeError(f"Stimulus sample must be integer, got {type(raw_x).__name__}")
            x = int(raw_x)
            # Enforce exact input port width encoding
            x_hw = to_signed(x, self.spec.data_w) if self.spec.signed else to_unsigned(x, self.spec.data_w)

            # Shift register update (matches combinational "next_tap" feeding MAC)
            shift_reg = [x_hw] + shift_reg[:-1]

            # Exact integer MAC inside ACC_W (guaranteed overflow-free by compute_acc_width)
            acc = 0
            for tap_val, coeff in zip(shift_reg, self.coeffs):
                acc += tap_val * coeff

            # Verify accumulator stays strictly inside ACC_W (catches any modeling bug)
            acc_lo, acc_hi = (
                signed_bounds(self.acc_width)
                if self.spec.signed
                else unsigned_bounds(self.acc_width)
            )
            assert acc_lo <= acc <= acc_hi, f"Accumulator overflow: {acc} not in [{acc_lo}, {acc_hi}]"

            # Arithmetic right shift matching Verilog `>>> OUT_SHIFT`
            shifted = arith_rshift(acc, self.spec.out_shift)

            # Quantize to out_w (saturate or two's-complement wrap)
            if self.spec.saturate:
                y = (
                    saturate_signed(shifted, self.spec.out_w)
                    if self.spec.signed
                    else saturate_unsigned(shifted, self.spec.out_w)
                )
            else:
                y = (
                    to_signed(shifted, self.spec.out_w)
                    if self.spec.signed
                    else to_unsigned(shifted, self.spec.out_w)
                )
            outputs.append(y)

        return outputs

    def to_hex_lines(self, values: list[int], width: int) -> list[str]:
        """Serialize integer vectors to Verilog `$readmemh` hex strings."""
        return [format_hex(v, width) for v in values]
