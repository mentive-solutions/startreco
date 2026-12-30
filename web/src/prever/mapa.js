// Mapa do Prever. Enquanto a pessoa escolhe, ele fica travado e só responde a toques; depois da previsão, zoom e arraste ficam livres
// dentro da área prevista, com uma margem.
import * as maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { emVolta, LADO, retangulo } from './areas.js';
import { ESCALA, pinta } from './pintura.js';

maplibregl.setWorkerUrl(workerUrl);

export const BRASIL = [-74, -34, -34, 5.5];
const GESTOS = ['dragPan', 'scrollZoom', 'boxZoom', 'doubleClickZoom', 'touchZoomRotate', 'keyboard'];
const VAZIO = { type: 'FeatureCollection', features: [] };
const AZUL = '#1d4ed8', CINZA = '#64748b', TINTA = '#0f172a';
// Alagamento previsto, do claro ao escuro: [cor, opacidade]. Sobre o mapa cinza dão #ee857d, #ca4444 e #782323, as cores .g1, .g2 e .g3 da legenda,
// que se distinguem entre si e do azul também para quem não distingue vermelho de verde.
const VERMELHOS = [['#f32113', 0.5], ['#c01010', 0.76], ['#640000', 0.85]];
const sobre = ['boolean', ['feature-state', 'sobre'], false], ativo = ['boolean', ['get', 'ativo'], false], grau = ['to-number', ['get', 'grau'], 0];
const porGrau = (k, resto) => ['match', grau, ...VERMELHOS.flatMap((v, i) => [i + 1, v[k]]), resto];
const cantos = ([w, s, e, n]) => [[w, n], [e, n], [e, s], [w, s]];

const ESTILO = {
  version: 8,
  sources: {
    osm: { type: 'raster', tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 18, attribution: '© colaboradores do <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' },
    divisoes: { type: 'geojson', data: VAZIO, promoteId: 'codarea' },
    blocos: { type: 'geojson', data: VAZIO, promoteId: 'n' },
    cidade: { type: 'geojson', data: VAZIO },
    foraCidade: { type: 'geojson', data: VAZIO },
    quadro: { type: 'geojson', data: VAZIO },
    foraQuadro: { type: 'geojson', data: VAZIO },
  },
  layers: [
    { id: 'osm', type: 'raster', source: 'osm', paint: { 'raster-saturation': -0.75, 'raster-contrast': -0.05 } },
    { id: 'fora-cidade', type: 'fill', source: 'foraCidade', paint: { 'fill-color': '#f1f5f9', 'fill-opacity': 0.42 } },
    { id: 'fora-quadro', type: 'fill', source: 'foraQuadro', paint: { 'fill-color': '#cbd5e1', 'fill-opacity': 0.62 } },
    { id: 'divisoes', type: 'fill', source: 'divisoes', paint: { 'fill-color': porGrau(0, ['case', ativo, AZUL, CINZA]), 'fill-opacity': ['case', ['all', sobre, ['>', grau, 0]], 0.92, porGrau(1, ['case', ativo, ['case', sobre, 0.5, 0.26], ['case', sobre, 0.4, 0.3]])] } },
    { id: 'divisoes-linha', type: 'line', source: 'divisoes', paint: { 'line-color': ['case', ativo, '#1e3a8a', '#f8fafc'], 'line-width': ['case', sobre, 2.5, 0.9] } },
    { id: 'blocos', type: 'fill', source: 'blocos', paint: { 'fill-color': AZUL, 'fill-opacity': ['case', sobre, 0.45, 0.2] } },
    { id: 'blocos-linha', type: 'line', source: 'blocos', paint: { 'line-color': '#1e3a8a', 'line-width': ['case', sobre, 3, 1.5] } },
    { id: 'cidade-linha', type: 'line', source: 'cidade', layout: { 'line-join': 'round' }, paint: { 'line-color': TINTA, 'line-width': 2, 'line-dasharray': [3, 1.5] } },
    { id: 'quadro-linha', type: 'line', source: 'quadro', layout: { 'line-join': 'round' }, paint: { 'line-color': AZUL, 'line-width': 3 } },
  ],
};

