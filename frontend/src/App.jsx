import { useEffect, useMemo, useRef, useState } from 'react';
import SituationPanel from './components/SituationPanel.jsx';
import GraphView from './components/GraphView.jsx';
import IssueTerrain from './components/IssueTerrain.jsx';
import BuzzerMap from './components/BuzzerMap.jsx';
import AccountsDirectory from './components/AccountsDirectory.jsx';
import TopicsManager from './components/TopicsManager.jsx';
import CampsManager from './components/CampsManager.jsx';
import UsersManager from './components/UsersManager.jsx';
import LoginPage from './components/LoginPage.jsx';
import { mockSituation } from './mockSituation.js';
import { generateMockGraph, buildAdjacency } from './mockGraph.js';

// Pasang Authorization: Bearer <token> otomatis pada semua request /api/*
if (typeof window !== 'undefined' && !window.__osintFetchPatched) {
  window.__osintFetchPatched = true;
  const origFetch = window.fetch.bind(window);
  window.fetch = (input, init = {}) => {
    const url = typeof input === 'string' ? input : (input?.url || '');
    if (url.startsWith('/api/')) {
      try {
        const tok = localStorage.getItem('osint-token');
        if (tok && !tok.startsWith('mock-')) {
          const headers = new Headers(init.headers || (typeof input !== 'string' ? input.headers : undefined));
          if (!headers.has('Authorization')) {
            headers.set('Authorization', `Bearer ${tok}`);
          }
          return origFetch(input, { ...init, headers });
        }
      } catch { /* ignore */ }
    }
    return origFetch(input, init);
  };
}

const ICONS = {
  situation: (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="3" width="7" height="9" rx="1.5" />
      <rect x="14" y="3" width="7" height="5" rx="1.5" />
      <rect x="14" y="12" width="7" height="9" rx="1.5" />
      <rect x="3" y="16" width="7" height="5" rx="1.5" />
    </svg>
  ),
  graph: (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="6" cy="6" r="2.5" />
      <circle cx="18" cy="7" r="2.5" />
      <circle cx="11" cy="18" r="2.5" />
      <path d="M8.4 6.5l7.1.4M7.3 8.2l2.6 7.4M16.6 9.1l-4.2 6.8" />
    </svg>
  ),
  buzzer: (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M3 10h18M9 10v10M15 10v10M3 15h18" />
    </svg>
  ),
  accounts: (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2" />
      <circle cx="9" cy="7" r="4" />
      <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" />
    </svg>
  ),
  topics: (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 6h16M4 12h12M4 18h8" />
      <circle cx="18.5" cy="16.5" r="2.5" />
    </svg>
  ),
  camps: (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3z" />
      <path d="M12 12l8-4.5M12 12v9M12 12L4 7.5" />
    </svg>
  ),
  users: (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 12a4 4 0 1 0-4-4 4 4 0 0 0 4 4z" />
      <path d="M4 20a8 8 0 0 1 16 0" />
      <path d="M19 8h3M20.5 6.5v3" />
    </svg>
  ),
  sun: (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
    </svg>
  ),
  moon: (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
    </svg>
  ),
  settings: (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
    </svg>
  ),
  chevronLeft: (
    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M15 18l-6-6 6-6" />
    </svg>
  ),
  chevronRight: (
    <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M9 18l6-6-6-6" />
    </svg>
  ),
};

const NAV_GROUPS = [
  {
    label: 'Analisis',
    roles: ['superadmin', 'admin', 'analyst'],
    items: [
      { id: 'situation', label: 'Situasi Ruang Siber', icon: ICONS.situation },
      { id: 'accounts', label: 'Profil Keterlibatan Isu', icon: ICONS.accounts },
      { id: 'graph', label: 'Peta Aktor 3D', icon: ICONS.graph },
      { id: 'buzzer', label: 'Peta Buzzer Nasional', icon: ICONS.buzzer },
    ],
  },
  {
    label: 'Konfigurasi',
    roles: ['superadmin', 'admin'],
    items: [
      { id: 'topics', label: 'Kelola Topik', icon: ICONS.topics },
      { id: 'camps', label: 'Kelola Kubu', icon: ICONS.camps },
    ],
  },
  {
    label: 'Administrasi',
    roles: ['superadmin'],
    items: [
      { id: 'users', label: 'Kelola Pengguna', icon: ICONS.users },
    ],
  },
];

