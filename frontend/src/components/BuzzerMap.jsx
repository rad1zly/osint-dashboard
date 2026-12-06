import React, { useEffect, useMemo, useState } from 'react';
import AccountIssueHistory from './AccountIssueHistory.jsx';
import { formatCampLabel, getCampCategory } from '../utils/campLabel.js';

const MEDIA_BASIS = {
  tier: 'Tercatat sebagai media',
  known_media: 'Organisasi media yang dikenali',
  media_camp: 'Kategori media',
  handle_pattern: 'Pola nama akun',
};

const ROLE_META = {
  originator: { label: '★ KOL / Penggagas Viral', short: 'KOL Viral' },
  creator: { label: '✎ Kreator Konten', short: 'Kreator' },
  amplifier: { label: '↻ Amplifikator RT', short: 'Amplifikator' },
};

const POLE_META = {
  oposisi: { label: 'Kritis terhadap pemerintah', cls: 'neg-pill' },
  pro_pemerintah: { label: 'Pro-Pemerintah', cls: 'on' },
  antar_faksi: { label: 'Dinamika Antar-Faksi', cls: 'off' },
  belum_terarah: { label: 'Sikap belum teridentifikasi', cls: 'off' },
};

const BASIS_LABEL = {
  manual: 'koreksi manual',
  seed: 'catatan awal lintas isu',
  known_actor: 'akun resmi/tokoh',
  content: 'sikap dari konten lintas isu',
  content_faksi: 'konten lintas isu tentang faksi politik',
  content_mixed: 'sikap campuran lintas isu',
  sentiment_consistent: 'pola konsisten',
  network_rt: 'ko-amplifikasi RT',
};

function cleanCampShort(label) {
  if (!label) return '';
  return String(label)
    .replace(/^indikasi\s+(?:pengikut|pendukung|terafiliasi\s+dengan(?:\s+partai|\s+komunitas)?|jaringan\s+(?:akademisi|media))\s+/i, '')
    .replace(/^&\s*/, 'Akademisi & ')
    .trim();
}

