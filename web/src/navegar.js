// navegar.html: mapa semifixo do Brasil. Estado → região intermediária (IBGE) → cidade.
// Sem linha do tempo: mostra quanto a cidade (ou a região, ou o estado) tem de área com ameaça de
// inundação em algum dos próximos 10 dias, pelo resumo "period" da previsão diária (docs/manifest.md).
import * as maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import './style.css';

maplibregl.setWorkerUrl(workerUrl);

const BRASIL = [[-75, -35], [-32, 6.5]];
const IBGE = 'https://servicodados.ibge.gov.br/api';
const PREV = './forecast/latest/';
const VAZIO = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';
const DIAS = 10;
const GEO = 'formato=application/vnd.geo+json&qualidade=minima';

const $ = (id) => document.getElementById(id);
const est = { manifest: null, resumo: null, nivel: 'brasil', estado: null, regiao: null, cidade: null, ufs: [], mapaPronto: false, pedido: 0 };

const mapa = new maplibregl.Map({
  container: 'mapa',
  style: {
    version: 8,
    sources: { osm: { type: 'raster', tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 18,
      attribution: '© colaboradores do <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' } },
    layers: [{ id: 'osm', type: 'raster', source: 'osm', paint: { 'raster-saturation': -0.6 } }],
  },
  bounds: BRASIL,
  // semifixo: quem move o mapa é a escolha de estado, região e cidade
  interactive: true, dragPan: false, scrollZoom: false, boxZoom: false, dragRotate: false,
  keyboard: false, doubleClickZoom: false, touchZoomRotate: false, touchPitch: false,
});

// ---------- dados ----------
const getJson = async (url) => { const r = await fetch(url); if (!r.ok) throw new Error(`${r.status} ${url}`); return r.json(); };
const fmtKm2 = (a) => `${a.toLocaleString('pt-BR', { maximumFractionDigits: 1 })} km²`;
const fmtPct = (p) => `${p < 1 ? p.toFixed(2) : p.toFixed(1)}%`.replace('.', ',');
const fmtData = (iso) => new Date(`${iso}T12:00`).toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });

async function carregarPrevisao() {
  try {
    const r = await fetch(`${PREV}manifest.json`, { cache: 'no-store' });
    if (!r.ok) throw new Error(r.status);
    est.manifest = await r.json();
  } catch (e) {
    $('camada-info').textContent = 'A previsão de inundação ainda não foi gerada. Por enquanto só dá para ver a chuva prevista da cidade.';
    return;
  }
  const m = est.manifest;
  if (m.period && m.period.summary) {
    try { est.resumo = await getJson(PREV + m.period.summary); } catch (e) { est.resumo = null; }
  }
  if (!est.resumo) est.resumo = await resumoDosDias(m); // previsão antiga, sem o resumo de 10 dias
  const p = m.period;
  const gerado = new Date(m.generated_at).toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo' });
  $('camada-info').textContent = p
    ? `Próximos ${p.days} dias (${fmtData(p.start)} a ${fmtData(p.end)}) · previsão de ${gerado} · modelo ${m.model_version}`
    : `Previsão de ${gerado} · modelo ${m.model_version} · resumo de 10 dias montado com o maior valor de cada dia`;
  $('legenda').hidden = !p;
  const prov = $('provisorio');
  prov.hidden = !m.provisional;
  if (m.provisional) prov.textContent = `Resultado provisório${m.provisional_reason ? `: ${m.provisional_reason}` : ''}.`;
}

// Sem "period" no manifest: para cada região, a maior área com ameaça entre os 10 primeiros dias.
async function resumoDosDias(m) {
  const dias = (m.days || []).slice(0, DIAS).filter((d) => d.summary);
  const res = { estados: {}, regioes_intermediarias: {}, municipios: {}, aproximado: true };
  await Promise.all(dias.map(async (d) => {
    try {
      const s = await getJson(PREV + d.summary);
      for (const tipo of ['estados', 'regioes_intermediarias', 'municipios']) {
        for (const [k, v] of Object.entries(s[tipo] || {})) {
          if (!res[tipo][k] || v.area_km2 > res[tipo][k].area_km2) res[tipo][k] = v;
        }
      }
    } catch (e) { /* dia sem resumo */ }
  }));
  return dias.length ? res : null;
}

