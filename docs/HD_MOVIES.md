# Vídeos em HD gerados no seu computador

Os vídeos do Twisted Metal 2 (a abertura, a introdução da história, os logos e o final de cada personagem) têm
320×240 e 15 quadros por segundo, com os blocos de compressão da época. O remaster gera uma versão em 1280×960 de
cada um **no seu computador, a partir do seu disco**: nenhum vídeo do jogo é baixado nem distribuído.

## Como gerar

No jogo: **Options → HD Movies**.

1. Escolha a qualidade em **Quality**:
   - **FAST**, o modelo leve (realesr-animevideov3). Rápido, bom para portáteis e computadores sem placa de vídeo.
   - **BEST**, o modelo completo (RealESRGAN x4plus). O mais nítido, mas pesado sem uma placa de vídeo dedicada.
2. Escolha **Make HD movies**. A descrição mostra o vídeo da vez, a porcentagem e o tempo que falta.
3. Deixe o menu aberto enquanto gera:
   - Sair do menu para; da próxima vez continua de onde parou. Perde no máximo os últimos 8 segundos de vídeo.
   - Gerar só com o menu aberto garante que a geração nunca disputa a placa de vídeo com uma partida.

Cada vídeo pronto passa a tocar no lugar do original. Se mudar a qualidade no meio, os vídeos já prontos ficam como
estão, e o vídeo que estava sendo feito recomeça na qualidade nova.

**Na primeira vez**, o jogo baixa o [Real-ESRGAN ncnn-vulkan](https://github.com/xinntao/Real-ESRGAN):
- é o programa que amplia as imagens (45 MB, licença BSD);
- vem da página de releases oficial dele e fica em `tools/realesrgan/`;
- depois disso não precisa mais de internet.

**Espaço:**
- os 18 vídeos ocupam cerca de 1,4 GB em `ui/movies/`;
- durante a geração usa mais uns 50 MB em `ui/movies/work/`, que são apagados no fim.

**Precisa de uma placa de vídeo com Vulkan.** Qualquer placa integrada dos últimos ~10 anos serve:
- Intel HD/UHD/Iris a partir da 6ª geração;
- AMD Radeon/Vega/RDNA;
- NVIDIA GeForce 600 em diante.

No Windows sem nenhuma placa com Vulkan, a geração para com o aviso "the upscaler made no pictures". No Linux e no
SteamOS, o Mesa tem um Vulkan por software (llvmpipe) que roda na CPU, mas é bem mais lento (veja a tabela).

## Quanto tempo leva

São 16.512 quadros no total (os 18 vídeos). O tempo por quadro inclui tudo:
- ler o vídeo do disco;
- ampliar 4×;
- codificar em MPEG-1.

| Máquina | Placa de vídeo | FAST | BEST |
|---|---|---|---|
| Lenovo Legion Go (Ryzen Z1 Extreme), SteamOS, jogo pelo Proton | Radeon 780M integrada | 0,108 s/quadro → **29 min 43 s** | 2,36 s/quadro → **~10 h 50 min** |
| PC sem placa de vídeo: Ryzen 5 5500, Linux, Vulkan por software (llvmpipe) | nenhuma | ~1,16 s/quadro → **~5 h 20 min** | ~31 s/quadro → **~6 dias** |
| PC com placa dedicada: Ryzen 5 5500 + GeForce RTX 3060 12 GB, Linux | RTX 3060 | ~0,075 s/quadro → **~21 min** | ~0,47 s/quadro → **~2 h 10 min** |

Como os números foram medidos (dezembro de 2026, com o jogo v1.1.3 do remaster):

- **Legion Go, FAST:** os 18 vídeos inteiros pelo jogo (`--make-hd-movies fast`), no perfil de energia padrão do
  SteamOS.
- **Legion Go, BEST:** medido em dois vídeos (269 quadros) e estendido ao total. A velocidade por quadro é a mesma
  em todos os vídeos.
- **CPU apenas e RTX 3060:** a ampliação medida sozinha, com o mesmo programa e quadros do disco, mais 0,03 s por
  quadro de leitura e codificação (medido no Legion Go). Na RTX, a medição usou o arranjo do jogo: blocos de 120
  quadros, dois ampliadores juntos no FAST e um no BEST.
- Na RTX 3060 o FAST fica perto do Legion Go porque a placa passa a maior parte do tempo esperando. Ler, codificar e
  iniciar o ampliador a cada bloco pesam mais que a ampliação. Já o BEST é cerca de 5× mais rápido que no Legion Go.

Em outra máquina, o tempo que falta aparece na própria tela de **HD Movies** depois do primeiro bloco de 8
segundos de vídeo.

Para estimar outra máquina:
- uma placa dedicada atual faz o BEST em poucas horas; no FAST a diferença para uma integrada é pequena;
- um Steam Deck deve levar por volta do dobro do Legion Go, já que a placa dele é mais fraca;
- um notebook com Intel UHD comum fica perto do Steam Deck ou abaixo dele.

## Linha de comando

Também dá para gerar sem abrir o jogo (o progresso sai no terminal e no `OpenTM2.log`):

```sh
OpenTM2.exe --game "<disco>.cue" --make-hd-movies fast
OpenTM2.exe --game "<disco>.cue" --make-hd-movies best
```

| Variável | Efeito |
|---|---|
| `TM2PC_HD_MOVIES_ONLY=YOUWON,AXEL` | Só esses vídeos (testes e medições) |
| `TM2PC_HD_MOVIES_TIMES=1` | Escreve no log o tempo de cada bloco: leitura, ampliação e codificação |
| `TM2PC_HD_MOVIES_PAR=N` | Quantos ampliadores rodam juntos (padrão: 2 no FAST, 1 no BEST) |
| `TM2PC_HD_MOVIES=0` | Toca os vídeos originais do disco, mesmo com os HD gerados |

## Como funciona

Fica em `src/runtime/hd_movies.c` e `src/runtime/mpeg1_enc.c`. Cada vídeo do disco é processado em blocos de 120
quadros (8 segundos de vídeo):

1. Os quadros são lidos do disco e decodificados como o jogo faz (`mdec.c`), depois gravados como PNG.
2. O `realesrgan-ncnn-vulkan` amplia cada quadro 4×, para 1280×960. A saída é JPEG: no Windows, gravar PNG desse
   tamanho leva 0,25 s por quadro, mais que a própria ampliação.
3. Um codificador MPEG-1 próprio (`mpeg1_enc.c`) grava o bloco:
   - quadros intra, cada um seguido de uma repetição (um quadro P que só copia o anterior). Assim os 15 quadros por
     segundo do disco viram os 30 que o MPEG-1 aceita;
   - as tabelas de códigos vêm das árvores do próprio decodificador do jogo (pl_mpeg), então os dois concordam;
   - o resultado foi conferido com o pl_mpeg e com o ffmpeg.
4. Com todos os blocos prontos, eles viram `ui/movies/<NOME>.mpg`. O arquivo é gravado como `.part` e renomeado, então
   nunca fica meio vídeo com o nome final. O jogo toca esse arquivo no lugar das imagens do disco; o som, o tempo e o
   botão de pular continuam os do disco.

Detalhes:
- A etapa de desblocagem das primeiras versões HD (o `spp` do ffmpeg em `tools/art/intro_hd.py`) ficou de fora: o
  Real-ESRGAN já remove os blocos do MDEC quase tão bem.
- Os vídeos da abertura e da tela de título feitos com `tools/art/intro_hd.py` (com quadros intermediários e o
  loop animado) continuam melhores. O gerador não sobrescreve um vídeo que já existe.
