// Porta de entrada do motor para a página: cria o Web Worker e devolve promessas.

/** areas e previsao: pastas com areas.json e niveis30.json (terminam em /). */
export function criaMotor({ areas = 'areas30/', previsao = 'previsao30/' } = {}) {
  const w = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' });
  const espera = new Map();
  const abs = (p) => new URL(p, document.baseURI).href; // dentro do worker, um caminho relativo partiria do arquivo dele
  let id = 0;
  const falha = (e) => { for (const [, erra] of espera.values()) erra(new Error(e.message || 'O motor da previsão parou.')); espera.clear(); };
  w.onerror = falha;
  w.onmessage = ({ data }) => {
    const [resolve, erra] = espera.get(data.id) ?? [];
    espera.delete(data.id);
    if (data.erro) erra?.(new Error(data.erro)); else resolve?.(data.ok);
  };
  return {
    /** Mapa dos 10 dias no quadro [linha, coluna]: { dias, classes: [Uint8Array 512 x 512], km2: [[nada, amarelo, laranja, vermelho]], medidas, previsao }. */
    preve: (quadro, mascara) => new Promise((resolve, erra) => {
      espera.set(++id, [resolve, erra]);
      w.postMessage({ id, quadro, mascara, baseAreas: abs(areas), basePrevisao: abs(previsao) });
    }),
    fecha: () => { w.terminate(); falha({ message: 'O motor da previsão foi fechado.' }); },
  };
}
