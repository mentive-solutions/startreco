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

`pipeline/validate_30m.py`, com `out/fisica30/` (`physics_30m.py`), `out/vazao30/` (`vazao_30m.py`) e `out/susc30/`
(`unet30-v1`). Rótulo: cheia de maio/2024 vista pela Sentinel-2 (UFRGS), só onde houve observação e fora da água permanente. A
água vem do balanço diário, com a chuva do NASA POWER; vale o maior nível de cada trecho até 08/05/2024, data da segunda imagem.

### A mancha de maio/2024

Calibração só na validação (Sinos e Gravataí): fator 1,414 da água na várzea e limiar 0,06 da U-Net. IoU na validação: 0,684 com
a U-Net e a física, 0,647 só com a física, 0,483 só com a U-Net, 0,309 com o HAND <= 5 m.

Teste reservado (Guaíba, Porto Alegre, Canoas e Eldorado do Sul), com 394,6 km² de cheia observada:

| Método | IoU | Acerto | Precisão | IoU na cidade | Prevista (km²) |
| --- | --- | --- | --- | --- | --- |
| **U-Net + física** | **0,670** | 0,804 | 0,801 | 0,684 | 395,9 |
| Só física | 0,667 | 0,826 | 0,777 | 0,708 | 419,3 |
| U-Net sozinha | 0,505 | 0,866 | 0,548 | 0,372 | 622,7 |
| HAND <= 5 m | 0,462 | 0,912 | 0,484 | 0,510 | 743,7 |
| HAND <= 3 m (o melhor na validação) | 0,458 | 0,735 | 0,548 | 0,272 | 528,8 |
| HEC-RAS da UFRGS, lago a 5,50 m | 0,609 | 0,993 | 0,612 | 0,640 | 640,9 |

Acerto: parte da cheia observada que foi prevista. Precisão: parte da área prevista que inundou. Cidade: mais de 10% de
área construída no pixel.

- U-Net + física menos HAND <= 5 m: **+0,208 de IoU**, com intervalo de 95% de 0,106 a 0,312 (sorteio de 136 blocos de ~5 km).
  O critério da Fase 3 pedia +0,02 em mais de 200 km².
- No teste, a U-Net quase não acrescenta à física (0,670 contra 0,667). Na validação acrescenta 0,037.

Por município, em IoU:

| Município | U-Net + física | HAND <= 5 m | HEC-RAS | Na cidade: U-Net + física | Na cidade: HAND <= 5 m |
| --- | --- | --- | --- | --- | --- |
| Porto Alegre | 0,781 | 0,660 | 0,729 | 0,681 | 0,479 |
| Canoas | 0,847 | 0,705 | 0,769 | 0,757 | 0,578 |
| Eldorado do Sul | 0,594 | 0,643 | 0,795 | 0,700 | 0,657 |

Parte da cheia observada que foi marcada, por área:

| Área | Primeira versão | Agora | Agora, com o nível medido do Guaíba (5,33 m) |
| --- | --- | --- | --- |
| Centro Histórico | 9% | 43% | 46% |
| 4º Distrito | 24% | 86% | 86% |
| Menino Deus e Cidade Baixa | 19% | 31% | 52% |
| Eldorado do Sul | | 65% | 82% |

**O teste foi medido três vezes e já não é às cegas.** A primeira versão deu 0,647 (chuva de 5 dias, relevo com os prédios); a
segunda, 0,589 (balanço diário, com a água chegando ao Guaíba uma semana atrasada); esta, 0,670. As causas dos erros foram
procuradas em Porto Alegre, dentro da área de teste. Os números da física, porém, foram escolhidos sem a mancha do teste: a onda
e a régua com os postos da ANA, o solo com a vazão de 2006 a 2017, os prédios com os pontos cotados e o fator da várzea com o
Sinos e o Gravataí. Uma medida às cegas pede outra cheia ou outra região.

### Os rios, dia a dia

Vazão calculada com a chuva contra a medida pela ANA. KGE: 1 é igual ao medido. Os anos de 2018 a 2025 não entraram no ajuste.

