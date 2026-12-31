export const API_BASE = 'http://127.0.0.1:8000';

export type BugType = 'acc_truncation' | 'missing_signed' | 'out_valid_latency' | 'random';
export type RunMode = 'acc_truncation' | 'missing_signed' | 'out_valid_latency' | 'clean';

export interface FIRSpec {
  name: string;
  data_w: number;
  coeff_w: number;
  out_w: number;
  coeffs: number[];
  out_shift: number;
  signed: boolean;
  saturate: boolean;
  num_vectors: number;
  seed: number;
}

export interface HealthResponse {
  status: string;
  deterministic_mode: boolean;
  gemini_enabled: boolean;
  oss_cad_root: string;
  supported_bugs: string[];
}

export interface ToolVersions {
  oss_cad_root: string;
  iverilog: string;
  vvp: string;
  verilator: string;
  yosys: string;
}

export interface LintReport {
  tool: string;
  version: string;
  passed: boolean;
  warning_count: number;
  error_count: number;
  warnings: string[];
  errors: string[];
  raw_output: string;
}

export interface SimulationProvenance {
  simulator: string;
  version: string;
  rtl_sha256: string;
  tb_sha256: string;
  timestamp_utc: string;
}

export interface MismatchDetail {
  vector_index: number;
  input_sample: number;
  expected: number;
  actual: number;
  expected_hex: string;
  actual_hex: string;
}

export interface VerificationReport {
  spec: FIRSpec;
  acc_width: number;
  matched_vectors: number;
  total_vectors: number;
  match_pct: number;
  passed: boolean;
  first_mismatches: MismatchDetail[];
  diagnostic_hint: string;
  self_check_banner: string;
  lint_report: LintReport | null;
  provenance: SimulationProvenance;
  vcd_path: string | null;
}

export interface SynthesisReport {
  module_name: string;
  data_w: number;
  num_taps: number;
  acc_w: number;
  yosys_version: string;
  yosys_script: string;
  rtl_cells: Record<string, number>;
  gate_cells: Record<string, number>;
  total_rtl_cells: number;
  total_gate_cells: number;
  flip_flop_count: number;
  combinational_gate_count: number;
  num_wire_bits: number;
  elapsed_s: number;
  rtl_sha256: string;
  timestamp_utc: string;
}

export interface VCDTransition {
  time: number;
  raw: string;
  int_val: number | null;
  hex_val: string | null;
}

export interface VCDSignalTrace {
  name: string;
  scope: string;
  width: number;
  signed: boolean;
  transitions: VCDTransition[];
}

export interface VCDWaveform {
  timescale: string;
  end_time: number;
  signals: Record<string, VCDSignalTrace>;
}

export interface RepairIteration {
  iteration: number;
  rtl_sha256: string;
  lint_warnings: number;
  lint_errors: number;
  matched_vectors: number;
  total_vectors: number;
  match_pct: number;
  diagnostic_class: string;
  diagnosis_summary: string;
  patch_applied: string;
  compile_ok: boolean;
}

export interface RepairReport {
  bug_name: string;
  initial_matched: number;
  final_matched: number;
  total_vectors: number;
  initial_lint_warnings: number;
  final_lint_warnings: number;
  converged: boolean;
  iterations_taken: number;
  history: RepairIteration[];
  initial_rtl: string;
  repaired_rtl: string;
  final_verification: VerificationReport;
}

export interface RepairStartedPayload {
  bug_type_resolved: Exclude<BugType, 'random'>;
  parser_mode: 'deterministic' | 'gemini';
  spec: FIRSpec;
  warnings: string[];
  gemini_enabled: boolean;
}

export interface RepairFinalPayload {
  bug_type_resolved: Exclude<BugType, 'random'>;
  spec: FIRSpec;
  parser_mode: 'deterministic' | 'gemini';
  warnings: string[];
  report: RepairReport;
  waveform: VCDWaveform | null;
  synthesis: SynthesisReport | null;
  ai_commentary: string | null;
  gemini_enabled: boolean;
}

export interface VerifyResponse {
  spec: FIRSpec;
  rtl: string;
  testbench: string;
  verification: VerificationReport;
  waveform: VCDWaveform | null;
  warnings: string[];
}

export interface SynthesizeResponse {
  spec: FIRSpec;
  rtl: string;
  synthesis: SynthesisReport;
}

