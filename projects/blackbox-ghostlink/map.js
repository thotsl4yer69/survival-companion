// BLACKBOX offline vector map: MapLibre GL + PMTiles archives from the Vault, Protomaps dark basemap.
// Loaded on demand by app.js (import('/map.js')) when the Waypoints tab opens. Everything comes from this
// origin: libraries, fonts and sprites from /vendor/, tiles by Range requests to a signed /library/d/ link.
import * as maplibregl from '/vendor/maplibre/maplibre-gl.mjs';

let map = null;
let current = null;
let pickHandler = null;
let waypoints = { type: 'FeatureCollection', features: [] };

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

function styleFor(info, glyphs, sprite) {
  const origin = location.origin;
  return {
    version: 8,
    glyphs: origin + glyphs,
    sprite: origin + sprite,
    sources: {
      protomaps: { type: 'vector', url: 'pmtiles://' + origin + info.url, attribution: info.attribution || '© OpenStreetMap' },
    },
    layers: window.basemaps.layers('protomaps', window.basemaps.namedFlavor('dark'), { lang: 'en' }),
  };
}

function addOverlay() {
  if (!map.getSource('waypoints')) map.addSource('waypoints', { type: 'geojson', data: waypoints });
  if (!map.getLayer('waypoints-dot')) {
    map.addLayer({ id: 'waypoints-dot', type: 'circle', source: 'waypoints',
      paint: { 'circle-radius': 7, 'circle-color': ['match', ['get', 'kind'], 'hazard', '#ff8b73', 'water', '#76c8e5', 'shelter', '#d8bf6c', '#9ce1af'],
               'circle-stroke-color': '#0b1416', 'circle-stroke-width': 2 } });
    map.addLayer({ id: 'waypoints-label', type: 'symbol', source: 'waypoints',
      layout: { 'text-field': ['get', 'name'], 'text-font': ['Noto Sans Medium'], 'text-size': 12, 'text-offset': [0, 1.2], 'text-anchor': 'top' },
      paint: { 'text-color': '#eef5f1', 'text-halo-color': '#0b1416', 'text-halo-width': 1.5 } });
  }
}

function inside(b, lon, lat) { return lon >= b[0] && lon <= b[2] && lat >= b[1] && lat <= b[3]; }

export async function show(container, info, catalog, points) {
  await prepare();
  setWaypoints(points || []);
  const b = info.bounds;
  const first = waypoints.features.find(f => inside(b, ...f.geometry.coordinates));
  const center = first ? first.geometry.coordinates : (inside(b, info.center[0], info.center[1]) ? info.center : [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]);
  const span = Math.max(b[2] - b[0], b[3] - b[1]);
  const zoom = first ? Math.min(info.maxzoom, 13) : Math.max(info.minzoom, Math.min(info.maxzoom - 1, Math.round(Math.log2(360 / Math.max(span, 0.01)))));
  const style = styleFor(info, catalog.glyphs, catalog.sprite);
  if (!map) {
    map = new maplibregl.Map({ container, style, center, zoom, maxZoom: Math.min(info.maxzoom + 3, 18),
      attributionControl: { compact: true }, fadeDuration: 0 });
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), 'top-right');
    map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-left');
    map.on('style.load', addOverlay);
    map.on('click', e => { if (pickHandler) pickHandler(e.lngLat.lat, e.lngLat.lng); });
  } else if (!current || current.file !== info.file || current.url !== info.url) {
    map.setStyle(style);
    if (!current || current.file !== info.file) {
      map.setMaxZoom(Math.min(info.maxzoom + 3, 18));
      map.jumpTo({ center, zoom });
    }
  }
  map.setMaxBounds(span < 300 ? [[b[0] - span * 0.25, b[1] - span * 0.25], [b[2] + span * 0.25, b[3] + span * 0.25]] : null);
  current = info;
  return map;
}

export function setWaypoints(points) {
  waypoints = { type: 'FeatureCollection', features: points.filter(p => Number.isFinite(p.longitude) && Number.isFinite(p.latitude)).map(p => ({
    type: 'Feature', geometry: { type: 'Point', coordinates: [p.longitude, p.latitude] },
    properties: { name: String(p.name || ''), kind: String(p.category || '') } })) };
  if (map && map.getSource('waypoints')) map.getSource('waypoints').setData(waypoints);
}

export function onPick(handler) { pickHandler = handler; }

export function state() {
  if (!map) return null;
  const c = map.getCenter();
  return { loaded: map.loaded(), zoom: map.getZoom(), center: [c.lng, c.lat], tilesLoaded: map.areTilesLoaded(),
           layers: map.getStyle().layers.length, file: current && current.file,
           waypointCount: waypoints.features.length,
           sourceUrl: map.getStyle().sources.protomaps?.url };
}