| Posto | KGE 2006-2017 | KGE 2018-2025 | Cheia comum medida e calculada | Maio/2024 medido e calculado |
| --- | --- | --- | --- | --- |
| Taquari em Muçum | 0,83 | 0,69 | 5.239 e 3.884 m³/s | 13.963 e 6.769 m³/s |
| Sinos em Campo Bom | 0,66 | 0,69 | 471 e 545 m³/s | 745 e 1.017 m³/s |
| Caí em Barca do Caí | 0,83 | 0,86 | 884 e 873 m³/s | 1.346 e 1.780 m³/s |
| Caí em Nova Palmira | 0,70 | 0,75 | 770 e 703 m³/s | 2.695 e 1.472 m³/s |
| Jacuí em Dona Francisca | 0,73 | 0,73 | 2.508 e 2.552 m³/s | 3.951 e 4.849 m³/s |
| Jacuí em Passo São Lourenço | 0,80 | 0,87 | 3.361 e 3.622 m³/s | 3.904 e 8.174 m³/s |
| Jacuí em Rio Pardo | 0,87 | 0,80 | 4.573 e 4.514 m³/s | 9.561 e 10.435 m³/s |
| Nível do Guaíba | 0,68 | 0,67 | 2,06 e 1,95 m | 5,33 m em 05/05 e 3,99 m em 07/05 |

Alguns postos falharam em maio/2024: o maior valor medido pode não ser o pico.

- Velocidade da onda: a vazão medida num posto, levada pela rede do modelo, foi comparada com a do posto seguinte. A melhor foi
  3,5 km/h (correlação média de 0,892 em 2006-2017 e 0,900 em 2018-2025), sem usar chuva.
- Nível do Guaíba: com a vazão medida rio acima, a curva escolhida dá 4,40 m em maio de 1941 (medidos 4,63 m na média do dia) e
  4,35 m em maio/2024 (5,33 m), que ficou fora da escolha.

### Outras cheias e período sem cheia

Área prevista no treino e na validação, com a mesma calibração, contra a que o radar viu (GFM):

| Evento | Prevista (km²) | Radar (km²) |
| --- | --- | --- |
| Julho/2020 | 811 | 313 |
| Setembro/2023 | 1.973 | 749 |
| Maio/2024 | 3.791 | 932 (a Sentinel-2 viu 3.450) |
| Junho/2025 | 1.633 | 537 |
| 1 a 20/02/2025, sem cheia | 0 | |

O radar vê só uma parte: em maio/2024 marcou 27% do que a Sentinel-2 viu. A conta não permite dizer se a previsão exagera nas
cheias menores; permite dizer que ela não alarma sem cheia.

### Faixas do mapa: vermelho, laranja e amarelo

O mapa mostra a previsão em vermelho e duas faixas de alerta em volta (`physics30.faixas`, regras em `docs/ESTADO.md`). Medido em
maio/2024 com `validate_30m.py faixas`, fora da área de teste. "Cobre" soma as faixas de dentro.

| Faixa | Planície (Sinos e Gravataí): área | alagou | cobre | Vale do Taquari (CEMS): área | alagou | cobre |
| --- | --- | --- | --- | --- | --- | --- |
| Vermelho | 304 km² | 82% | 83% | 35 km² | 72% | 78% |
| Laranja | 66 km² | 34% | 90% | 5 km² | 57% | 87% |
| Amarelo | 118 km² | 17% | 97% | 7 km² | 37% | 95% |
| Fora das três | 4.549 km² | 0,2% | | 69 km² | 2,5% | |

- O vermelho já inclui uma correção do contorno, que junta à previsão as ilhas secas pequenas e o chão colado nela que está na altura
  da água ou abaixo. O IoU sobe de 0,684 para 0,699 na planície (+0,015; intervalo de 95%: 0,003 a 0,027) e de 0,576 para 0,599
  no vale (+0,023; 0,015 a 0,030). Só na cidade, na planície, ele vai de 0,640 para 0,636.
