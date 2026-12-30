// A previsão da cidade inteira. O motor calcula quadros de ~15 km; a cidade é coberta por quantos forem precisos, calculados em separado e
// colados num mapa só. Quem usa a página não vê os quadros.
import { caixaDaCidade, caixaDoQuadro, cola, mascara, mosaico, quadrosDaCaixa } from './areas.js';

/** geo: contorno do município, ou null (sem o IBGE: valem os quadros do areas.json, inteiros). aoAndar(parte): de 0 a 1.
 *  Devolve { dias, km2: [[nada, amarelo, laranja, vermelho]] por dia, sem_km2: a parte sem previsão, previsao, mapa: o mosaico }. */
export async function preveCidade(motor, { grade, quadros, geo }, aoAndar = () => {}) {
  const caixa = caixaDaCidade(grade, quadros, geo), lista = geo ? quadrosDaCaixa(grade, quadros, caixa) : quadros, mapa = mosaico(grade, caixa);
  let feitos = 0, r = null;
  const fila = lista.values();
  const trabalha = async () => {
    for (const q of fila) {
      const m = geo ? mascara(geo, caixaDoQuadro(grade, q), grade.res) : undefined;
      if (m !== null) {
        const x = await motor.preve(q, m);
        if (r && x.previsao.gerado_em !== r.previsao.gerado_em) throw new Error('Uma previsão nova chegou durante o cálculo.');
        r ??= { dias: x.dias, previsao: x.previsao, km2: x.dias.map(() => [0, 0, 0, 0]), sem_km2: 0, mapa };
        r.sem_km2 += x.sem_km2;
        x.km2.forEach((t, d) => t.forEach((v, f) => { r.km2[d][f] += v; }));
        cola(mapa, q, x.mapa);
      }
      aoAndar(++feitos / lista.length);
    }
  };
  await Promise.all(Array.from({ length: motor.cabem }, trabalha));
  if (!r) throw new Error('O contorno da cidade veio vazio.');
  return r;
}
