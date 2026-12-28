import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

// navegar.html: estado → região → cidade, com o resumo de 10 dias da previsão ("period" no manifest).
const fx = (n) => readFileSync(fileURLToPath(new URL(`./fixtures/${n}`, import.meta.url)));
const PNG = fx('dia.png');
const quadrado = (cod, x, y, d = 1) => ({ type: 'Feature', properties: { codarea: String(cod) },
  geometry: { type: 'Polygon', coordinates: [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]] } });
const fc = (...f) => ({ type: 'FeatureCollection', features: f });
const hoje = new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Sao_Paulo' });

function manifest(comPeriodo = true) {
  const m = { generated_at: new Date().toISOString(), model_version: 'unet-v2', provisional: true,
    provisional_reason: 'mancha observada pequena', bounds: [-74, -34, -34, 5.5],
    days: [{ date: hoje, image: `${hoje}.png`, summary: `${hoje}.json` }] };
  if (comPeriodo) m.period = { days: 10, start: hoje, end: hoje, image: '10dias.png', summary: '10dias.json',
    parts: [{ image: '10dias_00.png', bounds: [-74, -14.25, -54, 5.5] }] };
  return m;
}
const resumo10 = { estados: { RS: { area_km2: 300, frac: 0.0011 }, SP: { area_km2: 0, frac: 0 } },
  regioes_intermediarias: { 4301: { area_km2: 40, frac: 0.002 } },
  municipios: { 4314902: { area_km2: 12.5, frac: 0.025 }, 4304606: { area_km2: 3, frac: 0.02 } }, brasil: { area_km2: 5000 } };

async function simular(page, { comPeriodo = true } = {}) {
  const erros = [];
  page.on('pageerror', (e) => erros.push(String(e)));
  await page.route('https://tile.openstreetmap.org/**', (r) => r.fulfill({ body: PNG, contentType: 'image/png' }));
  const json = (r, b) => r.fulfill({ contentType: 'application/json', body: JSON.stringify(b) });
  await page.route('https://servicodados.ibge.gov.br/api/v1/localidades/estados', (r) => r.fulfill({ body: fx('estados.json'), contentType: 'application/json' }));
  await page.route('https://servicodados.ibge.gov.br/api/v1/localidades/estados/43/regioes-intermediarias', (r) => json(r, [{ id: 4301, nome: 'Porto Alegre' }]));
  await page.route('https://servicodados.ibge.gov.br/api/v1/localidades/regioes-intermediarias/4301/municipios', (r) => json(r, [{ id: 4314902, nome: 'Porto Alegre' }, { id: 4304606, nome: 'Canoas' }]));
  await page.route('https://servicodados.ibge.gov.br/api/v3/malhas/**', (r) => {
    const u = new URL(r.request().url());
    if (u.pathname.includes('/paises/')) return json(r, fc(quadrado(43, -55, -32, 4), quadrado(35, -50, -24, 3)));
    if (u.pathname.includes('/estados/')) return json(r, fc(quadrado(4301, -52, -31, 1.5)));
    if (u.pathname.includes('/regioes-intermediarias/')) return json(r, fc(quadrado(4314902, -51.3, -30.2, 0.3), quadrado(4304606, -51.2, -29.95, 0.2)));
    return json(r, fc(quadrado(4314902, -51.3, -30.2, 0.3)));
  });
  await page.route('https://api.open-meteo.com/**', (r) => json(r, { daily: {
    time: Array.from({ length: 10 }, (_, i) => `2027-01-${String(i + 1).padStart(2, '0')}`), precipitation_sum: [5, 5, 120, 5, 5, 5, 5, 5, 5, 5] } }));
  await page.route('**/forecast/latest/**', (r) => {
    const nome = new URL(r.request().url()).pathname.split('/').pop();
    if (nome === 'manifest.json') return json(r, manifest(comPeriodo));
    if (nome.endsWith('.png')) return r.fulfill({ body: PNG, contentType: 'image/png' });
    if (nome === '10dias.json') return json(r, resumo10);
    return json(r, { estados: { RS: { area_km2: 50, frac: 0.0002 } }, municipios: { 4314902: { area_km2: 2, frac: 0.004 } } });
  });
  return erros;
}

test('navega por estado, região e cidade e mostra os 10 dias', async ({ page }) => {
  const erros = await simular(page);
  const mancha = page.waitForRequest((r) => r.url().includes('10dias_00.png'));
  await page.goto('./navegar.html');
  await mancha;
  await expect(page.locator('#legenda')).toBeVisible();
  await expect(page.locator('#camada-info')).toContainText('Próximos 10 dias');
  await page.locator('#sel-estado').selectOption('43');
  await expect(page.locator('#res-area')).toContainText('300 km²');
  await expect(page.locator('#sel-regiao option')).toHaveCount(2);
  await page.locator('#sel-regiao').selectOption('4301');
  await expect(page.locator('#res-titulo')).toContainText('Região de Porto Alegre');
  await expect(page.locator('#res-cidades li')).toHaveCount(2);
  await expect(page.locator('#res-cidades li').first()).toContainText('Porto Alegre');
  await page.locator('#sel-cidade').selectOption('4314902');
  await expect(page.locator('#res-titulo')).toContainText('Porto Alegre - RS');
  await expect(page.locator('#res-area')).toContainText('12,5 km²');
  await expect(page.locator('#res-chuva')).toContainText('165 mm em 10 dias');
  await expect(page.locator('#trilha-cidade')).toHaveText('Porto Alegre');
  await page.locator('#voltar-brasil').click();
  await expect(page.locator('#resultado')).toBeHidden();
  expect(erros).toEqual([]);
});

test('previsão antiga sem o resumo de 10 dias usa o maior valor de cada dia', async ({ page }) => {
  await simular(page, { comPeriodo: false });
  await page.goto('./navegar.html');
  await expect(page.locator('#camada-info')).toContainText('maior valor de cada dia');
  await expect(page.locator('#legenda')).toBeHidden();
  await page.locator('#sel-estado').selectOption('43');
  await expect(page.locator('#res-area')).toContainText('50 km²');
  await expect(page.locator('#res-area')).toContainText('maior valor de um dia');
});
