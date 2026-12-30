import { defineConfig } from 'vite';
import { resolve } from 'node:path';
// O site é servido em https://startreco.mentive.com.br/, e os caminhos relativos (base) servem em qualquer endereço.
// index.html: previsão por cidade a 30 m, feita no navegador. nacional.html (linha do tempo por dia) e navegar.html (estado → região → cidade, 10 dias
// fixos): previsão nacional a 0,9 km. prever.html: endereço antigo do index.html, só leva para ele.
const pagina = (nome) => resolve(import.meta.dirname, `${nome}.html`);
export default defineConfig({
  base: './',
  build: {
    outDir: 'dist',
    rollupOptions: { input: { main: pagina('index'), nacional: pagina('nacional'), navegar: pagina('navegar'), prever: pagina('prever') } },
  },
});
