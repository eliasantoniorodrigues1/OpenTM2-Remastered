# Twisted Metal 2 Remastered

Esse projeto de remaster é focado nos **saudosistas que querem jogar o jogo clássico do PlayStation 1, mas com um
gráfico melhorado**. A jogabilidade, as fases, os personagens, as armas e a física continuam exatamente como no
Twisted Metal 2 de 1996. O que muda é a imagem: texturas redesenhadas em alta resolução, carros com modelos 3D novos,
iluminação moderna e telas em HD.

O remaster é um fork do [OpenTM2](https://github.com/Tokatta007/OpenTM2), o port para PC que recompila o código
original do jogo a partir do seu próprio disco. Por isso tudo o que o OpenTM2 oferece continua aqui: online, tela
dividida, widescreen, Vanilla Plus e mods.

> Nenhum arquivo do jogo vem com este projeto. Você precisa do seu próprio disco de Twisted Metal 2 para PlayStation
> (USA). As texturas e os modelos em HD são gerados no seu computador a partir do seu disco.

## Antes e depois

À esquerda o jogo do PlayStation (1996), à direita o remaster. Capturas no Lenovo Legion Go, com a mesma batalha
roteirizada nas duas versões.

![Los Angeles: as texturas repintadas e o carro novo](docs/images/compare/arena-la.jpg)
![O pôr do sol do estádio](docs/images/compare/arena-sunset.jpg)
![A ponte: pedras, folhagem e o muro em HD](docs/images/compare/arena-bridge.jpg)
![Los Angeles: os prédios e a névoa de distância](docs/images/compare/arena-city.jpg)

A tela de título (animada no jogo, com fogo e brasas) e a abertura, de perto:

![A tela de título](docs/images/compare/title.jpg)
![A abertura sem os blocos do vídeo de 1996](docs/images/compare/intro.jpg)

## O que o remaster muda

### Texturas das arenas em HD
- Todas as texturas de todas as arenas foram ampliadas 4× por IA (4x-UltraSharp) e depois **repintadas** (Z-Image
  Turbo, img2img com uma descrição de cada textura feita pelo Qwen2.5-VL). O resultado tem detalhe novo, mas mantém o
  mesmo desenho e as mesmas cores do original.
- Um atlas de 8192×8192 na placa de vídeo com 424 espaços (1024, 512 e 256 pixels). Cabe cada textura de uma arena
  sem precisar reduzir nenhuma.
- Explosões, fogo, fumaça, o anel de gelo e os mísseis também aparecem em HD.
- Os recortes de sprites (fogo, explosões, grades) têm bordas suaves, sem os "degraus" de pixel do PS1.
- A sombra dos carros é reconstruída suave a partir da original.

### Carros com modelos 3D novos
- O corpo de cada carro é o modelo original do PS1 refeito: as mesmas formas e proporções, com as quinas
  arredondadas, normais suaves, pneus redondos de verdade e a textura original ampliada e retocada em HD. Aparece
  nas batalhas e na seleção de carros. O que o PS1 desenha como sprite (a cabeça em chamas do Sweet Tooth, os feixes)
  continua igual.
- As rodas giram conforme a distância percorrida e as da frente viram nas curvas. Funciona também nos carros
  especiais (o eixo único do Axel, as oito rodas do Minion, carros sem rodas).
- O carro danificado mostra fuligem. A física e as colisões continuam as do jogo original: a mudança é só visual.

### Iluminação e pós-processamento
- A imagem é iluminada de novo a partir do buffer de profundidade: luz do céu e luz principal conforme a direção de
  cada superfície, oclusão de ambiente, névoa de distância na cor do céu, correção de cor cinematográfica e um leve
  aumento de nitidez.
- O HUD fica fora do pós-processamento e continua nítido.

### Vídeos e tela de título
- A abertura (a estrada até o logo) em 1280×960 e 60 FPS: os blocos de compressão do vídeo de 1996 removidos, ampliada
  por IA e com os quadros intermediários criados (RIFE). O som, o tempo e o botão de pular continuam os do disco.
- A tela de título animada em HD: fogo vivo, brasas subindo e um brilho passando pelo logo cromado, em loop
  contínuo. A abertura termina nela.
- Todos os outros vídeos do disco em 1280×960: os finais de cada personagem, a introdução da história e os logos. Os
  blocos de compressão removidos e a imagem ampliada 4× por IA (RealESRGAN). O som e o tempo continuam os do disco.
- **O próprio jogo gera os vídeos em HD** a partir do seu disco: Options → HD Movies, sem instalar nada. Leva cerca de
  30 minutos num Legion Go na qualidade FAST. Os tempos em cada tipo de máquina estão em
  [docs/HD_MOVIES.md](docs/HD_MOVIES.md).

### Desempenho
- Roda travado nos 60 FPS do jogo (59,8) no Legion Go, com tudo isso ligado.

## Plataformas

- **Windows**, como o OpenTM2.
- **Linux e SteamOS** (testado no Lenovo Legion Go). O projeto também compila em Linux e lê imagens de disco `.pbp`.

## Como jogar

1. Compile o projeto (veja "Compilando" abaixo).
2. Na primeira vez, a janela de configuração pede seus discos:
   - **O disco do PlayStation (USA), obrigatório:** uma imagem `.cue` com seus `.bin` (ou `.pbp`).
   - **A versão de PC de 1997, opcional:** deixa os menus mais nítidos.
3. Gere os vídeos em HD dentro do jogo: **Options → HD Movies** ([docs/HD_MOVIES.md](docs/HD_MOVIES.md)).
4. Gere as texturas e os carros em HD a partir do seu disco com as ferramentas em `tools/art/` (veja a seção abaixo)
   e coloque-os na pasta `ui/` do jogo.

Sem os arquivos de HD o jogo roda normalmente, com as texturas do OpenTM2.

### Ligar e desligar

| Variável | Efeito |
|---|---|
| `TM2PC_POSTFX=0` | Desliga o pós-processamento (iluminação, névoa, cor) |
| `TM2PC_HD_CARS=0` | Volta aos carros originais do PS1 |
| `TM2PC_HD_TEXTURES=0` | Volta às texturas originais do PS1 |
| `TM2PC_HD_MOVIES=0` | Volta aos vídeos e à tela de título originais |
| `TM2PC_HD_TINT=1` | Diagnóstico: pinta de verde o que é desenhado em HD |
| `TM2PC_FPS_LOG=1` | Mostra a taxa de quadros no log |

## Gerando o conteúdo em HD

Precisa de Python 3 com Pillow e de um [ComfyUI](https://github.com/comfyanonymous/ComfyUI) com os modelos
4x-UltraSharp e Z-Image Turbo.

```sh
python -I tools/art/hd_upscale.py extract "<disco>.cue" --work WORK
python -I tools/art/hd_upscale.py upscale --work WORK --comfy http://127.0.0.1:8188 --comfy-dir COMFY_DATA
python -I tools/art/hd_upscale.py caption --work WORK
python -I tools/art/hd_upscale.py reimagine --work WORK --comfy http://127.0.0.1:8188 --comfy-dir COMFY_DATA
python -I tools/art/hd_upscale.py pack --work WORK --out "<jogo>/ui/hd_upscaled.bin"
```

Os carros: `tools/art/dmd_dump.py` lê o modelo original de um carro. Para cada carro (`XX` é o código, por exemplo `ST`):
```bash
python -I tools/art/car_original.py work/cars/XX WORK/XX
python -I tools/art/car_faithful_tex.py --car work/cars/XX --dir WORK/XX --comfy-dir COMFY_DATA
blender -b -P tools/art/car_faithful_build.py -- WORK/XX/XX_orig.obj WORK/XX/XX_hd_atlas.png WORK/XX/XX_hd.glb
python -I tools/art/car_faithful.py --car work/cars/XX --glb WORK/XX/XX_hd.glb --out "<jogo>/ui/cars" --menus MENUS
```
`MENUS` vem de `car_faithful.py --extract-menus DISCO MENUS`. `tools/art/car_render.py` mostra o resultado no
Blender. `car_hd_mesh.py` faz o mesmo a partir de um `.glb` gerado por outro meio. Os detalhes de cada ferramenta
estão no começo do seu arquivo.

A abertura: `tools/art/intro_hd.py` (`raw`, `upscale`, `interp`, `encode`) gera `ui/movies/TM2IN.mpg`. A tela de título:
`tools/art/title_anim.py` cria o loop e `intro_hd.py title` gera `ui/movies/TITLE.mpg`. Os outros vídeos:
`intro_hd.py movies "<disco>.cue" --work WORK --out "<jogo>/ui/movies" --comfy-dir COMFY_DATA` (cerca de 1 s por
quadro, umas 5 horas para os 17; parado, continua de onde estava).

A Steam: `tools/art/steam_artwork.py make <jogo>` cria a capa, o banner, o logo e o ícone da biblioteca a partir da
abertura e da tela de título em HD (em `<jogo>/steam_art/`). `steam_artwork.py install <jogo>`, no computador com a
Steam, coloca essas imagens no atalho do jogo (adicionado como "jogo não Steam"). Com a Steam fechada, também troca o
ícone e o nome do atalho para "Twisted Metal 2 Remastered".

O ícone do executável é desenhado do zero por `tools/art/make_icon.py` (sem arte do jogo) e já vem no build.

O que é gerado vem do seu disco: é conteúdo do jogo e não deve ser publicado.

## Compilando

O mesmo processo do OpenTM2: CMake, Ninja, Python 3 e um clang llvm-mingw. Clone com os submódulos:

```sh
git clone --recurse-submodules https://github.com/eliasantoniorodrigues1/OpenTM2-Remastered.git
```

Coloque o seu `SCUS_943.06` do disco do PlayStation em `references/TM2-Decomp/bin/SCUS_94306R.EXE` e:

```sh
cmake -S . -B build/port -G Ninja -DCMAKE_C_COMPILER=<clang do llvm-mingw>
cmake --build build/port
```

A compilação híbrida (a partir do código da decompilação) e os detalhes do runtime estão em
[docs/HYBRID.md](docs/HYBRID.md) e [docs/RUNTIME.md](docs/RUNTIME.md).

## Herdado do OpenTM2

- Online pela internet ou LAN com rollback netcode, navegador de servidores, amigos e playlists.
- Até quatro jogadores em tela dividida e até 16 carros por partida.
- Challenge Matches com modos personalizados, torneios e Survival.
- Widescreen, altas resoluções e HUD personalizável.
- **Vanilla Plus:** correções e melhorias opcionais ([docs/VANILLA_PLUS.md](docs/VANILLA_PLUS.md)).
- **[Balance Changes](BALANCE_CHANGES.md)** e mods: arenas, personagens e skins novos
  ([docs/MODDING.md](docs/MODDING.md)).

## Créditos

- [OpenTM2](https://github.com/Tokatta007/OpenTM2) e a [decompilação do TM2](https://github.com/Tokatta007/TM2-Decomp),
  de Tokatta007 e colaboradores: a base de todo este projeto.
- Cores das equipes: a pintura de cada carro marcada à mão por Gibbers.
- Modelos de IA usados nas ferramentas: 4x-UltraSharp, Z-Image Turbo, Qwen2.5-VL, TRELLIS.

## Licença

O código do OpenTM2 e deste remaster está sob a licença MIT ([LICENSE](LICENSE)). Twisted Metal 2, seu código e seu
conteúdo pertencem aos seus respectivos donos; nenhum arquivo do jogo está incluído e nenhuma licença do jogo é
concedida. Código de terceiros mantém sua própria licença. A fonte dos menus (`assets/fonts/flexure.atlas`) é usada
com permissão da T26: não está coberta pela licença MIT, só pode ser usada no OpenTM2 e em seus derivados, e nenhum
arquivo da fonte Flexure pode ser adicionado ([o aviso](assets/fonts/Flexure-NOTICE.txt)).
