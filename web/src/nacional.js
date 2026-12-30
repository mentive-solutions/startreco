import * as maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';

// O MapLibre 6 carrega o worker por um arquivo separado; o Vite precisa empacotá-lo e informar o endereço.
maplibregl.setWorkerUrl(workerUrl);
import './style.css';

const BRASIL = [[-75, -35], [-32, 6.5]];
const IBGE = 'https://servicodados.ibge.gov.br/api';
const MANIFEST_URL = './forecast/latest/manifest.json';
// PNG transparente de 1×1, para criar as camadas antes da primeira imagem.
const VAZIO = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';

const estado = { regioes: new Map(), nomes: new Map(), resumos: new Map(), chuva: null, manifest: null, dia: 0, mapaPronto: false };

const mapa = new maplibregl.Map({
  container: 'mapa',
  style: {
    version: 8,
    sources: {
      osm: {
        type: 'raster',
        tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
        tileSize: 256,
        maxzoom: 18,
        attribution: '© colaboradores do <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      },
    },
    layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
  },
  bounds: BRASIL,
  maxBounds: [[-90, -45], [-20, 15]],
  minZoom: 2.5,
});
mapa.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');

const $ = (id) => document.getElementById(id);
const hoje = new Date();
const dataDoDia = (i) => { const d = new Date(hoje); d.setDate(d.getDate() + i); return d; };
const fmtDia = (d) => d.toLocaleDateString('pt-BR', { weekday: 'short', day: '2-digit', month: '2-digit' });
const isoDia = (d) => d.toLocaleDateString('sv-SE', { timeZone: 'America/Sao_Paulo' });

// ---- regiões (IBGE) ----
async function carregarRegioes() {
  try {
    const [ufs, muns] = await Promise.all([
      fetch(`${IBGE}/v1/localidades/estados`).then((r) => r.json()),
      fetch(`${IBGE}/v1/localidades/municipios?view=nivelado`).then((r) => r.json()),
    ]);
    const lista = $('lista-regioes');
    const frag = document.createDocumentFragment();
    for (const uf of ufs.sort((a, b) => a.nome.localeCompare(b.nome))) {
      const nome = `${uf.nome} (estado)`;
      estado.regioes.set(nome.toLowerCase(), { tipo: 'estados', id: uf.id, nome: uf.nome, sigla: uf.sigla });
      frag.appendChild(new Option(nome));
    }
    for (const m of muns) {
      const nome = `${m['municipio-nome']} - ${m['UF-sigla']}`;
      estado.regioes.set(nome.toLowerCase(), { tipo: 'municipios', id: m['municipio-id'], nome });
      estado.nomes.set(String(m['municipio-id']), nome);
      frag.appendChild(new Option(nome));
    }
    lista.appendChild(frag);
  } catch (e) {
    $('regiao-info').textContent = 'Não consegui carregar a lista de regiões do IBGE agora.';
  }
}

async function escolherRegiao(texto) {
  const r = estado.regioes.get(texto.trim().toLowerCase());
  if (!r) { $('regiao-info').textContent = 'Região não encontrada. Escolha um nome da lista.'; return; }
  $('regiao-info').textContent = `Carregando ${r.nome}…`;
  let geo;
  try {
    const resp = await fetch(`${IBGE}/v3/malhas/${r.tipo}/${r.id}?formato=application/vnd.geo+json&qualidade=minima`);
    if (!resp.ok) throw new Error(resp.status);
    geo = await resp.json();
  } catch (e) {
    $('regiao-info').textContent = `Não consegui carregar o contorno de ${r.nome} no IBGE agora. Tente de novo em instantes.`;
    return;
  }
  const caixa = bbox(geo);
  if (mapa.getSource('regiao')) mapa.getSource('regiao').setData(geo);
  else {
    mapa.addSource('regiao', { type: 'geojson', data: geo });
    mapa.addLayer({ id: 'regiao-linha', type: 'line', source: 'regiao', paint: { 'line-color': '#1d4ed8', 'line-width': 2.5 } });
  }
  mapa.fitBounds([[caixa[0], caixa[1]], [caixa[2], caixa[3]]], { padding: 40, maxZoom: 11 });
  const lon = (caixa[0] + caixa[2]) / 2, lat = (caixa[1] + caixa[3]) / 2;
  estado.regiao = { ...r, lon, lat };
  await Promise.all([carregarChuva(lat, lon), carregarResumos()]);
  atualizar();
}

function bbox(geo) {
  let b = [180, 90, -180, -90];
  const visitar = (c) => { if (typeof c[0] === 'number') { b = [Math.min(b[0], c[0]), Math.min(b[1], c[1]), Math.max(b[2], c[0]), Math.max(b[3], c[1])]; } else c.forEach(visitar); };
  (geo.features || [geo]).forEach((f) => visitar((f.geometry || f).coordinates));
  return b;
}

// ---- chuva prevista (Open-Meteo, direto do navegador) ----
async function carregarChuva(lat, lon) {
  const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat.toFixed(3)}&longitude=${lon.toFixed(3)}&daily=precipitation_sum&forecast_days=16&timezone=America%2FSao_Paulo`;
  try {
    const j = await fetch(url).then((r) => r.json());
    estado.chuva = { datas: j.daily.time, mm: j.daily.precipitation_sum.map((v) => v ?? 0) };
  } catch (e) {
    estado.chuva = null;
    $('regiao-info').textContent = 'Não consegui buscar a previsão de chuva agora.';
    return;
  }
  atualizar();
}

function desenharGrafico() {
  const cv = $('grafico'), ctx = cv.getContext('2d');
  const W = cv.width = cv.clientWidth * devicePixelRatio, H = cv.height = cv.clientHeight * devicePixelRatio;
  ctx.clearRect(0, 0, W, H);
  if (!estado.chuva) return;
  const mm = estado.chuva.mm, n = mm.length, max = Math.max(10, ...mm);
  const bw = W / n, base = H - 14 * devicePixelRatio;
  ctx.font = `${10 * devicePixelRatio}px system-ui`;
  mm.forEach((v, i) => {
    const h = (v / max) * (base - 14 * devicePixelRatio);
    ctx.fillStyle = i === estado.dia ? '#1d4ed8' : '#93c5fd';
    ctx.fillRect(i * bw + 2, base - h, bw - 4, h);
    if (i === estado.dia || n <= 8 || i % 2 === 0) {
      ctx.fillStyle = '#475569';
      ctx.fillText(String(new Date(estado.chuva.datas[i] + 'T12:00').getDate()), i * bw + 3, H - 2);
    }
  });
  // % da área da região com ameaça (linha vermelha, escala própria no canto direito)
  const serie = serieRegiao();
  const pts = estado.chuva.datas.map((d, i) => [i, serie.get(d)]).filter(([, v]) => v);
  if (!pts.length) return;
  const fmax = Math.max(0.1, ...pts.map(([, v]) => v.pct));
  ctx.strokeStyle = '#b91c1c'; ctx.fillStyle = '#b91c1c'; ctx.lineWidth = 2 * devicePixelRatio;
  ctx.beginPath();
  pts.forEach(([i, v], k) => {
    const x = i * bw + bw / 2, y = base - (v.pct / fmax) * (base - 14 * devicePixelRatio);
    if (k) ctx.lineTo(x, y); else ctx.moveTo(x, y);
  });
  ctx.stroke();
  pts.forEach(([i, v]) => { const x = i * bw + bw / 2, y = base - (v.pct / fmax) * (base - 14 * devicePixelRatio); ctx.beginPath(); ctx.arc(x, y, 2.5 * devicePixelRatio, 0, 7); ctx.fill(); });
  ctx.textAlign = 'right'; ctx.fillText(`${fmtPct(fmax)} da área`, W - 2, 11 * devicePixelRatio); ctx.textAlign = 'left';
}

// ---- resumo da região (JSON por dia gerado pela previsão) ----
const fmtPct = (p) => `${p < 1 ? p.toFixed(2) : p.toFixed(1)}%`.replace('.', ',');
const fmtKm2 = (a) => `${a.toLocaleString('pt-BR', { maximumFractionDigits: 1 })} km²`;
async function carregarResumos() {
  const m = estado.manifest;
  if (!m) return;
  await Promise.all(m.days.filter((d) => d.summary && !estado.resumos.has(d.date)).map(async (d) => {
    try {
      const r = await fetch(`./forecast/latest/${d.summary}`);
      if (r.ok) estado.resumos.set(d.date, await r.json());
    } catch (e) { /* dia sem resumo */ }
  }));
}
function chaveRegiao(r) { return r.tipo === 'estados' ? r.sigla : String(r.id); }
function valorRegiao(resumo, r) {
  if (!resumo || !resumo[r.tipo]) return null;
  const v = resumo[r.tipo][chaveRegiao(r)];
  // a previsão só grava municípios com área > 0: ausente no resumo do dia = nenhuma área com ameaça
  return v ? { area: v.area_km2, pct: v.frac * 100 } : { area: 0, pct: 0 };
}
function serieRegiao() {
  const out = new Map();
  if (!estado.regiao) return out;
  for (const [data, resumo] of estado.resumos) { const v = valorRegiao(resumo, estado.regiao); if (v) out.set(data, v); }
  return out;
}
function topMunicipios(resumo, r, n = 5) {
  if (!resumo || !resumo.municipios || r.tipo !== 'estados') return [];
  const pref = String(r.id);
  return Object.entries(resumo.municipios)
    .filter(([cod, v]) => cod.startsWith(pref) && v.area_km2 > 0)
    .sort((a, b) => b[1].area_km2 - a[1].area_km2).slice(0, n)
    .map(([cod, v]) => ({ cod, nome: estado.nomes.get(cod) || cod, area: v.area_km2, pct: v.frac * 100 }));
}
function mostrarResumo() {
  const box = $('regiao-resumo'), lista = $('top-municipios'), botao = $('baixar-csv');
  const r = estado.regiao;
  if (!r || !estado.manifest) { box.hidden = lista.hidden = botao.hidden = true; return; }
  botao.hidden = false;
  const data = isoDia(dataDoDia(estado.dia));
  const resumo = estado.resumos.get(data);
  const v = valorRegiao(resumo, r);
  box.hidden = false;
  box.textContent = !resumo ? 'Sem resumo de ameaça para este dia.'
    : v && v.area > 0 ? `Área com ameaça de inundação: ${fmtPct(v.pct)} da região (${fmtKm2(v.area)}).`
      : 'Nenhuma área com ameaça de inundação na região neste dia.';
  const top = topMunicipios(resumo, r);
  lista.replaceChildren(...top.map((t) => {
    const li = document.createElement('li');
    const b = document.createElement('button'); b.type = 'button'; b.textContent = t.nome;
    b.addEventListener('click', () => { $('regiao').value = t.nome; escolherRegiao(t.nome); });
    li.append(b, ` · ${fmtKm2(t.area)} (${fmtPct(t.pct)})`);
    return li;
  }));
  lista.hidden = !top.length;
  if (top.length) lista.setAttribute('aria-label', 'Municípios com mais área com ameaça neste dia');
}
function baixarCsv() {
  const r = estado.regiao;
  if (!r) return;
  const serie = serieRegiao();
  const datas = estado.chuva ? estado.chuva.datas : [...serie.keys()].sort();
  const linhas = [['data', 'chuva_prevista_mm', 'area_com_ameaca_km2', 'area_com_ameaca_pct']];
  datas.forEach((d, i) => {
    const v = serie.get(d);
    linhas.push([d, estado.chuva ? (estado.chuva.mm[i] ?? 0).toFixed(1) : '', v ? v.area.toFixed(2) : '', v ? v.pct.toFixed(4) : '']);
  });
  const m = estado.manifest;
  const nota = `# StarTreco (protótipo, não substitui a Defesa Civil). Região: ${r.nome}. Modelo: ${m ? m.model_version : '-'}. Gerado em: ${m ? m.generated_at : '-'}`;
  const csv = [nota, ...linhas.map((l) => l.join(','))].join('\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url; a.download = `startreco_${r.nome.normalize('NFD').replace(/[^\w]+/g, '-').toLowerCase()}.csv`;
  document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url);
}

