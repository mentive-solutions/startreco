import { test, expect } from '@playwright/test';
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { emVolta, recorta } from '../src/prever/areas.js';
import { acima, arruma, escreveRota, leRota, nivel } from '../src/prever/estado.js';
import { avisos, grau, km2, pct, piorDaCidade, piorDia, situacao } from '../src/prever/resumo.js';

// prever.html: o fluxo inteiro, do Brasil ao resultado, com os pacotes de verdade de Campo Bom (fixtures/motor) e o IBGE simulado.
// "Porto Alegre" aqui é um município inventado ao lado, com dois blocos, para testar a cidade grande sem mais arquivos.
const raiz = fileURLToPath(new URL('./fixtures/motor/', import.meta.url)), PNG = readFileSync(fileURLToPath(new URL('./fixtures/dia.png', import.meta.url)));
const areas = JSON.parse(readFileSync(`${raiz}areas30/areas.json`, 'utf8')), niveis = JSON.parse(readFileSync(`${raiz}previsao30/niveis30.json`, 'utf8'));
areas.municipios['4314902'] = { nome: 'Porto Alegre', bacia: 0.47, quadros: [[5588, 13463], [6100, 13463]] };
const CB = '4303905', POA = '4314902', CANOAS = '4304606';
const ret = (cod, w, s, e, n) => ({ type: 'Feature', properties: { codarea: cod }, geometry: { type: 'Polygon', coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] } });
const cidades = { [CB]: ret(CB, -51.1, -29.72, -51, -29.62), [POA]: ret(POA, -51.25, -29.72, -51.12, -29.5), [CANOAS]: ret(CANOAS, -51.1, -29.6, -51, -29.5) };
const fc = (...f) => ({ type: 'FeatureCollection', features: f });
const soma = (iso, d) => new Date(Date.parse(`${iso}T12:00:00Z`) + d * 864e5).toISOString().slice(0, 10);
const hoje = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Sao_Paulo' });

/** O cidades30.json: Campo Bom com 14,6 km² no 6º dia e só o bloco 2 de Porto Alegre com água. */
const resumo = (extra) => ({ gerado_em: new Date().toISOString(), versao: niveis.versao, dias: niveis.dias.map((_, d) => soma(hoje(), d)), calculados: 248, cidades: { [CB]: { dia: 5, km2: [14.605, 1.7, 1.9] }, [POA]: { dia: 6, km2: [0.42, 0.1, 0.2], blocos: [0, 0.42] } }, ...extra });

/** dias: 'hoje' troca as datas da cheia de 2024 pelas dos próximos 10 dias. ibge: false = fora do ar. falha(p): true = o arquivo dá erro. cidades30: o resumo por cidade; sem ele, 404. */
async function abre(page, hash = '', { dias = 'hoje', ibge = true, falha = () => false, espera = 0, cidades30 = null } = {}) {
  const erros = [];
  page.on('pageerror', (e) => erros.push(String(e)));
  await page.route('https://tile.openstreetmap.org/**', (r) => r.fulfill({ body: PNG, contentType: 'image/png' }));
  await page.route('https://servicodados.ibge.gov.br/api/**', (r) => {
    if (!ibge) return r.fulfill({ status: 503, body: '' });
    const p = new URL(r.request().url()).pathname, cod = p.split('/').pop();
    if (p.includes('/paises/')) return r.fulfill({ json: fc(ret('43', -55, -32, -51, -28), ret('35', -50, -24, -47, -21)) });
    if (p.includes('/malhas/estados/43')) return r.fulfill({ json: fc(...Object.values(cidades)) });
    if (p.includes('/malhas/estados/')) return r.fulfill({ json: fc(ret('3550308', -47, -24, -46, -23)) });
    if (p.includes('/malhas/municipios/')) return r.fulfill({ json: fc(cidades[cod]) });
    return r.fulfill({ json: p.includes('/estados/43/') ? [{ id: 4303905, nome: 'Campo Bom' }, { id: 4314902, nome: 'Porto Alegre' }, { id: 4304606, nome: 'Canoas' }] : [{ id: 3550308, nome: 'São Paulo' }] });
  });
  await page.route(/\/(areas30|previsao30)\//, async (r) => {
    const p = new URL(r.request().url()).pathname.replace(/^\//, '');
    if (falha(p)) return r.fulfill({ status: 404, body: '' });
    if (p.endsWith('areas.json')) return r.fulfill({ json: areas });
    if (p.endsWith('niveis30.json')) return r.fulfill({ json: dias === 'hoje' ? { ...niveis, gerado_em: new Date().toISOString(), dias: niveis.dias.map((_, d) => soma(hoje(), d)), reguas: [{ codigo: '1' }] } : niveis });
    if (cidades30 && p.endsWith('cidades30.json')) return r.fulfill({ json: cidades30 });
    if (espera && p.endsWith('niveis30.bin')) await new Promise((ok) => { setTimeout(ok, espera); });
    return existsSync(raiz + p) ? r.fulfill({ body: readFileSync(raiz + p), contentType: 'application/octet-stream' }) : r.fulfill({ status: 404, body: '' });
  });
  await page.goto(`./prever.html${hash}`);
  return erros;
}

