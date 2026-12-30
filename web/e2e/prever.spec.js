import { test, expect } from '@playwright/test';
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';
import { AREA, areas as somaAreas, passoCm } from '../src/motor/fisica.js';
import { caixaDaCidade, cola, emVolta, mosaico, quadrosDaCaixa } from '../src/prever/areas.js';
import { acima, arruma, escreveRota, leRota, nivel } from '../src/prever/estado.js';
import { avisos, grau, km2, pct, piorDaCidade, piorDia, situacao } from '../src/prever/resumo.js';

// index.html: o fluxo inteiro, do Brasil ao resultado, com os pacotes de verdade de Campo Bom (fixtures/motor) e o IBGE simulado.
// "Porto Alegre" aqui é um município inventado, em duas partes: uma fora da bacia e outra dentro do quadro de Campo Bom. Ele ocupa 4 quadros e
// só 2 estão na lista do areas.json, como acontece com as cidades grandes de verdade.
const raiz = fileURLToPath(new URL('./fixtures/motor/', import.meta.url)), PNG = readFileSync(fileURLToPath(new URL('./fixtures/dia.png', import.meta.url)));
const areas = JSON.parse(readFileSync(`${raiz}areas30/areas.json`, 'utf8')), niveis = JSON.parse(readFileSync(`${raiz}previsao30/niveis30.json`, 'utf8'));
areas.municipios['4314902'] = { nome: 'Porto Alegre', bacia: 0.47, quadros: [[5588, 13463], [6100, 13463]] };
const CB = '4303905', POA = '4314902', CANOAS = '4304606';
const ret = (cod, w, s, e, n) => ({ type: 'Feature', properties: { codarea: cod }, geometry: { type: 'Polygon', coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] } });
const cidades = { [CB]: ret(CB, -51.1, -29.72, -51, -29.62), [POA]: ret(POA, -51.25, -29.72, -51.12, -29.5), [CANOAS]: ret(CANOAS, -51.1, -29.6, -51, -29.5) };
const PARTE = [-51.11, -29.72, -51.02, -29.62]; // a parte dentro do quadro de Campo Bom
const contornos = { ...cidades, [POA]: { ...cidades[POA], geometry: { type: 'MultiPolygon', coordinates: [ret(POA, -51.25, -29.72, -51.17, -29.5), ret(POA, ...PARTE)].map((f) => f.geometry.coordinates) } } };
const { grade } = areas, QUADRO = areas.municipios[CB].quadros[0], certo = gunzipSync(readFileSync(`${raiz}esperado.bin`)); // o mapa do Python, 10 dias
/** Dentro do quadro de Campo Bom, a caixa [oeste, sul, leste, norte] em pixels: [linha, linha, coluna, coluna]. */
const pixels = ([w, s, e, n]) => [(grade.norte - n) / grade.res - QUADRO[0], (grade.norte - s) / grade.res - QUADRO[0], (w - grade.oeste) / grade.res - QUADRO[1], (e - grade.oeste) / grade.res - QUADRO[1]].map(Math.round);
/** km² de cada faixa em cada dia, dentro da caixa, pelo mapa do Python. */
function doPython(caixa) {
  const [r1, r2, c1, c2] = pixels(caixa), m = new Uint8Array(AREA * AREA);
  for (let r = r1; r < r2; r++) m.fill(1, r * AREA + c1, r * AREA + c2);
  return niveis.dias.map((_, d) => somaAreas(certo.subarray(d * m.length, (d + 1) * m.length), passoCm(grade, QUADRO[0]), m));
}
const fc = (...f) => ({ type: 'FeatureCollection', features: f });
const soma = (iso, d) => new Date(Date.parse(`${iso}T12:00:00Z`) + d * 864e5).toISOString().slice(0, 10);
const hoje = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Sao_Paulo' });

/** O cidades30.json: Campo Bom com 14,6 km² no 6º dia e Porto Alegre com 0,4 km² no 7º. */
const resumo = (extra) => ({ gerado_em: new Date().toISOString(), versao: niveis.versao, dias: niveis.dias.map((_, d) => soma(hoje(), d)), calculados: 248, cidades: { [CB]: { dia: 5, km2: [14.605, 1.7, 1.9] }, [POA]: { dia: 6, km2: [0.42, 0.1, 0.2] } }, ...extra });

/** dias: 'hoje' troca as datas da cheia de 2024 pelas dos próximos 10 dias. ibge: false = fora do ar. falha(p): true = o arquivo dá erro. cidades30: o resumo por cidade; sem ele, 404. feita: a hora da previsão,
 *  a mesma para todos os workers da página. */