- Passar o laranja inteiro para o vermelho pioraria a planície (IoU 0,677): a cada 100 km² de vermelho, 27 não teriam alagado.
- Os resultados do teste reservado, mais acima, são de antes dessa correção.
- As regras foram escolhidas nestas mesmas áreas, e o vale entrou no treino da U-Net. As porcentagens valem para uma cheia extrema com
  a chuva já conhecida; numa previsão de 10 dias entra também o erro da chuva.

### Chuva do INPE no lugar da chuva da NASA

Teste com o MERGE do INPE (0,1°, satélite e pluviômetros, diário) no lugar do NASA POWER (0,5°), e com a média das duas. Mesmos
anos (2005 a 2025); cada chuva foi calibrada do mesmo jeito, só com os anos até 2017. Os números da NASA mudam um pouco em relação às tabelas
acima porque lá a série começa em 1995. A área de teste não foi medida com o INPE.

| Medida | NASA | INPE | Média das duas |
| --- | --- | --- | --- |
| Rios em 2018-2025, KGE médio dos 8 postos | 0,757 | 0,761 | 0,788 |
| Erro típico dos picos, 1 é sem erro | 1,33 | 1,40 | 1,34 |
| Pico em Muçum em maio/2024 (medido 13.963 m³/s) | 6.769 | 8.432 | 8.118 |
| Pico do Guaíba em maio/2024 (medido 5,33 m) | 3,99 m | 4,36 m | 4,19 m |
| Mancha de maio/2024 na validação, IoU | 0,679 | 0,630 | 0,671 |
| Área prevista em julho/2020 (radar 313 km²) | 707 | 1.564 | 1.200 |
| Área prevista em setembro/2023 (radar 749 km²) | 2.118 | 2.575 | 2.308 |
| Área prevista em junho/2025 (radar 537 km²) | 1.693 | 2.526 | 2.182 |
| Área prevista em fevereiro/2025, sem cheia | 0 | 0 | 0 |

Diferença de IoU na validação, com intervalo de 95%: INPE menos NASA -0,049 (-0,084 a -0,020); média menos NASA -0,008 (-0,020 a
0,004).

**Fica a NASA.** O INPE sozinho empata nos rios, melhora os picos do Taquari e do Guaíba e piora a mancha. A média melhora 6 dos 8
postos e empata na mancha, mas prevê de 9% a 70% mais área nas cheias menores, e o radar não permite dizer se isso é erro. Nenhuma das
duas resolve os picos extremos.

### O que não vai bem

- **Cheias extremas saem baixas.** O Taquari em Muçum fica na metade do medido e o Guaíba 1,3 m abaixo em maio/2024. A causa
  provável é a chuva: o ponto de 0,5° do NASA POWER alisa as tempestades. Com a chuva do INPE o pico de Muçum sobe 25%, e ainda
  fica em 60% do medido.
- Metade do Centro Histórico e do Menino Deus ainda não é marcada: o relevo sem prédios segue acima do chão em alguns quarteirões.
- Em Eldorado do Sul a U-Net + física perde do HAND <= 5 m (0,594 contra 0,643), por causa do nível baixo do Guaíba.
- Não entram: alagamento de rua por drenagem, diques, muro, comportas, bombas e a operação das barragens.
- O vento e o mar também mudam o nível do Guaíba, e não estão no cálculo.
- Os outros lagos e reservatórios usam a curva do Guaíba, que não foi conferida neles.
- É uma cheia só com mancha completa. O evento fora do RS (sul da Bahia) não foi medido.

### Relevo

Mesmo fluxo, mesmos rios e mesmo nível da água; muda só o relevo. IoU:

| Área | HAND <= 5 m: ANADEM | sem prédios | FABDEM | Só física: ANADEM | sem prédios | FABDEM |
| --- | --- | --- | --- | --- | --- | --- |
| Validação (Sinos e Gravataí) | 0,309 | 0,309 | 0,296 | 0,651 | 0,647 | 0,621 |
| Porto Alegre | 0,660 | 0,689 | 0,674 | 0,767 | 0,796 | 0,795 |
| Canoas | 0,705 | 0,755 | 0,728 | 0,850 | 0,840 | 0,784 |