export const DEFAULT_FIR_SPEC: FIRSpec = {
  name: 'fir_filter',
  data_w: 16,
  coeff_w: 16,
  out_w: 16,
  coeffs: [1, 2, 3, 4, 4, 3, 2, 1],
  out_shift: 4,
  signed: true,
  saturate: true,
  num_vectors: 256,
  seed: 42,
};

export const YOSYS_SCALING_PRESETS: Array<{ label: string; spec: FIRSpec }> = [
  {
    label: '8-bit / 4-tap',
    spec: {
      ...DEFAULT_FIR_SPEC,
      name: 'fir_8b_4t',
      data_w: 8,
      coeff_w: 8,
      out_w: 8,
      coeffs: [1, 2, 2, 1],
      out_shift: 2,
    },
  },
  {
    label: '16-bit / 8-tap',
    spec: {
      ...DEFAULT_FIR_SPEC,
      name: 'fir_16b_8t',
      data_w: 16,
      coeff_w: 16,
      out_w: 16,
      coeffs: [1, 2, 3, 4, 4, 3, 2, 1],
      out_shift: 4,
    },
  },
  {
    label: '24-bit / 16-tap',
    spec: {
      ...DEFAULT_FIR_SPEC,
      name: 'fir_24b_16t',
      data_w: 24,
      coeff_w: 24,
      out_w: 24,
      coeffs: [1, 1, 2, 2, 3, 4, 5, 6, 6, 5, 4, 3, 2, 2, 1, 1],
      out_shift: 6,
    },
  },
];

async function readJsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.text().catch(() => '');
    throw new Error(`HTTP ${res.status}: ${body || res.statusText}`);
  }
  return (await res.json()) as T;
}

export async function fetchHealth(): Promise<HealthResponse> {
  return readJsonOrThrow<HealthResponse>(await fetch(`${API_BASE}/health`));
}

export async function fetchToolchain(): Promise<ToolVersions> {
  return readJsonOrThrow<ToolVersions>(await fetch(`${API_BASE}/toolchain`));
}

export async function runVerify(
  spec: FIRSpec = DEFAULT_FIR_SPEC,
  includeVcd = true,
  maxVcdTimePs = 260_000
): Promise<VerifyResponse> {
  const res = await fetch(`${API_BASE}/verify`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ spec, include_vcd: includeVcd, max_vcd_time_ps: maxVcdTimePs }),
  });
  return readJsonOrThrow<VerifyResponse>(res);
}

export async function runSynthesize(
  spec: FIRSpec,
  rtlOverride?: string
): Promise<SynthesizeResponse> {
  const res = await fetch(`${API_BASE}/synthesize`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      spec,
      ...(rtlOverride ? { rtl_override: rtlOverride } : {}),
    }),
  });
  return readJsonOrThrow<SynthesizeResponse>(res);
}

export interface StreamRepairCallbacks {
  onStarted: (payload: RepairStartedPayload) => void;
  onIteration: (iteration: RepairIteration) => void;
  onCompleted: (payload: RepairFinalPayload) => void;
  onError: (message: string) => void;
}

export async function streamRepair(
  bugType: BugType,
  spec: FIRSpec,
  callbacks: StreamRepairCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE}/repair`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      bug_type: bugType,
      spec,
      max_iterations: 5,
      include_vcd: true,
      include_synthesis: true,
      allow_gemini: true,
    }),
    signal,
  });

  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new Error(`HTTP ${res.status}: ${text || res.statusText}`);
  }
  if (!res.body) {
    throw new Error('SSE stream body missing from /repair response.');
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';

  const dispatchBlock = (block: string) => {
    const trimmed = block.trim();
    if (!trimmed) return;
    let eventName = 'message';
    const dataLines: string[] = [];
    for (const rawLine of trimmed.split(/\r?\n/)) {
      if (rawLine.startsWith('event:')) {
        eventName = rawLine.slice(6).trim();
      } else if (rawLine.startsWith('data:')) {
        dataLines.push(rawLine.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;
    const payload = JSON.parse(dataLines.join('\n')) as Record<string, unknown>;
    if (eventName === 'started') {
      callbacks.onStarted(payload as unknown as RepairStartedPayload);
    } else if (eventName === 'iteration') {
      callbacks.onIteration(payload as unknown as RepairIteration);
    } else if (eventName === 'completed') {
      callbacks.onCompleted(payload as unknown as RepairFinalPayload);
    } else if (eventName === 'error') {
      callbacks.onError(String(payload.message ?? 'Unknown repair error'));
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      dispatchBlock(part);
    }
  }
  if (buffer.trim()) {
    dispatchBlock(buffer);
  }
}
