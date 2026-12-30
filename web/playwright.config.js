import { defineConfig, devices } from '@playwright/test';

// Testes de ponta a ponta do site (e2e/). Toda chamada externa (IBGE, Open-Meteo, OpenStreetMap e a
// previsão) é respondida pelos arquivos de e2e/fixtures, para o teste não depender da internet.
export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: 'http://127.0.0.1:4173/',
    trace: 'retain-on-failure',
    launchOptions: { args: ['--enable-unsafe-swiftshader', '--use-angle=swiftshader'] },
  },
  projects: [
    // O motor roda antes e sem os outros: o teste cobra 10 dias em menos de 1 s, e os mapas desenhados por software ocupam
    // todos os núcleos. Para rodar só os outros: npx playwright test --project=desktop --no-deps
    { name: 'motor-desktop', testMatch: /motor\.spec/, use: { ...devices['Desktop Chrome'] } },
    { name: 'motor-celular', testMatch: /motor\.spec/, use: { ...devices['Pixel 7'] } },
    { name: 'desktop', testIgnore: /motor\.spec/, dependencies: ['motor-desktop', 'motor-celular'], use: { ...devices['Desktop Chrome'] } },
    { name: 'celular', testIgnore: /motor\.spec/, dependencies: ['motor-desktop', 'motor-celular'], use: { ...devices['Pixel 7'] } },
  ],
  webServer: {
    command: 'npm run build && npx vite preview --host 127.0.0.1 --port 4173 --strictPort',
    url: 'http://127.0.0.1:4173/',
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