const TITLES = {
  situation: 'Situasi Ruang Siber',
  accounts: 'Profil Keterlibatan Isu',
  graph: 'Peta Aktor 3D',
  buzzer: 'Peta Buzzer Nasional',
  topics: 'Kelola Topik',
  camps: 'Kelola Kubu',
  users: 'Kelola Pengguna',
};

export default function App() {
  const [authUser, setAuthUser] = useState(() => {
    try {
      const saved = localStorage.getItem('osint-user');
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
  const [view, setView] = useState('situation');
  const [graphMode, setGraphMode] = useState('terrain');
  const [activeIssue, setActiveIssue] = useState(null);
  const [recordedIssue, setRecordedIssue] = useState(null);
  const [selectedNode, setSelectedNode] = useState(null);
  const [profileEntry, setProfileEntry] = useState({ issue: null, account: null });
  const [dataSource, setDataSource] = useState('mock');

  // Deteksi otomatis Live API saat startup: jika backend di port 8000 aktif, langsung pakai Live API
  useEffect(() => {
    let cancelled = false;
    fetch('/api/health')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!cancelled && d && d.status === 'ok') {
          setDataSource('live');
        }
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);
  const [refreshKey, setRefreshKey] = useState(0);
  const [colorMode, setColorMode] = useState('stance');
  const [sideCollapsed, setSideCollapsed] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem('osint-theme') || 'light';
    } catch {
      return 'light';
    }
  });
  const menuRef = useRef(null);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    try {
      localStorage.setItem('osint-theme', theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  useEffect(() => {
    const mq = window.matchMedia('(max-width: 960px)');
    const apply = () => setSideCollapsed(mq.matches);
    apply();
    mq.addEventListener('change', apply);
    return () => mq.removeEventListener('change', apply);
  }, []);

  useEffect(() => {
    if (!userMenuOpen) return;
    const onDocClick = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setUserMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, [userMenuOpen]);

  const onStanceChanged = () => setRefreshKey((k) => k + 1);

  const [situationHours, setSituationHours] = useState(24); // 24 (hari ini) | 168 (minggu ini)
  const [situation, setSituation] = useState(() => mockSituation(24));
  const [trends, setTrends] = useState([]);
  const [liveError, setLiveError] = useState(null);

  useEffect(() => {
    if (dataSource !== 'live') {
      setSituation(mockSituation(situationHours));
      setTrends([
        { term: '#RegulasiKomdigi', kind: 'hashtag', posts: 94, prev_posts: 32, growth_pct: 193.8, is_new: false, negative_share: 0.74, already_monitored: true, suggested_query: '"#RegulasiKomdigi" OR "Komdigi"' },
        { term: 'makan bergizi', kind: 'phrase', posts: 76, prev_posts: 48, growth_pct: 58.3, is_new: false, negative_share: 0.42, already_monitored: false, suggested_query: '"makan bergizi"' },
        { term: '#DayaBeliRakyat', kind: 'hashtag', posts: 51, prev_posts: 0, growth_pct: null, is_new: true, negative_share: 0.68, already_monitored: false, suggested_query: '"#DayaBeliRakyat" OR "daya beli"' },
        { term: 'keamanan siber', kind: 'phrase', posts: 43, prev_posts: 18, growth_pct: 138.9, is_new: false, negative_share: 0.55, already_monitored: false, suggested_query: '"keamanan siber"' },
      ]);
      setLiveError(null);
      return;
    }
    let cancelled = false;
    setLiveError(null);
    fetch(`/api/situation?hours=${situationHours}`)
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((d) => {
        if (cancelled) return;
        const rawIssues = d.issues || [];
        const totalPosts = rawIssues.reduce((s, i) => s + (i.posts || 0), 0);
        setSituation({
          hours: d.hours,
          generated: 'live',
          latest_collected_at: d.latest_collected_at || null,
          collector: d.collector,
          last_successful_cycle: d.last_successful_cycle,
          total_posts_24h: totalPosts,
          issues: [
            {
              id: '__all__',
              title: 'Semua isu (gabungan)',
              posts_24h: totalPosts,
              trend_pct: 0,
              sentiment_neg: 0,
              stance_pro: 0,
              stance_kontra: 0,
              top_amplifiers: [],
              platform_distribution: rawIssues.reduce((acc, i) => {
                for (const [p, n] of Object.entries(i.platform_distribution || {})) {
                  acc[p] = (acc[p] || 0) + n;
                }
                return acc;
              }, {}),
            },
            ...rawIssues.map((i) => {
              const total = i.posts || 0;
              const sent = i.sentiment || {};
              const posShare = i.positive_share ?? (total ? (sent.positive || 0) / total : 0);
              const negShare = i.negative_share ?? (total ? (sent.negative || 0) / total : 0);
              return {
                id: i.issue,
                title: i.issue,
                posts_24h: total,
                trend_pct: i.trend_pct ?? 0,
                sentiment_neg: negShare,
                stance_pro: i.stance_pro ?? posShare,
                stance_kontra: i.stance_kontra ?? negShare,
                top_amplifiers: (i.top_amplifiers || []).map((a) => a.label),
                platform_distribution: i.platform_distribution || null,
              };
            }),
          ],
        });
      })
      .catch((e) => {
        if (!cancelled) setLiveError(String(e));
      });

    fetch(`/api/trends?hours=${situationHours}&limit=10`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!cancelled && d && Array.isArray(d.trends)) setTrends(d.trends);
      })
      .catch(() => {});

    return () => {
      cancelled = true;
    };
  }, [dataSource, situationHours, refreshKey]);

  const fresh = useMemo(() => {
    if (dataSource !== 'live' || !situation.latest_collected_at) return null;
    const raw = situation.latest_collected_at;
    const ts = /Z|[+-]\d{2}:?\d{2}$/.test(raw) ? new Date(raw) : new Date(raw + 'Z');
    const ageMin = (Date.now() - ts.getTime()) / 60000;
    const jam = ts.toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Jakarta' });
    const level = ageMin <= 120 ? 'fresh' : ageMin <= 360 ? 'aging' : 'stale';
    const label = level === 'fresh' ? 'Data segar' : level === 'aging' ? 'Cukup segar' : 'Data tua';
    return { level, label, jam, ageMin: Math.round(ageMin) };
  }, [dataSource, situation]);

  // Ensure activeIssue always resolves cleanly when entering GraphView
  const resolvedIssue = useMemo(() => {
    if (dataSource === 'live' && recordedIssue) return recordedIssue;
    if (activeIssue && situation.issues.some((i) => i.id === activeIssue)) {
      return activeIssue;
    }
    return situation.issues[0]?.id || null;
  }, [activeIssue, situation.issues, recordedIssue, dataSource]);

  const graph = useMemo(
    () => (resolvedIssue && dataSource === 'mock' && graphMode === 'network' ? generateMockGraph(resolvedIssue) : null),
    [resolvedIssue, dataSource, graphMode],
  );
  const adjacency = useMemo(
    () => (graph ? buildAdjacency(graph) : null),
    [graph],
  );

  function openIssue(issueId, recorded = false) {
    setActiveIssue(issueId);
    setRecordedIssue(recorded ? issueId : null);
    setGraphMode(recorded || issueId === '__all__' ? 'network' : 'terrain');
    setSelectedNode(null);
    setView('graph');
  }

  function openIssueProfile(issue, account = null, postFilter = 'all') {
    setProfileEntry({ postFilter, issue: issue === '__all__' ? null : issue, account });
    setView('accounts');
  }

  function handleNavClick(id) {
    if (id === 'accounts' && view !== 'accounts') {
      const selected = view === 'graph' && resolvedIssue !== '__all__' ? resolvedIssue : null;
      setProfileEntry({ issue: selected, account: null });
    }
    if (id === 'graph') {
      setGraphMode('terrain');
      setRecordedIssue(null);
      setSelectedNode(null);
    }
    setView(id);
  }

  function handleLoginSuccess({ token, user, offline }) {
    try {
      localStorage.setItem('osint-token', token);
      localStorage.setItem('osint-user', JSON.stringify(user));
    } catch { /* ignore */ }
    setAuthUser(user);
    if (!offline) setDataSource('live');
    setView('situation');
  }

  function handleLogout() {
    try {
      localStorage.removeItem('osint-token');
      localStorage.removeItem('osint-user');
    } catch { /* ignore */ }
    setAuthUser(null);
    setUserMenuOpen(false);
    setView('situation');
  }

  // Validasi token tersimpan terhadap /api/auth/me saat mode Live
  useEffect(() => {
    if (!authUser || dataSource !== 'live') return;
    let tok = null;
    try { tok = localStorage.getItem('osint-token'); } catch { /* ignore */ }
    if (!tok || tok.startsWith('mock-')) return;
    fetch('/api/auth/me')
      .then((r) => {
        if (r.status === 401) {
          handleLogout();
          return null;
        }
        return r.ok ? r.json() : null;
      })
      .then((d) => {
        if (d && d.user) {
          setAuthUser(d.user);
          try { localStorage.setItem('osint-user', JSON.stringify(d.user)); } catch { /* ignore */ }
        }
      })
      .catch(() => {});
  }, [dataSource]);

  const userRole = authUser?.role || 'analyst';
  const visibleNavGroups = useMemo(
    () => NAV_GROUPS.filter((g) => g.roles.includes(userRole)),
    [userRole],
  );

  // Pastikan view tetap diizinkan jika role tidak memiliki akses
  useEffect(() => {
    if (!authUser) return;
    const allowedIds = visibleNavGroups.flatMap((g) => g.items.map((i) => i.id));
    if (!allowedIds.includes(view)) setView('situation');
  }, [authUser, visibleNavGroups, view]);

  const issueCount = situation.issues.filter((i) => i.id !== '__all__').length;
  const context =
    view === 'situation'
      ? `${situation.hours} jam terakhir · ${situation.total_posts_24h.toLocaleString('id-ID')} post`
      : view === 'accounts'
        ? 'Peringkat akun per isu'
        : view === 'buzzer'
          ? 'Matriks kubu × isu · stance efektif'
          : view === 'topics'
            ? 'Query pantauan collector'
            : view === 'camps'
              ? 'Konfigurasi camps.json'
              : view === 'users'
                ? 'Manajemen akun Superadmin, Admin & Analyst'
                : '';

  if (!authUser) {
    return (
      <LoginPage
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        onLoginSuccess={handleLoginSuccess}
      />
    );
  }

  return (
    <div className={`shell ${sideCollapsed ? 'side-collapsed' : ''}`}>
      {/* ---------- Sidebar Navigation ---------- */}
      <aside className="shell-side">
        <div className="side-brand">
          <span className="side-logo">OS</span>
          {!sideCollapsed && (
            <div className="side-brand-wrap">
              <span className="side-brand-text">OSINT Monitor</span>
              <span className="side-brand-sub">Cyber Intelligence</span>
            </div>
          )}
        </div>

        <nav className="side-nav" aria-label="Menu utama">
          {visibleNavGroups.map((group) => (
            <div key={group.label}>
              <div className="side-section-label">{group.label}</div>
              {group.items.map((item) => (
                <button
                  key={item.id}
                  className={`side-item ${view === item.id ? 'active' : ''}`}
                  title={item.label}
                  onClick={() => handleNavClick(item.id)}
                >
                  <span className="side-ico">{item.icon}</span>
                  {!sideCollapsed && <span className="side-label">{item.label}</span>}
                  {!sideCollapsed && item.id === 'situation' && issueCount > 0 && (
                    <span className="side-badge">{issueCount}</span>
                  )}
                </button>
              ))}
            </div>
          ))}
        </nav>

        <div className="side-foot">
          {fresh ? (
            <div
              className={`fresh-badge fresh-${fresh.level}`}
              title={`Terakhir dikumpulkan ${fresh.jam} WIB (${fresh.ageMin} menit lalu)`}
            >
              <span className="fresh-dot" />
              {!sideCollapsed && (
                <>
                  <span>{fresh.label}</span>
                  <span className="fresh-detail">{fresh.jam}</span>
                </>
              )}
            </div>
          ) : (
            <div className="fresh-badge fresh-mock" title="Menggunakan data simulasi (Mock)">
              <span className="fresh-dot" />
              {!sideCollapsed && <span>Mode Mock</span>}
            </div>
          )}
          <button
            className="side-collapse"
            title={sideCollapsed ? 'Buka sidebar' : 'Ciutkan sidebar'}
            onClick={() => setSideCollapsed((c) => !c)}
          >
            {sideCollapsed ? ICONS.chevronRight : ICONS.chevronLeft}
          </button>
        </div>
      </aside>

      {/* ---------- Main Column ---------- */}
      <div className="shell-main">
        <header className="shell-top">
          <div className="top-title-wrap">
            <h2 className="top-title">{TITLES[view]}</h2>
            <span className="top-sep" />
            {view === 'graph' && graphMode === 'network' && situation.issues.length > 0 ? (
              <select
                className="top-issue-select"
                aria-label="Pilih isu untuk peta jejaring"
                value={resolvedIssue || ''}
                onChange={(e) => {
                  setActiveIssue(e.target.value);
                  setRecordedIssue(null);
                  setSelectedNode(null);
                }}
              >
                {recordedIssue && !situation.issues.some((item) => item.id === recordedIssue) && (
                  <option value={recordedIssue}>{recordedIssue}</option>
                )}
                {situation.issues.map((iss) => (
                  <option key={iss.id} value={iss.id}>
                    {iss.title} ({iss.posts_24h.toLocaleString('id-ID')})
                  </option>
                ))}
              </select>
            ) : (
              context && <span className="top-context">{context}</span>
            )}
          </div>

          <div className="top-right">
            {view === 'graph' && graphMode === 'network' && (
              <button className="chip sm" type="button" onClick={() => setGraphMode('terrain')}>Kembali ke peta medan</button>
            )}
            <div className="source-segmented" role="group" aria-label="Sumber data">
              <button
                className={`seg-btn ${dataSource === 'mock' ? 'active' : ''}`}
                onClick={() => setDataSource('mock')}
              >
                <span className="dot mock" />
                Mock
              </button>
              <button
                className={`seg-btn ${dataSource === 'live' ? 'active' : ''}`}
                onClick={() => setDataSource('live')}
              >
                <span className="dot live" />
                Live API
              </button>
            </div>

            <button
              className="icon-btn"
              title={theme === 'dark' ? 'Beralih ke tema terang' : 'Beralih ke tema gelap'}
              onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
            >
              {theme === 'dark' ? ICONS.sun : ICONS.moon}
            </button>

            <div className="user-menu-wrap" ref={menuRef}>
              <button
                className={`user-pill-btn ${userMenuOpen ? 'active' : ''}`}
                title="Akun & pengaturan"
                onClick={() => setUserMenuOpen((o) => !o)}
              >
                <span className={`role-badge role-${userRole}`}>{userRole.toUpperCase()}</span>
                <span className="user-pill-name">{authUser.full_name || authUser.username}</span>
              </button>
              {userMenuOpen && (
                <div className="user-menu">
                  <div className="user-menu-note">
                    <div style={{ fontWeight: 700, fontSize: 13 }}>{authUser.full_name}</div>
                    <div className="muted small num">@{authUser.username} · {userRole}</div>
                  </div>
                  <div className="user-menu-sep" />
                  <button
                    className="user-menu-item"
                    onClick={() => {
                      setRefreshKey((k) => k + 1);
                      setUserMenuOpen(false);
                    }}
                  >
                    <span>⟳</span> Muat ulang data
                  </button>
                  {(userRole === 'superadmin' || userRole === 'admin') && (
                    <>
                      <button
                        className="user-menu-item"
                        onClick={() => {
                          setView('camps');
                          setUserMenuOpen(false);
                        }}
                      >
                        <span>⬡</span> Kelola kubu (camps.json)
                      </button>
                      <button
                        className="user-menu-item"
                        onClick={() => {
                          setView('topics');
                          setUserMenuOpen(false);
                        }}
                      >
                        <span>☰</span> Kelola topik pantauan
                      </button>
                    </>
                  )}
                  {userRole === 'superadmin' && (
                    <button
                      className="user-menu-item"
                      onClick={() => {
                        setView('users');
                        setUserMenuOpen(false);
                      }}
                    >
                      <span>👤</span> Kelola pengguna (RBAC)
                    </button>
                  )}
                  <div className="user-menu-sep" />
                  <button
                    className="user-menu-item"
                    style={{ color: 'var(--kontra-text)' }}
                    onClick={handleLogout}
                  >
                    <span>⏻</span> Keluar (Logout)
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        {liveError && dataSource === 'live' && (
          <div className="error-banner" role="alert">
            <span>
              Gagal terhubung ke Live API ({liveError}). Pastikan backend berjalan di port 8000.
            </span>
            <div style={{ display: 'flex', gap: 8 }}>
              <button className="chip sm" onClick={() => setRefreshKey((k) => k + 1)}>
                Coba lagi
              </button>
              <button className="chip sm" onClick={() => setDataSource('mock')}>
                Pakai Mock
              </button>
            </div>
          </div>
        )}

        <main className="shell-content">
          {view === 'situation' ? (
            <SituationPanel
              situation={situation}
              dataSource={dataSource}
              hours={situationHours}
              onHoursChange={setSituationHours}
              trends={trends}
              onTopicAdded={() => setRefreshKey((k) => k + 1)}
              onOpenIssue={openIssue}
              onOpenIssueProfile={openIssueProfile}
              canConfigure={userRole !== 'analyst'}
            />
          ) : view === 'accounts' ? (
            <AccountsDirectory
              dataSource={dataSource}
              key={`${dataSource}-${profileEntry.issue}-${profileEntry.account}`}
              initialIssue={profileEntry.issue}
              initialAccountId={profileEntry.account}
              initialPostFilter={profileEntry.postFilter}
              onOpenRecordedGraph={(issue) => openIssue(issue, true)}
              canConfigure={userRole !== 'analyst'}
              onDataMutated={() => setRefreshKey((k) => k + 1)}
            />
          ) : view === 'buzzer' ? (
            <BuzzerMap
              dataSource={dataSource}
              colorMode={colorMode}
              onColorMode={setColorMode}
              onOpenIssueActor={openIssueProfile}
              onSwitchToLive={() => setDataSource('live')}
              onOpenCombined={() => {
                openIssue('__all__');
              }}
            />
          ) : view === 'topics' ? (
            <TopicsManager
              dataSource={dataSource}
              onSwitchToLive={() => setDataSource('live')}
            />
          ) : view === 'camps' ? (
            <CampsManager
              dataSource={dataSource}
              onSwitchToLive={() => setDataSource('live')}
            />
          ) : view === 'users' && userRole === 'superadmin' ? (
            <UsersManager
              dataSource={dataSource}
              currentUser={authUser}
              onSwitchToLive={() => setDataSource('live')}
            />
          ) : graphMode === 'terrain' ? (
            <IssueTerrain
              key={`${dataSource}-${activeIssue}`}
              dataSource={dataSource}
              situation={situation}
              initialIssue={activeIssue}
              refreshKey={refreshKey}
              onOpenNetwork={(issue) => openIssue(issue, true)}
              onOpenProfile={openIssueProfile}
            />
          ) : (
            <GraphView
              issue={resolvedIssue}
              recorded={Boolean(recordedIssue) && dataSource === 'live'}
              graph={graph}
              adjacency={adjacency}
              dataSource={dataSource}
              theme={theme}
              selectedNode={selectedNode}
              onSelectNode={setSelectedNode}
              onOpenAccountDeepDive={resolvedIssue && resolvedIssue !== '__all__'
                ? (aid) => openIssueProfile(resolvedIssue, aid) : undefined}
              onBack={() => recordedIssue ? openIssueProfile(recordedIssue) : setView('situation')}
              refreshKey={refreshKey}
              onStanceChanged={onStanceChanged}
              colorMode={colorMode}
              onColorModeChange={setColorMode}
            />
          )}
        </main>
      </div>
    </div>
  );
}
