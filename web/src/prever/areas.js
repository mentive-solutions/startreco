// Cidades com previsão, os limites delas e as contas de geometria.
import { bbox, getJson, IBGE, malha } from '../ibge.js';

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
/** O niveis30.json: quando a previsão atual foi feita, a chuva e as réguas. null se não veio. */
export const carregaPrevisao = () => getJson('previsao30/niveis30.json', { cache: 'no-cache' }).catch(() => null);
export const malhaDosEstados = () => guarda('br', () => malha('paises/BR', { dentro: 'UF' }));
export const malhaDasCidades = (uf) => guarda(`uf${uf}`, () => malha(`estados/${uf}`, { dentro: 'municipio' }));
export const contorno = (cod) => guarda(`mun${cod}`, async () => { const g = await malha(`municipios/${cod}`, { qualidade: 'maxima' }); return g.features ? g.features[0].geometry : g.geometry || g; });
/** Map código -> nome dos municípios de um estado. */
export const nomes = (uf) => guarda(`nomes${uf}`, async () => new Map((await getJson(`${IBGE}/v1/localidades/estados/${uf}/municipios`)).map((m) => [String(m.id), m.nome])));

// ---------- quadros ----------
/** [oeste, sul, leste, norte] do quadro [linha, coluna]. grade: { oeste, norte, res }. */
export function caixaDoQuadro({ oeste, norte, res }, [r, c]) {
  const w = oeste + c * res, n = norte - r * res;
  return [w, n - LADO * res, w + LADO * res, n];
}
export const junta = (caixas) => caixas.reduce((a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]);

/** Caixa que o mapa mostra: a da cidade ou, sem o contorno do IBGE, a dos quadros dela. */
export const caixaDaCidade = (grade, quadros, geo) => (geo ? bbox(geo) : junta(quadros.map((q) => caixaDoQuadro(grade, q))));

/** Quadros [linha, coluna] que cobrem a caixa inteira, na mesma malha dos quadros da cidade. O cidades_30m.py faz igual. */
export function quadrosDaCaixa({ oeste, norte, res }, [[r0, c0]], [w, s, e, n]) {
  const faixa = (a, b, ini) => { const k0 = Math.floor((a - ini) / LADO), k1 = Math.floor((b - ini) / LADO); return Array.from({ length: k1 - k0 + 1 }, (_, k) => ini + (k0 + k) * LADO); };
  const cs = faixa((w - oeste) / res, (e - oeste) / res, c0);
  return faixa((norte - n) / res, (norte - s) / res, r0).flatMap((r) => cs.map((c) => [r, c]));
}

/** Mapa vazio do tamanho da caixa: { r, c: 1º pixel; h, w: tamanho; dados: um número por pixel, como sai do motor }. */
export function mosaico({ oeste, norte, res }, [w, s, e, n]) {
  const r = Math.floor((norte - n) / res), c = Math.floor((w - oeste) / res), alto = Math.ceil((norte - s) / res) - r, largo = Math.ceil((e - oeste) / res) - c;
  return { r, c, h: alto, w: largo, dados: new Uint32Array(alto * largo) };
}

/** Cola no mosaico o quadro [linha, coluna] calculado pelo motor. */
export function cola(m, [r0, c0], quadro) {
  const c1 = Math.max(c0, m.c), c2 = Math.min(c0 + LADO, m.c + m.w);
  if (c1 >= c2) return;
  for (let r = Math.max(r0, m.r); r < Math.min(r0 + LADO, m.r + m.h); r++) {
    const de = (r - r0) * LADO - c0;
    m.dados.set(quadro.subarray(de + c1, de + c2), (r - m.r) * m.w + c1 - m.c);
  }
}

// ---------- geometria ----------
const poligonos = (g) => (g.type === 'Polygon' ? [g.coordinates] : g.coordinates);

/** Tudo menos a geometria: cobre o mundo em volta, com a área da geometria vazada. */
export const emVolta = (geo) => ({ type: 'Polygon', coordinates: [[[-120, -70], [10, -70], [10, 40], [-120, 40], [-120, -70]], ...poligonos(geo).map((p) => p[0])] });

let tela = null;
/** Quais pixels do quadro são do município (Uint8Array, 1 = é), ou null se nenhum. */
export function mascara(geo, [w, , e, n], res) {
  if (!tela) { tela = document.createElement('canvas'); tela.width = tela.height = LADO; }
  const ctx = tela.getContext('2d', { willReadFrequently: true });
  ctx.clearRect(0, 0, LADO, LADO); ctx.beginPath();
  for (const pol of poligonos(geo)) for (const r of pol) { r.forEach(([x, y], i) => ctx[i ? 'lineTo' : 'moveTo'](((x - w) / (e - w)) * LADO, (n - y) / res)); ctx.closePath(); }
  ctx.fill('evenodd');
  const d = ctx.getImageData(0, 0, LADO, LADO).data, m = new Uint8Array(LADO * LADO);
  let tem = false;
  for (let p = 0; p < m.length; p++) if (d[4 * p + 3] >= 128) { m[p] = 1; tem = true; }
  return tem ? m : null;
}
