import { useCallback, useEffect, useRef, useState } from 'react';
import {
  DEFAULT_FIR_SPEC,
  YOSYS_SCALING_PRESETS,
  fetchHealth,
  fetchToolchain,
  runSynthesize,
  runVerify,
  streamRepair,
  type HealthResponse,
  type RepairFinalPayload,
  type RepairIteration,
  type RepairStartedPayload,
  type RunMode,
  type ToolVersions,
  type VCDWaveform,
  type VerifyResponse,
} from './api/client';
import { RepairTab } from './components/RepairTab';
import { SynthesisRtlTab, type ScalingRow } from './components/SynthesisRtlTab';
import { WaveformTab } from './components/WaveformTab';

type TabId = 'repair' | 'waveform' | 'synthesis';
type ThemePref = 'system' | 'light' | 'dark';

function resolveIsDark(pref: ThemePref): boolean {
  if (pref === 'dark') return true;
  if (pref === 'light') return false;
  return window.matchMedia('(prefers-color-scheme: dark)').matches;
}

export function App() {
  const [activeTab, setActiveTab] = useState<TabId>('repair');
  const [themePref, setThemePref] = useState<ThemePref>(() => {
    try {
      const saved = localStorage.getItem('color-scheme');
      if (saved === 'light' || saved === 'dark') return saved;
    } catch {
      // ignore storage errors
    }
    return 'system';
  });
  const [isDark, setIsDark] = useState<boolean>(() => resolveIsDark(themePref));

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [toolchain, setToolchain] = useState<ToolVersions | null>(null);
  const [backendErr, setBackendErr] = useState<string | null>(null);

  // Repair / Verify state
  const [selectedMode, setSelectedMode] = useState<RunMode>('acc_truncation');
  const [isRunning, setIsRunning] = useState(false);
  const [statusText, setStatusText] = useState('');
  const [repairError, setRepairError] = useState<string | null>(null);
  const [started, setStarted] = useState<RepairStartedPayload | null>(null);
  const [iterations, setIterations] = useState<RepairIteration[]>([]);
  const [finalRepair, setFinalRepair] = useState<RepairFinalPayload | null>(null);
  const [cleanVerify, setCleanVerify] = useState<VerifyResponse | null>(null);

  // Shared VCD / RTL / Yosys state
  const [latestWaveform, setLatestWaveform] = useState<VCDWaveform | null>(null);
  const [waveformSource, setWaveformSource] = useState('');
  const [waveformLoading, setWaveformLoading] = useState(false);
  const [waveformError, setWaveformError] = useState<string | null>(null);

  const [latestRtl, setLatestRtl] = useState('');
  const [latestInitialRtl, setLatestInitialRtl] = useState<string | null>(null);
  const [rtlLabel, setRtlLabel] = useState('');

  const [scalingRows, setScalingRows] = useState<ScalingRow[]>([]);
  const [isScaling, setIsScaling] = useState(false);
  const [scalingError, setScalingError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  // Sync theme override with <meta name="color-scheme">
  useEffect(() => {
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) {
      meta.setAttribute('content', themePref === 'system' ? 'light dark' : themePref);
    }
    try {
      if (themePref === 'system') localStorage.removeItem('color-scheme');
      else localStorage.setItem('color-scheme', themePref);
    } catch {
      // ignore storage errors
    }
    setIsDark(resolveIsDark(themePref));
  }, [themePref]);

  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => {
      if (themePref === 'system') setIsDark(mq.matches);
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === 'color-scheme') {
        setThemePref(e.newValue === 'light' || e.newValue === 'dark' ? e.newValue : 'system');
      }
    };
    mq.addEventListener('change', onChange);
    window.addEventListener('storage', onStorage);
    return () => {
      mq.removeEventListener('change', onChange);
      window.removeEventListener('storage', onStorage);
    };
  }, [themePref]);

  // Load backend health & real tool versions on mount
  useEffect(() => {
    let alive = true;
    void Promise.all([fetchHealth(), fetchToolchain()])
      .then(([h, t]) => {
        if (!alive) return;
        setHealth(h);
        setToolchain(t);
        setBackendErr(null);
      })
      .catch((err: unknown) => {
        if (!alive) return;
        setBackendErr(err instanceof Error ? err.message : 'Backend bağlantısı kurulamadı');
      });
    return () => {
      alive = false;
    };
  }, []);

  const executeMode = useCallback(async (mode: RunMode) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setSelectedMode(mode);
    setRepairError(null);
    setStarted(null);
    setIterations([]);
    setFinalRepair(null);
    setCleanVerify(null);
    setIsRunning(true);

    if (mode === 'clean') {
      setStatusText('Temiz 16-bit 8-tap FIR doğrulanıyor (iverilog/vvp + Verilator -Wall)…');
      try {
        const res = await runVerify(DEFAULT_FIR_SPEC, true, 260_000);
        setCleanVerify(res);
        setLatestRtl(res.rtl);
        setLatestInitialRtl(null);
        setRtlLabel('POST /verify — 16-bit 8-tap Clean FIR');
        if (res.waveform) {
          setLatestWaveform(res.waveform);
          setWaveformSource('POST /verify (Clean FIR)');
        }
        setStatusText(
          `Tamamlandı: ${res.verification.matched_vectors}/${res.verification.total_vectors} (%${res.verification.match_pct.toFixed(2)}), ${res.verification.lint_report?.warning_count ?? 0} Verilator uyarı.`
        );
      } catch (err: unknown) {
        setRepairError(err instanceof Error ? err.message : String(err));
        setStatusText('');
      } finally {
        setIsRunning(false);
      }
      return;
    }

    setStatusText(`SSE akışı başlatılıyor: ${mode} hatası enjekte edilip teşhis edilecek…`);
    try {
      await streamRepair(
        mode,
        DEFAULT_FIR_SPEC,
        {
          onStarted: (payload) => {
            setStarted(payload);
            setStatusText(
              `Enjekte edildi: ${payload.bug_type_resolved} — gerçek iverilog/vvp + Verilator simülasyonu çalışıyor…`
            );
          },
          onIteration: (it) => {
            setIterations((prev) => [...prev, it]);
            setStatusText(
              `İterasyon ${it.iteration}: ${it.matched_vectors}/${it.total_vectors} (%${it.match_pct.toFixed(2)}), ${it.lint_warnings} lint uyarı — ${it.diagnostic_class}`
            );
          },
          onCompleted: (payload) => {
            setFinalRepair(payload);
            setLatestRtl(payload.report.repaired_rtl);
            setLatestInitialRtl(payload.report.initial_rtl);
            setRtlLabel(
              `POST /repair (${payload.bug_type_resolved}) — ${payload.report.iterations_taken} iterasyonda onarıldı`
            );
            if (payload.waveform) {
              setLatestWaveform(payload.waveform);
              setWaveformSource(`POST /repair (${payload.bug_type_resolved} — onarılmış RTL)`);
            }
            setStatusText(
              `Tamamlandı: ${payload.report.initial_matched}/${payload.report.total_vectors} (${payload.report.initial_lint_warnings} uyarı) → ${payload.report.final_matched}/${payload.report.total_vectors} (${payload.report.final_lint_warnings} uyarı)`
            );
          },
          onError: (msg) => {
            setRepairError(msg);
            setStatusText('');
          },
        },
        controller.signal
      );
    } catch (err: unknown) {
      if (err instanceof DOMException && err.name === 'AbortError') return;
      setRepairError(err instanceof Error ? err.message : String(err));
      setStatusText('');
    } finally {
      setIsRunning(false);
    }
  }, []);

  const handleSimulateDefaultWaveform = useCallback(async () => {
    setWaveformLoading(true);
    setWaveformError(null);
    try {
      const res = await runVerify(DEFAULT_FIR_SPEC, true, 260_000);
      if (res.waveform) {
        setLatestWaveform(res.waveform);
        setWaveformSource('POST /verify (16-bit 8-tap FIR)');
      }
      if (!latestRtl) {
        setLatestRtl(res.rtl);
        setRtlLabel('POST /verify — 16-bit 8-tap Clean FIR');
      }
    } catch (err: unknown) {
      setWaveformError(err instanceof Error ? err.message : String(err));
    } finally {
      setWaveformLoading(false);
    }
  }, [latestRtl]);

  const handleRunYosysScaling = useCallback(async () => {
    setIsScaling(true);
    setScalingError(null);
    const collected: ScalingRow[] = [];
    try {
      for (const preset of YOSYS_SCALING_PRESETS) {
        const res = await runSynthesize(preset.spec);
        collected.push({ label: preset.label, report: res.synthesis });
        setScalingRows([...collected]);
      }
    } catch (err: unknown) {
      setScalingError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsScaling(false);
    }
  }, []);

  const shortIverilog = toolchain?.iverilog.replace(/^Icarus Verilog version\s+/i, '').split('(')[0].trim();
  const shortVerilator = toolchain?.verilator.replace(/^Verilator\s+/i, '').split('rev')[0].trim();
  const shortYosys = toolchain?.yosys.replace(/^Yosys\s+/i, '').split('(')[0].trim();

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand-group">
          <div className="brand-mark" aria-hidden="true">
            CA
          </div>
          <div>
            <h1 className="brand-title">ChipAgent Studio</h1>
            <p className="brand-sub">
              Otonom RTL Doğrulama, Kapalı Döngü Hata Onarımı &amp; Yosys Sentez Arayüzü
            </p>
          </div>
        </div>

        <div className="header-controls">
          <div className="status-pill" title={toolchain?.oss_cad_root ?? ''}>
            <span className={`status-dot ${backendErr ? 'err' : health ? 'ok' : ''}`} />
            {backendErr
              ? 'Backend Çevrimdışı'
              : health
                ? `Deterministik • ${health.gemini_enabled ? 'Gemini Açık' : 'API Anahtarsız'}`
                : 'Bağlanıyor…'}
          </div>
          {toolchain && (
            <div className="status-pill mono">
              iverilog {shortIverilog} · verilator {shortVerilator} · yosys {shortYosys}
            </div>
          )}
          <label className="theme-select">
            <span>Tema</span>
            <select
              value={themePref}
              onChange={(e) => setThemePref(e.target.value as ThemePref)}
              aria-label="Renk teması"
            >
              <option value="system">Sistem</option>
              <option value="light">Açık</option>
              <option value="dark">Koyu</option>
            </select>
          </label>
        </div>
      </header>

      <div className="tablist" role="tablist" aria-label="ChipAgent çalışma sekmeleri">
        <button
          type="button"
          role="tab"
          id="tab-repair"
          className="tab-btn"
          aria-selected={activeTab === 'repair'}
          onClick={() => setActiveTab('repair')}
        >
          Verify &amp; Auto-Repair
        </button>
        <button
          type="button"
          role="tab"
          id="tab-waveform"
          className="tab-btn"
          aria-selected={activeTab === 'waveform'}
          onClick={() => setActiveTab('waveform')}
        >
          Waveform Viewer
        </button>
        <button
          type="button"
          role="tab"
          id="tab-synthesis"
          className="tab-btn"
          aria-selected={activeTab === 'synthesis'}
          onClick={() => setActiveTab('synthesis')}
        >
          RTL &amp; Yosys Synthesis
        </button>
      </div>

      <main>
        <div
          role="tabpanel"
          aria-labelledby="tab-repair"
          hidden={activeTab !== 'repair'}
          tabIndex={activeTab === 'repair' ? 0 : undefined}
        >
          <RepairTab
            isDark={isDark}
            selectedMode={selectedMode}
            onSelectMode={setSelectedMode}
            isRunning={isRunning}
            statusText={statusText}
            errorText={repairError}
            started={started}
            iterations={iterations}
            finalRepair={finalRepair}
            cleanVerify={cleanVerify}
            onRunSelected={() => void executeMode(selectedMode)}
            onRunHighlight={() => void executeMode('acc_truncation')}
            onJumpToTab={(t) => setActiveTab(t)}
          />
        </div>

        <div
          role="tabpanel"
          aria-labelledby="tab-waveform"
          hidden={activeTab !== 'waveform'}
          tabIndex={activeTab === 'waveform' ? 0 : undefined}
        >
          <WaveformTab
            isDark={isDark}
            waveform={latestWaveform}
            sourceLabel={waveformSource}
            isLoading={waveformLoading}
            errorText={waveformError}
            onSimulateDefault={() => void handleSimulateDefaultWaveform()}
          />
        </div>

        <div
          role="tabpanel"
          aria-labelledby="tab-synthesis"
          hidden={activeTab !== 'synthesis'}
          tabIndex={activeTab === 'synthesis' ? 0 : undefined}
        >
          <SynthesisRtlTab
            isDark={isDark}
            repairedRtl={latestRtl}
            initialRtl={latestInitialRtl}
            rtlLabel={rtlLabel}
            singleSynthesis={finalRepair?.synthesis ?? null}
            scalingRows={scalingRows}
            isScaling={isScaling}
            scalingError={scalingError}
            onRunScaling={() => void handleRunYosysScaling()}
          />
        </div>
      </main>
    </div>
  );
}
