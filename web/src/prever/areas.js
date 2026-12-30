// Cidades com previsão, os quadros de ~15 km de cada uma e as contas de geometria.
import { getJson, IBGE, malha } from '../ibge.js';

export const LADO = 512; // pixels de um quadro (AREA, no motor)

const guardados = new Map();
/** Guarda a promessa; se falhar, a próxima vez tenta de novo. */
function guarda(chave, faz) {
  if (!guardados.has(chave)) guardados.set(chave, faz().catch((e) => { guardados.delete(chave); throw e; }));
  return guardados.get(chave);
}

export const carregaAreas = () => guarda('areas', () => getJson('areas30/areas.json'));
/** Pior dia de cada cidade na previsão atual, ou null se não veio: aí o mapa fica nas cores neutras. Lido de novo a cada hora, porque a página
 *  pode ficar aberta de um dia para o outro. */
export const carregaResumo = () => guarda(`resumo${Math.floor(Date.now() / 36e5)}`, () => getJson('previsao30/cidades30.json', { cache: 'no-cache' })).catch(() => null);
export const malhaDosEstados = () => guarda('br', () => malha('paises/BR', { dentro: 'UF' }));
export const malhaDasCidades = (uf) => guarda(`uf${uf}`, () => malha(`estados/${uf}`, { dentro: 'municipio' }));
export const contorno = (cod) => guarda(`mun${cod}`, async () => { const g = await malha(`municipios/${cod}`, { qualidade: 'maxima' }); return g.features ? g.features[0].geometry : g.geometry || g; });
/** Map código -> nome dos municípios de um estado. */
export const nomes = (uf) => guarda(`nomes${uf}`, async () => new Map((await getJson(`${IBGE}/v1/localidades/estados/${uf}/municipios`)).map((m) => [String(m.id), m.nome])));

/** [oeste, sul, leste, norte] do quadro [linha, coluna]. grade: { oeste, norte, res }. */
export function caixaDoQuadro({ oeste, norte, res }, [r, c]) {
  const w = oeste + c * res, n = norte - r * res;
  return [w, n - LADO * res, w + LADO * res, n];
}
export const junta = (caixas) => caixas.reduce((a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]);
export const retangulo = ([w, s, e, n]) => ({ type: 'Polygon', coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] });

const poligonos = (g) => (g.type === 'Polygon' ? [g.coordinates] : g.coordinates);

/** A parte de um município que fica dentro de uma caixa (Sutherland-Hodgman em cada anel). */
export function recorta(geo, [w, s, e, n]) {
  const lados = [[0, w, 1], [0, e, -1], [1, s, 1], [1, n, -1]]; // eixo, limite, sentido de dentro
  const anel = (pts) => {
    for (const [k, lim, sinal] of lados) {
      const dentro = (p) => (p[k] - lim) * sinal >= 0, sai = [];
      for (let i = 0; i < pts.length; i++) {
        const a = pts[(i || pts.length) - 1], b = pts[i];
        if (dentro(a) !== dentro(b)) { const t = (lim - a[k]) / (b[k] - a[k]); const p = [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])]; p[k] = lim; sai.push(p); }
        if (dentro(b)) sai.push(b);
      }
      pts = sai;
    }
    return pts.length > 2 ? [...pts, pts[0]] : null;
  };
  const partes = poligonos(geo).map((pol) => pol.map((r) => anel(r.slice(0, -1)))).filter((pol) => pol[0]).map((pol) => pol.filter(Boolean));
  return { type: 'MultiPolygon', coordinates: partes };
}

/** Tudo menos a geometria: cobre o mundo em volta, com a área da geometria vazada. */
export const emVolta = (geo) => ({ type: 'Polygon', coordinates: [[[-120, -70], [10, -70], [10, 40], [-120, 40], [-120, -70]], ...poligonos(geo).map((p) => p[0])] });

/** Ponto para o número do bloco: o meio da maior parte dele que é do município. */
export function meio(geo) {
  let melhor = null, maior = 0;
  for (const [r] of poligonos(geo)) {
    let a = 0, x = 0, y = 0;
    for (let i = 1; i < r.length; i++) { const k = r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1]; a += k; x += (r[i - 1][0] + r[i][0]) * k; y += (r[i - 1][1] + r[i][1]) * k; }
    if (Math.abs(a) > maior) { maior = Math.abs(a); melhor = [x / (3 * a), y / (3 * a)]; }
  }
  return melhor;
}

/** Quais pixels do quadro são do município (Uint8Array, 1 = é): só eles entram na conta de km². */
export function mascara(geo, [w, , e, n], res) {
  const t = document.createElement('canvas'); t.width = t.height = LADO;
  const ctx = t.getContext('2d', { willReadFrequently: true });
  ctx.beginPath();
  for (const pol of poligonos(geo)) for (const r of pol) { r.forEach(([x, y], i) => ctx[i ? 'lineTo' : 'moveTo'](((x - w) / (e - w)) * LADO, (n - y) / res)); ctx.closePath(); }
  ctx.fill('evenodd');
  const d = ctx.getImageData(0, 0, LADO, LADO).data, m = new Uint8Array(LADO * LADO);
  for (let p = 0; p < m.length; p++) m[p] = d[4 * p + 3] >= 128 ? 1 : 0;
  return m;
}
