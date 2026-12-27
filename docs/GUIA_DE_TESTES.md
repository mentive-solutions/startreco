# Guia de testes do StarTreco (a partir de 28/12/2026)

Site: https://mentive-solutions.github.io/startreco/

O StarTreco mostra, para cada um dos próximos 16 dias, as áreas do Brasil onde a chuva prevista pode levar
água além de 30 cm. É um protótipo: o objetivo destes testes é achar o que está errado, não confirmar que
está certo.

## Antes de começar

- A previsão é refeita todo dia às 06h (Brasília). Na caixa do painel aparece "Atualizada em …" e o modelo
  usado. Se a data for de ontem ou antes, o run do dia falhou: anote isso primeiro.
- Enquanto a validação contra cheia observada não estiver completa, o painel mostra o aviso **Camada
  provisória** com o motivo. Isso é esperado nesta fase.
- Teste no celular e no computador. No celular, o mapa usa a imagem em quatro partes.

## Como usar

1. **Busca:** digite um estado ou município e escolha da lista ("Porto Alegre - RS", "Rio Grande do Sul
   (estado)"). Clique em Ver. O mapa vai até a região e desenha o contorno.
2. **Linha do tempo:** arraste o controle "Dia da previsão" ou clique numa barra do gráfico. No gráfico, as
   setas do teclado trocam o dia; Home e End vão ao primeiro e ao último.
3. **Painel da região:** barras azuis = chuva prevista por dia (mm); linha vermelha = % da área da região
   com ameaça. Abaixo: a área com ameaça no dia escolhido e, para estados, os 5 municípios com mais área
   (clique num nome para ir até ele). "Baixar resumo da região (CSV)" baixa a série de 16 dias.
4. **Sobre:** botão no topo, com como funciona, limites e licenças.

## O que conferir

- A camada troca de verdade quando o dia muda, sem piscar em branco e sem ficar presa num dia.
- As cores seguem a legenda (baixa, média, alta) e aparecem só em terra: rio, lago e represa não devem ficar
  coloridos (correção de 27/12).
- Dia com muita chuva no gráfico deve ter mais área com ameaça que um dia seco na mesma região (o efeito
  aparece com até alguns dias de atraso, porque o modelo usa a chuva acumulada de 5 dias).
- Os números do painel batem com o que se vê no mapa (região sem cor = "Nenhuma área com ameaça").
- O CSV abre no Excel ou no Sheets, com uma linha por dia.
- Mensagens de erro claras quando a internet falha (desligue o Wi-Fi e busque uma região).

## Casos sugeridos

| # | Onde | Por que | O que esperar |
| --- | --- | --- | --- |
| 1 | Porto Alegre - RS | Referência da validação (maio/2024) e bacia fora do treino | Cor nas margens do Guaíba e do Jacuí, nada no centro alto da cidade |
| 2 | O estado com mais chuva no gráfico nos próximos dias (comece por Rio Grande do Sul e Paraná) | Chuva forte prevista | A área com ameaça sobe depois dos dias de chuva e cai depois; os municípios do topo ficam perto de rios |
| 3 | Foz do Iguaçu - PR | Represa de Itaipu e o rio Paraná | A represa e o rio não ficam coloridos; só as margens baixas, se houver chuva |
| 4 | Manaus - AM | Planície do Amazonas na estação chuvosa | Bastante área nas várzeas; anote se parecer exagerado em relação ao que se sabe da cheia atual |
| 5 | Um município do semiárido sem chuva prevista (por exemplo, Petrolina - PE) | Controle negativo | Nenhuma ou quase nenhuma área com ameaça |

## Limites conhecidos

- O modelo aprendeu com água observada por satélite (JRC, 1984-2021), não com manchas de cada cheia.
- A validação só tem, por enquanto, um trecho do Taquari em maio/2024 (47 km²): ainda não mede Porto Alegre.
  Nela, a U-Net com a camada física empata com uma regra simples (terrenos até 5 m acima do rio).
- Grade de cerca de 0,9 km: não mostra ruas nem imóveis.
- A chuva prevista tem incerteza, que cresce com os dias; os últimos dias da linha do tempo valem menos.
- Não considera barragens operando, bombas, comportas nem maré.
- Não substitui a Defesa Civil.

## Como anotar um problema

Crie uma tarefa nova no Notion, no projeto **MENTIVE - StarTreco**, com:

- **Nome:** verbo + o problema (ex.: "Corrigir camada que não troca no dia 5 no celular").
- **Executor:** Duet, se for para o Claude corrigir; Bryam, se for só para registrar.
- **Corpo:** região, dia escolhido, aparelho e navegador, o que esperava, o que viu e, se der, um print.
- **Prioridade:** Alta se o site não abre ou mostra algo enganoso; Média para o resto.