**Fica o ANADEM sem os prédios**: ganha ou empata com o FABDEM nas três áreas, com licença aberta (a do FABDEM, CC BY-NC-SA 4.0,
passaria para tudo que fosse publicado).

Altura do relevo menos a dos pontos cotados da prefeitura (2010), nos lugares que inundaram:

| Bairro | ANADEM | ANADEM sem prédios |
| --- | --- | --- |
| Centro Histórico | +5,7 m | +1,1 m |
| 4º Distrito | +3,0 m | +0,4 m |
| Menino Deus | +3,5 m | +0,5 m |

## Correção pelas réguas do dia (Fase 4, 29/12/2026)

No fim de cada dia, a vazão medida pela ANA em 7 postos e o nível medido no Guaíba corrigem a conta, e o dia seguinte parte dela
(`vazao30.vazao_com_regua`). A força da correção foi escolhida com 2006 a 2017.

### Quanto a previsão melhora

Previsões refeitas para todos os dias de 2018 a 2025, só com as medidas de antes e **com a chuva que de fato caiu**. Numa previsão de verdade
entra também o erro da previsão de chuva, que não foi medido. KGE médio dos 7 postos e do Guaíba, 1 é igual ao medido:

| Dias de antecedência | 1 | 2 | 3 | 5 | 7 | 10 |
| --- | --- | --- | --- | --- | --- | --- |
| Sem a régua | 0,76 | 0,76 | 0,76 | 0,76 | 0,76 | 0,76 |
| Com a régua | 0,88 | 0,85 | 0,84 | 0,82 | 0,82 | 0,81 |
| Só o Guaíba, com a régua (sem: 0,67) | 0,96 | 0,93 | 0,91 | 0,89 | 0,87 | 0,84 |

| Pico | Medido | Sem a régua | 1 dia antes | 2 dias antes | 3 dias antes |
| --- | --- | --- | --- | --- | --- |
| Muçum, setembro/2023 | 15.092 m³/s | 5.922 | 14.284 | 10.354 | 6.722 |
| Muçum, maio/2024 | 13.963 m³/s | 6.769 | 12.952 | 10.621 | 8.734 |

O Guaíba em maio/2024 chega a 4,94 m na previsão da véspera (medidos 5,33 m; sem a régua, 3,99 m). No Taquari, que sobe em horas, a correção
perde quase todo o efeito em 3 dias.

### A mancha de maio/2024 com a régua

Calibração refeita na validação: fator 1,0 e limiar 0,04. Ali o IoU da U-Net + física vai de 0,684 para 0,671.

No teste reservado (394,6 km² observados), medido uma vez depois de tudo escolhido:

| Método | IoU | Acerto | Precisão | IoU na cidade | Prevista (km²) |
| --- | --- | --- | --- | --- | --- |
| **U-Net + física, com a régua** | **0,699** | 0,867 | 0,784 | 0,732 | 436,3 |
| U-Net + física, sem a régua (Fase 3) | 0,670 | 0,804 | 0,801 | 0,684 | 395,9 |
| Só física, com a régua | 0,694 | 0,879 | 0,768 | 0,729 | 451,3 |
| HAND <= 5 m | 0,462 | 0,912 | 0,484 | 0,510 | 743,7 |

- Contra o HAND <= 5 m: +0,237 de IoU (intervalo de 95%: 0,154 a 0,326).
- Porto Alegre passa de 0,781 para 0,803, Canoas de 0,847 para 0,860 e Eldorado do Sul de 0,594 para 0,643, empatando com o HAND.
- **É a quarta medida nesta área, que já não é às cegas.** E a régua usa o nível medido nos dias da própria cheia: o número vale para a
  previsão da véspera, não para a de 10 dias.

Outras cheias, área prevista no treino e na validação: julho/2020, 865 km²; setembro/2023, 1.994; maio/2024, 3.651; junho/2025, 1.574;
fevereiro/2025, sem cheia, 0.