async function abre(page, hash = '', { dias = 'hoje', ibge = true, falha = () => false, espera = 0, cidades30 = null, feita = new Date().toISOString() } = {}) {
  const erros = [];
  page.on('pageerror', (e) => erros.push(String(e)));
  await page.route('https://tile.openstreetmap.org/**', (r) => r.fulfill({ body: PNG, contentType: 'image/png' }));
  await page.route('https://servicodados.ibge.gov.br/api/**', (r) => {
    if (!ibge) return r.fulfill({ status: 503, body: '' });
    const p = new URL(r.request().url()).pathname, cod = p.split('/').pop();
    if (p.includes('/paises/')) return r.fulfill({ json: fc(ret('43', -55, -32, -51, -28), ret('35', -50, -24, -47, -21)) });
    if (p.includes('/malhas/estados/43')) return r.fulfill({ json: fc(...Object.values(cidades)) });
    if (p.includes('/malhas/estados/')) return r.fulfill({ json: fc(ret('3550308', -47, -24, -46, -23)) });
    if (p.includes('/malhas/municipios/')) return r.fulfill({ json: fc(contornos[cod]) });
    return r.fulfill({ json: p.includes('/estados/43/') ? [{ id: 4303905, nome: 'Campo Bom' }, { id: 4314902, nome: 'Porto Alegre' }, { id: 4304606, nome: 'Canoas' }] : [{ id: 3550308, nome: 'São Paulo' }] });
  });
  await page.route(/\/(areas30|previsao30)\//, async (r) => {
    const p = new URL(r.request().url()).pathname.replace(/^\//, '');
    if (falha(p)) return r.fulfill({ status: 404, body: '' });
    if (p.endsWith('areas.json')) return r.fulfill({ json: areas });
    if (p.endsWith('niveis30.json')) return r.fulfill({ json: dias === 'hoje' ? { ...niveis, gerado_em: feita, dias: niveis.dias.map((_, d) => soma(hoje(), d)), reguas: [{ codigo: '1' }] } : niveis });
    if (cidades30 && p.endsWith('cidades30.json')) return r.fulfill({ json: cidades30 });
    if (espera && p.endsWith('niveis30.bin')) await new Promise((ok) => { setTimeout(ok, espera); });
    return existsSync(raiz + p) ? r.fulfill({ body: readFileSync(raiz + p), contentType: 'application/octet-stream' }) : r.fulfill({ status: 404, body: '' });
  });
  await page.goto(`./${hash}`);
  return erros;
}

// O tempo do cálculo é cobrado no motor.spec, que roda sozinho. Aqui os mapas desenhados por software dividem o processador: o resultado pode demorar.
const noNivel = (page, n) => expect(page.locator('body')).toHaveAttribute('data-nivel', n, { timeout: n === 'resultado' ? 20_000 : 5_000 });
const mapaPronto = async (page) => { await expect(page.locator('#carregando')).toBeHidden(); await expect(page.locator('#mapa')).toHaveAttribute('data-desenho', 'pronto', { timeout: 20_000 }); };
const mapaLivre = (page) => page.locator('.maplibregl-canvas-container.maplibregl-touch-drag-pan');
/** Onde um ponto (graus) aparece na tela, com o mapa enquadrado em caixa [oeste, sul, leste, norte], como faz o mapa.js. b: boundingBox do #mapa. */
function naTela(b, caixa, folga, [lon, lat]) {
  const y = (g) => (Math.log(Math.tan(Math.PI / 4 + (g * Math.PI) / 360)) * 180) / Math.PI;
  const [w, s, e, n] = [caixa[0], y(caixa[1]), caixa[2], y(caixa[3])], f = Math.min(folga, b.height / 24), k = Math.min((b.width - 2 * f) / (e - w), (b.height - 2 * f) / (n - s));
  return [b.x + b.width / 2 + (lon - (w + e) / 2) * k, b.y + b.height / 2 - (y(lat) - (s + n) / 2) * k];
}
/** Toca (ou, com 'move', passa o ponteiro) no mapa num ponto. */
async function tocaNoMapa(page, caixa, folga, ponto, gesto = 'click') {
  await mapaPronto(page);
  await page.mouse[gesto](...naTela(await page.locator('#mapa').boundingBox(), caixa, folga, ponto));
}

