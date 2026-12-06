import React, { useEffect, useMemo, useState } from 'react';
import AccountIssueHistory from './AccountIssueHistory.jsx';
import { stanceColor, platformShort } from './GraphView.jsx';
import { MOCK_ACCOUNTS, MOCK_CAMPS } from '../mockAccounts.js';
import { CAMP_CATEGORIES, campColor, formatCampLabel, getCampCategory } from '../utils/campLabel.js';

function initials(name) {
  if (!name) return '?';
  const clean = String(name).replace(/^@/, '').trim();
  const parts = clean.split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return clean.slice(0, 2).toUpperCase();
}

function AccountAvatar({ handle, profileImage, bg, size = 36, className = 'acc-avatar' }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => { setFailed(false); }, [profileImage]);
  const src = profileImage && !failed
    ? `/api/avatar?url=${encodeURIComponent(profileImage)}`
    : null;
  return (
    <span
      className={className}
      style={{
        width: size,
        height: size,
        fontSize: size >= 44 ? 16 : 13,
        background: bg,
        border: `2px solid ${bg}`,
      }}
    >
      {src ? (
        <img
          src={src}
          alt={handle || ''}
          loading="lazy"
          className="avatar-img"
          onError={() => setFailed(true)}
        />
      ) : (
        initials(handle)
      )}
    </span>
  );
}

