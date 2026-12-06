import React, { useEffect, useState } from 'react';

const EMPTY_FORM = { username: '', full_name: '', password: '', role: 'analyst', active: true };

const ROLE_META = {
  superadmin: { label: 'Superadmin', desc: 'Akses penuh + kelola pengguna' },
  admin: { label: 'Admin', desc: 'Analisis + kelola topik & kubu' },
  analyst: { label: 'Analyst', desc: 'Analisis, jejaring 3D & track akun' },
};

export default function UsersManager({ dataSource, currentUser, onSwitchToLive }) {
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [editingId, setEditingId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);

  async function loadUsers() {
    setLoading(true);
    setError(null);
    try {
      const r = await fetch('/api/users');
      if (!r.ok) {
        let msg = `HTTP ${r.status}`;
        try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
        throw new Error(msg);
      }
      const d = await r.json();
      setUsers(d.users || []);
    } catch (e) {
      setError(String(e.message || e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (dataSource === 'live') loadUsers();
  }, [dataSource]);

  async function submitForm(e) {
    e.preventDefault();
    setBusy(true);
    setStatus(null);
    try {
      if (editingId != null) {
        const body = { full_name: form.full_name.trim(), role: form.role, active: form.active };
        if (form.password.trim()) body.password = form.password;
        const r = await fetch(`/api/users/${editingId}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        if (!r.ok) {
          let msg = `HTTP ${r.status}`;
          try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
          throw new Error(msg);
        }
        setStatus({ ok: true, msg: `Pengguna "${form.full_name}" berhasil diperbarui.` });
      } else {
        if (form.username.trim().length < 3) throw new Error('Username minimal 3 karakter');
        if (form.password.length < 6) throw new Error('Password minimal 6 karakter');
        const r = await fetch('/api/users', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            username: form.username.trim(),
            full_name: form.full_name.trim(),
            password: form.password,
            role: form.role,
            active: form.active,
          }),
        });
        if (!r.ok) {
          let msg = `HTTP ${r.status}`;
          try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
          throw new Error(msg);
        }
        setStatus({ ok: true, msg: `Pengguna "@${form.username.trim()}" berhasil ditambahkan.` });
      }
      setForm(EMPTY_FORM);
      setEditingId(null);
      await loadUsers();
    } catch (err) {
      setStatus({ ok: false, msg: String(err.message || err) });
    } finally {
      setBusy(false);
    }
  }

  async function toggleActive(u) {
    setBusy(true);
    setStatus(null);
    try {
      const r = await fetch(`/api/users/${u.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active: !u.active }),
      });
      if (!r.ok) {
        let msg = `HTTP ${r.status}`;
        try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
        throw new Error(msg);
      }
      await loadUsers();
    } catch (err) {
      setStatus({ ok: false, msg: String(err.message || err) });
    } finally {
      setBusy(false);
    }
  }

  async function removeUser(u) {
    if (!window.confirm(`Hapus pengguna "@${u.username}" (${u.role}) secara permanen?`)) return;
    setBusy(true);
    setStatus(null);
    try {
      const r = await fetch(`/api/users/${u.id}`, { method: 'DELETE' });
      if (!r.ok) {
        let msg = `HTTP ${r.status}`;
        try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
        throw new Error(msg);
      }
      setStatus({ ok: true, msg: `Pengguna "@${u.username}" dihapus.` });
      await loadUsers();
    } catch (err) {
      setStatus({ ok: false, msg: String(err.message || err) });
    } finally {
      setBusy(false);
    }
  }

  if (dataSource !== 'live') {
    return (
      <div className="center-msg">
        <div className="empty-card">
          <h3>Kelola Pengguna Membutuhkan Live API</h3>
          <p>Manajemen akun Superadmin, Admin, dan Analyst tersimpan di database backend.</p>
          {onSwitchToLive && (
            <button className="chip primary" onClick={onSwitchToLive}>Aktifkan Live API</button>
          )}
        </div>
      </div>
    );
  }

  const countRole = (role) => users.filter((u) => u.role === role).length;

  return (
    <div className="page-scroll">
      <div className="page-inner">
        <div className="page-head">
          <div>
            <h1>Kelola Pengguna & Hak Akses (RBAC)</h1>
            <p>
              Khusus <b>Superadmin</b> — atur akun <b>Superadmin</b>, <b>Admin</b>, dan <b>Analyst</b> yang
              berhak mengakses dashboard OSINT Monitor.
            </p>
          </div>
        </div>

        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-top"><span className="kpi-label">Total Pengguna</span></div>
            <div className="kpi-val">{users.length}</div>
            <div className="kpi-sub">{users.filter((u) => u.active).length} aktif</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-top"><span className="kpi-label">Superadmin</span></div>
            <div className="kpi-val">{countRole('superadmin')}</div>
            <div className="kpi-sub">Akses penuh + manajemen user</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-top"><span className="kpi-label">Admin</span></div>
            <div className="kpi-val">{countRole('admin')}</div>
            <div className="kpi-sub">Analisis + kelola topik & kubu</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-top"><span className="kpi-label">Analyst</span></div>
            <div className="kpi-val">{countRole('analyst')}</div>
            <div className="kpi-sub">Situasi, 3D graf & track akun</div>
          </div>
        </div>

        <section className="panel-card">
          <div className="panel-card-head">
            <h3>{editingId != null ? 'Ubah Pengguna' : 'Tambah Pengguna Baru'}</h3>
          </div>
          <form className="topic-form" onSubmit={submitForm}>
            <div className="form-grid-2">
              <label>
                Username
                <input
                  value={form.username}
                  disabled={busy || editingId != null}
                  placeholder="cth: analis_siber"
                  onChange={(e) => setForm({ ...form, username: e.target.value })}
                />
              </label>
              <label>
                Nama Lengkap
                <input
                  value={form.full_name}
                  disabled={busy}
                  placeholder="cth: Budi Santoso"
                  onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                />
              </label>
            </div>
            <div className="form-grid-2">
              <label>
                {editingId != null ? 'Password Baru (kosongkan jika tidak diubah)' : 'Password (min. 6 karakter)'}
                <input
                  type="password"
                  value={form.password}
                  disabled={busy}
                  placeholder="••••••••"
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                />
              </label>
              <label>
                Role / Hak Akses
                <select
                  className="top-issue-select"
                  style={{ maxWidth: 'none', padding: '9px 12px' }}
                  value={form.role}
                  disabled={busy}
                  onChange={(e) => setForm({ ...form, role: e.target.value })}
                >
                  <option value="analyst">Analyst — {ROLE_META.analyst.desc}</option>
                  <option value="admin">Admin — {ROLE_META.admin.desc}</option>
                  <option value="superadmin">Superadmin — {ROLE_META.superadmin.desc}</option>
                </select>
              </label>
            </div>
            <div className="topic-form-actions">
              <button className="chip primary" type="submit" disabled={busy}>
                {editingId != null ? 'Simpan Perubahan' : '+ Tambah Pengguna'}
              </button>
              {editingId != null && (
                <button
                  type="button"
                  className="chip"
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
            <h3>Daftar Pengguna ({users.length})</h3>
            {loading && <span className="muted small">memuat…</span>}
          </div>
          {error && <div className="camp-status err">{error}</div>}
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Username</th>
                  <th>Nama Lengkap</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Login Terakhir</th>
                  <th style={{ textAlign: 'right' }}>Aksi</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id} className={u.active ? '' : 'row-inactive'}>
                    <td className="num" style={{ fontWeight: 600 }}>@{u.username}</td>
                    <td>{u.full_name}</td>
                    <td>
                      <span className={`role-badge role-${u.role}`}>
                        {ROLE_META[u.role]?.label || u.role}
                      </span>
                    </td>
                    <td>
                      <span className={`status-pill ${u.active ? 'on' : 'off'}`}>
                        ● {u.active ? 'Aktif' : 'Nonaktif'}
                      </span>
                    </td>
                    <td className="muted small num">
                      {u.last_login
                        ? new Date(u.last_login).toLocaleString('id-ID', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
                        : 'Belum pernah'}
                    </td>
                    <td>
                      <div className="topic-actions" style={{ justifyContent: 'flex-end' }}>
                        <button
                          className="chip sm"
                          onClick={() => {
                            setEditingId(u.id);
                            setForm({ username: u.username, full_name: u.full_name, password: '', role: u.role, active: u.active });
                            setStatus(null);
                          }}
                        >
                          Ubah
                        </button>
                        <button className="chip sm" disabled={busy} onClick={() => toggleActive(u)}>
                          {u.active ? 'Nonaktifkan' : 'Aktifkan'}
                        </button>
                        {currentUser?.id !== u.id && (
                          <button className="chip sm danger" disabled={busy} onClick={() => removeUser(u)}>
                            Hapus
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
