# Estado técnico do StarTreco (27/12/2026)

Registro do que existe, para o relatório final do projeto. Repositório: https://github.com/mentive-solutions/startreco. Site:
https://mentive-solutions.github.io/startreco/. Plano: Notion, MENTIVE - StarTreco > Plano v2.

## Resumo em cinco linhas

- O site está no ar com mapa do Brasil, busca de estado e município, linha do tempo de 16 dias, painel da
  região e camada de ameaça de inundação por dia, gerada todo dia pelas Actions.
- O modelo em uso é a U-Net `unet-v2` (1,94 M parâmetros) seguida da camada física (SCS, volume por trecho,
  barreira, lâmina mínima de 30 cm).
- Na única validação com cheia observada disponível (trecho do Taquari, maio/2024, 47 km²), a U-Net + física
  dá IoU 0,371 e empata com a regra simples HAND <= 5 m (0,383). O v7 deu 0,68 em Porto Alegre, mas em outra
  mancha: a comparação ainda não é justa.
- Por isso a previsão sai marcada como provisória até a validação ficar completa (desde 27/12).
- Tudo roda no GitHub (Actions, Releases e Pages), sem chave nem servidor próprio.

## Arquitetura

| Etapa | Código | Workflow | Saída (Release) |
| --- | --- | --- | --- |
| Dados estáticos na grade de 30" (4800 × 4740 px, EPSG:4326) | `pipeline/data_static.py` | `data-static` | `data-static-v1` (24/12) |
| Rótulos: água observada | `pipeline/labels.py` | `labels` | `labels-v1` (24/12) |
| Dataset da U-Net (recortes 128×128) | `pipeline/dataset.py` | `dataset` | `dataset-v1` (25/12) |
| Treino e export ONNX | `pipeline/model.py`, `pipeline/train.py` | `train` | `model-v1` (25/12), `model-v2` (26/12) |
| Camada física pré-calculada | `pipeline/physics_static.py`, `pipeline/startreco/physics.py` | dentro de `forecast` | `physics-v2` (26/12) |
| Manchas observadas e chuva dos eventos | `pipeline/validation_data.py` | `validation-data` | `validation-v1`, `validation-v2` (26/12) |
| Validação | `pipeline/validate.py` | `validate` | `validate-latest` |
| Previsão diária (cron 09h UTC) | `pipeline/forecast.py` | `forecast` | `forecast-latest` |
| Site (Vite + MapLibre) | `web/` | `pages`, `web-tests` | GitHub Pages |

Formato da previsão: `docs/manifest.md`. Operação: `docs/operacao.md`. Modelo: `docs/model.md`.
Validação: `docs/validacao.md`. Guia para quem testa: `docs/GUIA_DE_TESTES.md`.

## Fontes de dados

| Dado | Fonte | Versão ou data | Uso |
| --- | --- | --- | --- |
| Relevo | Copernicus DEM GLO-90 (ESA, AWS Open Data) | média para 30" | DEM, declividade, HAND, direção de fluxo |
| Drenagem | pysheds sobre o DEM (D8, depressões preenchidas, rios >= 50 km²) | gerado em 24/12 | área a montante, HAND, barreira |
| Cobertura | ESA WorldCover 2021 v200 | fração por classe | 7 canais e curva-número |
| Solo | ISRIC SoilGrids 2.0, 0-30 cm, 1 km | | argila, areia, grupo hidrológico |
| Rótulo | JRC Global Surface Water v1.4 (1984-2021) | ocorrência | `gsw_episodic` (água às vezes) |
| Validação | Copernicus EMS Rapid Mapping, EMSR720 | maio/2024 | mancha observada |
| Chuva do evento | Open-Meteo Historical (ERA5) | 15/04 a 10/05/2024 | chuva da validação |
| Chuva prevista | Open-Meteo Forecast | 16 dias, pontos de 0,5° | previsão diária |
| Limites | IBGE (malhas e localidades) | API v1 e v3 | busca, resumos por estado e município |

