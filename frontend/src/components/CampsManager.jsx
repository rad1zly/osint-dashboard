import { useEffect, useMemo, useState } from 'react';
import { CAMP_CATEGORIES, formatCampLabel, getCampCategory } from '../utils/campLabel.js';

function seedToText(seedAccounts) {
  return (seedAccounts || [])
    .map((s) => {
      if (typeof s === 'string') {
        const [h, p] = String(s).split('|');
        return p ? `${p}:${h}` : h;
      }
      return s && s.platform ? `${s.platform}:${s.handle || s.id || ''}` : (s?.handle || '');
    })
    .filter(Boolean)
    .join('\n');
}

function textToSeeds(text) {
  return text
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean)
    .map((l) => {
      if (l.includes(':')) {
        const [p, ...rest] = l.split(':');
        return `${rest.join(':')}|${p}`;
      }
      return l;
    });
}

function CampCard({ camp, onChange, onDelete, canDelete }) {
  const [open, setOpen] = useState(false);
  const cat = getCampCategory(camp);
  const keywords = camp.content_keywords || [];

  return (
    <div className="camp-card">
      <div className="camp-card-head">
        <span style={{ color: cat.color, fontSize: 15, fontWeight: 700 }} title={`${cat.label} (${cat.shape3d})`}>
          {cat.symbol}
        </span>
        <input
          className="camp-label-input"
          value={camp.label}
          onChange={(e) => onChange({ ...camp, label: e.target.value })}
          placeholder={cat.example}
        />
        <select
          className="top-issue-select"
          value={cat.id}
          onChange={(e) => onChange({ ...camp, type: e.target.value })}
          title="Kategori klasifikasi"
        >
          {CAMP_CATEGORIES.map((c) => (
            <option key={c.id} value={c.id}>
              {c.symbol} {c.short}
            </option>
          ))}
        </select>
        <button className="chip sm" onClick={() => setOpen((o) => !o)}>
          {open ? 'Tutup' : 'Detail'}
        </button>
        {canDelete && (
          <button className="chip sm danger" onClick={onDelete}>Hapus</button>
        )}
      </div>

      <div className="muted small">
        Tampil di UI: <b>{formatCampLabel(camp)}</b> · Bentuk 3D: <b>{cat.shape3d}</b> · <span className="num">{camp.id}</span>
      </div>

      <label className="camp-field">
        <span>Keyword estimator (pisah koma — dipakai lean_estimate)</span>
        <input
          value={keywords.join(', ')}
          onChange={(e) => onChange({
            ...camp,
            content_keywords: e.target.value.split(',').map((s) => s.trim()).filter(Boolean),
          })}
          placeholder="mis. kata kunci 1, kata kunci 2"
        />
      </label>

      {keywords.length > 0 && !open && (
        <div className="chips-row">
          {keywords.slice(0, 6).map((kw, i) => (
            <span key={i} className="chip-mini">{kw}</span>
          ))}
          {keywords.length > 6 && (
            <span className="chip-mini">+{keywords.length - 6}</span>
          )}
        </div>
      )}

      {open && (
        <>
          <label className="camp-field">
            <span>Akun seed / jangkar (satu per baris, format platform:handle)</span>
            <textarea
              rows={4}
              value={camp._seedsText}
              onChange={(e) => onChange({ ...camp, _seedsText: e.target.value })}
              placeholder={'twitter:kompascom\ninstagram:kompascom'}
            />
          </label>
          <label className="camp-field">
            <span>Catatan konteks (internal — tidak tampil sebagai klaim)</span>
            <textarea
              rows={2}
              value={camp._context || ''}
              onChange={(e) => onChange({ ...camp, _context: e.target.value })}
            />
          </label>
          <div className="muted small">
            Tipe: {camp.type || '—'} · Anchors: {(camp.anchors || []).length} · Field lain diteruskan utuh saat simpan
          </div>
        </>
      )}
    </div>
  );
}

