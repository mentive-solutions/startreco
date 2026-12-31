# Estado técnico do StarTreco (30/12/2026)

Registro do que existe, para o relatório final do projeto. Repositório: https://github.com/mentive-solutions/startreco. Site:
https://startreco.mentive.com.br/. Planos: Notion, MENTIVE - StarTreco > Plano v2 (previsão nacional) e Plano v3 (30 m).

Desde a Fase 6 do Plano v3, a página inicial é a previsão por cidade a 30 m, em parte do Rio Grande do Sul e do Paraná: ver "Reconstrução a 30 m", abaixo. As seções
daqui até lá são da previsão nacional a 0,9 km, que continua saindo todo dia e fica em `nacional.html`.

## Resumo em cinco linhas

- A página nacional está no ar com mapa do Brasil, busca de estado e município, linha do tempo de 16 dias, painel da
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
| 0. Ambiente | critério cumprido em 29/12/2026 (PR 1, na `main`) |
| 1. Dados estáticos a 30 m da RH Guaíba | critério cumprido em 29/12/2026 (PR 2, na `main`) |
| 2. Rótulos de cheia | critério cumprido em 29/12/2026 (PR 3, na `main`) |
| 3. Retreino e validação | critério cumprido em 29/12/2026 (PR 4, na `main`) |
| 4. Pacotes de área e motor do Prever | critério cumprido em 29/12/2026 (PR 5, na `main`) |
| 5. Novo fluxo do site | critério cumprido em 30/12/2026 (PR 6, na `main`) |
| 6. Testes e publicação | critério cumprido em 30/12/2026 (PR 7, na `main`) |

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

### Fase 1 - Dados estáticos a 30 m (29/12/2026)

`pipeline/data_static_30m.py` gera as mesmas 18 camadas da grade nacional na grade regional `GRID_GUAIBA`: 1",
19.968 × 11.776 px, blocos de 512 px, oeste -55,0 e norte -27,9. Saída em `out/static30/` (22 GeoTIFF, 4,8 GB,
fora do git), com um `meta_<etapa>.json` por etapa. A grade nacional não mudou.

| Critério | Resultado |
| --- | --- |
| Camadas completas sem buracos | 0 pixels sem dado dentro da bacia, nas 18 camadas |
| Figuras de HAND e rios | `out/static30/fig_porto_alegre.png` e `fig_lajeado.png`, conferidas a olho |
| Tempo e memória | tabela abaixo |
| Testes | 46 no pipeline (9 novos) e 16 no site |

| Etapa | Tempo | Pico de RAM |
| --- | --- | --- |
| `relevo` | 73 s | 3,0 GB |
| `cobertura` | 59 s | 4,3 GB |
| `solo` | 250 s | 5,0 GB |
| `drenagem` | 124 s | 9,4 GB |
| `conferir` | 100 s | 5,6 GB |

Conferência da drenagem:

- Bacia calculada a partir da saída do lago (-51,12; -30,41): 86.535 km², contra 85.575 km² do limite da SEMA-RS,
  IoU 0,987. Da diferença, 979 km² são a margem norte da Lagoa dos Patos, que entra logo depois da foz.
- Rios calculados contra a ANA, dentro da bacia, com tolerância de 3 px (90 m):

| Rios com área a montante de | Rede da ANA com rio calculado perto | Área a montante a até 10% da ANA | Rio calculado sobre água do WorldCover |
| --- | --- | --- | --- |
| 10 km² ou mais | 82,8% | 73,7% | 13,3% |
| 100 km² ou mais | 82,4% | 87,0% | 29,4% |
| 1.000 km² ou mais | 90,9% | 91,7% | 75,0% |

Como a drenagem funciona, e por quê:

- O fluxo sai da busca pelo fundo do vale (`hydro30._d8_carve`), sem preencher depressões: o rio atravessa aterros
  e pontes. O pyflwdir faz o acúmulo. O HAND é medido no relevo original.
- Na planície (cota abaixo de 50 m) o relevo não define o leito: sem ajuda, só 45% da rede da ANA tinha rio
  calculado a até 90 m. Por isso o fluxo é guiado por um rebaixo de 3 m nos rios da ANA e na água do WorldCover,
  que levou esse número a 66%. O rebaixo só decide a direção e não entra no HAND.
- A comparação com a ANA deixou de ser independente, já que ela guia o fluxo. A água do WorldCover também guia.
- O limiar de rio ficou em 10 km², como no plano.
- O ANADEM não representa diques nem o muro da Mauá: o HAND de áreas protegidas de Porto Alegre e Canoas é baixo
  como o da várzea.

