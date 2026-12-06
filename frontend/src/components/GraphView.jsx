import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ForceGraph3D from 'react-force-graph-3d';
import * as THREE from 'three';
import SpriteText from 'three-spritetext';
import Dossier from './Dossier.jsx';
import Timeline from './Timeline.jsx';
import { TIME_RANGE, DAY_MS } from '../mockGraph.js';
import { CAMP_CATEGORIES, formatCampLabel, getCampCategory } from '../utils/campLabel.js';

const STANCE_COLORS = [
  { min: 0.15, color: '#16a34a', label: 'Pro pemerintah' },
  { min: -0.15, color: '#dc2626', label: 'Kontra pemerintah' },
  { min: -Infinity, color: '#64748b', label: 'Netral' },
];
const EDGE_COLORS = {
  rt: '#ea580c',
  mention: '#ca8a04',
  reply: '#9333ea',
  cooccur: '#94a3b8',
};
const PLATFORMS = [
  { id: 'twitter', short: 'X' },
  { id: 'threads', short: 'Threads' },
  { id: 'instagram', short: 'IG' },
  { id: 'facebook', short: 'FB' },
  { id: 'tiktok', short: 'TikTok' },
  { id: 'youtube', short: 'YT' },
];
export const platformShort = (p) => (PLATFORMS.find((x) => x.id === p) || {}).short || p;
const AVATAR_LOD = 380;
const AVATAR_MAX_CONCURRENT = 6;
const ROTATE_PERIOD_S = 75;
const CAMP_PALETTE = ['#E69F00', '#56B4E9', '#0072B2', '#CC79A7', '#8C6D31', '#6B8E9F', '#B8860B', '#7048a8'];

export function stanceColor(score) {
  return STANCE_COLORS.find((s) => score >= s.min).color;
}

let _circleMask = null;
function circleMaskTex() {
  if (!_circleMask) {
    const c = document.createElement('canvas');
    c.width = c.height = 128;
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, 128, 128);
    ctx.fillStyle = '#fff';
    ctx.beginPath();
    ctx.arc(64, 64, 60, 0, Math.PI * 2);
    ctx.fill();
    _circleMask = new THREE.CanvasTexture(c);
  }
  return _circleMask;
}

const _ringCache = new Map();
function ringTex(color) {
  if (_ringCache.has(color)) return _ringCache.get(color);
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const ctx = c.getContext('2d');
  ctx.strokeStyle = color;
  ctx.lineWidth = 4;
  ctx.shadowColor = color;
  ctx.shadowBlur = 10;
  ctx.beginPath();
  ctx.arc(64, 64, 50, 0, Math.PI * 2);
  ctx.stroke();
  const t = new THREE.CanvasTexture(c);
  _ringCache.set(color, t);
  return t;
}

const _avatarLoader = new THREE.TextureLoader();
_avatarLoader.setCrossOrigin('anonymous');
let _avatarInFlight = 0;
const _avatarTex = new Map();
const _avatarFailed = new Set();

function applyAvatarTex(reg, tex) {
  reg.mat.map = tex;
  reg.mat.alphaMap = circleMaskTex();
  reg.mat.needsUpdate = true;
}