/** aoEscolher(tipo, chave): tocaram numa divisão ('divisao', código) ou num bloco ('bloco', número). oQueHa(lon, lat): texto do ponto tocado. */
export function criaMapa(container, { aoEscolher, oQueHa }) {
  const mapa = new maplibregl.Map({
    container, style: ESTILO, bounds: BRASIL, fitBoundsOptions: { padding: 12 }, maxZoom: 17, dragRotate: false, touchPitch: false, renderWorldCopies: false, attributionControl: { compact: true },
    locale: { 'NavigationControl.ZoomIn': 'Aproximar', 'NavigationControl.ZoomOut': 'Afastar', 'AttributionControl.ToggleAttribution': 'Mostrar os créditos do mapa', 'Map.Title': 'Mapa', 'Popup.Close': 'Fechar' },
  });
  const zoom = new maplibregl.NavigationControl({ showCompass: false });
  const dica = new maplibregl.Popup({ closeButton: false, closeOnClick: false, className: 'dica', offset: 10 });
  const ficha = new maplibregl.Popup({ className: 'ficha', maxWidth: '260px' });
  const tela = document.createElement('canvas'); tela.width = tela.height = LADO * ESCALA;
  const ctx = tela.getContext('2d'), imagem = ctx.createImageData(tela.width, tela.height), pontos = new Uint32Array(imagem.data.buffer);
  const pronto = new Promise((ok) => { mapa.once('style.load', ok); });
  let livre = false, alvo = { caixa: BRASIL, folga: 12 }, marcas = [], destaque = null, dia = null, periodo = 12, mexeu = false;

  // data-desenho: 'pronto' quando tudo o que foi pedido já está na tela. Antes disso um toque pode não achar o estado ou a cidade.
  const desenho = (como) => { mapa.getContainer().dataset.desenho = como; };
  for (const ev of ['movestart', 'dataloading']) mapa.on(ev, () => desenho('andando'));
  mapa.on('idle', () => desenho('pronto'));
  const poe = (fonte, dado) => { desenho('andando'); mapa.getSource(fonte).setData(dado || VAZIO); };
  const gestos = (liga) => { GESTOS.forEach((g) => mapa[g][liga ? 'enable' : 'disable']()); if (liga) mapa.touchZoomRotate.disableRotation(); };
  gestos(false);
  const enquadra = (duration) => mapa.fitBounds(alvo.caixa, { padding: Math.min(alvo.folga, mapa.getContainer().clientHeight / 24), duration, maxZoom: 14 });

  function margem() { // a área prevista cabe inteira na tela; dali para fora, só mais um pouco
    const b = mapa.getBounds(), dx = (b.getEast() - b.getWest()) * 0.06, dy = (b.getNorth() - b.getSouth()) * 0.06;
    mapa.setMaxBounds([[b.getWest() - dx, b.getSouth() - dy], [b.getEast() + dx, b.getNorth() + dy]]);
  }
  function redesenha() {
    pinta(dia, pontos, periodo); ctx.putImageData(imagem, 0, 0);
    const f = mapa.getSource('faixas');
    if (f) { f.play(); mapa.once('render', () => { if (mapa.getSource('faixas') === f) f.pause(); }); }
  }
  mapa.on('zoomend', () => { // de perto, riscos mais juntos: o amarelo continua hachurado
    const z = mapa.getZoom(), novo = z < 13 ? 12 : z < 14.5 ? 6 : 3;
    if (novo !== periodo) { periodo = novo; if (dia) redesenha(); }
  });
  mapa.on('resize', () => {
    if (!livre) { enquadra(0); return; }
    const center = mapa.getCenter(), z = mapa.getZoom();
    mapa.setMaxBounds(null); enquadra(0); margem();
    if (mexeu) mapa.jumpTo({ center, zoom: z }); // quem já aproximou continua onde estava
  });
  mapa.on('movestart', (e) => { if (livre && e.originalEvent) mexeu = true; });

  // ---------- toque e ponteiro ----------
  const realca = (novo) => {
    if (destaque && mapa.getSource(destaque.source)) mapa.setFeatureState(destaque, { sobre: false });
    destaque = novo;
    if (novo) mapa.setFeatureState(novo, { sobre: true });
  };
  for (const camada of ['divisoes', 'blocos']) {
    mapa.on('mousemove', camada, (e) => {
      const f = e.features[0];
      if (!destaque || destaque.source !== camada || destaque.id !== f.id) realca({ source: camada, id: f.id });
      mapa.getCanvas().style.cursor = f.properties.ativo || camada === 'blocos' ? 'pointer' : 'help';
      if (f.properties.nome) dica.setLngLat(e.lngLat).setText(f.properties.nome).addTo(mapa);
    });
    mapa.on('mouseleave', camada, () => { realca(null); dica.remove(); mapa.getCanvas().style.cursor = ''; });
    mapa.on('click', camada, (e) => { dica.remove(); aoEscolher(camada === 'blocos' ? 'bloco' : 'divisao', camada === 'blocos' ? e.features[0].properties.n : String(e.features[0].properties.codarea)); });
  }
  mapa.on('click', (e) => {
    const texto = livre && oQueHa(e.lngLat.lng, e.lngLat.lat);
    if (texto) ficha.setLngLat(e.lngLat).setText(texto).addTo(mapa);
  });

  return {
    pronto,
    /** Estados ou cidades para escolher (GeoJSON com codarea, nome, ativo e grau, a cor de 0 a 3), ou nada. */
    divisoes(geo) { realca(null); dica.remove(); poe('divisoes', geo); },
    /** Blocos de uma cidade grande: [{ n, nome, geo, ponto, grau }]. Cada número é um botão de verdade, para teclado e leitor de tela. */
    blocos(lista = []) {
      realca(null); dica.remove(); marcas.forEach((m) => m.remove());
      poe('blocos', { type: 'FeatureCollection', features: lista.map((b) => ({ type: 'Feature', properties: { n: b.n, nome: b.nome }, geometry: b.geo })) });
      marcas = lista.map((b) => {
        const el = Object.assign(document.createElement('button'), { type: 'button', className: `marca-bloco g${b.grau || 0}`, textContent: b.n });
        el.setAttribute('aria-label', b.nome);
        el.addEventListener('click', (e) => { e.stopPropagation(); aoEscolher('bloco', b.n); });
        return new maplibregl.Marker({ element: el }).setLngLat(b.ponto).addTo(mapa);
      });
    },
    cidade(geo) { poe('cidade', geo); },
    /** Área escolhida: o quadro em destaque e o resto apagado. */
    area(caixa, geo) {
      const r = caixa && retangulo(caixa);
      poe('quadro', r); poe('foraQuadro', r && emVolta(r)); poe('foraCidade', caixa && geo && emVolta(geo));
    },
    /** Previsão de um dia no quadro, ou nada. */
    faixas(classes, caixa) {
      if (!classes) { dia = null; ficha.remove(); if (mapa.getLayer('faixas')) { mapa.removeLayer('faixas'); mapa.removeSource('faixas'); } return; }
      dia = classes; redesenha();
      if (!mapa.getSource('faixas')) {
        mapa.addSource('faixas', { type: 'canvas', canvas: tela, coordinates: cantos(caixa), animate: false });
        mapa.addLayer({ id: 'faixas', type: 'raster', source: 'faixas', paint: { 'raster-fade-duration': 0 } }, 'fora-cidade');
      }
      ficha.remove();
    },
    trava(caixa, folga = 24) {
      if (livre) { livre = false; mapa.setMaxBounds(null); gestos(false); mapa.removeControl(zoom); }
      alvo = { caixa, folga }; enquadra(700);
    },
    libera() {
      if (livre) return;
      livre = true; mexeu = false; mapa.stop(); enquadra(0); margem(); gestos(true); mapa.addControl(zoom, 'top-right');
    },
    mapa,
  };
}