Para refazer (as três primeiras podem rodar ao mesmo tempo; os GeoPackages da UFRGS e da ANA são baixados à mão
para `out/fontes30/`, nos caminhos do começo do script):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-30m.txt
.\.venv\Scripts\python.exe pipeline/data_static_30m.py relevo   # depois cobertura, solo, drenagem e conferir
```

### Fase 2 - Rótulos de cheia (29/12/2026)

`pipeline/labels_cheias.py` grava em `out/labels30/` (fora do git) um GeoTIFF por evento, na grade de 30 m, com quatro
códigos: 0 observado e seco, 1 inundado, 2 água permanente ou normal da época, 255 não observado. O `meta.json` traz
fonte, datas, licença, área observada e a conferência de cada evento.

| Critério | Resultado |
| --- | --- |
| Cada evento rasterizado | 10 eventos: 3 fontes de maio/2024, 6 cheias pelo GFM no Guaíba e 1 na Bahia |
| Área conferida com a fonte | maior diferença 2,3% (polígonos da UFRGS: 0,3 a 0,4%; cenas do GFM: 1,2 a 1,6%) |
| Divisão registrada | `divisao.tif` e tabela abaixo |
| Testes | 56 no pipeline (10 novos) e 16 no site |

Divisão, pelas sub-bacias da Divisão Hidrográfica Nacional (IBGE e ANA), com ~2 km sem uso entre as partes:

| Parte | Onde | Área |
| --- | --- | --- |
| Treino | Taquari/Antas, Caí, Alto e Baixo Jacuí, Vacacaí, Pardo | 75.657 km² |
| Validação | Sinos, Gravataí | 5.367 km² |
| Teste | Guaíba e os municípios de Porto Alegre, Canoas e Eldorado do Sul inteiros | 3.111 km² |
| Teste fora do RS | extremo sul da Bahia (Jucuruçu, Itanhém, Peruípe), grade `GRID_BAHIA` | |

Área inundada, em km², com a área observada entre parênteses:

| Evento | Fonte | Treino | Validação | Teste |
| --- | --- | --- | --- | --- |
| `ufrgs_s2` (06 e 08/05/2024) | UFRGS, Sentinel-2 validada, água e lama | 3.150 (61.117) | 299 (5.037) | 395 (2.142) |
| `ufrgs_planet` (06/05/2024) | UFRGS, Planet/Skysat com FABDEM | 5.187 (24.967) | 441 (1.989) | 456 (1.791) |
| `emsr720` (04 a 15/05/2024) | Copernicus EMS, vale do Taquari | 37 (246) | | |
| `gfm_2017_06` | GFM, 30/05 a 11/06/2017 | 530 (8.386) | 97 (1.088) | 56 (1.026) |
| `gfm_2020_07` | GFM, 08 a 13/07/2020 | 179 (8.373) | 134 (1.085) | 91 (1.026) |
| `gfm_2023_09` | GFM, 07 a 14/09/2023 | 675 (7.379) | 73 (1.014) | 18 (873) |
| `gfm_2024_05` | GFM, 04 a 11/05/2024 | 799 (8.129) | 133 (1.074) | 130 (1.027) |
| `gfm_2025_06` | GFM, 21 a 23/06/2025 | 525 (5.955) | 12 (699) | 13 (888) |
| `gfm_2026_07` | GFM, 25/07 a 01/08/2026 | 440 (12.143) | 113 (1.081) | 58 (971) |
| `gfm_bahia_2021_12` | GFM, 09/12/2021 a 09/01/2022 | | | 83 (2.803) |

Como os eventos foram escolhidos:

- Cheias do GFM: mais de 150 mm em 10 dias na bacia (ERA5) e fora de outubro a março. Nesses meses o radar toma arroz
  irrigado por enchente: em 17/10/2020 ele marca 279 km² inundados com 0 mm de chuva em 10 dias.
- Fora do RS: na Zona da Mata de MG (fev/2026) o GFM vê só cerca de 1 km² inundado, por causa dos vales estreitos e das
  cidades. No extremo sul da Bahia vê 83 km².
- "Observado" no Sentinel-2 é o pixel sem nuvem, sombra ou borda. Ficam sem dado 471 km² de água que a imagem mostra e a
  UFRGS não mapeou (açudes, arroz, rios estreitos).

O que os rótulos dizem um do outro (onde os dois observaram):

- No vale do Taquari, contra o CEMS (imagem de alta resolução): a Planet/Skysat acha 89% da cheia (IoU 0,67) e a
  Sentinel-2 acha 59% (IoU 0,48). A imagem é de dias depois do pico no Taquari: o "seco" dela ali não é confiável.
- O GFM quase não inventa cheia (99% do que marca em maio/2024 está na mancha Sentinel-2), mas acha só metade dela.

Tempo: 14 a 178 s por etapa, com pico de 4,6 GB de RAM. Para refazer: `divisao` e `agua` primeiro, depois os eventos
(até cinco ao mesmo tempo) e `conferir` no fim:

```powershell
.\.venv\Scripts\python.exe pipeline/labels_cheias.py divisao   # e as outras etapas, listadas no começo do script
```

### Fase 3 - Retreino e validação (29/12/2026)

| Critério | Resultado |
| --- | --- |
| Teste reservado com mais de 200 km² observados | 394,6 km² (Guaíba, Porto Alegre, Canoas e Eldorado do Sul) |
| U-Net + física supera o HAND <= 5 m por 0,02 de IoU ou mais | 0,670 contra 0,462: +0,208 (intervalo de 95%: 0,106 a 0,312) |
| Números em `docs/model.md` e `docs/validacao.md` | sim, com o resultado por município e as falhas |
| ONNX opset 17 conferido, suscetibilidade em `out/susc30/` | erro de 3e-6; `susc.tif`, 1 byte por pixel |
| Testes | 96 no pipeline (40 novos) e 16 no site |

O teste reservado foi medido três vezes, porque a física foi revista a pedido do Bryam depois da primeira: 0,647, 0,589 e
0,670. Ele já não é um teste às cegas (detalhes em `docs/validacao.md`).

**O que a revisão mudou na física** (`startreco/physics30.py` e `startreco/vazao30.py`):

1. *Só o chão.* O ANADEM tira a vegetação, mas conta prédio como terreno. A física usa o relevo menos 0,6 da altura média
   das construções (Google Open Buildings 2.5D). O fator saiu dos pontos cotados da prefeitura na metade sul de Porto
   Alegre; na metade norte, que não entrou na escolha, o erro mediano caiu de +2,22 m para +0,09 m.
2. *A água é calculada dia a dia.* Antes valia o total de 5 dias. Agora cada dia parte do estado do anterior: o solo enche,
   evapora e escorre; a encosta entrega a água com atraso, maior no plano; o rio leva a água de trecho em trecho, da
   nascente à foz.
3. *A chuva da nascente alaga rio abaixo.* A onda anda a 3,5 km/h, medida entre postos do mesmo rio: 2,0 dias de Rio Pardo ao
   Guaíba, 2,7 de Muçum e 1,0 de Campo Bom.
4. *Onde o rio é plano ou tem curvas a água sobe mais.* A água fora da calha anda com a raiz da inclinação, medida ao longo do
   rio. Onde anda devagar, ela se acumula.
5. *Só alaga o que passa da cheia comum* (a mediana dos máximos de cada ano, 1996 a 2025). Até ela a água cabe na calha.
6. *O Guaíba tem nível próprio*, com a água que chega no dia e a que a Lagoa dos Patos segura por uns 5 dias. A curva vem da
   régua, com as vazões medidas rio acima.

A mesma chuva em prazos diferentes, igual em toda a bacia, a partir do solo e dos rios de um 30 de abril comum. Área alagada
em km² no treino e na validação (81.024 km²), por dia:

| Chuva | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 200 mm em 2 dias | 31 | 853 | 1.551 | 2.393 | 2.538 | 2.371 | 1.949 | 1.359 | 578 | 148 |
| 200 mm em 5 dias | 0 | 0 | 16 | 273 | 873 | 1.781 | 1.987 | 1.825 | 1.502 | 942 |
| 200 mm em 10 dias | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 82 |

O alarme com pouca chuva da primeira versão acabou: na quinzena de 1 a 15/02/2025, sem cheia, ela marcava cerca de 660 km², e
agora marca 0.

Decisões:

- Rótulo: só a Sentinel-2 (decisão do Bryam em 29/12). A Planet/Skysat, o CEMS e o GFM só tiram pixels em dúvida da perda.
- Relevo: fica o ANADEM, sem os prédios. Com a física nova ele empata com o FABDEM em Porto Alegre (0,796 e 0,795) e ganha em
  Canoas e na validação.
- U-Net de base 16, que empatou com a de base 32.
- A chuva dos anos de calibração é a do NASA POWER (0,5°). A do INPE (MERGE, 0,1°, CC BY 4.0) foi testada em 29/12 e não
  compensou: empata nos rios (KGE 0,761 contra 0,757), melhora os picos do Taquari e do Guaíba e piora a mancha na validação
  (IoU 0,630 contra 0,679). A média das duas melhora os rios (0,788) e empata na mancha (0,671). Tabela em `docs/validacao.md`.
  Para repetir com outra chuva: um `chuva.npz` em outra pasta, `vazao_30m.py --out` e `--param`, e `validate_30m.py --vazao`.

| Etapa | Tempo | Pico de RAM |
| --- | --- | --- |
| `data_static_30m.py predios` | 346 s | 2,7 GB |
| `dataset_30m.py` | 99 s | 11,4 GB |
| `physics_30m.py` | 99 s | 12,9 GB |
| `train.py` (16 épocas, GPU) | 7,8 min | |
| `vazao_30m.py`: `calibrar`; as outras etapas | 47 s; até 10 s cada | 1,4 GB |
| `validate_30m.py`: `susc`, `calibrar`, `testar`, `eventos`, `relevos`; `faixas` | 13 a 43 s cada; 6 s | 6,7 GB |

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py pipeline/data_static_30m.py predios
& $py pipeline/dataset_30m.py
& $py pipeline/physics_30m.py
& $py pipeline/train.py --data out/dataset30 --out out/model30 --device cuda --amp --binary --pos-weight 3 --select iou --epochs 16 --patience 99 --version unet30-v1
& $py pipeline/vazao_30m.py chuva      # depois postos, onda, regua, calibrar, conferir, comum e exemplo
& $py pipeline/validate_30m.py susc    # depois calibrar, testar, eventos, relevos e faixas
```

