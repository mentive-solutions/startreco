// Motor do Prever: abre os pacotes de área e pinta as faixas do mapa de cada dia.
// São as mesmas contas de pipeline/startreco/areas30.py e physics30.py (faixas), todas em inteiros e em centímetros, para o
// resultado ser igual pixel a pixel. Quem mudar um lado muda o outro: pipeline/tests/test_motor_js.py compara os dois.
// Só JavaScript puro, sem nada do navegador: roda no Web Worker (worker.js) e no Node, nos testes.

export const LADO = 256; // pixels de um ladrilho
export const AREA = 512; // pixels de um quadro, uns 15 km
export const FOLGA = 20; // pixels em volta do quadro, para as faixas não pararem na beira
export const N = AREA + 2 * FOLGA;
export const AGUA = 254, SEM_CHAO = 32000;
export const NADA = 0, AMARELO = 1, LARANJA = 2, VERMELHO = 3;
export const DENTRO = 0x40000000, SEM = 0x80000000; // marcas de empilha: é do município; fora da bacia, sem previsão
const VERSAO = 1, COM_CORREGOS = 2, FORA = 255, SEM_PERTO = 32767, Q = LADO * LADO;

// ---------- ladrilho ----------
function camada(b, i) {
  const a = new Int32Array(Q);
  for (let r = 0, p = 0; r < LADO; r++) {
    for (let c = 0; c < LADO; c++, p++) {
      const z = b[i + p] | (b[i + Q + p] << 8);
      a[p] = ((z >>> 1) ^ -(z & 1)) + (c ? a[p - 1] : r ? a[p - LADO] : 0);
    }
  }
  return a;
}

/** Abre um ladrilho já descomprimido (Uint8Array): barreira (cm), chao (dm), trecho (número global) e susc (0 a 250).
 *  Na região com córregos, também barreira_corrego e corrego, a camada deles. */
export function abre(b) {
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength), versao = b.length > 8 ? v.getUint16(4, true) : 0;
  if (String.fromCharCode(...b.subarray(0, 4)) !== 'ST30' || (versao !== VERSAO && versao !== COM_CORREGOS)) throw new Error('Pacote de área em formato desconhecido.');
  const n = v.getUint16(6, true), i = 8 + 4 * n;
  if (b.length !== i + (versao === COM_CORREGOS ? 9 : 6) * Q) throw new Error('Pacote de área incompleto.');
  const ids = Int32Array.from({ length: n }, (_, k) => v.getInt32(8 + 4 * k, true));
  const numeros = (de) => Int32Array.from({ length: Q }, (_, p) => ids[b[de + p]]);
  const l = { barreira: camada(b, i), chao: camada(b, i + 2 * Q), trecho: numeros(i + 4 * Q), susc: b.slice(i + 5 * Q, i + 6 * Q) };
  return versao === COM_CORREGOS ? { ...l, barreira_corrego: camada(b, i + 6 * Q), corrego: numeros(i + 8 * Q) } : l;
}

// ---------- quadro ----------
/** Ladrilhos [linha, coluna] que cobrem o quadro que começa no pixel (r0, c0), com a folga. */
export function ladrilhosDoQuadro(r0, c0) {
  const faixa = (x) => {
    const a = Math.floor((x - FOLGA) / LADO), b = Math.floor((x + AREA + FOLGA - 1) / LADO);
    return Array.from({ length: b - a + 1 }, (_, k) => a + k);
  };
  return faixa(r0).flatMap((i) => faixa(c0).map((j) => [i, j]));
}

/** Junta os ladrilhos (lista de [linha, coluna, abre(...)]) num quadro com folga. O que falta é terra fora da bacia. */
export function monta(ladrilhos, r0, c0) {
  const q = { barreira: new Int32Array(N * N), chao: new Int32Array(N * N).fill(SEM_CHAO), trecho: new Int32Array(N * N), susc: new Uint8Array(N * N).fill(FORA) };
  if (ladrilhos.some(([, , l]) => l.corrego)) Object.assign(q, { barreira_corrego: new Int32Array(N * N), corrego: new Int32Array(N * N) });
  for (const [i, j, l] of ladrilhos) {
    const a = i * LADO - (r0 - FOLGA), b = j * LADO - (c0 - FOLGA);
    const ca = Math.max(b, 0), cb = Math.min(b + LADO, N);
    if (ca >= cb) continue;
    for (let r = Math.max(a, 0); r < Math.min(a + LADO, N); r++) {
      const de = (r - a) * LADO - b;
      for (const k in q) q[k].set(l[k].subarray(de + ca, de + cb), r * N + ca);
    }
  }
  return q;
}

