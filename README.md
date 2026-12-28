# pulso

Visualizador de música para o terminal, desenhado na GPU.

![Cena cordilheira rodando no terminal](docs/cordilheira.webp)

O pulso escuta o que está saindo na caixa de som, desenha a cena com shaders OpenGL e converte cada quadro em
caracteres coloridos, com 2×3 "pixels" por caractere. As cores podem vir da capa do álbum que está tocando.

## Cenas

| | |
|---|---|
| **1 · neon** ![neon](docs/neon.webp) | **2 · orbe** ![orbe](docs/orbe.webp) |
| **4 · túnel** ![túnel](docs/tunel.webp) | **5 · fumaça** ![fumaça](docs/fumaca.webp) |

A cena **3 · cordilheira**, a do topo, é a padrão.

> ⚠️ Algumas cenas piscam forte na batida. Cuidado se você tem sensibilidade a luz piscando.

## Instalação

Precisa de Linux com PipeWire, OpenGL 3.3, uma sessão gráfica (X11 ou Wayland com XWayland) e Python 3.

```sh
sudo apt install python3-numpy python3-pil python3-gi libsdl2-2.0-0 pipewire-bin   # Ubuntu/Debian
git clone https://github.com/mataroh/pulso.git
cd pulso
./install.sh
```

O instalador só cria o comando `pulso` em `~/.local/bin` e um atalho no menu de apps, os dois apontando para esta
pasta. Para remover: `./install.sh --remove`.

O terminal precisa de cores de 24 bits e dos sextantes do Unicode 13. Testado no Tilix (VTE 0.84).

## Uso

```sh
pulso          # no terminal
pulso -c 5     # começa em outra cena
pulso -a       # troca de cena sozinho
pulso -j       # em janela própria, com resolução cheia
pulso --demo   # som sintético, para testar sem música
```

| Tecla | O que faz |
|---|---|
| `1` a `5`, espaço, `←` `→` | troca de cena |
| `C` | cores: capa do álbum, neon, brasa, aurora, ácido, gelo |
| `↑` `↓` | sensibilidade |
| `A` | troca automática de cena |
| `T` | liga/desliga o nome da música |
| `F` | tela cheia (só no modo janela) |
| `H` / `Q` | ajuda / sair |

**Dica:** diminua a fonte do terminal (`Ctrl` `-`) para a imagem ficar mais nítida.

## Personalizar

- **Velocidade:** `SPEED`, no começo de [`pulso/app.py`](pulso/app.py). A chave é o índice da cena, a partir do zero.
- **Cores:** `PALETTES`, no mesmo arquivo.
- **Cena nova:** adicione um shader GLSL à lista `SCENES` em [`pulso/shaders.py`](pulso/shaders.py).

## Privacidade

O som é analisado na hora e nunca é gravado. O nome da música e a capa vêm do player, por MPRIS. A única conexão com a
internet é para baixar a capa, quando o player informa um link `https` em vez de um arquivo local.

## Testes

```sh
python3 -m unittest discover tests
```

## Licença

[MIT](LICENSE)