### As faixas do mapa com a régua

| Faixa | Planície (Sinos e Gravataí): área | alagou | cobre | Vale do Taquari (CEMS): área | alagou | cobre |
| --- | --- | --- | --- | --- | --- | --- |
| Vermelho | 303 km² | 81% | 82% | 37 km² | 72% | 82% |
| Laranja | 75 km² | 32% | 90% | 5 km² | 56% | 91% |
| Amarelo | 133 km² | 16% | 97% | 7 km² | 32% | 97% |
| Fora das três | 4.527 km² | 0,2% | | 67 km² | 1,4% | |

Os limites do laranja (200 m e 1,5 m) continuam bons: vermelho e laranja cobrem 90% da cheia na planície, como antes, e 91% no vale, contra
87% sem a régua.

### Chuva do Open-Meteo no lugar da chuva da NASA

A calibração usa a NASA e a previsão diária usa o Open-Meteo. Comparação de 2023 a 2025, com o arquivo de previsões curtas do Open-Meteo:

| Chuva | KGE médio sem a régua | com a régua (véspera) | Muçum em maio/2024 (13.963 m³/s) | Guaíba em maio/2024 (5,33 m) |
| --- | --- | --- | --- | --- |
| NASA POWER | 0,708 | 0,877 | 12.952 | 4,94 |
| **Open-Meteo, sem correção** | 0,746 | **0,886** | 13.462 | 4,90 |
| Open-Meteo dividido pela diferença da média | 0,675 | 0,872 | 12.902 | 4,34 |
| Open-Meteo ajustado aos percentis da NASA | 0,644 | 0,868 | 12.640 | 4,20 |

O Open-Meteo dá 14% mais chuva no ano (1.895 contra 1.656 mm), mas o maior valor de cada ano nos rios é só 4% maior. A cheia comum calculada
com a NASA serve para os dois, e **a chuva do Open-Meteo entra como vem**.

### O navegador dá o mesmo mapa que o Python

- `web/src/motor/fisica.js` contra `areas30.preve`: 100% dos pixels na mesma classe nos 6 blocos de Porto Alegre e nos 2 de Lajeado, em 10 dias
  de maio/2024.
- Quadro montado com os ladrilhos contra a conta direta na grade: 99,97% em média em 68 quadros; o pior, em Restinga Sêca, 99,67%. A
  diferença vem do arredondamento para centímetros e decímetros.

## Bacia do rio Chopim (30/12/2026)

Segunda região, com o rio Marrecas e Francisco Beltrão (`docs/regioes.md`). Ajuste com 2006 a 2017; conferência com 2018 a 2025.

### Os rios

| Posto | Área (km²) | KGE no ajuste | KGE na conferência |
| --- | --- | --- | --- |
| Marrecas em Francisco Beltrão | 336 | 0,62 | 0,73 |
| Santana na Balsa do Santana | 1.720 | 0,74 | 0,41 |
| Chopim em Salto Claudelino | 1.660 | 0,74 | 0,72 |
| Chopim em Porto Palmeirinha | 3.390 | 0,58 | sem medidas |
| Chopim em Águas do Verê | 6.700 | 0,76 | 0,27 |

Santana e Verê caem na conferência porque o modelo dá água demais nos anos secos de 2018 a 2021; a correlação continua perto de 0,85. A cheia comum em
Beltrão sai com 161 m³/s, e a medida fica entre 157 e 160.

Com as medidas do dia, o KGE médio na conferência é 0,82 para o dia seguinte, 0,74 para dois dias, 0,67 para três e 0,58 para cinco. Sem elas, 0,54.

### Duas cheias refeitas com a chuva do Open-Meteo

| Cheia em Beltrão | Medida (m³/s) | Prevista antes de a régua subir (m³/s) |
| --- | --- | --- |
| outubro de 2022 | 395 | 264 a 285: acima da cheia comum (161), apareceria no mapa |
| outubro de 2023 | 359 | 148 a 168: no limite da cheia comum. Com a régua, 209 a 224 |

