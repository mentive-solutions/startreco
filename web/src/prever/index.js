// prever.html: Brasil → estado → cidade → bloco → área travada → previsão de 10 dias a 30 m, feita no navegador.
import '../style.css';
import './prever.css';
import { bbox } from '../ibge.js';
import { criaMotor } from '../motor/index.js';
import { caixaDoQuadro, carregaAreas, carregaResumo, contorno, junta, LADO, malhaDasCidades, malhaDosEstados, mascara, meio, nomes, recorta, retangulo } from './areas.js';
import { acima, arruma, escreveRota, leRota, nivel, siglaDe, UFS } from './estado.js';
import { criaLinhaDoTempo } from './linha-do-tempo.js';
import { BRASIL, criaMapa } from './mapa.js';
import { avisos, FAIXAS, feitaEm, grau, hojeIso, km2, pct, piorDaCidade, piorDia, porExtenso, situacao } from './resumo.js';

const $ = (id) => document.getElementById(id);
const mostra = (id, sim) => { $(id).hidden = !sim; };
let areas = null, cidades = {}, rota = {}, onde = 'brasil', pedido = 0, motor = null, linha = null, atual = null, foco = false;

// ---------- mapa ----------
let mapa;
try {
  mapa = criaMapa('mapa', { aoEscolher: tocou, oQueHa });
} catch (e) { // sem WebGL: as listas e os números continuam funcionando
  mapa = new Proxy({ pronto: Promise.resolve() }, { get: (o, k) => o[k] ?? (() => {}) });
  $('mapa').textContent = 'Este navegador não conseguiu abrir o mapa. Use as listas: os números da previsão aparecem mesmo assim.';
}

function tocou(tipo, chave) {
  if (tipo === 'bloco') return vai({ ...rota, bloco: chave });
  if (onde === 'brasil') return vai({ uf: siglaDe(chave) });
  if (cidades[chave]) return vai({ uf: rota.uf, cidade: chave });
  return emBreve(chave);
}

/** Texto do ponto tocado no resultado. */
function oQueHa(lon, lat) {
  if (!atual) return '';
  const [w, , , n] = atual.caixa, { res } = areas.grade, r = Math.floor((n - lat) / res), c = Math.floor((lon - w) / res);
  if (r < 0 || c < 0 || r >= LADO || c >= LADO) return '';
  const f = FAIXAS.find((x) => x.faixa === atual.classes[atual.dia][r * LADO + c]);
  return f ? `${f.nome}${f.explica ? ` (${f.explica})` : ''}.` : 'Nada previsto neste ponto, neste dia.';
}

// ---------- caminho ----------
function vai(nova, { focar = true } = {}) {
  foco = focar;
  const h = escreveRota(nova);
  if (location.hash === h) desenha(); else location.hash = h;
}
const nomeDaCidade = () => cidades[rota.cidade]?.nome;
const nomeDaArea = () => `${nomeDaCidade()}${rota.bloco ? `, bloco ${rota.bloco}` : ''}`;