// ---------- Kartu Hologram 3D Komandan / KOL (High-DPI, Besar & Mudah Dibaca) ----------
const _holoCache = new Map();
function makeHologramCardTex({
  handle, platform, role, groupLabel, accent, stanceText, stanceCol, degree, issuesCount, isDark,
}) {
  const key = `${handle}|${platform}|${role}|${groupLabel}|${accent}|${stanceText}|${degree}|${issuesCount}|${isDark}`;
  if (_holoCache.has(key)) return _holoCache.get(key);

  const W = 720;
  const H = 340;
  const c = document.createElement('canvas');
  c.width = W;
  c.height = H;
  const ctx = c.getContext('2d');

  const bg = isDark ? 'rgba(8, 15, 32, 0.92)' : 'rgba(255, 255, 255, 0.96)';
  const textMain = isDark ? '#f8fafc' : '#0f172a';
  const textSub = isDark ? '#cbd5e1' : '#475569';
  const scanCol = isDark ? 'rgba(56, 189, 248, 0.055)' : 'rgba(37, 99, 235, 0.04)';

  const pad = 14;
  const r = 24;
  ctx.beginPath();
  ctx.moveTo(pad + r, pad);
  ctx.arcTo(W - pad, pad, W - pad, H - pad, r);
  ctx.arcTo(W - pad, H - pad, pad, H - pad, r);
  ctx.arcTo(pad, H - pad, pad, pad, r);
  ctx.arcTo(pad, pad, W - pad, pad, r);
  ctx.closePath();

  ctx.save();
  ctx.shadowColor = accent;
  ctx.shadowBlur = isDark ? 24 : 14;
  ctx.fillStyle = bg;
  ctx.fill();
  ctx.restore();

  // Scanlines halus & header gradient
  ctx.save();
  ctx.clip();
  ctx.fillStyle = scanCol;
  for (let y = pad + 4; y < H - pad; y += 7) {
    ctx.fillRect(pad, y, W - pad * 2, 2);
  }
  const grad = ctx.createLinearGradient(pad, pad, W - pad, pad);
  grad.addColorStop(0, accent);
  grad.addColorStop(1, 'transparent');
  ctx.fillStyle = grad;
  ctx.globalAlpha = 0.26;
  ctx.fillRect(pad, pad, W - pad * 2, 64);
  ctx.restore();

  // Border utama
  ctx.strokeStyle = accent;
  ctx.lineWidth = 3.5;
  ctx.stroke();

  // Siku hologram di 4 sudut
  ctx.strokeStyle = accent;
  ctx.lineWidth = 7;
  const b = 30;
  const drawCorner = (x, y, dx, dy) => {
    ctx.beginPath();
    ctx.moveTo(x, y + dy * b);
    ctx.lineTo(x, y);
    ctx.lineTo(x + dx * b, y);
    ctx.stroke();
  };
  drawCorner(pad, pad, 1, 1);
  drawCorner(W - pad, pad, -1, 1);
  drawCorner(pad, H - pad, 1, -1);
  drawCorner(W - pad, H - pad, -1, -1);

  // Header badge: ★ KOMANDAN / KOL
  ctx.fillStyle = accent;
  ctx.font = '800 24px Inter, -apple-system, sans-serif';
  ctx.fillText(`★ ${role}`, 38, 56);

  // Platform pill kanan atas
  const platText = String(platform || 'X').toUpperCase();
  ctx.font = '700 21px "JetBrains Mono", monospace';
  const pw = ctx.measureText(platText).width + 28;
  ctx.fillStyle = isDark ? 'rgba(255,255,255,0.12)' : 'rgba(15,23,42,0.08)';
  ctx.fillRect(W - 38 - pw, 29, pw, 36);
  ctx.fillStyle = textMain;
  ctx.fillText(platText, W - 38 - pw + 14, 54);

  // Avatar monogram lingkaran di kiri
  const cx = 74;
  const cy = 142;
  const ar = 36;
  ctx.beginPath();
  ctx.arc(cx, cy, ar, 0, Math.PI * 2);
  ctx.fillStyle = accent;
  ctx.fill();
  ctx.fillStyle = '#ffffff';
  ctx.font = '800 28px Inter, -apple-system, sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const init = String(handle || '?').replace(/^@/, '').slice(0, 2).toUpperCase();
  ctx.fillText(init, cx, cy + 1);
  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';

  // Handle akun (sangat besar & tajam)
  const cleanHandle = handle.startsWith('@') ? handle : `@${handle}`;
  const dispHandle = cleanHandle.length > 20 ? cleanHandle.slice(0, 19) + '…' : cleanHandle;
  ctx.fillStyle = textMain;
  ctx.font = '800 44px Inter, -apple-system, sans-serif';
  ctx.fillText(dispHandle, 128, 140);

  // Kelompok / Indikasi
  const dispGroup = groupLabel.length > 38 ? groupLabel.slice(0, 37) + '…' : groupLabel;
  ctx.fillStyle = textSub;
  ctx.font = '600 24px Inter, -apple-system, sans-serif';
  ctx.fillText(dispGroup, 128, 178);

  // Garis pemisah bawah
  ctx.strokeStyle = isDark ? 'rgba(148, 163, 184, 0.28)' : 'rgba(15, 23, 42, 0.14)';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(38, 210);
  ctx.lineTo(W - 38, 210);
  ctx.stroke();

  // 3 metrik telemetri besar di bawah
  ctx.font = '700 18px Inter, sans-serif';
  ctx.fillStyle = textSub;
  ctx.fillText('KONEKSI (DEGREE)', 38, 246);
  ctx.fillText('ARAH STANCE', 275, 246);
  ctx.fillText('LINTAS ISU', 515, 246);

  ctx.font = '800 34px "JetBrains Mono", monospace';
  ctx.fillStyle = textMain;
  ctx.fillText(String(degree ?? 0), 38, 294);

  ctx.fillStyle = stanceCol;
  ctx.fillText(stanceText, 275, 294);

  ctx.fillStyle = textMain;
  ctx.fillText(`${issuesCount || 1} isu`, 515, 294);

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  if (_holoCache.size >= 24) {
    const oldestKey = _holoCache.keys().next().value;
    const oldTex = _holoCache.get(oldestKey);
    if (oldTex && oldTex.dispose) oldTex.dispose();
    _holoCache.delete(oldestKey);
  }
  _holoCache.set(key, tex);
  return tex;
}

