// A previsão da cidade inteira. O motor calcula quadros de ~15 km; a cidade é coberta por quantos forem precisos, calculados em separado e
// colados num mapa só. Quem usa a página não vê os quadros. A cidade na divisa de duas bacias tem uma parte em cada: cada uma é prevista com a
// água da sua bacia, e os dois mapas viram um.
import { DENTRO } from '../motor/fisica.js';
import { adianta, caixaDaCidade, caixaDoQuadro, cola, desloca, mascara, mosaico, quadrosDaCaixa, une } from './areas.js';

const soma = (t) => t.reduce((a, b) => a + b, 0);

/** partes: as da cidade (juntaCidades). geo: contorno do município, ou null (sem o IBGE: valem os quadros do areas.json, inteiros).
 *  aoAndar(parte): de 0 a 1. Devolve { dias, km2: [[nada, amarelo, laranja, vermelho]] por dia, sem_km2: a parte sem previsão, previsoes: uma por
 *  parte, mapa: o mosaico, grade: a dele }. */
export async function preveCidade(motor, { partes, geo }, aoAndar = () => {}) {
  const caixa = caixaDaCidade(partes, geo), { grade } = partes[0], listas = partes.map((p) => (geo ? quadrosDaCaixa(p.grade, p.quadros, caixa) : p.quadros)), total = listas.flat().length, prontas = [];
  let feitos = 0;
  for (const [i, p] of partes.entries()) prontas.push(await umaParte(motor, p, listas[i], geo, { grade, mapa: mosaico(grade, caixa) }, () => aoAndar(++feitos / total)));
  return { ...juntaPartes(prontas), grade };
}

async function umaParte(motor, { regiao, grade }, quadros, geo, { grade: aMesma, mapa }, andou) {
  const [linhas, colunas] = desloca(aMesma, grade), fila = quadros.values();
  let r = null;
  const trabalha = async () => {
    for (const q of fila) {
      const m = geo ? mascara(geo, caixaDoQuadro(grade, q), grade.res) : undefined;
      if (m !== null) {
        const x = await motor.preve(regiao, q, m);
        if (r && x.previsao.gerado_em !== r.previsao.gerado_em) throw new Error('Uma previsão nova chegou durante o cálculo.');
        r ??= { dias: x.dias, previsao: x.previsao, km2: x.dias.map(() => [0, 0, 0, 0]), sem_km2: 0, mapa };
        r.sem_km2 += x.sem_km2;
        x.km2.forEach((t, d) => t.forEach((v, f) => { r.km2[d][f] += v; }));
        cola(mapa, [q[0] + linhas, q[1] + colunas], x.mapa);
      }
      andou();
    }
  };
  await Promise.all(Array.from({ length: motor.cabem }, trabalha));
  if (!r) throw new Error('O contorno da cidade veio vazio.');
  return r;
}

/** As partes da cidade num resultado só. Se uma previsão começa num dia e a outra em outro, ficam os dias que as duas têm. */
export function juntaPartes(ps) {
  const previsoes = ps.map((p) => p.previsao);
  if (ps.length === 1) { const [{ dias, km2, sem_km2, mapa }] = ps; return { dias, km2, sem_km2, mapa, previsoes }; }
  const dias = ps[0].dias.filter((d) => ps.every((p) => p.dias.includes(d)));
  if (!dias.length) throw new Error('As previsões das bacias desta cidade são de datas diferentes.');
  const de = ps.map((p) => p.dias.indexOf(dias[0]));
  ps.forEach((p, i) => adianta(p.mapa, de[i]));
  const sem_km2 = Math.max(0, ps[0].sem_km2 - soma(ps.slice(1).map((p) => soma(p.km2[0])))); // o que falta a uma bacia, as outras cobrem
  return { dias, km2: dias.map((_, d) => [0, 1, 2, 3].map((f) => soma(ps.map((p, i) => p.km2[de[i] + d][f])))), sem_km2, mapa: ps.map((p) => p.mapa).reduce(une), previsoes };
}

/** O mesmo que o preveCidade devolve, para uma cidade em que o resumo do dia não achou nada previsto: o mapa é só o contorno, e ninguém baixa
 *  os pacotes do relevo à toa. Só vale para a cidade de uma parte só. */
export function cidadeLimpa({ partes: [{ grade, quadros }], geo }, previsao) {
  const caixa = caixaDaCidade([], geo), mapa = mosaico(grade, caixa);
  for (const q of quadrosDaCaixa(grade, quadros, caixa)) {
    const m = mascara(geo, caixaDoQuadro(grade, q), grade.res);
    if (m) cola(mapa, q, Uint32Array.from(m, (v) => v * DENTRO));
  }
  return { dias: previsao.dias, km2: previsao.dias.map(() => [0, 0, 0, 0]), sem_km2: 0, previsoes: [previsao], mapa, grade };
}