test('contas do caminho, da geometria e dos textos', () => {
  const c = areas.municipios, r = (h) => arruma(leRota(h), c);
  for (const [h, n] of [['', 'brasil'], ['#/RS', 'estado'], [`#/RS/${POA}`, 'cidade'], [`#/RS/${CB}`, 'cidade']]) {
    expect(nivel(r(h))).toBe(n);
    expect(escreveRota(r(h))).toBe(h || '#/');
  }
  for (const velho of ['/previsao', '/b9', '/b9/previsao']) expect(r(`#/RS/${POA}${velho}`)).toEqual({ uf: 'RS', cidade: POA }); // links de antes abrem a cidade
  expect(r(`#/SP/${POA}`)).toMatchObject({ uf: 'SP', cidade: null }); // cidade de outro estado
  expect(r(`#/RS/${CANOAS}`)).toMatchObject({ uf: 'RS', cidade: null, emBreve: CANOAS });
  expect(nivel(r('#/XX/<b>'))).toBe('brasil');
  expect([`#/RS/${POA}`, '#/RS'].map((h) => escreveRota(acima(r(h))))).toEqual(['#/RS', '#/']);

  const u = { type: 'Polygon', coordinates: [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]], [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]] }; // quadrado com um furo
  expect(emVolta(u).coordinates).toHaveLength(2);

  // a cidade grande: os quadros cobrem o contorno todo, também onde a lista do areas.json não tem quadro, e se juntam num mapa só
  const poa = c[POA].quadros, caixa = caixaDaCidade(grade, poa, contornos[POA].geometry), qs = quadrosDaCaixa(grade, poa, caixa), m = mosaico(grade, caixa);
  expect(caixa).toEqual([-51.25, -29.72, -51.02, -29.5]);
  expect(qs).toEqual([[5588, 13463], [5588, 13975], [6100, 13463], [6100, 13975]]);
  expect(caixaDaCidade(grade, poa).map((x) => x.toFixed(3))).toEqual(['-51.260', '-29.737', '-51.118', '-29.452']); // sem o IBGE
  qs.forEach((q, i) => cola(m, q, new Uint32Array(AREA * AREA).map((_, p) => (i + 1) * 1e6 + p)));
  const em = (r, k) => m.dados[(r - m.r) * m.w + k - m.c];
  expect(m.dados.every((v) => v > 0)).toBe(true);
  expect([em(6099, 13974), em(6099, 13975), em(6100, 13974), em(6100, 13975)]).toEqual([1e6 + 511 * 512 + 511, 2e6 + 511 * 512, 3e6 + 511, 4e6]);

  expect([km2(0), km2(0.02), km2(1234.56)]).toEqual(['0 km²', '< 0,1 km²', '1.234,6 km²']);
  expect([pct(0, 0), pct(0.01, 100), pct(1, 8)]).toEqual(['0%', '< 0,1%', '12,5%']);
  expect(piorDia([[9, 0, 0, 0], [5, 3, 0, 1], [5, 0, 3, 1], [9, 0, 0, 0]])).toBe(2);
  expect(piorDia([[9, 0, 0, 0]])).toBe(-1);
  const pv = { gerado_em: '2026-12-29T09:00:00Z', reguas: [{}] }; // 06h de Brasília
  expect(avisos(pv, '2026-12-29')).toEqual([]);
  expect(avisos(pv, '2026-12-30')[0]).toContain('de ontem, 29/12');
  expect(avisos({ ...pv, reguas: [] }, '2027-01-02')).toEqual([expect.stringContaining('há 4 dias'), expect.stringContaining('ANA')]);

  expect([0, 0.003, 1, 1.01, 10, 10.1].map(grau)).toEqual([1, 1, 1, 2, 2, 3]);
  const rs = { gerado_em: pv.gerado_em, dias: ['2026-12-29', '2026-12-30'], calculados: 248, cidades: { a: { dia: 1, km2: [12.34, 1, 1] }, b: { dia: 0, km2: [0, 0, 0.2] } } };
  expect(situacao(rs, '2026-12-29')).toEqual({ cidades: rs.cidades, texto: 'Há alagamento previsto em 1 das 248 cidades com previsão, nos próximos 10 dias.' });
  expect(situacao({ ...rs, cidades: {} }, '2026-12-30').texto).toBe('Nenhum alagamento previsto nos próximos 10 dias em nenhuma das 248 cidades com previsão. A previsão de hoje ainda não saiu. Esta é de ontem, 29/12.');
  expect(situacao(rs, '2026-12-31')).toEqual({ cidades: {}, texto: expect.stringContaining('há 2 dias') }); // previsão velha não colore
  expect(Object.values(rs.cidades).map((x) => piorDaCidade(x, rs.dias))).toEqual(['12,3 km² de alagamento previsto em 30/12', 'pode alagar numa parte em 29/12']);
});

