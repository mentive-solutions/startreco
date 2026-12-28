# Formato da previsão publicada (`forecast/latest/`)

O workflow `forecast` gera uma pasta com um `manifest.json` e uma imagem PNG por dia, publicada pelo
workflow `pages` em `https://mentive-solutions.github.io/startreco/forecast/latest/`.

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
