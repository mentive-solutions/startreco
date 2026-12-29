# StarTreco

Previsão de inundação no Brasil: chuva prevista (Open-Meteo) → U-Net → camada física.
Projeto da Mentive, gratuito e sem fins comerciais. Protótipo em teste: não substitui a Defesa Civil.

Site: https://mentive-solutions.github.io/startreco/

## Como funciona

1. **Dados estáticos** (`pipeline/data_static.py`, workflow `data-static`): relevo (Copernicus DEM), drenagem
   (direção de fluxo, área a montante, HAND), cobertura da terra (ESA WorldCover), solo (SoilGrids) e atributos
   da bacia a montante de cada pixel, numa grade única do Brasil de 30" (~0,9 km).
2. **Rótulos** (`pipeline/labels.py`, workflow `labels`): água observada do JRC Global Surface Water
   (fração de cada pixel com água às vezes, 1984-2021). O servidor do JRC GloFAS ficou fora do ar em dez/2026.
3. **U-Net** (`pipeline/train.py`, workflow `train`): aprende a suscetibilidade estática (onde a água costuma
   chegar) a partir dos dados estáticos; a chuva entra pela camada física.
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

Copernicus DEM GLO-90 (ESA), ESA WorldCover 2021 (CC BY 4.0), ISRIC SoilGrids 2.0 (CC BY 4.0), JRC Global
Surface Water, Copernicus Emergency Management Service (validação), Open-Meteo (CC BY 4.0), IBGE,
OpenStreetMap (ODbL). Licenças e limites conhecidos na página Sobre do site. Plano técnico: Notion, MENTIVE - StarTreco > Plano v2.

## Licença

O StarTreco é gratuito, e ninguém pode cobrar por ele. O código é público e pode ser usado, copiado e adaptado sem fins comerciais, inclusive
por órgãos públicos, Defesa Civil, escolas, universidades e entidades beneficentes.

- Código: [PolyForm Noncommercial 1.0.0](LICENSE).
- Pacotes de área, previsões e modelos: [CC BY-NC-SA 4.0](LICENCA-DADOS.md), com os créditos das fontes.

Os dados de terceiros continuam com as licenças deles. A API gratuita do Open-Meteo, usada na previsão diária, é só para uso não comercial.

## Testes do site

```bash
cd web && npm install && npx playwright install chromium
npx playwright test        # e2e/: desktop e celular, com IBGE, Open-Meteo, mapa e previsão simulados
npm run lighthouse         # Lighthouse no perfil de celular (relatório em web/lighthouse/)
```

No GitHub, o workflow `web-tests` roda os dois a cada push em `web/`.