/** Altura e largura (cm) do pixel no meio do quadro. grade: { norte, res }. */
export function passoCm(grade, r0) {
  const m = grade.res * 111320;
  return [Math.round(m * 100), Math.round(m * Math.cos(((grade.norte - (r0 + AREA / 2) * grade.res) * Math.PI) / 180) * 100)];
}

// ---------- um dia ----------
/** Memória usada em todos os dias: evita criar vetores grandes dez vezes. */
export function memoria(q, limiar) {
  const so = (trecho) => { // só estes pixels podem ser previstos
    const pode = new Int32Array(N * N);
    let n = 0;
    for (let p = 0; p < N * N; p++) if (trecho[p] > 0 && q.susc[p] >= limiar && q.susc[p] < AGUA) pode[n++] = p;
    return pode.subarray(0, n);
  };
  return { pode: so(q.trecho), pode_corrego: q.corrego && so(q.corrego), prevista: new Uint8Array(N * N), lamina: new Int32Array(N * N), perto: new Int16Array(N * N), out: new Uint8Array(N * N), fila: new Int32Array(N * N), visto: new Uint8Array(N * N) };
}

/** Para cada pixel, quantas linhas até o pixel previsto mais perto na mesma coluna (no empate, o de cima). */
function pertoNaColuna(prevista, perto, ry) {
  const u = new Int32Array(N).fill(-1);
  for (let i = 0, p = 0; i < N; i++) {
    for (let j = 0; j < N; j++, p++) {
      if (prevista[p]) u[j] = i;
      perto[p] = u[j] >= 0 && i - u[j] <= ry ? u[j] - i : SEM_PERTO;
    }
  }
  u.fill(-1);
  for (let i = N - 1; i >= 0; i--) {
    for (let j = 0, p = i * N; j < N; j++, p++) {
      if (prevista[p]) u[j] = i;
      if (u[j] >= 0 && u[j] - i <= ry && u[j] - i < Math.abs(perto[p])) perto[p] = u[j] - i;
    }
  }
}

/** Pedaços secos de até `max` pixels, cercados por alagamento ou água, viram vermelho. Os que tocam a beira ficam de fora. */
function ilhas(prevista, agua, max, { fila, visto, out }) {
  visto.fill(0);
  for (let s = 0; s < N * N; s++) {
    if (visto[s] || prevista[s] || agua[s] === AGUA) continue;
    let ini = 0, fim = 0, beira = false;
    fila[fim++] = s; visto[s] = 1;
    while (ini < fim) {
      const p = fila[ini++], j = p % N;
      if (j === 0 || j === N - 1 || p < N || p >= N * (N - 1)) beira = true;
      if (j > 0 && !visto[p - 1] && !prevista[p - 1] && agua[p - 1] !== AGUA) { visto[p - 1] = 1; fila[fim++] = p - 1; }
      if (j < N - 1 && !visto[p + 1] && !prevista[p + 1] && agua[p + 1] !== AGUA) { visto[p + 1] = 1; fila[fim++] = p + 1; }
      if (p >= N && !visto[p - N] && !prevista[p - N] && agua[p - N] !== AGUA) { visto[p - N] = 1; fila[fim++] = p - N; }
      if (p < N * (N - 1) && !visto[p + N] && !prevista[p + N] && agua[p + N] !== AGUA) { visto[p + N] = 1; fila[fim++] = p + N; }
    }
    if (!beira && fim <= max) for (let k = 0; k < fim; k++) out[fila[k]] = VERMELHO;
  }
}

/** Faixa do mapa em cada pixel do quadro, sem a folga (Uint8Array de AREA x AREA). O córrego enche rápido demais para a conta por dia: a
 *  água dele para no laranja, e onde o mapa dos rios é mais forte vale o dos rios.
 *  nivel: Uint16Array com o nível (cm) de cada trecho no dia; regras: as do areas.json; passo: de passoCm; mem: de memoria. */
