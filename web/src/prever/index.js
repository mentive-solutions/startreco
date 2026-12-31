// index.html: Brasil → estado → cidade, que já abre com a previsão de 10 dias a 30 m, feita no navegador.
import '../style.css';
import './prever.css';
import { bbox } from '../ibge.js';
import { DENTRO, LARANJA, SEM } from '../motor/fisica.js';
import { criaMotor, quantos } from '../motor/index.js';
import { caixaDaCidade, carregaAreas, carregaPrevisao, carregaRegioes, carregaResumo, contorno, juntaCidades, malhaDasCidades, malhaDosEstados, nomes } from './areas.js';
import { cidadeLimpa, preveCidade } from './calculo.js';
import { acima, arruma, escreveRota, leRota, nivel, siglaDe, UFS } from './estado.js';
import { criaLinhaDoTempo } from './linha-do-tempo.js';
import { BRASIL, criaMapa } from './mapa.js';
import { avisos, enumera, FAIXAS, feitaEm, grau, hojeIso, km2, pct, piorDaCidade, piorDia, porExtenso, situacao } from './resumo.js';

const $ = (id) => document.getElementById(id);
const mostra = (id, sim) => { $(id).hidden = !sim; };
const lidas = new Map(); // região -> areas.json dela, à medida que os estados são abertos
let regioes = [], cidades = {}, rota = {}, onde = 'brasil', pedido = 0, motor = null, linha = null, atual = null, foco = false;

// ---------- mapa ----------
let mapa;
try {
  mapa = criaMapa('mapa', { aoEscolher: tocou, oQueHa });
} catch (e) { // sem WebGL: as listas e os números continuam funcionando
  mapa = new Proxy({ pronto: Promise.resolve() }, { get: (o, k) => o[k] ?? (() => {}) });
  $('mapa').textContent = 'Este navegador não conseguiu abrir o mapa. Use as listas: os números da previsão aparecem mesmo assim.';
}

function tocou(chave) {
  if (onde === 'brasil') return vai({ uf: siglaDe(chave) });
  if (cidades[chave]) return vai({ uf: rota.uf, cidade: chave });
  return emBreve(chave);
}

/** Texto do ponto tocado no resultado. */
function oQueHa(lon, lat) {
  if (!atual) return '';
  const { oeste, norte, res } = atual.grade, m = atual.mapa, r = Math.floor((norte - lat) / res) - m.r, c = Math.floor((lon - oeste) / res) - m.c;
  const v = r < 0 || c < 0 || r >= m.h || c >= m.w ? 0 : m.dados[r * m.w + c];
  if (!(v & DENTRO)) return `Fora de ${nomeDaCidade()}. Para ver aqui, volte e escolha a outra cidade.`;
  if (v & SEM) return `Este ponto fica fora ${daBacia(atual.partes)}: ainda não há previsão aqui.`;
  const f = FAIXAS.find((x) => x.faixa === ((v >>> (2 * atual.dia)) & 3));
  if (!f) return 'Nada previsto neste ponto, neste dia.';
  const porque = f.faixa === LARANJA && atual.partes.some((p) => p.regiao.corregos) ? 'perto da água prevista, ou junto de um córrego que pode transbordar' : f.explica;
  return `${f.nome}${porque ? ` (${porque})` : ''}.`;
}

// ---------- caminho ----------
function vai(nova, { focar = true } = {}) {
  foco = focar;
  const h = escreveRota(nova);
  if (location.hash === h) desenha(); else location.hash = h;
}
const nomeDaCidade = () => cidades[rota.cidade]?.nome;
const daBacia = (partes) => (partes.length > 1 ? 'das bacias com previsão' : `da ${partes[0].regiao.titulo}`);

/** Os níveis acima do atual; o atual já é o título. */
function trilha() {
  const passos = [];
  if (rota.uf) passos.push(['Brasil', {}]);
  if (rota.cidade) passos.push([UFS[rota.uf].nome, { uf: rota.uf }]);
  $('trilha').replaceChildren(...passos.map(([texto, destino]) => {
    const li = document.createElement('li'), b = Object.assign(document.createElement('button'), { type: 'button', textContent: texto });
    b.addEventListener('click', () => vai(destino));
    li.append(b);
    return li;
  }));
}

// ---------- listas ----------
const grupo = (rotulo, itens, desliga) => {
  const g = Object.assign(document.createElement('optgroup'), { label: rotulo });
  g.append(...itens.map(([valor, nome]) => Object.assign(new Option(nome, valor), { disabled: !!desliga })));
  return g;
};
const porNome = (a, b) => a[1].localeCompare(b[1], 'pt-BR');
const cobertos = () => new Set(regioes.flatMap((r) => r.estados));
const doEstado = (uf) => regioes.filter((r) => r.estados.includes(uf));
const falta = (uf) => doEstado(uf).some((r) => !lidas.has(r));