// ---------- camada de 10 dias ----------
const cantos = ([w, s, e, n]) => [[w, n], [e, n], [e, s], [w, s]];
function mostrarMancha() {
  const p = est.manifest && est.manifest.period;
  if (!p || !est.mapaPronto) return;
  const partes = p.parts && p.parts.length ? p.parts : [{ image: p.image, bounds: est.manifest.bounds }];
  partes.forEach((pt, k) => {
    const id = `mancha-${k}`;
    if (mapa.getSource(id)) return;
    mapa.addSource(id, { type: 'image', url: PREV + pt.image, coordinates: cantos(pt.bounds) });
    mapa.addLayer({ id, type: 'raster', source: id, paint: { 'raster-opacity': 0.85, 'raster-resampling': 'nearest', 'raster-fade-duration': 0 } },
      mapa.getLayer('div-fill') ? 'div-fill' : undefined);
  });
}

// ---------- divisões no mapa ----------
function bbox(geo) {
  let b = [180, 90, -180, -90];
  const visitar = (c) => { if (typeof c[0] === 'number') b = [Math.min(b[0], c[0]), Math.min(b[1], c[1]), Math.max(b[2], c[0]), Math.max(b[3], c[1])]; else c.forEach(visitar); };
  (geo.features || [geo]).forEach((f) => visitar((f.geometry || f).coordinates));
  return b;
}
function desenhar(geo, destaque) {
  if (!est.mapaPronto) return;
  if (mapa.getSource('div')) mapa.getSource('div').setData(geo);
  else {
    mapa.addSource('div', { type: 'geojson', data: geo });
    mapa.addLayer({ id: 'div-fill', type: 'fill', source: 'div', paint: { 'fill-color': '#1d4ed8', 'fill-opacity': 0.06 } });
    mapa.addLayer({ id: 'div-linha', type: 'line', source: 'div', paint: { 'line-color': '#1e3a8a', 'line-width': 1.2 } });
    mapa.addLayer({ id: 'div-destaque', type: 'line', source: 'div', paint: { 'line-color': '#1d4ed8', 'line-width': 3 }, filter: ['==', ['get', 'codarea'], ''] });
    mapa.on('click', 'div-fill', (e) => { const f = e.features && e.features[0]; if (f) escolherPeloMapa(String(f.properties.codarea)); });
    mapa.on('mouseenter', 'div-fill', () => { mapa.getCanvas().style.cursor = 'pointer'; });
    mapa.on('mouseleave', 'div-fill', () => { mapa.getCanvas().style.cursor = ''; });
  }
  mapa.setFilter('div-destaque', ['==', ['get', 'codarea'], destaque || '']);
  const b = bbox(geo);
  if (b[0] < b[2]) mapa.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 30, maxZoom: 11, duration: 600 });
}

// ---------- opções ----------
function preencher(sel, itens, rotulo) {
  sel.replaceChildren(new Option(rotulo, ''), ...itens.map((i) => new Option(i.nome, String(i.id))));
  sel.disabled = !itens.length;
}
const valor = (tipo, chave) => {
  if (!est.resumo) return null;
  const v = (est.resumo[tipo] || {})[chave];
  return v ? { area: v.area_km2, pct: v.frac * 100 } : { area: 0, pct: 0 };
};

function mostrarResultado(titulo, v, cidades) {
  $('resultado').hidden = false;
  $('res-titulo').textContent = titulo;
  const aprox = est.resumo && est.resumo.aproximado ? ' (maior valor de um dia)' : '';
  $('res-area').textContent = !v ? 'Sem resumo de ameaça de inundação para os próximos 10 dias.'
    : v.area > 0 ? `${fmtKm2(v.area)} com ameaça de inundação em algum dos próximos 10 dias, ${fmtPct(v.pct)} da área${aprox}.`
      : 'Nenhuma área com ameaça de inundação nos próximos 10 dias.';
  const lista = $('res-cidades');
  lista.replaceChildren(...(cidades || []).map((c) => {
    const li = document.createElement('li');
    const b = document.createElement('button'); b.type = 'button'; b.textContent = c.nome;
    b.addEventListener('click', () => escolherCidade(c.id));
    li.append(b, ` · ${fmtKm2(c.area)}`);
    return li;
  }));
  lista.hidden = !(cidades && cidades.length);
}
function trilha() {
  const t = [['trilha-estado', est.estado && est.estado.nome], ['trilha-regiao', est.regiao && est.regiao.nome], ['trilha-cidade', est.cidade && est.cidade.nome]];
  t.forEach(([id, txt]) => { $(id).hidden = !txt; $(id).textContent = txt || ''; });
}