O que não deu para usar: JRC GloFAS (servidor fora do ar em dez/2026), HydroSHEDS e HydroBASINS (403 no
download; a divisão treino/validação caiu na reserva de blocos de 3°), CHIRPS (bloqueado). Imagem Maxar não
entra (licença).

## Modelo e métricas

| Modelo | Validação IoU | AUC | IoU área construída | Guaíba IoU | Treino |
| --- | --- | --- | --- | --- | --- |
| `unet-v1` (limiar 0,5, alvo suave) | 0,247 | 0,90 | 0,03 | 0,109 | 17 min |
| `unet-v2` (limiar 0,65, alvo binário, pos_weight 3) | 0,481 | 0,95 | 0,38 | 0,414 | 33 min |

As métricas acima são contra a água do JRC (o próprio tipo de rótulo do treino), com Porto Alegre fora do treino.

### Contra cheia observada (EMSR720, `validate-latest`, `unet-v2`)

| Método | IoU | IoU área construída | Prevista (km²) |
| --- | --- | --- | --- |
| U-Net sem física | 0,279 | 0,530 | 107,5 |
| U-Net + física (fração 0,05, limiar 0,65) | 0,371 | 0,563 | 72,2 |
| U-Net + física (fração 0,05, limiar 0,3) | 0,400 | 0,688 | 78,9 |
| Só física (lâmina >= 30 cm) | 0,390 | 0,632 | 94,7 |
| HAND <= 5 m | 0,383 | 0,684 | 99,2 |
| v7 (protótipo de nov/2026, Porto Alegre) | 0,68 | | |

Observados: 47,3 km² dentro da AOI. A caixa de `validation-v2` ainda não contém Porto Alegre, Canoas nem
Eldorado do Sul; a cheia real passou de mil km². Com um evento só e tão pequeno, nenhuma das diferenças da
tabela é conclusiva, e o número do v7 vem de outra mancha.

## Operação diária

- `forecast` às 06h de Brasília: ~4.800 pontos de chuva em lotes de 200, U-Net na grade inteira, 16 dias,
  PNG por dia (inteiro e em 4 partes) e resumo JSON por estado e município; `pages` publica em seguida.
- Correções de 27/12: água permanente fora da ameaça (era 35 a 46% da área), acumulado do 1º dia com os 4
  dias anteriores, novas tentativas no Open-Meteo, resumo do dia ~6× menor, previsão provisória enquanto a
  validação não for completa.
- Testes: `tests` (pytest do pipeline) e `web-tests` (Playwright em desktop e celular, Lighthouse).

## Custos

Tudo no plano gratuito do GitHub para repositório público (Actions, Releases e Pages) e nas APIs gratuitas do
Open-Meteo e do IBGE. Tempos conhecidos: treino `model-v1` 17 min e `model-v2` 33 min. Os demais tempos estão
na aba Actions (a nuvem do executor não lê a lista de runs); preencher aqui no relatório final.

## Limites honestos

- O rótulo é água observada ao longo de 38 anos, não mancha de cada cheia: a U-Net aprende onde a água costuma
  chegar; a resposta à chuva vem só da camada física.
- A validação tem um evento, pequeno, no RS. Não há evento fora do RS: a API do CEMS não achou ativação de
  inundação no Brasil fora do RS.
- A divisão treino/validação usou blocos de 3°, não bacias (HydroBASINS indisponível); a validação espacial
  é mais fraca do que o planejado.
- `STORE_FRAC` (0,25) e o limiar da classe baixa ainda não estão calibrados com mancha completa.
- Grade de ~0,9 km; sem barragens, bombas, comportas nem maré; a previsão de chuva tem incerteza crescente.
- Nada rodou em órbita: o conceito do satélite continua só no texto da AI4SDGs.

## Reconstrução a 30 m (Plano v3)

Plano completo no Notion, MENTIVE - StarTreco > Plano v3. Uma branch por fase; a próxima só começa com o
critério de pronto da anterior cumprido e registrado aqui. O site e a previsão nacional seguem como estão.

