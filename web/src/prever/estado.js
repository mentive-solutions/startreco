// Onde a pessoa está no Prever. O endereço (hash) é a única fonte: todo clique muda o hash, e a página se redesenha a partir dele.
// Assim o Voltar do navegador, um link compartilhado e o F5 caem sempre no mesmo lugar.
//
//   #/                        brasil      escolher o estado
//   #/RS                      estado      escolher a cidade
//   #/RS/4314902              cidade      cidade grande: escolher o bloco
//   #/RS/4314902/b3           area        mapa travado, com o botão Prever (a cidade pequena já cai aqui em #/RS/4303905)
//   #/RS/4314902/b3/previsao  previsao    prevendo e, depois, o resultado
//
// Só JavaScript puro, para os testes rodarem no Node.

export const UFS = Object.fromEntries([
  [12, 'AC', 'Acre'], [27, 'AL', 'Alagoas'], [16, 'AP', 'Amapá'], [13, 'AM', 'Amazonas'], [29, 'BA', 'Bahia'], [23, 'CE', 'Ceará'],
  [53, 'DF', 'Distrito Federal'], [32, 'ES', 'Espírito Santo'], [52, 'GO', 'Goiás'], [21, 'MA', 'Maranhão'], [51, 'MT', 'Mato Grosso'],
  [50, 'MS', 'Mato Grosso do Sul'], [31, 'MG', 'Minas Gerais'], [15, 'PA', 'Pará'], [25, 'PB', 'Paraíba'], [41, 'PR', 'Paraná'],
  [26, 'PE', 'Pernambuco'], [22, 'PI', 'Piauí'], [33, 'RJ', 'Rio de Janeiro'], [24, 'RN', 'Rio Grande do Norte'], [43, 'RS', 'Rio Grande do Sul'],
  [11, 'RO', 'Rondônia'], [14, 'RR', 'Roraima'], [42, 'SC', 'Santa Catarina'], [35, 'SP', 'São Paulo'], [28, 'SE', 'Sergipe'], [17, 'TO', 'Tocantins'],
].map(([id, sigla, nome]) => [sigla, { id: String(id), sigla, nome }]));

export const siglaDe = (cod) => Object.keys(UFS).find((s) => UFS[s].id === String(cod).slice(0, 2));

/** { uf, cidade, bloco, previsao } de um hash. Não confere se existe: isso é com arruma. */
export function leRota(hash) {
  const [uf = null, cidade = null, ...resto] = String(hash).replace(/^#?\/?/, '').split('/').filter(Boolean);
  const b = resto.map((x) => /^b(\d+)$/.exec(x)).find(Boolean);
  return { uf: uf && uf.toUpperCase(), cidade, bloco: b ? Number(b[1]) : null, previsao: resto.includes('previsao') };
}

export function escreveRota({ uf, cidade, bloco, previsao } = {}) {
  return `#/${[uf, uf && cidade, uf && cidade && bloco && `b${bloco}`, uf && cidade && previsao && 'previsao'].filter(Boolean).join('/')}`;
}

/** Deixa só o que existe. cidades: municipios do areas.json. emBreve: a cidade pedida ainda não tem previsão. */
export function arruma(rota, cidades) {
  const uf = UFS[rota.uf] ? rota.uf : null;
  if (!uf || !rota.cidade) return { uf, cidade: null, bloco: null, previsao: false };
  const c = siglaDe(rota.cidade) === uf ? cidades[rota.cidade] : null;
  if (!c) return { uf, cidade: null, bloco: null, previsao: false, emBreve: siglaDe(rota.cidade) === uf ? rota.cidade : undefined };
  const n = c.quadros.length, bloco = n > 1 && rota.bloco >= 1 && rota.bloco <= n ? rota.bloco : null;
  return { uf, cidade: rota.cidade, bloco, previsao: rota.previsao && (n === 1 || bloco !== null) };
}

/** Nível de uma rota já arrumada. */
export function nivel({ uf, cidade, bloco, previsao }, cidades) {
  if (!uf) return 'brasil';
  if (!cidade) return 'estado';
  if (cidades[cidade].quadros.length > 1 && !bloco) return 'cidade';
  return previsao ? 'previsao' : 'area';
}

/** Para onde vai o Voltar: do resultado e da área travada, para a escolha de blocos (cidade grande) ou de cidades. */
export function acima({ uf, cidade, bloco }) {
  if (bloco) return { uf, cidade };
  return cidade ? { uf } : {};
}
