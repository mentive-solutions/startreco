# Modelo (U-Net)

Versão em uso: `unet-v2` (Release `model-v2`, 26/12), marcada como provisória no site até superar o HAND na validação.

## Dataset (`pipeline/dataset.py`, Release `dataset-v1`)

- Canais de entrada (nesta ordem): dem, hand (log1p), slope (log1p), log_acc, up_slope (log1p), up_built,
  up_clay, up_tree, lc_tree, lc_shrub_grass, lc_crop, lc_built, lc_bare, lc_water, lc_wetland, soil_clay,
  soil_sand, soil_hsg. Normalização z (média e desvio nos pixels válidos) em `norm.json`; sem dado = 0.
- Alvo: `gsw_episodic` (0 a 1). Máscara: DEM e rótulo com dado e `gsw_permanent` <= 0,5.
- Recortes 128×128, passo 96; todos os recortes com água episódica e o mesmo número sem.
- Divisão por bacia (HydroBASINS nível 4, 20% das bacias na validação, semente 0). A bacia que contém
  Porto Alegre fica fora do treino (`guaiba.npz`). Se o HydroBASINS não baixar, blocos de 3° e a caixa
  W -54,5 S -31 E -49,5 N -27,5 como reserva (registrado em `meta.json`).
- Teste local com as Releases de 24/12 (blocos de 3°): 1416 recortes de treino, 382 de validação, 27 do Guaíba.

## U-Net (`pipeline/model.py`, `pipeline/train.py`, Release `model-v1`)

- Versão `unet-v1`: 4 níveis, base 16 canais, 1,94 M parâmetros, entrada com os 18 canais acima, saída
  logit por pixel (suscetibilidade estática; a chuva entra depois, na camada física).
- Perda: BCE com alvo suave + Dice na máscara. AdamW (lr 2e-3, decaimento 1e-4, cosseno), lote 16,
  giros e espelhos, semente 0, parada antecipada pela perda de validação (paciência 6), limite de 5 h.
- Métricas (`metrics.json`): IoU (predição > 0,5 contra alvo > 0,05), AUC, IoU em área construída
  (lc_built > 0,1), na validação e no Guaíba reservado. ONNX opset 17 conferido com onnxruntime.
- Treino local de 25/12 (CPU, 4 núcleos, 5 min, dataset com blocos de 3°): validação IoU 0,22, AUC 0,88;
  Guaíba IoU 0,08, AUC 0,77. Resultado preliminar, ainda fraco fora da área de treino.

## Release model-v1 (Actions, 25/12)

- 17 min, melhor época 25. Validação: IoU 0,247 (limiar 0,5), AUC 0,90, IoU em área construída 0,03.
  Guaíba: IoU 0,109, AUC 0,84, área construída 0,01.
- Diagnóstico (26/12): o alvo suave faz a rede prever a fração de água (média de p = 0,02 contra 6% de pixels
  positivos), então quase nada passa de 0,5. Com limiar 0,1 o mesmo modelo dá IoU 0,32 na validação e 0,17 no
  Guaíba. Na previsão, com as classes 0,3 / 0,5 / 0,7, o v1 marca pouquíssima área.

## unet-v2 (26/12)

- Mesma rede e mesmos 18 canais. Mudanças: alvo binário (gsw_episodic > 0,05), `pos_weight` 3 na BCE,
  escolha da época e do limiar pelo melhor IoU de validação (limiares de 0,05 a 0,95), limiar em
  `metrics.json` (`threshold`). A previsão usa esse limiar para a classe baixa (docs/manifest.md).
- Teste local (CPU, 4 núcleos, 14 épocas, 6,5 min, dataset-v1): melhor época 12, limiar 0,55.
  Validação IoU 0,473, AUC 0,95, área construída 0,368. Guaíba IoU 0,407 (0,431 com limiar 0,2), AUC 0,88,
  área construída 0,292.
- Treino oficial: workflow `train` com as entradas padrão (tag `model-v2`, 40 épocas).
- Limite: o rótulo é água observada (JRC GSW), não mancha de cheia; o v7 deu IoU 0,68 contra a mancha de
  maio/2024, comparação feita na validação (docs/validacao.md).

## Release model-v2 (Actions, 26/12) e decisão de 27/12

- Actions: 33 min, melhor época 22, limiar 0,65. Validação IoU 0,481, AUC 0,953, área construída 0,383.
  Guaíba reservado: IoU 0,414 (0,436 com limiar 0,25), AUC 0,88, área construída 0,289.
- Validação contra a cheia observada (`validate-latest`, EMSR720, 47 km² observados dentro da AOI):
  U-Net + física 0,371 (fração 0,05, limiar 0,65), HAND <= 5 m 0,383, só física 0,390. Com o limiar da classe
  baixa em 0,3, a U-Net + física dá 0,400 (área construída 0,688). A diferença para o HAND é pequena e vem de
  um único trecho do Taquari: `validation-v2` ainda não contém Porto Alegre, Canoas nem Eldorado do Sul.
- **Decisão (27/12): não retreinar.** A validação não mostra um erro claro da rede que um novo treino corrija:
  o ganho aparece mudando o limiar (0,65 foi escolhido pela água do JRC, que é mais estreita que uma cheia), e
  escolher limiar ou volume por um evento de 47 km² seria ajustar ao próprio teste. O que falta é mancha
  observada completa (Porto Alegre e um evento fora do RS).
- **Mudança na previsão**: o manifest marca `provisional: true` até a validação ter pelo menos 200 km² de
  mancha observada e a U-Net + física passar o HAND por 0,02 de IoU em todos os eventos (`summary` de
  `results.json`). O site explica o motivo. `validate.py` passou a testar os limiares 0,3 / 0,4 / 0,5 além do
  limiar do modelo, para a decisão seguinte.
- Próximo passo proposto: completar a mancha de maio/2024 (Copernicus EMS por AOI de Porto Alegre ou o Global
  Flood Monitoring do Copernicus) e então decidir entre baixar o limiar da classe baixa para 0,3 ou combinar
  U-Net e HAND. Treino novo só se, com a mancha completa, a U-Net perder do HAND em área construída.