export default function BuzzerMap({
  dataSource, onColorMode, onOpenCombined, onSwitchToLive, onOpenIssueActor,
}) {
  const [activeTab, setActiveTab] = useState('actors'); // 'actors' | 'matrix'

  // --- State for Actor & Opposition Map (/api/actor_map) ---
  const [actorMap, setActorMap] = useState(null);
  const [amLoading, setAmLoading] = useState(false);
  const [amError, setAmError] = useState(null);
  const [roleFilter, setRoleFilter] = useState('all');
  const [poleFilter, setPoleFilter] = useState('all');
  const [campFilter, setCampFilter] = useState('all');
  const [relFilter, setRelFilter] = useState('any');
  const [platFilter, setPlatFilter] = useState('');
  const [searchQ, setSearchQ] = useState('');
  const [amOffset, setAmOffset] = useState(0);
  const AM_LIMIT = 30;

  // --- State for Matrix & Network Clusters (/api/buzzer_map) ---
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);
  const [selectedIssue, setSelectedIssue] = useState('');
  const [actorQuery, setActorQuery] = useState(null);
  const [actorPage, setActorPage] = useState(null);
  const [actorError, setActorError] = useState(null);

  useEffect(() => {
    if (dataSource !== 'live') return;
    const controller = new AbortController();
    setAmLoading(true);
    setAmError(null);
    const params = new URLSearchParams({
      role: roleFilter,
      pole: poleFilter,
      camp: campFilter,
      relation: relFilter,
      limit: String(AM_LIMIT),
      offset: String(amOffset),
    });
    if (platFilter) params.set('platform', platFilter);
    if (searchQ.trim()) params.set('q', searchQ.trim());

    fetch(`/api/actor_map?${params}`, { signal: controller.signal })
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then(setActorMap)
      .catch((e) => { if (e.name !== 'AbortError') setAmError(String(e)); })
      .finally(() => { if (!controller.signal.aborted) setAmLoading(false); });
    return () => controller.abort();
  }, [dataSource, roleFilter, poleFilter, campFilter, relFilter, platFilter, searchQ, amOffset]);

  useEffect(() => {
    if (dataSource !== 'live' || activeTab !== 'matrix') return;
    if (data) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetch('/api/buzzer_map')
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d) => { if (!cancelled) setData(d); })
      .catch((e) => { if (!cancelled) setError(String(e)); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [dataSource, activeTab, data]);

  useEffect(() => {
    if (dataSource !== 'live' || !actorQuery) return;
    const controller = new AbortController();
    setActorPage(null);
    setActorError(null);
    const params = new URLSearchParams({
      issue: actorQuery.issue, camp: actorQuery.camp, offset: String(actorQuery.offset),
    });
    if (actorQuery.negative) params.set('tone', 'negative');
    fetch(`/api/issue_actors?${params}`, { signal: controller.signal })
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then(setActorPage)
      .catch((e) => { if (e.name !== 'AbortError') setActorError(String(e)); });
    return () => controller.abort();
  }, [dataSource, actorQuery]);

  const byCell = useMemo(
    () => new Map((data?.matrix || []).map((cell) => [JSON.stringify([cell.camp, cell.issue]), cell])),
    [data],
  );
  const cellAt = (camp, issue) => byCell.get(JSON.stringify([camp, issue]));

  const topCandidates = useMemo(() => {
    if (!data) return [];
    return [...data.unassigned_candidates]
      .sort((a, b) => (b.coordination_signal || 0) - (a.coordination_signal || 0) || (b.size || 0) - (a.size || 0));
  }, [data]);

  const campById = useMemo(() => {
    const out = {};
    const list = actorMap?.camps || data?.camps || [];
    for (const c of list) {
      const cat = getCampCategory(c);
      out[c.id] = { ...c, label: formatCampLabel(c), shortName: cleanCampShort(c.label), category: cat, color: cat.color };
    }
    return out;
  }, [actorMap, data]);

  if (dataSource !== 'live') {
    return (
      <div className="center-msg">
        <div className="empty-card">
          <span className="empty-ico">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8">
              <rect x="3" y="4" width="18" height="16" rx="2" />
              <path d="M3 10h18M9 10v10M15 10v10M3 15h18" />
            </svg>
          </span>
          <h3>Peta Aktor & Buzzer Membutuhkan Live API</h3>
          <p>
            Pemetaan penggagas isu, oposisi, pendukung kubu, dan klaster amplifikasi dihitung langsung dari korpus database aktif.
          </p>
          {onSwitchToLive && (
            <button className="chip primary" onClick={onSwitchToLive}>
              Aktifkan Live API
            </button>
          )}
        </div>
      </div>
    );
  }

  function resetFilters() {
    setRoleFilter('all');
    setPoleFilter('all');
    setCampFilter('all');
    setRelFilter('any');
    setPlatFilter('');
    setSearchQ('');
    setAmOffset(0);
  }

  const amSum = actorMap?.summary;

  return (
    <div className="page-scroll">
      <div className="page-inner">
        <div className="page-head">
          <div>
            <h1>Peta Aktor, Oposisi & Buzzer Nasional</h1>
            <p>
              Pemetaan otomatis aktor pengangkat isu politik (disaring dari portal berita & bot), posisi oposisi vs pro-pemerintah, serta pihak yang didukung maupun diserang.
            </p>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
            <div className="source-segmented" role="tablist" aria-label="Mode tampilan peta nasional">
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'actors'}
                className={`seg-btn ${activeTab === 'actors' ? 'active' : ''}`}
                onClick={() => setActiveTab('actors')}
              >
                Peta Aktor & Oposisi
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'matrix'}
                className={`seg-btn ${activeTab === 'matrix' ? 'active' : ''}`}
                onClick={() => setActiveTab('matrix')}
              >
                Matriks Kubu × Isu & Klaster
              </button>
            </div>
            <button
              className="chip primary"
              onClick={() => { onColorMode && onColorMode('camp'); onOpenCombined(); }}
            >
              Buka Graf 3D Gabungan →
            </button>
          </div>
        </div>

        {activeTab === 'actors' ? (
          <>
            {amError && (
              <div className="camp-status err" role="alert">
                Gagal memuat peta aktor ({amError}). Pastikan backend berjalan di port 8000.
              </div>
            )}

            {/* ---------- KPI Summary Strip ---------- */}
            {amSum && (
              <div className="kpi-grid">
                <div
                  className="kpi-card"
                  style={{ cursor: 'pointer' }}
                  onClick={() => { setPoleFilter('all'); setRoleFilter('all'); setAmOffset(0); }}
                  title="Klik untuk tampilkan semua aktor politik"
                >
                  <div className="kpi-top"><span className="kpi-label">Aktor Politik Terpetakan</span></div>
                  <div className="kpi-val">{amSum.total_mapped_actors.toLocaleString('id-ID')}</div>
                  <div className="kpi-sub">
                    {amSum.originators_count} KOL viral · {amSum.amplifiers_count} amplifikator ({amSum.media_excluded_count.toLocaleString('id-ID')} media disaring)
                  </div>
                </div>

                <div
                  className="kpi-card"
                  style={{ cursor: 'pointer', borderColor: poleFilter === 'oposisi' ? 'var(--kontra)' : undefined }}
                  onClick={() => { setPoleFilter(poleFilter === 'oposisi' ? 'all' : 'oposisi'); setAmOffset(0); }}
                  title="Filter akun yang terindikasi kritis terhadap pemerintah"
                >
                  <div className="kpi-top">
                    <span className="kpi-label">Kritis terhadap pemerintah</span>
                    <span className="kpi-ico kontra">⚔</span>
                  </div>
                  <div className="kpi-val" style={{ color: 'var(--kontra-text)' }}>
                    {amSum.oposisi_count.toLocaleString('id-ID')}
                  </div>
                  <div className="kpi-sub">Konsisten mengkritik pemerintah / kebijakan</div>
                </div>

                <div
                  className="kpi-card"
                  style={{ cursor: 'pointer', borderColor: poleFilter === 'pro_pemerintah' ? 'var(--pro)' : undefined }}
                  onClick={() => { setPoleFilter(poleFilter === 'pro_pemerintah' ? 'all' : 'pro_pemerintah'); setAmOffset(0); }}
                  title="Klik untuk memfilter khusus aktor Pro-Pemerintah"
                >
                  <div className="kpi-top">
                    <span className="kpi-label">Terindikasi Pro-Pemerintah</span>
                    <span className="kpi-ico pro">🛡</span>
                  </div>
                  <div className="kpi-val" style={{ color: 'var(--pro-text)' }}>
                    {amSum.pro_pemerintah_count.toLocaleString('id-ID')}
                  </div>
                  <div className="kpi-sub">Membela presiden / wapres / program prioritas</div>
                </div>

                <div
                  className="kpi-card"
                  style={{ cursor: 'pointer', borderColor: poleFilter === 'antar_faksi' ? 'var(--warn-text)' : undefined }}
                  onClick={() => { setPoleFilter(poleFilter === 'antar_faksi' ? 'all' : 'antar_faksi'); setAmOffset(0); }}
                  title="Klik untuk melihat aktor yang terlibat gesekan antar-kubu (mis. Hambalang vs Solo/PSI)"
                >
                  <div className="kpi-top">
                    <span className="kpi-label">Friksi Antar-Faksi</span>
                    <span className="kpi-ico warn">⚡</span>
                  </div>
                  <div className="kpi-val">{amSum.antar_faksi_count.toLocaleString('id-ID')}</div>
                  <div className="kpi-sub">Pro satu kubu sambil menyerang faksi lain</div>
                </div>
              </div>
            )}

            {/* ---------- Peta Pihak Didukung vs Diserang (Factions Overview) ---------- */}
            {actorMap?.factions?.length > 0 && (
              <section className="panel-card" style={{ marginBottom: 18 }}>
                <div className="panel-card-head" style={{ marginBottom: 10 }}>
                  <h3>Peta Pihak / Tokoh: Siapa yang Membela vs Siapa yang Menyerang</h3>
                  {(campFilter !== 'all' || poleFilter !== 'all' || roleFilter !== 'all') && (
                    <button className="chip sm" onClick={resetFilters}>Reset filter ×</button>
                  )}
                </div>
                <div className="trends-strip">
                  {actorMap.factions.slice(0, 8).map((f) => {
                    const cInfo = campById[f.camp_id];
                    const activeThis = campFilter === f.camp_id;
                    return (
                      <div
                        key={f.camp_id}
                        className="trend-chip-card"
                        style={{ borderColor: activeThis ? (cInfo?.color || 'var(--accent)') : undefined }}
                      >
                        <div className="trend-chip-top">
                          <span className="trend-term" style={{ fontSize: 13 }}>
                            <span style={{ color: cInfo?.color, marginRight: 5 }}>{cInfo?.category?.symbol || '●'}</span>
                            {cInfo?.shortName || f.label}
                          </span>
                        </div>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            className={`chip sm ${activeThis && relFilter === 'support' ? 'active' : ''}`}
                            disabled={f.supporters_count === 0}
                            onClick={() => {
                              setCampFilter(f.camp_id);
                              setRelFilter('support');
                              setAmOffset(0);
                            }}
                          >
                            🛡 {f.supporters_count} pendukung
                          </button>
                          <button
                            type="button"
                            className={`chip sm ${activeThis && relFilter === 'attack' ? 'active' : ''}`}
                            disabled={f.attackers_count === 0}
                            onClick={() => {
                              setCampFilter(f.camp_id);
                              setRelFilter('attack');
                              setAmOffset(0);
                            }}
                          >
                            ⚔ {f.attackers_count} penyerang
                          </button>
                        </div>
                        <div className="muted small" style={{ lineHeight: 1.4 }}>
                          {f.top_supporters.length > 0 && (
                            <div><b>Pro:</b> {f.top_supporters.slice(0, 2).map((x) => x.label).join(', ')}</div>
                          )}
                          {f.top_attackers.length > 0 && (
                            <div><b>Kontra:</b> {f.top_attackers.slice(0, 2).map((x) => x.label).join(', ')}</div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>
            )}

            {/* ---------- Filter & Search Toolbar ---------- */}
            <section className="panel-card">
              <div className="camp-filter-bar" style={{ alignItems: 'center' }}>
                <span className="muted small" style={{ fontWeight: 600 }}>Peran:</span>
                {[
                  ['all', 'Semua Peran'],
                  ['originator', '★ KOL / Penggagas Viral'],
                  ['creator', '✎ Kreator Isu'],
                  ['amplifier', '↻ Amplifikator RT'],
                ].map(([id, lbl]) => (
                  <button
                    key={id}
                    type="button"
                    className={`chip sm ${roleFilter === id ? 'active' : ''}`}
                    onClick={() => { setRoleFilter(id); setAmOffset(0); }}
                  >
                    {lbl}
                  </button>
                ))}

                <span className="muted small" style={{ fontWeight: 600, marginLeft: 8 }}>Sikap:</span>
                {[
                  ['all', 'Semua Sikap'],
                  ['oposisi', '⚔ Kritis terhadap pemerintah'],
                  ['pro_pemerintah', '🛡 Pro-Pemerintah'],
                  ['antar_faksi', '⚡ Antar-Faksi'],
                ].map(([id, lbl]) => (
                  <button
                    key={id}
                    type="button"
                    className={`chip sm ${poleFilter === id ? 'active' : ''}`}
                    onClick={() => { setPoleFilter(id); setAmOffset(0); }}
                  >
                    {lbl}
                  </button>
                ))}
              </div>

              <div className="toolbar-row" style={{ marginBottom: 12 }}>
                <div className="search-box">
                  <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
                    <circle cx="11" cy="11" r="8" />
                    <line x1="21" y1="21" x2="16.65" y2="16.65" />
                  </svg>
                  <input
                    type="text"
                    className="search-input"
                    placeholder="Cari nama / handle aktor…"
                    value={searchQ}
                    onChange={(e) => { setSearchQ(e.target.value); setAmOffset(0); }}
                  />
                </div>

                <div className="sort-group">
                  <select
                    className="top-issue-select"
                    aria-label="Filter kubu atau tokoh"
                    value={campFilter}
                    onChange={(e) => { setCampFilter(e.target.value); setAmOffset(0); }}
                  >
                    <option value="all">Semua tokoh / partai</option>
                    {(actorMap?.camps || []).filter((c) => c.type !== 'media').map((c) => (
                      <option key={c.id} value={c.id}>{cleanCampShort(c.label)}</option>
                    ))}
                  </select>

                  {campFilter !== 'all' && (
                    <select
                      className="top-issue-select"
                      aria-label="Filter arah relasi ke tokoh"
                      value={relFilter}
                      onChange={(e) => { setRelFilter(e.target.value); setAmOffset(0); }}
                    >
                      <option value="any">Mendukung atau Menyerang</option>
                      <option value="support">🛡 Hanya yang Mendukung</option>
                      <option value="attack">⚔ Hanya yang Menyerang</option>
                    </select>
                  )}

                  <select
                    className="top-issue-select"
                    aria-label="Filter platform"
                    value={platFilter}
                    onChange={(e) => { setPlatFilter(e.target.value); setAmOffset(0); }}
                  >
                    <option value="">Semua platform</option>
                    <option value="twitter">X (Twitter)</option>
                    <option value="tiktok">TikTok</option>
                    <option value="instagram">Instagram</option>
                    <option value="threads">Threads</option>
                    <option value="youtube">YouTube</option>
                    <option value="facebook">Facebook</option>
                  </select>
                </div>
              </div>

              {amLoading && !actorMap ? (
                <div className="center-msg" style={{ minHeight: 220 }}>
                  <div className="spinner" />
                  <span>Memetakan aktor, kutipan viral, dan jejaring amplifikasi…</span>
                </div>
              ) : (
                <>
                  <div className="muted small" style={{ marginBottom: 10 }}>
                    Menampilkan <b>{actorMap?.actors?.length || 0}</b> dari <b>{(actorMap?.total || 0).toLocaleString('id-ID')}</b> aktor yang cocok. Klik nama akun untuk membuka rekam jejak penuh.
                  </div>
                  <div className="table-wrap">
                    <table className="data-table" aria-label="Tabel peta aktor politik">
                      <thead>
                        <tr>
                          <th>Aktor & Peran</th>
                          <th className="buzzer-num">Cakupan Isu & Dampak</th>
                          <th>Sikap Politik</th>
                          <th>Pihak Didukung / Diserang & Bukti</th>
                        </tr>
                      </thead>
                      <tbody>
                        {(actorMap?.actors || []).map((a) => {
                          const pole = POLE_META[a.stance_pole] || POLE_META.belum_terarah;
                          const rMeta = ROLE_META[a.role] || { short: a.role };
                          return (
                            <tr key={a.id}>
                              <td style={{ minWidth: 190, verticalAlign: 'top' }}>
                                <div style={{ display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'flex-start' }}>
                                  <button
                                    type="button"
                                    className="chip sm"
                                    style={{ fontWeight: 700 }}
                                    onClick={() => onOpenIssueActor('__all__', a.id, 'all')}
                                  >
                                    {a.public_handle ? `@${a.public_handle}` : a.label} ↗
                                  </button>
                                  <div className="chips-row">
                                    <span className="chip-mini">{a.platform}</span>
                                    <span className="chip-mini">{rMeta.short}</span>
                                  </div>
                                </div>
                              </td>

                              <td className="buzzer-num" style={{ minWidth: 165, verticalAlign: 'top' }}>
                                <div style={{ fontWeight: 700 }}>{a.issues_count} isu politik</div>
                                <div className="muted small">
                                  {a.rt_in > 0 && <span><b>{a.rt_in.toLocaleString('id-ID')}</b> RT masuk · </span>}
                                  {a.own_posts + a.profile_posts > 0 && <span>{a.own_posts + a.profile_posts} post asli · </span>}
                                  {a.rt_out > 0 && <span>{a.rt_out} RT keluar</span>}
                                </div>
                                {a.engagement > 0 && (
                                  <div className="muted small">{Math.round(a.engagement).toLocaleString('id-ID')} engagement</div>
                                )}
                                <AccountIssueHistory issues={a.issue_activity} onOpen={(name) => onOpenIssueActor(name, a.id, 'all')} />
                              </td>

                              <td style={{ minWidth: 175, verticalAlign: 'top' }}>
                                <span className={`status-pill ${pole.cls}`} style={{ display: 'inline-block', marginBottom: 4 }}>
                                  {pole.label}
                                </span>
                                {a.faksi_anti_solo && (
                                  <div className="chip-mini" style={{ marginBottom: 4, color: 'var(--warn-text)' }}>
                                    ⚡ Garis Anti-Solo / PSI
                                  </div>
                                )}
                                {a.stance_basis && (
                                  <div className="muted small">
                                    Basis: {BASIS_LABEL[a.stance_basis] || a.stance_basis}
                                    {a.stance_confidence != null ? ` (${Math.round(a.stance_confidence * 100)}%)` : ''}
                                  </div>
                                )}
                                {a.network_pole && (
                                  <div className="muted small">Pola akun yang di-repost · {POLE_META[a.network_pole]?.label}</div>
                                )}
                              </td>

                              <td style={{ verticalAlign: 'top', maxWidth: 460 }}>
                                <div className="chips-row" style={{ marginBottom: 5 }}>
                                  {(a.supports || []).map((s) => {
                                    const ci = campById[s.camp];
                                    return (
                                      <span key={`s-${s.camp}`} className="post-camp-badge" style={{ borderColor: 'var(--pro)' }}>
                                        <span style={{ color: 'var(--pro-text)', fontWeight: 700 }}>🛡 Bela</span>
                                        {ci?.shortName || cleanCampShort(s.label)}
                                        <span className="muted num">×{s.hits}</span>
                                      </span>
                                    );
                                  })}
                                  {(a.attacks || []).map((at) => {
                                    const ci = campById[at.camp];
                                    return (
                                      <span key={`a-${at.camp}`} className="post-camp-badge" style={{ borderColor: 'var(--kontra)' }}>
                                        <span style={{ color: 'var(--kontra-text)', fontWeight: 700 }}>⚔ Serang</span>
                                        {ci?.shortName || cleanCampShort(at.label)}
                                        <span className="muted num">×{at.hits}</span>
                                      </span>
                                    );
                                  })}
                                  {(!a.supports?.length && !a.attacks?.length) && (
                                    <span className="muted small">Fokus isu umum / kebijakan (tanpa target tokoh spesifik)</span>
                                  )}
                                </div>

                                {a.amplifies?.length > 0 && (
                                  <div className="muted small" style={{ marginBottom: 4 }}>
                                    <b>Rutin me-RT:</b>{' '}
                                    {a.amplifies.map((t) => `@${t.handle} (×${t.weight})`).join(', ')}
                                  </div>
                                )}

                                {a.quotes?.[0] && (
                                  <div className="muted small" style={{ fontStyle: 'italic', lineHeight: 1.45 }}>
                                    “{a.quotes[0].text}”
                                    {a.quotes[0].rt_reach ? ` — di-RT ${a.quotes[0].rt_reach}×` : ''}
                                    {/^https?:\/\//i.test(a.quotes[0].url || '') && (
                                      <> · <a href={a.quotes[0].url} target="_blank" rel="noopener noreferrer">Sumber ↗</a></>
                                    )}
                                  </div>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>

                  <div className="toolbar-row" style={{ marginTop: 12, marginBottom: 0 }}>
                    <span className="muted small num">
                      Halaman {Math.floor(amOffset / AM_LIMIT) + 1} / {Math.max(1, Math.ceil((actorMap?.total || 0) / AM_LIMIT))}
                    </span>
                    <div className="sort-group">
                      <button
                        type="button"
                        className="chip sm"
                        disabled={amLoading || amOffset === 0}
                        onClick={() => setAmOffset(Math.max(0, amOffset - AM_LIMIT))}
                      >
                        ← Sebelumnya
                      </button>
                      <button
                        type="button"
                        className="chip sm"
                        disabled={amLoading || (amOffset + AM_LIMIT >= (actorMap?.total || 0))}
                        onClick={() => setAmOffset(amOffset + AM_LIMIT)}
                      >
                        Berikutnya →
                      </button>
                    </div>
                  </div>
                </>
              )}
            </section>
          </>
        ) : loading ? (
          <div className="center-msg">
            <div className="spinner" />
            <span>Menghitung matriks kubu × isu…</span>
          </div>
        ) : error ? (
          <div className="center-msg error">
            <div className="empty-card">
              <h3>Gagal mengambil /api/buzzer_map</h3>
              <p>{error}. Pastikan backend FastAPI berjalan di port 8000.</p>
            </div>
          </div>
        ) : !data ? (
          <div className="center-msg">Tidak ada data.</div>
        ) : (
          <>
            {/* ---------- KPI Summary Strip (Matrix Mode) ---------- */}
            <div className="kpi-grid">
              <div className="kpi-card">
                <div className="kpi-top"><span className="kpi-label">Total Akun</span></div>
                <div className="kpi-val">{data.summary.total_accounts.toLocaleString('id-ID')}</div>
                <div className="kpi-sub">Terdeteksi pada jendela aktif</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-top"><span className="kpi-label">Kubu Terdaftar</span></div>
                <div className="kpi-val">{data.camps.length}</div>
                <div className="kpi-sub">Terkonfigurasi di camps.json</div>
              </div>
              <div className="kpi-card">
                <div className="kpi-top"><span className="kpi-label">Akun Teratribusi</span></div>
                <div className="kpi-val">{data.summary.assigned_accounts.toLocaleString('id-ID')}</div>
                <div className="kpi-sub">
                  {data.summary.total_accounts ? Math.round((data.summary.assigned_accounts / data.summary.total_accounts) * 100) : 0}% dari seluruh akun
                </div>
              </div>
              <div className="kpi-card">
                <div className="kpi-top"><span className="kpi-label">Aktor Lintas-Isu Politik</span></div>
                <div className="kpi-val">{data.summary.rankable_multi_issue_accounts.toLocaleString('id-ID')}</div>
                <div className="kpi-sub">Aktif pada ≥ 2 isu politik dengan nama/handle</div>
              </div>
            </div>

            <section className="panel-card">
              <div className="panel-card-head">
                <h3>Matriks Akun × Isu</h3>
                <select
                  className="top-issue-select"
                  aria-label="Filter isu matriks"
                  value={selectedIssue}
                  onChange={(e) => { setSelectedIssue(e.target.value); setActorQuery(null); }}
                >
                  <option value="">Semua isu dengan postingan</option>
                  {data.issues.filter((issue) => cellAt('all', issue)).map((issue) => (
                    <option key={issue} value={issue}>{issue}</option>
                  ))}
                </select>
              </div>
              <div className="matrix-wrap">
                <table className="matrix">
                  <thead>
                    <tr>
                      <th className="matrix-corner">Kelompok akun</th>
                      {data.issues.filter((issue) => (selectedIssue ? issue === selectedIssue : cellAt('all', issue)))
                        .map((issue) => <th key={issue} className="matrix-col">{issue}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {[
                      { id: 'all', label: 'Semua penulis' },
                      { id: '__unassigned__', label: 'Belum teratribusi' },
                      ...data.camps.map((camp) => ({ id: camp.id, label: formatCampLabel(camp) })),
                    ].filter((group) => group.id === 'all' || data.issues.some((issue) =>
                      (!selectedIssue || issue === selectedIssue) && cellAt(group.id, issue)))
                      .map((group) => (
                        <tr key={group.id}>
                          <th className="matrix-row">{group.label}</th>
                          {data.issues.filter((issue) => (selectedIssue ? issue === selectedIssue : cellAt('all', issue)))
                            .map((issue) => {
                              const cell = cellAt(group.id, issue);
                              if (!cell?.n) return <td key={issue} className="matrix-cell muted-cell">—</td>;
                              return (
                                <td key={issue} className="matrix-cell">
                                  <button className="chip sm" onClick={() => setActorQuery({
                                    issue, camp: group.id, label: group.label, negative: false, offset: 0,
                                  })}>{cell.n.toLocaleString('id-ID')} akun</button>
                                  <span className="matrix-n">
                                    {cell.negative > 0 && (
                                      <button className="chip sm matrix-negative" onClick={() => setActorQuery({
                                        issue, camp: group.id, label: group.label, negative: true, offset: 0,
                                      })}>{cell.negative.toLocaleString('id-ID')} negatif</button>
                                    )}
                                  </span>
                                </td>
                              );
                            })}
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
              <p className="panel-card-sub">
                Angka negatif menghitung penulis yang punya minimal satu postingan bersentimen negatif pada isu tersebut. Afiliasi ditampilkan sesuai bukti yang tersimpan.
              </p>
              {actorQuery && (
                <div className="cross-issue-group">
                  <div className="panel-card-head">
                    <h4>{actorQuery.issue} · {actorQuery.label}{actorQuery.negative ? ' · Sentimen negatif' : ''}</h4>
                    <button className="chip sm" onClick={() => setActorQuery(null)}>Tutup daftar</button>
                  </div>
                  {actorError && <p role="alert">Gagal memuat akun ({actorError}).</p>}
                  {!actorPage && !actorError && <p role="status">Memuat akun pada isu…</p>}
                  {actorPage && (
                    <>
                      <div className="table-wrap">
                        <table className="data-table" aria-label="Penulis pada isu terpilih">
                          <thead><tr><th>Akun</th><th>Postingan</th><th>Negatif</th><th>Engagement</th></tr></thead>
                          <tbody>{actorPage.accounts.map((account) => (
                            <tr key={account.id}>
                              <td>
                                {account.label ? <button className="chip sm" onClick={() => onOpenIssueActor(actorQuery.issue, account.id, actorQuery.negative ? 'negative' : 'all')}>
                                  {account.label}
                                </button> : <span>Nama belum tersedia</span>}
                                <span className="muted small"> {account.platform}{account.automated ? ' · akun otomatis' : ''}</span>
                              </td>
                              <td>{account.posts}</td>
                              <td>{account.negative}</td>
                              <td>{Math.round(account.engagement).toLocaleString('id-ID')}</td>
                            </tr>
                          ))}</tbody>
                        </table>
                      </div>
                      <div className="sort-group">
                        <button className="chip sm" disabled={!actorPage.offset} onClick={() => setActorQuery({
                          ...actorQuery, offset: Math.max(0, actorPage.offset - actorPage.limit),
                        })}>Sebelumnya</button>
                        <button className="chip sm" disabled={!actorPage.has_next} onClick={() => setActorQuery({
                          ...actorQuery, offset: actorPage.offset + actorPage.limit,
                        })}>Berikutnya</button>
                      </div>
                    </>
                  )}
                </div>
              )}
            </section>

            {/* ---------- Top Multi-Issue Actors ---------- */}
            <section className="panel-card">
              <div className="panel-card-head">
                <h3>Top Aktor Lintas-Isu Politik (Aktif di ≥ 2 Isu)</h3>
              </div>
              {[
                ['other', 'Akun non-media'],
                ['media', 'Akun media teridentifikasi'],
              ].map(([group, title]) => (
                <div className="cross-issue-group" key={group}>
                  <h4>{title}</h4>
                  {data.top_multi_issue[group].length === 0 ? (
                    <p className="muted small">Belum ada akun dalam kategori ini yang aktif di minimal dua isu.</p>
                  ) : (
                    <div className="table-wrap">
                      <table className="data-table" aria-label={title}>
                        <thead>
                          <tr>
                            <th>Akun</th>
                            <th className="buzzer-num"># Isu</th>
                            <th className="buzzer-num">Bobot interaksi</th>
                            <th>Kubu</th>
                            {group === 'media' && <th>Dasar identifikasi</th>}
                          </tr>
                        </thead>
                        <tbody>
                          {data.top_multi_issue[group].map((a) => (
                            <tr key={a.id}>
                              <td style={{ fontWeight: 600 }}>
                                <button className="chip sm" onClick={() => onOpenIssueActor('__all__', a.id, 'all')}>
                                  {a.label} ↗
                                </button>
                              </td>
                              <td className="buzzer-num">{a.issues_count}</td>
                              <td className="buzzer-num">{a.degree}</td>
                              <td>
                                {a.camp && campById[a.camp] ? (
                                  <span className="camp-inline">
                                    <span style={{ color: campById[a.camp].color, fontWeight: 700 }}>
                                      {campById[a.camp].category.symbol}
                                    </span>
                                    {campById[a.camp].label}
                                  </span>
                                ) : <span className="muted">Belum cukup bukti afiliasi</span>}
                                {group === 'other' && (a.content_signals || []).map((signal) => (
                                  <div className="muted small" key={signal.target + signal.direction}>
                                    {signal.posts} {{ membela: 'dukungan', menyerang: 'kritik', campuran: 'campuran' }[signal.direction]}
                                    {' · '}{campById[signal.target]?.shortName || signal.target}
                                    {/^https?:\/\//i.test(signal.source_url || '') && (
                                      <> · <a href={signal.source_url} target="_blank" rel="noopener noreferrer">Bukti ↗</a></>
                                    )}
                                  </div>
                                ))}
                                {group === 'other' && (
                                  <div className="muted small">{a.own_posts ?? 0} unggahan atau balasan asli · {a.redistributed_posts ?? 0} repost atau kutipan</div>
                                )}
                              </td>
                              {group === 'media' && <td>{MEDIA_BASIS[a.media_basis]}</td>}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              ))}
            </section>

            {/* ---------- Unassigned Cluster Candidates ---------- */}
            <section className="panel-card">
              <div className="panel-card-head">
                <h3>Kandidat Kubu Baru (Belum Bernama)</h3>
              </div>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Hub</th>
                      <th className="buzzer-num">Anggota</th>
                      <th className="buzzer-num">Sinyal Koordinasi</th>
                      <th>Stance Seed</th>
                      <th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {topCandidates.slice(0, 12).map((c) => (
                      <tr key={c.cluster_id}>
                        <td style={{ fontWeight: 600 }}>{c.hub}</td>
                        <td className="buzzer-num">{c.size}</td>
                        <td className="buzzer-num">
                          {c.coordination_signal >= 0.8 ? (
                            <span className="coord-pill">
                              {(c.coordination_signal ?? 0).toFixed(2)} ⚡
                            </span>
                          ) : (
                            (c.coordination_signal ?? 0).toFixed(2)
                          )}
                        </td>
                        <td className="muted">
                          {c.seeded_stance ? Object.entries(c.seeded_stance).map(([k, v]) => `${v} ${k}`).join(', ') : '—'}
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <button
                            className="chip sm"
                            onClick={() => { onColorMode && onColorMode('camp'); onOpenCombined(); }}
                          >
                            Lihat di graf →
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="panel-card-sub">
                Klaster besar tanpa nama kubu diurutkan dari sinyal koordinasi (1.0 = radial sempurna, indikasi amplifikasi terkoordinasi).
              </p>
            </section>
          </>
        )}
      </div>
    </div>
  );
}
