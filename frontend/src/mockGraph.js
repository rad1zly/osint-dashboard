// Generator mock graph sintetis — meniru shape kontrak /api/graph backend.
// Deterministik (seeded RNG) supaya tampilan stabil antar reload.
import { mockIssues } from './mockSituation.js';

function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const PLATFORMS = ['twitter', 'facebook', 'instagram', 'threads', 'tiktok'];
const PREFIXES = ['akun', 'info', 'kanal', 'lini', 'suara', 'gema', 'poros', 'ruang'];
const SUFFIX_NAMES = [
  'Jaya', 'Nusantara', 'Merdeka', 'Rakyat', 'Zona', 'Kita', 'Bhinneka', 'Satu',
  'Zamrud', 'Garuda', 'Panji', 'Pelita', 'Cendana', 'Angin', 'Sinar', 'Terang',
];

// 7 hari window, bucket per hari (ms epoch relatif ke "sekarang" saat generate)
export const DAY_MS = 86400000;
const now = Date.now();
export const TIME_RANGE = { start: now - 7 * DAY_MS, end: now };

function makeName(rng, taken) {
  for (;;) {
    const name = `${PREFIXES[Math.floor(rng() * PREFIXES.length)]}${
      SUFFIX_NAMES[Math.floor(rng() * SUFFIX_NAMES.length)]}${Math.floor(rng() * 90 + 10)}`;
    if (!taken.has(name)) { taken.add(name); return name; }
  }
}

export function generateMockGraph(issueId, seedBase = 42) {
  const issue = mockIssues.find((i) => i.id === issueId) || mockIssues[0];
  const rng = mulberry32(seedBase + issueId.length * 131);
  const taken = new Set();

  const N_COMMUNITIES = 4;
  const communities = [];
  const nodes = [];
  const nodeIdx = {}; // node id -> index

  // Komunitas 0 = jaringan pro-pemerintah (termasuk tier1), sisanya campuran
  for (let c = 0; c < N_COMMUNITIES; c++) {
    const size = 30 + Math.floor(rng() * 50);
    communities.push([]);
    for (let i = 0; i < size; i++) {
      const platform = PLATFORMS[Math.floor(rng() * PLATFORMS.length)];
      const handle = makeName(rng, taken);
      const id = `${platform}:${handle.toLowerCase()}`;
      // stance: komunitas 0 condong pro-pemerintah, komunitas lain condong kontra/ambigu
      let stance;
      const r = rng();
      if (c === 0) stance = r < 0.75 ? 0.2 + rng() * 0.8 : (rng() - 0.5) * 0.4;
      else stance = r < 0.6 ? -(0.2 + rng() * 0.8) : (rng() - 0.5) * 0.6;
      const degree = Math.floor(Math.pow(rng(), 2.2) * 60) + 1; // long tail amplifikator
      const firstDay = rng() < 0.7 ? 0 : Math.floor(rng() * 6); // sebagian muncul belakangan
      const node = {
        id,
        label: handle,
        platform,
        tier: c === 0 && degree > 25 ? 'tier1' : 'tier2',
        stance_score: Number(stance.toFixed(2)),
        stance_target: 'Pemerintah',
        stance_basis: rng() < 0.1 ? 'manual' : 'aggregate',
        community: c,
        degree,
        betweenness: Number((rng() * degree / 40).toFixed(3)),
        sentiment_avg: Number((stance * 0.8 + (rng() - 0.5) * 0.3).toFixed(2)),
        first_seen: TIME_RANGE.start + firstDay * DAY_MS + Math.floor(rng() * DAY_MS),
        last_seen: TIME_RANGE.end - Math.floor(rng() * 2 * DAY_MS),
      };
      nodeIdx[id] = nodes.length;
      nodes.push(node);
      communities[c].push(node);
    }
  }

  // Edges: intra-komunitas kuat (mention/rt/reply), antar-komunitas tipis (cooccur)
  const edges = [];
  const edgeKey = new Set();
  const TYPES = [
    { t: 'rt', w: 3.0 }, { t: 'mention', w: 2.0 }, { t: 'reply', w: 1.5 }, { t: 'cooccur', w: 0.6 },
  ];
  function addEdge(a, b, type, day) {
    const key = `${a.id}|${b.id}|${type}`;
    if (a.id === b.id || edgeKey.has(key)) return false;
    edgeKey.add(key);
    const spec = TYPES.find((x) => x.t === type);
    edges.push({
      source: a.id, target: b.id, type,
      weight: Math.max(1, Math.floor(spec.w * (0.5 + rng() * 3))),
      first_seen: TIME_RANGE.start + day * DAY_MS + Math.floor(rng() * DAY_MS),
      last_seen: TIME_RANGE.end - Math.floor(rng() * 2 * DAY_MS),
    });
    return true;
  }

  for (const comm of communities) {
    const n = comm.length;
    for (let i = 0; i < n * 2; i++) {
      const a = comm[Math.floor(rng() * n)];
      // amplifikator (degree tinggi) lebih sering jadi target
      const b = rng() < 0.4
        ? comm[Math.floor(Math.pow(rng(), 3) * n)]
        : comm[Math.floor(rng() * n)];
      const r = rng();
      const type = r < 0.35 ? 'rt' : r < 0.65 ? 'mention' : r < 0.8 ? 'reply' : 'cooccur';
      addEdge(a, b, type, Math.floor(rng() * 6));
    }
  }
  // antar komunitas: sedikit jembatan cooccur/mention
  for (let i = 0; i < 25; i++) {
    const c1 = communities[Math.floor(rng() * N_COMMUNITIES)];
    const c2 = communities[Math.floor(rng() * N_COMMUNITIES)];
    addEdge(c1[Math.floor(rng() * c1.length)], c2[Math.floor(rng() * c2.length)],
      rng() < 0.5 ? 'cooccur' : 'mention', Math.floor(rng() * 6));
  }

  return {
    issue: issue.id,
    generated: 'mock',
    nodes,
    edges,
    meta: { node_count: nodes.length, edge_count: edges.length },
  };
}

// Distribusi edges -> tetangga per node (untuk dossier).
// Defensif: kalau link sudah dimutasi library (source/target jadi node object), normalkan dulu.
export function buildAdjacency(graph) {
  const adj = {};
  for (const n of graph.nodes) adj[n.id] = [];
  const norm = (v) => (typeof v === 'string' ? v : v && v.id);
  for (const e of graph.edges) {
    const s = norm(e.source); const t = norm(e.target);
    if (adj[s]) adj[s].push(e);
    if (adj[t]) adj[t].push({ ...e, source: t, target: s });
  }
  for (const id of Object.keys(adj)) adj[id].sort((a, b) => b.weight - a.weight);
  return adj;
}
