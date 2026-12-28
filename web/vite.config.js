import { defineConfig } from 'vite';
import { resolve } from 'node:path';
// O site é servido em https://mentive-solutions.github.io/startreco/
// Duas páginas: index.html (linha do tempo por dia) e navegar.html (estado → região → cidade, 10 dias fixos).
export default defineConfig({
  base: './',
  build: {
    outDir: 'dist',
    rollupOptions: { input: { main: resolve(import.meta.dirname, 'index.html'), navegar: resolve(import.meta.dirname, 'navegar.html') } },
  },
});
