// Limites e nomes do IBGE, usados por navegar.html e prever.html.
export const IBGE = 'https://servicodados.ibge.gov.br/api';
const GEO = 'formato=application/vnd.geo+json';

export const getJson = async (url, opcoes) => { const r = await fetch(url, opcoes); if (!r.ok) throw new Error(`${r.status} ${url}`); return r.json(); };

/** Malha do IBGE em GeoJSON. o_que: 'paises/BR', 'estados/43', 'municipios/4314902'; dentro: divisão que vem separada. */
export const malha = (o_que, { dentro, qualidade = 'minima' } = {}) => getJson(`${IBGE}/v3/malhas/${o_que}?${GEO}&qualidade=${qualidade}${dentro ? `&intrarregiao=${dentro}` : ''}`);

/** [oeste, sul, leste, norte] de um GeoJSON. */
export function bbox(geo) {
  let b = [180, 90, -180, -90];
  const visitar = (c) => { if (typeof c[0] === 'number') b = [Math.min(b[0], c[0]), Math.min(b[1], c[1]), Math.max(b[2], c[0]), Math.max(b[3], c[1])]; else c.forEach(visitar); };
  (geo.features || [geo]).forEach((f) => visitar((f.geometry || f).coordinates));
  return b;
}
