"""Unit tests verifying strictly integer bit-exact FIRGoldenModel behavior."""

from __future__ import annotations

from backend.golden.fir_golden import FIRGoldenModel
from backend.golden.fixed_point import compute_acc_width, saturate_signed
from backend.schemas import FIRSpec


def test_acc_width_formula() -> None:
    assert compute_acc_width(16, 16, 8) == 35
    assert compute_acc_width(12, 12, 4) == 26
    assert compute_acc_width(8, 8, 5) == 19


def test_golden_impulse_response_exact_integers() -> None:
    coeffs = [-2, 5, 5, -2]
    spec = FIRSpec(data_w=12, coeff_w=12, out_w=12, coeffs=coeffs, out_shift=0, signed=True, num_vectors=16)
    model = FIRGoldenModel(spec)
    stimulus = [1] + [0] * (len(coeffs) + 3)
    out = model.run(stimulus)
    assert all(isinstance(v, int) for v in out)
    assert out[: len(coeffs)] == coeffs
    assert all(v == 0 for v in out[len(coeffs) :])


def test_golden_saturation_signed_clamping() -> None:
    assert saturate_signed(40000, 16) == 32767
    assert saturate_signed(-40000, 16) == -32768
    assert saturate_signed(1234, 16) == 1234


def test_golden_stimulus_length_and_integer_types() -> None:
    spec = FIRSpec(num_vectors=256)
    model = FIRGoldenModel(spec)
    stim = model.generate_stimulus()
    assert len(stim) == 256
    assert all(type(v) is int for v in stim)
    out = model.run(stim)
    assert len(out) == 256
    assert all(type(v) is int for v in out)