| Fase | Situação |
| --- | --- |
| 0. Ambiente | critério cumprido em 29/12/2026 (branch `fase0-ambiente`) |
| 1. Dados estáticos a 30 m da RH Guaíba | a fazer |
| 2. Rótulos de cheia | a fazer |
| 3. Retreino e validação | a fazer |
| 4. Pacotes de área e motor do Prever | a fazer |
| 5. Novo fluxo do site | a fazer |
| 6. Testes e publicação | a fazer |

### Fase 0 - Ambiente (29/12/2026)

Máquina: Windows 11, i5-12400, 32 GB de RAM, RTX 4060 de 8 GB (driver 621.47). Python 3.12.9, PyTorch
2.16.0+cu132, NumPy 2.5.5, rasterio 1.5.2, numba 0.68.1, Node 22.24.0. Tudo instalou por pip e npm, sem conda
nem WSL2.

| Critério | Resultado |
| --- | --- |
| `pytest pipeline/tests` | 37 testes passam (1 novo, do treino na GPU) |
| Uma época do `train.py` na GPU (`dataset-v1`, 1416 recortes de 128 × 128, lote 16) | 4,8 s com a validação, pico de 401 MiB de VRAM, ONNX confere (erro 1e-6) |
| `npm run dev` | `index.html` e `navegar.html` abrem sem erro de JavaScript |
| Playwright | 16 testes passam (desktop e celular) |

Mudança no código: `train.py` ganhou `--device cuda`; o padrão continua `cpu`, então o workflow `train` não muda.

