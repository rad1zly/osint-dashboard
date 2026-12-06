import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import './issue-terrain.css';

const ZONE_COLORS = ['#4be8d1', '#77b8ff', '#bf9aff', '#6a9aff', '#e6a3fd', '#efbb74'];
const ZONE_SPACING = 56;
const TOPIC_REFRESH_MS = 60_000;
const HOME = new THREE.Vector3(0, 139, 172);
const PALETTE = ['#4be8d1', '#ffc986', '#b698ff'];
const formatNumber = new Intl.NumberFormat('id-ID', { maximumFractionDigits: 0 });
const title = (name) => name.replace(/^\[[^\]]+\]\s*/, '');

function layoutTopics(catalogue) {
  const columns = Math.max(1, Math.ceil(Math.sqrt(catalogue.length * 1.35)));
  const rows = Math.max(1, Math.ceil(catalogue.length / columns));
  const maxEngagement = catalogue.reduce((max, item) => Math.max(max, item.engagement_24h || 0), 1);
  const ordered = [...catalogue].sort((a, b) => a.id - b.id);
  const zones = ordered.map((item, index) => {
    const row = Math.floor(index / columns);
    const rowSize = Math.min(columns, ordered.length - row * columns);
    return {
      id: item.name,
      label: item.title || title(item.name),
      posts: item.posts_collected,
      x: (index % columns - (rowSize - 1) / 2) * ZONE_SPACING,
      z: (row - (rows - 1) / 2) * ZONE_SPACING,
      color: ZONE_COLORS[(index + row) % ZONE_COLORS.length],
      height: 5 + 17 * Math.log1p(item.engagement_24h || 0) / Math.log1p(maxEngagement),
    };
  });
  return { zones, width: Math.max(92, columns * ZONE_SPACING + 14), depth: Math.max(85, rows * ZONE_SPACING + 20) };
}

function rankedActors(detail, role) {
  const accounts = new Map((detail?.accounts || []).map((account) => [account.id, account]));
  return (detail?.rankings?.[role] || []).map((id) => accounts.get(id)).filter(Boolean);
}

function leadActors(detail) {
  const unique = new Map();
  for (const role of ['amplifiers', 'original', 'early']) {
    for (const actor of rankedActors(detail, role).slice(0, 2)) {
      if (!unique.has(actor.id)) unique.set(actor.id, { actor, role });
    }
  }
  const leads = new Map([...unique].slice(0, 6));
  const linkedIds = new Set((detail?.links || []).flatMap((link) => [link.source, link.target]));
  for (const actor of [...(detail?.accounts || []), ...(detail?.linked_accounts || [])]) {
    if (linkedIds.has(actor.id) && !leads.has(actor.id)) leads.set(actor.id, { actor, role: 'related' });
  }
  return [...leads.values()];
}

function elevation(x, z, zones) {
  let y = Math.sin(x * .095 + z * .04) * .42 + Math.cos(z * .135 - x * .045) * .35;
  for (const zone of zones) {
    const dx = x - zone.x;
    const dz = z - zone.z;
    if (Math.abs(dx) > 52 || Math.abs(dz) > 52) continue;
    const angle = Math.atan2(dz, dx);
    const ridge = 1 + .15 * Math.sin(angle * 3 + zone.x * .05) * Math.min(1, Math.hypot(dx, dz) / 9);
    y += zone.height * Math.exp(-(dx * dx / 345 + dz * dz / 240) * ridge);
  }
  return y;
}

function addLine(group, points, color, opacity, dashed = false) {
  const options = { color, transparent: true, opacity };
  const material = dashed
    ? new THREE.LineDashedMaterial({ ...options, dashSize: .65, gapSize: .9 })
    : new THREE.LineBasicMaterial(options);
  const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), material);
  if (dashed) line.computeLineDistances();
  group.add(line);
}

