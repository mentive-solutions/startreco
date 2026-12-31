// Onde a pessoa está no Prever. O endereço (hash) é a única fonte: todo clique muda o hash, e a página se redesenha a partir dele.
// Assim o Voltar do navegador, um link compartilhado e o F5 caem sempre no mesmo lugar.
//
//   #/            brasil   escolher o estado
//   #/RS          estado   escolher a cidade
//   #/RS/4314902  cidade   montando o mapa e, depois, o resultado
//
// O que vier depois da cidade é ignorado: links antigos terminam em /previsao ou têm o número de um bloco.
// Só JavaScript puro, para os testes rodarem no Node.

export const UFS = Object.fromEntries([
  [12, 'AC', 'Acre'], [27, 'AL', 'Alagoas'], [16, 'AP', 'Amapá'], [13, 'AM', 'Amazonas'], [29, 'BA', 'Bahia'], [23, 'CE', 'Ceará'],
  [53, 'DF', 'Distrito Federal'], [32, 'ES', 'Espírito Santo'], [52, 'GO', 'Goiás'], [21, 'MA', 'Maranhão'], [51, 'MT', 'Mato Grosso'],
  [50, 'MS', 'Mato Grosso do Sul'], [31, 'MG', 'Minas Gerais'], [15, 'PA', 'Pará'], [25, 'PB', 'Paraíba'], [41, 'PR', 'Paraná'],
  [26, 'PE', 'Pernambuco'], [22, 'PI', 'Piauí'], [33, 'RJ', 'Rio de Janeiro'], [24, 'RN', 'Rio Grande do Norte'], [43, 'RS', 'Rio Grande do Sul'],
  [11, 'RO', 'Rondônia'], [14, 'RR', 'Roraima'], [42, 'SC', 'Santa Catarina'], [35, 'SP', 'São Paulo'], [28, 'SE', 'Sergipe'], [17, 'TO', 'Tocantins'],
].map(([id, sigla, nome]) => [sigla, { id: String(id), sigla, nome }]));

export const siglaDe = (cod) => Object.keys(UFS).find((s) => UFS[s].id === String(cod).slice(0, 2));

/** { uf, cidade } de um hash. Não confere se existe: isso é com arruma. */
export function leRota(hash) {
  const [uf = null, cidade = null] = String(hash).replace(/^#?\/?/, '').split('/').filter(Boolean);
  return { uf: uf && uf.toUpperCase(), cidade };
}

export const escreveRota = ({ uf, cidade } = {}) => `#/${[uf, uf && cidade].filter(Boolean).join('/')}`;

/** Deixa só o que existe. cidades: as que têm previsão, por código. emBreve: a cidade pedida ainda não tem previsão. */
export function arruma(rota, cidades) {
  const uf = UFS[rota.uf] ? rota.uf : null;
  if (!uf || !rota.cidade) return { uf, cidade: null };
  if (siglaDe(rota.cidade) === uf && cidades[rota.cidade]) return { uf, cidade: rota.cidade };
  return { uf, cidade: null, emBreve: siglaDe(rota.cidade) === uf ? rota.cidade : undefined };
}

/** Nível de uma rota já arrumada. */
export const nivel = ({ uf, cidade }) => (!uf ? 'brasil' : !cidade ? 'estado' : 'cidade');

/** Para onde vai o Voltar. */
export const acima = ({ uf, cidade }) => (cidade ? { uf } : {});
