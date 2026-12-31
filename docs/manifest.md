# Formato da previsão publicada (`forecast/latest/`)

Estes arquivos são da previsão nacional, lidos por `nacional.html` e `navegar.html`. Os da previsão por cidade a 30 m, lidos pela página inicial
(`index.html`), estão no fim deste documento.

O workflow `forecast` gera uma pasta com um `manifest.json` e uma imagem PNG por dia, publicada pelo
workflow `pages` em `https://startreco.mentive.com.br/forecast/latest/`.

```json
{
  "generated_at": "2026-12-25T09:20:00Z",
  "model_version": "unet-v1",
  "provisional": false,
  "bounds": [-74.0, -34.0, -34.0, 5.5],
  "days": [
    {"date": "2026-12-25", "image": "2026-12-25.png", "summary": "2026-12-25.json",
     "parts": [{"image": "2026-12-25_00.png", "bounds": [-74.0, -14.25, -54.0, 5.5]}]}
  ]
}
```

- `bounds`: oeste, sul, leste, norte da imagem (EPSG:4326, mesma grade de 30" do pipeline).
- `image`: PNG RGBA, transparente onde não há ameaça; cores: baixa `#fde68a`, média `#f59e0b`, alta `#b91c1c`.
- `parts` (opcional): a mesma imagem em 2×2 partes, cada uma com seus `bounds`; o site usa as partes
  quando existem, porque muitos celulares não aceitam texturas acima de 4096 px (a grade tem 4800 × 4740).
- `summary` (opcional): `{ "estados": {"RS": {"area_km2": 120.5, "frac": 0.0004}}, "municipios": {"4314902": {...}} }`.
  Desde 27/12 só entram os municípios com área com ameaça > 0; município ausente = zero.
- `summary` também traz `regioes_intermediarias` (código IBGE de 4 dígitos), sempre com todas as regiões (desde 28/12).
- `period` (desde 28/12): resumo fixo dos próximos 10 dias para a página `navegar.html` (estado → região
  intermediária → cidade). `{"days": 10, "start", "end", "image": "10dias.png", "parts": [...], "summary": "10dias.json"}`.
  Cada pixel fica com a maior classe que teve em algum dos 10 primeiros dias (`PeriodMax`); o resumo tem o
  mesmo formato do resumo diário. Sem `period` (previsão antiga), o site usa a maior área de um dia entre os 10.
- `provisional: true` quando a camada vem só da física, sem a U-Net treinada, ou quando a última validação
  (`validate-latest/results.json`, campo `summary`) não diz que a U-Net + física supera o HAND <= 5 m numa
  mancha observada completa. `provisional_reason` diz o motivo em uma frase (desde 27/12).
- `model` (com U-Net): `version`, `release` (tag `model-*` usada, gravada pelo workflow em `release.txt`),
  `threshold` (limiar de decisão do `metrics.json`), `val_iou` e `guaiba_iou`.
- `params.class_thresholds`: limiares de baixa, média e alta. Partem do `threshold` do modelo
  (baixa = limiar; média e alta dividem o resto em terços). Sem `threshold` (unet-v1), 0,3 / 0,5 / 0,7.
- O forecast confere se o `norm.json` e o `metrics.json` da Release têm os mesmos canais, na mesma ordem.

## Como é gerado (`pipeline/forecast.py`, workflow `forecast`, cron 09h UTC)

1. Chuva diária do Open-Meteo em pontos de 0,5° com terra (~4800 pontos, lotes de 200), interpolada para 30".
2. Chuva acumulada em 5 dias -> escoamento SCS (curva-número por cobertura e `soil_hsg`, tabela TR-55).
3. Volume por trecho = 25% do escoamento sobre a bacia a montante (`STORE_FRAC`, a calibrar na validação);
   nível e profundidade pela camada física (`physics-v2`: barreira e trechos de 0,25° pré-calculados).
4. Classe = suscetibilidade da U-Net (>= 0,3 / 0,5 / 0,7) onde a lâmina passa de 30 cm.
5. `forecast.tar.gz` na Release `forecast-latest`; o workflow `pages` junta ao site.

## Versão de 30 m: pacotes de área e níveis do dia

Cada região tem uma pasta de pacotes, que só muda quando o relevo muda, e uma de previsão, refeita a cada 3 horas. A página inicial lê a lista de regiões
e o `cidades30.json` de cada uma; o `areas.json` só vem quando a pessoa abre um estado da região, e o resto, quando ela abre uma cidade, pelo
`web/src/motor/worker.js`. Todos os inteiros são little-endian. Os `.bin` são gzip; o motor também aceita o arquivo que o servidor já entregou descomprimido.

O formato é o mesmo em todas as regiões. Como preparar e publicar uma está em `docs/regioes.md`.

### `regioes.json` (escrito à mão em `web/public/`)

Uma entrada por região, na ordem em que aparecem no Sobre. O site, o `previsao30` e o `pages` leem a mesma lista (`pipeline/publica.py`).

| Campo | Conteúdo |
| --- | --- |
| `nome`, `titulo` | os do cadastro, em `pipeline/startreco/regioes.py`. O título começa com "bacia": o site escreve "da bacia" e "na bacia" |
| `estados` | siglas dos estados em que alguma cidade tem previsão |
| `areas` | pasta dos pacotes. Um caminho (`areas30/`) é deste site, e o `pages` o preenche; um endereço `https` é de um repositório de dados |
| `previsao` | pasta da previsão, sempre neste site. Dá o nome do arquivo na Release `previsao30-latest`: `previsao30/chopim/` é `previsao30-chopim.tar.gz` |
| `release` | endereço de onde a rotina baixa o `areas30.tar.gz` e o `motor30.npz` |
| `corregos` | `true` se a região tem a camada dos córregos: muda a explicação do laranja |
| `avisos` | por código de cidade, uma frase que aparece no resultado dela |

Nos nomes abaixo, `areas30/` e `previsao30/` são as pastas da região do Guaíba.

### `areas30/areas.json` (`export_areas.py municipios`)

- `versao`: muda quando os trechos de rio mudam. Tem de ser igual à do `niveis30.json`.
- `grade`: `oeste`, `norte` e `res` (graus) da grade regional, EPSG:4326. O pixel (linha, coluna) começa em `norte - linha * res`,
  `oeste + coluna * res`.
- `lado` (256), `area` (512) e `folga` (20): pixels do ladrilho, do quadro e da margem em volta dele.
- `regras`: `limiar` (suscetibilidade mínima, 0 a 250), `lamina_cm` (30), `ilha_px` (100) e `faixas`, do amarelo ao vermelho: até quantos
  metros da previsão e até quantos centímetros acima da água.
- `ladrilhos`: os que existem, como `linha_coluna`. O que não está na lista é terra fora da bacia.
- `municipios`: por código do IBGE, `nome`, `bacia` (parte da área dentro da bacia) e `quadros`, com o primeiro pixel `[linha, coluna]` de
  cada um, de cima para baixo e da esquerda para a direita. Quadro com menos de 1 km² do município fica fora da lista; o site e o
  `cidades_30m.py` partem do primeiro e cobrem o contorno todo na mesma malha, de 512 em 512 pixels.

### `areas30/l/{linha}_{coluna}.bin` (`export_areas.py ladrilhos`)

| Parte | Conteúdo |
| --- | --- |
| 4 bytes | `ST30` |
| uint16, uint16 | versão do formato (1) e número de trechos do ladrilho (n) |
| n × int32 | o número global de cada trecho; o primeiro é 0, "a água não chega" |
| 2 × 65.536 bytes | barreira em cm acima do rio |
| 2 × 65.536 bytes | chão em decímetros, sem os prédios; 32000 onde nenhuma faixa chega |
| 65.536 bytes | trecho, pelo número local |
| 65.536 bytes | suscetibilidade de 0 a 250; 254 é rio ou lago permanente; 255 é fora da bacia |

Na região com córregos, a versão do formato é 2 e vêm mais duas partes no fim: 2 × 65.536 bytes com a barreira e 65.536 bytes com o trecho da camada
deles. A água dos córregos dá no máximo laranja, e em cada pixel vale a faixa mais forte entre a dos rios e a deles.

Barreira e chão guardam a diferença para o pixel da esquerda (na primeira coluna, o de cima), em zigue-zague (`(d << 1) ^ (d >> 31)`), com
os bytes baixos de todos os pixels primeiro e os altos depois.

### `previsao30/niveis30.json` e `niveis30.bin` (`previsao_30m.py`)

```json
{
 "gerado_em": "2026-12-29T21:07:33Z", "versao": "32574e4b2b7a", "arquivo": "niveis30.bin",
 "dias": ["2026-12-29", "2026-12-30"], "trechos": 15513, "provisorio": true,
 "chuva": {"fonte": "Open-Meteo", "media_da_bacia_mm": [21.9, 23.4]},
 "reguas": [{"codigo": "86510000", "nome": "Taquari em Muçum", "dias": 20, "ultimo": "2026-12-28"}],
 "nivel_do_guaiba_m": [0.97, 1.0], "trechos_acima_da_cheia_comum": [74, 1156]
}
```

- `dias`: 10 datas no horário de Brasília, a primeira é hoje (o exemplo mostra duas).
- `corregos_acima_da_cheia_comum`: só na região com córregos. Os trechos deles vêm depois dos rios no `niveis30.bin`.
- `nivel_do_guaiba_m`: só na região que tem o lago. O site não usa.
- `niveis30.bin`: uint16, `dias` × `trechos`, dia a dia: altura da água em cm acima do rio. Zero é sem alagamento.
- `reguas`: só as que mandaram medida nos últimos 20 dias. A lista pode vir vazia; a previsão sai mesmo assim.

### `previsao30/cidades30.json` (`cidades_30m.py`)

O pior dos 10 dias em cada cidade, para as cores do mapa antes de abrir uma delas. Pode faltar: o site fica nas cores neutras.

```json
{"gerado_em": "2026-12-29T21:07:33Z", "versao": "32574e4b2b7a", "dias": ["2026-12-29", "2026-12-30"], "calculados": 248,
 "cidades": {"4303905": {"dia": 5, "km2": [14.58, 1.701, 1.881]}, "4314902": {"dia": 6, "km2": [131.094, 11.852, 17.309]}},
 "limpas": ["4300109"]}
```

- `gerado_em`, `versao` e `dias`: os mesmos do `niveis30.json`. Com outra `versao`, o site ignora o arquivo.
- `calculados`: quantas cidades foram vistas. As que não estão em `cidades` não têm nada previsto.
- `limpas`: as que não têm nada previsto em nenhum dia, em nenhuma faixa, e ficam inteiras na bacia. O site mostra o mapa delas sem baixar o relevo, se
  `gerado_em` for o mesmo do `niveis30.json`. Sem a lista, ele calcula todas.
- `dia`: posição em `dias` do dia com mais vermelho na cidade toda (no empate, com mais laranja e depois amarelo).
- `km2`: vermelho, laranja e amarelo nesse dia, só dentro do município e da bacia.

A água alaga o pixel quando o nível do trecho menos a barreira dá `lamina_cm` ou mais e a suscetibilidade passa do limiar.
