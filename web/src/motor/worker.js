// Web Worker do Prever: baixa os pacotes da área e os níveis do dia e faz os 10 dias de mapa, sem travar a página.
import { abre, areas, ladrilhosDoQuadro, memoria, monta, passoCm, preve } from './fisica.js';

const guardados = new Map(); // endereço -> promessa: a mesma área ou a vizinha não baixa de novo

function guarda(url, faz) {
  if (!guardados.has(url)) guardados.set(url, faz(url).catch((e) => { guardados.delete(url); throw e; }));
  return guardados.get(url);
}

async function baixa(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`Não foi possível baixar ${url.split('/').pop()} (HTTP ${r.status}).`);
  return r;
}

const json = (url) => guarda(url, async () => (await baixa(url)).json());

/** Bytes de um arquivo gzip. Se o servidor já o entregou descomprimido, devolve como veio. */
async function bytes(url) {
  const b = new Uint8Array(await (await baixa(url)).arrayBuffer());
  if (b[0] !== 0x1f || b[1] !== 0x8b) return { b, kb: b.length / 1000 };
  const s = new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'));
  return { b: new Uint8Array(await new Response(s).arrayBuffer()), kb: b.length / 1000 };
}

async function previsao(base) {
  const m = await json(`${base}niveis30.json`);
  const { b, kb } = await guarda(`${base}${m.arquivo}?${m.gerado_em}`, bytes);
  if (b.length !== 2 * m.dias.length * m.trechos) throw new Error('Os níveis do dia vieram incompletos.');
  return { m, kb, nivel: (d) => new Uint16Array(b.buffer, b.byteOffset + 2 * d * m.trechos, m.trechos) };
}

async function roda({ baseAreas, basePrevisao, quadro: [r0, c0], mascara }) {
  const t0 = performance.now();
  const [ar, pv] = await Promise.all([json(`${baseAreas}areas.json`), previsao(basePrevisao)]);
  if (ar.versao !== pv.m.versao) throw new Error('A previsão e os mapas estão em versões diferentes. Tente de novo em alguns minutos.');
  const existe = (ar.existe ??= new Set(ar.ladrilhos));
  const lad = ladrilhosDoQuadro(r0, c0).filter(([i, j]) => existe.has(`${i}_${j}`));
  const dados = await Promise.all(lad.map(([i, j]) => guarda(`${baseAreas}l/${i}_${j}.bin?${ar.versao}`, bytes)));
  const t1 = performance.now();
  const q = monta(lad.map(([i, j], k) => [i, j, abre(dados[k].b)]), r0, c0);
  const passo = passoCm(ar.grade, r0), mem = memoria(q, ar.regras.limiar);
  const classes = pv.m.dias.map((_, d) => preve(q, pv.nivel(d), ar.regras, passo, mem));
  const t2 = performance.now();
  return {
    dias: pv.m.dias, classes, km2: classes.map((c) => areas(c, passo, mascara)), previsao: pv.m,
    medidas: { baixar_ms: t1 - t0, calcular_ms: t2 - t1, pacote_kb: dados.reduce((s, d) => s + d.kb, 0), niveis_kb: pv.kb },
  };
}

self.onmessage = async ({ data }) => {
  try {
    const r = await roda(data);
    self.postMessage({ id: data.id, ok: r }, r.classes.map((c) => c.buffer));
  } catch (e) {
    self.postMessage({ id: data.id, erro: e.message });
  }
};