/** Lê a lista de cidades das regiões do estado. A que não vier fica de fora, e a próxima visita ao estado tenta de novo. */
async function leEstado(uf) {
  await Promise.all(doEstado(uf).filter((r) => !lidas.has(r)).map((r) => carregaAreas(r).then((a) => lidas.set(r, a), () => { /* o SEM_LISTA avisa */ })));
  cidades = juntaCidades(regioes.filter((r) => lidas.has(r)).map((r) => [r, lidas.get(r)])); // na ordem da lista, e não na de chegada
}

function listaEstados() {
  const tem = cobertos(), todos = Object.values(UFS).map((u) => [u.sigla, u.nome]);
  $('sel-estado').replaceChildren(new Option('Escolha o estado', ''), grupo('Com previsão', todos.filter(([s]) => tem.has(s))), grupo('Em breve', todos.filter(([s]) => !tem.has(s))));
}
/** risco: as cidades com alagamento previsto (cidades30.json). Elas vêm primeiro, com os km²: a lista diz o mesmo que a cor do mapa. */
function listaCidades(uf, todas, risco = {}) {
  const com = Object.entries(cidades).filter(([c]) => siglaDe(c) === uf).map(([c, v]) => [c, v.nome]).sort(porNome);
  const ruins = com.filter(([c]) => risco[c]).map(([c, nome]) => [c, risco[c].km2[0] > 0 ? `${nome} · ${km2(risco[c].km2[0])}` : nome]), boas = com.filter(([c]) => !risco[c]);
  const sem = [...(todas || [])].filter(([c]) => !cidades[c]).sort(porNome);
  const grupos = [['Com alagamento previsto', ruins], [ruins.length ? 'Nada previsto' : 'Com previsão', boas], ['Em breve', sem, true]].filter(([, x]) => x.length);
  $('sel-cidade').replaceChildren(new Option(com.length ? 'Escolha a cidade' : 'Nenhuma cidade ainda', ''), ...grupos.map((g) => grupo(...g)));
}
$('sel-estado').addEventListener('change', (e) => vai({ uf: e.target.value }, { focar: false }));
$('voltar').addEventListener('click', () => vai(acima(rota)));

// Com a lista fechada, cada seta ou letra do teclado já troca a cidade. Abrir o mapa a cada uma prenderia a pessoa na primeira: aí ela confirma
// com Enter ou no botão. Quem escolhe com o dedo, com o mouse ou na lista aberta vai direto.
let tecla = '';
const abreCidade = () => { tecla = ''; if ($('sel-cidade').value) vai({ uf: rota.uf, cidade: $('sel-cidade').value }); };
$('sel-cidade').addEventListener('pointerdown', () => { tecla = ''; });
$('sel-cidade').addEventListener('keydown', (e) => { tecla = e.altKey ? '' : e.key; setTimeout(() => { if (tecla === 'Enter') abreCidade(); }); }); // depois do change, se houver
$('sel-cidade').addEventListener('change', ({ target: { value } }) => {
  if (/^(Arrow.*|Page.*|Home|End|[^ ])$/.test(tecla)) acao(value && `Ver o mapa de ${cidades[value].nome}`, abreCidade); else abreCidade();
});

// ---------- tela ----------
/** Põe a tela no nível: título, orientação, o que aparece. */
function tela(titulo, passo) {
  document.body.dataset.nivel = onde;
  $('titulo').textContent = titulo; $('passo').textContent = passo;
  document.title = `${onde === 'brasil' ? '' : `${titulo} · `}StarTreco · Onde pode alagar nos próximos 10 dias`;
  mostra('passo', !!passo); mostra('erro', false); mostra('cores', false); acao('');
  mostra('voltar', onde !== 'brasil');
  mostra('escolhas', onde === 'brasil' || onde === 'estado');
  mostra('rotulo-cidade', onde === 'estado');
  mostra('resultado', onde === 'resultado');
  mostra('limites', onde === 'resultado');
  mostra('mapa-nacional', onde === 'brasil' || (onde === 'estado' && !cobertos().has(rota.uf)));
  $('sel-estado').value = rota.uf || ''; $('sel-cidade').value = rota.cidade || '';
  trilha();
  $('fala').textContent = `${titulo}. ${passo}`;
  if (foco && onde !== 'prevendo') { foco = false; $('titulo').focus({ preventScroll: true }); document.querySelector('.corpo').scrollTop = 0; }
}
/** O botão grande, ou nada. */
function acao(texto, faz) { $('acao').textContent = texto; $('acao').onclick = faz; mostra('acao', !!texto); }
const erro = (texto) => { $('erro').textContent = texto; mostra('erro', true); };
const SEM_IBGE = 'O mapa de limites do IBGE não respondeu agora.', SEM_LISTA = 'A lista de cidades com previsão não carregou. Atualize a página em alguns minutos.';

