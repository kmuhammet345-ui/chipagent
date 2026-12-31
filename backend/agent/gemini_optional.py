"""Optional Google Gemini API adapter (gracefully disabled without GEMINI_API_KEY).

Mirrors AnalogMind's exact pattern: uses the current ``google-genai`` Interactions
API (``model="gemini-helium"``). When ``GEMINI_API_KEY`` is missing or the SDK is
not installed, every method silently returns ``None`` with zero errors.
"""

from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv

from backend.schemas import ParsedDesignCommand, RepairReport

load_dotenv()

DEFAULT_GEMINI_MODEL = "gemini-helium"


class GeminiOptionalAdapter:
    """Strictly optional LLM layer for free-text parsing and post-repair commentary."""

    def __init__(self, model: str = DEFAULT_GEMINI_MODEL) -> None:
        self.model = model
        self._api_key = os.getenv("GEMINI_API_KEY", "").strip()
        self._client: Any | None = None
        if self._api_key:
            try:
                from google import genai  # type: ignore[import-not-found]

                self._client = genai.Client(api_key=self._api_key)
            except Exception:
                self._client = None

    @property
    def is_available(self) -> bool:
        return self._client is not None

    def parse_free_text(self, prompt: str) -> ParsedDesignCommand | None:
        if not self.is_available or self._client is None:
            return None
        try:
            interaction = self._client.interactions.create(
                model=self.model,
                input=(
                    "Extract a structured FIR hardware design/repair/synthesis command from the request. "
                    "Intent must be one of: verify, repair, synthesize. "
                    "bug_type (only for repair) must be one of: missing_signed, acc_truncation, out_valid_latency, random. "
                    f"Request: {prompt}"
                ),
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": ParsedDesignCommand.model_json_schema(),
                },
            )
            raw_json = interaction.output_text
            if not raw_json:
                return None
            data = json.loads(raw_json)
            data["parser_mode"] = "gemini"
            data["raw_input"] = prompt
            return ParsedDesignCommand.model_validate(data)
        except Exception:
            return None

    def generate_repair_commentary(self, report: RepairReport) -> str | None:
        if not self.is_available or self._client is None:
            return None
        try:
            summary = {
                "bug_name": report.bug_name,
                "initial_matched": f"{report.initial_matched}/{report.total_vectors}",
                "final_matched": f"{report.final_matched}/{report.total_vectors}",
                "initial_lint_warnings": report.initial_lint_warnings,
                "final_lint_warnings": report.final_lint_warnings,
                "iterations": [
                    {
                        "iter": h.iteration,
                        "diag": h.diagnostic_class,
                        "patch": h.patch_applied,
                        "matched": f"{h.matched_vectors}/{h.total_vectors}",
                    }
                    for h in report.history
                ],
            }
            interaction = self._client.interactions.create(
                model=self.model,
                input=(
                    "Write a concise 2-3 sentence hardware engineering summary grounded strictly in these real "
                    "Icarus Verilog / Verilator auto-repair results. Never invent any numbers.\n"
                    f"{json.dumps(summary, indent=2)}"
                ),
            )
            return interaction.output_text
        except Exception:
            return None