// O tempo do cálculo é cobrado no motor.spec, que roda sozinho. Aqui os mapas desenhados por software dividem o processador: o resultado pode demorar.
const noNivel = (page, n) => expect(page.locator('body')).toHaveAttribute('data-nivel', n, { timeout: n === 'resultado' ? 20_000 : 5_000 });
const mapaPronto = async (page) => { await expect(page.locator('#carregando')).toBeHidden(); await expect(page.locator('#mapa')).toHaveAttribute('data-desenho', 'pronto', { timeout: 20_000 }); };
const mapaLivre = (page) => page.locator('.maplibregl-canvas-container.maplibregl-touch-drag-pan');
/** Toca (ou, com 'move', passa o ponteiro) no mapa num ponto (graus), com o mapa enquadrado em caixa [oeste, sul, leste, norte], como faz o mapa.js. */
async function tocaNoMapa(page, caixa, folga, [lon, lat], gesto = 'click') {
  await mapaPronto(page);
  const b = await page.locator('#mapa').boundingBox(), y = (g) => (Math.log(Math.tan(Math.PI / 4 + (g * Math.PI) / 360)) * 180) / Math.PI;
  const [w, s, e, n] = [caixa[0], y(caixa[1]), caixa[2], y(caixa[3])], f = Math.min(folga, b.height / 24), k = Math.min((b.width - 2 * f) / (e - w), (b.height - 2 * f) / (n - s));
  await page.mouse[gesto](b.x + b.width / 2 + (lon - (w + e) / 2) * k, b.y + b.height / 2 - (y(lat) - (s + n) / 2) * k);
}

