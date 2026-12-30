import { defineConfig } from 'vite';
import { resolve } from 'node:path';
// O site é servido em https://mentive-solutions.github.io/startreco/
// Três páginas: index.html (linha do tempo por dia), navegar.html (estado → região → cidade, 10 dias fixos) e prever.html (previsão a
// 30 m, feita no navegador).
const pagina = (nome) => resolve(import.meta.dirname, `${nome}.html`);
export default defineConfig({
  base: './',
  build: {
    outDir: 'dist',
    rollupOptions: { input: { main: pagina('index'), navegar: pagina('navegar'), prever: pagina('prever') } },
  },
});