/** Os níveis acima do atual; o atual já é o título. */
function trilha() {
  const passos = [];
  if (rota.uf) passos.push(['Brasil', {}]);
  if (rota.cidade) passos.push([UFS[rota.uf].nome, { uf: rota.uf }]);
  if (rota.bloco) passos.push([nomeDaCidade(), { uf: rota.uf, cidade: rota.cidade }]);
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
const cobertos = () => new Set(Object.keys(cidades).map(siglaDe));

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
$('sel-cidade').addEventListener('change', (e) => vai({ uf: rota.uf, cidade: e.target.value }, { focar: false }));
$('sel-bloco').addEventListener('change', (e) => vai({ ...rota, bloco: Number(e.target.value) || null, previsao: false }, { focar: false }));
$('voltar').addEventListener('click', () => vai(acima(rota)));
$('prever').addEventListener('click', () => vai({ ...rota, previsao: true }));

// ---------- tela ----------
/** Põe a tela no nível: título, orientação, o que aparece. */
function tela(titulo, passo) {
  document.body.dataset.nivel = onde;
  $('titulo').textContent = titulo; $('passo').textContent = passo;
  document.title = `${onde === 'brasil' ? '' : `${titulo} · `}StarTreco · Onde pode alagar nos próximos 10 dias`;
  mostra('passo', !!passo); mostra('erro', false); mostra('cores', false);
  mostra('voltar', onde !== 'brasil');
  mostra('escolhas', !['prevendo', 'resultado'].includes(onde));
  mostra('rotulo-cidade', onde !== 'brasil');
  mostra('rotulo-bloco', !!rota.cidade && cidades[rota.cidade].quadros.length > 1);
  mostra('prever', onde === 'area' || onde === 'prevendo');
  mostra('resultado', onde === 'resultado');
  mostra('limites', onde === 'area' || onde === 'resultado');
  mostra('mapa-nacional', onde === 'estado' && !cobertos().has(rota.uf));
  $('prever').disabled = onde === 'prevendo'; $('prever').textContent = onde === 'prevendo' ? 'Calculando os 10 dias…' : 'Prever os próximos 10 dias';
  $('sel-estado').value = rota.uf || ''; $('sel-cidade').value = rota.cidade || ''; $('sel-bloco').value = rota.bloco || '';
  trilha();
  if (onde !== 'prevendo') $('fala').textContent = `${titulo}. ${passo}`;
  if (foco && onde !== 'prevendo') { foco = false; $('titulo').focus({ preventScroll: true }); document.querySelector('.corpo').scrollTop = 0; }
}
const erro = (texto) => { $('erro').textContent = texto; mostra('erro', true); };
const SEM_IBGE = 'O mapa de limites do IBGE não respondeu agora.';

/** Previsão atual das cidades. Se não veio, ou é de outra versão dos pacotes, o mapa fica nas cores neutras. */
async function alerta() {
  const r = await carregaResumo();
  return r && r.versao === areas?.versao ? { dias: r.dias, ...situacao(r) } : { cidades: {}, texto: '' };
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
  const pedida = arruma(leRota(location.hash), cidades);
  rota = pedida; onde = nivel(rota, cidades);
  if (rota.uf !== antes.uf) listaCidades(rota.uf);
  if (rota.cidade !== antes.cidade) $('sel-bloco').replaceChildren(new Option('Escolha o bloco', ''), ...(cidades[rota.cidade]?.quadros || []).map((_, i) => new Option(`Bloco ${i + 1}`, i + 1)));
  mostra('carregando', true);
  try {
    await { brasil, estado, cidade, area, previsao }[onde](vale);
  } finally { if (vale()) mostra('carregando', false); }
}

function limpa() { mapa.faixas(null); mapa.area(null); mapa.blocos([]); mapa.cidade(null); mapa.divisoes(null); }
const pinta = (geo, extra) => ({ ...geo, features: geo.features.map((f) => ({ ...f, properties: { ...f.properties, codarea: String(f.properties.codarea), ...extra(String(f.properties.codarea)) } })) });

async function brasil(vale) {
  tela('Onde você quer ver?', 'Toque num estado no mapa ou escolha na lista. A previsão detalhada começou pelo Rio Grande do Sul, na região do Guaíba.');
  const tem = cobertos();
  await mapa.pronto; if (!vale()) return;
  limpa(); mapa.trava(BRASIL, 12);
  const [geo, { value: al }] = await Promise.allSettled([malhaDosEstados(), alerta()]); if (!vale()) return;
  const pior = {}; // a cor do estado é a da cidade mais atingida
  for (const [c, v] of Object.entries(al.cidades)) { const s = siglaDe(c); pior[s] = Math.max(pior[s] || 0, grau(v.km2[0])); }
  mostraCores(al.texto, Object.keys(pior).length && 'Alagamento previsto na cidade mais atingida, no pior dos 10 dias');
  if (!geo.value) { erro(`${SEM_IBGE} Use a lista de estados.`); return; }
  mapa.divisoes(pinta(geo.value, (c) => { const s = siglaDe(c), ok = tem.has(s); return { nome: `${UFS[s]?.nome}${ok ? (pior[s] ? ' · com alagamento previsto' : '') : ' · em breve'}`, ativo: ok, grau: pior[s] || 0 }; }));
}

async function estado(vale) {
  const uf = UFS[rota.uf], tem = cobertos().has(uf.sigla), suas = Object.entries(cidades).filter(([c]) => siglaDe(c) === uf.sigla);
  tela(uf.nome, tem ? 'Toque numa cidade no mapa ou escolha na lista. As cinzas chegam em breve.' : `${uf.nome} ainda não tem previsão detalhada. Ela começou pela região do Guaíba, no Rio Grande do Sul, e vai crescer aos poucos.`);
  if (rota.emBreve) emBreve(rota.emBreve);
  await mapa.pronto; if (!vale()) return;
  limpa();
  if (tem) mapa.trava(junta(suas.flatMap(([, v]) => v.quadros.map((q) => caixaDoQuadro(areas.grade, q)))), 16);
  const [geo, lista, { value: al }] = await Promise.allSettled([malhaDasCidades(uf.id), nomes(uf.id), alerta()]); if (!vale()) return;
  listaCidades(uf.sigla, lista.value, al.cidades);
  if (tem) mostraCores(al.texto, Object.keys(al.cidades).length && 'Alagamento previsto no pior dos 10 dias');
  if (!geo.value) { erro(`${SEM_IBGE} ${tem ? 'Use a lista de cidades.' : ''}`); return; }
  if (!tem) mapa.trava(bbox(geo.value), 16);
  mapa.divisoes(pinta(geo.value, (c) => {
    const ok = !!cidades[c], nome = cidades[c]?.nome || lista.value?.get(c) || 'Cidade', r = ok && al.cidades[c];
    return { nome: r ? `${nome} · ${piorDaCidade(r, al.dias)}` : ok ? nome : `${nome} · em breve`, ativo: ok, grau: r ? grau(r.km2[0]) : 0 };
  }));
}

/** Contorno do município; se o IBGE não responder, segue sem ele. */
const contornoOuNada = (cod) => contorno(cod).catch(() => null);
const parcial = () => { const c = cidades[rota.cidade]; return c.bacia < 0.9 ? ` Só ${Math.round(c.bacia * 100)}% do município fica na bacia do Guaíba: no resto ainda não há previsão.` : ''; };

async function cidade(vale) {
  const c = cidades[rota.cidade], n = c.quadros.length;
  tela(c.nome, `O município é maior que a área de uma previsão. Escolha um dos ${n} blocos, no mapa ou na lista.${parcial()}`);
  await mapa.pronto; if (!vale()) return;
  const caixas = c.quadros.map((q) => caixaDoQuadro(areas.grade, q));
  limpa(); mapa.trava(junta(caixas), 28);
  const [geo, al] = await Promise.all([contornoOuNada(rota.cidade), alerta()]); if (!vale()) return;
  const risco = al.cidades[rota.cidade], nome = (i) => `Bloco ${i + 1}${risco?.blocos[i] > 0 ? ` · ${km2(risco.blocos[i])}` : ''}`;
  if (risco) mostraCores(`Na cidade toda, ${piorDaCidade(risco, al.dias)}.`, 'Alagamento previsto em cada bloco, no pior dia dele');
  caixas.forEach((_, i) => { $('sel-bloco').options[i + 1].text = nome(i); });
  if (!geo) erro(`${SEM_IBGE} Os blocos aparecem sem o contorno da cidade.`);
  mapa.cidade(geo);
  mapa.blocos(caixas.map((cx, i) => { const g = geo ? recorta(geo, cx) : retangulo(cx); return { n: i + 1, nome: nome(i), grau: risco?.blocos[i] > 0 ? grau(risco.blocos[i]) : 0, geo: g, ponto: meio(g) || [(cx[0] + cx[2]) / 2, (cx[1] + cx[3]) / 2] }; }));
}

/** Trava o mapa na área da rota e devolve o que a previsão precisa. */
async function prepara(vale) {
  const quadro = cidades[rota.cidade].quadros[(rota.bloco || 1) - 1], caixa = caixaDoQuadro(areas.grade, quadro);
  await mapa.pronto; if (!vale()) return null;
  limpa(); mapa.area(caixa); mapa.trava(caixa, 24);
  const geo = await contornoOuNada(rota.cidade); if (!vale()) return null;
  if (geo) { mapa.area(caixa, geo); mapa.cidade(geo); }
  return { quadro, caixa, geo };
}

async function area(vale) {
  tela(nomeDaArea(), `Esta é a área da previsão, com uns 15 km de lado.${parcial()}`);
  await prepara(vale);
}

async function previsao(vale) {
  onde = 'prevendo'; tela(nomeDaArea(), '');
  $('fala').textContent = 'Calculando os 10 dias…';
  try {
    const p = await prepara(vale); if (!p) return;
    motor ??= criaMotor();
    const r = await motor.preve(p.quadro, p.geo ? mascara(p.geo, p.caixa, areas.grade.res) : undefined); if (!vale()) return;
    onde = 'resultado'; tela(nomeDaArea(), '');
    atual = { ...r, ...p, dia: 0 };
    resultado(atual); mapa.libera();
  } catch (e) {
    if (!vale()) return;
    motor?.fecha(); motor = null; // a próxima tentativa baixa tudo de novo
    history.replaceState(null, '', escreveRota({ ...rota, previsao: false }));
    rota = { ...rota, previsao: false }; onde = 'area';
    tela(nomeDaArea(), 'Toque em Prever para tentar de novo.');
    erro(`Não deu para fazer a previsão agora. ${e.message}`);
  }
}

// ---------- resultado ----------
function resultado({ dias, km2: tabela, previsao: pv, geo }) {
  const hoje = hojeIso(), pior = piorDia(tabela), nada = pior < 0;
  const mostraDia = (d) => {
    const t = tabela[d], total = t.reduce((a, b) => a + b, 0);
    atual.dia = d;
    mapa.faixas(atual.classes[d], atual.caixa);
    $('dia-titulo').textContent = dias[d] === hoje ? `Hoje, ${porExtenso(hoje).split(', ')[1]}` : porExtenso(dias[d]);
    $('faixas').replaceChildren(...FAIXAS.map((f) => {
      const tr = document.createElement('tr'), th = document.createElement('th'), nome = Object.assign(document.createElement('span'), { textContent: f.nome });
      const amostra = document.createElement('i'); amostra.className = f.cor; th.scope = 'row'; th.append(amostra, nome);
      const cel = (x) => Object.assign(document.createElement('td'), { textContent: x });
      tr.append(th, cel(km2(t[f.faixa])), cel(pct(t[f.faixa], total)));
      return tr;
    }));
    const chuva = pv.chuva?.media_da_bacia_mm?.[d];
    $('contexto').textContent = `${chuva === undefined ? '' : `Chuva média na bacia do Guaíba neste dia: ${Math.round(chuva)} mm. `}As porcentagens são ${geo ? `da parte de ${nomeDaCidade()} que aparece no quadro azul` : 'do quadro azul inteiro'}. Previsão feita em ${feitaEm(pv)}.`;
    frase(d);
  };
  const frase = (d) => {
    const p = $('frase');
    if (nada) { p.textContent = 'Nenhum alagamento previsto nesta área nos próximos 10 dias.'; return; }
    if (d === pior) { p.textContent = 'Este é o dia com mais área em risco.'; return; }
    const b = Object.assign(document.createElement('button'), { type: 'button', className: 'link', textContent: porExtenso(dias[pior]) });
    b.addEventListener('click', () => linha.escolhe(pior));
    p.replaceChildren('Dia com mais área em risco: ', b);
  };
  linha = criaLinhaDoTempo({ raiz: $('dias'), tocar: $('tocar'), dias, tabela, hoje, aoMudar: mostraDia });
  $('avisos').replaceChildren(...avisos(pv, hoje).map((x) => Object.assign(document.createElement('li'), { textContent: x })));
  $('fala').textContent = `Previsão pronta para ${nomeDaArea()}. ${nada ? 'Nenhum alagamento previsto nos próximos 10 dias.' : `Dia com mais área em risco: ${porExtenso(dias[pior])}.`}`;
}

// ---------- começo ----------
$('abrir-sobre').addEventListener('click', () => $('sobre').showModal());
window.addEventListener('hashchange', desenha);
(async () => {
  try { areas = await carregaAreas(); cidades = areas.municipios; } catch (e) { /* sem os pacotes, todas as cidades ficam em breve */ }
  listaEstados();
  await desenha();
  if (!areas) erro('A lista de cidades com previsão não carregou. Atualize a página em alguns minutos.');
})();