// ---- camada de inundação (gerada pela previsão diária) ----
async function carregarManifest() {
  try {
    const r = await fetch(MANIFEST_URL, { cache: 'no-store' });
    if (!r.ok) throw new Error(r.status);
    estado.manifest = await r.json();
    $('legenda').hidden = false;
  } catch (e) {
    estado.manifest = null;
    $('camada-info').textContent = 'A camada de inundação ainda não foi gerada. Por enquanto o painel mostra só a chuva prevista.';
    $('legenda').hidden = true;
  }
}

// Duas camadas (A e B) para a troca suave: a nova aparece por cima e a antiga some.
const FADE_MS = 350;
let buffer = 0; // 0 = A visível, 1 = B visível
const pecas = (dia, m) => (dia.parts && dia.parts.length
  ? dia.parts
  : [{ image: dia.image, bounds: m.bounds }]);
const cantos = ([w, s, e, n]) => [[w, n], [e, n], [e, s], [w, s]];
const idCamada = (b, k) => `inundacao-${b ? 'b' : 'a'}-${k}`;

function garantirCamadas(n) {
  const antes = mapa.getLayer('regiao-linha') ? 'regiao-linha' : undefined;
  for (const b of [0, 1]) {
    for (let k = 0; k < n; k++) {
      const id = idCamada(b, k);
      if (mapa.getSource(id)) continue;
      mapa.addSource(id, { type: 'image', url: VAZIO, coordinates: cantos(estado.manifest.bounds) });
      mapa.addLayer({
        id, type: 'raster', source: id,
        paint: { 'raster-opacity': 0, 'raster-opacity-transition': { duration: FADE_MS, delay: 0 }, 'raster-resampling': 'nearest', 'raster-fade-duration': 0 },
      }, antes);
    }
  }
}