test('cidade pequena, só tocando no mapa: do Brasil ao resultado e de volta', async ({ page }) => {
  const erros = await abre(page, '', { espera: 1500 });
  await noNivel(page, 'brasil');
  await expect(page.locator('#voltar')).toBeHidden();
  await tocaNoMapa(page, [-74, -34, -34, 5.5], 12, [-53, -30]);
  await noNivel(page, 'estado');
  await expect(page).toHaveURL(/#\/RS$/);
  await tocaNoMapa(page, [-51.2603, -29.7367, -50.9758, -29.4522], 16, [-51.05, -29.55]); // Canoas, ainda sem previsão
  await expect(page.locator('#passo')).toHaveText('Canoas ainda não tem previsão. Em breve.');
  await tocaNoMapa(page, [-51.2603, -29.7367, -50.9758, -29.4522], 16, [-51.05, -29.67]);
  await noNivel(page, 'prevendo'); // o toque na cidade já monta o mapa, sem outro botão
  await expect(page.locator('#carregando')).toHaveText('Montando o mapa…');
  await expect(page.locator('#passo')).toHaveText('Montando o mapa dos próximos 10 dias…');
  await expect(page.locator('h1')).toHaveText('Campo Bom');
  await expect(mapaLivre(page)).toHaveCount(0);
  await expect(page.locator('.maplibregl-ctrl-zoom-in')).toHaveCount(0);

  await noNivel(page, 'resultado');
  await expect(page).toHaveURL(new RegExp(`#/RS/${CB}$`));
  await expect(page.locator('#acao')).toBeHidden();
  await expect(page.locator('#carregando')).toBeHidden();
  await expect(page.locator('#voltar')).toBeVisible();
  await expect(mapaLivre(page)).toHaveCount(1);
  await expect(page.locator('.maplibregl-ctrl-zoom-in')).toBeVisible();
  await expect(page.locator('.dia')).toHaveCount(10);
  await expect(page.locator('.dia').first()).toContainText('hoje');
  await expect(page.locator('.dia').first()).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#avisos li')).toHaveCount(0);
  await expect(page.locator('h1')).toBeFocused();

  // o pior dia fica a um toque, e a tabela soma o que é do município
  await page.locator('#frase button').click();
  await expect(page.locator('#frase')).toHaveText('Este é o dia com mais área em risco.');
  const vermelho = page.locator('#faixas tr').first();
  await expect(vermelho).toContainText('Alagamento previsto');
  const n = parseFloat((await vermelho.locator('td').first().textContent()).replace(',', '.'));
  expect(n).toBeGreaterThan(10);
  expect(n).toBeLessThan(107); // o município inventado tem uns 107 km²

  await page.locator('#voltar').click();
  await noNivel(page, 'estado');
  await expect(mapaLivre(page)).toHaveCount(0);
  await expect(page.locator('#resultado')).toBeHidden();
  expect(erros).toEqual([]);
});

test('cidade grande, pelas listas: os pedaços viram um mapa só', async ({ page }) => {
  const erros = await abre(page);
  await page.locator('#sel-estado').selectOption('RS');
  await expect(page.locator('#sel-cidade optgroup')).toHaveCount(2);
  await expect(page.locator(`#sel-cidade option[value="${CANOAS}"]`)).toBeDisabled();
  await page.locator('#sel-cidade').selectOption(POA);
  await noNivel(page, 'resultado'); // sem escolher nenhum pedaço
  await expect(page).toHaveURL(new RegExp(`#/RS/${POA}$`));
  await expect(page.locator('h1')).toHaveText('Porto Alegre');

  // os km² são os da cidade inteira, iguais aos do Python, e a parte fora da bacia aparece na legenda sem entrar na conta
  const t = doPython(PARTE), d = piorDia(t), total = t[d].reduce((a, b) => a + b);
  if (await page.locator('#frase button').count()) await page.locator('#frase button').click();
  await expect(page.locator('.dia').nth(d)).toHaveAttribute('aria-pressed', 'true');
  await expect(page.locator('#faixas tr td')).toHaveText([3, 2, 1].flatMap((f) => [km2(t[d][f]), pct(t[d][f], total)]));
  await expect(page.locator('#sem-previsao')).toHaveText('Sem previsão: 53% do município fica fora da bacia do Guaíba');
  await expect(page.locator('#contexto')).toContainText('da parte de Porto Alegre que tem previsão');
  const ficha = page.locator('.ficha .maplibregl-popup-content'), caixa = [-51.25, -29.72, -51.02, -29.5];
  await tocaNoMapa(page, caixa, 24, [-51.21, -29.6]);
  await expect(ficha).toContainText('fora da bacia do Guaíba');
  await tocaNoMapa(page, caixa, 24, [-51.14, -29.69]); // o segundo toque troca a ficha
  await expect(ficha).toContainText('Fora de Porto Alegre');

  await page.locator('#voltar').click(); // do resultado direto para as cidades
  await noNivel(page, 'estado');
  await page.goBack();
  await noNivel(page, 'resultado');
  await page.goBack();
  await noNivel(page, 'estado');
  await page.goto(`./#/RS/${POA}/b2/previsao`); // link antigo, com bloco
  await page.reload();
  await noNivel(page, 'resultado');
  await expect(page.locator('h1')).toHaveText('Porto Alegre');
  await expect(page).toHaveURL(new RegExp(`#/RS/${POA}$`)); // quem copiar o endereço leva o de hoje
  expect(erros).toEqual([]);
});

// Os três níveis: [endereço, data-nivel, título].
const BR = ['#/', 'brasil', 'Onde você quer ver?'], RS = ['#/RS', 'estado', 'Rio Grande do Sul'], RES = [`#/RS/${CB}`, 'resultado', 'Campo Bom'];
async function confere(page, [h, n, titulo]) {
  await noNivel(page, n);
  await expect(page).toHaveURL(new RegExp(`/${h}$`));
  await expect(page.locator('h1')).toHaveText(titulo);
  await expect(page.locator('#voltar')).toBeVisible({ visible: n !== 'brasil' });
  await expect(page.locator('#acao')).toBeHidden();
  await expect(page.locator('#resultado')).toBeVisible({ visible: n === 'resultado' });
  await expect(mapaLivre(page)).toHaveCount(n === 'resultado' ? 1 : 0); // só o resultado solta o mapa
}

test('link direto e F5 abrem cada nível', async ({ page }) => {
  const erros = await abre(page);
  for (const onde of [BR, RS, RES]) {
    await page.goto(`./${onde[0]}`); await confere(page, onde);
    await page.reload(); await confere(page, onde);
  }
  expect(erros).toEqual([]);
});

test('Voltar, trilha e o voltar do navegador, para quem chegou por link', async ({ page }) => {
  const erros = await abre(page, RES[0]), em = (onde) => confere(page, onde);
  await em(RES);
  await page.locator('#voltar').click(); await em(RS); // sobe um nível: a cidade já foi vista
  await page.locator('#voltar').click(); await em(BR);
  await page.goBack(); await em(RS);
  await page.goBack(); await em(RES);
  const passo = (nome) => page.locator('#trilha button', { hasText: nome }), largo = page.viewportSize().width > 760;
  await expect(page.locator('#trilha button')).toHaveText(['Brasil', 'Rio Grande do Sul']);
  await expect(page.locator('#trilha')).toBeVisible({ visible: largo }); // no celular, o resultado só tem o Voltar: o mapa precisa do espaço
  await (largo ? passo('Rio Grande do Sul') : page.locator('#voltar')).click(); await em(RS);
  await passo('Brasil').click(); await em(BR);
  await page.goto('./#/ZZ/123/previsao'); await noNivel(page, 'brasil'); // endereço que não existe
  await page.goto(`./#/RS/${CANOAS}/previsao`); await noNivel(page, 'estado'); // cidade ainda sem previsão
  await expect(page.locator('#passo')).toHaveText('Canoas ainda não tem previsão. Em breve.');
  expect(erros).toEqual([]);
});

test('o endereço antigo, prever.html, abre no mesmo lugar', async ({ page }) => {
  const erros = await abre(page, 'prever.html');
  await noNivel(page, 'brasil');
  await page.goto(`./prever.html#/RS/${CB}/previsao`);
  await noNivel(page, 'resultado');
  await expect(page).toHaveURL(new RegExp(`4173/#/RS/${CB}$`));
  await page.goBack(); // o endereço antigo não fica no histórico: o voltar não prende a pessoa
  await noNivel(page, 'brasil');
  expect(erros).toEqual([]);
});

test('o mapa pinta cada faixa no lugar e troca com o dia', async ({ page }) => {
  const erros = await abre(page, `#/RS/${CB}`);
  await noNivel(page, 'resultado');
  const caixa = [-51.1, -29.72, -51, -29.62], [r1, r2, c1, c2] = pixels(caixa), b = await page.locator('#mapa').boundingBox();
  for (const d of [0, 5]) {
    await page.locator('.dia').nth(d).click();
    await mapaPronto(page);
    const pontos = []; // [faixa, x, y] cercado pela mesma faixa, longe dos contornos e dos botões
    for (let r = r1 + 4; r < r2 - 4; r++) for (let c = c1 + 4; c < c2 - 4; c++) {
      const f = certo[(d * AREA + r) * AREA + c], raio = f === 2 ? 2 : 3; // o laranja é estreito
      if (f !== 2 && (r + c) % 7) continue;
      let igual = f !== 1; // o amarelo é riscado: tem mais de uma cor
      for (let i = -raio; i <= raio && igual; i++) for (let j = -raio; j <= raio && igual; j++) igual = certo[(d * AREA + r + i) * AREA + c + j] === f;
      const [x, y] = naTela({ ...b, x: 0, y: 0 }, caixa, 24, [grade.oeste + (QUADRO[1] + c + 0.5) * grade.res, grade.norte - (QUADRO[0] + r + 0.5) * grade.res]);
      if (igual && y < b.height - 50 && !(x > b.width - 60 && y < 120)) pontos.push([f, x / b.width, y / b.height]);
    }
    const foto = (await page.locator('#mapa').screenshot()).toString('base64');
    const cores = await page.evaluate(async ([png, ps]) => {
      const img = new Image(); img.src = `data:image/png;base64,${png}`; await img.decode();
      const t = Object.assign(document.createElement('canvas'), { width: img.width, height: img.height }), ctx = t.getContext('2d', { willReadFrequently: true });
      ctx.drawImage(img, 0, 0);
      const px = ctx.getImageData(0, 0, t.width, t.height).data;
      return ps.map(([, x, y]) => { const i = 4 * (Math.floor(y * t.height) * t.width + Math.floor(x * t.width)); return [px[i], px[i + 1], px[i + 2]]; });
    }, [foto, pontos]);
    const faixa = ([r, g, a]) => (r - g > 90 && Math.abs(g - a) < 30 ? 3 : r - g > 45 && g - a > 35 ? 2 : r - g < 30 ? 0 : -1);
    for (const f of d ? [0, 2, 3] : [0, 3]) {
      const vistos = cores.filter((_, i) => pontos[i][0] === f), certos = vistos.filter((x) => faixa(x) === f).length;
      expect(vistos.length, `faixa ${f}, dia ${d}`).toBeGreaterThan(5);
      expect(certos / vistos.length, `faixa ${f}, dia ${d}`).toBeGreaterThan(0.98);
    }
  }
  await expect(page.locator('.maplibregl-ctrl-attrib')).not.toHaveClass(/compact-show/, { timeout: 8_000 }); // os créditos saem de cima da cidade
  await page.locator('.maplibregl-ctrl-attrib-button').click();
  await expect(page.locator('.maplibregl-ctrl-attrib')).toContainText('OpenStreetMap');
  expect(erros).toEqual([]);
});

test('sair no meio do cálculo não mostra erro nem resultado', async ({ page }) => {
  const erros = await abre(page, `#/RS/${CB}`, { espera: 1200 });
  await noNivel(page, 'prevendo');
  await page.locator('#voltar').click();
  await noNivel(page, 'estado');
  await page.waitForTimeout(1500);
  await noNivel(page, 'estado');
  await expect(page.locator('#erro')).toBeHidden();
  expect(erros).toEqual([]);
});

test('as cores dizem onde há alagamento previsto antes de abrir a cidade', async ({ page }) => {
  const erros = await abre(page, '', { cidades30: resumo(), espera: 1500 });
  await expect(page.locator('#situacao')).toHaveText('Há alagamento previsto em 2 das 248 cidades com previsão, nos próximos 10 dias.');
  await expect(page.locator('#legenda-titulo')).toContainText('cidade mais atingida');
  await page.locator('#sel-estado').selectOption('RS');
  await noNivel(page, 'estado');
  await expect(page.locator('#legenda li')).toHaveText(['até 1 km²', 'de 1 a 10 km²', 'mais de 10 km²', 'nada previsto']);
  await expect(page.locator('#sel-cidade optgroup').first()).toHaveAttribute('label', 'Com alagamento previsto'); // a lista diz o mesmo que a cor
  await expect(page.locator('#sel-cidade optgroup').first().locator('option')).toHaveText(['Campo Bom · 14,6 km²', 'Porto Alegre · 0,4 km²']);
  await tocaNoMapa(page, [-51.2603, -29.7367, -50.9758, -29.4522], 16, [-51.05, -29.67], 'move');
  await expect(page.locator('.dica')).toHaveText(`Campo Bom · 14,6 km² de alagamento previsto em ${soma(hoje(), 5).slice(5).split('-').reverse().join('/')}`);
  await page.locator('#sel-cidade').selectOption(POA);
  await expect(page.locator('#situacao')).toContainText('Na cidade toda, 0,4 km² de alagamento previsto em '); // enquanto o mapa não vem
  await expect(page.locator('#legenda')).toBeHidden();
  await noNivel(page, 'resultado');
  await expect(page.locator('#cores')).toBeHidden();
  expect(erros).toEqual([]);
});

test('sem alagamento, com previsão velha ou de outra versão, o mapa não assusta nem engana', async ({ page }) => {
  await abre(page, '#/RS', { cidades30: resumo({ cidades: {} }) });
  await expect(page.locator('#situacao')).toContainText('Nenhum alagamento previsto');
  await expect(page.locator('#legenda')).toBeHidden();
  await expect(page.locator('#sel-cidade optgroup').first()).toHaveAttribute('label', 'Com previsão');
  for (const [extra, texto] of [[{ gerado_em: `${soma(hoje(), -3)}T12:00:00Z` }, 'há 3 dias'], [{ versao: 'outra' }, '']]) {
    await page.route('**/cidades30.json', (r) => r.fulfill({ json: resumo(extra) }));
    await page.reload();
    await mapaPronto(page);
    if (texto) await expect(page.locator('#situacao')).toContainText(texto); else await expect(page.locator('#cores')).toBeHidden();
    await expect(page.locator('#sel-cidade optgroup').first()).toHaveAttribute('label', 'Com previsão');
  }
});

test('cidade sem nada previsto abre sem baixar o relevo', async ({ page }) => {
  const feita = new Date().toISOString(), limpa = resumo({ cidades: {}, limpas: [CB], gerado_em: feita }), relevo = [];
  page.on('request', (r) => { if (/\/l\/|niveis30\.bin/.test(r.url())) relevo.push(r.url()); });
  const erros = await abre(page, `#/RS/${CB}`, { cidades30: limpa, feita }), ficha = page.locator('.ficha .maplibregl-popup-content');
  await noNivel(page, 'resultado');
  await expect(page.locator('#frase')).toHaveText('Nenhum alagamento previsto na cidade nos próximos 10 dias.');
  await expect(page.locator('.dia')).toHaveCount(10);
  await expect(page.locator('#faixas td')).toHaveText(['0 km²', '0%', '0 km²', '0%', '0 km²', '0%']);
  await expect(page.locator('#contexto')).toContainText('da área de Campo Bom. Previsão feita em');
  await expect(page.locator('#sem-previsao')).toBeHidden();
  await tocaNoMapa(page, [-51.1, -29.72, -51, -29.62], 24, [-51.05, -29.67]);
  await expect(ficha).toContainText('Nada previsto neste ponto, neste dia.');
  await tocaNoMapa(page, [-51.1, -29.72, -51, -29.62], 24, [-51.102, -29.67]);
  await expect(ficha).toContainText('Fora de Campo Bom');
  expect(relevo).toEqual([]);

  // resumo de outra previsão ou de outra versão dos pacotes não vale: calcula
  for (const outro of [{ gerado_em: new Date(Date.parse(feita) - 108e5).toISOString() }, { versao: 'outra' }]) {
    relevo.length = 0;
    await page.route('**/cidades30.json', (r) => r.fulfill({ json: { ...limpa, ...outro } }));
    await page.reload();
    await noNivel(page, 'resultado');
    await expect(page.locator('#frase button')).toBeVisible(); // a cheia de 2024, que o resumo não viu
    expect(relevo.length).toBeGreaterThan(1);
  }
  expect(erros).toEqual([]);
});

test('pelo teclado, passar pelas cidades não abre nenhuma até confirmar', async ({ page }) => {
  await abre(page, '#/RS');
  const lista = page.locator('#sel-cidade'), ver = page.locator('#acao');
  await expect(lista.locator('optgroup')).toHaveCount(2);
  await lista.focus();
  await lista.press('ArrowDown');
  await expect(ver).toHaveText('Ver o mapa de Campo Bom');
  await lista.press('ArrowDown');
  await expect(ver).toHaveText('Ver o mapa de Porto Alegre');
  await noNivel(page, 'estado');
  await ver.click();
  await noNivel(page, 'resultado');
  await expect(page.locator('h1')).toHaveText('Porto Alegre');
  await page.locator('#voltar').click();
  await noNivel(page, 'estado');
  await expect(ver).toBeHidden();
  await expect(lista.locator('optgroup')).toHaveCount(2);
  await lista.focus();
  await lista.press('ArrowDown');
  await lista.press('Enter');
  await noNivel(page, 'resultado');
  await expect(page.locator('h1')).toHaveText('Campo Bom');
  await expect(page.locator('h1')).toBeFocused(); // a lista sumiu: o foco não pode se perder
});

test('linha do tempo: tocar, pausar e setas do teclado', async ({ page }) => {
  await abre(page, `#/RS/${CB}`, { dias: '2024' });
  await noNivel(page, 'resultado');
  const marcado = page.locator('.dia[aria-pressed=true]');
  await expect(marcado).toContainText('30/04');
  await expect(page.locator('#avisos li').first()).toContainText('Previsão desatualizada');
  await marcado.press('ArrowRight');
  await expect(marcado).toContainText('01/05');
  await expect(marcado).toBeFocused();
  await expect(page.locator('#dia-titulo')).toHaveText('quarta-feira, 1 de maio');
  await page.locator('#tocar').click();
  await expect(page.locator('#tocar')).toHaveText('Pausar');
  await expect(marcado).toContainText('03/05');
  await page.locator('#tocar').click();
  await expect(page.locator('#tocar')).toHaveText('Reproduzir');
  const parou = await marcado.textContent();
  await page.waitForTimeout(1600);
  expect(await marcado.textContent()).toBe(parou);
  await page.locator('.dia').nth(8).click();
  await page.locator('#tocar').click(); // chega ao último dia e para sozinho
  await expect(marcado).toContainText('09/05');
  await expect(page.locator('#tocar')).toHaveText('Reproduzir');
});

test('mostra o texto da faixa no ponto tocado', async ({ page }) => {
  await abre(page, `#/RS/${CB}`);
  await noNivel(page, 'resultado');
  await page.locator('#frase button').click();
  const b = await page.locator('#mapa').boundingBox(), ficha = page.locator('.ficha .maplibregl-popup-content');
  await mapaPronto(page);
  await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
  await expect(ficha).toContainText(/Nada previsto neste ponto|alagar|Alagamento previsto/);
});

test('sem o IBGE, as listas e a previsão continuam', async ({ page }) => {
  await abre(page, '#/RS', { ibge: false });
  await expect(page.locator('#erro')).toContainText('IBGE não respondeu');
  await page.locator('#sel-cidade').selectOption(CB);
  await noNivel(page, 'resultado');
  await expect(page.locator('#contexto')).toContainText('da área mostrada no mapa');
});

test('quando um arquivo não chega, avisa e deixa tentar de novo', async ({ page }) => {
  let fora = true;
  await abre(page, `#/RS/${CB}`, { falha: (p) => fora && p.endsWith('niveis30.json') });
  await expect(page.locator('#erro')).toContainText('niveis30.json');
  await expect(page).toHaveURL(new RegExp(`#/RS/${CB}$`));
  await expect(page.locator('#carregando')).toBeHidden();
  await expect(page.locator('#voltar')).toBeVisible();
  const tentar = page.locator('#acao');
  await expect(tentar).toHaveText('Tentar de novo');
  expect((await tentar.boundingBox()).height).toBeGreaterThanOrEqual(44);
  fora = false;
  await tentar.click();
  await noNivel(page, 'resultado');
  await expect(page.locator('#erro')).toBeHidden();
  await expect(tentar).toBeHidden();
});

test('sem os pacotes de área, tudo fica em breve, sem quebrar', async ({ page }) => {
  const erros = await abre(page, `#/RS/${CB}/previsao`, { falha: (p) => p.endsWith('areas.json') });
  await noNivel(page, 'estado');
  await expect(page.locator('#erro')).toContainText('não carregou');
  expect(erros).toEqual([]);
});

test('estado sem previsão mostra em breve e o mapa nacional', async ({ page }) => {
  await abre(page, '#/SP');
  await expect(page.locator('#passo')).toContainText('São Paulo ainda não tem previsão detalhada');
  const nacional = page.locator('#mapa-nacional a');
  await expect(nacional).toHaveAttribute('href', './nacional.html');
  await expect(nacional).toBeVisible();
  await page.goto('./#/RS');
  await noNivel(page, 'estado');
  await expect(nacional).toBeHidden(); // onde há previsão de 30 m, a nacional só confundiria
  await page.goto('./#/');
  await expect(nacional).toBeVisible();
  await page.locator('#abrir-sobre').click();
  await expect(page.locator('#sobre')).toContainText('ninguém pode cobrar por ele');
});

test('alvos de toque grandes e nada saindo da tela', async ({ page }) => {
  const medir = async (sel, alto = 44) => { for (const x of await page.locator(sel).all()) { if (!(await x.isVisible())) continue; const b = await x.boundingBox(); expect(b.height, sel).toBeGreaterThanOrEqual(alto); expect(b.width, sel).toBeGreaterThanOrEqual(alto); } };
  await abre(page, '#/RS');
  await noNivel(page, 'estado');
  await medir('#voltar, .escolhas select');
  await page.locator('#sel-cidade').selectOption(POA);
  await noNivel(page, 'resultado');
  await medir('#voltar, #tocar, .dia');
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  const m = await page.locator('#mapa').boundingBox();
  expect(m.height).toBeGreaterThan(250);
});