// ---------- níveis ----------
async function nivelBrasil() {
  const n = ++est.pedido;
  Object.assign(est, { nivel: 'brasil', estado: null, regiao: null, cidade: null });
  trilha();
  $('sel-estado').value = ''; preencher($('sel-regiao'), [], 'Escolha a região'); preencher($('sel-cidade'), [], 'Escolha a cidade');
  $('passo').textContent = 'Toque num estado no mapa ou escolha na lista.';
  $('resultado').hidden = true;
  try {
    const geo = await getJson(`${IBGE}/v3/malhas/paises/BR?${GEO}&intrarregiao=UF`);
    if (n === est.pedido) desenhar(geo);
  } catch (e) { $('passo').textContent = 'Não consegui carregar o mapa dos estados no IBGE agora. Use a lista.'; }
}

async function escolherEstado(id) {
  const uf = est.ufs.find((u) => String(u.id) === String(id));
  if (!uf) return nivelBrasil();
  const n = ++est.pedido;
  Object.assign(est, { nivel: 'estado', estado: uf, regiao: null, cidade: null });
  trilha();
  $('sel-estado').value = String(uf.id);
  preencher($('sel-cidade'), [], 'Escolha a cidade');
  $('passo').textContent = `Carregando as regiões de ${uf.nome}…`;
  try {
    const [regs, geo] = await Promise.all([
      getJson(`${IBGE}/v1/localidades/estados/${uf.id}/regioes-intermediarias`),
      getJson(`${IBGE}/v3/malhas/estados/${uf.id}?${GEO}&intrarregiao=regiao-intermediaria`),
    ]);
    if (n !== est.pedido) return;
    est.regioes = regs.sort((a, b) => a.nome.localeCompare(b.nome));
    preencher($('sel-regiao'), est.regioes, 'Escolha a região');
    desenhar(geo);
    $('passo').textContent = 'Toque numa região no mapa ou escolha na lista.';
  } catch (e) {
    if (n === est.pedido) $('passo').textContent = `Não consegui carregar as regiões de ${uf.nome} no IBGE agora. Tente de novo em instantes.`;
  }
  mostrarResultado(uf.nome, valor('estados', uf.sigla), []);
}

async function escolherRegiao(id) {
  const reg = (est.regioes || []).find((r) => String(r.id) === String(id));
  if (!reg) return est.estado ? escolherEstado(est.estado.id) : nivelBrasil();
  const n = ++est.pedido;
  Object.assign(est, { nivel: 'regiao', regiao: reg, cidade: null });
  trilha();
  $('sel-regiao').value = String(reg.id);
  $('passo').textContent = `Carregando as cidades de ${reg.nome}…`;
  try {
    const [muns, geo] = await Promise.all([
      getJson(`${IBGE}/v1/localidades/regioes-intermediarias/${reg.id}/municipios`),
      getJson(`${IBGE}/v3/malhas/regioes-intermediarias/${reg.id}?${GEO}&intrarregiao=municipio`),
    ]);
    if (n !== est.pedido) return;
    est.cidades = muns.map((m) => ({ id: m.id, nome: m.nome })).sort((a, b) => a.nome.localeCompare(b.nome));
    preencher($('sel-cidade'), est.cidades, 'Escolha a cidade');
    desenhar(geo);
    $('passo').textContent = 'Toque numa cidade no mapa ou escolha na lista.';
  } catch (e) {
    if (n === est.pedido) $('passo').textContent = `Não consegui carregar as cidades de ${reg.nome} no IBGE agora. Tente de novo em instantes.`;
    est.cidades = [];
  }
  const top = (est.cidades || []).map((c) => ({ ...c, area: (valor('municipios', String(c.id)) || { area: 0 }).area }))
    .filter((c) => c.area > 0).sort((a, b) => b.area - a.area).slice(0, 5);
  mostrarResultado(`Região de ${reg.nome}`, valor('regioes_intermediarias', String(reg.id)), top);
}