As etapas `onda`, `regua` e `calibrar` só mostram os valores; quem escolhe grava em `PARAM` e `LAGO_NIVEL`, no `vazao30.py`.

**Para outras regiões do Brasil.** Relevo, solo, cobertura, chuva, evaporação e altura das construções cobrem o país (o Open
Buildings foi conferido em 16 capitais). Os postos da ANA também, mas são poucos em algumas bacias. Cada região grande precisa
da própria calibração, e um lago ou reservatório precisa da própria régua. Os pontos cotados e a mancha da UFRGS só existem
aqui.

### Fase 4 - Pacotes de área e motor do Prever (29/12/2026)

| Critério | Resultado |
| --- | --- |
| 10 dias em menos de 1 s no navegador | 0,10 a 0,19 s nos 6 blocos de Porto Alegre e nos 2 de Lajeado (Chromium, no Web Worker, sem contar o download); 0,44 a 0,82 s com o processador 4 vezes mais lento |
| Pacote de cada área com menos de ~1,5 MB | no máximo 1,33 MB; metade das áreas tem menos de 0,2 MB; mais 5 a 83 KB dos níveis do dia |
| Python e JavaScript com 99,9% dos pixels na mesma classe | 100% nos 8 blocos (21 milhões de pixels, 30/04 a 09/05/2024) |
| Testes | 123 no pipeline (27 novos) e 20 no site (4 novos) |

O que existe agora:

- `export_areas.py` e `startreco/areas30.py`: a bacia cortada em 1.697 ladrilhos de 256 × 256 pixels, 44 MB no total, e o `areas.json` com
  os 248 municípios com pelo menos 10% da área na bacia. Cidade de até 15 km tem um quadro só (45 delas); as outras têm vários.
  São 1.101 quadros de 512 × 512 pixels.
