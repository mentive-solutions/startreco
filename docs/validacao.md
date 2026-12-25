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

## Fontes

- Copernicus Emergency Management Service, Rapid Mapping: https://mapping.emergency.copernicus.eu/activations/EMSR720
- API pública do CEMS: https://mapping.emergency.copernicus.eu/about/how-to-harvest-cems-mapping-data/emergency-response-data/
- Open-Meteo Historical Weather API (ERA5).
