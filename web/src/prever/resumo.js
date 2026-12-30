// Textos do resultado: áreas, datas e avisos. Só JavaScript puro, para os testes rodarem no Node.
const FUSO = 'America/Sao_Paulo';
const meioDia = (iso) => new Date(`${iso}T12:00:00Z`);
const n1 = (x) => x.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export const hojeIso = (agora = new Date()) => agora.toLocaleDateString('sv-SE', { timeZone: FUSO });
export const semana = (iso) => meioDia(iso).toLocaleDateString('pt-BR', { weekday: 'short', timeZone: 'UTC' }).replace('.', '');
export const diaMes = (iso) => meioDia(iso).toLocaleDateString('pt-BR', { day: 'numeric', month: 'numeric', timeZone: 'UTC' });
export const porExtenso = (iso) => meioDia(iso).toLocaleDateString('pt-BR', { weekday: 'long', day: 'numeric', month: 'long', timeZone: 'UTC' });

export const km2 = (x) => (x <= 0 ? '0 km²' : x < 0.1 ? '< 0,1 km²' : `${n1(x)} km²`);
export const pct = (x, total) => { const p = total > 0 ? (100 * x) / total : 0; return p <= 0 ? '0%' : p < 0.1 ? '< 0,1%' : `${n1(p)}%`; };

/** Faixas do mapa, da mais grave para a mais leve. faixa: o número que o motor usa. */
export const FAIXAS = [
  { faixa: 3, cor: 'vermelho', nome: 'Alagamento previsto', explica: '' },
  { faixa: 2, cor: 'laranja', nome: 'Pode alagar: chance alta', explica: 'até 200 m da água prevista e até 1,5 m acima dela' },
  { faixa: 1, cor: 'amarelo', nome: 'Pode alagar: chance baixa, fique de olho', explica: 'até 500 m da água prevista e até 5 m acima dela' },
];

/** Dia com mais área em vermelho (no empate, com mais laranja e depois amarelo). -1 se não há nada em nenhum dia. */
export function piorDia(tabela) {
  let pior = -1;
  tabela.forEach((d, i) => {
    if (d[1] + d[2] + d[3] <= 0) return;
    const p = tabela[pior];
    if (!p || d[3] > p[3] || (d[3] === p[3] && (d[2] > p[2] || (d[2] === p[2] && d[1] > p[1])))) pior = i;
  });
  return pior;
}

/** Avisos sobre a previsão carregada (além do aviso fixo da página). */
export function avisos(previsao, hoje = hojeIso()) {
  const de = hojeIso(new Date(previsao.gerado_em)), atraso = Math.round((meioDia(hoje) - meioDia(de)) / 864e5), a = [];
  if (atraso === 1) a.push(`A previsão de hoje ainda não saiu. Esta é de ontem, ${diaMes(de)}.`);
  if (atraso > 1) a.push(`Previsão desatualizada: ela é de ${diaMes(de)}, há ${atraso} dias. Não use para decidir o que fazer hoje.`);
  if (!previsao.reguas?.length) a.push('Esta previsão saiu sem as medidas dos rios da ANA. Cheias grandes podem aparecer menores do que serão.');
  return a;
}

export const feitaEm = (previsao) => new Date(previsao.gerado_em).toLocaleString('pt-BR', { timeZone: FUSO, day: 'numeric', month: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' }).replace(',', ' às');
