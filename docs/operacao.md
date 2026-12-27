# Operação da previsão diária

Workflow `forecast` (cron 09h UTC = 06h de Brasília, ou manual) → Release `forecast-latest` → workflow `pages`
publica em `forecast/latest/`. Formato em `docs/manifest.md`.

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

## Checklist diário

1. Actions → `forecast`: o run das 06h passou? Se falhou com "Open-Meteo falhou 6 vezes", rodar de novo à mão.
2. `forecast-latest/manifest.json`: `generated_at` de hoje, 16 dias, `provisional` e `provisional_reason`.
3. Site: a linha do tempo começa hoje e o aviso de camada provisória aparece enquanto `provisional` for true.