- `previsao_30m.py`: a previsão do dia em 21 s, com a chuva do Open-Meteo e as medidas da ANA (7 postos de vazão e 2 réguas do Guaíba). Sai o nível da
  água de cada um dos 15.512 trechos nos próximos 10 dias.
- `web/src/motor/`: `fisica.js` (as contas), `worker.js` (o Web Worker) e `index.js` (a função que a página chama).

Formatos em `docs/manifest.md`. Medidas em `docs/validacao.md`.

**O que mudou em relação ao plano:**

1. *O navegador recebe o nível da água por trecho, não a chuva.* O nível de um trecho depende dos que estão rio abaixo, que podem estar fora
   do bloco, e o balanço diário da bacia inteira não cabe no navegador.
2. *Ladrilhos no lugar de um pacote por bloco.* Cada quadro é montado com 9 a 16 ladrilhos e pode ficar em qualquer lugar. Cidades
   vizinhas dividem os mesmos arquivos, e nada é gravado duas vezes.
3. *Nada fica guardado de um dia para o outro.* Cada previsão refaz os 92 dias anteriores, o máximo que o Open-Meteo dá. Nas cheias o
   resultado fica entre 0,986 e 1,004 vezes o da conta contínua, e no Guaíba a diferença é de até 7 cm. Se o Actions falhar um dia, o
   seguinte não herda o erro.
4. *A conta é corrigida todo dia pelas réguas.* No fim de cada dia medido, a água guardada na bacia de cada posto é ajustada pela razão entre
   a vazão medida e a calculada, e o dia seguinte parte daí. Entram os últimos 20 dias de medida (15 já dão o mesmo resultado). É por aí
   que entram o erro da chuva, as barragens e as comportas.

Decisões:

- A chuva do Open-Meteo entra sem correção. Ela é 14% maior que a do NASA POWER na média de 2023 a 2025, mas o maior valor de cada ano é só
  4% maior, e corrigir pela média ou pelos percentis piorou os rios.
- A cheia comum, o fator (1,0) e o limiar (0,04) foram refeitos com a régua. `vazao_30m.py comum --sem-regua` refaz a conta da Fase 3.
- O pacote não leva a barreira onde a U-Net fica abaixo do limiar, porque ali o modelo nunca marca. Se o limiar mudar, os ladrilhos têm de ser
  exportados de novo; o `export_areas.py municipios` confere.
- Medida de régua acima de 1,5 vez a maior já registrada no posto é tratada como defeito do sensor.
- A régua do Guaíba usada na calibração (87450005) não transmite. A previsão usa a do Cais Mauá (87450004), que marca uns 15 cm a mais, e
  cobre as falhas com a do Gasômetro (87450020), uns 40 cm a menos. A diferença foi medida em poucos dias em comum.
- O teste de velocidade do motor roda antes dos testes de mapa: o Playwright desenha os mapas por software e ocupa todos os núcleos.

| Etapa | Tempo | Pico de RAM |
| --- | --- | --- |
| `vazao_30m.py correcao` | 78 s | |
| `export_areas.py ladrilhos` | 25 s | 5,4 GB |
| `export_areas.py`: `municipios`, `motor`, `conferir`, `pacote`, `exemplo` | 1 a 6 s cada | 0,5 GB |
| `previsao_30m.py` | 21 s | |

```powershell
& $py pipeline/vazao_30m.py comum           # agora com a régua; depois validate_30m.py calibrar
& $py pipeline/export_areas.py ladrilhos    # depois municipios, motor, conferir, pacote e exemplo
& $py pipeline/previsao_30m.py
```

**Publicação** (aprovada pelo Bryam em 29/12). O workflow `previsao30` faz a previsão a cada 3 horas (até 30/12, uma vez por dia) e a guarda na Release
`previsao30-latest`. O `pages` copia para o site os pacotes (`areas30/`) e os níveis do dia (`previsao30/`). Os dois dependem da Release
`areas30-v1`, com `areas30.tar.gz` (44 MB) e `motor30.npz` (12 MB), que o `export_areas.py pacote` monta em `out/release30` e que é enviada à
mão. Sem ela, o `previsao30` só avisa e o site sai como antes. Passo a passo em `docs/operacao.md`.

### Fase 5 - Novo fluxo do site (30/12/2026)

Brasil > estado > cidade, com o mapa travado > Prever > resultado de 10 dias na cidade inteira. Nasceu em `web/prever.html` e virou a página inicial
na Fase 6. O botão Prever saiu logo depois: ver "A cidade abre direto no mapa", abaixo.

| Critério de pronto | Medida |
| --- | --- |
| O fluxo inteiro no computador e no celular | `web/e2e/prever.spec.js`: 14 testes em cada um, pelo mapa, pelas listas e pelo teclado |
| Numa cidade pequena e em Porto Alegre | conferido com os dados de verdade em Campo Bom, Lajeado, Porto Alegre, Viamão, Cachoeira do Sul e São Gabriel (a maior) |
| Tempo do toque até o mapa | tabela abaixo: de 1 a 7 s, conforme a cidade |
| Cores das cidades iguais ao resultado | 24 cidades, da maior à menor área prevista: o mesmo dia nas 24 e os mesmos km² em 22; nas outras 2, até 0,01 km² de diferença, no arredondamento |
| O Bryam aprovar a tela | aprovada em 29/12, com dois pedidos: as cores pela previsão de 30 m e a cidade inteira no lugar dos blocos |

| Cidade | Quadros | Baixa | Um núcleo do PC, rede de 9 Mbit/s | O mesmo, sem limite de rede |
| --- | --- | --- | --- | --- |
| Campo Bom | 1 | 0,5 MB | 1,2 s | 0,8 s |
| Porto Alegre | 9 | 3,5 MB | 4,0 s | 2,3 s |
| Cachoeira do Sul | 42 | 6,5 MB | 6,7 s | 4,9 s |