/** Previsão atual das cidades destas regiões. A que não veio, ou é de outra versão dos pacotes, fica nas cores neutras. uf: só as cidades dele. */
async function alerta(quais, uf) {
  const lidos = await Promise.all(quais.map(async (r) => ({ ...(await carregaResumo(r)), titulo: r.titulo, areas: lidas.get(r) })));
  const daqui = (codigos) => codigos.filter((c) => !uf || siglaDe(c) === uf);
  return situacao(lidos.map((r) => (!r.gerado_em || (r.areas && r.areas.versao !== r.versao) ? { titulo: r.titulo } : {
    ...r, cidades: Object.fromEntries(daqui(Object.keys(r.cidades)).map((c) => [c, r.cidades[c]])), calculados: uf && r.areas ? daqui(Object.keys(r.areas.municipios)).length : r.calculados,
  })));
}
/** A frase sobre a previsão atual e, se há cidade colorida, a legenda. */
function mostraCores(texto, legenda) {
  $('situacao').textContent = texto; $('legenda-titulo').textContent = legenda || '';
  mostra('cores', !!texto); mostra('legenda', !!legenda);
  if (texto) $('fala').textContent += ` ${texto}`;
}

async function emBreve(cod) {
  const n = pedido; let nome = 'Esta cidade';
  try { nome = (await nomes(cod.slice(0, 2))).get(cod) || nome; } catch (e) { /* fica sem o nome */ }
  if (n === pedido) { $('passo').textContent = `${nome} ainda não tem previsão. Em breve.`; $('fala').textContent = $('passo').textContent; }
}

/** Redesenha a página a partir do endereço. */
async function desenha() {
  const n = ++pedido, vale = () => n === pedido, antes = rota;
  linha?.para(); linha = null; atual = null;
  motor?.fecha(); motor = null; // quem saiu no meio do cálculo não gasta mais bateria com ele
  $('carregando').textContent = 'Carregando…'; mostra('carregando', true);
  const crua = leRota(location.hash);
  if (falta(crua.uf)) { await leEstado(crua.uf); if (!vale()) return; }
  rota = arruma(crua, cidades); onde = nivel(rota);
  if (rota.cidade) history.replaceState(null, '', escreveRota(rota)); // um link antigo fica com o endereço de hoje
  if (rota.uf !== antes.uf) listaCidades(rota.uf);
  try {
    await { brasil, estado, cidade }[onde](vale);
  } finally { if (vale()) mostra('carregando', false); }
  if (vale() && (!regioes.length || falta(rota.uf))) erro(SEM_LISTA);
}

function limpa() { mapa.faixas(null); mapa.cidade(null); mapa.divisoes(null); }
const pinta = (geo, extra) => ({ ...geo, features: geo.features.map((f) => ({ ...f, properties: { ...f.properties, codarea: String(f.properties.codarea), ...extra(String(f.properties.codarea)) } })) });

async function brasil(vale) {
  const tem = cobertos(), quais = [...tem].map((s) => UFS[s].nome).sort((a, b) => a.localeCompare(b, 'pt-BR'));
  tela('Onde você quer ver?', `Toque num estado no mapa ou escolha na lista.${quais.length ? ` Já há previsão detalhada em parte das cidades ${quais.length > 4 ? `de ${quais.length} estados` : `destes estados: ${enumera(quais)}`}.` : ''}`);
  await mapa.pronto; if (!vale()) return;
  limpa(); mapa.trava(BRASIL, 12);
  const [geo, { value: al }] = await Promise.allSettled([malhaDosEstados(), alerta(regioes)]); if (!vale()) return;
  const pior = {}; // a cor do estado é a da cidade mais atingida
  for (const [c, v] of Object.entries(al.cidades)) { const s = siglaDe(c); pior[s] = Math.max(pior[s] || 0, grau(v.km2[0])); }
  mostraCores(al.texto, Object.keys(pior).length && 'Alagamento previsto na cidade mais atingida, no pior dos 10 dias');
  if (!geo.value) { erro(`${SEM_IBGE} Use a lista de estados.`); return; }
  mapa.divisoes(pinta(geo.value, (c) => { const s = siglaDe(c), ok = tem.has(s); return { nome: `${UFS[s]?.nome}${ok ? (pior[s] ? ' · com alagamento previsto' : '') : ' · em breve'}`, ativo: ok, grau: pior[s] || 0 }; }));
}