function fmtDate(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return d.toLocaleDateString('id-ID', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function decodeEntities(str) {
  if (!str) return '';
  return str
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'");
}

function highlightKeywords(rawText, matchedCamps) {
  const text = decodeEntities(rawText);
  if (!text) return '';
  const allKws = [];
  for (const mc of matchedCamps || []) {
    for (const kw of mc.keywords || []) {
      if (kw && !kw.startsWith('@') && !allKws.includes(kw)) allKws.push(kw);
    }
  }
  if (!allKws.length) return text;
  const escaped = allKws
    .sort((a, b) => b.length - a.length)
    .map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  // Batas kata ketat agar "PAN" tidak menyorot "la[pan]gan"
  const re = new RegExp(`(?<![\\w])(${escaped.join('|')})(?![\\w])`, 'gi');
  const exactCheck = new RegExp(`^(?:${escaped.join('|')})$`, 'i');
  const parts = text.split(re);
  return parts.map((part, i) =>
    exactCheck.test(part) ? <mark key={i} className="kw-mark">{part}</mark> : part,
  );
}

const ROLE_LABELS = {
  engagement: 'Engagement tertinggi',
  originators: 'Sumber viral (di-RT)',
  early: 'Paling awal terpantau',
  amplifiers: 'Pengangkat isu',
  original: 'Unggahan asli tertinggi',
  opinion: 'Sikap dari konten',
};

const SIGNAL_LABELS = { membela: 'dukungan', menyerang: 'kritik', campuran: 'campuran' };

const POST_KIND_LABELS = {
  original: 'Unggahan asli',
  quote: 'Kutipan',
  repost: 'Repost',
  reply: 'Balasan',
  unknown: 'Tipe belum diketahui',
};

function mockPostKind(post) {
  const type = String(post.post_type || '').toLowerCase().trim();
  if (['quote', 'quoted', 'quote_tweet'].includes(type)) return 'quote';
  if (['reply', 'comment'].includes(type)) return 'reply';
  if (['retweet', 'repost', 'reshare'].includes(type) || /^\s*RT @/i.test(post.content_text || '')) return 'repost';
  if (['post', 'tweet', 'video', 'photo', 'image', 'carousel', 'externalurl', 'mediacontainermediaset'].includes(type)) return 'original';
  return 'unknown';
}

function activityLabel(activity) {
  const kinds = Object.keys(POST_KIND_LABELS).filter((kind) => activity?.[kind]?.posts);
  if (kinds.length === 1 && kinds[0] === 'repost') return 'Hanya repost';
  return kinds.length === 1 ? POST_KIND_LABELS[kinds[0]] : 'Aktivitas campuran';
}

const numberLabel = (value) => Math.round(value || 0).toLocaleString('id-ID');

function accountTitle(account) {
  if (account.public_handle) return `@${account.public_handle}`;
  if (account.has_name != null) return account.label;
  return account.handle && /\p{L}/u.test(account.handle) ? `@${account.handle}` : 'Nama akun belum tersedia';
}

function targetName(label) {
  return label?.replace(/^indikasi (?:pengikut|pendukung|afiliasi (?:ke|dengan))\s+/i, '');
}

export default function AccountsDirectory({
  dataSource, initialIssue, initialAccountId, initialPostFilter, onDataMutated, onOpenRecordedGraph, canConfigure,
}) {
  const [search, setSearch] = useState('');
  const [includeUnnamed, setIncludeUnnamed] = useState(false);
  const [hideMedia, setHideMedia] = useState(true);
  const [campFilter, setCampFilter] = useState('all');
  const [platformFilter, setPlatformFilter] = useState('');
  const [amplifierOffset, setAmplifierOffset] = useState(0);
  const [signalOffset, setSignalOffset] = useState(0);
  const [amplifierKind, setAmplifierKind] = useState('');
  const [role, setRole] = useState(initialAccountId ? 'all' : 'engagement');
  const [issue, setIssue] = useState(initialIssue || (initialAccountId ? '__all__' : ''));
  const [topics, setTopics] = useState([]);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const [selectedId, setSelectedId] = useState(initialAccountId || null);
  const [issueFocus, setIssueFocus] = useState(null);
  const [detailTab, setDetailTab] = useState('posts');
  const [postFilter, setPostFilter] = useState(initialPostFilter || 'all');
  const [kindFilter, setKindFilter] = useState('');
  const [postsData, setPostsData] = useState(null);
  const [postsLoading, setPostsLoading] = useState(false);
  const [postsError, setPostsError] = useState(null);
  const [dossierData, setDossierData] = useState(null);

  const [assignCampId, setAssignCampId] = useState('');
  const [assignNote, setAssignNote] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [actionMsg, setActionMsg] = useState(null);
  const [recomputeBusy, setRecomputeBusy] = useState(false);
  const [mockAccountsState, setMockAccountsState] = useState(MOCK_ACCOUNTS);
  const [reloadTick, setReloadTick] = useState(0);
  const [retrieved, setRetrieved] = useState([]);
  useEffect(() => {
    if (dataSource !== 'live') return;
    let current = true;
    fetch('/api/retrieved_support').then(r => {
      if (!r.ok) throw new Error(String(r.status));
      return r.json();
    }).then(rows => { if (current) setRetrieved(rows); })
      .catch(() => { if (current) setRetrieved(null); });
    return () => { current = false; };
  }, [dataSource, reloadTick]);

  useEffect(() => {
    let cancelled = false;
    if (dataSource !== 'live') {
      const names = [...new Set(MOCK_ACCOUNTS.flatMap((a) => (a.posts || []).map((p) => p.issue_name)))].filter(Boolean);
      setTopics(names.map((name) => ({ name, posts_collected: 1 })));
      setIssue((current) => names.includes(current) ? current : names[0] || '');
      return;
    }
    setError(null);
    fetch('/api/topics?include_engagement=1')
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then(({ topics: items }) => {
        if (cancelled) return;
        const ranked = [...items].sort((a, b) =>
          b.engagement_24h - a.engagement_24h || b.posts_collected - a.posts_collected,
        );
        setTopics(ranked);
        setIssue((current) => {
          if (current === '__all__') return '__all__';
          return ranked.some((t) => t.name === current) ? current : ranked[0]?.name || '__all__';
        });
      })
      .catch((e) => { if (!cancelled) setError(String(e)); });
    return () => { cancelled = true; };
  }, [dataSource, reloadTick]);

  const isGlobalIssue = issue === '__all__';
  const selectedTopic = topics.find((topic) => topic.name === issue);
  const issueReady = isGlobalIssue || Boolean(selectedTopic);
  const showContentSignals = role === 'opinion';
  useEffect(() => {
    if (dataSource !== 'live' || !issueReady) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    if (isGlobalIssue) {
      const gp = new URLSearchParams({ limit: '80' });
      if (search.trim()) gp.set('q', search.trim());
      if (platformFilter) gp.set('platform', platformFilter);
      Promise.all([
        fetch(`/api/actor_map?${gp}`).then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); }),
        initialAccountId
          ? fetch(`/api/accounts/${encodeURIComponent(initialAccountId)}/dossier`).then((r) => (r.ok ? r.json() : null)).catch(() => null)
          : Promise.resolve(null),
      ])
        .then(([am, focusDos]) => {
          if (cancelled) return;
          const mapped = (am.actors || []).map((a, idx) => ({
            id: a.id,
            handle: a.public_handle || a.label,
            display_name: a.label,
            label: a.label,
            public_handle: a.public_handle,
            has_name: true,
            platform: a.platform,
            profile_image: a.profile_image,
            tier: a.tier,
            posts_count: (a.own_posts || 0) + (a.profile_posts || 0),
            engagement_total: a.engagement || 0,
            reposts: a.rt_out || 0,
            shares: a.rt_in || 0,
            first_seen: null,
            last_seen: null,
            camp: a.camp || null,
            camps: a.assignments || [],
            issue_activity: a.issue_activity,
            stance_pole: a.stance_pole,
            roles: {
              engagement: idx + 1,
              ...(a.role === 'originator' ? { originators: idx + 1 } : {}),
              ...(a.role === 'amplifier' ? { amplifiers: idx + 1 } : {}),
              ...(a.own_posts > 0 ? { original: idx + 1 } : {}),
            },
            activity: {
              original: { posts: (a.own_posts || 0) + (a.profile_posts || 0), engagement: a.engagement || 0 },
              quote: { posts: 0, engagement: 0 },
              repost: { posts: a.rt_out || 0, engagement: 0 },
              reply: { posts: 0, engagement: 0 },
              unknown: { posts: 0, engagement: 0 },
            },
            content_signals: [
              ...(a.supports || []).map((s) => ({ target: s.camp, direction: 'membela', posts: s.hits })),
              ...(a.attacks || []).map((at) => ({ target: at.camp, direction: 'menyerang', posts: at.hits })),
            ],
          }));
          if (focusDos && !focusDos.error && !mapped.some((x) => x.id === focusDos.id)) {
            mapped.unshift({
              id: focusDos.id,
              handle: focusDos.public_handle || focusDos.label,
              display_name: focusDos.label,
              label: focusDos.label,
              public_handle: focusDos.public_handle,
              has_name: focusDos.has_name ?? true,
              platform: focusDos.platform,
              profile_image: focusDos.profile_image,
              tier: focusDos.tier,
              posts_count: focusDos.stats?.posts_total || focusDos.posts || 0,
              engagement_total: focusDos.stats?.engagement_max || 0,
              reposts: 0,
              shares: 0,
              first_seen: focusDos.first_seen,
              last_seen: focusDos.last_seen,
              camp: focusDos.camp || null,
              camps: focusDos.camps || [],
              roles: { engagement: 1 },
              activity: {
                original: { posts: focusDos.stats?.posts_total || 0, engagement: 0 },
                quote: { posts: 0, engagement: 0 },
                repost: { posts: 0, engagement: 0 },
                reply: { posts: 0, engagement: 0 },
                unknown: { posts: 0, engagement: 0 },
              },
              content_signals: [],
            });
          }
          setResult({
            issue: { id: 0, name: '__all__' },
            accounts: mapped,
            originators: mapped.filter((x) => x.shares > 0),
            camps: am.camps || [],
            rankings: {},
          });
        })
        .catch((e) => { if (!cancelled) setError(String(e)); })
        .finally(() => { if (!cancelled) setLoading(false); });
      return () => { cancelled = true; };
    }
    const params = new URLSearchParams({ issue, amplifier_offset: String(amplifierOffset) });
    if (amplifierKind) params.set('amplifier_kind', amplifierKind);
    if (hideMedia) params.set('hide_media', '1');
    if (showContentSignals) {
      params.set('include_signals', '1');
      params.set('limit', '20');
      params.set('signal_offset', String(signalOffset));
    }
    if (!includeUnnamed) params.set('named_only', '1');
    const focus = issueFocus?.issue === issue ? issueFocus.account : initialIssue === issue ? initialAccountId : null;
    if (focus) params.set('focus', focus);
    fetch(`/api/issue_participants?${params}`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((data) => { if (!cancelled) setResult(data); })
      .catch((e) => { if (!cancelled) setError(String(e)); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [dataSource, issue, isGlobalIssue, issueReady, initialAccountId, initialIssue, issueFocus, reloadTick, amplifierOffset, amplifierKind, includeUnnamed, hideMedia, showContentSignals, signalOffset, search, platformFilter]);

  const mockResult = useMemo(() => {
    if (dataSource === 'live') return null;
    const participants = mockAccountsState.flatMap((account) => {
      const posts = (account.posts || []).filter((p) => p.issue_name === issue)
        .map((post) => ({ ...post, kind: mockPostKind(post) }));
      if (!posts.length) return [];
      const dates = posts.map((p) => p.created_at).filter(Boolean).sort();
      const activity = Object.fromEntries(Object.keys(POST_KIND_LABELS).map((kind) => [kind, { posts: 0, engagement: 0 }]));
      for (const post of posts) {
        activity[post.kind].posts++;
        activity[post.kind].engagement += post.engagement || 0;
      }
      return [{
        ...account, posts, posts_count: posts.length, first_seen: dates[0], last_seen: dates.at(-1),
        engagement_total: posts.reduce((total, p) => total + (p.engagement || 0), 0),
        shares: posts.reduce((total, p) => total + (p.shares || 0), 0),
        reposts: activity.repost.posts + activity.quote.posts,
        first_original_at: posts.filter((post) => post.kind === 'original')
          .map((post) => post.created_at).filter(Boolean).sort()[0],
        activity, roles: {},
      }];
    });
    const place = (key, rows) => rows.forEach((account, index) => { account.roles[key] = index + 1; });
    place('early', participants.filter((a) => a.first_seen).sort((a, b) => a.first_seen.localeCompare(b.first_seen)).slice(0, 5));
    place('engagement', participants.filter((a) => a.engagement_total > 0).sort((a, b) => b.engagement_total - a.engagement_total).slice(0, 10));
    const amplifiers = participants.filter((a) => {
      if (amplifierKind === 'original' && !a.activity.original.posts) return false;
      if (amplifierKind === 'repost_only' && a.activity.repost.posts !== a.posts_count) return false;
      return a.reposts + a.shares > 0 || a.engagement_total > 0;
    }).sort((a, b) => (b.reposts + b.shares) - (a.reposts + a.shares) || b.engagement_total - a.engagement_total);
    amplifiers.slice(amplifierOffset, amplifierOffset + 10)
      .forEach((account, index) => { account.roles.amplifiers = amplifierOffset + index + 1; });
    place('original', participants.filter((a) => a.activity.original.posts)
      .sort((a, b) => b.activity.original.engagement - a.activity.original.engagement).slice(0, 10));
    return {
      camps: MOCK_CAMPS, accounts: participants.filter((a) => Object.keys(a.roles).length),
      amplifiers_page: { offset: amplifierOffset, limit: 10, has_next: amplifiers.length > amplifierOffset + 10 },
    };
  }, [dataSource, issue, mockAccountsState, amplifierOffset, amplifierKind]);

  const current = dataSource === 'live' ? (result?.issue.name === issue ? result : null) : mockResult;
  const camps = current?.camps || [];
  const campsById = useMemo(() => Object.fromEntries(camps.map((c) => {
    const cat = getCampCategory(c);
    return [c.id, { ...c, label: formatCampLabel(c), category: cat, color: cat.color }];
  })), [current]);

  const campsByCategory = useMemo(() => {
    const grouped = Object.fromEntries(CAMP_CATEGORIES.map((cat) => [cat.id, []]));
    for (const c of camps) grouped[getCampCategory(c).id].push(c);
    return grouped;
  }, [current]);

  const accounts = useMemo(() => {
    const q = search.trim().toLowerCase();
    const baseList = role === 'originators' && !isGlobalIssue && current?.originators?.length
      ? current.originators.map((orig, idx) => {
          const full = (current.accounts || []).find((x) => x.id === orig.id);
          return full
            ? { ...full, roles: { ...full.roles, originators: idx + 1 }, rt_in: orig.rt_in, mention_in: orig.mention_in }
            : {
                ...orig,
                posts_count: 0,
                engagement_total: orig.rt_in || 0,
                reposts: 0,
                shares: orig.rt_in || 0,
                camps: [],
                camp: null,
                roles: { originators: idx + 1 },
                activity: Object.fromEntries(Object.keys(POST_KIND_LABELS).map((k) => [k, { posts: 0, engagement: 0 }])),
                content_signals: [],
              };
        })
      : (current?.accounts || []);
    return baseList.filter((a) => {
      if (role !== 'all' && !a.roles?.[role]) return false;
      if (q && ![a.handle, a.display_name, a.label].some((value) => value?.toLowerCase().includes(q))) return false;
      if (platformFilter && a.platform !== platformFilter) return false;
      if (campFilter === 'unassigned') return !(a.camps || []).length;
      if (campFilter.startsWith('cat:')) return (a.camps || []).some((c) => campsById[c.camp]?.category.id === campFilter.slice(4));
      return campFilter === 'all' || (a.camps || []).some((c) => c.camp === campFilter);
    }).sort((a, b) => role === 'all' ? b.engagement_total - a.engagement_total : (a.roles?.[role] || 999) - (b.roles?.[role] || 999));
  }, [current, role, isGlobalIssue, search, platformFilter, campFilter, campsById]);

  const selectedAccount = accounts.find((a) => a.id === selectedId) || accounts[0] || null;

  // Sync assign dropdown default
  useEffect(() => {
    if (!selectedAccount) return;
    const suggested = selectedAccount.camp || '';
    setAssignCampId(suggested);
    setAssignNote('');
    setActionMsg(null);
  }, [selectedAccount?.id, selectedAccount?.camp]);

  // Fetch posts & dossier for selected account
  useEffect(() => {
    setPostsData(null);
    setDossierData(null);
    setPostsError(null);
    setPostsLoading(false);
    if (!selectedAccount) return;

    if (dataSource !== 'live') {
      const rawPosts = selectedAccount.posts || [];
      const filteredPosts = rawPosts.filter((p) => {
        if (kindFilter && p.kind !== kindFilter) return false;
        if (postFilter === 'camp') return (p.matched_camps || []).length > 0;
        if (postFilter === 'positive') return p.sentiment === 'positive';
        if (postFilter === 'negative') return p.sentiment === 'negative';
        return true;
      });
      const byCamp = {};
      const byIssue = {};
      let matchedPosts = 0;
      for (const p of rawPosts) {
        if (p.issue_name) byIssue[p.issue_name] = (byIssue[p.issue_name] || 0) + 1;
        if ((p.matched_camps || []).length > 0) matchedPosts++;
        for (const mc of p.matched_camps || []) {
          byCamp[mc.camp_id] = byCamp[mc.camp_id] || { support: 0, attack: 0, neutral: 0, posts: 0 };
          byCamp[mc.camp_id].posts++;
          if (mc.direction === 'menyerang' || mc.direction === 'campuran') byCamp[mc.camp_id].attack++;
          if (mc.direction === 'membela' || mc.direction === 'campuran') byCamp[mc.camp_id].support++;
          if (mc.direction === 'menyebut') byCamp[mc.camp_id].neutral++;
        }
      }
      setPostsData({
        total: filteredPosts.length,
        summary: { total_posts: rawPosts.length, matched_posts: matchedPosts, by_camp: byCamp, by_issue: byIssue },
        posts: filteredPosts,
      });
      setDossierData(null);
      return;
    }

    let cancelled = false;
    setPostsLoading(true);
    const params = new URLSearchParams({ limit: '30', order: role === 'early' ? 'oldest' : 'engagement' });
    if (!isGlobalIssue) params.set('issue', issue);
    if (kindFilter) params.set('kind', kindFilter);
    if (postFilter === 'camp') params.set('camp_only', '1');
    if (postFilter === 'positive' || postFilter === 'negative') params.set('sentiment', postFilter);

    const read = (r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    };
    const dossierUrl = isGlobalIssue
      ? `/api/accounts/${encodeURIComponent(selectedAccount.id)}/dossier`
      : `/api/accounts/${encodeURIComponent(selectedAccount.id)}/dossier?issue=${encodeURIComponent(issue)}`;
    Promise.all([
      fetch(`/api/accounts/${encodeURIComponent(selectedAccount.id)}/posts?${params.toString()}`)
        .then(read),
      fetch(dossierUrl)
        .then(read),
    ])
      .then(([pData, dData]) => {
        if (cancelled) return;
        setPostsData(pData);
        setDossierData(dData);
      })
      .catch((e) => { if (!cancelled) setPostsError(String(e)); })
      .finally(() => { if (!cancelled) setPostsLoading(false); });

    return () => { cancelled = true; };
  }, [selectedAccount?.id, issue, role, dataSource, postFilter, kindFilter, reloadTick, mockAccountsState]);

  async function assignToCamp(e) {
    e.preventDefault();
    if (!selectedAccount || !assignCampId) return;
    setActionBusy(true);
    setActionMsg(null);
    try {
      if (dataSource !== 'live') {
        setMockAccountsState((prev) =>
          prev.map((a) => {
            if (a.id !== selectedAccount.id) return a;
            const others = a.camps.filter((c) => c.camp !== assignCampId && c.camp !== selectedAccount.camp);
            const nextCamps = [{ camp: assignCampId, score: 1.0, basis: 'manual' }, ...others];
            return { ...a, camp: assignCampId, camps: nextCamps };
          }),
        );
        setActionMsg({ ok: true, msg: `Akun ditetapkan ke "${campsById[assignCampId]?.label || assignCampId}" (simulasi Mock).` });
        return;
      }
      const r = await fetch(`/api/accounts/${encodeURIComponent(selectedAccount.id)}/camp`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ camp_id: assignCampId, replace_camp_id: selectedAccount.camp || null, score: 1.0, note: assignNote.trim() || null }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      setAssignNote('');
      setActionMsg({ ok: true, msg: `Akun berhasil dikelompokkan ke "${campsById[assignCampId]?.label || assignCampId}".` });
      setReloadTick((t) => t + 1);
      if (onDataMutated) onDataMutated();
    } catch (err) {
      setActionMsg({ ok: false, msg: `Gagal menyimpan: ${err.message || err}` });
    } finally {
      setActionBusy(false);
    }
  }

  async function removeCamp(campId) {
    if (!selectedAccount) return;
    setActionBusy(true);
    setActionMsg(null);
    try {
      if (dataSource !== 'live') {
        setMockAccountsState((prev) =>
          prev.map((a) => {
            if (a.id !== selectedAccount.id) return a;
            const nextCamps = a.camps.filter((c) => c.camp !== campId);
            return { ...a, camp: nextCamps[0]?.camp || null, camps: nextCamps };
          }),
        );
        setActionMsg({ ok: true, msg: 'Atribusi kelompok dihapus (simulasi Mock).' });
        return;
      }
      const r = await fetch(
        `/api/accounts/${encodeURIComponent(selectedAccount.id)}/camp/${encodeURIComponent(campId)}`,
        { method: 'DELETE' },
      );
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      setActionMsg({ ok: true, msg: 'Atribusi kelompok dihapus.' });
      setReloadTick((t) => t + 1);
      if (onDataMutated) onDataMutated();
    } catch (err) {
      setActionMsg({ ok: false, msg: `Gagal menghapus: ${err.message || err}` });
    } finally {
      setActionBusy(false);
    }
  }

  async function runAutoClassify() {
    if (dataSource !== 'live') {
      setActionMsg({ ok: true, msg: 'Auto-klasifikasi berjalan otomatis atas data Live API. Di mode Mock, Anda dapat menetapkan kelompok secara manual.' });
      return;
    }
    setRecomputeBusy(true);
    setActionMsg(null);
    try {
      const r = await fetch('/api/camps/recompute', { method: 'POST' });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      if (d.error) throw new Error(d.error);
      setActionMsg({
        ok: true,
        msg: `${d.history_topics?.discovered ?? 0} isu riwayat ditemukan. ${d.history_topics?.linked ?? 0} unggahan riwayat terhubung. Afiliasi politik memerlukan minimal tiga unggahan atau balasan berbeda yang mendukung pihak yang sama, dengan bukti dari setidaknya dua isu terpantau.`,
      });
      setReloadTick((t) => t + 1);
      if (onDataMutated) onDataMutated();
    } catch (err) {
      setActionMsg({ ok: false, msg: `Gagal auto-klasifikasi: ${err.message || err}` });
    } finally {
      setRecomputeBusy(false);
    }
  }

  return (
    <div className="page-scroll">
      <div className="page-inner">
        <div className="page-head">
          <div>
            <h1>Profil Keterlibatan Isu</h1>
            <p>Pilih satu isu untuk melihat akun yang paling awal terpantau, mengamplifikasi, atau menerima engagement tertinggi.</p>
          </div>
          {canConfigure && dataSource === 'live' && (
            <button className="chip" disabled={recomputeBusy} onClick={runAutoClassify}>
              {recomputeBusy ? 'Menghitung…' : 'Hitung Ulang Afiliasi'}
            </button>
          )}
        </div>

        {dataSource === 'live' && (retrieved === null
          ? <p>Gagal memuat bukti dukungan.</p>
          : <details className="dossier-card">
              <summary>Bukti dukungan berulang di seluruh rekaman · {new Set(retrieved.map(r => r.account)).size} akun</summary>
              {retrieved.map(r => <div key={r.account + r.target}>
                <strong>{r.account.split('|')[0]} · {targetName(r.target)}</strong>
                <p>{r.assignment_basis === 'computed' ? 'Indikasi afiliasi otomatis' : r.assignment_basis ? 'Afiliasi tercatat' : 'Bukti afiliasi belum cukup'}</p>
                <p>{r.support} unggahan mendukung · {r.criticism} mengkritik · {r.mixed} campuran · {r.issues} isu terhubung ke bukti dukungan</p>
                {r.quotes.map(q => <p key={q.text}><b>{q.issue_name || 'Isu belum terhubung'}</b> · “{q.text}” {q.url && /^https?:\/\//i.test(q.url) &&
                  <a href={q.url} target="_blank" rel="noopener noreferrer">Buka unggahan ↗</a>}</p>)}
              </div>)}
            </details>)}

        <div className="camp-filter-bar">
          <select
            className="top-issue-select"
            aria-label="Pilih isu untuk profil"
            value={issue}
            onChange={(e) => {
              setIssue(e.target.value);
              setIssueFocus(null);
              setSelectedId(null);
              setAmplifierOffset(0);
              setSignalOffset(0);
              setAmplifierKind('');
              setKindFilter('');
              setRole('engagement');
            }}
          >
            <option value="" disabled>Pilih isu</option>
            {dataSource === 'live' && (
              <option value="__all__">🌐 Semua Isu Politik & Riwayat Global Akun</option>
            )}
            {topics.map((topic) => <option key={topic.name} value={topic.name}>
              {topic.engagement_24h > 0 ? `${topic.name} · ${numberLabel(topic.engagement_24h)} engagement / 24 jam` : topic.name}
            </option>)}
          </select>
          {Object.entries(ROLE_LABELS).filter(([key]) => key !== 'opinion' || dataSource === 'live').map(([key, label]) => (
            <button key={key} className={`chip ${role === key ? 'active' : ''}`} onClick={() => setRole(key)}>
              {label}
            </button>
          ))}
          <button className={`chip ${role === 'all' ? 'active' : ''}`} onClick={() => setRole('all')}>
            Semua peringkat
          </button>
        </div>
        {selectedTopic?.reference && (
          <div className="camp-status">
            <p>{selectedTopic.reference.note}</p>
            {selectedTopic.reference.url && (
              <a href={selectedTopic.reference.url} target="_blank" rel="noopener noreferrer">Buka sumber ↗</a>
            )}
          </div>
        )}
        {dataSource === 'live' && selectedTopic?.posts_collected > 0 && (
          <button className="chip sm" onClick={() => onOpenRecordedGraph(issue)}>Buka graf rekaman isu</button>
        )}
        <p className="muted small">
          {showContentSignals
            ? 'Klik akun untuk membuka unggahan sumber. Dukungan, kritik, dan sikap campuran dihitung pada isu yang dipilih.'
            : 'Daftar isu diurutkan berdasarkan engagement 24 jam. Profil menghitung aktivitas sepanjang rekaman isu. Pengangkat isu diperingkat berdasarkan penerusan dan bagikan, lalu engagement.'}
        </p>

        {/* ---------- 5-Category + Specific Entity Filter Bar ---------- */}
        <div className="camp-filter-bar" style={{ alignItems: 'center' }}>
          <button
            className={`chip sm ${campFilter === 'all' ? 'active' : ''}`}
            onClick={() => setCampFilter('all')}
          >
            Semua afiliasi
          </button>
          <button
            className={`chip sm ${campFilter === 'unassigned' ? 'active' : ''}`}
            onClick={() => setCampFilter('unassigned')}
          >
            Belum Berkubu
          </button>
          {CAMP_CATEGORIES.map((cat) => (
            <button
              key={cat.id}
              className={`chip sm ${campFilter === `cat:${cat.id}` ? 'active' : ''}`}
              onClick={() => setCampFilter(`cat:${cat.id}`)}
              title={`${cat.label} — Bentuk 3D: ${cat.shape3d}`}
            >
              <span style={{ color: cat.color, fontWeight: 700 }}>{cat.symbol}</span>
              {cat.short} ({(campsByCategory[cat.id] || []).length})
            </button>
          ))}

          <select
            className="top-issue-select"
            style={{ maxWidth: 320 }}
            aria-label="Filter entitas spesifik"
            value={!['all', 'unassigned'].includes(campFilter) && !campFilter.startsWith('cat:') ? campFilter : ''}
            onChange={(e) => setCampFilter(e.target.value || 'all')}
          >
            <option value="">Filter entitas spesifik…</option>
            {CAMP_CATEGORIES.map((cat) => {
              const list = campsByCategory[cat.id] || [];
              if (!list.length) return null;
              return (
                <optgroup key={cat.id} label={`${cat.symbol} ${cat.label} (${list.length})`}>
                  {list.map((c) => (
                    <option key={c.id} value={c.id}>
                      {formatCampLabel(c)}
                    </option>
                  ))}
                </optgroup>
              );
            })}
          </select>
        </div>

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
              placeholder="Cari handle akun untuk pendalaman…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div className="sort-group">
            {dataSource === 'live' && !isGlobalIssue && (
              <>
                <label className="chk">
                  <input type="checkbox" checked={hideMedia}
                    onChange={(e) => { setHideMedia(e.target.checked); setAmplifierOffset(0); setSignalOffset(0); }} />
                  Sembunyikan media
                </label>
                <label className="chk">
                  <input type="checkbox" checked={includeUnnamed}
                    onChange={(e) => { setIncludeUnnamed(e.target.checked); setAmplifierOffset(0); setSignalOffset(0); }} />
                  Sertakan akun tanpa nama
                </label>
              </>
            )}
            {role === 'amplifiers' && (
              <select className="top-issue-select" value={amplifierKind} aria-label="Peran akun penyebar"
                onChange={(e) => { setAmplifierKind(e.target.value); setAmplifierOffset(0); setKindFilter(''); }}>
                <option value="">Semua peran penyebaran</option>
                <option value="original">Punya unggahan asli</option>
                <option value="repost_only">Hanya repost</option>
              </select>
            )}
            <select
              className="top-issue-select"
              value={platformFilter}
              onChange={(e) => setPlatformFilter(e.target.value)}
              aria-label="Filter platform"
            >
              <option value="">Semua platform</option>
              <option value="twitter">X (Twitter)</option>
              <option value="tiktok">TikTok</option>
              <option value="instagram">Instagram</option>
              <option value="facebook">Facebook</option>
              <option value="youtube">YouTube</option>
              <option value="threads">Threads</option>
            </select>

          </div>
        </div>

        {error && <div className="camp-status err">Gagal memuat direktori akun: {error}</div>}

        {/* ---------- Master-Detail Split Workspace ---------- */}
        <div className="accounts-split">
          {/* Left: Account Directory List */}
          <div className="accounts-list-panel">
            <div className="accounts-list-head">
              <span>Daftar Akun ({accounts.length})</span>
              {loading && <span className="muted small">memuat…</span>}
            </div>
            <div className="accounts-list-body">
              {accounts.length === 0 ? (
                <div className="sidebar-empty-box" style={{ margin: 14 }}>
                  Tidak ada akun yang cocok dengan filter saat ini.
                </div>
              ) : (
                accounts.map((acc) => {
                  const isSel = selectedAccount?.id === acc.id;
                  const primaryCamp = acc.camp ? campsById[acc.camp] : null;
                  return (
                    <button
                      key={acc.id}
                      className={`acc-row ${isSel ? 'active' : ''}`}
                      onClick={() => { setSelectedId(acc.id); setKindFilter(''); }}
                    >
                      <AccountAvatar
                        handle={acc.has_name === false ? '?' : acc.label || acc.handle}
                        profileImage={acc.profile_image}
                        bg={primaryCamp ? primaryCamp.color : stanceColor(acc.stance_score || 0)}
                        size={38}
                      />
                      <div className="acc-row-main">
                        <div className="acc-row-top">
                          <span className="acc-handle">{accountTitle(acc)}</span>
                          <span className="chip-mini">{platformShort(acc.platform)}</span>
                        </div>
                        <div className="acc-row-badges">
                          {primaryCamp ? (
                            <span className="acc-camp-tag" style={{ borderColor: primaryCamp.color, color: primaryCamp.color }}>
                              {primaryCamp.category.symbol} {primaryCamp.label}
                            </span>
                          ) : !showContentSignals && (
                            <span className="muted small">Belum teridentifikasi</span>
                          )}
                          {showContentSignals && (acc.content_signals || []).map((signal) => (
                            <span className="chip-mini" key={signal.target + signal.direction}>
                              {targetName(campsById[signal.target]?.label) || signal.target} · {signal.posts} {SIGNAL_LABELS[signal.direction]}
                            </span>
                          ))}
                        </div>
                        <div className="acc-row-meta muted small num">
                          {acc.rt_in ? `Di-RT ${numberLabel(acc.rt_in)}× · ` : ''}
                          {activityLabel(acc.activity)} · {acc.posts_count} post · {numberLabel(acc.engagement_total)} engagement
                        </div>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
            {role === 'amplifiers' && current?.amplifiers_page && (
              <div className="accounts-list-head" aria-label="Halaman pengangkat isu">
                <button className="chip sm" disabled={loading || !amplifierOffset}
                  onClick={() => setAmplifierOffset(Math.max(0, amplifierOffset - current.amplifiers_page.limit))}>Sebelumnya</button>
                <button className="chip sm" disabled={loading || !current.amplifiers_page.has_next}
                  onClick={() => setAmplifierOffset(amplifierOffset + current.amplifiers_page.limit)}>Berikutnya</button>
              </div>
            )}
            {showContentSignals && current?.signals_page && (current.signals_page.has_next || signalOffset > 0) && (
              <div className="accounts-list-head" aria-label="Halaman sikap dari konten">
                <button className="chip sm" disabled={loading || !signalOffset}
                  onClick={() => setSignalOffset(Math.max(0, signalOffset - current.signals_page.limit))}>Sebelumnya</button>
                <button className="chip sm" disabled={loading || !current.signals_page.has_next}
                  onClick={() => setSignalOffset(signalOffset + current.signals_page.limit)}>Berikutnya</button>
              </div>
            )}
          </div>

          {/* Right: Deep-Dive Profile & Post Track Record */}
          <div className="accounts-detail-panel">
            {!selectedAccount ? (
              <div className="center-msg">
                <div className="empty-card">
                  <h3>Pilih Akun untuk Pendalaman</h3>
                  <p>Klik salah satu akun di sebelah kiri untuk melihat kelompok, analisis kecenderungan, dan jejak postingannya.</p>
                </div>
              </div>
            ) : (
              <>
                {/* Detail Header */}
                <div className="detail-header">
                  <div className="dossier-identity">
                    <AccountAvatar
                      handle={selectedAccount.has_name === false ? '?' : selectedAccount.label || selectedAccount.handle}
                      profileImage={selectedAccount.profile_image || dossierData?.profile_image}
                      bg={selectedAccount.camp && campsById[selectedAccount.camp]
                        ? campsById[selectedAccount.camp].color
                        : stanceColor(selectedAccount.stance_score || 0)}
                      size={48}
                      className="dossier-avatar"
                    />
                    <div>
                      <div className="detail-handle">{accountTitle(selectedAccount)}</div>
                      <div className="dossier-sub">
                        {platformShort(selectedAccount.platform)}
                        {selectedAccount.tier ? ` · ${selectedAccount.tier}` : ''}
                        {' · '}{issue} · {selectedAccount.posts_count} post
                      </div>
                    </div>
                  </div>

                </div>

                {actionMsg && (
                  <div className={actionMsg.ok ? 'camp-status ok' : 'camp-status err'}>
                    {actionMsg.ok ? '✓' : '⚠'} {actionMsg.msg}
                  </div>
                )}

                <div className="dossier-metrics">
                  <div className="metric-tile">
                    <b>{fmtDate(selectedAccount.first_seen)}</b><span>Post pertama terpantau</span>
                  </div>
                  <div className="metric-tile">
                    <b>{selectedAccount.reposts} / {selectedAccount.shares.toLocaleString('id-ID')}</b>
                    <span>Repost atau kutipan dibuat / bagikan diterima</span>
                  </div>
                  <div className="metric-tile">
                    <b>{Math.round(selectedAccount.engagement_total).toLocaleString('id-ID')}</b>
                    <span>Engagement pada isu</span>
                  </div>
                </div>
                {(selectedAccount.issue_activity || dossierData?.issue_activity)?.length > 0 && <section className="dossier-card">
                  <AccountIssueHistory
                    issues={selectedAccount.issue_activity || dossierData?.issue_activity}
                    onOpen={(name) => {
                      setIssueFocus({ issue: name, account: selectedAccount.id });
                      setSelectedId(selectedAccount.id);
                      setIssue(name);
                      setRole('all');
                      setPostFilter('all');
                      setKindFilter('');
                    }}
                  />
                </section>}
                <section className="dossier-card">
                  <h4>Peran penyebaran · {activityLabel(selectedAccount.activity)}</h4>
                  <p className="muted small">Tipe unggahan mengikuti metadata platform dan penanda repost pada teks. Waktu terpantau mengikuti rekaman dashboard.</p>
                  {selectedAccount.first_original_at && (
                    <p className="muted small">Unggahan asli pertama akun ini yang terpantau {fmtDate(selectedAccount.first_original_at)}.</p>
                  )}
                  <div className="dossier-metrics">
                    {Object.entries(POST_KIND_LABELS).filter(([kind]) => kind !== 'unknown' || selectedAccount.activity?.unknown?.posts).map(([kind, label]) => {
                      const metric = selectedAccount.activity?.[kind];
                      return (
                        <button key={kind} className={`metric-tile spread-metric ${kindFilter === kind ? 'spread-metric-active' : ''}`}
                          aria-pressed={kindFilter === kind} disabled={!metric?.posts}
                          onClick={() => { setDetailTab('posts'); setKindFilter(kindFilter === kind ? '' : kind); }}>
                          <b>{numberLabel(metric?.posts)}</b>
                          <span>{label} · {numberLabel(metric?.engagement)} engagement</span>
                        </button>
                      );
                    })}
                  </div>
                </section>

                {postsError && <div className="camp-status err">Gagal memuat profil isu: {postsError}</div>}

                {Object.keys(postsData?.summary?.authored_targets || {}).length > 0 && (
                  <section className="dossier-card">
                    <h4>Pola kritik dan pembelaan</h4>
                    <p className="muted small">Dihitung per pihak dari unggahan dan balasan unik pada isu ini. Satu postingan bisa memuat kritik sekaligus dukungan.</p>
                    <ul className="lean-details">
                      {Object.entries(postsData.summary.authored_targets)
                        .sort((a, b) => b[1].mentions - a[1].mentions || a[0].localeCompare(b[0]))
                        .slice(0, 8).map(([target, counts]) => (
                          <li key={target}>
                            <span>{targetName(campsById[target]?.label) || target}</span>
                            <span className="lean-hits num">
                              {counts.mentions} unggahan menyebut · {(counts.criticism || 0) - (counts.mixed || 0)} kritik · {(counts.support || 0) - (counts.mixed || 0)} dukungan
                              {counts.mixed > 0 && ` · ${counts.mixed} campuran`}
                            </span>
                          </li>
                        ))}
                    </ul>
                  </section>
                )}

                {/* Identification & Grouping Box */}
                <div className="identify-grid">
                  {/* Current Assigned Groups + Manual Assign */}
                  <div className="identify-card">
                    <h4>Kelompok / Kubu Teridentifikasi</h4>
                    {selectedAccount.camps && selectedAccount.camps.length > 0 ? (
                      <>
                        <div className="assigned-camps-list">
                          {selectedAccount.camps.map((c) => {
                            const info = campsById[c.camp];
                            const ragEv = (c.evidence || []).find((ev) => ev && ev.type === 'rag_retrieval');
                            return (
                              <div key={c.camp} className="assigned-camp-pill">
                                <span style={{ color: info?.color || '#64748b', fontWeight: 700 }}>
                                  {info?.category?.symbol || '●'}
                                </span>
                                <strong>{info?.label || c.camp}</strong>
                                <span className="chip-mini">{info?.category?.short || 'Tokoh'}</span>
                                {ragEv && (
                                  <span
                                    className={`status-pill ${ragEv.tier === 'high' ? 'on' : 'off'}`}
                                    style={{ padding: '1px 7px', fontSize: 10 }}
                                  >
                                    {ragEv.method === 'media_pattern' ? 'Pola akun media' : 'Indikasi dari teks'}
                                  </span>
                                )}
                                <span className="muted small num">
                                  {(c.score ?? 1).toFixed(2)} · {c.basis}
                                </span>
                                <button
                                  className="pill-remove"
                                  disabled={actionBusy}
                                  onClick={() => removeCamp(c.camp)}
                                  title="Hapus dari kelompok ini"
                                >
                                  ✕
                                </button>
                              </div>
                            );
                          })}
                        </div>
                        {(() => {
                          const ragEv = (selectedAccount.camps[0]?.evidence || []).find((ev) => ev && ev.type === 'rag_retrieval');
                          if (!ragEv) return null;
                          return (
                            <div className="rag-evidence-box">
                              <div className="small muted">
                                <b>Dasar indikasi</b> · {ragEv.supporting_posts} {ragEv.method === 'media_pattern' ? 'post dianalisis' : 'unggahan pendukung berbeda'}
                                {ragEv.distinct_days ? ` di ${ragEv.distinct_days} hari berbeda` : ''}
                                {ragEv.attacking_posts > 0 && ` · ${ragEv.attacking_posts} kritik`}
                                {ragEv.mixed_posts > 0 && ` · ${ragEv.mixed_posts} campuran`}
                                {ragEv.avg_similarity != null ? ` · kemiripan vektor ${Math.round(ragEv.avg_similarity * 100)}%` : ''}
                              </div>
                              {ragEv.matched_terms?.length > 0 && (
                                <div className="chips-row">
                                  {ragEv.matched_terms.map((t, idx) => (
                                    <span key={idx} className="chip-mini">{t}</span>
                                  ))}
                                </div>
                              )}
                              {ragEv.quotes?.length > 0 && (
                                <div className="rag-quotes">
                                  {ragEv.quotes.map((q, idx) => (
                                    <div key={idx} className="rag-quote-item">
                                      “{decodeEntities(q.text)}”
                                      {/^https?:\/\//i.test(q.url || '') && (
                                        <a href={q.url} target="_blank" rel="noopener noreferrer"> Buka unggahan ↗</a>
                                      )}
                                    </div>
                                  ))}
                                </div>
                              )}
                            </div>
                          );
                        })()}
                      </>
                    ) : (
                      <div className="muted small" style={{ marginBottom: 6 }}>
                        Belum cukup bukti untuk indikasi otomatis. Collector meninjau riwayat akun yang aktif pada isu yang dipantau.
                      </div>
                    )}

                    <form className="assign-form" onSubmit={assignToCamp}>
                      <select
                        className="top-issue-select"
                        style={{ flex: 1, maxWidth: 'none' }}
                        value={assignCampId}
                        onChange={(e) => setAssignCampId(e.target.value)}
                        disabled={actionBusy}
                      >
                        <option value="" disabled>Pilih kategori / kelompok…</option>
                        {CAMP_CATEGORIES.map((cat) => {
                          const list = campsByCategory[cat.id] || [];
                          if (!list.length) return null;
                          return (
                            <optgroup key={cat.id} label={`${cat.symbol} ${cat.label}`}>
                              {list.map((c) => (
                                <option key={c.id} value={c.id}>{formatCampLabel(c)}</option>
                              ))}
                            </optgroup>
                          );
                        })}
                      </select>
                      <button className="chip primary sm" type="submit" disabled={actionBusy || !assignCampId}>
                        {actionBusy ? 'Menyimpan…' : 'Simpan Koreksi'}
                      </button>
                    </form>
                  </div>

                  {/* Automated Track Record Signal (lean_estimate) */}
                  <div className="identify-card lean-tint">
                    <h4>Sinyal Otomatis dari Postingan</h4>
                    {dossierData?.lean_estimate ? (
                      <>
                        <div className="dossier-row">
                          <span className="lean-condong">
                            {targetName(campsById[dossierData.lean_estimate.condong]?.label) || dossierData.lean_estimate.condong}
                          </span>
                          <span className={`trend-pill ${dossierData?.lean_estimate.arah === 'menyerang' ? 'up' : 'down'}`}>
                            {dossierData?.lean_estimate.arah === 'menyerang' ? '⚔ Menyerang' : '🛡 Membela'}
                          </span>
                        </div>
                        <div className="small muted">
                          Kekuatan sinyal: <b>{dossierData?.lean_estimate.kekuatan}</b> · skor{' '}
                          <span className="num">{(dossierData?.lean_estimate.skor ?? 0).toFixed(2)}</span>
                        </div>
                        {(dossierData?.lean_estimate.details || []).length > 0 && (
                          <ul className="lean-details">
                            {dossierData?.lean_estimate.details.slice(0, 3).map((d, i) => (
                              <li key={i}>
                                <span>{targetName(campsById[d.camp]?.label) || d.camp}</span>
                                <span className="lean-hits num">
                                  bela {Math.round(d.support_hits || 0)} · serang {Math.round(d.attack_hits || 0)}
                                </span>
                              </li>
                            ))}
                          </ul>
                        )}
                      </>
                    ) : (
                      <div className="muted small">
                        Ringkasan sikap memerlukan sedikitnya tiga unggahan atau balasan berbeda dengan sikap eksplisit yang searah pada isu ini.
                      </div>
                    )}
                  </div>
                </div>

                {/* Detail Tabs */}
                <div className="sidebar-tabs" style={{ position: 'static', borderRadius: 'var(--radius) var(--radius) 0 0' }}>
                  <button
                    className={`sidebar-tab ${detailTab === 'posts' ? 'active' : ''}`}
                    onClick={() => setDetailTab('posts')}
                  >
                    Jejak Postingan ({postsData?.summary?.total_posts ?? selectedAccount.posts_count})
                  </button>
                  <button
                    className={`sidebar-tab ${detailTab === 'stats' ? 'active' : ''}`}
                    onClick={() => setDetailTab('stats')}
                  >
                    Ringkasan & Profil
                  </button>
                </div>

                {detailTab === 'posts' ? (
                  <div className="track-section">
                    {/* Track Filter Bar */}
                    <div className="track-toolbar">
                      <div className="sort-group">
                        {kindFilter && (
                          <button className="chip sm active" onClick={() => setKindFilter('')}>
                            {POST_KIND_LABELS[kindFilter]} ×
                          </button>
                        )}
                        {[
                          { id: 'all', label: 'Semua Post' },
                          { id: 'camp', label: `Menyebut Kubu (${postsData?.summary?.matched_posts ?? 0})` },
                          { id: 'positive', label: 'Positif' },
                          { id: 'negative', label: 'Negatif' },
                        ].map((f) => (
                          <button
                            key={f.id}
                            className={`chip sm ${postFilter === f.id ? 'active' : ''}`}
                            onClick={() => setPostFilter(f.id)}
                          >
                            {f.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    {/* Issue distribution chips */}
                    {postsData?.summary?.by_issue && Object.keys(postsData.summary.by_issue).length > 0 && (
                      <div className="chips-row" style={{ marginBottom: 12 }}>
                        <span className="muted small" style={{ alignSelf: 'center' }}>Isu yang dibahas:</span>
                        {Object.entries(postsData.summary.by_issue).map(([iss, n]) => (
                          <span key={iss} className="chip-mini">{iss} ({n})</span>
                        ))}
                      </div>
                    )}

                    {/* Post Cards List */}
                    {postsLoading ? (
                      <div className="center-msg" style={{ minHeight: 160 }}>
                        <div className="spinner" />
                        <span>Memuat jejak postingan…</span>
                      </div>
                    ) : !postsData || postsData.posts.length === 0 ? (
                      <div className="sidebar-empty-box">
                        Tidak ada postingan untuk filter ini.
                      </div>
                    ) : (
                      <div className="post-track-list">
                        {postsData.posts.map((p) => (
                          <article key={p.id} className="post-track-card">
                            <div className="post-track-meta">
                              <span className="num small muted">{fmtDate(p.created_at)}</span>
                              <span className="chip-mini">{platformShort(p.platform)}</span>
                              <span className="chip-mini">{p.kind === 'reconstructed' ? 'Rekonstruksi dari repost' : POST_KIND_LABELS[p.kind]}</span>
                              {p.rt_captured > 0 && (
                                <span className="status-pill on">🔥 Sumber Viral · Di-RT {p.rt_captured}×</span>
                              )}
                              {(p.post_type === 'reply' || p.post_type === 'comment') && (
                                <span className="chip-mini">
                                  ↩ Reply{p.reply_targets?.length ? ` ke @${p.reply_targets[0]}` : ''}
                                </span>
                              )}
                              {p.issue_name && <span className="chip-mini">{p.issue_name}</span>}
                              {p.sentiment && (
                                <span
                                  className={`status-pill ${
                                    p.sentiment === 'positive' ? 'on' : p.sentiment === 'negative' ? 'neg-pill' : 'off'
                                  }`}
                                >
                                  {p.sentiment}
                                </span>
                              )}
                            </div>

                            <p className="post-track-text">
                              {highlightKeywords(p.content_text, p.matched_camps)}
                            </p>

                            {p.matched_camps && p.matched_camps.length > 0 && (
                              <div className="chips-row">
                                {p.matched_camps.map((mc) => {
                                  const resolved = campsById[mc.camp_id];
                                  const color = resolved?.color || campColor(mc.hue_index ?? 0);
                                  const sym = resolved?.category?.symbol || '●';
                                  return (
                                    <span
                                      key={mc.camp_id}
                                      className="post-camp-badge"
                                      style={{ borderColor: color }}
                                    >
                                      <span style={{ color, fontWeight: 700 }}>{sym}</span>
                                      {mc.direction === 'menyerang'
                                        ? '⚔ Menyerang'
                                        : mc.direction === 'membela'
                                          ? '🛡 Mendukung'
                                          : mc.direction === 'campuran'
                                            ? 'Kritik dan dukungan'
                                            : '💬 Menyebut'}{' '}
                                      {targetName(resolved?.label || formatCampLabel(mc))}
                                    </span>
                                  );
                                })}
                              </div>
                            )}

                            <div className="post-track-foot">
                              <span className="muted small num">
                                Eng {Math.round(p.engagement || 0).toLocaleString('id-ID')}
                                {' · '}♥ {p.likes || 0} · 💬 {p.comments || 0} · ↻ {p.shares || 0}
                              </span>
                              {p.url && (
                                <a
                                  href={p.url}
                                  target="_blank"
                                  rel="noreferrer noopener"
                                  className="stmt-meta"
                                  style={{ textDecoration: 'none' }}
                                >
                                  Buka postingan asli ↗
                                </a>
                              )}
                            </div>
                          </article>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="track-section">
                    <div className="dossier-metrics" style={{ marginBottom: 14 }}>
                      <div className="metric-tile">
                        <b>{selectedAccount.posts_count}</b>
                        <span>Total Post pada Isu</span>
                      </div>
                      <div className="metric-tile">
                        <b>{Math.round(selectedAccount.engagement_total || 0).toLocaleString('id-ID')}</b>
                        <span>Total Engagement</span>
                      </div>
                      <div className="metric-tile">
                        <b>{dossierData?.stance_score != null ? Number(dossierData.stance_score).toFixed(2) : '—'}</b>
                        <span>{dossierData?.stance_scope === 'global' ? 'Skor sikap akun' : 'Skor sikap pada isu'}</span>
                      </div>
                      <div className="metric-tile">
                        <b>{postsData?.summary?.matched_posts ?? 0}</b>
                        <span>Post Menyebut Kubu</span>
                      </div>
                    </div>

                    {dossierData?.stats?.top_hashtags?.length > 0 && (
                      <div className="dossier-card" style={{ marginBottom: 12 }}>
                        <h4>Hashtag Paling Sering Dipakai</h4>
                        <div className="chips-row">
                          {dossierData.stats.top_hashtags.map((tag, i) => (
                            <span key={i} className="chip-mini">#{Array.isArray(tag) ? tag[0] : tag}</span>
                          ))}
                        </div>
                      </div>
                    )}


                  </div>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
