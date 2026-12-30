// Transforma as faixas de um dia (0 nada, 1 amarelo, 2 laranja, 3 vermelho) em imagem. Cada pixel do modelo vira ESCALA x ESCALA pontos,
// para caber o contorno e a hachura do amarelo: as faixas se distinguem também sem a cor.
import { LADO } from './areas.js';

export const ESCALA = 3;
const rgba = (r, g, b, a) => ((Math.round(a * 255) << 24) | (b << 16) | (g << 8) | r) >>> 0; // ordem dos bytes de um ImageData
const FUNDO = [0, rgba(250, 204, 21, 0.3), rgba(249, 115, 22, 0.66), rgba(200, 24, 24, 0.74)];
const BORDA = [0, rgba(146, 90, 5, 0.95), rgba(180, 60, 8, 1), rgba(110, 10, 10, 1)];
const RISCO = rgba(202, 138, 4, 0.95);

/** out: Uint32Array de (LADO * ESCALA)²; periodo: distância entre os riscos do amarelo, em pontos. */
export function pinta(classes, out, periodo = 12) {
  const E = ESCALA, L = LADO * E;
  out.fill(0);
  for (let i = 0, p = 0; i < LADO; i++) {
    for (let j = 0; j < LADO; j++, p++) {
      const c = classes[p];
      if (!c) continue;
      const o = i * E * L + j * E;
      for (let a = 0; a < E; a++) for (let b = 0; b < E; b++) out[o + a * L + b] = c === 1 && ((i + j) * E + a + b) % periodo < periodo / 3 ? RISCO : FUNDO[c];
      // contorno: onde o vizinho é de uma faixa mais fraca
      if (i > 0 && classes[p - LADO] < c) for (let b = 0; b < E; b++) out[o + b] = BORDA[c];
      if (i < LADO - 1 && classes[p + LADO] < c) for (let b = 0; b < E; b++) out[o + (E - 1) * L + b] = BORDA[c];
      if (j > 0 && classes[p - 1] < c) for (let a = 0; a < E; a++) out[o + a * L] = BORDA[c];
      if (j < LADO - 1 && classes[p + 1] < c) for (let a = 0; a < E; a++) out[o + a * L + E - 1] = BORDA[c];
    }
  }
}
