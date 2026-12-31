# Operação da previsão diária

Workflow `forecast` (cron 09h UTC = 06h de Brasília, ou manual) → Release `forecast-latest` → workflow `pages`
publica em `forecast/latest/`. Formato em `docs/manifest.md`.

## Previsão a 30 m, por região

Workflow `previsao30` (a cada 3 horas, aos 17 minutos: 00h17, 03h17, 06h17… de Brasília; ou manual) → um arquivo por região na Release `previsao30-latest`
→ workflow `pages` publica em `previsao30/`. As regiões são as da lista `web/public/regioes.json`, e cada uma é uma tarefa separada: se a de uma falhar,
as outras saem, e o site mantém a última previsão dela. Mudar a lista na `main` também dispara a rotina. Não depende do `forecast`.

Se o `pages` não conseguir baixar um arquivo que existe, ele para, e o site de antes continua no ar.

Os pacotes de área e o arquivo do motor do Guaíba ficam na Release `areas30-v1`; os das outras regiões, nos repositórios de dados (`docs/regioes.md`). Só
mudam quando o relevo, os trechos ou a calibração mudarem. No Guaíba:

1. `python pipeline/export_areas.py ladrilhos`, depois `municipios`, `motor`, `conferir` e `pacote`. O último grava `out/release30/areas30.tar.gz`
   e `out/release30/motor30.npz` e confere se os dois são da mesma versão.
2. Na Release `areas30-v1`, trocar os dois arquivos juntos.
3. Actions → `previsao30` → Run workflow. Ao terminar, o `pages` roda sozinho.

Conferência, na tarefa de cada região:

1. O log do `previsao30` mostra as réguas usadas, o nível do Guaíba nos 10 dias (só na região dele) e quantos trechos passam da cheia comum. O passo do resumo mostra
   quantas cidades têm alagamento previsto e as mais atingidas. Se só ele falhar, sai um aviso, e o mapa do site fica sem as cores nesse dia.
2. `reguas` vazia no `niveis30.json`: a ANA não respondeu, e a previsão saiu só com a chuva. Um dia não é problema; vários dias seguidos
   precisam de atenção, porque as cheias extremas saem mais baixas sem as réguas.
3. "Open-Meteo não respondeu" ou "falhas demais": a previsão do dia não sai e o site mantém a anterior. Rodar de novo à mão.

O GitHub Actions alcança o servidor da ANA: em 30/12 vieram 6 dos 7 postos de vazão e a régua do Cais Mauá, com medidas até o dia anterior.

## Endereço do site

`startreco.mentive.com.br`, desde 30/12/2026. O GitHub Pages guarda o domínio em Settings > Pages; na Hostinger, o registro `CNAME` `startreco` aponta
para `mentive-solutions.github.io`. O endereço antigo (`mentive-solutions.github.io/startreco/`) leva para o novo, com o caminho depois do `#`. O GitHub
renova o certificado sozinho enquanto o registro existir. Com Enforce HTTPS marcado, quem entra por `http` vai para `https`.

## Conferência de 27/12/2026 (executor)

A nuvem do executor não lê a lista de runs nem o site (API do GitHub e `github.io` bloqueados para ela);
a conferência foi feita pela Release `forecast-latest`, que é pública.

- Último resultado publicado: `generated_at` 26/12 15:48 UTC (run manual, `unet-v2`, 16 dias de 26/12 a
  10/01). O run agendado de 27/12 ainda não tinha rodado na hora da conferência (08h UTC). Os runs de 25 e
  26/12 de manhã foram sobrescritos (a Release guarda só o último). **Conferir na aba Actions** se os runs
  agendados de 25, 26 e 27/12 passaram e quanto levaram; o pipeline não registra o tempo.
- Nenhum sinal de lote recusado no resultado: os 16 dias têm chuva e os 5.569 municípios têm resumo.

### O que estava errado

| Problema | Evidência (previsão de 26/12) | Correção |
| --- | --- | --- |
| Ameaça em rio, lago e represa | 35 a 46% da área com ameaça era água permanente (WorldCover > 0,5); AM e PA lideravam todos os dias | `water_mask`: pixel com água permanente > 0,5 não recebe classe (como já ficava fora do treino da U-Net); vale também na validação |
| Acumulado curto nos primeiros dias | O acumulado de 5 dias começava em zero: o 1º dia usava só 1 dia de chuva, e a área crescia de 77 mil para 263 mil km² até o 5º dia | `past_days = 4` no Open-Meteo: os 4 dias anteriores entram no acumulado e não viram camada |
| 429 repetido derrubava o run com erro confuso | Depois de 5 recusas o código tentava ler JSON da resposta 429 | `_get_json`: até 6 tentativas em 429, 5xx e falha de rede, espera crescente, erro com o motivo |