async function estado(vale) {
  const uf = UFS[rota.uf], suas = Object.entries(cidades).filter(([c]) => siglaDe(c) === uf.sigla), tem = suas.length > 0;
  tela(uf.nome, tem ? 'Toque numa cidade no mapa ou escolha na lista para ver os próximos 10 dias. As cinzas chegam em breve.' : falta(uf.sigla) ? '' : `${uf.nome} ainda não tem previsão detalhada. Ela cresce aos poucos pelo Brasil.`);
  if (rota.emBreve && !falta(uf.sigla)) emBreve(rota.emBreve);
  await mapa.pronto; if (!vale()) return;
  limpa();
  if (tem) mapa.trava(caixaDaCidade(suas.flatMap(([, v]) => v.partes)), 16);
  const [geo, lista, { value: al }] = await Promise.allSettled([malhaDasCidades(uf.id), nomes(uf.id), alerta(doEstado(uf.sigla), uf.sigla)]); if (!vale()) return;
  listaCidades(uf.sigla, lista.value, al.cidades);
  if (tem) mostraCores(al.texto, Object.keys(al.cidades).length && 'Alagamento previsto no pior dos 10 dias');
  if (!geo.value) { erro(`${SEM_IBGE} ${tem ? 'Use a lista de cidades.' : ''}`); return; }
  if (!tem) mapa.trava(bbox(geo.value), 16);
  mapa.divisoes(pinta(geo.value, (c) => {
    const ok = !!cidades[c], nome = cidades[c]?.nome || lista.value?.get(c) || 'Cidade', r = ok && al.cidades[c];
    return { nome: r ? `${nome} · ${piorDaCidade(r)}` : ok ? nome : `${nome} · em breve`, ativo: ok, grau: r ? grau(r.km2[0]) : 0 };
  }));
}

/** Contorno do município; se o IBGE não responder, segue sem ele. */
const contornoOuNada = (cod) => contorno(cod).catch(() => null);

/** Trava o mapa na cidade e devolve o que a previsão precisa. */
async function prepara(vale) {
  const { partes } = cidades[rota.cidade];
  await mapa.pronto; if (!vale()) return null;
  limpa(); mapa.trava(caixaDaCidade(partes), 24);
  const geo = await contornoOuNada(rota.cidade); if (!vale()) return null;
  if (geo) { mapa.cidade(geo); mapa.trava(caixaDaCidade(partes, geo), 24); }
  return { partes, geo };
}

/** A previsão atual, se nela a cidade está inteira na bacia e sem nada previsto em nenhum dia. Senão, null: é preciso calcular. */
async function semNada({ partes: [{ regiao, versao }, outra], geo }) {
  const r = geo && !outra && await carregaResumo(regiao);
  if (!r?.limpas?.includes(rota.cidade) || r.versao !== versao) return null;
  const pv = await carregaPrevisao(regiao);
  return pv?.gerado_em === r.gerado_em ? pv : null; // a página guarda o resumo por uma hora: pode já haver previsão mais nova
}

async function calcula(p, vale) {
  const meu = motor = criaMotor({ trabalhadores: quantos() });
  const r = await preveCidade(meu, p, (x) => { if (vale() && p.partes.flatMap((y) => y.quadros).length > 1) $('carregando').textContent = `Montando o mapa… ${Math.floor(100 * x)}%`; });
  if (vale()) { meu.fecha(); motor = null; } // devolve a memória; se precisar de novo, os arquivos estão no cache do navegador
  return r;
}

async function cidade(vale) {
  onde = 'prevendo'; tela(nomeDaCidade(), 'Montando o mapa dos próximos 10 dias…');
  $('carregando').textContent = 'Montando o mapa…';
  const { partes } = cidades[rota.cidade];
  if (partes.length === 1) alerta([partes[0].regiao]).then((al) => { const r = vale() && onde === 'prevendo' && al.cidades[rota.cidade]; if (r) mostraCores(`Na cidade toda, ${piorDaCidade(r)}.`); });
  try {
    const p = await prepara(vale); if (!p) return;
    const pv = await semNada(p); if (!vale()) return;
    const r = pv ? cidadeLimpa(p, pv) : await calcula(p, vale); if (!vale()) return;
    onde = 'resultado'; tela(nomeDaCidade(), '');
    atual = { ...r, ...p, dia: 0 };
    mapa.faixas(r.mapa, r.grade); resultado(atual); mapa.libera();
  } catch (e) {
    if (!vale()) return;
    motor?.fecha(); motor = null; // a próxima tentativa baixa tudo de novo
    onde = 'falhou'; tela(nomeDaCidade(), '');
    erro(`Não deu para montar o mapa agora. ${e.message}`); acao('Tentar de novo', () => vai(rota));
  }
}