Com a cheia de maio de 2024. O navegador inteiro ficou preso a um núcleo, porque o freio de processador do Chrome não alcança o Web Worker: a
medida anterior desta fase (0,8 a 0,9 s "com o processador 4 vezes mais lento") era otimista. Falta medir num celular simples de verdade.

O que existe agora, em `web/src/prever/`:

- `estado.js`: o caminho fica no endereço (`#/RS/4314902` é Porto Alegre). Tudo se redesenha a partir dele, então o voltar do
  navegador, o F5 e um link compartilhado caem no mesmo lugar.
- `mapa.js`: o mapa fica travado até o resultado. Depois, zoom e arraste ficam livres até 6% além do que cabe na tela. Tocar num ponto do
  resultado diz por escrito a faixa dele.
- `areas.js`: limites do IBGE, os quadros que cobrem a cidade e a máscara do município. Os km² e as porcentagens só contam o município escolhido.
- `calculo.js`: calcula os quadros em separado, em até 4 Web Workers, e cola tudo num mapa só.
- `camada.js`: desenha a previsão com a placa de vídeo. Vermelho e laranja têm contorno, o amarelo é riscado e a parte sem previsão fica
  em cinza riscado. Os 10 dias vão juntos: trocar de dia não refaz a imagem.
- `linha-do-tempo.js` e `resumo.js`: botões de dia com a barrinha de cada faixa, Reproduzir, dia com mais área em risco e avisos.
- `web/src/ibge.js`: o que o `navegar.js` já tinha do IBGE, agora comum às duas páginas.

Quando algo falha: sem o IBGE, as listas e a previsão continuam, sem o contorno da cidade; o motor tenta três vezes cada arquivo, e depois a
página explica e deixa tentar de novo; previsão de outro dia ou sem as réguas da ANA aparece com aviso.

**A cidade é uma só, sem blocos.** O plano pedia blocos numerados de ~15 km nas cidades grandes. Na tela eles atrapalhavam: a pessoa tinha de
adivinhar o bloco e nunca via a cidade toda. Por decisão do Bryam (29/12), quem usa escolhe a cidade; os quadros continuam, mas só no cálculo.

- Os quadros cobrem o contorno todo do IBGE, também onde a lista do `areas.json` pula um pedaço com menos de 1 km². São 4 na maioria das
  cidades e até 56 (São Gabriel). Os que não têm nada do município não são calculados.
- O mapa da cidade tem no máximo 3.636 pixels de lado, dentro do que os celulares aceitam numa imagem.
- Fora do município nada é pintado. O que é do município e fica fora da bacia aparece em cinza riscado, com legenda, e não entra nas
  porcentagens.
- Links antigos com o bloco (`/b3`) ou com `/previsao` abrem a cidade.

**As cores vêm da previsão de 30 m, não da nacional.** O plano pedia colorir estados e cidades com a previsão nacional (0,9 km). Na comparação de 29/12, com
as duas previsões do site para os mesmos 10 dias, ela marcou ameaça em 2,2% da área das 248 cidades, na média, e a de 30 m em nenhuma:

| Cidade | Nacional | 30 m |
| --- | --- | --- |
| Nova Santa Rita | 34,2% | 0 |
| Canoas | 21,0% | 0 |
| Porto Alegre | 13,4% | 0 |

A pessoa veria a cidade em alerta e, ao entrar, um mapa vazio. Por decisão do Bryam (29/12), a cor sai da própria previsão de 30 m:

- `pipeline/cidades_30m.py`, um passo novo do `previsao30`, faz a conta do navegador nas 248 cidades e grava `cidades30.json`: o pior dia de cada
  cidade e os km² de cada faixa. Leva 5 s no PC num dia sem cheia e 30 s com a cheia de maio de 2024 (11 kB).
- Três tons de vermelho, pelos km² de alagamento previsto no pior dos 10 dias: até 1, de 1 a 10 e mais de 10. Na cheia de maio seriam 83, 72 e 59
  cidades. Os tons se distinguem entre si e do azul também na simulação de daltonismo. Azul é nada previsto; cinza, em breve.
- O estado leva a cor da cidade mais atingida. A lista de cidades diz o mesmo por escrito, com os km², e a tela da cidade também, enquanto o mapa é montado.
- Se o resumo falhar, a previsão sai do mesmo jeito e o mapa fica sem as cores. Previsão com mais de um dia de atraso também não colore.

**A previsão muda em poucas horas.** Em 29/12, às 18h07, a chuva prevista pelo Open-Meteo levava um rio de 6.600 km² de bacia a 6 m acima da
cheia comum. Às 21h36, com a chuva atualizada, nenhum trecho passava de 50 cm. Não é defeito: rodar de novo no PC às 21h42 deu exatamente os
mesmos níveis do GitHub. A página avisa que o mapa muda junto com a chuva.

### Fase 6 - Testes e publicação (30/12/2026)

| Critério de pronto | Situação |
| --- | --- |
| Testes do pipeline: grade de 30 m, rótulos, exportação e paridade da física | 131 passam: `test_static30.py`, `test_labels_cheias.py`, `test_areas30.py`, `test_motor_js.py` e os demais |
| Testes do site no computador e no celular, com todos os estados do fluxo, o Voltar e o endereço | 54 passam; no `prever.spec.js` são 17 em cada aparelho |
| Página nova no Lighthouse | acessibilidade 100 na página inicial, no resultado e na nacional; desempenho no celular simulado: 79, 80 e 90 |
| Fluxo novo na página inicial | no ar desde 30/12; o caminho inteiro foi refeito no site publicado, no computador e no celular simulado, sem erro |
| Tudo verde na `main` | `tests`, `web-tests` e `pages` passaram no merge do PR 7 (`5800048`) |

