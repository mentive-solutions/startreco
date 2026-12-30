// Web Worker do Prever: baixa os pacotes da área e os níveis do dia e faz os 10 dias de mapa, sem travar a página.
import { abre, areas, DENTRO, empilha, ladrilhosDoQuadro, memoria, monta, passoCm, preve, SEM } from './fisica.js';

const guardados = new Map(); // endereço -> promessa: a mesma área ou a vizinha não baixa de novo
const LADRILHOS = 48;        // quantos ficam na memória (uns 0,4 MB cada); os outros, no cache do navegador

function guarda(url, faz) {
  if (!guardados.has(url)) guardados.set(url, faz(url).catch((e) => { guardados.delete(url); throw e; }));
  return guardados.get(url);
}

/** Baixa um arquivo. Uma área tem até 16 pacotes: rede que cai por um instante, comum no celular, não pode derrubar a previsão. */
async function baixa(url, opcoes, vezes = 3) {
  for (let k = 1; ; k++) {
    const r = await fetch(url, opcoes).catch(() => null);
    if (r?.ok) return r;
    if (k === vezes || (r && r.status < 500)) throw new Error(`Não foi possível baixar ${url.split('/').pop().split('?')[0]} (${r ? `HTTP ${r.status}` : 'sem conexão'}).`);
    await new Promise((ok) => { setTimeout(ok, 300 * k); });
  }
}

const json = (url) => guarda(url, async () => (await baixa(url)).json());

/** Bytes de um arquivo gzip. Se o servidor já o entregou descomprimido, devolve como veio. */
async function bytes(url) {
  const b = new Uint8Array(await (await baixa(url)).arrayBuffer());
  if (b[0] !== 0x1f || b[1] !== 0x8b) return { b, kb: b.length / 1000 };
  const s = new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'));
  return { b: new Uint8Array(await new Response(s).arrayBuffer()), kb: b.length / 1000 };
}

/** Um ladrilho, guardando só os últimos usados. */
function ladrilho(url) {
  const p = guarda(url, bytes);
  if (guardados.delete(url)) guardados.set(url, p); // vai para o fim da fila
  const velhos = [...guardados.keys()].filter((k) => k.includes('/l/'));
  velhos.slice(0, -LADRILHOS).forEach((k) => guardados.delete(k));
  return p;
}

/** A previsão do dia, lida do servidor (e não do cache) uma vez por worker: todos os quadros da cidade usam a mesma. */
async function previsao(base) {
  const m = await guarda(`${base}niveis30.json`, async (url) => (await baixa(url, { cache: 'no-cache' })).json());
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
  const dados = await Promise.all(lad.map(([i, j]) => ladrilho(`${baseAreas}l/${i}_${j}.bin?${ar.versao}`)));
  const t1 = performance.now();
  const q = monta(lad.map(([i, j], k) => [i, j, abre(dados[k].b)]), r0, c0);
  const passo = passoCm(ar.grade, r0), mem = memoria(q, ar.regras.limiar);
  const classes = pv.m.dias.map((_, d) => preve(q, pv.nivel(d), ar.regras, passo, mem));
  const mapa = empilha(classes, q, mascara), conta = new Uint8Array(mapa.length); // os km² são da parte do município que tem previsão
  let sem = 0;
  for (let p = 0; p < mapa.length; p++) if (mapa[p] & DENTRO) { if (mapa[p] & SEM) sem++; else conta[p] = 1; }
  const km2 = classes.map((c) => areas(c, passo, conta)), t2 = performance.now();
  return {
    dias: pv.m.dias, mapa, km2, sem_km2: (sem * passo[0] * passo[1]) / 1e10, previsao: pv.m,
    medidas: { baixar_ms: t1 - t0, calcular_ms: t2 - t1, pacote_kb: dados.reduce((s, d) => s + d.kb, 0), niveis_kb: pv.kb },
  };
}

self.onmessage = async ({ data }) => {
  try {
    const r = await roda(data);
    self.postMessage({ id: data.id, ok: r }, [r.mapa.buffer]);
  } catch (e) {
    self.postMessage({ id: data.id, erro: e.message });
  }
};
