// BLACKBOX offline map: MapLibre GL + every PMTiles map in the Vault, stacked into one seamless map.
// Loaded on demand by app.js (import('/map.js')) when the Map page opens. Everything comes from this origin:
// libraries, fonts and sprites from /vendor/, tiles by Range requests to signed /library/d/ links.
//
// Stacking: the least detailed map (world) is drawn first and each more detailed map on top. A detailed map's
// land and water fills are opaque wherever it has tiles, so inside its area it covers the coarser maps and
// outside its area the coarser maps show through. Symbol placement runs from the top layer down, so the
// detailed map's labels always win.
import * as maplibregl from '/vendor/maplibre/maplibre-gl.mjs';

let map = null;
let files = '';            // the set of map files the current style was built from
let flavor = 'dark';
let catalog = null;
const handlers = { pick: null, move: null, popup: null };
const data = {
  waypoints: fc([]), results: fc([]), pin: fc([]), me: fc([]), aircraft: fc([]), measure: fc([]),
};
let measuring = false;
let measurePts = [];
let popup = null;

function fc(features) { return { type: 'FeatureCollection', features }; }
function point(lon, lat, props) { return { type: 'Feature', geometry: { type: 'Point', coordinates: [lon, lat] }, properties: props || {} }; }
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }

function loadScript(src) {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[data-vendor="${src}"]`)) return resolve();
    const s = document.createElement('script');
    s.src = src; s.dataset.vendor = src;
    s.onload = () => resolve(); s.onerror = () => reject(new Error('Could not load ' + src));
    document.head.appendChild(s);
  });
}

let ready = null;
function prepare() {
  if (!ready) {
    ready = Promise.all([loadScript('/vendor/pmtiles/pmtiles.js'), loadScript('/vendor/basemaps/basemaps.js')]).then(() => {
      const protocol = new window.pmtiles.Protocol();
      maplibregl.addProtocol('pmtiles', protocol.tile);
    });
  }
  return ready;
}

// ---- geometry helpers shared with app.js
export function distanceKm(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, dp = (lat2 - lat1) * r, dl = (lon2 - lon1) * r;
  const a = Math.sin(dp / 2) ** 2 + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(dl / 2) ** 2;
  return 6371.0088 * 2 * Math.asin(Math.min(1, Math.sqrt(a)));
}
export function bearing(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, dl = (lon2 - lon1) * r;
  const y = Math.sin(dl) * Math.cos(lat2 * r);
  const x = Math.cos(lat1 * r) * Math.sin(lat2 * r) - Math.sin(lat1 * r) * Math.cos(lat2 * r) * Math.cos(dl);
  return (Math.atan2(y, x) / r + 360) % 360;
}
const COMPASS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
export function compass(deg) { return COMPASS[Math.round(((deg % 360) + 360) % 360 / 22.5) % 16]; }
export function fmtDistance(km) { return km < 1 ? `${Math.round(km * 1000)} m` : km < 20 ? `${km.toFixed(1)} km` : `${Math.round(km)} km`; }

// Latitude/longitude (GDA2020/WGS84, which agree to about 2 m) to UTM / MGA2020 grid coordinates.
// Transverse Mercator by the Krüger series to the 6th order (Karney 2011): millimetre accuracy within a zone.
export function toGrid(lat, lon) {
  if (!(lat >= -80 && lat <= 84)) return null;
  const zone = Math.min(60, Math.floor((lon + 180) / 6) + 1);
  const lon0 = (zone - 1) * 6 - 180 + 3;
  const a = 6378137, f = 1 / 298.257222101, k0 = 0.9996;          // GRS80, as MGA2020
  const n = f / (2 - f), n2 = n * n, n3 = n2 * n, n4 = n3 * n, n5 = n4 * n, n6 = n5 * n;
  const A = a / (1 + n) * (1 + n2 / 4 + n4 / 64 + n6 / 256);
  const alpha = [n / 2 - 2 * n2 / 3 + 5 * n3 / 16 + 41 * n4 / 180 - 127 * n5 / 288 + 7891 * n6 / 37800,
    13 * n2 / 48 - 3 * n3 / 5 + 557 * n4 / 1440 + 281 * n5 / 630 - 1983433 * n6 / 1935360,
    61 * n3 / 240 - 103 * n4 / 140 + 15061 * n5 / 26880 + 167603 * n6 / 181440,
    49561 * n4 / 161280 - 179 * n5 / 168 + 6601661 * n6 / 7257600,
    34729 * n5 / 80640 - 3418889 * n6 / 1995840,
    212378941 * n6 / 319334400];
  const r = Math.PI / 180, phi = lat * r, lam = (lon - lon0) * r;
  const e = Math.sqrt(f * (2 - f));
  const tau = Math.tan(phi), sigma = Math.sinh(e * Math.atanh(e * tau / Math.sqrt(1 + tau * tau)));
  const taup = tau * Math.sqrt(1 + sigma * sigma) - sigma * Math.sqrt(1 + tau * tau);
  const xip = Math.atan2(taup, Math.cos(lam)), etap = Math.asinh(Math.sin(lam) / Math.sqrt(taup * taup + Math.cos(lam) ** 2));
  let xi = xip, eta = etap;
  for (let j = 1; j <= 6; j++) {
    xi += alpha[j - 1] * Math.sin(2 * j * xip) * Math.cosh(2 * j * etap);
    eta += alpha[j - 1] * Math.cos(2 * j * xip) * Math.sinh(2 * j * etap);
  }
  const easting = 500000 + k0 * A * eta;
  const northing = (lat < 0 ? 10000000 : 0) + k0 * A * xi;
  return { zone, easting, northing, south: lat < 0 };
}
export function gridText(lat, lon) {
  const g = toGrid(lat, lon);
  if (!g) return '';
  const e = Math.round(g.easting).toString().padStart(6, '0'), n = Math.round(g.northing).toString().padStart(7, '0');
  // Australian maps and emergency services use the Map Grid of Australia (MGA2020): UTM zones on GRS80.
  if (lat > -45 && lat < -9 && lon > 108 && lon < 160) return `MGA zone ${g.zone} · ${e} E ${n} N`;
  const band = 'CDEFGHJKLMNPQRSTUVWX'[Math.min(19, Math.floor((lat + 80) / 8))];
  return `UTM ${g.zone}${band} · ${e} E ${n} N`;
}
export function latLonText(lat, lon) { return `${lat.toFixed(5)}, ${lon.toFixed(5)}`; }

// ---- style
function buildStyle(cat) {
  const origin = location.origin;
  const ordered = [...cat.maps].sort((x, y) => (x.maxzoom - y.maxzoom) || ((y.area || 0) - (x.area || 0)));
  const sources = {}, layers = [];
  const named = window.basemaps.namedFlavor(flavor);
  ordered.forEach((m, i) => {
    const id = 'm' + i;
    sources[id] = { type: 'vector', url: 'pmtiles://' + origin + m.url, attribution: m.attribution || '© OpenStreetMap contributors' };
    for (const l of window.basemaps.layers(id, named, { lang: 'en' })) {
      if (l.type === 'background' && i > 0) continue;
      layers.push({ ...l, id: `${id}:${l.id}` });
    }
  });
  return {
    version: 8,
    glyphs: origin + cat.glyphs,
    sprite: origin + cat.sprite.replace(/\/(dark|light)$/, '/' + flavor),
    sources, layers,
  };
}

function planeImage() {
  const size = 48, c = document.createElement('canvas');
  c.width = c.height = size;
  const g = c.getContext('2d');
  g.translate(size / 2, size / 2);
  g.beginPath();
  g.moveTo(0, -20); g.lineTo(5, -4); g.lineTo(19, 4); g.lineTo(19, 8); g.lineTo(5, 4); g.lineTo(3, 15);
  g.lineTo(8, 19); g.lineTo(8, 21); g.lineTo(0, 18); g.lineTo(-8, 21); g.lineTo(-8, 19); g.lineTo(-3, 15);
  g.lineTo(-5, 4); g.lineTo(-19, 8); g.lineTo(-19, 4); g.lineTo(-5, -4); g.closePath();
  g.fillStyle = '#9ccbea'; g.strokeStyle = '#0b1210'; g.lineWidth = 2.5; g.stroke(); g.fill();
  return g.getImageData(0, 0, size, size);
}

const CATEGORY_COLOUR = ['match', ['get', 'category'], 'hazard', '#f2665b', 'water', '#9ccbea', 'shelter', '#f4b63f',
  'supply', '#6cc08b', 'rendezvous', '#d6b4f5', '#eef1ea'];
const HALO = () => (flavor === 'dark' ? '#0b1210' : '#ffffff');
const INK = () => (flavor === 'dark' ? '#eef1ea' : '#16201b');

function addOverlay() {
  for (const [id, fcData] of Object.entries(data)) {
    if (!map.getSource('bb-' + id)) map.addSource('bb-' + id, { type: 'geojson', data: fcData });
  }
  if (!map.hasImage('bb-plane')) map.addImage('bb-plane', planeImage(), { pixelRatio: 2 });
  const font = ['Noto Sans Medium'];
  const add = l => { if (!map.getLayer(l.id)) map.addLayer(l); };
  add({ id: 'bb-measure-line', type: 'line', source: 'bb-measure', filter: ['==', ['geometry-type'], 'LineString'],
    paint: { 'line-color': '#f4b63f', 'line-width': 3, 'line-dasharray': [2, 1.5] } });
  add({ id: 'bb-measure-pt', type: 'circle', source: 'bb-measure', filter: ['==', ['geometry-type'], 'Point'],
    paint: { 'circle-radius': 4.5, 'circle-color': '#f4b63f', 'circle-stroke-color': HALO(), 'circle-stroke-width': 2 } });
  add({ id: 'bb-me-accuracy', type: 'circle', source: 'bb-me',
    paint: { 'circle-radius': ['interpolate', ['exponential', 2], ['zoom'], 0, 0, 20,
      ['/', ['*', ['get', 'accuracy'], 1048576], ['*', 156543.03, ['cos', ['*', ['get', 'lat'], 0.0174533]]]]],
             'circle-color': '#9ccbea', 'circle-opacity': 0.14, 'circle-stroke-color': '#9ccbea', 'circle-stroke-width': 1, 'circle-stroke-opacity': 0.5 } });
  add({ id: 'bb-me', type: 'circle', source: 'bb-me',
    paint: { 'circle-radius': 7, 'circle-color': '#4aa3df', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 3 } });
  add({ id: 'bb-results', type: 'circle', source: 'bb-results',
    paint: { 'circle-radius': 6, 'circle-color': '#f4b63f', 'circle-stroke-color': HALO(), 'circle-stroke-width': 2 } });
  add({ id: 'bb-results-label', type: 'symbol', source: 'bb-results',
    layout: { 'text-field': ['get', 'name'], 'text-font': font, 'text-size': 12, 'text-offset': [0, 1.1], 'text-anchor': 'top', 'text-optional': true },
    paint: { 'text-color': INK(), 'text-halo-color': HALO(), 'text-halo-width': 1.6 } });
  add({ id: 'bb-waypoints', type: 'circle', source: 'bb-waypoints',
    paint: { 'circle-radius': 8, 'circle-color': CATEGORY_COLOUR, 'circle-stroke-color': HALO(), 'circle-stroke-width': 2.5 } });
  add({ id: 'bb-waypoints-label', type: 'symbol', source: 'bb-waypoints',
    layout: { 'text-field': ['get', 'name'], 'text-font': font, 'text-size': 13, 'text-offset': [0, 1.2], 'text-anchor': 'top' },
    paint: { 'text-color': INK(), 'text-halo-color': HALO(), 'text-halo-width': 1.8 } });
  add({ id: 'bb-pin', type: 'circle', source: 'bb-pin',
    paint: { 'circle-radius': 10, 'circle-color': '#f2665b', 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 3 } });
  add({ id: 'bb-aircraft', type: 'symbol', source: 'bb-aircraft',
    layout: { 'icon-image': 'bb-plane', 'icon-rotate': ['coalesce', ['get', 'track'], 0], 'icon-rotation-alignment': 'map',
              'icon-allow-overlap': true, 'text-field': ['get', 'label'], 'text-font': font, 'text-size': 11,
              'text-offset': [0, 1.5], 'text-anchor': 'top', 'text-optional': true },
    paint: { 'text-color': '#9ccbea', 'text-halo-color': HALO(), 'text-halo-width': 1.5 } });
}

const VIEW_KEY = 'blackbox_map_view';
function savedView() {
  try { const v = JSON.parse(localStorage.getItem(VIEW_KEY) || 'null'); if (v && Number.isFinite(v.zoom)) return v; } catch (e) { /* private mode */ }
  return null;
}
function saveView() {
  try { const c = map.getCenter(); localStorage.setItem(VIEW_KEY, JSON.stringify({ center: [c.lng, c.lat], zoom: map.getZoom() })); } catch (e) { /* ignore */ }
}

function startView(cat, points) {
  const saved = savedView();
  if (saved) return saved;
  const first = points.find(p => Number.isFinite(p.longitude) && Number.isFinite(p.latitude));
  if (first) return { center: [first.longitude, first.latitude], zoom: 13 };
  const best = cat.maps[0];                       // most detailed map first
  const b = best.bounds, span = Math.max(b[2] - b[0], b[3] - b[1]);
  const c = best.center && best.center.length >= 2 ? best.center.slice(0, 2) : [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
  return { center: c, zoom: Math.max(1, Math.min(12, Math.round(Math.log2(360 / Math.max(span, 0.01))) + 1)) };
}

function popupHtml(kind, p, lngLat) {
  const where = latLonText(lngLat.lat, lngLat.lng), grid = gridText(lngLat.lat, lngLat.lng);
  if (kind === 'waypoint') {
    return `<strong>${esc(p.name)}</strong><small>${esc(p.category)}</small>${p.notes ? `<p>${esc(p.notes)}</p>` : ''}
      <small>${esc(where)}<br>${esc(grid)}</small>
      <div class="actions"><button class="btn slim" type="button" data-wp-delete="${Number(p.id)}">Delete waypoint</button></div>`;
  }
  if (kind === 'aircraft') {
    return `<strong>${esc(p.callsign || p.icao)}</strong><small>ICAO ${esc(p.icao)}</small>
      <small>${p.altitude_ft != null ? esc(Math.round(p.altitude_ft) + ' ft') : 'Altitude unknown'}${p.speed_kt != null ? ' · ' + esc(Math.round(p.speed_kt) + ' kt') : ''}${p.track != null ? ' · ' + esc(Math.round(p.track) + '°') : ''}</small>
      <small>Last heard ${esc(p.age_s)} s ago</small>`;
  }
  return `<strong>${esc(p.name)}</strong><small>${esc([p.label, p.near, p.area].filter(Boolean).join(', '))}</small>
    <small>${esc(where)}<br>${esc(grid)}</small>
    <div class="actions"><button class="btn slim" type="button" data-save-place="${esc(JSON.stringify({ name: p.name, lat: lngLat.lat, lon: lngLat.lng, kind: p.kind || '' }))}">Save as waypoint</button>
    <button class="btn slim" type="button" data-set-me="${esc(JSON.stringify({ lat: lngLat.lat, lon: lngLat.lng }))}">I am here</button></div>`;
}

function openPopup(kind, feature) {
  const [lon, lat] = feature.geometry.coordinates;
  if (popup) popup.remove();
  popup = new maplibregl.Popup({ closeButton: true, maxWidth: '280px', className: 'bb-popup' })
    .setLngLat([lon, lat]).setHTML(popupHtml(kind, feature.properties, { lat, lng: lon })).addTo(map);
}

function onClick(e) {
  if (measuring) {
    measurePts.push([e.lngLat.lng, e.lngLat.lat]);
    drawMeasure();
    return;
  }
  const layers = ['bb-aircraft', 'bb-waypoints', 'bb-pin', 'bb-results'].filter(id => map.getLayer(id));
  const hit = map.queryRenderedFeatures(e.point, { layers })[0];
  if (hit) {
    const kind = hit.layer.id === 'bb-waypoints' ? 'waypoint' : hit.layer.id === 'bb-aircraft' ? 'aircraft' : 'place';
    openPopup(kind, hit);
    return;
  }
  if (handlers.pick) handlers.pick(e.lngLat.lat, e.lngLat.lng);
}

export async function show(container, cat, points) {
  await prepare();
  catalog = cat;
  try { flavor = localStorage.getItem('blackbox_map_flavor') === 'light' ? 'light' : 'dark'; } catch (e) { flavor = 'dark'; }
  setWaypoints(points || []);
  const key = cat.maps.map(m => m.file).sort().join('|');
  if (!map) {
    const view = startView(cat, points || []);
    map = new maplibregl.Map({ container, style: buildStyle(cat), center: view.center, zoom: view.zoom, maxZoom: 18,
      attributionControl: { compact: true }, fadeDuration: 0, dragRotate: false, pitchWithRotate: false });
    map.touchZoomRotate.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ unit: 'metric', maxWidth: 140 }), 'bottom-left');
    map.on('style.load', addOverlay);
    map.on('click', onClick);
    map.on('mousemove', e => { if (handlers.move) handlers.move(e.lngLat.lat, e.lngLat.lng, 'pointer'); });
    map.on('moveend', () => { saveView(); if (handlers.move) { const c = map.getCenter(); handlers.move(c.lat, c.lng, 'centre'); } });
    for (const id of ['bb-waypoints', 'bb-results', 'bb-pin', 'bb-aircraft']) {
      map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', id, () => { map.getCanvas().style.cursor = measuring ? 'crosshair' : ''; });
    }
    files = key;
  } else if (key !== files) {
    map.setStyle(buildStyle(cat));
    files = key;
  } else {
    // Same maps: apply renewed signed links (the server keeps a link stable for an hour, so this is rare).
    const ordered = [...cat.maps].sort((x, y) => (x.maxzoom - y.maxzoom) || ((y.area || 0) - (x.area || 0)));
    ordered.forEach((m, i) => {
      const src = map.getSource('m' + i), url = 'pmtiles://' + location.origin + m.url;
      if (src && src.url !== url && typeof src.setUrl === 'function') src.setUrl(url);
    });
  }
  map.resize();
  return map;
}

export function setFlavor(name) {
  flavor = name === 'light' ? 'light' : 'dark';
  try { localStorage.setItem('blackbox_map_flavor', flavor); } catch (e) { /* ignore */ }
  if (map && catalog) map.setStyle(buildStyle(catalog));
  return flavor;
}
export function getFlavor() { return flavor; }

function update(id) { if (map && map.getSource('bb-' + id)) map.getSource('bb-' + id).setData(data[id]); }

export function setWaypoints(points) {
  data.waypoints = fc(points.filter(p => Number.isFinite(Number(p.longitude)) && Number.isFinite(Number(p.latitude)))
    .map(p => point(Number(p.longitude), Number(p.latitude), { id: p.id, name: String(p.name || ''), category: String(p.category || ''), notes: String(p.notes || '') })));
  update('waypoints');
}
export function setResults(list) {
  data.results = fc((list || []).map(r => point(r.lon, r.lat, { name: r.name, label: r.label, near: r.near || '', area: r.area || '', kind: r.kind || '' })));
  update('results');
}
export function setPin(place) {
  data.pin = fc(place ? [point(place.lon, place.lat, { name: place.name || 'Dropped pin', label: place.label || '', near: place.near || '', area: place.area || '', kind: place.kind || '' })] : []);
  update('pin');
  if (place && map) openPopup('place', data.pin.features[0]);
}
export function setPosition(pos) {
  data.me = fc(pos ? [point(pos.lon, pos.lat, { lat: pos.lat, accuracy: Math.max(0, Number(pos.accuracy) || 0) })] : []);
  update('me');
}
export function setAircraft(list) {
  data.aircraft = fc((list || []).filter(a => Number.isFinite(a.lat) && Number.isFinite(a.lon)).map(a => point(a.lon, a.lat, {
    icao: a.icao, callsign: a.callsign || '', track: a.track ?? 0, altitude_ft: a.altitude_ft ?? null, speed_kt: a.speed_kt ?? null,
    age_s: a.age_s ?? 0, label: [a.callsign || a.icao, a.altitude_ft != null ? Math.round(a.altitude_ft / 100) * 100 + ' ft' : ''].filter(Boolean).join(' '),
  })));
  update('aircraft');
}

export function flyTo(lat, lon, zoom) {
  if (!map) return;
  map.flyTo({ center: [lon, lat], zoom: zoom ?? Math.max(map.getZoom(), 14), essential: true, speed: 1.6 });
}
export function fitTo(points) {
  if (!map || !points.length) return;
  if (points.length === 1) return flyTo(points[0].lat, points[0].lon, 14);
  const lats = points.map(p => p.lat), lons = points.map(p => p.lon);
  map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 60, maxZoom: 15, duration: 800 });
}
export function centre() { if (!map) return null; const c = map.getCenter(); return { lat: c.lat, lon: c.lng }; }

function drawMeasure() {
  const feats = measurePts.map(([lon, lat]) => point(lon, lat));
  if (measurePts.length > 1) feats.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: measurePts }, properties: {} });
  data.measure = fc(feats);
  update('measure');
  if (handlers.measure) handlers.measure(measureTotal(), measurePts.length);
}
function measureTotal() {
  let km = 0;
  for (let i = 1; i < measurePts.length; i++) km += distanceKm(measurePts[i - 1][1], measurePts[i - 1][0], measurePts[i][1], measurePts[i][0]);
  return km;
}
export function setMeasuring(on) {
  measuring = !!on;
  if (!measuring) { measurePts = []; drawMeasure(); }
  if (map) map.getCanvas().style.cursor = measuring ? 'crosshair' : '';
  return measuring;
}
export function undoMeasure() { measurePts.pop(); drawMeasure(); }

export function onPick(fn) { handlers.pick = fn; }
export function onMove(fn) { handlers.move = fn; }
export function onMeasure(fn) { handlers.measure = fn; }
export function closePopup() { if (popup) { popup.remove(); popup = null; } }

export function state() {
  if (!map) return null;
  const c = map.getCenter();
  const style = map.getStyle();
  return { loaded: map.loaded(), zoom: map.getZoom(), center: [c.lng, c.lat], tilesLoaded: map.areTilesLoaded(),
           layers: style.layers.length, sources: Object.keys(style.sources).filter(s => /^m\d+$/.test(s)).length,
           files, flavor, waypointCount: data.waypoints.features.length, aircraftCount: data.aircraft.features.length,
           resultCount: data.results.features.length, measuring, overlay: !!map.getLayer('bb-waypoints'),
           pin: data.pin.features.length, me: data.me.features.length,
           sourceUrl: (() => { const ids = Object.keys(style.sources).filter(x => /^m\d+$/.test(x)).sort(); const top = map.getSource(ids[ids.length - 1]); return top && top.url; })() };
}
