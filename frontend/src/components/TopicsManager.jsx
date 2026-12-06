import React, { useEffect, useMemo, useState } from 'react';

const EMPTY_FORM = { name: '', query: '', stance_target: 'Pemerintah', category: '', active: true };

export default function TopicsManager({ dataSource, onSwitchToLive }) {
  const [topics, setTopics] = useState(null);
  const [error, setError] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [editingId, setEditingId] = useState(null);
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  const [search, setSearch] = useState('');

  useEffect(() => {
    if (dataSource !== 'live') { setTopics(null); return; }
    let cancelled = false;
    fetch('/api/topics')
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d) => { if (!cancelled) setTopics(Array.isArray(d) ? d : d.topics || []); })
      .catch((e) => { if (!cancelled) setError(String(e)); });
    return () => { cancelled = true; };
  }, [dataSource]);

  async function call(method, path, body) {
    setBusy(true); setStatus(null);
    try {
      const opts = { method, headers: { 'Content-Type': 'application/json' } };
      if (body) opts.body = JSON.stringify(body);
      const r = await fetch(path, opts);
      if (!r.ok) {
        const t = await r.text();
        let msg = `HTTP ${r.status}`;
        try { msg = JSON.parse(t).detail || msg; } catch { /* keep */ }
        throw new Error(msg);
      }
      return r.status === 204 ? null : await r.json();
    } finally {
      setBusy(false);
    }
  }

  async function reload() {
    const d = await call('GET', '/api/topics');
    setTopics(Array.isArray(d) ? d : d.topics || []);
  }

  async function submitForm(e) {
    e.preventDefault();
    if (form.name.trim().length < 2) { setStatus({ ok: false, msg: 'Nama topik minimal 2 karakter' }); return; }
    if (form.query.trim().length < 3) { setStatus({ ok: false, msg: 'Keyword boolean minimal 3 karakter' }); return; }
    try {
      const body = {
        name: form.name.trim(),
        query: form.query.trim(),
        stance_target: form.stance_target.trim() || 'Pemerintah',
        category: form.category || null,
        active: form.active,
      };
      if (editingId != null) {
        await call('PUT', `/api/topics/${editingId}`, body);
        setStatus({ ok: true, msg: `Topik "${body.name}" berhasil diperbarui.` });
      } else {
        await call('POST', '/api/topics', body);
        setStatus({ ok: true, msg: `Topik "${body.name}" ditambahkan — collector akan memantau mulai siklus berikutnya.` });
      }
      setForm(EMPTY_FORM);
      setEditingId(null);
      await reload();
    } catch (err) {
      setStatus({ ok: false, msg: String(err.message || err) });
    }
  }

  async function toggleActive(t) {
    try {
      await call('PUT', `/api/topics/${t.id}`, {
        name: t.name, query: t.query,
        stance_target: t.stance_target || 'Pemerintah',
        active: !t.active,
      });
      await reload();
    } catch (err) { setStatus({ ok: false, msg: String(err.message || err) }); }
  }

  async function removeTopic(t) {
    const konsekuensi = t.posts_collected > 0
      ? 'Topik akan dinonaktifkan, data historis tetap tersimpan untuk audit.'
      : 'Topik akan dihapus permanen (belum memiliki post).';
    if (!window.confirm(`Hapus topik "${t.name}"?\n${konsekuensi}`)) return;
    try {
      const d = await call('DELETE', `/api/topics/${t.id}`);
      const action = d && d.action === 'deleted' ? 'dihapus permanen'
        : d && d.action === 'deactivated' ? `dinonaktifkan (${d.posts_kept ?? t.posts_collected} post tetap tersimpan)`
        : 'dihapus';
      setStatus({ ok: true, msg: `Topik "${t.name}" ${action}.` });
      await reload();
    } catch (err) { setStatus({ ok: false, msg: String(err.message || err) }); }
  }

  function startEdit(t) {
    setEditingId(t.id);
    setForm({ name: t.name, query: t.query, stance_target: t.stance_target || 'Pemerintah', category: t.category || '', active: t.active });
    setStatus(null);
  }

  const filteredTopics = useMemo(() => {
    if (!topics) return [];
    const q = search.trim().toLowerCase();
    if (!q) return topics;
    return topics.filter(
      (t) => (t.name || '').toLowerCase().includes(q) || (t.query || '').toLowerCase().includes(q),
    );
  }, [topics, search]);

  if (dataSource !== 'live') {
    return (
      <div className="center-msg">
        <div className="empty-card">
          <span className="empty-ico">
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path d="M4 6h16M4 12h12M4 18h8" />
              <circle cx="18.5" cy="16.5" r="2.5" />
            </svg>
          </span>
          <h3>Kelola Topik Membutuhkan Live API</h3>
          <p>
            Daftar query pantauan disimpan di backend dan dibaca otomatis oleh collector tiap siklus.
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

  return (
    <div className="page-scroll">
      <div className="page-inner">
        <div className="page-head">
          <div>
            <h1>Topik Pantauan</h1>
            <p>
              Topik di sini langsung dibaca oleh collector tiap siklus — tambah atau ubah query boolean
              tanpa menyentuh kode.
            </p>
          </div>
        </div>

        <section className="panel-card">
          <div className="panel-card-head">
            <h3>{editingId != null ? 'Ubah Topik Pantauan' : 'Tambah Topik Baru'}</h3>
          </div>
          <form className="topic-form" onSubmit={submitForm}>
            <div className="form-grid-2">
              <label>
                Nama topik
                <input
                  value={form.name}
                  maxLength={120}
                  placeholder="cth: Kasus X & penyebutan menteri"
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  disabled={busy}
                />
              </label>
              <label>
                Sumbu stance (target)
                <input
                  value={form.stance_target}
                  onChange={(e) => setForm({ ...form, stance_target: e.target.value })}
                  disabled={busy}
                />
              </label>
            </div>
            <label>
              Kategori isu
              <select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} disabled={busy}>
                <option value="">Otomatis dari judul dan kata kunci</option>
                <option value="political">Politik dan pemerintahan</option>
                <option value="general">Isu umum</option>
              </select>
            </label>
            <label>
              Keyword boolean (untuk MI API)
              <input
                value={form.query}
                placeholder={'cth: "Kasus X" AND ("tersangka" OR "penyidikan")'}
                onChange={(e) => setForm({ ...form, query: e.target.value })}
                disabled={busy}
              />
            </label>
            <div className="topic-form-row">
              <label className="chk topic-active">
                <input
                  type="checkbox"
                  checked={form.active}
                  onChange={(e) => setForm({ ...form, active: e.target.checked })}
                  disabled={busy}
                />
                Aktif (langsung dipantau collector)
              </label>
            </div>
            <div className="topic-form-actions">
              <button className="chip primary" type="submit" disabled={busy}>
                {editingId != null ? 'Simpan Perubahan' : '+ Tambah Topik'}
              </button>
              {editingId != null && (
                <button
                  className="chip"
                  type="button"
                  disabled={busy}
                  onClick={() => { setEditingId(null); setForm(EMPTY_FORM); }}
                >
                  Batal
                </button>
              )}
              {status && (
                <span className={status.ok ? 'stance-ok small' : 'stance-err small'}>{status.msg}</span>
              )}
            </div>
          </form>
        </section>

        <section className="panel-card">
          <div className="panel-card-head">
            <h3>Daftar Topik ({topics ? topics.length : '…'})</h3>
            <div className="search-box" style={{ maxWidth: 280 }}>
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="11" cy="11" r="8" />
                <line x1="21" y1="21" x2="16.65" y2="16.65" />
              </svg>
              <input
                type="text"
                className="search-input"
                placeholder="Filter topik atau keyword…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
          </div>

          {error && <div className="camp-status err">{error}</div>}
          {topics && (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Topik</th>
                    <th>Keyword Boolean</th>
                    <th>Sumbu</th>
                    <th className="buzzer-num">Post</th>
                    <th>Status</th>
                    <th style={{ textAlign: 'right' }}>Aksi</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredTopics.map((t) => (
                    <tr key={t.id} className={t.active ? '' : 'row-inactive'}>
                      <td style={{ fontWeight: 600 }}>{t.name}</td>
                      <td className="topic-query" title={t.query}>{t.query}</td>
                      <td className="muted">{t.stance_target || 'Pemerintah'}</td>
                      <td className="buzzer-num">{(t.posts_collected ?? 0).toLocaleString('id-ID')}</td>
                      <td>
                        <span className={`status-pill ${t.active ? 'on' : 'off'}`}>
                          ● {t.active ? 'Aktif' : 'Nonaktif'}
                        </span>
                      </td>
                      <td>
                        <div className="topic-actions" style={{ justifyContent: 'flex-end' }}>
                          <button className="chip sm" onClick={() => startEdit(t)}>Ubah</button>
                          <button className="chip sm" onClick={() => toggleActive(t)}>
                            {t.active ? 'Matikan' : 'Aktifkan'}
                          </button>
                          <button className="chip sm danger" onClick={() => removeTopic(t)}>Hapus</button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
