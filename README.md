# busc

Busca texto ou imagem local em Bing, Google, DuckDuckGo e Google Lens, em paralelo, com filtro por modo, deduplicação e saída única — por CLI e por TUI.

## Instalação

Pré-requisitos: [`uv`](https://docs.astral.sh/uv/getting-started/installation/) e Python 3.15 (fixado em `.python-version`; o `uv` usa o 3.15 já instalado ou baixa com `uv python install 3.15`).

```powershell
uv sync
```

`uv sync` cria `.venv/` com Python 3.15 e instala o projeto e as dependências de desenvolvimento (incluindo `basedpyright`). Execute com `uv run busc ...` ou rode os testes com `uv run pytest`.

Para os motores que usam navegador, o Playwright reaproveita o Edge ou o Chrome já instalado. Se não houver nenhum dos dois na máquina, rode:

```powershell
uv run playwright install chromium
```

## CLI

```powershell
uv run busc "python asyncio"
uv run busc "busca reversa" --mode strict --engines bing,google --limit 5
uv run busc "busca reversa" --json
uv run busc --image foto.png
uv run busc --list-engines
```

| Opção | Descrição |
| --- | --- |
| `--image ARQUIVO` | Busca reversa por um arquivo de imagem local (JPEG, PNG, WebP ou GIF até 20 MiB). |
| `--mode MODO` | Modo da busca de texto: `broad` (padrão), `strict`, `fuzzy`, `substr` ou `word`. |
| `--engines LISTA` | Motores separados por vírgula; padrão: todos os compatíveis com o tipo de busca. |
| `--limit N` | Máximo de resultados por motor (padrão: `10`). |
| `--fuzzy-threshold N` | Similaridade mínima de 0 a 100 para cada termo no modo `fuzzy` (padrão: `80`). |
| `--timeout SEGUNDOS` | Tempo máximo por motor (padrão: `20.0`). |
| `--json` | Emite JSON com os campos `url`, `title`, `snippet`, `engines` e `score`. |
| `--list-engines` | Lista os motores registrados, o tipo e se usam navegador. |

Códigos de saída:

- `0`: sucesso (ao menos um motor respondeu);
- `1`: nenhum motor respondeu;
- `2`: erro de uso ou de entrada;
- `130`: busca interrompida.

Em pipe (saída não interativa) a CLI imprime só as URLs, uma por linha. Com `--json`, imprime uma lista de objetos com `url`, `title`, `snippet`, `engines` e `score` (a URL é sempre a original). Sem argumentos em um terminal, abre a TUI.

## TUI

Execute `busc` sem argumentos. O campo de consulta aceita uma frase, palavras-chave ou o caminho de uma imagem (inclusive `file://`). Um caminho inexistente com extensão de imagem já ativa o modo imagem e mostra "não encontrado" ao pesquisar.

Os modos e motores podem ser selecionados na tela; no modo imagem, os motores de texto são ocultados e o modo fica desabilitado. Para trocar o modo, clique nele ou foque os modos com `Tab` e use as setas (`↑`/`↓` ou `←`/`→`). Os resultados aparecem conforme cada motor termina e são reordenados ao final.

Teclas:

- `Tab`: percorre consulta, modos, motores e resultados; com os modos focados, as setas trocam o modo selecionado;
- `Enter`: busca; com a tabela de resultados focada, abre a URL selecionada;
- `Esc`: cancela a busca de verdade (fechando páginas e contexto; os resultados parciais continuam visíveis);
- `c`: copia a URL selecionada;
- `q`: sai.

## Modos

| Modo | Consulta enviada | Filtro local | Pontuação |
| --- | --- | --- | --- |
| `BROAD` | Como digitada | Sem filtro | `0.0` |
| `STRICT` | `"frase"` (reaproveita o par externo de aspas se já houver) | Frase normalizada como trecho contíguo, com fronteira de palavra só nas pontas (`(?<!\w)frase(?!\w)`); acento significativo | `1.0` |
| `FUZZY` | Como digitada | Cada termo da consulta precisa ter similaridade ≥ `fuzzy_threshold` com algum termo do texto, sem acento | Média dos melhores ratios ÷ 100 |
| `SUBSTR` | Como digitada | Frase normalizada como substring literal, inclusive dentro de palavras; acento significativo | `1.0` |
| `WORD` | `"a" "b"` | Todos os termos como palavras inteiras, em qualquer ordem, sem acento e sem caixa | `1.0` |

O filtro local olha apenas `title + " " + snippet` (nunca a URL). Os modos não se aplicam à busca por imagem: ela roda como `BROAD`.

## Motores

| Motor | Tipo | Transporte |
| --- | --- | --- |
| `bing` | texto | HTTP |
| `google` | texto | navegador |
| `duckduckgo` | texto | navegador (costuma responder página anti-bot e aparecer como "bloqueado") |
| `lens` | imagem | navegador |

## Adicionar um motor

```python
from busc.engines.base import SearchEngine
from busc.models import EngineKind, SearchResult
from busc.registry import register

@register
class MeuMotor(SearchEngine):
    name = "meu"
    kind = EngineKind.TEXT

    async def search(self, query, *, image=None, limit=10):
        return [SearchResult(url="https://exemplo.com/", title="Exemplo")]
```

Para distribuir o motor como plugin, registre um entry point no `pyproject.toml` do pacote:

```toml
[project.entry-points."busc.engines"]
meu = "pacote.modulo"
```

## Limitações

- A busca é feita sobre o HTML/DOM atual dos sites e está sujeita a mudanças de layout; falhas de interpretação aparecem como "não consegui interpretar a página", nunca como lista vazia silenciosa.
- Google e Lens podem pedir CAPTCHA.
- O upload do Lens só segue redirecionamentos HTTPS para `www.google.com` ou `lens.google.com`; qualquer outro destino é recusado.
- O DuckDuckGo costuma ficar bloqueado nesta rede.
- O único provedor de imagem é o Lens.
- Não há proxy, arquivo de configuração, cache nem persistência.

## Testes e tipos

```powershell
uv run pytest
uv run basedpyright
```

`uv run pytest` roda a suíte offline por padrão. Para os testes contra a rede real (PowerShell):

```powershell
$env:BUSC_LIVE = "1"; uv run pytest -m live -q -s
```

No Linux/bash:

```bash
BUSC_LIVE=1 uv run pytest -m live -q -s
```

`uv run basedpyright` verifica os tipos de `src` e `tools`.
