# Validação do StarTreco

Dados observados, independentes do rótulo de treino (água do JRC Global Surface Water 1984-2021).
Gerados por `pipeline/validation_data.py` (workflow `validation-data`, Release `validation-v1`).

## Eventos

| Evento | Fonte da mancha | Chuva observada | Situação |
| --- | --- | --- | --- |
| Rio Grande do Sul, maio/2024 (Porto Alegre, Canoas, Eldorado do Sul e demais AOIs) | Copernicus EMS Rapid Mapping, ativação EMSR720 (camadas `observedEvent` de todas as AOIs) | Open-Meteo Historical (ERA5), 15/04 a 10/05/2024, pontos de 0,25° na caixa das AOIs | definido |
| Segundo evento, fora do RS | Copernicus EMS Rapid Mapping: a ativação de inundação no Brasil mais recente com AOI fora do RS, escolhida pela API pública do CEMS no workflow (ou o código passado em `second`) | Open-Meteo Historical, 20 dias antes a 5 dias depois da data do evento | a confirmar no primeiro run (ver `meta.json`) |

Escolha do segundo evento: em 25/12/2026 não deu para consultar a API do CEMS a partir da nuvem do executor
(acesso bloqueado). Os eventos fora do RS conhecidos pela Carta Internacional (Bahia, dez/2021, ativação 742;
Zona da Mata de MG, fev/2026, ativação 1019) não têm ativação EMSR conhecida; se a API não achar nenhuma,
`meta.json` registra o aviso e o segundo evento fica para decisão do Bryam (outra fonte aberta, por exemplo
o Global Flood Monitoring do Copernicus).

## Arquivos (por evento `<code>`)

- `obs_<code>.tif`: fração do pixel de 30" com água observada (0 a 1), recorte da caixa das AOIs.
- `aoi_<code>.tif`: 1 onde o CEMS mapeou. Fora da AOI, a falta de mancha não quer dizer seco: medir só dentro.
- `rain_<code>.json`: chuva diária por ponto e média da caixa.
- `meta.json`: códigos, número de polígonos, caixa, janela na grade do Brasil e avisos.

## Métrica (tarefa de validação)

IoU e acerto em área construída dentro da AOI, com e sem a camada física, usando a chuva observada no lugar
da prevista. Porto Alegre está na bacia reservada (`guaiba.npz`), fora do treino.

## Primeira validação (26/12/2026, teste local do executor)

`pipeline/validate.py` (workflow `validate`, Release `validate-latest`). Chuva: maior soma de 5 dias da série
ERA5 do evento (média de 221 mm na AOI), nos pontos do evento e média deles no resto do RS. Mancha observada =
fração > 0,3, medida só dentro da AOI. Modelo: U-Net v2 do teste local (limiar 0,55), camada física com trechos
de 0,25°.

| Evento | Método | IoU | IoU área construída | Prevista (km²) | Observada (km²) |
| --- | --- | --- | --- | --- | --- |
| EMSR720 | U-Net sem física | 0,029 | 0,086 | 1163,6 | 47,3 |
| EMSR720 | U-Net + física (fração 0,05) | 0,056 | 0,171 | 557,9 | 47,3 |
| EMSR720 | U-Net + física (fração 0,25, a atual) | 0,042 | 0,124 | 756,8 | 47,3 |
| EMSR720 | HAND <= 5 m | 0,023 | 0,062 | 1742,5 | 47,3 |

Estes números **não medem o modelo ainda**: a mancha de `validation-v1` está incompleta.

- Só 47 km² observados dentro da AOI (a cheia de maio/2024 passou de mil km² na região) e a caixa
  (W -52,09 S -29,92 E -50,89 N -28,92) **não contém Porto Alegre**, Canoas nem Eldorado do Sul: a figura mostra só
  um trecho do Taquari. Causas no `validation_data.py`: a caixa vinha só das AOIs e qualquer camada com "aoi" no
  nome (inclusive `builtUp`) contava como AOI, o que cortava as manchas do sul. Corrigido em 26/12; rodar
  `validation-data` de novo (Release `validation-v2`) e depois `validate`.
- A camada física de `physics-v1` não inundava nada no RS: os trechos eram as redes conectadas, e um trecho só
  cobria 9,1 milhões de km² (636 trechos no Brasil), então o volume virava nível de milímetros. `physics-v2` corta
  a rede em blocos de 0,25° (20.287 trechos). Com ela a física passou a inundar e a fração 0,05 deu o melhor IoU,
  mas a calibração só vale depois da mancha corrigida.
- Comparação com o v7 (IoU 0,68 em Porto Alegre, maio/2024): fica para depois de `validation-v2`.

Segundo evento fora do RS: a API do CEMS não achou ativação EMSR de inundação no Brasil fora do RS. Proposta de
fonte aberta: Copernicus Global Flood Monitoring (GFM, manchas observadas por Sentinel-1, licença aberta, desde
2015), por exemplo o sul da Bahia em dez/2021 ou a Zona da Mata de MG em fev/2026. Decisão do Bryam.

## Fontes

- Copernicus Emergency Management Service, Rapid Mapping: https://mapping.emergency.copernicus.eu/activations/EMSR720
- API pública do CEMS: https://mapping.emergency.copernicus.eu/about/how-to-harvest-cems-mapping-data/emergency-response-data/
- Open-Meteo Historical Weather API (ERA5).
- Copernicus Global Flood Monitoring (proposta para o segundo evento): https://global-flood.emergency.copernicus.eu/