export default function GraphView({
  issue, graph, adjacency, dataSource, theme = 'light', recorded = false,
  selectedNode, onSelectNode, onOpenAccountDeepDive, onBack, refreshKey, onStanceChanged,
  colorMode, onColorModeChange,
}) {
  const fgRef = useRef(null);
  const canvasWrapRef = useRef(null);
  const hoverCardRef = useRef(null);

  const [hoverNode, setHoverNode] = useState(null);
  const [day, setDay] = useState(7);
  const [showLabels, setShowLabels] = useState(true);
  const [showHolograms, setShowHolograms] = useState(true);
  const [includeSeeds, setIncludeSeeds] = useState(true);
  const [canvasSize, setCanvasSize] = useState({ w: 800, h: 600 });
  const [autoRotate, setAutoRotate] = useState(true);
  const [camps, setCamps] = useState([]);
  const [sideTab, setSideTab] = useState('dossier'); // 'dossier' | 'controls'
  const [nodeSearch, setNodeSearch] = useState('');
  const initialFitDone = useRef(false);

  useEffect(() => { window.__fg = () => fgRef.current; }, []);
  useEffect(() => { window.__avatars = () => avatarReg.current; }, []);

  // Reset initialFitDone saat dataset/isu berganti agar zoomToFit jalan sekali per graf
  useEffect(() => {
    initialFitDone.current = false;
  }, [issue, dataSource]);

  // Automatically focus Dossier tab when user selects a node
  useEffect(() => {
    if (selectedNode) setSideTab('dossier');
  }, [selectedNode?.id]);

  const lastInteract = useRef(Date.now());
  const labelReg = useRef(new Map());
  const avatarReg = useRef(new Map());
  const avatarQueue = useRef([]);

  const isDark = theme === 'dark';
  const graphBg = isDark ? '#0b1120' : '#f1f5f9';

  function bumpInteraction() {
    lastInteract.current = Date.now();
  }
  const handleHover = useCallback((n) => {
    lastInteract.current = Date.now();
    setHoverNode((prev) => (prev?.id === n?.id ? prev : n));
  }, []);

  function focusNodeCamera(node) {
    const fg = fgRef.current;
    if (!fg || !node) return;
    bumpInteraction();
    onSelectNode(node);
    const dist = 180;
    const pos = fg.cameraPosition();
    const t = { x: node.x || 0, y: node.y || 0, z: node.z || 0 };
    const hyp = Math.hypot(pos.x - t.x, pos.y - t.y, pos.z - t.z) || 1;
    const ratio = dist / hyp;
    fg.cameraPosition(
      {
        x: t.x + (pos.x - t.x) * ratio,
        y: t.y + (pos.y - t.y) * ratio,
        z: t.z + (pos.z - t.z) * ratio,
      },
      t,
      800,
    );
  }

  useEffect(() => {
    const el = canvasWrapRef.current;
    if (!el) return;
    el.addEventListener('pointerdown', bumpInteraction);
    el.addEventListener('wheel', bumpInteraction, { passive: true });
    const move = (e) => {
      bumpInteraction();
      if (hoverCardRef.current) {
        const rect = el.getBoundingClientRect();
        const x = Math.min(rect.width - 260, e.clientX - rect.left + 16);
        const y = Math.min(rect.height - 160, e.clientY - rect.top + 14);
        hoverCardRef.current.style.left = `${Math.max(10, x)}px`;
        hoverCardRef.current.style.top = `${Math.max(10, y)}px`;
      }
    };
    el.addEventListener('pointermove', move);
    return () => {
      el.removeEventListener('pointerdown', bumpInteraction);
      el.removeEventListener('wheel', bumpInteraction);
      el.removeEventListener('pointermove', move);
    };
  }, []);

  const [platformSel, setPlatformSel] = useState([]);
  const [mergePlatforms, setMergePlatforms] = useState(false);

  const [liveGraph, setLiveGraph] = useState(null);
  const [liveError, setLiveError] = useState(null);
  const [liveLoading, setLiveLoading] = useState(false);

  useEffect(() => {
    if (dataSource !== 'live' || !issue) return;
    let cancelled = false;
    setLiveLoading(true);
    setLiveError(null);
    const isAll = issue === '__all__';
    let url = isAll
      ? '/api/graph'
      : `/api/graph?issue=${encodeURIComponent(issue)}${includeSeeds ? '&include_baseline=1' : ''}`;
    const extra = [];
    if (recorded) extra.push('recorded=1');
    if (platformSel.length) extra.push(`platforms=${platformSel.join(',')}`);
    if (mergePlatforms) extra.push('merge_platforms=1');
    if (extra.length) url += (url.includes('?') ? '&' : '?') + extra.join('&');
    fetch(url)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d) => { if (!cancelled) setLiveGraph(d); })
      .catch((e) => { if (!cancelled) setLiveError(String(e)); })
      .finally(() => { if (!cancelled) setLiveLoading(false); });
    return () => { cancelled = true; };
  }, [dataSource, issue, refreshKey, includeSeeds, platformSel, mergePlatforms, recorded]);

  useEffect(() => {
    if (dataSource !== 'live') { setCamps([]); return; }
    let cancelled = false;
    fetch('/api/camps')
      .then((r) => (r.ok ? r.json() : { camps: [] }))
      .then((d) => { if (!cancelled) setCamps(d.camps || []); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [dataSource]);

  const campsById = useMemo(() => {
    const m = {};
    for (const c of camps) {
      const cat = getCampCategory(c);
      m[c.id] = { ...c, label: formatCampLabel(c), category: cat, color: cat.color };
    }
    return m;
  }, [camps]);

  const baseGraph = dataSource === 'live' ? liveGraph : graph;

  useEffect(() => {
    if (!selectedNode || !baseGraph) return;
    const fresh = baseGraph.nodes.find((n) => n.id === selectedNode.id);
    if (fresh && fresh !== selectedNode) onSelectNode(fresh);
  }, [baseGraph]);

  const filtered = useMemo(() => {
    if (!baseGraph) return null;
    const cutoff = TIME_RANGE.start + day * DAY_MS;
    const nodes = baseGraph.nodes.filter((n) => recorded || n.first_seen <= cutoff);
    const ids = new Set(nodes.map((n) => n.id));
    const edges = baseGraph.edges.filter((e) => recorded || e.first_seen <= cutoff);
    const missing = new Set();
    for (const e of edges) {
      if (!ids.has(e.source)) missing.add(e.source);
      if (!ids.has(e.target)) missing.add(e.target);
    }
    for (const id of missing) {
      const [label, platform] = id.split('|');
      nodes.push({
        id, label: /\p{L}/u.test(label) ? label : 'Nama akun belum tersedia', platform: platform || 'unknown',
        tier: null, stance_score: 0, stance_target: null, stance_basis: 'inferred',
        community: -1, degree: 0, betweenness: 0, sentiment_avg: 0,
        first_seen: TIME_RANGE.start, last_seen: TIME_RANGE.end, inferred: true,
      });
      ids.add(id);
    }
    const R0 = 120;
    return {
      nodes: nodes.map((n) => {
        const th = Math.random() * Math.PI * 2;
        const ph = Math.acos(2 * Math.random() - 1);
        const rr = R0 * Math.cbrt(Math.random());
        return {
          ...n,
          x: n.x ?? rr * Math.sin(ph) * Math.cos(th),
          y: n.y ?? rr * Math.sin(ph) * Math.sin(th),
          z: n.z ?? rr * Math.cos(ph),
        };
      }),
      links: edges.map((e) => ({ ...e })),
    };
  }, [baseGraph, day, recorded]);

  useEffect(() => { window.__data = filtered; }, [filtered]);

  // Quick list of top amplifiers & search results
  const topNodes = useMemo(() => {
    if (!filtered) return [];
    return [...filtered.nodes]
      .sort((a, b) => (b.degree || 0) - (a.degree || 0))
      .slice(0, 8);
  }, [filtered]);

  const searchMatches = useMemo(() => {
    const q = nodeSearch.trim().toLowerCase();
    if (!q || !filtered) return [];
    return filtered.nodes
      .filter((n) => (n.label || '').toLowerCase().includes(q) || (n.id || '').toLowerCase().includes(q))
      .sort((a, b) => (b.degree || 0) - (a.degree || 0))
      .slice(0, 8);
  }, [nodeSearch, filtered]);

  useEffect(() => {
    const el = canvasWrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      setCanvasSize({ w: el.clientWidth, h: el.clientHeight });
    });
    ro.observe(el);
    setCanvasSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, [!!filtered]);

  const canvasReady = !!filtered && canvasSize.w > 0;
  useEffect(() => {
    const fg = fgRef.current;
    if (!canvasReady || !fg) return;
    try {
      const charge = fg.d3Force('charge');
      if (charge && charge.distanceMax) charge.distanceMax(650);
      const link = fg.d3Force('link');
      if (link && link.distance) link.distance(60);
    } catch { /* force not ready */ }
  }, [canvasReady]);

  useEffect(() => {
    window.__selectNode = (id) => {
      const n = filtered && filtered.nodes.find((x) => x.id === id);
      if (n) onSelectNode(n);
    };
  }, [filtered, onSelectNode]);

  const topIds = useMemo(
    () => new Set([...(filtered ? filtered.nodes : [])]
      .sort((a, b) => b.degree - a.degree)
      .slice(0, 15).map((n) => n.id)),
    [filtered],
  );

  // Identifikasi otomatis "Komandan / KOL Utama" per kubu (atau per klaster/komunitas)
  // untuk ditampilkan sebagai Kartu Hologram 3D melayang di atas node.
  const commanderMap = useMemo(() => {
    const map = new Map();
    if (!filtered || !filtered.nodes.length) return map;

    const activeNodes = filtered.nodes.filter((n) => !isSeedOnly(n));
    const byCamp = new Map();
    for (const n of activeNodes) {
      if (!n.camp) continue;
      const cur = byCamp.get(n.camp);
      if (!cur || (n.degree || 0) > (cur.degree || 0)) byCamp.set(n.camp, n);
    }

    // Prioritas 1: Komandan per kubu yang teridentifikasi
    for (const [cid, n] of byCamp.entries()) {
      const ci = campsById[cid];
      map.set(n.id, {
        node: n,
        role: 'KOMANDAN KELOMPOK',
        groupLabel: ci ? `${ci.category.symbol} ${ci.label}` : cid,
        accent: ci ? ci.color : stanceColor(n.stance_score || 0),
      });
    }

    // Prioritas 2: Jika kubu teridentifikasi sedikit (< 5), tambahkan KOL utama per komunitas/klaster
    if (map.size < 5) {
      const byComm = new Map();
      for (const n of activeNodes) {
        if (map.has(n.id)) continue;
        const key = n.community != null && n.community >= 0 ? `c:${n.community}` : `s:${stanceColor(n.stance_score || 0)}`;
        const cur = byComm.get(key);
        if (!cur || (n.degree || 0) > (cur.degree || 0)) byComm.set(key, n);
      }
      const topComm = [...byComm.values()]
        .sort((a, b) => (b.degree || 0) - (a.degree || 0))
        .slice(0, Math.max(0, 5 - map.size));
      for (const n of topComm) {
        const sc = n.stance_score || 0;
        const stanceDesc = sc >= 0.15 ? 'Klaster Pro Pemerintah' : sc <= -0.15 ? 'Klaster Kontra Pemerintah' : 'Klaster Netral';
        const commSuffix = n.community != null && n.community >= 0 ? ` · Kom. #${n.community}` : '';
        map.set(n.id, {
          node: n,
          role: 'KOL / KOMANDAN KLASTER',
          groupLabel: `${stanceDesc}${commSuffix}`,
          accent: stanceColor(sc),
        });
      }
    }
    return map;
  }, [filtered, campsById]);

  const commanderList = useMemo(
    () => [...commanderMap.values()].sort((a, b) => (b.node.degree || 0) - (a.node.degree || 0)),
    [commanderMap],
  );

  // Ringkasan cepat stance graf untuk kartu insight instan di pojok kiri bawah kanvas
  const graphSummary = useMemo(() => {
    if (!filtered || !filtered.nodes.length) return null;
    let pro = 0, kontra = 0, netral = 0, grouped = 0;
    for (const n of filtered.nodes) {
      if (n.camp) grouped++;
      const s = n.stance_score;
      if (s == null) netral++;
      else if (s >= 0.15) pro++;
      else if (s <= -0.15) kontra++;
      else netral++;
    }
    const tot = filtered.nodes.length || 1;
    return {
      proPct: Math.round((pro / tot) * 100),
      kontraPct: Math.round((kontra / tot) * 100),
      netralPct: Math.round((netral / tot) * 100),
      grouped,
      topCommander: commanderList[0] || null,
    };
  }, [filtered, commanderList]);

  // Paksa Three.js me-render ulang node hanya saat toggle visual berubah (bukan saat hover)
  useEffect(() => {
    const fg = fgRef.current;
    if (fg && typeof fg.refresh === 'function') {
      try { fg.refresh(); } catch { /* ignore */ }
    }
  }, [showHolograms, colorMode, isDark, showLabels]);

  // Konfigurasi OrbitControls native agar rotasi 60fps mulus tanpa patah-patah
  useEffect(() => {
    const fg = fgRef.current;
    if (!canvasReady || !fg) return;
    const ctrl = fg.controls && fg.controls();
    if (!ctrl) return;
    ctrl.enableDamping = true;
    ctrl.dampingFactor = 0.08;
    ctrl.autoRotateSpeed = 0.75;
    ctrl.autoRotate = Boolean(autoRotate && !selectedNode);
  }, [canvasReady, autoRotate, selectedNode]);

  function isSeedOnly(node) {
    if (typeof node.seed_only === 'boolean') return node.seed_only;
    return ['seed', 'manual'].includes(node.stance_basis) && (node.degree || 0) === 0;
  }

  // Memoize nodeThreeObject (TIDAK bergantung pada hoverNode agar hover tidak rebuild seluruh scene 3D)
  const nodeThreeObject = useCallback((node) => {
    const group = new THREE.Group();
    const seedOnly = isSeedOnly(node);
    const isTop = topIds.has(node.id) && !seedOnly;
    const isSel = selectedNode?.id === node.id;
    const r = 4 + Math.sqrt(node.degree || 1) * 1.4;

    const campInfo = colorMode === 'camp' && node.camp ? campsById[node.camp] : null;
    const campWeak = campInfo && node.camp_score != null && node.camp_score < 0.5;
    const bodyColor = campInfo ? campInfo.color : stanceColor(node.stance_score || 0);
    const bodyOpacity = campInfo ? (campWeak ? 0.4 : 0.92) : (isSel ? 1 : 0.88);

    // Geometri 3D berbeda per kategori saat mode kubu agar tidak bergantung warna saja:
    // patron=Bola, party=Berlian(Octahedron), ngo=Kubus(Box), academic=Kerucut(Cone), media=Silinder(Cylinder)
    function makeGeo(rad) {
      if (!campInfo) return new THREE.SphereGeometry(rad, 10, 10);
      const cid = campInfo.category?.id;
      if (cid === 'party') return new THREE.OctahedronGeometry(rad * 1.15);
      if (cid === 'ngo') return new THREE.BoxGeometry(rad * 1.6, rad * 1.6, rad * 1.6);
      if (cid === 'academic') return new THREE.ConeGeometry(rad * 1.1, rad * 2.1, 6);
      if (cid === 'media') return new THREE.CylinderGeometry(rad * 0.85, rad * 0.85, rad * 1.7, 8);
      return new THREE.SphereGeometry(rad, 10, 10);
    }

    if (seedOnly) {
      const wire = new THREE.Mesh(
        makeGeo(r + 0.6),
        new THREE.MeshBasicMaterial({
          color: bodyColor, wireframe: true, transparent: true, opacity: campWeak ? 0.35 : 0.7,
        }),
      );
      group.add(wire);
      const skin = new THREE.Mesh(
        makeGeo(r),
        new THREE.MeshLambertMaterial({
          color: bodyColor, transparent: true, opacity: campWeak ? 0.12 : 0.18,
        }),
      );
      group.add(skin);
    } else {
      const mat = new THREE.MeshLambertMaterial({
        color: bodyColor, transparent: true, opacity: bodyOpacity,
      });
      group.add(new THREE.Mesh(makeGeo(r), mat));
    }

    // Avatar / foto profil (PP) HANYA untuk node besar/penting (Top amplifikator, Komandan, atau node terpilih)
    const isMajorNode = isTop || commanderMap.has(node.id) || isSel;
    const imgUrl = node.profile_image || node.profileImage;
    const avatarFailed = imgUrl && _avatarFailed.has(imgUrl);
    if (isMajorNode && imgUrl && !avatarFailed) {
      const mat = new THREE.SpriteMaterial({ transparent: true, opacity: 0.96, depthWrite: false });
      const photo = new THREE.Sprite(mat);
      const ps = r * 2.8;
      photo.scale.set(ps, ps, 1);
      photo.position.set(0, r + ps * 0.72, 0);
      photo.visible = false;
      group.add(photo);
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({
        map: ringTex(stanceColor(node.stance_score || 0)),
        transparent: true, opacity: 0.65, depthWrite: false,
      }));
      halo.scale.set(ps * 1.08, ps * 1.08, 1);
      halo.position.copy(photo.position);
      halo.visible = false;
      group.add(halo);
      avatarReg.current.set(node.id, { photo, halo, mat, node, queued: false, url: imgUrl });
      if (_avatarTex.has(imgUrl)) applyAvatarTex(avatarReg.current.get(node.id), _avatarTex.get(imgUrl));
    }

    const cmdInfo = showHolograms ? commanderMap.get(node.id) : null;

    if (cmdInfo) {
      const cmdRing = new THREE.Sprite(new THREE.SpriteMaterial({
        map: ringTex(cmdInfo.accent),
        transparent: true,
        opacity: 0.92,
        depthWrite: false,
      }));
      const rs = r * 3.6;
      cmdRing.scale.set(rs, rs, 1);
      group.add(cmdRing);

      const beamHeight = r + 38;
      const beamGeo = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(0, r * 0.9, 0),
        new THREE.Vector3(0, beamHeight - 16, 0),
      ]);
      const beamMat = new THREE.LineBasicMaterial({
        color: cmdInfo.accent,
        transparent: true,
        opacity: 0.85,
      });
      group.add(new THREE.Line(beamGeo, beamMat));

      const sc = node.stance_score;
      const stanceText = sc == null ? 'MINIM' : sc >= 0.15 ? 'PRO' : sc <= -0.15 ? 'KONTRA' : 'NETRAL';
      const holoTex = makeHologramCardTex({
        handle: node.label || node.id,
        platform: platformShort(node.platform),
        role: cmdInfo.role,
        groupLabel: cmdInfo.groupLabel,
        accent: cmdInfo.accent,
        stanceText,
        stanceCol: stanceColor(sc || 0),
        degree: node.degree ?? 0,
        issuesCount: node.issues_count || 1,
        isDark,
      });
      const holoSprite = new THREE.Sprite(new THREE.SpriteMaterial({
        map: holoTex,
        transparent: true,
        opacity: 0.98,
        depthWrite: false,
      }));
      holoSprite.scale.set(92, 44, 1);
      holoSprite.position.set(0, beamHeight + 8, 0);
      group.add(holoSprite);
    }

    const showNodeLabel = !cmdInfo && (seedOnly || isSel || (showLabels && isTop));
    if (showNodeLabel) {
      const weakSuffix = campWeak ? ' (indikasi lemah)' : '';
      const multiIsu = (node.issues_count || 0) >= 2 ? ` · ${node.issues_count} isu` : '';
      const labelText = seedOnly
        ? `${node.label} · baseline${campInfo ? weakSuffix : ''}${multiIsu}`
        : `${node.label}${campInfo ? weakSuffix : ''}${multiIsu}`;
      const label = new SpriteText(labelText);
      label.color = seedOnly ? '#14b8a6' : (isDark ? '#f1f5f9' : '#0f172a');
      label.textHeight = seedOnly ? 6 : isTop ? 7.5 : 5.5;
      label.backgroundColor = isDark ? 'rgba(15, 23, 42, 0.84)' : 'rgba(255, 255, 255, 0.88)';
      label.padding = 1.8;
      label.borderRadius = 3;
      label.position.set(0, (isMajorNode && imgUrl ? r + 15.5 : r + 3.5), 0);
      group.add(label);
      labelReg.current.set(node.id, { sprite: label, node });
    }
    return group;
  }, [topIds, selectedNode?.id, colorMode, campsById, commanderMap, showHolograms, showLabels, isDark]);

  // Loop LOD ringan (hanya tiap 12 frame / ~5Hz untuk avatar & opacity label; rotasi ditangani OrbitControls native 60fps!)
  useEffect(() => {
    let raf;
    let frame = 0;
    const idSet = new Set((filtered ? filtered.nodes : []).map((n) => n.id));
    const tick = () => {
      frame++;
      const fg = fgRef.current;
      if (fg && frame % 12 === 0) {
        const cam = fg.cameraPosition();
        for (const [id, reg] of labelReg.current) {
          if (!idSet.has(id)) { labelReg.current.delete(id); continue; }
          const n = reg.node;
          const d = Math.hypot((n.x || 0) - cam.x, (n.y || 0) - cam.y, (n.z || 0) - cam.z);
          reg.sprite.material.opacity = Math.max(0.18, Math.min(1, 1.35 - d / 900));
        }
        for (const [id, reg] of avatarReg.current) {
          if (!idSet.has(id)) { avatarReg.current.delete(id); continue; }
          const n = reg.node;
          const d = Math.hypot((n.x || 0) - cam.x, (n.y || 0) - cam.y, (n.z || 0) - cam.z);
          const vis = d < AVATAR_LOD;
          reg.photo.visible = vis && !!reg.mat.map;
          reg.halo.visible = vis;
          if (vis && !reg.queued && !reg.mat.map) {
            reg.queued = true;
            avatarQueue.current.push(reg);
          }
        }
        while (_avatarInFlight < AVATAR_MAX_CONCURRENT && avatarQueue.current.length) {
          const reg = avatarQueue.current.shift();
          if (reg.mat.map || _avatarTex.has(reg.url) || _avatarFailed.has(reg.url)) continue;
          const nodeId = reg.node.id;
          _avatarInFlight++;
          _avatarLoader.load(
            `/api/avatar?url=${encodeURIComponent(reg.url)}`,
            (tex) => {
              _avatarInFlight--;
              _avatarTex.set(reg.url, tex);
              const cur = avatarReg.current.get(nodeId);
              if (cur) applyAvatarTex(cur, tex);
            },
            undefined,
            () => {
              _avatarInFlight--;
              _avatarFailed.add(reg.url);
            },
          );
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [filtered]);

  function focusEvidence(ev) {
    const fg = fgRef.current;
    if (!fg || !filtered) return;
    const s = filtered.nodes.find((n) => n.id === ev.source);
    const t = filtered.nodes.find((n) => n.id === ev.target);
    if (!s || !t || s.x == null || t.x == null) return;
    const mid = { x: (s.x + t.x) / 2, y: (s.y + t.y) / 2, z: (s.z + t.z) / 2 };
    const cam = fg.cameraPosition();
    const dx = cam.x - mid.x, dy = cam.y - mid.y, dz = cam.z - mid.z;
    const len = Math.hypot(dx, dy, dz) || 1;
    const dist = 120;
    fg.cameraPosition(
      { x: mid.x + (dx / len) * dist, y: mid.y + (dy / len) * dist, z: mid.z + (dz / len) * dist },
      mid, 800,
    );
  }
  useEffect(() => { window.__focusEvidence = focusEvidence; });

  if (!baseGraph && liveLoading) {
    return (
      <div className="center-msg">
        <div className="spinner" />
        <span>Memuat peta jejaring 3D dari Live API…</span>
      </div>
    );
  }
  if (dataSource === 'live' && liveError) {
    return (
      <div className="center-msg error">
        <div className="empty-card">
          <h3>Gagal mengambil /api/graph</h3>
          <p>{liveError}. Pastikan backend FastAPI berjalan di port 8000.</p>
          <button className="chip primary" onClick={onBack}>← Kembali ke Situasi</button>
        </div>
      </div>
    );
  }
  if (!filtered) {
    return (
      <div className="center-msg">
        <div className="empty-card">
          <h3>Belum ada isu dipilih</h3>
          <p>Pilih isu dari dropdown di atas atau kembali ke Ringkasan Situasi.</p>
          <button className="chip primary" onClick={onBack}>← Buka Situasi</button>
        </div>
      </div>
    );
  }

  return (
    <div className="graphview">
      {/* ---------- 3D Canvas + Floating HUD ---------- */}
      <div className="graph-canvas" ref={canvasWrapRef}>
        <div className="graph-hud-top">
          <div className="graph-hud-group">
            <div className="hud-search-wrap">
              <svg className="hud-search-icon" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="11" cy="11" r="8" />
                <line x1="21" y1="21" x2="16.65" y2="16.65" />
              </svg>
              <input
                type="text"
                className="hud-search-input"
                placeholder="Cari akun di graf…"
                value={nodeSearch}
                onChange={(e) => setNodeSearch(e.target.value)}
              />
              {searchMatches.length > 0 && (
                <div className="hud-search-results">
                  {searchMatches.map((n) => (
                    <button
                      key={n.id}
                      className="hud-search-item"
                      onClick={() => {
                        focusNodeCamera(n);
                        setNodeSearch('');
                      }}
                    >
                      <span style={{ display: 'flex', alignItems: 'center', gap: 7, minWidth: 0 }}>
                        <span className="hc-dot" style={{ background: stanceColor(n.stance_score || 0) }} />
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {n.label}
                        </span>
                      </span>
                      <span className="muted num small">deg {n.degree ?? 0}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <span className="hud-pill num">
              {filtered.nodes.length} akun · {filtered.links.length} edge
            </span>
          </div>

          <div className="graph-hud-group">
            <button
              className={`hud-pill ${showHolograms ? 'active' : ''}`}
              onClick={() => {
                bumpInteraction();
                setShowHolograms((h) => !h);
              }}
              title="Toggle tampilkan / sembunyikan kartu hologram 3D Komandan & KOL"
            >
              ✦ Hologram: {showHolograms ? 'ON' : 'OFF'}
            </button>
            <button
              className={`hud-pill ${colorMode === 'camp' ? 'active' : ''}`}
              onClick={() => {
                bumpInteraction();
                onColorModeChange(colorMode === 'stance' ? 'camp' : 'stance');
              }}
              title="Ubah skema warna node"
            >
              Warna: {colorMode === 'camp' ? 'Kubu' : 'Stance'}
            </button>
            <button
              className={`hud-pill ${autoRotate ? 'active' : ''}`}
              onClick={() => {
                bumpInteraction();
                setAutoRotate((r) => !r);
              }}
              title="Putar kamera otomatis"
            >
              ⟳ Rotasi
            </button>
            <button
              className="hud-pill"
              onClick={() => {
                bumpInteraction();
                if (fgRef.current) fgRef.current.zoomToFit(600, 90);
              }}
              title="Reset posisi kamera agar seluruh graf terlihat"
            >
              ⌖ Reset Kamera
            </button>
          </div>
        </div>

        <ForceGraph3D
          ref={fgRef}
          width={canvasSize.w}
          height={canvasSize.h}
          graphData={filtered}
          backgroundColor={graphBg}
          showNavInfo={false}
          warmupTicks={60}
          cooldownTime={8000}
          nodeThreeObject={nodeThreeObject}
          nodeThreeObjectExtend={false}
          nodeVal={(n) => n.degree}
          linkColor={(e) => EDGE_COLORS[e.type] || '#64748b'}
          linkWidth={(e) => Math.min(3, 0.5 + Math.sqrt(e.weight || 1) * 0.6)}
          linkOpacity={isDark ? 0.42 : 0.35}
          onNodeHover={handleHover}
          onEngineStop={() => {
            if (!initialFitDone.current && fgRef.current) {
              initialFitDone.current = true;
              fgRef.current.zoomToFit(600, 90);
            }
          }}
          onNodeClick={focusNodeCamera}
        />

        {/* Kartu Insight Instan di Pojok Kiri Bawah Kanvas */}
        {graphSummary && (
          <div className="graph-insight-hud">
            <div className="gi-head">
              <span className="gi-title">Ringkasan Graf Aktif</span>
              <span className="muted small num">{graphSummary.grouped} berkubu</span>
            </div>
            <div className="stance-bar" style={{ height: 6 }}>
              {graphSummary.proPct > 0 && <div className="stance-pro" style={{ width: `${graphSummary.proPct}%` }} />}
              {graphSummary.netralPct > 0 && <div className="stance-netral" style={{ width: `${graphSummary.netralPct}%` }} />}
              {graphSummary.kontraPct > 0 && <div className="stance-kontra" style={{ width: `${graphSummary.kontraPct}%` }} />}
            </div>
            <div className="gi-legend small">
              <span style={{ color: 'var(--pro-text)' }}>Pro {graphSummary.proPct}%</span>
              <span className="muted">Netral {graphSummary.netralPct}%</span>
              <span style={{ color: 'var(--kontra-text)' }}>Kontra {graphSummary.kontraPct}%</span>
            </div>
            {graphSummary.topCommander && (
              <button
                className="gi-cmd-btn"
                onClick={() => focusNodeCamera(graphSummary.topCommander.node)}
              >
                <span className="gi-cmd-star" style={{ color: graphSummary.topCommander.accent }}>★</span>
                <span style={{ flex: 1, minWidth: 0, textAlign: 'left' }}>
                  <div className="gi-cmd-name">{graphSummary.topCommander.node.label}</div>
                  <div className="muted" style={{ fontSize: 10.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {graphSummary.topCommander.groupLabel}
                  </div>
                </span>
                <span className="num small" style={{ color: 'var(--accent)', fontWeight: 700 }}>Fokus →</span>
              </button>
            )}
          </div>
        )}

        {/* Hover Card */}
        <div className="hover-card" ref={hoverCardRef} style={{ display: hoverNode ? 'block' : 'none' }}>
          {hoverNode && (
            <>
              <div className="hc-name">{hoverNode.label}</div>
              <div className="hc-row small">
                {Array.isArray(hoverNode.merged_accounts) && hoverNode.merged_accounts.length > 1
                  ? `${hoverNode.merged_accounts.length} akun tergabung: ${hoverNode.merged_accounts
                      .map((m) => platformShort(typeof m === 'string' ? String(m).split('|').pop() : m.platform))
                      .join(' + ')}`
                  : platformShort(hoverNode.platform)}
              </div>
              <div className="hc-row">
                <span className="hc-dot" style={{ background: stanceColor(hoverNode.stance_score || 0) }} />
                {hoverNode.stance_score == null ? 'Stance: minim data'
                  : (hoverNode.stance_score || 0) >= 0.15 ? 'Pro pemerintah'
                  : (hoverNode.stance_score || 0) <= -0.15 ? 'Kontra pemerintah' : 'Netral'}
                {hoverNode.stance_scope === 'issue' ? ' · pada isu ini' : ''}
                {hoverNode.stance_basis === 'seed' ? ' (baseline)' : ''}
              </div>
              {hoverNode.camp && campsById[hoverNode.camp] && (
                <div className="hc-row">
                  <span className="hc-dot" style={{ background: campsById[hoverNode.camp].color }} />
                  Kubu: {campsById[hoverNode.camp].label}
                </div>
              )}
              <div className="hc-row num">
                Degree {hoverNode.degree ?? 0} · aktif {hoverNode.issues_count || 1} isu
              </div>
              <div className="hc-hint">Klik untuk membuka dossier lengkap →</div>
            </>
          )}
        </div>
      </div>

      {/* ---------- Timeline Bar ---------- */}
      <div className="timeline-row">
        {recorded ? (
          <div className="timeline">
            <button className="chip sm" onClick={onBack}>← Profil Keterlibatan Isu</button>
            <span className="tl-label">Seluruh postingan dan interaksi yang terekam pada isu ini</span>
          </div>
        ) : <Timeline day={day} onDay={setDay} range={TIME_RANGE} />}
      </div>

      {/* ---------- Right Inspector Sidebar ---------- */}
      <aside className="graph-sidebar">
        <div className="sidebar-tabs" role="tablist">
          <button
            role="tab"
            aria-selected={sideTab === 'dossier'}
            className={`sidebar-tab ${sideTab === 'dossier' ? 'active' : ''}`}
            onClick={() => setSideTab('dossier')}
          >
            Dossier {selectedNode ? '●' : ''}
          </button>
          <button
            role="tab"
            aria-selected={sideTab === 'controls'}
            className={`sidebar-tab ${sideTab === 'controls' ? 'active' : ''}`}
            onClick={() => setSideTab('controls')}
          >
            Kontrol & Legenda
          </button>
        </div>

        {sideTab === 'dossier' ? (
          selectedNode ? (
            <Dossier
              node={selectedNode}
              adjacency={adjacency}
              canEdit={dataSource === 'live'}
              onStanceChanged={onStanceChanged}
              issue={issue === '__all__' ? null : issue}
              refreshKey={refreshKey}
              campsById={campsById}
              onFocusEvidence={focusEvidence}
              onOpenDeepDive={onOpenAccountDeepDive}
              onClose={() => onSelectNode(null)}
            />
          ) : (
            <div className="sidebar-empty">
              <div className="sidebar-empty-box">
                Klik node atau <b>Kartu Hologram KOL</b> di kanvas 3D untuk membuka dossier lengkap, atau pilih Komandan di bawah.
              </div>
              {commanderList.length > 0 && (
                <div>
                  <h4 className="sidebar-title" style={{ marginBottom: 10 }}>
                    ★ Komandan / KOL Terdeteksi ({commanderList.length})
                  </h4>
                  <div className="quick-amp-list">
                    {commanderList.map(({ node: n, groupLabel, accent }) => (
                      <button
                        key={n.id}
                        className="quick-amp-btn"
                        onClick={() => focusNodeCamera(n)}
                      >
                        <span className="quick-amp-left">
                          <span className="hc-dot" style={{ background: accent }} />
                          <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
                            <span className="quick-amp-name">{n.label}</span>
                            <span className="muted" style={{ fontSize: 11, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              {groupLabel}
                            </span>
                          </span>
                        </span>
                        <span className="muted num small">deg {n.degree ?? 0}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {topNodes.length > 0 && (
                <div>
                  <h4 className="sidebar-title" style={{ marginBottom: 10 }}>
                    Top Amplifikator ({topNodes.length})
                  </h4>
                  <div className="quick-amp-list">
                    {topNodes.map((n) => (
                      <button
                        key={n.id}
                        className="quick-amp-btn"
                        onClick={() => focusNodeCamera(n)}
                      >
                        <span className="quick-amp-left">
                          <span className="hc-dot" style={{ background: stanceColor(n.stance_score || 0) }} />
                          <span className="quick-amp-name">{n.label}</span>
                        </span>
                        <span className="muted num small">deg {n.degree ?? 0}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )
        ) : (
          <>
            <div className="sidebar-block">
              <h4 className="sidebar-title">Tampilan Graf</h4>
              <div className="sidebar-toggles">
                <label className="chk">
                  <input
                    type="checkbox"
                    checked={autoRotate}
                    onChange={(e) => { bumpInteraction(); setAutoRotate(e.target.checked); }}
                  />
                  Auto-rotate kamera
                </label>
                <label className="chk">
                  <input type="checkbox" checked={showHolograms} onChange={(e) => setShowHolograms(e.target.checked)} />
                  Kartu Hologram 3D Komandan / KOL
                </label>
                <label className="chk">
                  <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} />
                  Tampilkan label top amplifikator
                </label>
                <label className="chk">
                  <input type="checkbox" checked={includeSeeds} onChange={(e) => setIncludeSeeds(e.target.checked)} />
                  Sertakan akun baseline nonaktif
                </label>
              </div>
              <button
                className={`chip sidebar-camp-btn ${colorMode === 'camp' ? 'active' : ''}`}
                onClick={() => { bumpInteraction(); onColorModeChange(colorMode === 'stance' ? 'camp' : 'stance'); }}
              >
                {colorMode === 'camp' ? 'Mode Warna: Kubu' : 'Mode Warna: Stance'}
              </button>
            </div>

            {dataSource === 'live' && (
              <div className="sidebar-block">
                <h4 className="sidebar-title">Filter Platform</h4>
                <div className="platform-chips">
                  <button
                    className={platformSel.length === 0 ? 'chip active' : 'chip'}
                    onClick={() => { bumpInteraction(); setPlatformSel([]); }}
                  >
                    Semua
                  </button>
                  {PLATFORMS.map((p) => (
                    <button
                      key={p.id}
                      className={platformSel.includes(p.id) ? 'chip active' : 'chip'}
                      onClick={() => {
                        bumpInteraction();
                        setPlatformSel((s) => (s.includes(p.id) ? s.filter((x) => x !== p.id) : [...s, p.id]));
                      }}
                    >
                      {p.short}
                    </button>
                  ))}
                </div>
                <label className="chk">
                  <input
                    type="checkbox"
                    checked={mergePlatforms}
                    onChange={(e) => { bumpInteraction(); setMergePlatforms(e.target.checked); }}
                  />
                  Gabung lintas platform (1 orang = 1 node)
                </label>
              </div>
            )}

            <div className="sidebar-block">
              <h4 className="sidebar-title">Legenda</h4>
              {colorMode === 'camp' ? (
                <>
                  <div className="lg-sep" style={{ marginTop: 0 }}>Kategori (Bentuk 3D & Warna):</div>
                  {CAMP_CATEGORIES.map((cat) => (
                    <div key={cat.id} className="lg">
                      <span style={{ color: cat.color, fontWeight: 700, width: 14, textAlign: 'center' }}>{cat.symbol}</span>
                      <span><b>{cat.short}</b> · {cat.shape3d}</span>
                    </div>
                  ))}
                  {camps.length > 0 && (
                    <>
                      <div className="lg-sep">Kelompok aktif ({camps.filter((c) => (c.members || 0) > 0).length}):</div>
                      {camps.filter((c) => (c.members || 0) > 0).slice(0, 12).map((c) => {
                        const cat = getCampCategory(c);
                        return (
                          <div key={c.id} className="lg">
                            <span style={{ color: cat.color, fontWeight: 700 }}>{cat.symbol}</span>
                            <span>{formatCampLabel(c)} ({c.members ?? 0}){c.coordination_signal ? ' ⚡' : ''}</span>
                          </div>
                        );
                      })}
                    </>
                  )}
                  <div className="lg-sep">⚡ sinyal koordinasi · cincin avatar = stance</div>
                </>
              ) : (
                <>
                  {STANCE_COLORS.map((s) => (
                    <div key={s.label} className="lg">
                      <i style={{ background: s.color }} />
                      <span>{s.label}</span>
                    </div>
                  ))}
                  <div className="lg-sep">Jenis edge interaksi:</div>
                  {Object.entries(EDGE_COLORS).map(([t, c]) => (
                    <div key={t} className="lg">
                      <i style={{ background: c }} />
                      <span>{t.toUpperCase()}</span>
                    </div>
                  ))}
                </>
              )}
            </div>
          </>
        )}
      </aside>
    </div>
  );
}
