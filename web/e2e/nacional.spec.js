import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const fx = (n) => readFileSync(fileURLToPath(new URL(`./fixtures/${n}`, import.meta.url)));
const PNG = fx('dia.png');

// nacional.html: a previsão nacional a 0,9 km, com a linha do tempo de 16 dias.
// Datas como o site calcula (fuso de Brasília), a partir de hoje.
const isoDia = (i) => { const d = new Date(); d.setDate(d.getDate() + i); return d.toLocaleDateString('sv-SE', { timeZone: 'America/Sao_Paulo' }); };
const DIAS = Array.from({ length: 16 }, (_, i) => isoDia(i));

function manifest() {
  const parts = (d) => [
    { image: `${d}_00.png`, bounds: [-74, -14.25, -54, 5.5] }, { image: `${d}_01.png`, bounds: [-54, -14.25, -34, 5.5] },
    { image: `${d}_10.png`, bounds: [-74, -34, -54, -14.25] }, { image: `${d}_11.png`, bounds: [-54, -34, -34, -14.25] },
  ];
  return {
    generated_at: new Date().toISOString(), model_version: 'unet-v2', provisional: true,
    provisional_reason: 'mancha observada pequena (47 km², mínimo 200)', bounds: [-74, -34, -34, 5.5],
    model: { version: 'unet-v2', release: 'model-v2', threshold: 0.65 },
    days: DIAS.map((d) => ({ date: d, image: `${d}.png`, parts: parts(d), summary: `${d}.json` })),
  };
}
const resumo = (i) => ({
  estados: { RS: { area_km2: 100 + i, frac: 0.0004 }, SP: { area_km2: 0, frac: 0 } },
  municipios: { 4314902: { area_km2: 5 + i, frac: 0.01 }, 4304606: { area_km2: 2, frac: 0.015 } },
  brasil: { area_km2: 1000, chuva_max_mm: 80 },
});

async function simular(page, { semPrevisao = false } = {}) {
  const erros = [];
  page.on('console', (m) => { if (m.type() === 'error') erros.push(m.text()); });
  page.on('pageerror', (e) => erros.push(String(e)));
  await page.route('https://tile.openstreetmap.org/**', (r) => r.fulfill({ body: PNG, contentType: 'image/png' }));
  await page.route('https://servicodados.ibge.gov.br/api/v1/localidades/estados', (r) => r.fulfill({ body: fx('estados.json'), contentType: 'application/json' }));
  await page.route('https://servicodados.ibge.gov.br/api/v1/localidades/municipios**', (r) => r.fulfill({ body: fx('municipios.json'), contentType: 'application/json' }));
  await page.route('https://servicodados.ibge.gov.br/api/v3/malhas/**', (r) => r.fulfill({ body: fx('malha.json'), contentType: 'application/json' }));
  await page.route('https://api.open-meteo.com/**', (r) => r.fulfill({
    contentType: 'application/json',
    body: JSON.stringify({ daily: { time: DIAS, precipitation_sum: DIAS.map((_, i) => (i === 2 ? 120 : 5 + i)) } }),
  }));
  await page.route('**/forecast/latest/**', (r) => {
    const nome = new URL(r.request().url()).pathname.split('/').pop();
    if (semPrevisao) return r.fulfill({ status: 404, body: '' });
    if (nome === 'manifest.json') return r.fulfill({ contentType: 'application/json', body: JSON.stringify(manifest()) });
    if (nome.endsWith('.png')) return r.fulfill({ body: PNG, contentType: 'image/png' });
    const i = DIAS.indexOf(nome.replace('.json', ''));
    return r.fulfill({ contentType: 'application/json', body: JSON.stringify(resumo(Math.max(i, 0))) });
  });
  return erros;
}

const semErroReal = (erros) => erros.filter((e) => !/WebGL|GPU|swiftshader|Automatic fallback/i.test(e));