// ---------- resultado ----------
function resultado({ dias, km2: tabela, sem_km2: sem, previsoes, partes, geo }) {
  const hoje = hojeIso(), pior = piorDia(tabela), nada = pior < 0, pedaco = sem >= 0.1; // pedaco: há um pedaço riscado que dá para ver no mapa
  const { bacia } = cidades[rota.cidade], titulos = partes.map((p) => p.regiao.titulo), maisVelha = previsoes.reduce((a, b) => (b.gerado_em < a.gerado_em ? b : a));
  $('sem-previsao-texto').textContent = `Sem previsão: ${bacia < 1 ? `${Math.round(100 * (1 - bacia))}% do município fica ` : ''}fora ${daBacia(partes)}`;
  mostra('sem-previsao', pedaco);
  const mostraDia = (d) => {
    const t = tabela[d], total = t.reduce((a, b) => a + b, 0);
    atual.dia = d;
    mapa.dia(d);
    $('dia-titulo').textContent = dias[d] === hoje ? `Hoje, ${porExtenso(hoje).split(', ')[1]}` : porExtenso(dias[d]);
    $('faixas').replaceChildren(...FAIXAS.map((f) => {
      const tr = document.createElement('tr'), th = document.createElement('th'), nome = Object.assign(document.createElement('span'), { textContent: f.nome });
      const amostra = document.createElement('i'); amostra.className = f.cor; th.scope = 'row'; th.append(amostra, nome);
      const cel = (x) => Object.assign(document.createElement('td'), { textContent: x });
      tr.append(th, cel(km2(t[f.faixa])), cel(pct(t[f.faixa], total)));
      return tr;
    }));
    const chuva = previsoes.map((pv, i) => [pv.chuva?.media_da_bacia_mm?.[pv.dias.indexOf(dias[d])], titulos[i]]).filter(([mm]) => mm !== undefined);
    $('contexto').textContent = `${chuva.map(([mm, titulo]) => `Chuva média na ${titulo} neste dia: ${Math.round(mm)} mm. `).join('')}As porcentagens são ${!geo ? 'da área mostrada no mapa' : pedaco ? `da parte de ${nomeDaCidade()} que tem previsão` : `da área de ${nomeDaCidade()}`}. Previsão feita em ${feitaEm(maisVelha)}.`;
    frase(d);
  };
  const frase = (d) => {
    const p = $('frase');
    if (nada) { p.textContent = 'Nenhum alagamento previsto na cidade nos próximos 10 dias.'; return; }
    if (d === pior) { p.textContent = 'Este é o dia com mais área em risco.'; return; }
    const b = Object.assign(document.createElement('button'), { type: 'button', className: 'link', textContent: porExtenso(dias[pior]) });
    b.addEventListener('click', () => linha.escolhe(pior));
    p.replaceChildren('Dia com mais área em risco: ', b);
  };
  linha = criaLinhaDoTempo({ raiz: $('dias'), tocar: $('tocar'), dias, tabela, hoje, aoMudar: mostraDia });
  const lista = previsoes.flatMap((pv, i) => avisos(pv, hoje).map((x) => (partes.length > 1 ? `Na ${titulos[i]}: ${x}` : x)));
  for (const { regiao } of partes) if (regiao.avisos?.[rota.cidade]) lista.push(regiao.avisos[rota.cidade]);
  $('avisos').replaceChildren(...lista.map((x) => Object.assign(document.createElement('li'), { textContent: x })));
  $('fala').textContent = `Previsão pronta para ${nomeDaCidade()}. ${nada ? 'Nenhum alagamento previsto nos próximos 10 dias.' : `Dia com mais área em risco: ${porExtenso(dias[pior])}.`}`;
}

// ---------- começo ----------
$('abrir-sobre').addEventListener('click', () => $('sobre').showModal());
window.addEventListener('hashchange', desenha);
(async () => {
  try { regioes = await carregaRegioes(); } catch (e) { /* sem a lista, todos os estados ficam em breve, e o SEM_LISTA avisa */ }
  $('regioes').replaceChildren(...regioes.map((r) => Object.assign(document.createElement('li'), { textContent: `${r.titulo[0].toUpperCase()}${r.titulo.slice(1)} (${enumera(r.estados)})` })));
  listaEstados();
  await desenha();
})();