export default function CampsManager({ dataSource, onSwitchToLive }) {
  const [config, setConfig] = useState(null);
  const [drafts, setDrafts] = useState([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState(null);
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('all'); // all | patron | party

  async function load() {
    setLoading(true); setStatus(null);
    try {
      const r = await fetch('/api/camps/config');
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      setConfig(d);
      setDrafts((d.camps || []).map((c) => ({ ...c, _seedsText: seedToText(c.seed_accounts) })));
    } catch (e) {
      setStatus({ ok: false, msg: `Gagal memuat konfigurasi: ${e}` });
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { if (dataSource === 'live') load(); }, [dataSource]);

  function patchDraft(idx, next) {
    setDrafts((ds) => ds.map((d, i) => (i === idx ? next : d)));
  }

  function addCamp(type = 'patron') {
    const cat = getCampCategory(type);
    const base = (drafts.length + 1).toString().padStart(2, '0');
    setDrafts((ds) => [{
      id: `${cat.id}-${base}-${Math.random().toString(36).slice(2, 6)}`,
      label: cat.example.replace('<Nama>', '...'),
      type: cat.id,
      hue_index: ds.length,
      anchors: [],
      seed_accounts: [],
      content_keywords: [],
      _context: '',
      _seedsText: '',
      _isNew: true,
    }, ...ds]);
  }

  const filteredDrafts = useMemo(() => {
    const q = search.trim().toLowerCase();
    return drafts
      .map((c, idx) => ({ camp: c, idx }))
      .filter(({ camp }) => {
        if (typeFilter !== 'all' && getCampCategory(camp).id !== typeFilter) return false;
        if (!q) return true;
        return (
          (camp.label || '').toLowerCase().includes(q) ||
          (camp.id || '').toLowerCase().includes(q) ||
          (camp.content_keywords || []).some((k) => k.toLowerCase().includes(q))
        );
      });
  }, [drafts, search, typeFilter]);

  const countByCat = useMemo(() => {
    const counts = Object.fromEntries(CAMP_CATEGORIES.map((c) => [c.id, 0]));
    for (const d of drafts) counts[getCampCategory(d).id]++;
    return counts;
  }, [drafts]);

  function deleteCamp(idx) {
    const d = drafts[idx];
    if (!window.confirm(`Hapus kubu "${d.label}" (${d.id})? Akun seed & keyword-nya ikut hilang dari konfigurasi.`)) return;
    setDrafts((ds) => ds.filter((_, i) => i !== idx));
  }

  async function save() {
    setSaving(true); setStatus(null);
    try {
      const camps = drafts.map((d) => {
        const orig = (config.camps || []).find((c) => c.id === d.id) || {};
        const { _seedsText, _isNew, ...clean } = d;
        return {
          ...orig,
          ...clean,
          seed_accounts: textToSeeds(_seedsText),
        };
      });
      const body = { ...config, camps };
      const r = await fetch('/api/camps/config', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const resp = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(resp.detail ? JSON.stringify(resp.detail) : `HTTP ${r.status}`);
      const imp = resp.import || {};
      await load();
      setStatus({
        ok: true,
        msg: `Tersimpan & diimpor: ${imp.camps_inserted ?? 0} kubu baru, ${imp.camps_updated ?? 0} diperbarui. Backup camps.json.bak dibuat otomatis.`,
      });
    } catch (e) {
      setStatus({ ok: false, msg: `Gagal simpan: ${e}` });
    } finally {
      setSaving(false);
    }
  }

  if (dataSource !== 'live') {
    return (
      <div className="center-msg">
        <div className="empty-card">
          <span className="empty-ico">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3z" />
              <path d="M12 12l8-4.5M12 12v9M12 12L4 7.5" />
            </svg>
          </span>
          <h3>Kelola Kubu Membutuhkan Live API</h3>
          <p>
            Konfigurasi kubu (label, keyword estimator, akun seed) disimpan langsung ke <code>camps.json</code> via backend.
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

  const dirty = JSON.stringify(drafts.map(({ _seedsText, ...c }) => ({ ...c, seed_accounts: textToSeeds(_seedsText) })))
    !== JSON.stringify(config?.camps || []);

  return (
    <div className="page-scroll">
      <div className="page-inner">
        <div className="page-head">
          <div>
            <h1>Kelola Kubu</h1>
            <p>
              Label kubu adalah <b>kode operasional analisis</b>, bukan klaim fakta. Menyimpan akan menulis
              <code> camps.json</code> (backup otomatis <code>.bak</code>) dan melakukan re-import database.
            </p>
          </div>
        </div>

        {status && (
          <div className={status.ok ? 'camp-status ok' : 'camp-status err'}>
            {status.ok ? '✓' : '⚠'} {status.msg}
          </div>
        )}

        <div className="camps-toolbar">
          {CAMP_CATEGORIES.map((cat) => (
            <button key={cat.id} className="chip sm" onClick={() => addCamp(cat.id)}>
              <span style={{ color: cat.color }}>{cat.symbol}</span> + {cat.short}
            </button>
          ))}
          <button className="chip sm" onClick={load} disabled={loading}>↺ Muat Ulang</button>
          <button className="chip primary sm" onClick={save} disabled={saving || loading || !dirty}>
            {saving ? 'Menyimpan…' : dirty ? 'Simpan Perubahan' : 'Tersimpan'}
          </button>
          {dirty && <span className="status-pill" style={{ background: 'var(--warn-bg)', color: 'var(--warn-text)' }}>● Belum disimpan</span>}
        </div>

        <div className="toolbar-row">
          <div className="search-box">
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="11" cy="11" r="8" />
              <line x1="21" y1="21" x2="16.65" y2="16.65" />
            </svg>
            <input
              type="text"
              className="search-input"
              placeholder="Cari tokoh, partai, NGO, akademisi, media…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div className="sort-group">
            <button className={`chip sm ${typeFilter === 'all' ? 'active' : ''}`} onClick={() => setTypeFilter('all')}>
              Semua ({drafts.length})
            </button>
            {CAMP_CATEGORIES.map((cat) => (
              <button
                key={cat.id}
                className={`chip sm ${typeFilter === cat.id ? 'active' : ''}`}
                onClick={() => setTypeFilter(cat.id)}
              >
                <span style={{ color: cat.color }}>{cat.symbol}</span> {cat.short} ({countByCat[cat.id] || 0})
              </button>
            ))}
          </div>
        </div>

        {loading && !config ? (
          <div className="center-msg">
            <div className="spinner" />
            <span>Memuat konfigurasi tokoh & partai…</span>
          </div>
        ) : (
          <div className="camps-list">
            {filteredDrafts.map(({ camp: c, idx: i }) => (
              <CampCard
                key={c.id}
                camp={c}
                index={i}
                canDelete={drafts.length > 1}
                onChange={(next) => patchDraft(i, next)}
                onDelete={() => deleteCamp(i)}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
