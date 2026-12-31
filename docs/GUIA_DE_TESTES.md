# Guia de testes do StarTreco (a partir de 30/12/2026)

Site: https://startreco.mentive.com.br/

O StarTreco mostra onde a água dos rios pode chegar nos próximos 10 dias, com detalhe de 30 metros, em 248 cidades da bacia do Guaíba (RS) e 20
da bacia do rio Chopim (PR), com Francisco Beltrão.
É um protótipo: o objetivo destes testes é achar o que está errado, não confirmar que está certo.

## Antes de começar

- A previsão é refeita a cada 3 horas, mas o GitHub atrasa as rotinas e pode pular alguma. No resultado aparece "Previsão feita em …". Se a página
  avisar no meio da manhã que a previsão ainda é de ontem, anote.
- O aviso de protótipo com previsão provisória, no rodapé, é esperado.
- Teste no celular e no computador. Um celular simples ajuda mais: o cálculo é feito no aparelho, e isso ainda não foi medido num deles.

## Como usar

1. **Estado:** toque no Rio Grande do Sul ou no Paraná, no mapa, ou escolha na lista. Os outros estados estão em cinza, "em breve".
2. **Cidade:** toque na cidade ou escolha na lista. Vermelho é alagamento previsto em algum dos 10 dias, mais escuro quanto maior a área; azul é
   nada previsto; cinza é em breve. O mapa fica travado até aqui.
3. **Resultado:** aparece "Montando o mapa…" e, em seguida, a cidade inteira com os 10 dias. O zoom e o arraste ficam livres. Troque o dia nos botões
   ou em Reproduzir, e toque num ponto do mapa para ler o que está previsto ali.
4. **Voltar:** do resultado, volta à lista de cidades; dali, ao Brasil. O voltar do navegador também funciona, e o endereço pode ser
   copiado e enviado.

| No mapa do resultado | O que quer dizer |
| --- | --- |
| Vermelho | alagamento previsto |
| Laranja | pode alagar, chance alta: até 200 m da água prevista e até 1,5 m acima dela. No Paraná, também córrego que pode transbordar |
| Amarelo riscado | pode alagar, chance baixa, fique de olho: até 500 m e até 5 m acima |
| Cinza riscado | sem previsão: fora das bacias com previsão |

## O que conferir

- A cor da cidade no mapa do estado combina com o resultado: cidade azul não mostra vermelho em nenhum dia, e os km² da lista são os do pior dia.
- O mapa muda quando o dia muda, e as barrinhas dos botões acompanham.
- O contorno azul é o da cidade, e nada é pintado fora dele.
- As cores seguem os rios e as partes baixas. Morro pintado, ou várzea sem cor ao lado de várzea pintada, é erro: anote o ponto.
- No mesmo rio, a cheia desce: a cidade de cima alaga antes da de baixo.
- O tempo entre tocar na cidade e o mapa aparecer. Num computador, com internet de 9 Mbit/s, vai de 1 a 7 segundos nas cidades com alagamento previsto
  e menos de 1 segundo na maioria das outras.
- Mensagens claras quando a internet falha: na lista de cidades, desligue o Wi-Fi, toque numa cidade em vermelho, ligue de novo e toque em Tentar de
  novo.

## Casos sugeridos

| # | Onde | Por que | O que esperar |
| --- | --- | --- | --- |
| 1 | A cidade com o vermelho mais escuro no dia | É a mais atingida | Os mesmos km² na lista e no pior dia do resultado |
| 2 | Porto Alegre | A maior cidade, com o Guaíba ao lado | Com o Guaíba alto, ilhas e margens baixas alagam primeiro; o alto da cidade fica sem cor |
| 3 | Campo Bom ou Lajeado | Cidades pequenas à beira de rios que sobem rápido | Resultado em 1 segundo ou menos |
| 4 | São Gabriel ou Viamão | Parte da cidade fica fora da bacia | Cinza riscado nessa parte, e as porcentagens só da outra |
| 5 | Francisco Beltrão | Cheia rápida, córregos e um túnel que a conta não vê | O aviso do túnel no resultado; laranja, e nunca vermelho, nos córregos |
| 6 | São Paulo (estado) | Ainda sem previsão detalhada | "Em breve", com o caminho para o mapa nacional |

A melhor conferência é depois da chuva: anote o que o mapa previa e compare com o que aconteceu, com o nível dos rios (ANA) e com os avisos da Defesa
Civil.

## Limites conhecidos

- A previsão de chuva muda em poucas horas, e o erro dela ainda não foi medido. Os últimos dias valem menos.
- Cheias extremas saem menores do que são. No teste com maio de 2024, parte do Centro Histórico de Porto Alegre alagou e não foi marcada.
- Bueiros e a rede de esgoto da chuva não entram na conta: uma rua pode alagar mesmo sem cor no mapa.
- Diques, muros e bombas podem segurar a água ou falhar, e mudar o resultado.
- Não substitui a Defesa Civil. Emergência: 199 (Defesa Civil) ou 193 (Bombeiros).

## O mapa nacional

O link "Ver o mapa nacional, com menos detalhe" aparece na tela do Brasil e nos estados sem previsão detalhada. Ele abre a previsão anterior, do
país todo, com grade de cerca de 0,9 km e linha do tempo de 16 dias. No Rio Grande do Sul e no Paraná ela pode discordar da previsão por cidade: vale a por
cidade.

O que conferir nele:

- A busca leva à região e desenha o contorno; o controle "Dia da previsão" troca a camada.
- Rio, lago e represa não ficam coloridos.
- Um município do semiárido sem chuva prevista (por exemplo, Petrolina - PE) tem nenhuma ou quase nenhuma área com ameaça.

## Como anotar um problema

Crie uma tarefa nova no Notion, no projeto **MENTIVE - StarTreco**, com:

- **Nome:** verbo + o problema (ex.: "Corrigir mapa que não troca no dia 5 no celular").
- **Executor:** Duet, se for para o Claude corrigir; Bryam, se for só para registrar.
- **Corpo:** o endereço da página (ele guarda a cidade), o dia escolhido, aparelho e navegador, o que esperava, o que viu e, se der, um print.
- **Prioridade:** Alta se o site não abre ou mostra algo enganoso; Média para o resto.