test('contas do caminho, da geometria e dos textos', () => {
  const c = areas.municipios, r = (h) => arruma(leRota(h), c);
  for (const [h, n] of [['', 'brasil'], ['#/RS', 'estado'], [`#/RS/${POA}`, 'cidade'], [`#/RS/${POA}/b2`, 'area'], [`#/RS/${POA}/b2/previsao`, 'previsao'], [`#/RS/${CB}`, 'area'], [`#/RS/${CB}/previsao`, 'previsao']]) {
    expect(nivel(r(h), c)).toBe(n);
    expect(escreveRota(r(h))).toBe(h || '#/');
  }
  expect(r(`#/RS/${POA}/b9/previsao`)).toEqual({ uf: 'RS', cidade: POA, bloco: null, previsao: false }); // bloco que não existe: escolher outro
  expect(r(`#/SP/${POA}`)).toMatchObject({ uf: 'SP', cidade: null }); // cidade de outro estado
  expect(r(`#/RS/${CANOAS}`)).toMatchObject({ uf: 'RS', cidade: null, emBreve: CANOAS });
  expect(nivel(r('#/XX/<b>'), c)).toBe('brasil');
  expect([`#/RS/${POA}/b2/previsao`, `#/RS/${POA}`, `#/RS/${CB}/previsao`, '#/RS'].map((h) => escreveRota(acima(r(h))))).toEqual([`#/RS/${POA}`, '#/RS', '#/RS', '#/']);

  const u = { type: 'Polygon', coordinates: [[[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]], [[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]] }; // quadrado com um furo
  const area = (g) => g.coordinates.reduce((s, p) => s + p.reduce((x, a, i) => x + (i ? -1 : 1) * Math.abs(a.slice(1).reduce((z, q, k) => z + a[k][0] * q[1] - q[0] * a[k][1], 0)) / 2, 0), 0);
  expect(area(recorta(u, [0, 0, 4, 4]))).toBeCloseTo(15);
  expect(area(recorta(u, [1.5, -1, 9, 9]))).toBeCloseTo(9.5);
  expect(recorta(u, [5, 5, 6, 6]).coordinates).toEqual([]);
  expect(emVolta(u).coordinates).toHaveLength(2);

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
  const erros = await abre(page, '', { espera: 600 });
  await noNivel(page, 'brasil');
  await expect(page.locator('#voltar')).toBeHidden();
  await tocaNoMapa(page, [-74, -34, -34, 5.5], 12, [-53, -30]);
  await noNivel(page, 'estado');
  await expect(page).toHaveURL(/#\/RS$/);
  await tocaNoMapa(page, [-51.2603, -29.7367, -50.9758, -29.4522], 16, [-51.05, -29.55]); // Canoas, ainda sem previsão
  await expect(page.locator('#passo')).toHaveText('Canoas ainda não tem previsão. Em breve.');
  await tocaNoMapa(page, [-51.2603, -29.7367, -50.9758, -29.4522], 16, [-51.05, -29.67]);
  await noNivel(page, 'area');
  await expect(page).toHaveURL(new RegExp(`#/RS/${CB}$`));
  await expect(page.locator('h1')).toHaveText('Campo Bom');
  await expect(mapaLivre(page)).toHaveCount(0);
  await expect(page.locator('.maplibregl-ctrl-zoom-in')).toHaveCount(0);

  await page.locator('#prever').click();
  await expect(page.locator('#prever')).toBeDisabled();
  await expect(page.locator('#prever')).toContainText('Calculando');
  await noNivel(page, 'resultado');
  await expect(page.locator('#prever')).toBeHidden();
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

test('cidade grande, pelas listas: blocos, Voltar e o voltar do navegador', async ({ page }) => {
  await abre(page);
  await page.locator('#sel-estado').selectOption('RS');
  await expect(page.locator('#sel-cidade optgroup')).toHaveCount(2);
  await expect(page.locator(`#sel-cidade option[value="${CANOAS}"]`)).toBeDisabled();
  await page.locator('#sel-cidade').selectOption(POA);
  await noNivel(page, 'cidade');
  await expect(page.locator('#passo')).toContainText('um dos 2 blocos');
  await expect(page.locator('#passo')).toContainText('Só 47% do município');
  await expect(page.locator('#prever')).toBeHidden();
  await expect(page.locator('.marca-bloco')).toHaveText(['1', '2']);
  await page.getByRole('button', { name: 'Bloco 2' }).press('Enter'); // o número no mapa funciona pelo teclado
  await noNivel(page, 'area');
  await expect(page).toHaveURL(new RegExp(`#/RS/${POA}/b2$`));
  await expect(page.locator('h1')).toHaveText('Porto Alegre, bloco 2');
  await page.locator('#prever').click();
  await noNivel(page, 'resultado');
  await expect(page).toHaveURL(new RegExp(`#/RS/${POA}/b2/previsao$`));
  await page.locator('#voltar').click(); // do resultado direto para os blocos
  await noNivel(page, 'cidade');
  await page.locator('#voltar').click();
  await noNivel(page, 'estado');
  await page.goBack();
  await noNivel(page, 'cidade');
  await page.goBack();
  await noNivel(page, 'resultado');
  await page.reload();
  await noNivel(page, 'resultado');
  await expect(page.locator('h1')).toHaveText('Porto Alegre, bloco 2');
});

test('as cores dizem onde há alagamento previsto antes do Prever', async ({ page }) => {
  const erros = await abre(page, '', { cidades30: resumo() });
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
  await noNivel(page, 'cidade');
  await expect(page.locator('#situacao')).toContainText('Na cidade toda, 0,4 km² de alagamento previsto');
  await expect(page.locator('.marca-bloco.g0')).toHaveText('1');
  await expect(page.locator('.marca-bloco.g1')).toHaveAccessibleName('Bloco 2 · 0,4 km²');
  await expect(page.locator('#sel-bloco option')).toHaveText(['Escolha o bloco', 'Bloco 1', 'Bloco 2 · 0,4 km²']);
  await page.locator('.marca-bloco.g1').click();
  await noNivel(page, 'area');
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

test('linha do tempo: tocar, pausar e setas do teclado', async ({ page }) => {
  await abre(page, `#/RS/${CB}/previsao`, { dias: '2024' });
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
  await abre(page, `#/RS/${CB}/previsao`);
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
  await noNivel(page, 'area');
  await page.locator('#prever').click();
  await noNivel(page, 'resultado');
  await expect(page.locator('#contexto')).toContainText('do quadro azul inteiro');
});

test('quando um arquivo não chega, avisa e deixa tentar de novo', async ({ page }) => {
  let fora = true;
  await abre(page, `#/RS/${CB}`, { falha: (p) => fora && p.endsWith('niveis30.json') });
  await page.locator('#prever').click();
  await expect(page.locator('#erro')).toContainText('niveis30.json');
  await expect(page).toHaveURL(new RegExp(`#/RS/${CB}$`));
  fora = false;
  await page.locator('#prever').click();
  await noNivel(page, 'resultado');
  await expect(page.locator('#erro')).toBeHidden();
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
  await expect(page.locator('#mapa-nacional a')).toBeVisible();
  await page.locator('#abrir-sobre').click();
  await expect(page.locator('#sobre')).toContainText('ninguém pode cobrar por ele');
});

test('alvos de toque grandes e nada saindo da tela', async ({ page }) => {
  const medir = async (sel, alto = 44) => { for (const x of await page.locator(sel).all()) { if (!(await x.isVisible())) continue; const b = await x.boundingBox(); expect(b.height, sel).toBeGreaterThanOrEqual(alto); expect(b.width, sel).toBeGreaterThanOrEqual(alto); } };
  await abre(page, `#/RS/${POA}`);
  await noNivel(page, 'cidade');
  await expect(page.locator('.marca-bloco')).toHaveCount(2);
  await medir('#voltar, .escolhas select');
  await medir('.marca-bloco', 40);
  await page.goto(`./prever.html#/RS/${POA}/b1`);
  await noNivel(page, 'area');
  await medir('#prever');
  await page.locator('#prever').click();
  await noNivel(page, 'resultado');
  await medir('#voltar, #tocar, .dia');
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  const m = await page.locator('#mapa').boundingBox();
  expect(m.height).toBeGreaterThan(250);
});