O que mudou nos endereços:

| Endereço | Página |
| --- | --- |
| `/` | previsão por cidade a 30 m (`index.html`) |
| `/nacional.html` | a página inicial antiga: previsão nacional, linha do tempo de 16 dias |
| `/navegar.html` | previsão nacional por estado, região e cidade, resumo de 10 dias |
| `/prever.html` | só leva para `/`, com o caminho que vem depois do `#`: os links já compartilhados continuam valendo |

- As duas páginas nacionais avisam que, na região do Guaíba, vale a previsão por cidade, porque as duas podem discordar.
- O Lighthouse usa os arquivos de Campo Bom dos testes (`npm run lighthouse:site`), para examinar também a tela de resultado. O `?tela=resultado` no
  endereço não muda nada na página: sem ele, o Lighthouse junta as duas telas e fica com a melhor nota.
- O `previsao30` passou a rodar a cada 3 horas (decisão do Bryam em 30/12). Os outros workflows de produção não mudaram. No `web-tests`, o resumo
  passou a dizer de qual página é cada nota.

**Primeira previsão no ar (30/12, 09h20).** O `previsao30` levou cerca de 1 min 10 s, 22 s deles no resumo por cidade. A ANA respondeu para o GitHub: 6 dos 7
postos de vazão e a régua do Cais Mauá, até o dia anterior. Havia alagamento previsto em 8 das 248 cidades, na região do Vacacaí e do Jacuí; em São
Gabriel, 10,9 km² em 31/12. Resumo e página deram o mesmo dia nas 8 e os mesmos km² em 7; na outra, a diferença é de arredondamento. O Open-Meteo
somava 163 mm em São Gabriel de 25 a 30/12, 104 deles nos dois últimos dias. O Vacacaí não tem posto próprio entre os usados: quem corrige a conta
dele é a régua do Jacuí em Passo São Lourenço, que mede também a água de outros rios. Falta comparar a previsão com o que aconteceu.

### A cidade abre direto no mapa (30/12/2026)

O botão Prever saiu, por decisão do Bryam: a previsão já vem pronta do GitHub, e a cor da cidade já mostrava o resultado antes do botão. Agora tocar na
cidade monta o mapa dos 10 dias, e o Voltar resolve um toque errado.

- Os níveis do endereço são três: Brasil, estado e cidade. Links antigos, com `/previsao` ou com o bloco, abrem a cidade.
- Se um arquivo não chega, a tela explica e mostra Tentar de novo.
- Quem passa pelas cidades com as setas do teclado confirma com Enter ou com o botão "Ver o mapa de …". Sem isso, a primeira seta já abriria uma cidade.
- **Cidade sem nada previsto abre sem baixar o relevo.** O `cidades30.json` ganhou a lista `limpas`: cidades sem nada previsto que ficam inteiras na
  bacia. Em 30/12 eram 202 das 248. Porto Alegre deixou de baixar 3,5 MB e abriu em 0,3 s no PC, contra 1,3 s antes. As que têm um pedaço fora da bacia
  continuam pelo cálculo, porque é ele que marca esse pedaço. Se o resumo é de outra previsão ou de outra versão, a página calcula.

### Segunda região: a bacia do rio Chopim, com Francisco Beltrão (30/12/2026)

Escolha do Bryam: o rio Marrecas, que passa por Francisco Beltrão. A região é a bacia inteira do Chopim (7.479 km², com um pedaço em SC;
as 20 cidades são do PR), para contar toda a água que chega. O passo a passo, o que mudou e os limites estão em `docs/regioes.md`.

- O pipeline inteiro aceita `--regiao`. O que muda de uma bacia para outra fica em `pipeline/startreco/regioes.py`; o limite e os rios vêm da ANA.
- Rios: KGE de 0,73 em Francisco Beltrão nos anos que não entraram no ajuste. Com as réguas, 0,82 para o dia seguinte, na média dos postos.
- Mapa: na cheia de outubro de 2022, o vermelho cobre 65% das áreas de risco do Serviço Geológico em Beltrão; com o laranja, 82%; com o amarelo, 92%.
- **Córregos a partir de 0,5 km²** entram numa camada à parte, no máximo em laranja (decisão do Bryam em 30/12). O Guaíba ainda só tem os rios, de 10 km²
  ou mais.
- Pacotes: 178 ladrilhos, 12,6 MB. A previsão de 30/12 saiu com 4 postos transmitindo e nada previsto nos 10 dias.
- O Guaíba não mudou: cheia comum, cheias de estudo e motor iguais aos que estão no ar.
- **O túnel de contenção de Beltrão não entra na conta.** O mapa mostra a cidade sem ele, e a página dela diz isso.

### Várias regiões no site (30/12/2026)

