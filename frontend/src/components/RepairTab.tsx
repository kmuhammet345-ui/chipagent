import { useMemo } from 'react';
import {
  DEFAULT_FIR_SPEC,
  type BugType,
  type FIRSpec,
  type RepairFinalPayload,
  type RepairIteration,
  type RepairStartedPayload,
  type RunMode,
  type VerifyResponse,
} from '../api/client';
import { PlotlyChart } from './PlotlyChart';

interface RepairTabProps {
  isDark: boolean;
  selectedMode: RunMode;
  onSelectMode: (mode: RunMode) => void;
  isRunning: boolean;
  statusText: string;
  errorText: string | null;
  started: RepairStartedPayload | null;
  iterations: RepairIteration[];
  finalRepair: RepairFinalPayload | null;
  cleanVerify: VerifyResponse | null;
  onRunSelected: () => void;
  onRunHighlight: () => void;
  onJumpToTab: (tab: 'waveform' | 'synthesis') => void;
}

const MODE_OPTIONS: Array<{ id: RunMode; label: string; hint: string }> = [
  { id: 'acc_truncation', label: 'acc_truncation', hint: 'Sessiz taşma (206/256 → 256/256)' },
  { id: 'missing_signed', label: 'missing_signed', hint: 'Eksik signed çarpım' },
  { id: 'out_valid_latency', label: 'out_valid_latency', hint: '1 çevrim gecikme hatası' },
  { id: 'clean', label: 'Clean (Hatasız)', hint: 'Doğrudan /verify doğrulaması' },
];

