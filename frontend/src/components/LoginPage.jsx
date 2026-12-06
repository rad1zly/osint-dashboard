import React, { useState } from 'react';

const DEMO_ACCOUNTS = [
  { role: 'superadmin', label: 'Superadmin', user: 'superadmin', pass: 'SuperAdmin#2026', desc: 'Akses penuh + Kelola Pengguna' },
  { role: 'admin', label: 'Admin', user: 'admin', pass: 'Admin#2026', desc: 'Analisis + Kelola Topik & Kubu' },
  { role: 'analyst', label: 'Analyst', user: 'analyst', pass: 'Analyst#2026', desc: 'Situasi, Jejaring 3D & Track Akun' },
];

export default function LoginPage({ theme, onToggleTheme, onLoginSuccess }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPass, setShowPass] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function doLogin(u, p) {
    setBusy(true);
    setError(null);
    try {
      const r = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: u.trim(), password: p }),
      });
      if (r.ok) {
        const d = await r.json();
        onLoginSuccess({ token: d.token, user: d.user, offline: false });
        return;
      }
      if (r.status === 401 || r.status === 403 || r.status === 422) {
        let msg = 'Username atau password salah';
        try { msg = (await r.json()).detail || msg; } catch { /* ignore */ }
        setError(msg);
        return;
      }
      throw new Error(`HTTP ${r.status}`);
    } catch {
      // Fallback aman bila backend belum aktif (mode Mock lokal)
      const demo = DEMO_ACCOUNTS.find((a) => a.user === u.trim().toLowerCase() && a.pass === p);
      if (demo) {
        onLoginSuccess({
          token: `mock-${demo.role}`,
          user: { id: 0, username: demo.user, full_name: `${demo.label} (Mode Mock)`, role: demo.role },
          offline: true,
        });
      } else {
        setError('Tidak dapat terhubung ke server login. Gunakan akun demo atau pastikan backend berjalan.');
      }
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(e) {
    e.preventDefault();
    if (!username.trim() || !password) {
      setError('Masukkan username dan password.');
      return;
    }
    doLogin(username, password);
  }

  return (
    <div className="login-page">
      <button
        className="icon-btn login-theme-btn"
        title={theme === 'dark' ? 'Tema terang' : 'Tema gelap'}
        onClick={onToggleTheme}
      >
        {theme === 'dark' ? '☀' : '☾'}
      </button>

      <div className="login-card">
        <div className="login-brand">
          <span className="side-logo" style={{ width: 42, height: 42, fontSize: 15 }}>OS</span>
          <div>
            <h1>OSINT Monitor</h1>
            <p className="muted small" style={{ margin: 0 }}>
              Cyber Intelligence & Situational Dashboard
            </p>
          </div>
        </div>

        <form className="login-form" onSubmit={handleSubmit}>
          <label className="camp-field">
            <span>Username</span>
            <input
              type="text"
              autoFocus
              autoComplete="username"
              placeholder="superadmin / admin / analyst"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={busy}
            />
          </label>

          <label className="camp-field">
            <span>Password</span>
            <div className="pass-input-wrap">
              <input
                type={showPass ? 'text' : 'password'}
                autoComplete="current-password"
                placeholder="Masukkan password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={busy}
              />
              <button
                type="button"
                className="pass-eye"
                onClick={() => setShowPass((s) => !s)}
                tabIndex={-1}
              >
                {showPass ? 'Sembunyi' : 'Lihat'}
              </button>
            </div>
          </label>

          {error && <div className="camp-status err" style={{ marginBottom: 0 }}>⚠ {error}</div>}

          <button className="chip primary login-submit" type="submit" disabled={busy}>
            {busy ? 'Memverifikasi…' : 'Masuk ke Dashboard'}
          </button>
        </form>

        <div className="login-divider">
          <span>Akses Cepat Role Default</span>
        </div>

        <div className="login-demo-grid">
          {DEMO_ACCOUNTS.map((acc) => (
            <button
              key={acc.role}
              type="button"
              className="login-demo-btn"
              disabled={busy}
              onClick={() => {
                setUsername(acc.user);
                setPassword(acc.pass);
                doLogin(acc.user, acc.pass);
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                <span className={`role-badge role-${acc.role}`}>{acc.label}</span>
                <span className="muted num" style={{ fontSize: 10.5 }}>@{acc.user}</span>
              </div>
              <span className="muted" style={{ fontSize: 11 }}>{acc.desc}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