function camadasDo(b) { return (mapa.getStyle().layers || []).filter((l) => l.id.startsWith(`inundacao-${b ? 'b' : 'a'}-`)).map((l) => l.id); }

function mostrarCamada() {
  const m = estado.manifest;
  // isStyleLoaded() fica falso enquanto houver tiles do fundo carregando (ex.: logo depois do zoom na
  // região), e a troca de dia era perdida; o estilo daqui é fixo, então basta o evento load do mapa.
  if (!m || !estado.mapaPronto) return;
  const alvo = isoDia(dataDoDia(estado.dia));
  const dia = m.days.find((d) => d.date === alvo);
  if (!dia) { $('camada-info').textContent = `Ainda não há camada de inundação para ${fmtDia(dataDoDia(estado.dia))}.`; setVisivel(false); return; }
  const ps = pecas(dia, m);
  garantirCamadas(ps.length);
  const novo = 1 - buffer;
  ps.forEach((p, k) => mapa.getSource(idCamada(novo, k)).updateImage({ url: `./forecast/latest/${p.image}`, coordinates: cantos(p.bounds) }));
  camadasDo(novo).forEach((id) => mapa.setPaintProperty(id, 'raster-opacity', 0.8));
  camadasDo(buffer).forEach((id) => mapa.setPaintProperty(id, 'raster-opacity', 0));
  buffer = novo;
  const gerado = new Date(m.generated_at).toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo' });
  const rel = m.model && m.model.release ? ` (${m.model.release})` : '';
  $('camada-info').textContent = `Atualizada em ${gerado} · modelo ${m.model_version}${rel}`;
  const prov = $('provisorio');
  prov.hidden = !m.provisional;
  if (m.provisional) {
    prov.textContent = m.model && m.model_version !== 'fisica-hand'
      ? `Camada provisória: o modelo ${m.model_version} ainda não superou a referência simples (relevo perto do rio) na validação com cheia observada.${m.provisional_reason ? ' Motivo: ' + m.provisional_reason + '.' : ''}`
      : 'Camada provisória: feita só com o relevo e a camada física, sem o modelo treinado.';
  }
}
function setVisivel(v) {
  if (!estado.manifest) return;
  if (!v) [0, 1].forEach((b) => camadasDo(b).forEach((id) => mapa.setPaintProperty(id, 'raster-opacity', 0)));
}

