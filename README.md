# StarTreco

Previsão de inundação no Brasil: chuva prevista (Open-Meteo) → U-Net → camada física.
Projeto da Mentive, sem fins comerciais por enquanto. Protótipo em teste: não substitui a Defesa Civil.

Site: https://mentive-solutions.github.io/startreco/

## Como funciona

1. **Dados estáticos** (`pipeline/data_static.py`, workflow `data-static`): relevo (Copernicus DEM), drenagem
   (direção de fluxo, área a montante, HAND), cobertura da terra (ESA WorldCover), solo (SoilGrids) e atributos
   da bacia a montante de cada pixel, numa grade única do Brasil de 30" (~0,9 km).
2. **Rótulos** (`pipeline/labels.py`, workflow `labels`): mapas de ameaça do JRC para períodos de retorno de
   10 a 500 anos e chuva extrema do CHIRPS (Gumbel por pixel) para ligar chuva a período de retorno.
3. **U-Net**: aprende onde a chuva de cada período de retorno inunda, a partir dos dados estáticos.
4. **Camada física** (`pipeline/startreco/physics.py`, porte do protótipo v7): a água só chega onde o relevo
   deixa (barreira, diques), com limite de volume pela chuva a montante e lâmina mínima de 30 cm.
5. **Previsão diária** (workflow `forecast`): chuva dos próximos 16 dias → camada por dia em `forecast/latest/`.
6. **Site** (`web/`, Vite + MapLibre): mapa do Brasil, busca de estado ou município, linha do tempo.

## Rodar localmente

```bash
pip install -r requirements.txt
python -m pytest -q pipeline/tests
python pipeline/data_static.py --out out/static --bbox -52 -31 -50 -29   # recorte de teste
cd web && npm install && npm run dev
```

## Fontes e créditos

Copernicus DEM GLO-90 (ESA), ESA WorldCover 2021, ISRIC SoilGrids 2.0, JRC Global Flood Hazard Maps,
CHIRPS 2.0 (UCSB/CHC), Open-Meteo, IBGE, OpenStreetMap. Plano técnico: Notion, MENTIVE - StarTreco > Plano v2.
