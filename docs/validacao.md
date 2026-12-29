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

## Validação a 30 m na RH Guaíba (29/12/2026)

`pipeline/validate_30m.py`, com `out/fisica30/` (`physics_30m.py`) e `out/susc30/` (`unet30-v1`). Rótulo: cheia de maio/2024
vista pela Sentinel-2 (UFRGS), só onde houve observação e fora da água permanente. Chuva: maior soma de 5 dias do ERA5
entre 20/04 e 08/05/2024, média da bacia a montante de cada trecho (203 mm de chuva, 142 mm de escoamento em média).

Calibração só na validação (Sinos e Gravataí): fração 0,01 do escoamento a montante por km de rio e limiar 0,06 da U-Net.
Depois disso, uma medida no teste reservado (Guaíba, Porto Alegre, Canoas e Eldorado do Sul), com 394,6 km² de cheia
observada:

| Método | IoU | Acerto | Precisão | IoU na cidade | Prevista (km²) |
| --- | --- | --- | --- | --- | --- |
| **U-Net + física** | **0,647** | 0,805 | 0,766 | 0,537 | 414,8 |
| Só física | 0,609 | 0,741 | 0,773 | 0,470 | 378,2 |
| U-Net sozinha | 0,505 | 0,866 | 0,548 | 0,372 | 622,7 |
| HAND <= 5 m | 0,462 | 0,912 | 0,484 | 0,510 | 743,7 |
| HAND <= 3 m (o melhor na validação) | 0,458 | 0,735 | 0,548 | 0,272 | 528,8 |
| HEC-RAS da UFRGS, lago a 5,50 m | 0,609 | 0,993 | 0,612 | 0,640 | 640,9 |

Acerto: parte da cheia observada que foi prevista. Precisão: parte da área prevista que inundou. Cidade: mais de 10% de
área construída no pixel.

- U-Net + física menos HAND <= 5 m: **+0,184 de IoU**, com intervalo de 95% de 0,109 a 0,267 (sorteio de 136 blocos de
  ~5 km). O critério da Fase 3 pedia +0,02 em mais de 200 km².
- Na validação o IoU foi 0,647, igual ao do teste.

Por município, em IoU:

| Município | U-Net + física | HAND <= 5 m | HEC-RAS | Na cidade: U-Net + física | Na cidade: HAND <= 5 m |
| --- | --- | --- | --- | --- | --- |
| Porto Alegre | 0,664 | 0,660 | 0,729 | 0,395 | 0,479 |
| Canoas | 0,823 | 0,705 | 0,769 | 0,718 | 0,578 |
| Eldorado do Sul | 0,658 | 0,643 | 0,795 | 0,679 | 0,657 |

O que não vai bem:

- **Porto Alegre empata com o HAND e perde dele na área construída.** O modelo não marca a faixa do Centro, do 4º Distrito
  e do Menino Deus, que inundou. Falta também uma parte da várzea de Eldorado do Sul.
- O HEC-RAS da UFRGS, modelo hidráulico rodado com o nível do lago já fixado em 5,50 m, vai melhor em Porto Alegre e em
  Eldorado do Sul. Na área toda ele perde precisão.
- É um evento só, extremo. O IoU não diz nada sobre chuvas menores (ver os cuidados em `docs/ESTADO.md`).
- O teste não ficou totalmente às cegas em dois pontos. O erro que levou a tratar o lago como um trecho único apareceu no
  nível irreal do lago (13 m), que fica na área de teste; a mancha observada ali não foi consultada. E a comparação de
  relevos, abaixo, mostrou o IoU da física em Porto Alegre e Canoas antes da escolha final da U-Net; nada mudou por causa
  dela.
- O evento fora do RS (sul da Bahia) não foi medido: faltam as camadas estáticas de 30 m daquela região.

### ANADEM contra FABDEM

Mesmo fluxo, mesmos rios e mesmo nível da água; muda só o relevo. IoU:

| Área | HAND <= 5 m: ANADEM | HAND <= 5 m: FABDEM | Só física: ANADEM | Só física: FABDEM |
| --- | --- | --- | --- | --- |
| Validação (Sinos e Gravataí) | 0,309 | 0,296 | 0,556 | 0,526 |
| Porto Alegre | 0,660 | 0,674 | 0,619 | 0,670 |
| Canoas | 0,705 | 0,728 | 0,818 | 0,761 |

**Fica o ANADEM**: ganha na validação e, com a física, em Canoas. O FABDEM ganha em Porto Alegre, mas a licença dele (CC
BY-NC-SA 4.0) passaria para tudo que fosse publicado. A calibração do nível foi feita com o ANADEM, o que o favorece um
pouco na coluna da física.

## Fontes

- Copernicus Emergency Management Service, Rapid Mapping: https://mapping.emergency.copernicus.eu/activations/EMSR720
- API pública do CEMS: https://mapping.emergency.copernicus.eu/about/how-to-harvest-cems-mapping-data/emergency-response-data/
- Open-Meteo Historical Weather API (ERA5).
- Copernicus Global Flood Monitoring (proposta para o segundo evento): https://global-flood.emergency.copernicus.eu/
