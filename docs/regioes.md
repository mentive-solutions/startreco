# Regiões do mapa de 30 m

Uma região é uma bacia fechada: toda a água que chega às cidades dela cai dentro dela. O que muda de uma para outra fica em
`pipeline/startreco/regioes.py`; o resto do pipeline é o mesmo. As opções de cada etapa estão no começo de cada arquivo.

| Região | Área | Cidades | Onde ficam os pacotes |
| --- | --- | --- | --- |
| `guaiba`: bacia do Guaíba (RS) | 86.535 km² | 248 | neste site: Release `areas30-v1` |
| `chopim`: bacia do rio Chopim (PR e SC), com o rio Marrecas e Francisco Beltrão | 7.479 km² | 20 | [startreco-sul](https://github.com/mentive-solutions/startreco-sul): Release `chopim-v1` |

## Como preparar uma região

Testado num PC com 32 GB de memória. Uma bacia como a do Guaíba ocupa uns 5 GB em disco; a do Chopim é onze vezes menor.

1. **Cadastrar** em `regioes.py`: código da bacia na ANA, um ponto dentro dela, a grade, a foz e os postos com vazão diária.
2. **Preparar o terreno** (`chopim` é o exemplo; `relevo`, `cobertura` e `solo` podem rodar ao mesmo tempo):
   ```bash
   python pipeline/data_static_30m.py fontes --regiao chopim    # depois relevo, cobertura, solo, drenagem, predios e conferir
   python pipeline/labels_cheias.py agua --regiao chopim
   python pipeline/physics_30m.py --regiao chopim
   ```
3. **Ajustar a vazão** aos rios medidos, com 2006 a 2017, e conferir em 2018 a 2025:
   ```bash
   python pipeline/vazao_30m.py chuva --regiao chopim           # depois postos, onda, calibrar, conferir, correcao e comum
   ```
   O `calibrar` só mostra e grava os valores em `parametros.json`. Quem decide usar passa os números para o `param` da região.
4. **Fazer o mapa e conferir:**
   ```bash
   python pipeline/validate_30m.py susc --regiao chopim         # depois risco, se o Serviço Geológico mapeou alguma cidade
   ```
5. **Exportar e prever:**
   ```bash
   python pipeline/export_areas.py ladrilhos --regiao chopim    # depois municipios, motor, conferir e pacote
   python pipeline/previsao_30m.py --motor out/chopim/motor30/motor30.npz --out out/chopim/previsao30
   python pipeline/cidades_30m.py --areas out/chopim/areas30 --previsao out/chopim/previsao30
   ```

### O que olhar antes de aceitar

- `data_static_30m.py conferir`: nenhum buraco na bacia e a área da drenagem igual à do limite da ANA (no Chopim, 7.484 contra 7.509 km²).
- **Chuva anual contra vazão anual em cada posto.** Se a parte da chuva que vira rio foge muito da dos vizinhos, a curva do posto está errada: deixar
  de fora. Se todos pedem mais água do que choveu, a chuva da NASA está baixa ali: medir contra o Open-Meteo e usar `chuva_vezes`.
- **Ajuste encostado no limite de uma faixa** é sinal de erro nos dados, não de um rio diferente.
- **Rio encaixado ou de planície?** Comparar a subida da água na régua com a do mapa. Em rio encaixado, usar `calha`.
- **A U-Net foi treinada no Guaíba.** Se ela dá valores baixos dentro de uma área que se sabe que alaga, usar `unet=False`.
- **Córregos dentro da cidade.** Só é rio quem recebe água de 10 km² ou mais. Com `corregos=0.5`, os menores entram numa camada à parte, no máximo em
  laranja, e os pacotes crescem uns 60%.
- **Uma cheia conhecida contra um mapa de outra origem**: estudo, área de risco do Serviço Geológico ou fotos da Defesa Civil.
- **Obras contra cheias** (túnel, dique, barragem de contenção) não estão no relevo. Listar e avisar no site.

## Como publicar uma região

O site e as rotinas não conhecem nenhuma região pelo nome: tudo sai da lista `web/public/regioes.json` (campos em `docs/manifest.md`). Os pacotes de
relevo ficam num repositório de dados por região do Brasil, e a bacia vai para aquele onde o rio dela termina. O do Sul é o
[startreco-sul](https://github.com/mentive-solutions/startreco-sul).

1. **Release no repositório de dados**, com o `areas30.tar.gz` e o `motor30.npz` de `out/<região>/release30/`. O nome leva a versão: `chopim-v1`.
2. **Uma linha no `pacotes.txt`** desse repositório. O workflow `pages` de lá publica os pacotes. Conferir que o `areas.json` abre no endereço.
3. **Uma entrada em `web/public/regioes.json`**, por PR. No merge, o `previsao30` calcula a região na hora, e o site passa a mostrá-la em poucos minutos.

Pacotes novos de uma região que já está no ar vão numa versão nova (`chopim-v2`), com as duas no `pacotes.txt`. O PR troca `areas` e `release` juntos: o
mapa e a previsão mudam de uma vez, e quem está com a página aberta não perde os arquivos antigos. Depois, a versão velha pode sair.

**Quando um repositório encher** (1 GB por site no GitHub Pages; o workflow para em 900 MB), a próxima bacia vai para outro, como `startreco-norte-2`. Só
o endereço na lista muda.

**Cidade na divisa de duas bacias**: cada região a traz com a parte que é dela, e o site junta os dois mapas. Nenhuma cidade está nesse caso ainda; o
teste usa uma inventada. A cor dela na lista e no mapa do estado é a da parte com mais alagamento; a soma aparece ao abrir a cidade.

## Bacia do rio Chopim (30/12/2026)

O rio Marrecas passa por Francisco Beltrão e deságua no Santana, que deságua no Chopim, que deságua no Iguaçu. A região é a bacia do Chopim inteira,
com nascentes em Palmas. O Marrecas tem 854 km², e o Santana, 1.752. As medidas estão em `docs/validacao.md`.

### O que precisou mudar em relação ao Guaíba

| Diferença | O que apareceu | O que foi feito |
| --- | --- | --- |
| Rio encaixado | O modelo enchia a várzea a partir da água do rio no relevo. No Marrecas, a cheia comum já corre 4 m acima do nível normal sem sair da calha | `calha`: a várzea enche a partir do alto do barranco |
| Bacia pequena | Um só atraso de encosta, bom para o Chopim, apagava as cheias do Marrecas, que duram um dia | encosta e rio ajustados juntos, com peso 3 para Beltrão |
| Chuva da NASA baixa | 12 a 17% abaixo do Open-Meteo, que é a chuva da previsão | `chuva_vezes=1.15` no ajuste |
| Posto de Marmeleiro (65948000) | 86% da chuva viraria rio, contra 59 a 66% nos outros | fora do ajuste e da previsão |
| U-Net | Mediana perto de 1% dentro da área que alaga em Beltrão: apagaria 90% dela | `unet=False`: o mapa é só o da física |
| Córregos | Dois dos oito setores de risco de Beltrão ficam em córregos de 0,7 e 1,7 km², fora do mapa dos rios | `corregos=0.5`: camada à parte (abaixo) |
| Sem lago | O Guaíba tem o nível do lago; aqui não há | lago opcional em todas as etapas |

A calha não foi aplicada ao Guaíba. As réguas de lá também sobem mais do que o mapa supõe (em Rio Pardo, 4,1 m acima da cheia comum, contra 3,1 m com
calha), então vale testar. Muda o mapa que está no ar e pede nova calibração.

### A camada dos córregos

- **Separada da dos rios**, com barreira, trechos e água só dela. O mapa dos rios sai idêntico com ou sem ela.
- **A água é a da bacia do próprio córrego**, pelo mesmo balanço diário. Ela não entra de novo no rio, que já a conta.
- **Vale o pico, não a média do dia**: a fórmula de Fuller (1914) dá 3,7 vezes a média num córrego de 1 km² e 2,3 num de 10. A cheia comum recebe o mesmo
  fator.
- **A cor para no laranja** (`physics30.TETO_CORREGO`). Um córrego enche em uma ou duas horas, com chuva local. A conta é por dia, e os pontos de chuva
  ficam a uns 50 km um do outro: o mapa diz bem onde pode alagar, e mal quando.
- **Quantas vezes aparece**: com a chuva de 1996 a 2025, cada córrego passa da calha em 0,5 dia por ano, em média. A água deles subiu no máximo 3,8 m, e
  por isso a camada vai até 5 m.

### Limites

- **O túnel de contenção de Francisco Beltrão não entra na conta.** Ele funciona desde dezembro de 2024 e desvia até 310 m³/s. O mapa mostra a cidade
  sem ele, e por isso tende a marcar mais alagamento no centro do que deve haver. É o lado seguro, e a página da cidade avisa (`avisos`, na lista de
  regiões).
- A conta é por dia. Chuva forte de poucas horas no Marrecas pode passar mais alta do que o previsto.
- Os picos saem mais baixos do que os medidos até a régua reagir (`docs/validacao.md`).
- O alagamento de rua por drenagem não aparece, nem o de córregos com menos de 0,5 km² de bacia.
- A chuva forte e local que enche um córrego pode não aparecer na previsão. Sem laranja não quer dizer sem risco.
- Não há mancha de satélite de uma cheia em Beltrão: ela sobe e desce em um dia, e o Sentinel-2 passa a cada cinco, em geral com nuvem depois de chuva forte.

### Fontes próprias da região

| Dado | Fonte | Licença |
| --- | --- | --- |
| Limite da bacia e rios | ANA, por serviço de mapas: limite da BHO 6 e rios da BHO 2017 5K | "O acesso ao dado é livre", sem licença com nome; citar a ANA |
| Áreas de risco de Francisco Beltrão | Serviço Geológico do Brasil, 2013, https://rigeo.sgb.gov.br/handle/doc/20126 | usadas só para conferir; nada derivado é publicado |
| Níveis das cheias de 2 a 100 anos no centro | Farias e Mendonça (2019), HEC-RAS com curvas de nível de 1 m, revista Physis Terrae | artigo científico; usado só para conferir e escolher a altura da calha |
