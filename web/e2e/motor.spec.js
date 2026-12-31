import { test, expect } from '@playwright/test';
import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';

// Motor do Prever (src/motor) num Web Worker de verdade, com um quadro real: Campo Bom, 10 dias de maio de 2024.
// fixtures/motor vem de "python pipeline/export_areas.py exemplo"; esperado.bin é o mapa que o Python faz do mesmo quadro.
const raiz = fileURLToPath(new URL('./fixtures/motor/', import.meta.url)), fonte = fileURLToPath(new URL('../src/motor/', import.meta.url));
const areas = JSON.parse(readFileSync(`${raiz}areas30/areas.json`, 'utf8')), quadro = areas.municipios['4303905'].quadros[0];
const REGIAO = { areas: 'areas30/', previsao: 'previsao30/' };

async function abre(page, { niveis = {} } = {}) {
  const pedidos = [];
  await page.route('**/teste-motor/**', (r) => {
    const p = new URL(r.request().url()).pathname.split('/teste-motor/')[1];
    pedidos.push(p);
    if (p === '') return r.fulfill({ contentType: 'text/html', body: '<!doctype html><title>motor</title>' });
    if (p === 'previsao30/niveis30.json') return r.fulfill({ json: { ...JSON.parse(readFileSync(raiz + p, 'utf8')), ...niveis } });
    const arq = p.startsWith('motor/') ? fonte + p.slice(6) : raiz + p;
    if (!existsSync(arq)) return r.fulfill({ status: 404, body: '' });
    return r.fulfill({ body: readFileSync(arq), contentType: p.endsWith('.js') ? 'text/javascript' : p.endsWith('.json') ? 'application/json' : 'application/octet-stream' });
  });
  await liga(page);
  return pedidos;
}

async function liga(page) {
  await page.goto('teste-motor/');
  await page.evaluate(async () => { window.motor = (await import('/teste-motor/motor/index.js')).criaMotor(); });
}

test('faz os 10 dias em menos de 1 s e dá o mesmo mapa que o Python', async ({ page }) => {
  const pedidos = await abre(page);
  const r = await page.evaluate(async ([reg, q]) => {
    const x = await window.motor.preve(reg, q);
    return { ...x, mapa: Array.from(x.mapa) };
  }, [REGIAO, quadro]);
  const certo = gunzipSync(readFileSync(`${raiz}esperado.bin`)), n = 512 * 512;
  let iguais = 0;
  r.mapa.forEach((v, p) => { for (let d = 0; d < 10; d++) if (((v >>> (2 * d)) & 3) === certo[d * n + p]) iguais++; }); // 2 bits por dia
  expect(r.dias).toHaveLength(10);
  expect(iguais / (10 * n)).toBeGreaterThanOrEqual(0.999);
  expect(r.medidas.calcular_ms).toBeLessThan(1000);
  expect(r.medidas.pacote_kb).toBeLessThan(1500);
  expect(r.km2[5][3]).toBeGreaterThan(20); // no pior dia, mais de 20 km² em vermelho
  const total = r.km2[5].reduce((a, b) => a + b);
  expect(total).toBeGreaterThan(210); // o quadro inteiro: uns 15,8 x 13,7 km
  expect(total).toBeLessThan(222);

  const antes = pedidos.length; // de novo, com máscara de meio quadro: nenhum ladrilho é baixado outra vez
  const meio = await page.evaluate(async ([reg, q]) => (await window.motor.preve(reg, q, new Uint8Array(512 * 512).fill(1, 0, 256 * 512))).km2[5], [REGIAO, quadro]);
  expect(meio.reduce((a, b) => a + b)).toBeCloseTo(total / 2, 6);
  expect(pedidos.slice(antes).filter((p) => p.endsWith('.bin'))).toEqual([]);
});

test('avisa quando os dados não combinam ou não chegam', async ({ page }) => {
  await abre(page, { niveis: { versao: 'outra' } });
  const erro = () => page.evaluate(([reg, q]) => window.motor.preve(reg, q).then(() => '', (e) => e.message), [REGIAO, quadro]);
  expect(await erro()).toContain('versões diferentes');
  await page.route('**/areas30/areas.json', (r) => r.fulfill({ status: 503, body: '' }));
  await liga(page);
  expect(await erro()).toContain('HTTP 503');
});
