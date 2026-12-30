// Botões dos 10 dias, com uma barrinha da área de cada faixa, e o Reproduzir.
import { diaMes, km2, porExtenso, semana } from './resumo.js';

const PASSO_MS = 1300;

/** raiz: onde vão os botões; tocar: botão de reproduzir; tabela: [[nada, amarelo, laranja, vermelho]] por dia, em km². */
export function criaLinhaDoTempo({ raiz, tocar, dias, tabela, hoje, aoMudar }) {
  const maior = Math.max(1, ...tabela.map((d) => d[1] + d[2] + d[3])); // menos de 1 km² não enche a barra
  let atual = -1, relogio = null;

  const botoes = dias.map((iso, d) => {
    const b = document.createElement('button'), [, am, la, ve] = tabela[d];
    b.type = 'button'; b.className = 'dia';
    const quando = iso === hoje ? 'hoje' : semana(iso);
    b.setAttribute('aria-label', `${iso === hoje ? 'Hoje, ' : ''}${porExtenso(iso)}: ${ve > 0 ? `${km2(ve)} com alagamento previsto` : 'nenhum alagamento previsto'}`);
    const linha = (classe, texto) => Object.assign(document.createElement('span'), { className: classe, textContent: texto });
    const barra = linha('dia-barra', '');
    barra.setAttribute('aria-hidden', 'true');
    for (const [cor, v] of [['amarelo', am], ['laranja', la], ['vermelho', ve]]) {
      const i = document.createElement('i'); i.className = cor; i.style.height = v > 0 ? `max(2px, ${(100 * v) / maior}%)` : '0'; barra.append(i);
    }
    b.append(barra, linha('dia-semana', quando), linha('dia-data', diaMes(iso)));
    b.addEventListener('click', () => { para(); escolhe(d); });
    b.addEventListener('keydown', (e) => {
      const passo = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (!passo || !botoes[d + passo]) return;
      e.preventDefault(); para(); escolhe(d + passo); botoes[d + passo].focus();
    });
    return b;
  });
  raiz.replaceChildren(...botoes);

  function escolhe(d) {
    if (d === atual) return;
    atual = d;
    botoes.forEach((b, i) => b.setAttribute('aria-pressed', String(i === d)));
    aoMudar(d);
  }
  function mostraTocar() {
    tocar.classList.toggle('tocando', !!relogio);
    tocar.textContent = relogio ? 'Pausar' : 'Reproduzir';
  }
  function para() { clearInterval(relogio); relogio = null; mostraTocar(); }
  function toca() {
    if (relogio) { para(); return; }
    const ultimo = dias.length - 1, anda = () => { escolhe(atual === ultimo ? 0 : atual + 1); if (atual === ultimo) para(); };
    relogio = setInterval(anda, PASSO_MS);
    mostraTocar(); anda();
  }
  tocar.onclick = toca;
  mostraTocar();
  escolhe(Math.max(0, dias.indexOf(hoje)));
  return { escolhe: (d) => { para(); escolhe(d); }, para };
}