async function escolherCidade(id) {
  const cid = (est.cidades || []).find((c) => String(c.id) === String(id));
  if (!cid) return;
  const n = ++est.pedido;
  Object.assign(est, { nivel: 'cidade', cidade: cid });
  trilha();
  $('sel-cidade').value = String(cid.id);
  $('passo').textContent = `Calculando ${cid.nome}…`;
  mostrarResultado(`${cid.nome} - ${est.estado.sigla}`, valor('municipios', String(cid.id)), []);
  $('res-chuva').textContent = '';
  let geo;
  try {
    geo = await getJson(`${IBGE}/v3/malhas/municipios/${cid.id}?${GEO}`);
  } catch (e) {
    if (n === est.pedido) $('passo').textContent = `Não consegui carregar o contorno de ${cid.nome} no IBGE agora.`;
    return;
  }
  if (n !== est.pedido) return;
  // a cidade fica em destaque dentro da região, com a mancha dos 10 dias por baixo
  mapa.setFilter('div-destaque', ['==', ['get', 'codarea'], String(cid.id)]);
  const b = bbox(geo);
  mapa.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 40, maxZoom: 12, duration: 600 });
  $('passo').textContent = 'Escolha outra cidade ou volte para a região.';
  const lon = (b[0] + b[2]) / 2, lat = (b[1] + b[3]) / 2;
  try {
    const j = await getJson(`https://api.open-meteo.com/v1/forecast?latitude=${lat.toFixed(3)}&longitude=${lon.toFixed(3)}&daily=precipitation_sum&forecast_days=${DIAS}&timezone=America%2FSao_Paulo`);
    const mm = j.daily.precipitation_sum.map((v) => v ?? 0);
    const total = mm.reduce((a, v) => a + v, 0), max = Math.max(...mm), dia = j.daily.time[mm.indexOf(max)];
    if (n === est.pedido) $('res-chuva').textContent = `Chuva prevista no centro da cidade: ${total.toFixed(0)} mm em ${DIAS} dias, até ${max.toFixed(0)} mm em ${fmtData(dia)}.`;
  } catch (e) {
    if (n === est.pedido) $('res-chuva').textContent = 'Não consegui buscar a chuva prevista agora.';
  }
}

function escolherPeloMapa(cod) {
  if (est.nivel === 'brasil') return escolherEstado(cod);
  if (est.nivel === 'estado') return escolherRegiao(cod);
  return escolherCidade(cod);
}

// ---------- eventos ----------
$('sel-estado').addEventListener('change', (e) => (e.target.value ? escolherEstado(e.target.value) : nivelBrasil()));
$('sel-regiao').addEventListener('change', (e) => escolherRegiao(e.target.value));
$('sel-cidade').addEventListener('change', (e) => escolherCidade(e.target.value));
$('voltar-brasil').addEventListener('click', nivelBrasil);
$('trilha-estado').addEventListener('click', () => est.estado && escolherEstado(est.estado.id));
$('trilha-regiao').addEventListener('click', () => est.regiao && escolherRegiao(est.regiao.id));

async function iniciar() {
  try {
    est.ufs = (await getJson(`${IBGE}/v1/localidades/estados`)).sort((a, b) => a.nome.localeCompare(b.nome));
    preencher($('sel-estado'), est.ufs, 'Escolha o estado');
  } catch (e) { $('passo').textContent = 'Não consegui carregar a lista de estados do IBGE agora.'; }
}
iniciar();
mapa.on('load', async () => {
  est.mapaPronto = true;
  await carregarPrevisao();
  mostrarMancha();
  if (est.nivel === 'brasil') nivelBrasil();
});
window.addEventListener('error', (e) => console.error('erro no site:', e.message));