function drawTerrain({ zones, width, depth }) {
  const world = new THREE.Group();
  const ground = new THREE.PlaneGeometry(width, depth, Math.min(240, Math.ceil(width / 2.5)), Math.min(200, Math.ceil(depth / 2.5)));
  ground.rotateX(-Math.PI / 2);
  const positions = ground.attributes.position;
  const colors = [];
  const zoneColors = zones.map((zone) => new THREE.Color(zone.color));
  const base = new THREE.Color('#10192d');
  const light = new THREE.Color();
  for (let i = 0; i < positions.count; i++) {
    const x = positions.getX(i);
    const z = positions.getZ(i);
    const y = elevation(x, z, zones);
    positions.setY(i, y);
    light.copy(base);
    zones.forEach((zone, index) => {
      const dx = x - zone.x;
      const dz = z - zone.z;
      if (Math.abs(dx) > 58 || Math.abs(dz) > 58) return;
      light.lerp(zoneColors[index], .34 * Math.exp(-(dx * dx + dz * dz) / 600));
    });
    colors.push(light.r, light.g, light.b);
  }
  ground.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  ground.computeVertexNormals();
  world.add(new THREE.Mesh(ground, new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide })));

  const gridSize = Math.max(width, depth);
  const grid = new THREE.GridHelper(gridSize, Math.ceil(gridSize / 7), '#5371a0', '#30405d');
  grid.position.y = -1.1;
  grid.material.transparent = true;
  grid.material.opacity = .32;
  world.add(grid);
  for (let x = -width / 2; x <= width / 2; x += 7) {
    const line = [];
    for (let z = -depth / 2; z <= depth / 2; z += 3) {
      line.push(new THREE.Vector3(x, elevation(x, z, zones) + .12, z));
    }
    addLine(world, line, '#5880a2', .18);
  }
  for (let z = -depth / 2; z <= depth / 2; z += 7) {
    const line = [];
    for (let x = -width / 2; x <= width / 2; x += 3) {
      line.push(new THREE.Vector3(x, elevation(x, z, zones) + .12, z));
    }
    addLine(world, line, '#5880a2', .18);
  }
  for (const zone of zones) {
    for (let band = 1; band <= 8; band++) {
      const line = [];
      const radius = 3 + band * 2.55;
      for (let i = 0; i <= 72; i++) {
        const angle = i * Math.PI / 36;
        const r = radius * (1 + .055 * Math.sin(angle * 3 + zone.x * .05));
        const x = zone.x + r * Math.cos(angle);
        const z = zone.z + r * .84 * Math.sin(angle);
        line.push(new THREE.Vector3(x, elevation(x, z, zones) + .22, z));
      }
      addLine(world, line, zone.color, band % 3 === 0 ? .57 : .31);
    }
    const peak = elevation(zone.x, zone.z, zones);
    addLine(world, [new THREE.Vector3(zone.x, peak, zone.z), new THREE.Vector3(zone.x, peak + 16, zone.z)], zone.color, .75, true);
    const dot = new THREE.Mesh(new THREE.SphereGeometry(1.3, 12, 8), new THREE.MeshBasicMaterial({ color: zone.color }));
    dot.position.set(zone.x, peak + .6, zone.z);
    world.add(dot);
  }
  return world;
}

function drawActors(zones, details, selected) {
  const world = new THREE.Group();
  const selectable = [];
  for (const zone of zones) {
    const detail = details[zone.id];
    const actors = leadActors(detail);
    const points = new Map();
    actors.forEach(({ actor, role }, i) => {
      const angle = i * 2.4 + .46;
      const radius = (role === 'related' ? 17 : 9.5) + i % 2 * 3.6;
      const x = zone.x + Math.cos(angle) * radius;
      const z = zone.z + Math.sin(angle) * radius;
      const surface = elevation(x, z, zones);
      const point = new THREE.Vector3(x, surface + (zone.id === selected ? 6 : 3), z);
      points.set(actor.id, point);
      const color = role === 'related' ? '#b8cae0' : PALETTE[['amplifiers', 'original', 'early'].indexOf(role)];
      addLine(world, [new THREE.Vector3(x, surface, z), point], color, .45);
      const dot = new THREE.Mesh(new THREE.OctahedronGeometry(role === 'related' ? 1 : zone.id === selected ? 1.65 : 1.1),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: zone.id === selected ? 1 : .72 }));
      dot.position.copy(point);
      dot.userData = { issue: zone.id, actor: actor.id, label: actor.label };
      world.add(dot);
      selectable.push(dot);
    });
    for (const link of detail?.links || []) {
      const from = points.get(link.source);
      const to = points.get(link.target);
      if (!from || !to) continue;
      const midpoint = from.clone().lerp(to, .5);
      midpoint.y += 4 + Math.min(5, Math.log1p(link.weight));
      const arc = new THREE.QuadraticBezierCurve3(from, midpoint, to);
      addLine(world, arc.getPoints(24), zone.color, zone.id === selected ? .82 : .34);
    }
  }
  return { world, selectable };
}