Decisões do Bryam: separar os arquivos por região e guardar os pacotes de relevo num repositório por região do Brasil. O primeiro é o
[startreco-sul](https://github.com/mentive-solutions/startreco-sul), com o Chopim. O Guaíba continua neste repositório por enquanto, nos mesmos endereços.

- **O site não conhece nenhuma região pelo nome.** A lista `web/public/regioes.json` diz onde estão os pacotes e a previsão de cada uma, e serve também às
  rotinas. Região nova é uma entrada nela.
- **Cada um baixa só o que abre.** Na tela do Brasil vem o resumo de cada região, de poucos kB; a lista de cidades, só a do estado aberto; o relevo, só o
  da cidade.
- **Uma região não derruba a outra.** Cada uma é uma tarefa do `previsao30`. A que falha mantém no site a última previsão, e a página diz qual está
  atrasada.
- **Cidade na divisa de duas bacias** vira um mapa só, com a previsão das duas. Ainda não há nenhuma: o teste usa uma inventada.
- A página de Francisco Beltrão avisa que o túnel não entra na conta.
- Falta guardar a chuva passada, antes da terceira região: ver o item 3 da próxima tabela.

### Quanto a U-Net acrescenta (30/12/2026)

Pouco, em tudo o que foi medido. Os números são de IoU, de `docs/validacao.md` e da tabela da validação nacional, acima.

| Onde | Com a U-Net | Só a física |
| --- | --- | --- |
| Guaíba, validação (Sinos e Gravataí), onde o limiar foi escolhido | 0,684 | 0,647 |
| Guaíba, teste | 0,670 | 0,667 |
| Guaíba, teste, só na cidade | 0,684 | 0,708 |
| Guaíba, teste, com a régua | 0,699 | 0,694 |
| Nacional, Taquari | 0,371 com o limiar em uso; 0,400 com o melhor | 0,390 |
| Francisco Beltrão | apagaria 90% da área que alaga | em uso |

Ela aprendeu onde a água costuma chegar, e isso a física já tira do relevo. O que faz é cortar alarme falso (precisão de 0,801 contra 0,777) e, junto, um
pouco de cheia de verdade (acerto de 0,804 contra 0,826). Região nova fica sem ela. Tirá-la do Guaíba depende de medir antes o mapa sem ela, com as faixas.

### Quanto pesa o Brasil inteiro (30/12/2026)

Contas a partir do que a região do Guaíba (86.535 km², 1% do país) ocupa hoje. São estimativas: o tamanho por km² muda com o relevo e com os córregos. No
Chopim, com vales encaixados e córregos, cada km² ocupa 3,3 vezes o do Guaíba.

| O quê | Hoje, no Guaíba | Brasil inteiro | Limite | Cabe? |
| --- | --- | --- | --- | --- |
| O que cada pessoa baixa por cidade | metade das cidades até 0,4 MB; a maior, 8 MB | igual: só vem a cidade aberta | | sim |
| Cálculo no aparelho | por cidade | igual | | sim |
| Lista de cidades (`areas.json`) | 14 kB comprimido | cerca de 0,3 MB em toda visita | | melhor um arquivo por região |
| Pacotes do relevo | 44 MB | de 4 a 14 GB | 1 GB por site no GitHub Pages | não: um repositório por região do Brasil, e mais de um nas maiores |
| Visitas | poucas | uns 125 mil mapas calculados por mês | 100 GB por mês no GitHub Pages | aperta numa cheia grande |
| Rodada da previsão no GitHub | cerca de 1 min | cerca de 1 min por região, várias ao mesmo tempo | grátis em repositório público | sim |
| Chuva (Open-Meteo, uso gratuito) | cerca de 400 consultas por rodada | cerca de 21 mil por rodada | 10 mil por dia | não, do jeito de hoje |

O que muda antes de crescer, sem pagar nada:

1. **Arquivos por região.** Feito em 30/12, com a segunda região.
2. **Pacotes fora do site principal.** Começou em 30/12, com o `startreco-sul`. Estimativa por região do Brasil, do tamanho por km² do Guaíba ao do Chopim:
   Sul, 0,3 a 0,9 GB; Sudeste, 0,4 a 1,5; Nordeste, 0,7 a 2,4; Centro-Oeste, 0,8 a 2,5; Norte, 1,8 a 6. Onde um repositório encher, abre-se outro.
3. **Chuva passada guardada.** Hoje cada rodada baixa de novo 102 dias por ponto, e isso conta como umas 7 consultas. Guardando o que já passou e
   pedindo só os dias novos, cada ponto conta como uma: cerca de 2.900 por rodada no país, ou 3 rodadas por dia dentro do limite.

O que continua lento é preparar cada região no PC: uns 5 GB de dados intermediários e uma calibração própria, uma região por vez.

### Fontes a 30 m e licenças

O que o projeto publica (decisão do Bryam em 29/12): nada com uso comercial, para ninguém cobrar por algo que pode salvar
vidas e bens. Código sob PolyForm Noncommercial 1.0.0 (`LICENSE`); pacotes de área, previsões e modelos sob CC BY-NC-SA 4.0
(`LICENCA-DADOS.md` e o `FONTES.txt` do `areas30.tar.gz`). Abaixo, o que ele usa.

| Dado | Fonte | Licença |
| --- | --- | --- |
| Relevo | ANADEM v1.0 (UFRGS e ANA, doi 10.5069/G9736P4G), terreno sem o viés da vegetação, EGM2008 | CC BY 4.0: os derivados podem ser publicados com atribuição |
| Relevo de reserva | Copernicus DEM GLO-30, só onde falta ANADEM (o mar, 8,3% da grade; na bacia não falta nada) | uso livre com atribuição |
| Cobertura | ESA WorldCover 2021 v200 (10 m), fração exata por pixel | CC BY 4.0 |
| Solo | ISRIC SoilGrids 2.0, 250 m, média de 0 a 30 cm; água e cidade com o vizinho mais próximo (16% da janela) | CC BY 4.0 |
| Limite da bacia | SEMA-RS, camada `rhguaiba_bacia` da base da UFRGS (Zenodo 14617475, v1.4) | CC BY 4.0 |
| Rios que guiam o fluxo na planície | ANA, Base Hidrográfica Ottocodificada (BHO 6) | o catálogo da ANA diz "O acesso ao dado é livre", sem licença com nome; citar a ANA |
| Sub-bacias da divisão | IBGE e ANA, Divisão Hidrográfica Nacional, nível micro | sem licença com nome no serviço; citar IBGE e ANA |
| Manchas de maio/2024 | UFRGS, Zenodo 14617475, v1.4 | CC BY 4.0 |
| Nuvem e sombra em maio/2024 | Copernicus Sentinel-2 L2A (AWS Open Data) | uso livre com atribuição |
| Vale do Taquari em maio/2024 | Copernicus EMS Rapid Mapping, EMSR720 | uso livre com citação |
| Outras cheias e Bahia | Copernicus EMS, Global Flood Monitoring (GFM), catálogo STAC da EODC, sem login | "freely and fully open access", inclusive comercial, com citação: "Contains modified Copernicus Emergency Management Service information [ano]" |
| Água permanente | JRC Global Surface Water v1.4, 1984-2021, ocorrência acima de 75% | uso livre com citação (Pekel et al. 2016) |
| Chuva diária de 1995 a 2025 | NASA POWER, pontos de 0,5° | uso livre; a NASA pede a citação do projeto POWER |
| Vazão e nível dos rios | ANA, Hidroweb (7 postos de vazão e as réguas 87450005 e 87450000 em Porto Alegre) | dado público, sem licença com nome; citar a ANA |
| Vazão e nível em tempo real | ANA, telemetria (os 7 postos de vazão e as réguas 87450004 e 87450020), sem login | dado público, sem licença com nome; citar a ANA |
| Chuva prevista e dos últimos 92 dias | Open-Meteo, pontos de 0,5° | CC BY 4.0; uso gratuito só não comercial |
| Limites dos municípios | IBGE, malhas e localidades (API v1 e v3) | dado público; citar o IBGE |
| Altura das construções | Google Open Buildings 2.5D Temporal v1, 30/06/2022 | CC BY 4.0 |
| Pontos cotados de Porto Alegre (2010) | Prefeitura de Porto Alegre | sem licença com nome: usados só para conferir o relevo, nada derivado é publicado |

O FABDEM V1-2 (Universidade de Bristol, CC BY-NC-SA 4.0) foi usado só na comparação de relevos da Fase 3. Nada derivado
dele é publicado.

### Cuidados para as próximas fases

- Mexeu numa etapa do pipeline? Rodar também com `--regiao chopim`, e conferir que o Guaíba sai igual.
- O GitHub atrasa os horários marcados: de 26 a 29/12 o `forecast` saiu de 6,6 a 10,9 horas depois da hora. Por isso o `previsao30` roda a cada 3
  horas. Com 60 dias sem atividade no repositório, os horários são desligados. Detalhes em `docs/operacao.md`.
- O workflow `forecast` usa a Release `model-*` mais recente. O modelo de 30 m precisa de outro prefixo de tag,
  senão entra na previsão nacional.
- Quem mudar uma conta do mapa em `areas30.py` ou `physics30.py` muda também o `web/src/motor/fisica.js`: o `test_motor_js.py` compara os
  dois. Depois, rodar `export_areas.py exemplo`, que refaz o exemplo do teste do site.
- Os níveis do dia e os ladrilhos só combinam com a mesma `versao`, que muda quando os trechos mudam. O motor avisa se forem diferentes.
- O `cidades_30m.py` usa a malha municipal do IBGE guardada no cache do GitHub (`malha30-<região>-v1`). Se um limite mudar, trocar o nome do cache.
- O erro da previsão de chuva não foi medido: as medidas da correção pela régua usam a chuva que de fato caiu.
- Mapa do resultado (decisão do Bryam em 29/12): três faixas, de `physics30.faixas`. O vermelho é a previsão; o laranja e
  o amarelo são só alerta, por fora dela. Medidas em `docs/validacao.md`.

  | Faixa | Regra | Texto da legenda |
  | --- | --- | --- |
  | Vermelho | previsão do modelo, mais as ilhas secas de até 100 pixels e o chão a até 60 m dela que está na altura da água ou abaixo | alagamento previsto |
  | Laranja | até 200 m da previsão e até 1,5 m acima da água | pode alagar, chance alta |
  | Amarelo | até 500 m da previsão e até 5 m acima da água | pode alagar, chance baixa: fique de olho |

  O mapa não pode depender só da cor: amarelo listrado, contorno e legenda por escrito. Sem alagamento previsto não há faixa.
- O aviso de previsão provisória tem de continuar dizendo que as cheias extremas e o centro de Porto Alegre são subestimados, que o
  alagamento de rua por drenagem não é calculado e que diques, muros e bombas podem mudar o resultado.
- Na versão nacional, `physics.volume_by_reach` usa o escoamento médio dos pixels de rio do próprio trecho, não o da bacia a
  montante, e `validate.py` escolhe a melhor fração no mesmo evento em que mede. A versão de 30 m já corrige os dois.
- Na base da UFRGS, a mancha Planet/Skysat (`rhguaiba_planet-skysat_inundacao_obs_20240506`) foi gerada com cotas do
  FABDEM: não é observação pura e não serve para comparar ANADEM com FABDEM. O rótulo principal é a mancha
  Sentinel-2 validada (06/05/2024, e 08/05/2024 em Sinos e Gravataí).
- O "seco" do GFM também não é confiável dentro da várzea: usar as cheias dele como positivos.
- O teste da Bahia é pequeno (83 km²) e a U-Net vai precisar das camadas estáticas de 30 m de `GRID_BAHIA`.
- `validation_data.py` (validação nacional) junta os deslizamentos do EMSR720 à mancha de inundação: 4,3 km² contra
  36,5 km² de cheia. O `labels_cheias.py` já separa.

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
- [`areas30-v1`](https://github.com/mentive-solutions/startreco/releases/tag/areas30-v1)
- [`previsao30-latest`](https://github.com/mentive-solutions/startreco/releases/tag/previsao30-latest)
