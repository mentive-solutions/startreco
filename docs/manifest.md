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
    {"date": "2026-12-25", "image": "2026-12-25.png", "summary": "2026-12-25.json"}
  ]
}
```

- `bounds`: oeste, sul, leste, norte da imagem (EPSG:4326, mesma grade de 30" do pipeline).
- `image`: PNG RGBA, transparente onde não há ameaça; cores: baixa `#fde68a`, média `#f59e0b`, alta `#b91c1c`.
- `summary` (opcional): `{ "estados": {"RS": {"area_km2": 120.5, "frac": 0.0004}}, "municipios": {"4314902": {...}} }`.
- `provisional: true` quando a camada vem só da física, sem a U-Net treinada.