test('carrega o mapa, a camada do dia e o aviso de camada provisória', async ({ page }) => {
  const erros = await simular(page);
  const pecaHoje = page.waitForRequest((r) => r.url().includes(`${DIAS[0]}_00.png`));
  await page.goto('./nacional.html');
  await expect(page.locator('#legenda')).toBeVisible();
  await pecaHoje;
  await expect(page.locator('#camada-info')).toContainText('unet-v2 (model-v2)');
  await expect(page.locator('#provisorio')).toBeVisible();
  await expect(page.locator('#provisorio')).toContainText('mancha observada pequena');
  await expect(page.locator('#lista-regioes option')).toHaveCount(4);
  expect(semErroReal(erros)).toEqual([]);
});

test('busca um município, mostra chuva e área com ameaça e troca o dia', async ({ page }) => {
  const erros = await simular(page);
  await page.goto('./nacional.html');
  await expect(page.locator('#legenda')).toBeVisible();
  await expect(page.locator('#lista-regioes option')).toHaveCount(4);
  await page.locator('#regiao').fill('Porto Alegre - RS');
  await page.locator('#busca button[type=submit]').click();
  await expect(page.locator('#regiao-info')).toContainText('Porto Alegre - RS: 5.0 mm previstos');
  await expect(page.locator('#regiao-resumo')).toContainText('Área com ameaça de inundação');
  await expect(page.locator('#baixar-csv')).toBeVisible();

  const peca = page.waitForRequest((r) => r.url().includes(`${DIAS[2]}_00.png`));
  await page.locator('#dia').fill('2');
  await peca;
  await expect(page.locator('#regiao-info')).toContainText('120.0 mm');
  await expect(page.locator('#regiao-resumo')).toContainText('7 km²');

  // teclado no gráfico
  await page.locator('#grafico').focus();
  await page.keyboard.press('End');
  await expect(page.locator('#dia')).toHaveValue('15');
  expect(semErroReal(erros)).toEqual([]);
});

test('estado mostra os municípios com mais área e baixa o CSV', async ({ page }) => {
  const erros = await simular(page);
  await page.goto('./nacional.html');
  await expect(page.locator('#lista-regioes option')).toHaveCount(4);
  await page.locator('#regiao').fill('Rio Grande do Sul (estado)');
  await page.locator('#busca button[type=submit]').click();
  await expect(page.locator('#top-municipios li')).toHaveCount(2);
  await expect(page.locator('#top-municipios li').first()).toContainText('Porto Alegre - RS');
  const download = page.waitForEvent('download');
  await page.locator('#baixar-csv').click();
  const d = await download;
  expect(d.suggestedFilename()).toMatch(/^startreco_rio-grande-do-sul\.csv$/);
  expect(semErroReal(erros)).toEqual([]);
});

test('região que não existe e município sem ameaça', async ({ page }) => {
  await simular(page);
  await page.goto('./nacional.html');
  await expect(page.locator('#lista-regioes option')).toHaveCount(4);
  await page.locator('#regiao').fill('Atlântida');
  await page.locator('#busca button[type=submit]').click();
  await expect(page.locator('#regiao-info')).toContainText('Região não encontrada');
  await page.locator('#regiao').fill('São Paulo (estado)');
  await page.locator('#busca button[type=submit]').click();
  await expect(page.locator('#regiao-resumo')).toContainText('Nenhuma área com ameaça');
});

test('sem previsão publicada, o site avisa e segue com a chuva', async ({ page }) => {
  const erros = await simular(page, { semPrevisao: true });
  await page.goto('./nacional.html');
  await expect(page.locator('#camada-info')).toContainText('ainda não foi gerada');
  await expect(page.locator('#legenda')).toBeHidden();
  expect(semErroReal(erros).filter((e) => !/404/.test(e))).toEqual([]);
});

test('página Sobre abre e fecha, e a previsão por cidade fica a um toque', async ({ page }) => {
  await simular(page);
  await page.goto('./nacional.html');
  await expect(page.locator('.detalhada a')).toHaveAttribute('href', './');
  await page.locator('#abrir-sobre').click();
  await expect(page.locator('#sobre')).toBeVisible();
  await expect(page.locator('#sobre')).toContainText('Limites conhecidos');
  await page.locator('#sobre .fechar').click();
  await expect(page.locator('#sobre')).toBeHidden();
});