function atualizar() {
  const d = dataDoDia(estado.dia);
  $('dia-rotulo').textContent = estado.dia === 0 ? `hoje (${fmtDia(d)})` : fmtDia(d);
  $('dia').setAttribute('aria-valuetext', $('dia-rotulo').textContent);
  if (estado.chuva && estado.regiao) {
    const mm = estado.chuva.mm[estado.dia] ?? 0;
    $('regiao-info').textContent = `${estado.regiao.nome}: ${mm.toFixed(1)} mm previstos em ${fmtDia(d)}.`;
  }
  desenharGrafico();
  mostrarResumo();
  mostrarCamada();
}

$('dia').addEventListener('input', (e) => { estado.dia = Number(e.target.value); atualizar(); });
function irParaDia(i) { estado.dia = Math.max(0, Math.min(15, i)); $('dia').value = estado.dia; atualizar(); }
$('grafico').addEventListener('keydown', (e) => {
  if (e.key === 'ArrowRight' || e.key === 'ArrowUp') { irParaDia(estado.dia + 1); e.preventDefault(); }
  if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') { irParaDia(estado.dia - 1); e.preventDefault(); }
  if (e.key === 'Home') { irParaDia(0); e.preventDefault(); }
  if (e.key === 'End') { irParaDia(15); e.preventDefault(); }
});
$('abrir-sobre').addEventListener('click', () => $('sobre').showModal());
$('busca').addEventListener('submit', (e) => { e.preventDefault(); escolherRegiao($('regiao').value); });
$('grafico').addEventListener('click', (e) => {
  if (!estado.chuva) return;
  const i = Math.floor((e.offsetX / e.target.clientWidth) * estado.chuva.mm.length);
  estado.dia = Math.max(0, Math.min(15, i)); $('dia').value = estado.dia; atualizar();
});

$('baixar-csv').addEventListener('click', baixarCsv);

carregarRegioes();
mapa.on('load', async () => {
  estado.mapaPronto = true;
  await carregarManifest();
  if (estado.regiao) await carregarResumos(); // região escolhida antes de o mapa terminar de carregar
  atualizar();
});
window.addEventListener('error', (e) => console.error('erro no site:', e.message));