function disposeGroup(group) {
  group?.traverse((object) => {
    object.geometry?.dispose();
    object.material?.dispose();
  });
  group?.removeFromParent();
}

function TerrainScene({ layout, details, selected, focusRequest, onSelect, onOpenAccount }) {
  const { zones } = layout;
  const host = useRef(null);
  const tooltip = useRef(null);
  const markerRefs = useRef(new Map());
  const engine = useRef(null);
  const lastFocus = useRef(null);
  const callbacks = useRef({ onOpenAccount });
  callbacks.current = { onOpenAccount };
  const [available, setAvailable] = useState(true);

  useEffect(() => {
    const container = host.current;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setAvailable(false);
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.6));
    renderer.domElement.setAttribute('aria-hidden', 'true');
    container.prepend(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.OrthographicCamera(-100, 100, 70, -70, .1, 900);
    camera.position.copy(HOME);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(0, 3, 0);
    controls.enableDamping = true;
    controls.enablePan = true;
    controls.minPolarAngle = .08;
    controls.maxPolarAngle = 1.39;
    controls.minZoom = .65;
    controls.maxZoom = 12;
    controls.update();
    scene.add(new THREE.HemisphereLight('#d9eeff', '#292440', 2));
    const sunlight = new THREE.DirectionalLight('#bcd8ff', 1.8);
    sunlight.position.set(-35, 60, 24);
    scene.add(sunlight);

    const state = { scene, markers: [], selectable: [], bounds: { width: 210, depth: 157 }, dirty: true };
    engine.current = state;
    let width = 1, height = 1;
    const updateProjection = () => {
      const ratio = width / height;
      const span = Math.max(state.bounds.depth * .42 + 24, (state.bounds.width / 2 + 12) / ratio);
      camera.left = -span * ratio;
      camera.right = span * ratio;
      camera.top = span;
      camera.bottom = -span;
      camera.far = Math.max(900, Math.hypot(state.bounds.width, state.bounds.depth) * 4);
      controls.maxZoom = Math.max(3.2, span / 14);
      camera.updateProjectionMatrix();
      state.dirty = true;
    };
    state.reset = () => {
      camera.zoom = 1;
      camera.position.copy(HOME).multiplyScalar(Math.max(1, state.bounds.width / 210, state.bounds.depth / 157));
      controls.target.set(0, 3, 0);
      updateProjection();
      controls.update();
    };
    state.setBounds = (bounds) => {
      state.bounds = bounds;
      updateProjection();
      if (!state.didFit) {
        state.didFit = true;
        state.reset();
      }
    };
    state.focus = (zone) => {
      const target = new THREE.Vector3(zone.x, zone.height + 3, zone.z);
      camera.position.add(target.clone().sub(controls.target));
      controls.target.copy(target);
      camera.zoom = Math.max(1, Math.min(controls.maxZoom, (camera.right - camera.left) / (ZONE_SPACING * 3.2)));
      updateProjection();
      controls.update();
    };
    const resize = new ResizeObserver(() => {
      width = Math.max(1, container.clientWidth);
      height = Math.max(1, container.clientHeight);
      renderer.setSize(width, height);
      updateProjection();
    });
    resize.observe(container);

    let raf = 0;
    const projected = new THREE.Vector3();
    function render() {
      raf = requestAnimationFrame(render);
      if (!controls.update() && !state.dirty) return;
      renderer.render(scene, camera);
      const markerSpacing = ZONE_SPACING * width * camera.zoom / (camera.right - camera.left);
      container.dataset.density = markerSpacing < 58 ? 'high' : markerSpacing < 145 ? 'compact' : 'full';
      container.style.setProperty('--marker-width', `${Math.max(28, Math.floor(markerSpacing * .82))}px`);
      for (const marker of state.markers) {
        const button = markerRefs.current.get(marker.id);
        if (!button) continue;
        projected.copy(marker.point).project(camera);
        const visible = Math.abs(projected.x) < .96 && Math.abs(projected.y) < .94;
        button.style.visibility = visible ? 'visible' : 'hidden';
        button.style.left = `${(projected.x * .5 + .5) * width}px`;
        button.style.top = `${(.5 - projected.y * .5) * height}px`;
      }
      state.dirty = false;
    }
    render();

    const raycaster = new THREE.Raycaster();
    let down;
    const canvas = renderer.domElement;
    const start = (event) => { down = [event.clientX, event.clientY]; };
    const hitActor = (event) => {
      const rect = canvas.getBoundingClientRect();
      raycaster.setFromCamera(new THREE.Vector2(
        (event.clientX - rect.left) / width * 2 - 1,
        -(event.clientY - rect.top) / height * 2 + 1,
      ), camera);
      return raycaster.intersectObjects(state.selectable)[0]?.object.userData;
    };
    const end = (event) => {
      if (!down || Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 5) return;
      const hit = hitActor(event);
      if (hit) callbacks.current.onOpenAccount(hit.issue, hit.actor);
    };
    const hideTooltip = () => {
      if (tooltip.current) tooltip.current.hidden = true;
      canvas.style.cursor = '';
    };
    const move = (event) => {
      const hit = event.buttons ? null : hitActor(event);
      if (!hit || !tooltip.current) return hideTooltip();
      const rect = canvas.getBoundingClientRect();
      tooltip.current.textContent = hit.label;
      tooltip.current.style.left = `${event.clientX - rect.left}px`;
      tooltip.current.style.top = `${event.clientY - rect.top}px`;
      tooltip.current.hidden = false;
      canvas.style.cursor = 'pointer';
    };
    canvas.addEventListener('pointerdown', start);
    canvas.addEventListener('pointerup', end);
    canvas.addEventListener('pointermove', move);
    canvas.addEventListener('pointerleave', hideTooltip);
    return () => {
      cancelAnimationFrame(raf);
      resize.disconnect();
      controls.dispose();
      canvas.removeEventListener('pointerdown', start);
      canvas.removeEventListener('pointerup', end);
      canvas.removeEventListener('pointermove', move);
      canvas.removeEventListener('pointerleave', hideTooltip);
      disposeGroup(state.terrain);
      disposeGroup(state.actors);
      renderer.dispose();
      canvas.remove();
      engine.current = null;
    };
  }, []);

  useEffect(() => {
    const state = engine.current;
    if (!state) return;
    disposeGroup(state.terrain);
    state.setBounds(layout);
    state.terrain = drawTerrain(layout);
    state.scene.add(state.terrain);
    state.markers = zones.map((zone) => ({
      id: zone.id, point: new THREE.Vector3(zone.x, elevation(zone.x, zone.z, zones) + 17, zone.z),
    }));
    state.dirty = true;
  }, [layout, zones]);

  useEffect(() => {
    if (!focusRequest || focusRequest === lastFocus.current) return;
    const zone = zones.find((item) => item.id === focusRequest.issue);
    if (zone && engine.current) {
      lastFocus.current = focusRequest;
      engine.current.focus(zone);
    }
  }, [focusRequest, zones]);

  useEffect(() => {
    const state = engine.current;
    if (!state) return;
    disposeGroup(state.actors);
    const { world, selectable } = drawActors(zones, details, selected);
    state.actors = world;
    state.selectable = selectable;
    state.scene.add(world);
    state.dirty = true;
  }, [zones, details, selected]);

  return (
    <div ref={host} className={`terrain-scene ${available ? '' : 'terrain-flat'}`} data-webgl={available} data-zone-count={zones.length}>
      {!available && <p className="terrain-map-note">WebGL tidak tersedia. Pilih isu pada kartu di bawah.</p>}
      <span className="terrain-tooltip" ref={tooltip} hidden role="tooltip" />
      {zones.map((zone) => {
        const amplifier = rankedActors(details[zone.id], 'amplifiers')[0];
        const earliest = rankedActors(details[zone.id], 'early')[0];
        return (
          <button
            key={zone.id}
            ref={(element) => element ? markerRefs.current.set(zone.id, element) : markerRefs.current.delete(zone.id)}
            className="terrain-marker"
            style={{ '--zone-color': zone.color }}
            type="button"
            aria-label={`Pilih area ${zone.label}`}
            title={zone.label}
            aria-pressed={zone.id === selected}
            onClick={() => onSelect(zone.id)}
          >
            <span>{zone.label}</span>
            <small>{amplifier ? `Pengangkat · ${amplifier.label}` : earliest ? `Terpantau awal · ${earliest.label}` : `${formatNumber.format(zone.posts)} unggahan`}</small>
          </button>
        );
      })}
      {available && <div className="terrain-map-tools">
        <span>Seret untuk putar · Tarik dengan klik kanan untuk geser · Gulir untuk zoom</span>
        <div>
          <button type="button" onClick={() => {
            const zone = zones.find((item) => item.id === selected);
            if (zone) engine.current?.focus(zone);
          }}>Pusatkan isu</button>
          <button type="button" onClick={() => engine.current?.reset()}>Lihat semua isu</button>
        </div>
      </div>}
    </div>
  );
}

