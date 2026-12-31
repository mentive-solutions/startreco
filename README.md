# StarTreco

Mostra onde pode alagar nos próximos 10 dias, com detalhe de 30 metros, em 268 cidades: as da bacia do Guaíba (RS) e as da bacia do
rio Chopim (PR), com Francisco Beltrão. No resto do Brasil há uma previsão com menos detalhe, de 0,9 km. Projeto da Mentive, gratuito e sem fins comerciais. Protótipo em teste: não substitui a Defesa Civil.

Site: https://startreco.mentive.com.br/

## Previsão por cidade, a 30 m (página inicial)

1. **A cada 3 horas** (`pipeline/previsao_30m.py`, workflow `previsao30`): em cada bacia, a chuva do Open-Meteo vira água nos trechos de rio, dia a dia, com o
   solo, a evaporação e a água que vem de cima. As medidas da ANA corrigem a conta. Sai o nível da água de cada trecho nos próximos 10 dias.
2. **Uma vez só, no PC** (`pipeline/export_areas.py`): relevo sem os prédios e drenagem, em pacotes pequenos por área. No Guaíba, também a
   suscetibilidade da U-Net.
3. **No navegador** (`web/src/motor/`): ao abrir uma cidade, o aparelho junta os dois e desenha os 10 dias. Não há servidor. Se nada
   está previsto nela, o relevo nem é baixado.

As bacias estão em `web/public/regioes.json`. Como preparar e publicar outra: `docs/regioes.md`.

Passo a passo, medidas e limites em `docs/ESTADO.md` (Reconstrução a 30 m) e `docs/validacao.md`.

## Previsão nacional, a 0,9 km (`nacional.html`)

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
6. **Página** (`web/nacional.html`): mapa do Brasil, busca de estado ou município, linha do tempo de 16 dias.

## Rodar localmente

```bash
pip install -r requirements.txt
python -m pytest -q pipeline/tests
python pipeline/data_static.py --out out/static --bbox -52 -31 -50 -29   # recorte de teste
cd web && npm install && npm run dev
```

## Fontes e créditos

ANADEM (UFRGS e ANA, CC BY 4.0), ANA (vazão e nível dos rios), Google Open Buildings 2.5D (CC BY 4.0), manchas da UFRGS (CC BY 4.0), NASA POWER,
Copernicus DEM (ESA), ESA WorldCover 2021 (CC BY 4.0), ISRIC SoilGrids 2.0 (CC BY 4.0), JRC Global
Surface Water, Copernicus Emergency Management Service (validação), Open-Meteo (CC BY 4.0), IBGE,
OpenStreetMap (ODbL). Licenças e limites conhecidos na página Sobre do site. Lista completa em
`docs/ESTADO.md`.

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
npm run build && npm run lighthouse   # Lighthouse no perfil de celular (relatório em web/lighthouse/)
```

No GitHub, o workflow `web-tests` roda os dois a cada push em `web/`.
