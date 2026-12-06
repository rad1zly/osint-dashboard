import React, { useEffect, useState } from 'react';
import { stanceColor } from './GraphView.jsx';

function fmt(ms) {
  if (!ms) return '—';
  return new Date(ms).toLocaleDateString('id-ID', { day: 'numeric', month: 'short' });
}

function initials(name) {
  if (!name) return '?';
  const clean = name.replace(/^@/, '').trim();
  const parts = clean.split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return clean.slice(0, 2).toUpperCase();
}

const STANCE_PRESETS = [-1, -0.5, 0, 0.5, 1];

export default function Dossier({
  node, adjacency, canEdit, onStanceChanged, onClose, issue, refreshKey,
  campsById, onFocusEvidence, onOpenDeepDive,
}) {
  const [scoreInput, setScoreInput] = useState('');
  const [stanceStatus, setStanceStatus] = useState(null);
  const [saving, setSaving] = useState(false);
  const [dossierApi, setDossierApi] = useState(null);
  const [imgFailed, setImgFailed] = useState(false);

  useEffect(() => {
    setDossierApi(null);
    setStanceStatus(null);
    setScoreInput('');
    setImgFailed(false);
    if (!node || !canEdit || !issue) return;
    let cancelled = false;
    const q = `?issue=${encodeURIComponent(issue)}`;
    fetch(`/api/accounts/${encodeURIComponent(node.id)}/dossier${q}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (!cancelled && d) setDossierApi(d); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [node?.id, issue, canEdit, refreshKey]);

  const info = {
    ...node,
    ...(dossierApi ? {
      stance_score: dossierApi.stance_score,
      stance_basis: dossierApi.stance_basis,
      stance_target: dossierApi.stance_target,
      stance_scope: dossierApi.stance_scope,
      stance_source: dossierApi.stance_source,
      stance_note: dossierApi.stance_note,
      lean_estimate: dossierApi.lean_estimate,
      posts_total: dossierApi.posts,
      issues_seen: dossierApi.issues,
    } : {}),
  };

  const campList = node && Array.isArray(node.camps) && node.camps.length > 0
    ? node.camps
    : (node && node.camp ? [{ camp: node.camp, score: node.camp_score, basis: node.camp_basis }] : []);
  const campListResolved = campList
    .map((e) => ({ ...e, info: campsById ? campsById[e.camp] : null }))
    .filter((e) => e.info || e.camp);

  const rp = dossierApi && dossierApi.reported_profile ? dossierApi.reported_profile : null;
  const rpData = rp && rp.data ? rp.data : {};
  const st = dossierApi && dossierApi.stats ? dossierApi.stats : null;
  const mix = st && st.sentiment_mix ? st.sentiment_mix : null;
  const mixTotal = mix ? (mix.positive || 0) + (mix.negative || 0) + (mix.neutral || 0) : 0;

  if (!node) return null;
  const conns = (adjacency && adjacency[node.id]) || [];

  async function saveStance(method) {
    setSaving(true); setStanceStatus(null);
    try {
      const opts = { method, headers: { 'Content-Type': 'application/json' } };
      if (method === 'POST') {
        const score = Number(scoreInput);
        if (scoreInput === '' || Number.isNaN(score) || score < -1 || score > 1) {
          setStanceStatus({ ok: false, msg: 'Skor harus angka -1 .. 1' });
          return;
        }
        opts.body = JSON.stringify({
          stance_score: score,
          stance_target: node.stance_target || info.stance_target || 'Pemerintah',
          issue: null,
        });
      }
      const r = await fetch(`/api/accounts/${encodeURIComponent(node.id)}/stance`, opts);
      if (!r.ok) {
        const t = await r.text();
        throw new Error(`HTTP ${r.status} ${t.slice(0, 80)}`);
      }
      setStanceStatus({ ok: true, msg: method === 'POST' ? 'Koreksi tersimpan' : 'Koreksi dihapus' });
      if (onStanceChanged) onStanceChanged();
    } catch (e) {
      setStanceStatus({ ok: false, msg: String(e) });
    } finally {
      setSaving(false);
    }
  }

  const scoreVal = info.stance_basis !== 'insufficient' && info.stance_score != null ? Number(info.stance_score) : null;
  const avatarBg = stanceColor(info.stance_score || 0);
  const avatarUrl = !imgFailed && (info.profile_image || dossierApi?.profile_image)
    ? `/api/avatar?url=${encodeURIComponent(info.profile_image || dossierApi?.profile_image)}`
    : null;

  return (
    <aside className="dossier">
      <div className="dossier-head">
        <div className="dossier-identity">
          <span className="dossier-avatar" style={{ background: avatarBg, border: `2px solid ${avatarBg}` }}>
            {avatarUrl ? (
              <img
                src={avatarUrl}
                alt={info.label || ''}
                loading="lazy"
                className="avatar-img"
                onError={() => setImgFailed(true)}
              />
            ) : (
              initials(info.label)
            )}
          </span>
          <div style={{ minWidth: 0 }}>
            <div className="dossier-label">{info.label}</div>
            <div className="dossier-sub">
              {Array.isArray(info.merged_accounts) && info.merged_accounts.length > 1 ? (
                <>
                  <span className="merged-badge">⊕ {info.merged_accounts.length} akun</span>
                  {info.merged_accounts.map((m) => {
                    if (typeof m === 'string') {
                      const [h, p] = String(m).split('|');
                      return `${p || '?'}:${h}`;
                    }
                    return `${m.platform}:${m.handle || m.id || ''}`;
                  }).join(', ')}
                </>
              ) : (
                info.platform
              )}
              {' '}· {info.tier || 'tier2'}
              {info.community != null ? ` · kom. #${info.community}` : ''}
              {info.posts_total != null ? ` · ${info.posts_total} post` : ''}
            </div>
          </div>
        </div>
        <button className="chip sm" onClick={onClose} title="Tutup dossier">✕</button>
      </div>

      {onOpenDeepDive && (
        <button
          className="chip primary"
          style={{ width: '100%' }}
          onClick={() => onOpenDeepDive(node.id)}
        >
          Profil keterlibatan pada isu →
        </button>
      )}

      {/* ---------- Network Metrics 2x2 ---------- */}
      <div className="dossier-metrics">
        <div className="metric-tile">
          <b>{info.degree ?? '—'}</b>
          <span>Degree</span>
        </div>
        <div className="metric-tile">
          <b>{info.betweenness != null ? Number(info.betweenness).toFixed(3) : '—'}</b>
          <span>Betweenness</span>
        </div>
        <div className="metric-tile">
          <b>{fmt(info.first_seen)}</b>
          <span>Pertama muncul</span>
        </div>
        <div className="metric-tile">
          <b>{fmt(info.last_seen)}</b>
          <span>Terakhir aktif</span>
        </div>
      </div>

      {/* ---------- Stance Card (Bipolar Meter) ---------- */}
      <div className="dossier-stance">
        <div className="dossier-row">
          <span className="muted small" style={{ fontWeight: 600 }}>
            {info.stance_scope === 'issue' ? 'Sikap pada isu' : 'Sikap akun'} terhadap {info.stance_target || 'pemerintah'}
          </span>
          {info.stance_basis === 'insufficient' || info.stance_score == null ? (
            <span className="stance-badge" style={{ background: '#64748b' }}>MINIM DATA</span>
          ) : info.stance_basis === 'inferred' ? (
            <span className="stance-badge" style={{ background: '#64748b' }}>INFERRED</span>
          ) : info.stance_basis === 'seed' ? (
            <span className="stance-badge" style={{ background: '#0d9488' }}>BASELINE</span>
          ) : (
            <span className="stance-badge" style={{ background: stanceColor(info.stance_score || 0) }}>
              {(info.stance_score || 0) >= 0.15 ? 'PRO'
                : (info.stance_score || 0) <= -0.15 ? 'KONTRA' : 'NETRAL'}
            </span>
          )}
        </div>

        <div className="bipolar-bar" title={scoreVal != null ? `Skor stance: ${scoreVal.toFixed(2)}` : 'Belum dihitung'}>
          <div className="bipolar-center" />
          {scoreVal != null && (
            <div
              className="bipolar-fill"
              style={{
                left: scoreVal >= 0 ? '50%' : `${50 - Math.min(50, Math.abs(scoreVal) * 50)}%`,
                width: `${Math.min(50, Math.abs(scoreVal) * 50)}%`,
                background: stanceColor(scoreVal),
              }}
            />
          )}
        </div>

        <div className="muted small">
          {info.stance_basis === 'insufficient' || info.stance_score == null
            ? 'Belum ada skor sikap untuk lingkup ini'
            : info.stance_basis === 'inferred'
              ? 'Node placeholder — akun belum punya profil di backend'
              : info.stance_basis === 'seed'
                ? `Baseline laporan · skor ${(info.stance_score || 0).toFixed(2)}${info.stance_source ? ` · "${info.stance_source}"` : ''}`
                : `Skor ${(info.stance_score || 0).toFixed(2)} · basis ${info.stance_basis || 'aggregate'} · sentimen ${(info.sentiment_avg ?? 0).toFixed(2)}`}
        </div>
        {info.stance_note && (
          <div className="stance-note small"><i>{info.stance_note}</i></div>
        )}
      </div>

      {/* ---------- Reported Profile ---------- */}
      {rp && (
        <div className="rp-block">
          <div className="rp-badge">TERLAPORAN{rp.source ? ` · ${String(rp.source).slice(0, 42)}` : ''}</div>
          <dl className="rp-facts">
            {rpData.followers && <div className="rp-fact"><dt>Followers</dt><dd>{rpData.followers}</dd></div>}
            {rpData.bergabung && <div className="rp-fact"><dt>Bergabung</dt><dd>{rpData.bergabung}</dd></div>}
            {rpData.domisili && <div className="rp-fact"><dt>Domisili</dt><dd>{rpData.domisili}</dd></div>}
            {rpData.jenis_akun && <div className="rp-fact"><dt>Jenis akun</dt><dd>{rpData.jenis_akun}</dd></div>}
          </dl>
        </div>
      )}

      {/* ---------- Live Corpus Stats ---------- */}
      {st && (
        <div className="stats-block">
          <h4>Statistik Live (Seluruh Korpus)</h4>
          <div className="stats-grid">
            <div className="stat-item"><b>{st.posts_total ?? '—'}</b><span>post</span></div>
            <div className="stat-item"><b>{st.engagement_avg != null ? Number(st.engagement_avg).toFixed(1) : '—'}</b><span>eng. rata²</span></div>
            <div className="stat-item"><b>{st.engagement_max != null ? Number(st.engagement_max).toFixed(0) : '—'}</b><span>eng. maks</span></div>
          </div>
          {st.first_post && (
            <div className="muted small">
              Rentang {fmt(new Date(st.first_post).getTime())} – {fmt(new Date(st.last_post).getTime())}
            </div>
          )}
          {mixTotal > 0 && (
            <>
              <div className="mix-bar">
                {mix.positive > 0 && <div style={{ flex: mix.positive, background: 'var(--pro)' }} title={`positif ${mix.positive}`} />}
                {mix.neutral > 0 && <div style={{ flex: mix.neutral, background: 'var(--neutral)' }} title={`netral ${mix.neutral}`} />}
                {mix.negative > 0 && <div style={{ flex: mix.negative, background: 'var(--kontra)' }} title={`negatif ${mix.negative}`} />}
              </div>
              <div className="muted small">
                Sentimen: {mix.positive || 0} positif · {mix.neutral || 0} netral · {mix.negative || 0} negatif
              </div>
            </>
          )}
          {(st.top_hashtags || []).length > 0 && (
            <div className="chips-row">
              {(st.top_hashtags || []).slice(0, 5).map(([tag, n], i) => (
                <span key={i} className="chip-mini">#{tag} ×{n}</span>
              ))}
            </div>
          )}
          {(st.top_mentions || []).length > 0 && (
            <div className="chips-row">
              {(st.top_mentions || []).slice(0, 5).map(([m, n], i) => (
                <span key={i} className="chip-mini">@{m} ×{n}</span>
              ))}
            </div>
          )}
          {(st.top_statements || []).length > 0 && (
            <>
              <h4 style={{ marginTop: 4 }}>Contoh Pernyataan (Engagement Tertinggi)</h4>
              <div className="stmt-list">
                {(st.top_statements || []).map((s, i) => (
                  <a key={i} className="stmt-item" href={s.url} target="_blank" rel="noreferrer noopener">
                    <span className="stmt-text">{s.text}</span>
                    <span className="stmt-meta">
                      {s.date ? new Date(s.date).toLocaleDateString('id-ID', { day: 'numeric', month: 'short' }) : ''}
                      {' · eng '}{Math.round(s.engagement || 0)} ↗
                    </span>
                  </a>
                ))}
              </div>
            </>
          )}
        </div>
      )}

      {/* ---------- Camp Attribution ---------- */}
      {campListResolved.length > 0 && (
        <div className="camp-block">
          <div className="dossier-row">
            <span className="muted small" style={{ fontWeight: 600 }}>Terindikasi mendukung</span>
            <span className="camp-badge" style={{ background: campListResolved[0].info ? campListResolved[0].info.color : '#64748b' }}>
              {campListResolved.length > 1 ? `${campListResolved.length} kubu` : (campListResolved[0].info?.label || campListResolved[0].camp)}
              {' · '}{campListResolved[0].basis === 'manual' ? 'manual'
                : campListResolved[0].basis === 'seed' ? 'seed'
                : 'computed'}
            </span>
          </div>
          {campListResolved.map((e, i) => (
            <div key={e.camp} className="camp-row">
              <span className="camp-row-name">
                <i className="camp-row-dot" style={{ background: e.info ? e.info.color : '#64748b' }} />
                {e.info?.label || e.camp}
                {i === 0 && campListResolved.length > 1 ? ' (terkuat)' : ''}
              </span>
              <span className="camp-row-score num">
                {(e.score ?? 0).toFixed(2)} · {e.basis === 'manual' ? 'manual' : e.basis === 'seed' ? 'seed' : 'computed'}
              </span>
            </div>
          ))}
          <div className="muted small">
            Indikasi berbasis pola interaksi & konten — bukan label permanen;
            {campListResolved.some((e) => (e.score ?? 0) < 0.5) ? ' ada indikasi lemah (<0.5)' : ' semua indikasi ≥ 0.5'}
          </div>
          {(node.camp_evidence || []).length > 0 && (
            <div className="camp-evidence">
              <h4 style={{ marginBottom: 6 }}>Bukti Atribusi (Klik untuk Fokus)</h4>
              <ul className="conn-list">
                {(node.camp_evidence || []).map((ev, i) => (
                  <li key={`${ev.source}|${ev.target}|${ev.type}|${i}`} style={{ padding: 0, background: 'none' }}>
                    <button
                      className="evidence-btn"
                      onClick={() => onFocusEvidence && onFocusEvidence(ev)}
                      title="Fokus kamera ke edge ini"
                    >
                      <span className="conn-type" style={{ color: { rt: '#ea580c', mention: '#ca8a04', reply: '#9333ea', cooccur: '#64748b' }[ev.type] }}>
                        {ev.type}
                      </span>
                      <span className="conn-name">
                        {String(ev.source).split('|')[0]} → {String(ev.target).split('|')[0]}
                      </span>
                      <span className="muted num">×{ev.weight}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {/* ---------- Lean Estimate ---------- */}
      {info.lean_estimate && (
        <div className="lean-block">
          <h4>Estimasi Condong (Kasar)</h4>
          <div className="dossier-row">
            <span className="lean-condong">
              {campsById && campsById[info.lean_estimate.condong]
                ? campsById[info.lean_estimate.condong].label
                : info.lean_estimate.condong || '—'}
            </span>
            <span className="lean-arah">
              {info.lean_estimate.arah === 'menyerang' ? '⚔ menyerang'
                : info.lean_estimate.arah === 'membela' ? '🛡 membela'
                : info.lean_estimate.arah || ''}
            </span>
          </div>
          <div className="lean-meta small">
            Kekuatan {info.lean_estimate.kekuatan || '—'} · skor {(info.lean_estimate.skor ?? 0).toFixed(2)}
          </div>
          {(info.lean_estimate.details || []).length > 0 && (
            <ul className="lean-details">
              {info.lean_estimate.details.map((dd, i) => {
                const label = campsById && campsById[dd.camp] ? campsById[dd.camp].label : dd.camp;
                return (
                  <li key={i}>
                    <span>{label}</span>
                    <span className="lean-hits num">
                      membela {Math.round(dd.support_hits || 0)} · serang {Math.round(dd.attack_hits || 0)}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
          {info.lean_estimate.basis && (
            <div className="lean-basis small"><i>{info.lean_estimate.basis}</i></div>
          )}
        </div>
      )}

      {rpData.karakter_narasi_afiliasi_dampak && (
        <div className="rp-narasi">
          <h4>Karakter, Narasi & Afiliasi (Terlaporan)</h4>
          <p>{rpData.karakter_narasi_afiliasi_dampak}</p>
        </div>
      )}

      {/* ---------- Manual Stance Override ---------- */}
      {canEdit && (
        <div className="stance-editor">
          <h4>Koreksi Manual Stance</h4>
          <div className="stance-presets">
            {STANCE_PRESETS.map((v) => (
              <button
                key={v}
                type="button"
                className={`chip sm ${scoreInput === String(v) ? 'active' : ''}`}
                onClick={() => setScoreInput(String(v))}
              >
                {v > 0 ? `+${v}` : v}
              </button>
            ))}
          </div>
          <div className="stance-editor-row">
            <input
              type="number"
              step="0.1"
              min="-1"
              max="1"
              placeholder="-1 .. 1"
              value={scoreInput}
              onChange={(e) => setScoreInput(e.target.value)}
              disabled={saving}
            />
            <button className="chip primary sm" disabled={saving} onClick={() => saveStance('POST')}>
              Simpan
            </button>
            <button className="chip danger sm" disabled={saving} onClick={() => saveStance('DELETE')}>
              Hapus
            </button>
          </div>
          {stanceStatus && (
            <div className={stanceStatus.ok ? 'stance-ok small' : 'stance-err small'}>{stanceStatus.msg}</div>
          )}
        </div>
      )}

      {/* ---------- Connections ---------- */}
      <div className="dossier-section">
        <h4>Rekan Interaksi ({conns.length})</h4>
        {dossierApi && dossierApi.coverage && (
          <div className="coverage-note small">
            {dossierApi.coverage.inbound !== 'full' && (
              <div className="coverage-warn">Arah masuk: {dossierApi.coverage.inbound}</div>
            )}
            {dossierApi.coverage.outbound !== 'full' && (
              <div className="coverage-warn">Arah keluar: {dossierApi.coverage.outbound}</div>
            )}
            {dossierApi.coverage.inbound === 'full' && dossierApi.coverage.outbound === 'full' && (
              <div className="coverage-ok">✓ Data dua arah lengkap</div>
            )}
          </div>
        )}
        {conns.length === 0 ? (
          <p className="muted small" style={{ marginTop: 6 }}>Belum ada edge interaksi pada jendela waktu ini.</p>
        ) : (
          <ul className="conn-list">
            {conns.slice(0, 12).map((e) => (
              <li key={`${e.source}|${e.target}|${e.type}`}>
                <span className="conn-type" style={{ color: { rt: '#ea580c', mention: '#ca8a04', reply: '#9333ea', cooccur: '#64748b' }[e.type] }}>
                  {e.type}
                </span>
                <span className="conn-name">{e.target.split(':').slice(1).join(':') || e.target}</span>
                <span className="muted num">×{e.weight}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </aside>
  );
}
