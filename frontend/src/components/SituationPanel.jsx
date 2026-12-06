import React, { useEffect, useMemo, useState } from 'react';

function Trend({ pct }) {
  if (!pct) {
    return <span className="trend-pill flat">• stabil</span>;
  }
  const up = pct > 0;
  return (
    <span className={`trend-pill ${up ? 'up' : 'down'}`}>
      {up ? '▲' : '▼'} {Math.abs(pct).toFixed(1)}%
    </span>
  );
}

function StanceBar({ pro, kontra }) {
  const proPct = Math.max(0, Math.min(100, pro * 100));
  const kontraPct = Math.max(0, Math.min(100 - proPct, kontra * 100));
  const netralPct = Math.max(0, 100 - proPct - kontraPct);
  return (
    <div
      className="stance-bar"
      title={`Pro ${Math.round(proPct)}% · Netral ${Math.round(netralPct)}% · Kontra ${Math.round(kontraPct)}%`}
    >
      {proPct > 0 && <div className="stance-pro" style={{ width: `${proPct}%` }} />}
      {netralPct > 0 && <div className="stance-netral" style={{ width: `${netralPct}%` }} />}
      {kontraPct > 0 && <div className="stance-kontra" style={{ width: `${kontraPct}%` }} />}
    </div>
  );
}