O aviso sai, mas com menos água do que veio. Chuva em grade mais fina (0,25°) não melhorou. É chuva já ocorrida: o erro da previsão de chuva soma-se a
este.

### O mapa contra o estudo de Farias e Mendonça (2019)

O estudo usou o HEC-RAS com curvas de nível de 1 m no centro de Beltrão. A altura da calha foi escolhida com ele, então as cheias de 2 e 10 anos não
são uma conferência independente.

| Cheia de | Água no estudo (m) | Diferença do nosso nível (m) |
| --- | --- | --- |
| 2 anos | 544 | +0,7 |
| 5 anos | 545 | +0,1 |
| 10 anos | 545,5 | -0,1 |
| 20 a 100 anos | 547 a 549 | -1,3 a -2,6 |

O nosso mapa marca cerca de 65% da área alagada do estudo (IoU perto de 0,40). As cheias muito raras saem baixas, como no Guaíba.

### O mapa contra as áreas de risco do Serviço Geológico

Esta é a conferência independente: 8 setores de risco de inundação de Francisco Beltrão, mapeados em campo em 2013, com 1,42 km² e 1.067 moradias. Mapa
com a vazão de outubro de 2022 (2,5 vezes a cheia comum), por `validate_30m.py risco`.

| Faixa | Só os rios | Com os córregos a partir de 0,5 km² |
| --- | --- | --- |
| Vermelho | 65% | 65% |
| Com o laranja | 76% | 82% |
| Com o amarelo | 89% | 92% |

A melhora vem dos dois setores que ficam em córregos, e nenhum outro piora. Os números abaixo são do vermelho com o laranja:

| Setor | Bacia do córrego | Só os rios | Com os córregos |
| --- | --- | --- | --- |
| Travessa Lauro B. Baggio, São Miguel | 0,7 km² | 0% | 57% |
| Avenida Guaratinguetá | 1,7 km² | 40% | 78% |

O preço é mais cidade pintada: na janela de Beltrão, o laranja e o vermelho juntos vão de 13,5% para 18,8% da área construída. São só dois setores em córregos
pequenos, então o ganho é uma indicação, e não uma medida firme. A data em que um córrego alaga não foi conferida: não há medida de vazão neles.

### Os pacotes

Quadros montados com os ladrilhos contra a conta direta na grade, já com os córregos: 99,98% dos pixels iguais; o pior, em Francisco Beltrão, 99,89%.

## Fontes

- Serviço Geológico do Brasil, áreas de risco de Francisco Beltrão (2013): https://rigeo.sgb.gov.br/handle/doc/20126
- Farias e Mendonça (2019), cheias em Francisco Beltrão: https://revistas.uminho.pt/index.php/physisterrae/article/download/405/2321/3060
- Copernicus Emergency Management Service, Rapid Mapping: https://mapping.emergency.copernicus.eu/activations/EMSR720
- API pública do CEMS: https://mapping.emergency.copernicus.eu/about/how-to-harvest-cems-mapping-data/emergency-response-data/
- Open-Meteo Historical Weather API (ERA5).
- NASA POWER, chuva diária: https://power.larc.nasa.gov/
- INPE, MERGE diário (CC BY 4.0), usado só na comparação: https://data.inpe.br/bdc/stac/v1/collections/prec_merge_daily-1
  (Rozante et al. 2010; Rozante 2024, https://doi.org/10.3390/rs16244722)
- ANA, Hidroweb, vazão e nível dos rios: https://www.snirh.gov.br/hidroweb/
- ANA, telemetria em tempo real: http://telemetriaws1.ana.gov.br/ServiceANA.asmx
- Open-Meteo, previsão e arquivo de previsões: https://open-meteo.com/
- Google Open Buildings 2.5D Temporal (CC BY 4.0): https://sites.research.google/gr/open-buildings/temporal/
- Copernicus Global Flood Monitoring (proposta para o segundo evento): https://global-flood.emergency.copernicus.eu/