const ACTOR_ROLES = [
  ['early', 'Paling awal terpantau', PALETTE[2]],
  ['amplifiers', 'Pengangkat isu', PALETTE[0]],
  ['original', 'Unggahan asli teratas', PALETTE[1]],
];

export default function IssueTerrain({ dataSource, situation, initialIssue, refreshKey, onOpenNetwork, onOpenProfile }) {
  const [topics, setTopics] = useState([]);
  const [selection, setSelection] = useState(initialIssue);
  const [details, setDetails] = useState({});
  const detailLoadedAt = useRef(new Map());
  const [focusRequest, setFocusRequest] = useState(null);
  const [error, setError] = useState('');
  const [failed, setFailed] = useState(new Set());
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(dataSource === 'live');

  useEffect(() => {
    if (dataSource !== 'live') return;
    const controller = new AbortController();
    setLoading(true);
    setError('');
    let timer;
    async function loadTopics() {
      try {
        const response = await fetch('/api/topics?include_engagement=1', { signal: controller.signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        if (controller.signal.aborted) return;
        const updated = data.topics.filter((topic) => topic.active || topic.posts_collected > 0)
          .sort((a, b) => Number(b.active) - Number(a.active)
            || b.engagement_24h - a.engagement_24h || b.posts_collected - a.posts_collected || a.id - b.id);
        setTopics((current) => current.length === updated.length && current.every((item, index) => {
          const next = updated[index];
          return item.id === next.id && item.name === next.name && item.active === next.active
            && item.posts_collected === next.posts_collected && item.engagement_24h === next.engagement_24h;
        }) ? current : updated);
        setError('');
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure.message);
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
          timer = setTimeout(loadTopics, TOPIC_REFRESH_MS);
        }
      }
    }
    loadTopics();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [dataSource, refreshKey, revision]);

  const catalogue = useMemo(() => dataSource === 'live' ? topics : situation.issues.map((issue, index) => ({
    id: index, name: issue.id, title: issue.title, posts_collected: issue.posts_24h || 0, engagement_24h: issue.engagement || 0,
  })), [dataSource, topics, situation.issues]);
  const topic = catalogue.find((item) => item.name === selection) || catalogue[0];
  const layout = useMemo(() => layoutTopics(catalogue), [catalogue]);

  const firstDetails = catalogue.filter((item) => item.posts_collected > 0).slice(0, 5);
  const detailKey = JSON.stringify([...new Set([topic, ...firstDetails]
    .filter((item) => item?.posts_collected > 0).map((item) => item.name))]);
  useEffect(() => { detailLoadedAt.current.clear(); }, [refreshKey, revision]);
  useEffect(() => {
    if (dataSource !== 'live') return;
    const controller = new AbortController();
    for (const issue of JSON.parse(detailKey)) {
      if (Date.now() - (detailLoadedAt.current.get(issue) || 0) < TOPIC_REFRESH_MS) continue;
      setFailed((current) => {
        if (!current.has(issue)) return current;
        const next = new Set(current);
        next.delete(issue);
        return next;
      });
      const query = new URLSearchParams({ issue, named_only: '1', limit: '3', include_links: '1' });
      fetch(`/api/issue_participants?${query}`, { signal: controller.signal })
        .then((response) => {
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          return response.json();
        })
        .then((data) => {
          if (!controller.signal.aborted) {
            detailLoadedAt.current.set(issue, Date.now());
            setDetails((current) => ({ ...current, [issue]: data }));
          }
        })
        .catch(() => {
          if (!controller.signal.aborted) setFailed((current) => new Set(current).add(issue));
        });
    }
    return () => controller.abort();
  }, [dataSource, detailKey, refreshKey, revision]);

  const detail = details[topic?.name];
  return (
    <div className="terrain-page">
      <header className="terrain-header">
        <div>
          <h1>Peta Aktor Ruang Siber</h1>
          <p>{formatNumber.format(layout.zones.length)} wilayah isu · pengangkat dan interaksi terpantau</p>
        </div>
        <div className="terrain-header-actions">
          <select aria-label="Pilih isu pada peta" value={topic?.name || ''} onChange={(event) => {
            setSelection(event.target.value);
            setFocusRequest({ issue: event.target.value });
          }}>
            {!topic && <option value="">Pilih isu</option>}
            {catalogue.map((item) => <option key={item.name} value={item.name}>{item.title || title(item.name)}</option>)}
          </select>
          <button type="button" disabled={!topic} onClick={() => onOpenNetwork(topic.name)}>Buka graf jejaring ↗</button>
        </div>
      </header>
      {error && <div className="terrain-alert" role="alert">Gagal memuat peta ({error}). <button type="button" onClick={() => setRevision((v) => v + 1)}>Coba lagi</button></div>}
      <div className="terrain-layout">
        <section className="terrain-map" aria-label="Medan isu 3D">
          {layout.zones.length > 0
            ? <TerrainScene layout={layout} details={details} selected={topic?.name} focusRequest={focusRequest}
                onSelect={setSelection} onOpenAccount={onOpenProfile} />
            : <p className="terrain-empty">{loading ? 'Memuat medan isu…' : 'Belum ada unggahan untuk dipetakan.'}</p>}
          <div className="terrain-legend">
            <span>Ketinggian · engagement 24 jam</span>
            <span>Garis antaraktor · interaksi tercatat</span>
          </div>
        </section>
        <aside className="terrain-detail" aria-label="Detail wilayah isu">
          {topic && <>
            <span className="terrain-panel-label">Wilayah terpilih</span>
            <h2>{topic.title || title(topic.name)}</h2>
            <div className="terrain-metrics">
              <div><strong>{formatNumber.format(topic.engagement_24h || 0)}</strong><span>Engagement 24 jam</span></div>
              <div><strong>{formatNumber.format(topic.posts_collected || 0)}</strong><span>Unggahan terekam</span></div>
            </div>
            {failed.has(topic.name) && <p className="terrain-status">Aktor belum berhasil dimuat. <button type="button" onClick={() => setRevision((v) => v + 1)}>Coba lagi</button></p>}
            {!detail && !failed.has(topic.name) && <p className="terrain-status">
              {dataSource !== 'live' ? 'Peringkat aktor tersedia di Live API.'
                : topic.posts_collected > 0 ? 'Memuat aktor…' : 'Belum ada unggahan terekam.'}
            </p>}
            {detail && ACTOR_ROLES.map(([role, label, color]) => {
              const actors = rankedActors(detail, role).slice(0, role === 'amplifiers' ? 3 : 1);
              return (
                <section key={role} className="terrain-role" style={{ '--role-color': color }}>
                  <h3>{label}</h3>
                  {actors.length ? actors.map((actor) => (
                    <button type="button" key={actor.id} onClick={() => onOpenProfile(topic.name, actor.id)}>
                      <span>{actor.label}</span>
                      {role === 'amplifiers' && <small>{formatNumber.format(actor.reposts || 0)} penerusan · {formatNumber.format(actor.shares || 0)} dibagikan</small>}
                      {role === 'original' && <small>{formatNumber.format(actor.activity.original.engagement || 0)} engagement asli</small>}
                      <i aria-hidden="true">↗</i>
                    </button>
                  )) : <p>Belum terpantau</p>}
                </section>
              );
            })}
            <button className="terrain-profile-button" type="button" onClick={() => onOpenProfile(topic.name)}>Lihat profil keterlibatan isu ↗</button>
          </>}
        </aside>
      </div>
    </div>
  );
}