Para montar o ambiente (PowerShell, na raiz do repositório; clone fora do OneDrive, que sincronizaria
`.venv`, `node_modules` e `out/`):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu132
.\.venv\Scripts\python.exe -m pip install "onnx>=1.16" "onnxruntime>=1.18"
.\.venv\Scripts\python.exe -m pytest -q pipeline/tests
cd web; npm ci; npx playwright install chromium; npm run dev
```

O `requirements-train.txt` é a versão de CPU do Actions: não usar no PC.

### Cuidados para as próximas fases

- O workflow `forecast` usa a Release `model-*` mais recente. O modelo de 30 m precisa de outro prefixo de tag,
  senão entra na previsão nacional.
- `physics.volume_by_reach` usa o escoamento médio dos pixels de rio do próprio trecho, não o da bacia a
  montante. Proposta: corrigir na versão de 30 m, antes de calibrar o `STORE_FRAC` (Fase 3).
- `validate.py` escolhe a melhor fração no mesmo evento em que mede o resultado. Na Fase 3 a fração vem fixada
  das sub-bacias de validação.

## Próximos passos

1. Completar a mancha de maio/2024 (CEMS por AOI de Porto Alegre ou Copernicus Global Flood Monitoring) e
   rodar `validate` de novo; decidir limiar e `STORE_FRAC` com ela.
2. Um evento fora do RS (proposta: GFM no sul da Bahia, dez/2021, ou na Zona da Mata de MG, fev/2026).
3. Parecer dos professores (Unioeste e UFRGS): testar em mais bacias, usar dados observados independentes,
   comparar com MGB e LISFLOOD-FP na mesma mancha e reforçar os processos físicos.
4. Trocar a divisão por blocos pela divisão por bacia quando o HydroBASINS baixar.
5. Ajustar o volume nas grandes planícies (Amazonas, Pantanal), onde a área com ameaça ainda é alta.

## Commits principais (main)

- [`413ac8a`](https://github.com/mentive-solutions/startreco/commit/413ac8a56f35e701bccc44b980f92583f6fc6440) 23/12: Iniciar o repositório do StarTreco
- [`fd24ce1`](https://github.com/mentive-solutions/startreco/commit/fd24ce10337aec22a71a83d029b606b739b03336) 24/12: Base do StarTreco: site v0, pipelines de dados e rótulos, camada física
- [`b4d4db3`](https://github.com/mentive-solutions/startreco/commit/b4d4db31271955313f915e63e807607516ca7082) 24/12: Workflow de diagnóstico de endereços de dados
- [`bd4269b`](https://github.com/mentive-solutions/startreco/commit/bd4269b6a30c7b79b1a233df6bfae97572c9695f) 24/12: probe: mostrar arquivos de texto e filtrar linhas
- [`63f559e`](https://github.com/mentive-solutions/startreco/commit/63f559e443050d0f6bc76a96a773c330f5133334) 24/12: Rótulos pela água observada (JRC Global Surface Water)
- [`a2334b8`](https://github.com/mentive-solutions/startreco/commit/a2334b8bc6cff2ef50ec75b234bdd12953a98c4a) 25/12: Dataset da U-Net: recortes 128x128, alvo gsw_episodic, divisão por bacia e Guaíba
- [`2056117`](https://github.com/mentive-solutions/startreco/commit/20561175bbeafc96d6939a1d2e26e2de53fd2b33) 25/12: U-Net do StarTreco: modelo, treino com BCE+Dice, export ONNX e workflow train
- [`5a53253`](https://github.com/mentive-solutions/startreco/commit/5a53253f662ff34a7f2459d9213cc46cc9be7cde) 25/12: Previsão diária: Open-Meteo, escoamento SCS, camada física pré-calculada e U-Ne
- [`1172a1c`](https://github.com/mentive-solutions/startreco/commit/1172a1cb2a109a461e9d80987e1d457107201660) 25/12: Site: camada de inundação por dia com troca suave, partes 2x2 para celulares, avi
- [`1927786`](https://github.com/mentive-solutions/startreco/commit/1927786d2af2cf36742a634340eb762682f26051) 25/12: Dados de validação: manchas do Copernicus EMS (EMSR720 e um evento fora do RS) e 
- [`82a1596`](https://github.com/mentive-solutions/startreco/commit/82a15960731398120f2de1885a552979f68dfeed) 26/12: Previsão: grava Release, limiar e métricas do modelo no manifest; confere norm.js
- [`08cf5a7`](https://github.com/mentive-solutions/startreco/commit/08cf5a7e479b5996d242903c367412ce0ed3e2fc) 26/12: U-Net v2: alvo binário, peso nos positivos, época e limiar pelo IoU de validaçã
- [`41edb4c`](https://github.com/mentive-solutions/startreco/commit/41edb4c448662357a355a92810aa693ecca9918a) 26/12: Validação: validate.py e workflow validate; validation-data corrige caixa e AOI (
- [`570c92d`](https://github.com/mentive-solutions/startreco/commit/570c92dfd9671a277fcf00f7cedafd687d074190) 26/12: Site: painel da região com % da área com ameaça por dia, municípios com mais á
- [`f0b0899`](https://github.com/mentive-solutions/startreco/commit/f0b08991203279ee4fba3dc61f2464afea886758) 26/12: Site: página Sobre (como funciona, limites, licenças), aviso da Defesa Civil, tec
- Patches de 27/12 (aguardam aplicação): retreino/validação provisória, conferência da previsão, testes do
  site, guia de testes e este arquivo.

## Releases

- [`data-static-v1`](https://github.com/mentive-solutions/startreco/releases/tag/data-static-v1)
- [`labels-v1`](https://github.com/mentive-solutions/startreco/releases/tag/labels-v1)
- [`dataset-v1`](https://github.com/mentive-solutions/startreco/releases/tag/dataset-v1)
- [`model-v1`](https://github.com/mentive-solutions/startreco/releases/tag/model-v1)
- [`model-v2`](https://github.com/mentive-solutions/startreco/releases/tag/model-v2)
- [`physics-v2`](https://github.com/mentive-solutions/startreco/releases/tag/physics-v2)
- [`validation-v1`](https://github.com/mentive-solutions/startreco/releases/tag/validation-v1)
- [`validation-v2`](https://github.com/mentive-solutions/startreco/releases/tag/validation-v2)
- [`validate-latest`](https://github.com/mentive-solutions/startreco/releases/tag/validate-latest)
- [`forecast-latest`](https://github.com/mentive-solutions/startreco/releases/tag/forecast-latest)