export function preve(q, nivel, regras, passo, mem) {
  const fim = pinta(q, q.trecho, q.barreira, mem.pode, nivel, regras, passo, mem);
  if (!q.corrego) return fim;
  const c = pinta(q, q.corrego, q.barreira_corrego, mem.pode_corrego, nivel, regras, passo, mem);
  for (let p = 0; p < fim.length; p++) fim[p] = Math.max(fim[p], Math.min(c[p], LARANJA));
  return fim;
}

/** O mapa de uma camada de água só, a dos rios ou a dos córregos. */
function pinta({ chao, susc }, trecho, barreira, pode, nivel, regras, [alto, largo], mem) {
  const { prevista, lamina, perto, out } = mem;
  prevista.fill(0); out.fill(0);
  let tem = false;
  for (let k = 0; k < pode.length; k++) {
    const p = pode[k], h = nivel[trecho[p]] - barreira[p];
    if (h >= regras.lamina_cm) { prevista[p] = 1; lamina[p] = h; tem = true; }
  }
  if (!tem) return new Uint8Array(AREA * AREA);

  // Faixas de alerta: distância e altura até o pixel previsto mais perto. No empate, coluna mais próxima, esquerda, de cima
  const faixas = regras.faixas.map(([m, cm]) => [(m * 100) ** 2, cm]); // da mais larga (amarelo) para a mais estreita (vermelho)
  const raio = Math.max(...regras.faixas.map(([m]) => m * 100)), ry = Math.floor(raio / alto), rx = Math.floor(raio / largo);
  pertoNaColuna(prevista, perto, ry);
  for (let i = 0, p = 0; i < N; i++) {
    for (let j = 0; j < N; j++, p++) {
      if (prevista[p] || chao[p] === SEM_CHAO || susc[p] === AGUA) continue;
      let melhor = raio * raio + 1, a = -1;
      for (let k = 0; k <= rx; k++) {
        const dx = (k * largo) ** 2;
        if (dx >= melhor) break;
        if (j >= k && perto[p - k] !== SEM_PERTO) {
          const d = (perto[p - k] * alto) ** 2 + dx;
          if (d < melhor) { melhor = d; a = p - k + perto[p - k] * N; }
        }
        if (j + k < N && perto[p + k] !== SEM_PERTO) {
          const d = (perto[p + k] * alto) ** 2 + dx;
          if (d < melhor) { melhor = d; a = p + k + perto[p + k] * N; }
        }
      }
      if (a < 0 || chao[a] === SEM_CHAO) continue;
      const sobe = (chao[p] - chao[a]) * 10 - lamina[a];
      for (let f = 0; f < faixas.length; f++) if (melhor <= faixas[f][0] && sobe <= faixas[f][1]) out[p] = f + 1;
    }
  }
  ilhas(prevista, susc, regras.ilha_px, mem);
  const fim = new Uint8Array(AREA * AREA);
  for (let i = 0; i < AREA; i++) {
    for (let j = 0, p = (i + FOLGA) * N + FOLGA; j < AREA; j++, p++) fim[i * AREA + j] = prevista[p] ? VERMELHO : susc[p] === AGUA ? NADA : out[p];
  }
  return fim;
}

/** Os dias de um quadro num número por pixel: 2 bits por dia com a faixa (o 1º dia nos mais baixos), DENTRO e SEM. Sem mascara, tudo é DENTRO.
 *  Fora da bacia não há previsão: nenhuma faixa. */
export function empilha(classes, q, mascara) {
  const m = new Uint32Array(AREA * AREA);
  classes.forEach((c, d) => { for (let p = 0; p < m.length; p++) if (c[p]) m[p] |= c[p] << (2 * d); });
  for (let i = 0, p = 0; i < AREA; i++) for (let j = 0; j < AREA; j++, p++) m[p] = (!mascara || mascara[p] ? DENTRO : 0) | (q.susc[(i + FOLGA) * N + FOLGA + j] === FORA ? SEM : m[p]);
  return m;
}

/** Área (km²) de cada faixa, [nada, amarelo, laranja, vermelho]. mascara: conta só os pixels diferentes de zero (o município). */
export function areas(classes, [alto, largo], mascara) {
  const n = [0, 0, 0, 0];
  for (let p = 0; p < classes.length; p++) if (!mascara || mascara[p]) n[classes[p]]++;
  return n.map((x) => (x * alto * largo) / 1e10);
}