Depois da correção, a área com ameaça sem a água permanente fica entre 42 mil km² (26/12) e 220 mil km²
(09/01), cerca de 0,5 a 2,6% do país, concentrada nas planícies do Amazonas e do Pantanal na estação
chuvosa. Ainda é muito para um alerta: a previsão segue provisória até a validação (docs/validacao.md).

### Chuva forte × mancha (previsão de 26/12)

| Dia | Maior chuva diária prevista (mm) | Área com ameaça (km²) | Comentário |
| --- | --- | --- | --- |
| 31/12 | 275 | 258.964 (168 mil sem água permanente) | mancha não vazia; o RS tinha 10 mil km² |
| 10/01 | 199 | 330.276 | área alta em todo o período, puxada pelo AM e PA |
| 05/01 | 42 | 283.443 | área quase igual à de dias com chuva forte: o acumulado de 5 dias e as bacias grandes dominam |

## Checagem final de 28/12/2026 (executor)

- Release `forecast-latest`: `generated_at` 27/12 16:11 UTC, `unet-v2` (model-v2), 16 dias (27/12 a 11/01),
  provisória (mancha observada de 47 km², mínimo 200; U-Net + física não supera o HAND ≤ 5 m por 0,02 de IoU).
  O run agendado de 28/12 (09h UTC) ainda não tinha rodado na hora da checagem.
- 429 do Open-Meteo: a API gratuita conta cada coordenada como uma chamada (mais peso com mais de 14 dias) e
  limita a 600/min e 5.000/h. A grade de 0,5° (~5 mil pontos, lotes de 200 com 1 s de pausa) estourava os dois.
  Agora: grade de 0,75° (~1,5 mil pontos), lotes de 50, 8 s entre lotes (~560/min) e, num 429, espera do
  Retry-After ou de pelo menos 65 s. O run fica ~4 min mais longo na parte da chuva.
- web-tests: `.legenda { display:flex }` vencia o atributo `hidden` (aviso "sem previsão" com legenda à mostra);
  `[hidden] { display:none !important }` resolve. A troca de dia no desktop se perdia porque
  `mapa.isStyleLoaded()` fica falso enquanto há tiles do fundo carregando (logo depois do zoom na região);
  o site agora usa o evento `load` do mapa.
- Lighthouse: Chrome estável pelo `browser-actions/setup-chrome`, `--headless=new`, espera de 60 s e os
  logs de `.lighthouseci` no artefato, para ver o motivo se o Run #1 falhar de novo.

## Atraso dos horários marcados (visto em 30/12/2026)

O GitHub não garante a hora do `cron`. O `forecast`, marcado para as 09h00 UTC, começou às 15h37, 15h59, 19h56 e 17h03 UTC de 26 a 29/12: de 6,6 a
10,9 horas de atraso. Por isso o `previsao30` está marcado a cada 3 horas (decisão do Bryam em 30/12), fora da hora cheia, que é a mais disputada. Também
assim o mapa acompanha a chuva prevista, que muda em poucas horas. Cada rodada leva pouco mais de 1 minuto e publica o site de novo. Falta ver, nos
primeiros dias, quantas das 8 de fato saem. Enquanto a primeira do dia não sai, a página mostra a de ontem, com aviso.

Em repositório público, o GitHub desliga os horários marcados depois de 60 dias sem atividade. Se o projeto ficar parado, a previsão para: em
Actions, abrir o workflow e clicar em Enable workflow. Os repositórios de dados não têm horário marcado: só publicam quando alguém muda o `pacotes.txt`.

## Checklist diário

1. Actions → `forecast`: o run do dia passou (marcado para as 06h, costuma sair à tarde)? Se falhou com "Open-Meteo falhou 6 vezes", rodar de novo à mão.
2. `forecast-latest/manifest.json`: `generated_at` de hoje, 16 dias, `provisional` e `provisional_reason`.
3. `nacional.html`: a linha do tempo começa hoje e o aviso de camada provisória aparece enquanto `provisional` for true.
4. Actions → `previsao30`: os runs do dia passaram em todas as regiões, sem aviso no resumo por cidade?
5. Página inicial: a frase com o número de cidades com alagamento previsto aparece, sem aviso de previsão atrasada. Abra a cidade mais atingida e
   confira se os km² do pior dia são os da lista.
