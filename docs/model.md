# Modelo (U-Net)

Ainda não treinado. A tarefa "Implementar a U-Net" define aqui os canais de entrada, a versão e as métricas.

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
