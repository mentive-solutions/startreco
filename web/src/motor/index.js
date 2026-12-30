// Porta de entrada do motor para a página: cria os Web Workers e devolve promessas.

/** Quantos quadros calcular ao mesmo tempo neste aparelho: deixa um núcleo para a página e poupa memória no celular simples. */
export const quantos = ({ hardwareConcurrency = 2, deviceMemory = 8 } = navigator) => Math.max(1, Math.min(hardwareConcurrency - 1, deviceMemory <= 4 ? 2 : 4));

/** areas e previsao: pastas com areas.json e niveis30.json (terminam em /). Cada motor lê a previsão do dia uma vez: feche no fim e crie outro. */
export function criaMotor({ areas = 'areas30/', previsao = 'previsao30/', trabalhadores = 1 } = {}) {
  const abs = (p) => new URL(p, document.baseURI).href; // dentro do worker, um caminho relativo partiria do arquivo dele
  let id = 0;
  const equipe = Array.from({ length: trabalhadores }, () => {
    const w = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' }), espera = new Map();
    const falha = (e) => { for (const [, erra] of espera.values()) erra(new Error(e.message || 'O motor da previsão parou.')); espera.clear(); };
    w.onerror = falha;
    w.onmessage = ({ data }) => {
      const [resolve, erra] = espera.get(data.id) ?? [];
      espera.delete(data.id);
      if (data.erro) erra?.(new Error(data.erro)); else resolve?.(data.ok);
    };
    return { w, espera, falha };
  });
  return {
    /** Quadros que vale a pena pedir ao mesmo tempo: enquanto um é calculado, o seguinte já baixa. */
    cabem: 2 * trabalhadores,
    /** Os 10 dias no quadro [linha, coluna]: { dias, mapa: Uint32Array 512 x 512 (empilha, no fisica.js), km2: [[nada, amarelo, laranja, vermelho]],
     *  sem_km2: a parte fora da bacia, medidas, previsao }. mascara: 1 no que é do município; só isso entra nos km². */
    preve: (quadro, mascara) => new Promise((resolve, erra) => {
      const { w, espera } = equipe.reduce((a, b) => (b.espera.size < a.espera.size ? b : a));
      espera.set(++id, [resolve, erra]);
      w.postMessage({ id, quadro, mascara, baseAreas: abs(areas), basePrevisao: abs(previsao) });
    }),
    fecha: () => equipe.forEach(({ w, falha }) => { w.terminate(); falha({ message: 'O motor da previsão foi fechado.' }); }),
  };
}
