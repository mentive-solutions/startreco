# Estado técnico do StarTreco (29/12/2026)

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
| 0. Ambiente | critério cumprido em 29/12/2026 (PR 1, na `main`) |
| 1. Dados estáticos a 30 m da RH Guaíba | critério cumprido em 29/12/2026 (PR 2, na `main`) |
| 2. Rótulos de cheia | critério cumprido em 29/12/2026 (PR 3, na `main`) |
| 3. Retreino e validação | critério cumprido em 29/12/2026 (branch `fase3-treino`) |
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
| Testes | 94 no pipeline (38 novos) e 16 no site |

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
| `validate_30m.py`: `susc`, `calibrar`, `testar`, `eventos`, `relevos` | 13 a 43 s cada | 6,7 GB |

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py pipeline/data_static_30m.py predios
& $py pipeline/dataset_30m.py
& $py pipeline/physics_30m.py
& $py pipeline/train.py --data out/dataset30 --out out/model30 --device cuda --amp --binary --pos-weight 3 --select iou --epochs 16 --patience 99 --version unet30-v1
& $py pipeline/vazao_30m.py chuva      # depois postos, onda, regua, calibrar, conferir, comum e exemplo
& $py pipeline/validate_30m.py susc    # depois calibrar, testar, eventos e relevos
```

As etapas `onda`, `regua` e `calibrar` só mostram os valores; quem escolhe grava em `PARAM` e `LAGO_NIVEL`, no `vazao30.py`.

**Para outras regiões do Brasil.** Relevo, solo, cobertura, chuva, evaporação e altura das construções cobrem o país (o Open
Buildings foi conferido em 16 capitais). Os postos da ANA também, mas são poucos em algumas bacias. Cada região grande precisa
da própria calibração, e um lago ou reservatório precisa da própria régua. Os pontos cotados e a mancha da UFRGS só existem
aqui.

### Fontes a 30 m e licenças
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
| Altura das construções | Google Open Buildings 2.5D Temporal v1, 30/06/2022 | CC BY 4.0 |
| Pontos cotados de Porto Alegre (2010) | Prefeitura de Porto Alegre | sem licença com nome: usados só para conferir o relevo, nada derivado é publicado |

O FABDEM V1-2 (Universidade de Bristol, CC BY-NC-SA 4.0) foi usado só na comparação de relevos da Fase 3. Nada derivado
dele é publicado.

### Cuidados para as próximas fases

- O workflow `forecast` usa a Release `model-*` mais recente. O modelo de 30 m precisa de outro prefixo de tag,
  senão entra na previsão nacional.
- Fase 4: o Actions roda o balanço diário e guarda o estado de um dia para o outro (`vazao30.vazao` devolve e recebe o estado).
  O nível de um trecho depende dos trechos rio abaixo (remanso), que podem estar fora do bloco. Proposta: publicar o nível por
  trecho e dia; o navegador faz a lâmina e as classes. Isso troca a "chuva e escoamento por trecho" do plano.
- Fase 4: corrigir o nível calculado com a régua da ANA do dia. É a forma de incluir barragens, comportas e bombas, que não têm
  dado aberto para calcular, e o erro da chuva. Com o nível medido do Guaíba em maio/2024, a cheia marcada em Eldorado do Sul
  passa de 65% para 82%.
- Fase 4: a cheia comum e a calibração usam a chuva do NASA POWER, e a previsão, a do Open-Meteo. Conferir se as duas têm a mesma
  média antes de publicar; se não, corrigir a do Open-Meteo.
- Fase 5, mapa do resultado (decisão do Bryam em 29/12): a área prevista em vermelho, com uma zona de risco em volta, para
  compensar previsões baixas: até 200 m da área prevista e no máximo 1,5 m acima da água do ponto previsto mais perto.
  Medido em maio/2024 (distância em metros de verdade, chão sem os prédios), fora da área de teste:

  | Zona de risco | Sinos e Gravataí: cheia coberta | área a mais | Taquari (CEMS): cheia coberta | área a mais |
  | --- | --- | --- | --- | --- |
  | nenhuma | 78% | 0 | 74% | 0 |
  | 60 m | 85% | 41 km² | 83% | 8 km² |
  | 200 m | 93% | 129 km² | 93% | 28 km² |
  | só altura, até 3 m acima (até 2 km) | 98% | 323 km² | 95% | 12 km² |
  | 200 m e até 5 m acima | 93% | 115 km² | 91% | 12 km² |
  | **200 m e até 1,5 m acima (escolhida)** | 90% | 91 km² | 86% | 7 km² |

  Só a altura vai bem no vale e se espalha por quilômetros na planície; só a distância sobe o morro no vale. Da zona escolhida,
  alagaram 39% e 60%. O Taquari entrou no treino da U-Net. A zona corrige erro de contorno; não cobre um bairro inteiro que o
  modelo não marcou. Calcular com 200 m de folga fora do bloco. O mapa não pode depender só da cor: contorno e legenda por escrito.
- Fase 5: o aviso de previsão provisória precisa dizer que as cheias extremas e o centro de Porto Alegre são subestimados, que o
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