export function RepairTab({
  isDark,
  selectedMode,
  onSelectMode,
  isRunning,
  statusText,
  errorText,
  started,
  iterations,
  finalRepair,
  cleanVerify,
  onRunSelected,
  onRunHighlight,
  onJumpToTab,
}: RepairTabProps) {
  const activeSpec: FIRSpec =
    finalRepair?.spec ?? started?.spec ?? cleanVerify?.spec ?? DEFAULT_FIR_SPEC;

  const isCleanResult = cleanVerify !== null && iterations.length === 0 && !isRunning;

  const chartData = useMemo<Array<Record<string, unknown>>>(() => {
    if (iterations.length === 0) return [];
    const labels = iterations.map((it) => `İter ${it.iteration}`);
    const matched = iterations.map((it) => it.matched_vectors);
    const warnings = iterations.map((it) => it.lint_warnings);
    const barColors = iterations.map((it) =>
      it.matched_vectors === it.total_vectors
        ? isDark
          ? '#34d399'
          : '#059669'
        : isDark
          ? '#f87171'
          : '#dc2626'
    );

    return [
      {
        type: 'bar',
        name: 'Eşleşen Vektör (/256)',
        x: labels,
        y: matched,
        marker: { color: barColors, opacity: 0.9 },
        text: iterations.map((it) => `${it.matched_vectors}/${it.total_vectors}`),
        textposition: 'outside',
        yaxis: 'y',
        hovertemplate: '%{x}: %{y} vektör<extra></extra>',
      },
      {
        type: 'scatter',
        mode: 'lines+markers',
        name: 'Verilator Uyarıları',
        x: labels,
        y: warnings,
        line: { color: isDark ? '#fbbf24' : '#d97706', width: 3 },
        marker: { size: 9, symbol: 'diamond' },
        yaxis: 'y2',
        hovertemplate: '%{x}: %{y} uyarı<extra></extra>',
      },
    ];
  }, [iterations, isDark]);

  const chartLayout = useMemo<Record<string, unknown>>(
    () => ({
      title: {
        text: 'Canlı SSE Kapalı Döngü Yakınsama (Eşleşme & Lint)',
        font: { size: 13 },
      },
      yaxis: {
        title: { text: 'Eşleşen Vektör' },
        range: [0, 305],
      },
      yaxis2: {
        title: { text: 'Verilator Uyarı' },
        overlaying: 'y',
        side: 'right',
        range: [0, Math.max(10, ...iterations.map((i) => i.lint_warnings + 2))],
        showgrid: false,
      },
      margin: { t: 42, r: 58, b: 72, l: 58 },
      legend: { orientation: 'h', y: -0.22, x: 0.5, xanchor: 'center' },
    }),
    [iterations]
  );

  const initialIt = iterations[0] ?? null;
  const lastIt = iterations.length > 0 ? iterations[iterations.length - 1] : null;
  const repairBugLabel: BugType | null = finalRepair?.bug_type_resolved ?? started?.bug_type_resolved ?? null;

  return (
    <div className="panel-wrap">
      {/* Flagship acc_truncation Hero Highlight Card */}
      <section className="hero-card" aria-label="Öne çıkan sessiz taşma onarım demosu">
        <div className="hero-copy">
          <div className="hero-badge">Öne Çıkan Bulgu • Sessiz Donanım Hatası</div>
          <h2 className="hero-headline">
            Akümülatör Bit Kırpması (<code>acc_truncation</code>): %80.47 Sessiz Geçişten %100.0 Bit-Exact Onarıma
          </h2>
          <p className="hero-desc">
            Küçük girişlerde kusursuz çalışan bir FIR filtre, akümülatör genişliği kırpıldığında büyük sinyallerde
            sessizce taşar. ChipAgent gerçek <code>iverilog/vvp</code> ve <code>Verilator -Wall</code> çıktısını
            okuyarak kök nedeni teşhis eder, RTL’i yamalayıp 256/256 tam eşleşmeye döndürür.
          </p>
          <div className="hero-flow" aria-label="Onarım akışı">
            <span className="flow-chip bad">206/256 (%80.47) • 8 Uyarı</span>
            <span aria-hidden="true">→</span>
            <span className="flow-chip diag">ACC_WIDTH_TRUNCATION</span>
            <span aria-hidden="true">→</span>
            <span className="flow-chip">Hedefli RTL Yaması</span>
            <span aria-hidden="true">→</span>
            <span className="flow-chip good">256/256 (%100.0) • 0 Uyarı</span>
          </div>
        </div>
        <button
          type="button"
          className="btn btn-hero"
          onClick={onRunHighlight}
          disabled={isRunning}
        >
          {isRunning && selectedMode === 'acc_truncation'
            ? 'Onarım Çalışıyor…'
            : '⚡ acc_truncation Demosunu Çalıştır'}
        </button>
      </section>

      {/* Controls Card */}
      <section className="card" aria-label="Doğrulama ve hata enjeksiyonu kontrolleri">
        <div className="control-bar">
          <div>
            <div className="card-title" style={{ marginBottom: 6 }}>
              Senaryo Seçimi (<code>POST /repair</code> SSE veya <code>POST /verify</code>)
            </div>
            <div className="mode-pills" role="group" aria-label="Simülasyon modu">
              {MODE_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  className="mode-pill"
                  aria-pressed={selectedMode === opt.id}
                  title={opt.hint}
                  onClick={() => onSelectMode(opt.id)}
                  disabled={isRunning}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="control-group">
            <button
              type="button"
              className="btn btn-primary"
              onClick={onRunSelected}
              disabled={isRunning}
            >
              {isRunning ? 'Çalışıyor…' : 'Çalıştır'}
            </button>
          </div>
        </div>

        <div className="spec-row" style={{ marginTop: 10 }}>
          <span>Aktif FIR Spesifikasyonu:</span>
          <span className="spec-tag mono">{activeSpec.data_w}-bit signed</span>
          <span className="spec-tag mono">{activeSpec.coeffs.length}-tap</span>
          <span className="spec-tag mono">coeffs: [{activeSpec.coeffs.join(', ')}]</span>
          <span className="spec-tag mono">out_shift: {activeSpec.out_shift}</span>
          <span className="spec-tag mono">vektör: {activeSpec.num_vectors}</span>
        </div>
      </section>

      {/* Live Status / Error Banner */}
      {(statusText || errorText) && (
        <div
          className={`banner ${
            errorText
              ? 'error'
              : finalRepair?.report.converged || cleanVerify?.verification.passed
                ? 'ok'
                : 'info'
          }`}
          role="status"
          aria-live="polite"
        >
          <span>{errorText ?? statusText}</span>
          {(finalRepair || cleanVerify) && !isRunning && (
            <div className="quick-actions">
              <button type="button" className="btn btn-sm" onClick={() => onJumpToTab('waveform')}>
                Dalga Formunu Gör
              </button>
              <button type="button" className="btn btn-sm" onClick={() => onJumpToTab('synthesis')}>
                RTL &amp; Yosys’e Git
              </button>
            </div>
          )}
        </div>
      )}

      {/* KPI Strip */}
      {(initialIt || cleanVerify) && (
        <section className="kpi-grid" aria-label="Doğrulama metrikleri">
          <div className="kpi-card">
            <div className="kpi-label">Başlangıç Eşleşme</div>
            <div
              className={`kpi-value ${
                (isCleanResult
                  ? cleanVerify.verification.passed
                  : initialIt && initialIt.matched_vectors === initialIt.total_vectors)
                  ? 'ok'
                  : 'bad'
              }`}
            >
              {isCleanResult
                ? `${cleanVerify.verification.matched_vectors}/${cleanVerify.verification.total_vectors}`
                : initialIt
                  ? `${initialIt.matched_vectors}/${initialIt.total_vectors}`
                  : '—'}
            </div>
            <div className="kpi-note">
              {isCleanResult
                ? `%${cleanVerify.verification.match_pct.toFixed(2)} (Clean)`
                : initialIt
                  ? `%${initialIt.match_pct.toFixed(2)} (${repairBugLabel ?? ''})`
                  : ''}
            </div>
          </div>

          <div className="kpi-card">
            <div className="kpi-label">Final Eşleşme</div>
            <div
              className={`kpi-value ${
                (isCleanResult
                  ? cleanVerify.verification.passed
                  : lastIt && lastIt.matched_vectors === lastIt.total_vectors)
                  ? 'ok'
                  : 'warn'
              }`}
            >
              {isCleanResult
                ? `${cleanVerify.verification.matched_vectors}/${cleanVerify.verification.total_vectors}`
                : lastIt
                  ? `${lastIt.matched_vectors}/${lastIt.total_vectors}`
                  : '—'}
            </div>
            <div className="kpi-note">
              {isCleanResult
                ? 'Bit-exact doğrulandı'
                : lastIt
                  ? `%${lastIt.match_pct.toFixed(2)} (${finalRepair?.report.converged ? 'Yakınsadı' : 'İşleniyor'})`
                  : ''}
            </div>
          </div>

          <div className="kpi-card">
            <div className="kpi-label">Verilator -Wall Uyarı</div>
            <div
              className={`kpi-value ${
                (isCleanResult
                  ? (cleanVerify.verification.lint_report?.warning_count ?? 0) === 0
                  : (lastIt?.lint_warnings ?? 0) === 0)
                  ? 'ok'
                  : 'warn'
              }`}
            >
              {isCleanResult
                ? `${cleanVerify.verification.lint_report?.warning_count ?? 0}`
                : initialIt && lastIt
                  ? `${initialIt.lint_warnings} → ${lastIt.lint_warnings}`
                  : '—'}
            </div>
            <div className="kpi-note">Statik lint kontrolü</div>
          </div>

          <div className="kpi-card">
            <div className="kpi-label">İterasyon / Mod</div>
            <div className="kpi-value">
              {isCleanResult
                ? '1'
                : finalRepair
                  ? `${finalRepair.report.iterations_taken}`
                  : `${iterations.length}`}
            </div>
            <div className="kpi-note">
              {finalRepair
                ? `Parser: ${finalRepair.parser_mode}`
                : started
                  ? `Parser: ${started.parser_mode}`
                  : 'Deterministik'}
            </div>
          </div>

          {finalRepair?.synthesis && (
            <div className="kpi-card">
              <div className="kpi-label">Yosys Gate / FF</div>
              <div className="kpi-value">
                {finalRepair.synthesis.total_gate_cells} / {finalRepair.synthesis.flip_flop_count}
              </div>
              <div className="kpi-note">
                {finalRepair.synthesis.num_wire_bits} wire bit ({finalRepair.synthesis.elapsed_s.toFixed(2)} s)
              </div>
            </div>
          )}
        </section>
      )}

      {/* Results Split View */}
      {iterations.length > 0 ? (
        <div className="split-grid">
          <section className="card" aria-label="Adım adım onarım zaman çizelgesi">
            <h3 className="card-title">Adım Adım Kapalı Döngü Onarım Günlüğü (SSE)</h3>
            <p className="card-sub" style={{ marginBottom: 10 }}>
              Her iterasyon gerçek <code>iverilog/vvp</code> simülasyonu, <code>Verilator</code> lint ve altın model
              karşılaştırması çalıştırır.
            </p>
            <div className="timeline">
              {iterations.map((it) => {
                const ok = it.matched_vectors === it.total_vectors && it.lint_warnings === 0;
                return (
                  <article key={it.iteration} className={`step-item ${ok ? 'good' : 'bad'}`}>
                    <div className="step-header">
                      <span className="step-title">
                        İterasyon {it.iteration}: <code className="mono">{it.diagnostic_class}</code>
                      </span>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                        <span className={`badge ${ok ? 'good' : 'bad'}`}>
                          {it.matched_vectors}/{it.total_vectors} (%{it.match_pct.toFixed(2)})
                        </span>
                        <span className={`badge ${it.lint_warnings === 0 ? 'good' : 'warn'}`}>
                          {it.lint_warnings} lint uyarı
                        </span>
                      </div>
                    </div>
                    <p className="step-body">{it.diagnosis_summary}</p>
                    <div className="step-patch mono">
                      <strong>Yama:</strong> {it.patch_applied}
                    </div>
                  </article>
                );
              })}
            </div>

            {finalRepair && (
              <div className="table-wrap" style={{ marginTop: 12 }}>
                <table>
                  <thead>
                    <tr>
                      <th>Metrik</th>
                      <th className="num">Başlangıç (Bozuk)</th>
                      <th className="num">Final (Onarıldı)</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>
                        <code>matched_vectors</code>
                      </td>
                      <td className="num">
                        {finalRepair.report.initial_matched}/{finalRepair.report.total_vectors}
                      </td>
                      <td className="num">
                        <strong>
                          {finalRepair.report.final_matched}/{finalRepair.report.total_vectors}
                        </strong>
                      </td>
                    </tr>
                    <tr>
                      <td>
                        <code>verilator_warnings</code>
                      </td>
                      <td className="num">{finalRepair.report.initial_lint_warnings}</td>
                      <td className="num">
                        <strong>{finalRepair.report.final_lint_warnings}</strong>
                      </td>
                    </tr>
                    <tr>
                      <td>
                        <code>acc_width</code>
                      </td>
                      <td className="num">
                        {finalRepair.bug_type_resolved === 'acc_truncation' ? 'Kırpılmış (hatalı)' : `${finalRepair.report.final_verification.acc_width} bit`}
                      </td>
                      <td className="num">
                        <strong>{finalRepair.report.final_verification.acc_width} bit</strong>
                      </td>
                    </tr>
                    <tr>
                      <td>
                        <code>rtl_sha256</code>
                      </td>
                      <td className="num mono">
                        {iterations[0]?.rtl_sha256.slice(0, 12) ?? '—'}
                      </td>
                      <td className="num mono">
                        {finalRepair.report.final_verification.provenance.rtl_sha256.slice(0, 12)}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card" aria-label="Eşleşme ve uyarı yakınsama grafiği">
            <PlotlyChart data={chartData} layout={chartLayout} isDark={isDark} height={310} />
            {finalRepair?.ai_commentary && (
              <div className="banner info" style={{ marginTop: 10 }}>
                <span>
                  <strong>Gemini Yorumu:</strong> {finalRepair.ai_commentary}
                </span>
              </div>
            )}
            {finalRepair && !finalRepair.ai_commentary && (
              <p className="card-sub" style={{ marginTop: 8 }}>
                Deterministik mod aktif (<code>GEMINI_API_KEY</code> ayarlı değil): tüm teşhis ve yamalar saf kural +
                gerçek EDA çıktısı ile üretildi.
              </p>
            )}
          </section>
        </div>
      ) : cleanVerify ? (
        <section className="card" aria-label="Temiz FIR doğrulama özeti">
          <h3 className="card-title">Temiz Doğrulama Sonucu (<code>POST /verify</code>)</h3>
          <p className="card-sub mono" style={{ marginBottom: 10 }}>
            {cleanVerify.verification.self_check_banner}
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Alan</th>
                  <th>Değer</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Simülatör</td>
                  <td className="mono">{cleanVerify.verification.provenance.version}</td>
                </tr>
                <tr>
                  <td>
                    <code>acc_width</code>
                  </td>
                  <td className="mono">{cleanVerify.verification.acc_width} bit (taşmasız)</td>
                </tr>
                <tr>
                  <td>
                    <code>rtl_sha256</code>
                  </td>
                  <td className="mono">{cleanVerify.verification.provenance.rtl_sha256}</td>
                </tr>
                <tr>
                  <td>Teşhis</td>
                  <td>{cleanVerify.verification.diagnostic_hint}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      ) : (
        <div className="empty-state">
          <p>
            Yukarıdaki <strong>acc_truncation Demosunu Çalıştır</strong> butonuna tıklayarak canlı SSE kapalı döngü RTL
            onarımını başlatın.
          </p>
          <p className="card-sub">
            Gerçek <code>iverilog/vvp</code>, <code>Verilator 5.055 -Wall</code> ve <code>Yosys 0.72+</code> çıktıları
            burada anlık akacaktır.
          </p>
        </div>
      )}
    </div>
  );
}