export default function SituationPanel({
  situation, dataSource, hours = 24, onHoursChange, trends = [], onTopicAdded, onOpenIssue, onOpenIssueProfile, canConfigure,
}) {
  const [query, setQuery] = useState('');
  const [sortBy, setSortBy] = useState('volume'); // volume | trend | neg
  const [promoting, setPromoting] = useState(null);
  const [syncingTrends, setSyncingTrends] = useState(false);
  const [trendMsg, setTrendMsg] = useState(null);
  const [detectedIssues, setDetectedIssues] = useState([]);

  useEffect(() => {
    if (dataSource !== 'live') return;
    const controller = new AbortController();
    function loadDetected() {
      fetch('/api/topics', { signal: controller.signal })
        .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
        .then(({ topics }) => setDetectedIssues(topics.filter((topic) =>
          topic.active && topic.reference?.kind === 'trending').sort((a, b) =>
          new Date(b.reference.published_at || 0) - new Date(a.reference.published_at || 0))))
        .catch(() => {});
    }
    loadDetected();
    const timer = window.setInterval(loadDetected, 60000);
    return () => { window.clearInterval(timer); controller.abort(); };
  }, [dataSource, trendMsg]);

  async function syncAutoTrends() {
    if (dataSource !== 'live') {
      setTrendMsg({ ok: true, msg: 'Sinkronisasi tren otomatis berjalan pada mode Live API.' });
      return;
    }
    setSyncingTrends(true);
    setTrendMsg(null);
    try {
      const r = await fetch('/api/trends/sync', { method: 'POST' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      const addedNames = (d.added || []).map((a) => a.name).join(', ');
      const msg = addedNames
        ? `Sinkronisasi tren selesai: ditambahkan ${d.added.length} topik (${addedNames}). Collector akan menarik datanya di siklus berikutnya.`
        : `Sinkronisasi tren selesai (${d.active_auto_topics ?? 0} topik [Tren] aktif, ${d.retired?.length ?? 0} topik lama dinonaktifkan).`;
      setTrendMsg({ ok: true, msg });
      if (onTopicAdded) onTopicAdded();
    } catch (e) {
      setTrendMsg({ ok: false, msg: `Gagal sinkronisasi tren: ${e.message || e}` });
    } finally {
      setSyncingTrends(false);
    }
  }

  async function promoteTrend(tr) {
    if (dataSource !== 'live') {
      setTrendMsg({ ok: true, msg: `Di mode Live API, "${tr.term}" akan otomatis ditambahkan ke Topik Pantauan collector.` });
      return;
    }
    setPromoting(tr.term);
    setTrendMsg(null);
    try {
      const cleanName = tr.term.replace(/^#/, '');
      const title = cleanName.charAt(0).toUpperCase() + cleanName.slice(1);
      const r = await fetch('/api/topics', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: `Tren: ${title}`,
          query: tr.suggested_query || `"${tr.term}"`,
          stance_target: 'Pemerintah',
          active: true,
        }),
      });
      if (!r.ok) {
        const t = await r.text();
        let detail = `HTTP ${r.status}`;
        try { detail = JSON.parse(t).detail || detail; } catch { /* ignore */ }
        throw new Error(detail);
      }
      setTrendMsg({ ok: true, msg: `Topik "Tren: ${title}" ditambahkan — collector akan mulai memantau siklus berikutnya.` });
      if (onTopicAdded) onTopicAdded();
    } catch (e) {
      setTrendMsg({ ok: false, msg: `Gagal menambahkan topik: ${e.message || e}` });
    } finally {
      setPromoting(null);
    }
  }

  const { allIssue, regularIssues, stats } = useMemo(() => {
    const all = situation.issues.find((i) => i.id === '__all__') || null;
    const regular = situation.issues.filter((i) => i.id !== '__all__');
    const totalPosts = situation.total_posts_24h || regular.reduce((s, i) => s + (i.posts_24h || 0), 0);
    const avgNeg =
      regular.length > 0
        ? regular.reduce((s, i) => s + (i.sentiment_neg || 0), 0) / regular.length
        : 0;
    const topIssue = [...regular].sort((a, b) => (b.posts_24h || 0) - (a.posts_24h || 0))[0] || null;
    const surgingCount = regular.filter((i) => (i.trend_pct || 0) >= 10).length;
    return {
      allIssue: all,
      regularIssues: regular,
      stats: { totalPosts, count: regular.length, avgNeg, topIssue, surgingCount },
    };
  }, [situation]);

  const filteredIssues = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = regularIssues.filter((iss) => {
      if (!q) return true;
      const inTitle = (iss.title || '').toLowerCase().includes(q);
      const inAmp = (iss.top_amplifiers || []).some((a) => a.toLowerCase().includes(q));
      return inTitle || inAmp;
    });
    return [...list].sort((a, b) => {
      if (sortBy === 'trend') return (b.trend_pct || 0) - (a.trend_pct || 0);
      if (sortBy === 'neg') return (b.sentiment_neg || 0) - (a.sentiment_neg || 0);
      return (b.posts_24h || 0) - (a.posts_24h || 0);
    });
  }, [regularIssues, query, sortBy]);

  return (
    <div className="page-scroll">
      <div className="page-inner">
        <div className="page-head">
          <div>
            <h1>
              Ringkasan Situasi — {hours >= 168 ? '7 Hari Terakhir (Minggu Ini)' : `${situation.hours} Jam Terakhir`}
            </h1>
            <p>
              Pantauan percakapan ruang siber lintas isu. Pilih periode harian atau mingguan, atau tambahkan
              tema yang sedang trending langsung menjadi topik pantauan otomatis.
            </p>
          </div>
          {onHoursChange && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              {canConfigure && <button
                className="chip sm"
                disabled={syncingTrends}
                onClick={syncAutoTrends}
                title="Tarik otomatis tema yang sedang trending di Indonesia hari ini ke daftar pantauan collector"
              >
                {syncingTrends ? 'Menyinkronkan…' : '⚡ Sinkron Tren Otomatis'}
              </button>}
              <div className="source-segmented" role="group" aria-label="Rentang waktu tren">
                <button
                  className={`seg-btn ${hours === 24 ? 'active' : ''}`}
                  onClick={() => onHoursChange(24)}
                >
                  Hari Ini (24j)
                </button>
                <button
                  className={`seg-btn ${hours === 168 ? 'active' : ''}`}
                  onClick={() => onHoursChange(168)}
                >
                  Minggu Ini (7h)
                </button>
              </div>
            </div>
          )}
        </div>

        {dataSource === 'live' && ['failed', 'partial'].includes(situation.collector?.status) && (
          <div className="camp-status err" role="status">
            {situation.collector.status === 'partial' ? 'Pengumpulan terbaru hanya berhasil sebagian.' : 'Pengumpulan terbaru gagal.'}
            {' '}{situation.last_successful_cycle
              ? `Siklus berhasil terakhir: ${new Date(situation.last_successful_cycle).toLocaleString('id-ID', { timeZone: 'Asia/Jakarta' })} WIB.`
              : 'Belum ada siklus berhasil sejak layanan dimulai.'}
          </div>
        )}

        {/* ---------- KPI Summary Strip ---------- */}
        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-top">
              <span className="kpi-label">Total Post ({situation.hours}j)</span>
              <span className="kpi-ico">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                </svg>
              </span>
            </div>
            <div className="kpi-val">{stats.totalPosts.toLocaleString('id-ID')}</div>
            <div className="kpi-sub">Terdeteksi lintas kanal aktif</div>
          </div>

          <div className="kpi-card">
            <div className="kpi-top">
              <span className="kpi-label">Isu Terpantau</span>
              <span className="kpi-ico pro">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="12" cy="12" r="9" />
                  <path d="M12 8v4l3 3" />
                </svg>
              </span>
            </div>
            <div className="kpi-val">{stats.count}</div>
            <div className="kpi-sub">
              {stats.surgingCount > 0 ? `${stats.surgingCount} isu melonjak ≥10%` : 'Semua isu aktif dipantau'}
            </div>
          </div>

          <div className="kpi-card">
            <div className="kpi-top">
              <span className="kpi-label">Sentimen Negatif</span>
              <span className="kpi-ico kontra">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
                  <line x1="12" y1="9" x2="12" y2="13" />
                  <line x1="12" y1="17" x2="12.01" y2="17" />
                </svg>
              </span>
            </div>
            <div className="kpi-val">{Math.round(stats.avgNeg * 100)}%</div>
            <div className="kpi-sub">Rata-rata porsi sentimen negatif</div>
          </div>

          <div className="kpi-card">
            <div className="kpi-top">
              <span className="kpi-label">Isu Teramai</span>
              <span className="kpi-ico warn">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <polyline points="23 6 13.5 15.5 8.5 10.5 1 18" />
                  <polyline points="17 6 23 6 23 12" />
                </svg>
              </span>
            </div>
            <div className="kpi-val">
              {stats.topIssue ? stats.topIssue.posts_24h.toLocaleString('id-ID') : '—'}
            </div>
            <div className="kpi-sub" title={stats.topIssue?.title || ''}>
              {stats.topIssue ? stats.topIssue.title : 'Belum ada isu'}
            </div>
          </div>
        </div>

        {dataSource === 'live' && detectedIssues.length > 0 && (
          <section className="panel-card">
            <div className="panel-card-head">
              <h3>Isu politik dan pemerintahan terdeteksi</h3>
            </div>
            <div className="trends-strip">
              {detectedIssues.map((topic) => (
                <article key={topic.id} className="trend-chip-card">
                  <strong>{topic.name.replace(/^\[Pantauan\] /, '')}</strong>
                  <p className="muted small">{topic.reference.note}</p>
                  <div className="sort-group">
                    <button className="chip sm" onClick={() => onOpenIssueProfile(topic.name)}>
                      {topic.posts_collected ? 'Lihat akun' : 'Lihat topik'}
                    </button>
                    {topic.reference.url && <a className="chip sm" href={topic.reference.url}
                      target="_blank" rel="noopener noreferrer">Pemberitaan ↗</a>}
                    <span className="muted small">{topic.posts_collected.toLocaleString('id-ID')} post terkumpul</span>
                  </div>
                </article>
              ))}
            </div>
          </section>
        )}

        {/* ---------- Emerging Trends Strip (Hari Ini / Minggu Ini) ---------- */}
        {trends.length > 0 && (
          <section className="panel-card" style={{ marginBottom: 18 }}>
            <div className="panel-card-head" style={{ marginBottom: 10 }}>
              <h3>
                🔥 Tema & Hashtag Sedang Ramai ({hours >= 168 ? '7 Hari Terakhir' : '24 Jam Terakhir'})
              </h3>
              {canConfigure && <span className="muted small">
                Klik <b>+ Pantau</b> agar collector otomatis memantau tren ini sebagai isu baru
              </span>}
            </div>
            {trendMsg && (
              <div className={trendMsg.ok ? 'camp-status ok' : 'camp-status err'} style={{ marginBottom: 10 }}>
                {trendMsg.ok ? '✓' : '⚠'} {trendMsg.msg}
              </div>
            )}
            <div className="trends-strip">
              {trends.map((tr) => (
                <div key={tr.term} className="trend-chip-card">
                  <div className="trend-chip-top">
                    <span className="trend-term">{tr.term}</span>
                    {tr.is_new ? (
                      <span className="trend-pill up">BARU</span>
                    ) : tr.growth_pct != null && tr.growth_pct > 0 ? (
                      <span className="trend-pill up">▲ {tr.growth_pct}%</span>
                    ) : null}
                  </div>
                  <div className="trend-chip-foot">
                    <span className="muted small num">
                      {tr.posts} post · {Math.round((tr.negative_share || 0) * 100)}% neg
                    </span>
                    {tr.already_monitored ? (
                      <span className="status-pill on" style={{ padding: '2px 7px', fontSize: 10.5 }}>
                        ✓ Dipantau
                      </span>
                    ) : canConfigure ? (
                      <button
                        className="chip sm"
                        disabled={promoting === tr.term}
                        onClick={() => promoteTrend(tr)}
                      >
                        {promoting === tr.term ? '…' : '+ Pantau'}
                      </button>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* ---------- Featured Combined Graph Banner (Live Mode) ---------- */}
        {allIssue && (
          <button
            className="featured-issue-banner"
            onClick={() => onOpenIssue(allIssue.id)}
          >
            <div>
              <div className="featured-issue-title">
                Graf Gabungan Lintas Isu · {allIssue.posts_24h.toLocaleString('id-ID')} post
              </div>
              <div className="featured-issue-sub">
                Lihat jaringan amplifikasi penuh seluruh isu secara bersamaan untuk mendeteksi aktor lintas-topik.
              </div>
            </div>
            <span className="featured-issue-cta">
              Buka Peta 3D Gabungan →
            </span>
          </button>
        )}

        {/* ---------- Search & Sort Toolbar ---------- */}
        <div className="toolbar-row">
          <div className="search-box">
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <input
              type="text"
              className="search-input"
              placeholder="Cari isu atau amplifikator…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <div className="sort-group">
            <span className="muted small">Urutkan:</span>
            {[
              { id: 'volume', label: 'Volume' },
              { id: 'trend', label: 'Tren' },
              { id: 'neg', label: 'Sentimen Negatif' },
            ].map((s) => (
              <button
                key={s.id}
                className={`chip sm ${sortBy === s.id ? 'active' : ''}`}
                onClick={() => setSortBy(s.id)}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>

        {/* ---------- Issue Cards Grid ---------- */}
        {filteredIssues.length === 0 ? (
          <div className="center-msg">
            <div className="empty-card">
              <h3>Tidak ada isu cocok</h3>
              <p>Coba kata kunci pencarian lain atau reset filter.</p>
              <button className="chip primary" onClick={() => setQuery('')}>Reset pencarian</button>
            </div>
          </div>
        ) : (
          <div className="issue-grid">
            {filteredIssues.map((iss) => (
              <div key={iss.id} className="issue-card-actions">
                <button className="issue-card" onClick={() => onOpenIssue(iss.id)}>
                  <div className="issue-card-head">
                    <div className="issue-title">
                      {iss.title.startsWith('[Tren]') && (
                        <span className="status-pill on" style={{ marginRight: 6, padding: '1px 6px', fontSize: 10 }}>
                          AUTO-TREN
                        </span>
                      )}
                      {iss.title.replace(/^\[Tren\]\s*/, '')}
                    </div>
                    <span className="issue-open-hint" aria-hidden="true">→</span>
                  </div>

                  <div className="issue-stats">
                    <div>
                      <span className="volume">{iss.posts_24h.toLocaleString('id-ID')}</span>
                      <span className="volume-unit">post</span>
                    </div>
                    <Trend pct={iss.trend_pct} />
                  </div>

                  <div className="stance-wrap">
                    <StanceBar pro={iss.stance_pro} kontra={iss.stance_kontra} />
                    <div className="stance-legend">
                      <span className="stance-legend-item">
                        <i className="s-dot pro" /> Pro {Math.round(iss.stance_pro * 100)}%
                      </span>
                      <span className="stance-legend-item">
                        <i className="s-dot kontra" /> Kontra {Math.round(iss.stance_kontra * 100)}%
                      </span>
                      <span className="stance-legend-item">
                        <i className="s-dot neg" /> Negatif {Math.round(iss.sentiment_neg * 100)}%
                      </span>
                    </div>
                  </div>

                  {iss.platform_distribution && Object.keys(iss.platform_distribution).length > 0 && (
                    <div className="platform-dist">
                      {Object.entries(iss.platform_distribution)
                        .sort((a, b) => b[1] - a[1])
                        .map(([p, n]) => (
                          <span key={p} className="chip-mini">
                            {p} {n.toLocaleString('id-ID')}
                          </span>
                        ))}
                    </div>
                  )}

                  {iss.top_amplifiers && iss.top_amplifiers.length > 0 && (
                    <div className="issue-amp">
                      <span className="muted">Amplifikator:</span>
                      <span className="amp-names">
                        {iss.top_amplifiers.slice(0, 3).join(', ')}
                        {iss.top_amplifiers.length > 3 ? ` +${iss.top_amplifiers.length - 3}` : ''}
                      </span>
                    </div>
                  )}
                </button>
                <button className="chip sm" onClick={() => onOpenIssueProfile(iss.id)}>Profil keterlibatan</button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
