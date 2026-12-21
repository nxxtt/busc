# busc — Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ferramenta Python multiplataforma (Windows/Linux) que busca texto ou imagem local em Bing, Google, DuckDuckGo e Google Lens, em paralelo, com filtragem local por modo, deduplicação e saída única em CLI e TUI.

**Architecture:** Motores só sabem buscar uma consulta e devolver `SearchResult(url, title, snippet)`; não conhecem modos. O núcleo (modos, agregação, dedupe, ordenação) é compartilhado por CLI e TUI. Bing usa `httpx`; Google, DuckDuckGo e Lens usam Playwright reaproveitando Edge/Chrome instalado, com fallback para Chromium. Motores são registrados por decorador e descobertos por entry point `busc.engines`.

**Tech Stack:** Python 3.15 (`.python-version` = `3.15`, `requires-python = ">=3.15"`), `uv` (ambiente, dependências e execução), `basedpyright` (checagem de tipos), `httpx` (async), `textual`, `playwright`, `beautifulsoup4`, `rapidfuzz`, `argparse` (stdlib), dataclasses, hatchling (build backend), pytest + pytest-asyncio + respx.

**Spec:** não há arquivo de spec; as decisões aprovadas na conversa de 2026-12-21 estão fixadas abaixo. Em conflito, valem estas decisões.

## Decisões fixadas

- **Modos** (só busca de texto; imagem ignora e roda como BROAD):
  - `BROAD`: consulta como digitada; sem filtro; pontuação `0.0`.
  - `STRICT`: consulta `"frase"` (par externo de aspas; se a consulta já vier entre aspas, o par é reaproveitado e nunca duplicado); o filtro local remove **só o par externo de aspas** da consulta antes de normalizar (aspas internas continuam literais) e exige a frase normalizada (NFKC + minúsculas + espaços colapsados) como trecho contíguo com fronteira de palavra **só nas pontas** — `(?<!\w)frase(?!\w)` — preservando pontuação interna; acento é significativo; pontuação `1.0`.
  - `WORD`: consulta com cada termo entre aspas (`"a" "b"`); filtro local exige todos os termos como palavras inteiras (tokens `\w+`), em qualquer ordem, sem acento e sem caixa; pontuação `1.0`.
  - `SUBSTR`: consulta como digitada; filtro local exige a frase normalizada como substring literal, inclusive dentro de palavras; acento significativo; pontuação `1.0`.
  - `FUZZY`: consulta como digitada; filtro local exige que **cada** token da consulta tenha similaridade ≥ `fuzzy_threshold` (padrão 80) com algum token do texto, usando `rapidfuzz.fuzz.ratio` sobre texto sem acento; pontuação = média dos melhores ratios ÷ 100.
  - Filtro local olha só `title + " " + snippet` (nunca a URL). Consulta vazia → todos os modos filtrados retornam `None`.
- **Ordenação:** relevância (pontuação do modo) desc; empate exato → posição de rodízio. Posição de um resultado = `rank_no_motor * n_motores + índice_do_motor` na ordem canônica `request.engines` (ordem invertida se o usuário a informou; padrão = nomes em ordem alfabética). Sem arredondar pontuação.
- **Dedupe:** chave = `normalized_url` (host minúsculo, `www.` inicial removido, porta padrão removida, fragmento removido, `utm_*`/`fbclid`/`gclid`/`msclkid`/`igshid`/`mc_cid`/`mc_eid` removidos, demais parâmetros ordenados por chave e valor, barra final removida exceto na raiz). `SearchResult.url` é sempre a URL original, usada para exibir/abrir; a representante é a ocorrência de menor posição de rodízio. Fundir: `engines` = união na ordem canônica; `score` = máximo; `snippet` = o mais longo; `title`/`url` = da representante.
- **Resolução de links `/goto` do Google/Lens:** orçamento total de 5 s por resultado, no máximo 5 saltos, 4 resoluções simultâneas; saltos seguidos manualmente; cada salto validado (esquema http/https e todos os IPs resolvidos globais — recusa loopback, privado, link-local, reservado, multicast e `localhost`). Destino reprovado descarta o resultado.
- **Cancelamento:** `SearchRun.cancel()` cancela as tarefas de verdade (httpx e Playwright), aguarda o encerramento (páginas/contexto fechados no `finally` de cada motor). O processo do navegador fica quente entre buscas na TUI e é fechado ao sair; se o cancelamento pegar o navegador subindo, a subida é cancelada e o parcial é fechado. Cliente HTTP fecha junto.
- **Contexto Playwright por busca:** cada operação `search()` de um motor abre um contexto próprio (`async with browser.search() as sessao`); todas as páginas daquela busca compartilham o contexto e, ao sair (inclusive por cancelamento/erro), as páginas e o contexto são fechados. Buscas diferentes (outro motor ou próxima busca) usam contextos distintos; o processo do navegador é reaproveitado. `BrowserManager.load_html` é só uma conveniência que abre um contexto próprio.
- **Detecção de imagem:** `looks_like_image`/`detect_query` usam o mesmo `_as_image_path`: caminho existente com sufixo de imagem, URL `file://` (inclusive `file:///C:/...` no Windows) ou texto com sufixo de imagem — mesmo inexistente, conta como intenção de imagem: a TUI mostra o modo imagem e, ao pesquisar, aparece o erro "não encontrado". `file://` é sempre intenção de imagem; arquivo existente que não seja imagem falha depois em `read_image`.
- **Upload do Lens:** o POST em `https://lens.google.com/v3/upload` usa `follow_redirects=False` (o cliente compartilhado continua com `follow_redirects=True` para o resto); cada salto 301/302/303/307/308 é seguido manualmente, no máximo 5, validando **antes de requisitar** HTTPS e host em `www.google.com`/`lens.google.com`. Qualquer destino fora disso, salto excedido ou resposta final ≥ 400 → `EngineParseError("Google Lens redirecionou para um endereço inesperado")`, sem requisitar o destino suspeito.
- **Limites padrão:** `limit=10` por motor, `timeout=20.0` s por motor, `fuzzy_threshold=80`, imagem ≤ 20 MiB (JPEG/PNG/WebP/GIF por assinatura de bytes).
- **Limitações conhecidas:** DuckDuckGo tende a responder página anti-bot nesta rede → `EngineBlocked`; Google/Lens dependem do DOM atual (`a.zReHs`, `h3`, `div.VwiC3b`, `div.MjjYud`); único provedor de imagem é o Lens.

## Global Constraints

- Python 3.15 (alvo do projeto; `.python-version` com `3.15` e `requires-python = ">=3.15"`); funciona em Windows e Linux (sem chamadas POSIX; `pathlib`; `webbrowser`). Gerenciamento de ambiente, dependências e execução com **uv**: `uv sync` usa o Python 3.15 já instalado na máquina (ou baixa com `uv python install 3.15` se faltar em outra máquina), cria/atualiza `.venv` com ele e instala o projeto + grupo `dev`; todos os comandos abaixo usam `uv run <cmd>` (PowerShell ou bash, sem ativar venv). `uv.lock` é versionado (não vai para o `.gitignore`). Dependências de desenvolvimento ficam em `[dependency-groups] dev` (PEP 735), não em `optional-dependencies`.
- Checagem de tipos com **basedpyright** configurado em `[tool.basedpyright]` no `pyproject.toml`: `typeCheckingMode = "standard"`, `include = ["src"]` (e `"tools"` a partir da Task 8, quando o diretório existe; testes ficam fora por usarem fakes duck-typed). Toda task termina com `uv run basedpyright` sem erros antes do commit; código de produção tipado (assinaturas completas, sem `Any` desnecessário).
- I/O de rede e navegador 100% assíncrono em produção; nada de `requests` nem `time.sleep`.
- Motores não conhecem modos: `SearchEngine.search(query: str | None, *, image: Path | None = None, limit: int = 10) -> list[SearchResult]`.
- `SearchResult.url` é sempre a original; `normalized_url` nunca é exibida nem aberta.
- Nomes de código em inglês; mensagens ao usuário em português.
- Sem arquivo de config, sem cache em disco, sem persistência.
- Nenhum teste padrão acessa a rede; testes `live` são marcados e excluídos por `addopts`.
- `--limit`, `--timeout`, `--fuzzy-threshold`, `--mode`, `--engines`, `--json`, `--image`, `--list-engines` são as opções da CLI; `busc` sem argumentos em terminal abre a TUI.

## Review Focus

1. Consulta com acentos, pontuação ("informação", "c++", "c++ 20") e consulta já entre aspas (`"busca reversa"`, `"c++ 20"`, `"""busca"""`) nos cinco modos — esperado: regex escapada, no STRICT só o par externo de aspas é removido antes do filtro (aspas internas continuam literais), acento significativo em STRICT/SUBSTR e ignorado em WORD/FUZZY, sem exceção nem falso positivo. (Testes na Task 3.)
2. Resultado `/goto` que redireciona para endereço privado/loopback ou mais de 5 saltos — esperado: resultado descartado e nenhuma requisição feita ao endereço interno. Upload do Lens que redireciona para host fora de `www.google.com`/`lens.google.com`, para HTTP ou além de 5 saltos — esperado: `EngineParseError` sem requisitar o destino suspeito. (Testes nas Tasks 6 e 9.)
3. Página bloqueada (CAPTCHA do Google, `anomaly-modal` do DDG) ou layout desconhecido — esperado: `EngineBlocked`/`EngineParseError` visível no status/CLI, nunca lista vazia silenciosa. (Testes nas Tasks 7–10.)
4. Mesma página vinda de dois motores com parâmetros de rastreamento diferentes — esperado: uma entrada só, com a URL original da ocorrência de menor posição e ambos os motores. (Testes na Task 5.)
5. Cancelamento/saída no meio da busca (Esc, `q`, Ctrl+C) — esperado: tarefas canceladas, páginas/contexto/navegador/cliente fechados, resultados parciais permanecem e nova busca funciona; cada busca de motor usa um contexto Playwright próprio, compartilhado pelas páginas dela. (Testes nas Tasks 5, 8, 12 e 13.)
6. Detecção de imagem — caminho existente, `file://` (inclusive `file:///C:/...`), caminho inexistente com extensão de imagem e nome solto `foto.png` — esperado: modo imagem ativado na TUI; arquivo inexistente/inválido gera `InvalidImage` ao pesquisar, nunca busca de texto silenciosa. (Testes nas Tasks 11 e 13.)

## Estrutura de arquivos

```
pyproject.toml  .python-version  .gitignore  README.md
tools/capture_fixtures.py        # captura fixtures reais (não faz parte do pacote)
src/busc/__init__.py             # __version__
src/busc/__main__.py             # chama cli.entry()
src/busc/models.py               # enums, SearchRequest, SearchResult, exceções
src/busc/text.py                 # normalize, fold_accents, tokens, is_http_url, normalize_url
src/busc/modes.py                # strip_outer_quotes, shape_query, score_result
src/busc/images.py               # detecção/validação de imagem local
src/busc/http.py                 # make_client, is_public_url, resolve_goto_urls
src/busc/browser.py              # BrowserManager, BrowserSession, wait_and_content
src/busc/registry.py             # register, load_plugins, all_engines, resolve_engines
src/busc/aggregate.py            # merge_results, SearchRun, SearchSnapshot, EngineStatus
src/busc/runtime.py              # Session
src/busc/cli.py                  # argparse, formatação, main/entry
src/busc/tui/{__init__,app}.py + app.tcss
src/busc/engines/{__init__,base,bing,google,duckduckgo,lens}.py
tests/conftest.py  tests/test_*.py  tests/fixtures/{bing,google,lens}.html
tests/test_live.py
```

---

### Task 1: Scaffold do projeto

**Files:**
- Create: `pyproject.toml`, `.python-version`, `.gitignore`, `src/busc/__init__.py`, `tests/test_package.py` (`src/busc/__main__.py` fica para a Task 12, junto com `cli.py`)
- Test: `tests/test_package.py`

**Interfaces:**
- Produces: pacote instalável `busc`, `busc.__version__ == "0.1.0"`, Python fixado em 3.15 (`.python-version` + `requires-python = ">=3.15"`), entry point `busc = busc.cli:entry` (existirá na Task 12), `pytest` com `asyncio_mode="auto"` e marcador `live` excluído por padrão; `uv sync` funcional com `uv.lock`; `basedpyright` configurado (`typeCheckingMode = "standard"`, `include = ["src"]`) e passando.

- [ ] **Step 1: Iniciar repositório e `.gitignore`**

```powershell
git init
```
`.python-version`: `3.15` (fixa o interpretador que o `uv` usa no projeto).
`.gitignore`: `.venv/`, `__pycache__/`, `*.egg-info/`, `.pytest_cache/`, `.ruff_cache/`, `*.pyc`. Não ignorar `uv.lock` nem `.python-version` (ambos commitados no Step 5).

- [ ] **Step 2: Criar `pyproject.toml`**

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "busc"
version = "0.1.0"
description = "Buscador de conteúdo com CLI e TUI"
requires-python = ">=3.15"
dependencies = [
    "httpx>=0.27",
    "textual>=1.0",
    "beautifulsoup4>=4.12",
    "rapidfuzz>=3.9",
    "playwright>=1.49",
]

[dependency-groups]
dev = ["pytest>=8", "pytest-asyncio>=0.24", "respx>=0.21", "basedpyright>=1.20"]

[project.scripts]
busc = "busc.cli:entry"

[tool.hatch.build.targets.wheel]
packages = ["src/busc"]

[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "function"
addopts = "-m \"not live\""
markers = ["live: acessa a rede real; rode com -m live"]

[tool.basedpyright]
typeCheckingMode = "standard"
include = ["src"]
```

- [ ] **Step 3: Criar pacote mínimo e teste**

`src/busc/__init__.py`: `__version__ = "0.1.0"`.
`tests/test_package.py`:

```python
import busc

def test_version():
    assert busc.__version__ == "0.1.0"
```

- [ ] **Step 4: Sincronizar com uv, rodar testes e basedpyright**

Pré-requisito: `uv` instalado (https://docs.astral.sh/uv/getting-started/installation/). O projeto usa Python 3.15, que já está instalado na máquina; o `uv` escolhe o interpretador pelo `.python-version` (se não achar, `uv python install 3.15`).

Run: `uv sync; uv run python --version; uv run pytest -q; uv run basedpyright`
Expected: `uv sync` cria `.venv/` com Python 3.15.x e gera `uv.lock` (versionar); `uv run python --version` mostra `Python 3.15.`; `1 passed`; `basedpyright` termina com `0 errors`. Se alguma dependência não instalar/suportar 3.15, pare e reporte antes de seguir.

- [ ] **Step 5: Commit**

```powershell
git add -A; git commit -m "chore: scaffold do projeto busc"
```

---

### Task 2: Modelos, texto e URL

**Files:**
- Create: `src/busc/models.py`, `src/busc/text.py`, `tests/test_text.py`

**Interfaces:**
- Produces:
  - `models.py`: `SearchMode(StrEnum)` com `BROAD/STRICT/FUZZY/SUBSTR/WORD` (valores minúsculos); `EngineKind(StrEnum)` com `TEXT="text"`, `IMAGE="image"`; `SearchRequest` (frozen, slots: `text: str | None = None`, `image: Path | None = None`, `mode: SearchMode = SearchMode.BROAD`, `engines: tuple[str, ...] = ()`, `limit: int = 10`, `fuzzy_threshold: int = 80`, `timeout: float = 20.0`); `SearchResult` (frozen, slots: `url: str`, `title: str = ""`, `snippet: str = ""`, `normalized_url: str = ""`, `engines: tuple[str, ...] = ()`, `score: float = 0.0`); exceções `BuscError(Exception)`, `UsageError(BuscError)`, `InvalidImage(BuscError)`, `BrowserUnavailable(BuscError)`, `EngineBlocked(BuscError)`, `EngineParseError(BuscError)`.
  - `text.py`: `normalize(s: str) -> str`, `fold_accents(s: str) -> str`, `tokens(s: str) -> list[str]`, `is_http_url(url: str) -> bool` (esquema http/https e host presente), `normalize_url(url: str) -> str` (devolve `""` se não for http/https com host), `TRACKING_PARAMS: frozenset[str]`.

- [ ] **Step 1: Escrever testes em `tests/test_text.py`**

```python
import pytest
from busc.text import normalize, fold_accents, tokens, is_http_url, normalize_url

def test_normalize_colapsa_espacos_e_caixa():
    assert normalize("  Busca\u00a0 REVERSA\tde  Imagens ") == "busca reversa de imagens"

def test_fold_accents():
    assert fold_accents("Informação AÇÃO ç") == "informacao acao c"

def test_tokens():
    assert tokens("Olá, mundo! c++") == ["olá", "mundo", "c"]

@pytest.mark.parametrize("url,esperado", [
    ("https://example.com/a", True),
    ("http://example.com", True),
    ("ftp://example.com", False),
    ("javascript:alert(1)", False),
    ("/relativo", False),
])
def test_is_http_url(url, esperado):
    assert is_http_url(url) is esperado

def test_normalize_url_remove_rastreio_e_ordena():
    assert normalize_url("HTTPS://WWW.Example.com:443/Path/?utm_source=x&b=2&a=1&fbclid=z#frag") \
        == "https://example.com/Path?a=1&b=2"

def test_normalize_url_raiz_e_porta_padrao():
    assert normalize_url("http://example.com:80/") == "http://example.com/"
    assert normalize_url("https://example.com:8443/a/") == "https://example.com:8443/a"

def test_normalize_url_remove_so_rastreadores():
    assert normalize_url("https://example.com/a?utm_medium=x") == "https://example.com/a"
    assert normalize_url("https://example.com/a?page=2&ref=home") == "https://example.com/a?page=2&ref=home"

def test_normalize_url_invalida():
    assert normalize_url("mailto:a@b.com") == ""
    assert normalize_url("nada") == ""
    assert normalize_url("ftp://example.com/x") == ""
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_text.py -q` — Expected: FAIL (módulo `busc.text` não existe).

- [ ] **Step 3: Implementar `models.py` e `text.py`**

`normalize`: NFKC → casefold → split/join com espaço simples. `fold_accents`: NFD e remove caracteres com `unicodedata.combining`. `tokens`: `re.findall(r"\w+", normalize(s))`. `normalize_url`: `urlsplit`; se esquema não for http/https (comparar em minúsculas) ou sem host → `""`; host em minúsculas sem `www.` inicial; porta só se não for a padrão do esquema (80/443); caminho vazio ou "/" → `"/"`, senão `rstrip("/")`; query via `parse_qsl(keep_blank_values=True)`, descarta chave em `TRACKING_PARAMS` ou com prefixo `"utm_"`, ordena por `(chave, valor)`, `urlencode(..., doseq=True)`; sem fragmento. `TRACKING_PARAMS = {"fbclid","gclid","msclkid","igshid","mc_cid","mc_eid"}`.

- [ ] **Step 4: Rodar testes**

Run: `uv run pytest tests/test_text.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

- [ ] **Step 5: Commit**

```powershell
git add src/busc/models.py src/busc/text.py tests/test_text.py; git commit -m "feat: modelos e normalizacao de texto e URL"
```

---

### Task 3: Modos de pesquisa

**Files:**
- Create: `src/busc/modes.py`, `tests/test_modes.py`

**Interfaces:**
- Consumes: `SearchMode`, `SearchResult` (Task 2); `normalize`, `fold_accents`, `tokens` (Task 2).
- Produces: `strip_outer_quotes(text: str) -> str`; `shape_query(text: str, mode: SearchMode) -> str`; `score_result(query: str, result: SearchResult, mode: SearchMode, fuzzy_threshold: int = 80) -> float | None`.

- [ ] **Step 1: Escrever `tests/test_modes.py`**

```python
import pytest
from rapidfuzz import fuzz
from busc.models import SearchMode, SearchResult
from busc.modes import shape_query, score_result, strip_outer_quotes

def R(title="", snippet="", url="https://example.com/x"):
    return SearchResult(url=url, title=title, snippet=snippet)

def test_shape_por_modo():
    assert shape_query("  busca reversa ", SearchMode.BROAD) == "busca reversa"
    assert shape_query("busca reversa", SearchMode.FUZZY) == "busca reversa"
    assert shape_query("busca reversa", SearchMode.SUBSTR) == "busca reversa"
    assert shape_query("busca reversa", SearchMode.STRICT) == '"busca reversa"'
    assert shape_query('"busca reversa"', SearchMode.STRICT) == '"busca reversa"'
    assert shape_query("busca reversa", SearchMode.WORD) == '"busca" "reversa"'
    assert shape_query("busca", SearchMode.WORD) == '"busca"'

def test_strip_aspas_externas():
    assert strip_outer_quotes('  "busca reversa" ') == "busca reversa"
    assert strip_outer_quotes('"c++ 20"') == "c++ 20"
    assert strip_outer_quotes("busca reversa") == "busca reversa"
    assert strip_outer_quotes('""') == ""
    assert strip_outer_quotes('"') == '"'

def test_shape_strict_nao_duplica_aspas():
    assert shape_query('"busca reversa"', SearchMode.STRICT) == '"busca reversa"'
    assert shape_query('""busca""', SearchMode.STRICT) == '""busca""'

def test_broad_sempre_passa_com_zero():
    assert score_result("qualquer", R(title="nada a ver"), SearchMode.BROAD) == 0.0

@pytest.mark.parametrize("titulo,esperado", [
    ("Como fazer busca reversa de imagens", 1.0),
    ("BUSCA   REVERSA agora", 1.0),
    ("buscas reversas", None),          # fronteira nas pontas
    ("busca de reversa", None),         # não contíguo
    ("busca reversa", 1.0),
])
def test_strict_frase_com_fronteira_nas_pontas(titulo, esperado):
    assert score_result("busca reversa", R(title=titulo), SearchMode.STRICT) == esperado

def test_strict_pontuacao_interna_e_acento():
    assert score_result("c++ 20", R(title="Guia de c++ 20"), SearchMode.STRICT) == 1.0
    assert score_result("c++", R(title="c++11"), SearchMode.STRICT) is None
    assert score_result("informacao", R(title="Informação pública"), SearchMode.STRICT) is None

def test_strict_consulta_entre_aspas_ignora_so_o_par_externo():
    assert score_result('"busca reversa"', R(title="Como fazer busca reversa"), SearchMode.STRICT) == 1.0
    assert score_result('"c++ 20"', R(title="Guia de c++ 20"), SearchMode.STRICT) == 1.0
    assert score_result('"""busca"""', R(title="busca"), SearchMode.STRICT) is None  # aspas internas são literais
    assert score_result('""', R(title="qualquer"), SearchMode.STRICT) is None

def test_substr_dentro_de_palavra():
    assert score_result("async", R(title="Asyncio em Python"), SearchMode.SUBSTR) == 1.0
    assert score_result("informacao", R(title="Informação"), SearchMode.SUBSTR) is None

def test_word_palavras_inteiras_ordem_livre_sem_acento():
    assert score_result("imagem reversa", R(title="Reversa: imagem!"), SearchMode.WORD) == 1.0
    assert score_result("imagem reversa", R(title="Reversa de imagens"), SearchMode.WORD) is None
    assert score_result("informacao", R(snippet="Informação pública"), SearchMode.WORD) == 1.0

def test_fuzzy_pontua_e_ignora_acento():
    exato = score_result("busca reversa", R(title="Como fazer busca reversa de imagens"), SearchMode.FUZZY)
    assert exato == pytest.approx(1.0)
    typo = score_result("busca revrsa", R(title="Busca reversa"), SearchMode.FUZZY)
    assert typo is not None and 0.8 <= typo < 1.0
    assert score_result("busca revrsa", R(title="Busca reversa"), SearchMode.FUZZY, fuzzy_threshold=100) is None
    assert score_result("informacao", R(title="Informação"), SearchMode.FUZZY) == pytest.approx(1.0)
    assert score_result("gato dormindo", R(title="Busca reversa"), SearchMode.FUZZY) is None

def test_vazio_e_url_ignorada():
    for modo in (SearchMode.STRICT, SearchMode.SUBSTR, SearchMode.WORD, SearchMode.FUZZY):
        assert score_result("   ", R(title="qualquer"), modo) is None
    assert score_result("example.com", R(url="https://example.com/a"), SearchMode.SUBSTR) is None
    assert score_result("example.com", R(url="https://example.com/a"), SearchMode.BROAD) == 0.0
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_modes.py -q` — Expected: FAIL (módulo `busc.modes` não existe).

- [ ] **Step 3: Implementar `src/busc/modes.py`**

- `strip_outer_quotes`: `t = text.strip()`; se `len(t) >= 2 and t[0] == '"' and t[-1] == '"'` → `t[1:-1]`; senão `t`.
- `shape_query`: `t = text.strip()`; `STRICT`: `f'"{strip_outer_quotes(t)}"'` (reaproveita o par externo existente, nunca duplica); `WORD`: `" ".join(f'"{p}"' for p in t.split())`; demais: `t`.
- `score_result`: `raw = strip_outer_quotes(query) if mode is SearchMode.STRICT else query`; `q = normalize(raw)`; se `not q` → `0.0` para BROAD, `None` nos demais. `text = normalize(f"{result.title} {result.snippet}")`.
  - STRICT: `re.search(rf"(?<!\w){re.escape(q)}(?!\w)", text)` → `1.0` ou `None`. (Como `q` veio de `strip_outer_quotes`, aspas externas não entram no filtro; aspas internas ficam literais.)
  - SUBSTR: `q in text` → `1.0` ou `None`.
  - WORD: `qt = set(tokens(fold_accents(q)))`; `tt = set(tokens(fold_accents(text)))`; `1.0` se `qt <= tt` e `qt` não vazio, senão `None`.
  - FUZZY: `qt = tokens(fold_accents(q))`; `tt = tokens(fold_accents(text))`; se não houver `tt` → `None`; para cada token de `qt`, `melhor = max(fuzz.ratio(tok, w) for w in tt)`; se algum `melhor < fuzzy_threshold` → `None`; senão `sum(melhores) / len(melhores) / 100.0`.

- [ ] **Step 4: Rodar testes**

Run: `uv run pytest tests/test_modes.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

- [ ] **Step 5: Commit**

```powershell
git add src/busc/modes.py tests/test_modes.py; git commit -m "feat: modos de pesquisa (consulta moldada e filtro local)"
```

---

### Task 4: Base de motores e registro

**Files:**
- Create: `src/busc/engines/__init__.py` (vazio nesta task), `src/busc/engines/base.py`, `src/busc/registry.py`, `tests/test_registry.py`

**Interfaces:**
- Consumes: `EngineKind`, `SearchResult`, `UsageError` (Task 2).
- Produces:
  - `engines/base.py`: `@dataclass class EngineContext: http: httpx.AsyncClient; browser: Any` (`Any` é temporário até a Task 8, quando `busc.browser` já existe e o campo vira `BrowserManager` via `TYPE_CHECKING`; evita import quebrado no basedpyright); `class SearchEngine(ABC)`: `name: ClassVar[str]`, `kind: ClassVar[EngineKind]`, `needs_browser: ClassVar[bool] = False`, `def __init__(self, ctx: EngineContext)`, `@abstractmethod async def search(self, query: str | None, *, image: Path | None = None, limit: int = 10) -> list[SearchResult]`.
  - `registry.py`: `_REGISTRY: dict[str, type[SearchEngine]]`, `_loaded: bool`, `_plugin_warnings: tuple[str, ...]`, `register(cls: type[SearchEngine]) -> type[SearchEngine]` (decorador; devolve `cls`), `load_plugins() -> tuple[str, ...]`, `all_engines() -> dict[str, type[SearchEngine]]`, `plugin_warnings() -> tuple[str, ...]`, `resolve_engines(kind: EngineKind, requested: Sequence[str] | None) -> tuple[tuple[str, ...], tuple[str, ...]]` (nomes na ordem canônica, avisos).

- [ ] **Step 1: Escrever `tests/test_registry.py`**

```python
import importlib.metadata
import pytest
from busc.engines.base import EngineContext, SearchEngine
from busc.models import EngineKind, SearchResult, UsageError
import busc.registry as registry

@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(registry, "_REGISTRY", {})
    monkeypatch.setattr(registry, "_loaded", True)
    monkeypatch.setattr(registry, "_plugin_warnings", ())
    return registry

class Alpha(SearchEngine):
    name = "alpha"; kind = EngineKind.TEXT
    async def search(self, query, *, image=None, limit=10): return []
class Beta(SearchEngine):
    name = "beta"; kind = EngineKind.TEXT
    async def search(self, query, *, image=None, limit=10): return []
class Pict(SearchEngine):
    name = "pict"; kind = EngineKind.IMAGE
    async def search(self, query, *, image=None, limit=10): return []

def test_register_e_padrao_alfabetico(clean):
    clean.register(Beta); clean.register(Alpha); clean.register(Pict)
    assert clean.resolve_engines(EngineKind.TEXT, None) == (("alpha", "beta"), ())
    assert clean.resolve_engines(EngineKind.TEXT, ()) == (("alpha", "beta"), ())
    assert clean.resolve_engines(EngineKind.IMAGE, None) == (("pict",), ())

def test_ordem_do_usuario_preservada(clean):
    clean.register(Alpha); clean.register(Beta)
    assert clean.resolve_engines(EngineKind.TEXT, ["beta", "alpha"]) == (("beta", "alpha"), ())

def test_tipo_incompativel_gera_aviso(clean):
    clean.register(Alpha); clean.register(Pict)
    assert clean.resolve_engines(EngineKind.TEXT, ["alpha", "pict"]) == (("alpha",), ("pict só busca imagens e foi ignorado",))
    assert clean.resolve_engines(EngineKind.IMAGE, ["alpha", "pict"]) == (("pict",), ("alpha só busca texto e foi ignorado",))
    with pytest.raises(UsageError, match="nenhum motor compatível"):
        clean.resolve_engines(EngineKind.TEXT, ["pict"])

def test_desconhecido_e_erro_de_uso(clean):
    clean.register(Alpha)
    with pytest.raises(UsageError, match="motor desconhecido: xyz"):
        clean.resolve_engines(EngineKind.TEXT, ["alpha", "xyz"])

def test_plugins_por_entry_point_e_falha_isolada(clean, monkeypatch):
    class Plugin(SearchEngine):
        name = "plugin"; kind = EngineKind.TEXT
        async def search(self, query, *, image=None, limit=10): return []
    class EP:
        def __init__(self, name, load): self.name = name; self._load = load
        def load(self): return self._load()
    def quebrado(): raise RuntimeError("quebrou")
    monkeypatch.setattr(registry, "_loaded", False)
    monkeypatch.setattr(importlib.metadata, "entry_points", lambda **kw: [EP("exemplo", lambda: Plugin), EP("ruim", quebrado)])
    warnings = clean.load_plugins()
    assert "plugin" in clean.all_engines()
    assert any("ruim" in w and "quebrou" in w for w in warnings)
    assert clean.plugin_warnings() == warnings
    assert clean.load_plugins() == warnings  # idempotente, não recarrega
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_registry.py -q` — Expected: FAIL (módulos não existem).

- [ ] **Step 3: Implementar `engines/base.py` e `registry.py`**

`load_plugins`: se `_loaded` devolve `_plugin_warnings`; senão importa `busc.engines` (registra built-ins), depois para cada entry point de `importlib.metadata.entry_points(group="busc.engines")` chama `ep.load()`; se o objeto for classe subclasse de `SearchEngine` e não estiver em `_REGISTRY`, registra; exceções viram `f"plugin {ep.name} falhou: {exc}"` em `_plugin_warnings`. Marca `_loaded = True`. `all_engines()` chama `load_plugins()` antes de devolver `_REGISTRY`. `resolve_engines`: `available = all_engines()`; `requested` vazio/None → `tuple(sorted(n for n, c in available.items() if c.kind is kind))`; senão percorre na ordem: nome fora de `available` → `UsageError(f"motor desconhecido: {nome}")`; tipo diferente → aviso `f"{nome} só busca imagens e foi ignorado"` (ou "texto"); mesmo tipo → inclui. Se a lista final ficar vazia → `UsageError("nenhum motor compatível")`.

- [ ] **Step 4: Rodar testes**

Run: `uv run pytest tests/test_registry.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

- [ ] **Step 5: Commit**

```powershell
git add src/busc/engines/__init__.py src/busc/engines/base.py src/busc/registry.py tests/test_registry.py; git commit -m "feat: protocolo de motor e registro com plugins"
```

---

### Task 5: Agregação, dedupe, ordenação e cancelamento

**Files:**
- Create: `src/busc/aggregate.py`, `tests/test_aggregate.py`

**Interfaces:**
- Consumes: `SearchRequest`, `SearchResult`, `SearchMode`, `EngineBlocked`, `UsageError`; `shape_query`, `score_result`; `is_http_url`, `normalize_url`; `SearchEngine`.
- Produces:
  - `EngineState(StrEnum)`: `PENDING`, `RUNNING`, `DONE`, `BLOCKED`, `TIMEOUT`, `ERROR`, `CANCELLED` (valores minúsculos).
  - `EngineStatus` (frozen, slots): `engine: str`, `state: EngineState`, `count: int = 0`, `error: str | None = None`, `elapsed: float | None = None`.
  - `SearchSnapshot` (frozen, slots): `results: tuple[SearchResult, ...]`, `engines: tuple[EngineStatus, ...]`, `done: bool`.
  - `merge_results(per_engine: Mapping[str, Sequence[SearchResult]], engine_order: Sequence[str]) -> tuple[SearchResult, ...]`.
  - `SearchRun(request, engines, *, on_update: Callable[[SearchSnapshot], None] | None = None, warnings: tuple[str, ...] = ())` com atributos públicos `request` e `warnings`, `snapshot` (propriedade), `def start() -> None` (síncrono; cria as tasks), `async wait() -> SearchSnapshot`, `async cancel()`.

- [ ] **Step 1: Escrever `tests/test_aggregate.py`**

```python
import asyncio
from dataclasses import replace
from pathlib import Path
import pytest
from busc.aggregate import EngineState, SearchRun, merge_results
from busc.engines.base import SearchEngine
from busc.models import EngineBlocked, EngineKind, SearchMode, SearchRequest, SearchResult

class FakeEngine(SearchEngine):
    kind = EngineKind.TEXT
    def __init__(self, name, results=(), *, error=None, delay=0.0, gate=None, kind=EngineKind.TEXT, cleanup=None):
        self.name = name; self.kind = kind; self._results = list(results); self._error = error
        self._delay = delay; self._gate = gate; self._cleanup = cleanup; self.last = None
    async def search(self, query, *, image=None, limit=10):
        self.last = (query, image, limit)
        try:
            if self._gate: await self._gate.wait()
            if self._delay: await asyncio.sleep(self._delay)
            if self._error: raise self._error
            return list(self._results)
        finally:
            if self._cleanup is not None: self._cleanup.append(self.name)

def R(url, title="", snippet="", score=0.0):
    return SearchResult(url=url, title=title, snippet=snippet, score=score)

def test_merge_rodizio_dedupe_e_representante():
    merged = merge_results({
        "a": [R("https://example.com/x"), R("https://example.com/y?utm_source=a")],
        "b": [R("https://www.example.com/y/"), R("https://example.com/z")],
    }, ["a", "b"])
    assert [m.url for m in merged] == [
        "https://example.com/x", "https://www.example.com/y/", "https://example.com/z"]
    y = merged[1]
    assert y.engines == ("a", "b") and y.normalized_url == "https://example.com/y"

def test_merge_relevancia_antes_de_diversidade():
    merged = merge_results({
        "a": [R("https://a.com/1", score=0.9), R("https://a.com/2", score=0.8)],
        "b": [R("https://b.com/1", score=0.95)],
    }, ["a", "b"])
    assert [m.url for m in merged] == ["https://b.com/1", "https://a.com/1", "https://a.com/2"]

def test_merge_funde_campos_e_descarta_urls_invalidas():
    p1 = SearchResult(url="https://ex.com/p", title="T1", snippet="curto", score=0.5)
    p2 = SearchResult(url="https://ex.com/p?utm_source=z", title="T2", snippet="trecho bem mais longo", score=0.9)
    merged = merge_results({"a": [p1, R("javascript:alert(1)"), R("ftp://x/y")], "b": [p2]}, ["a", "b"])
    assert len(merged) == 1
    m = merged[0]
    assert (m.url, m.title, m.snippet, m.score, m.engines) == (
        "https://ex.com/p", "T1", "trecho bem mais longo", 0.9, ("a", "b"))

async def test_run_molda_consulta_filtra_e_ordena():
    eng = FakeEngine("alpha", [
        SearchResult(url="https://x.com/1", title="gato dormindo"),
        SearchResult(url="https://x.com/2", title="Como fazer busca reversa"),
    ])
    run = SearchRun(SearchRequest(text="busca reversa", mode=SearchMode.STRICT, engines=("alpha",)), [eng])
    snap = await run.wait()
    assert eng.last == ('"busca reversa"', None, 10)
    assert [r.url for r in snap.results] == ["https://x.com/2"]
    assert snap.results[0].engines == ("alpha",) and snap.results[0].score == 1.0
    assert snap.done and snap.engines[0].state is EngineState.DONE and snap.engines[0].count == 1

async def test_run_em_paralelo_e_chamadas_parciais():
    gate = asyncio.Event(); updates = []
    a = FakeEngine("a", [R("https://a.com/")], gate=gate)
    b = FakeEngine("b", [R("https://b.com/")], gate=gate)
    run = SearchRun(SearchRequest(text="x", engines=("a", "b")), [a, b], on_update=updates.append)
    run.start()
    await asyncio.sleep(0)          # coloca as duas tarefas para rodar
    await asyncio.sleep(0)
    assert run.snapshot.results == ()   # ambas presas no gate
    gate.set()
    snap = await run.wait()
    assert [r.url for r in snap.results] == ["https://a.com/", "https://b.com/"]
    assert updates and updates[-1].done

async def test_run_isolamento_de_falhas():
    classes = [
        FakeEngine("ok", [R("https://ok.com/")]),
        FakeEngine("bloq", error=EngineBlocked("página anti-bot")),
        FakeEngine("erro", error=ValueError("boom")),
        FakeEngine("lento", [R("https://tarde.com/")], delay=1.0),
    ]
    run = SearchRun(SearchRequest(text="x", engines=("ok", "bloq", "erro", "lento"), timeout=0.05), classes)
    snap = await run.wait()
    st = {s.engine: s for s in snap.engines}
    assert st["ok"].state is EngineState.DONE and st["ok"].count == 1
    assert st["bloq"].state is EngineState.BLOCKED and st["bloq"].error == "página anti-bot"
    assert st["erro"].state is EngineState.ERROR and st["erro"].error == "boom"
    assert st["lento"].state is EngineState.TIMEOUT and "tempo esgotado" in st["lento"].error
    assert [r.url for r in snap.results] == ["https://ok.com/"]
    assert snap.done

async def test_run_cancel_efetivo_e_limpeza():
    gate = asyncio.Event(); cleanup = []
    eng = FakeEngine("lento", [R("https://tarde.com/")], gate=gate, cleanup=cleanup)
    run = SearchRun(SearchRequest(text="x", engines=("lento",)), [eng])
    run.start()
    await asyncio.sleep(0); await asyncio.sleep(0)
    assert run.snapshot.engines[0].state is EngineState.RUNNING
    await run.cancel()
    snap = await run.wait()
    assert cleanup == ["lento"]                       # finally do motor rodou
    assert snap.done and snap.engines[0].state is EngineState.CANCELLED
    await run.cancel()                                # idempotente

async def test_run_imagem_ignora_modo_e_nao_filtra():
    eng = FakeEngine("pict", [R("https://img.com/a", title="")], kind=EngineKind.IMAGE)
    req = SearchRequest(image=Path("foto.png"), mode=SearchMode.STRICT, engines=("pict",))
    snap = await SearchRun(req, [eng]).wait()
    assert eng.last == (None, Path("foto.png"), 10)
    assert [r.url for r in snap.results] == ["https://img.com/a"] and snap.results[0].score == 0.0
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_aggregate.py -q` — Expected: FAIL.

- [ ] **Step 3: Implementar `src/busc/aggregate.py`**

- `merge_results`: posição `pos = rank * len(engine_order) + engine_order.index(nome)`; ignora resultado com `not is_http_url(url)`; agrupa por `normalize_url(url)`; para cada chave guarda todas as ocorrências, escolhe representante = menor `pos`; `engines` = nomes das ocorrências na ordem de `engine_order`; `score` = máximo; `snippet` = mais longo; `title`/`url` = da representante; `normalized_url` = chave. Ordena por `(score, pos)` com `score` invertido (`sorted(key=lambda: (-score, pos))`), usando `dataclasses.replace`.
- `SearchRun`: na construção, status de todos `PENDING`, snapshot inicial, guarda `self.request = request` e `self.warnings = warnings`. `start()` é **síncrono** (`def start(self) -> None`): cria uma task `_run_engine(engine, idx)` por motor via `asyncio.create_task` (a ordem de conclusão é livre) e marca `_started`. `_run_engine`: marca `RUNNING` e notifica; mede `time.monotonic()`; `req = self.request`; `shaped = shape_query(req.text, req.mode) if req.text is not None else None`; dentro de `async with asyncio.timeout(req.timeout):` chama `await engine.search(shaped, image=req.image, limit=req.limit)`; se texto, filtra com `score_result(req.text, r, req.mode, req.fuzzy_threshold)` (consulta **original**, nunca a moldada) e guarda cada aprovado com `replace(r, score=nota, engines=(engine.name,))`; em sucesso marca `DONE` com `count`; `TimeoutError` → `TIMEOUT`, `error=f"tempo esgotado após {req.timeout:g} s"`; `EngineBlocked as e` → `BLOCKED`, `error=str(e)`; `asyncio.CancelledError` → `CANCELLED` e re-levanta; outra `Exception as e` → `ERROR`, `error=str(e) or type(e).__name__`; `finally`: grava `elapsed`, notifica.
- Recalcular snapshot: `per_engine = {nome: resultados}` só dos `DONE` (na ordem de `self.request.engines`), `results = merge_results(per_engine, self.request.engines)`, `done` = todas as tasks terminaram (ou `cancel()` foi chamado). Notificar `on_update(self._snapshot)` após cada mudança.
- `wait()`: chama `start()` se ainda não iniciou; aguarda todas as tasks (`await asyncio.gather(*tasks, return_exceptions=True)`); garante `done=True`, notifica e devolve o snapshot. Chamar `wait()` após `cancel()` devolve o snapshot final.
- `cancel()`: cancela tasks não terminadas, aguarda (`gather(..., return_exceptions=True)`), marca as não terminais como `CANCELLED` com `elapsed`, `done=True`, notifica. Idempotente.

- [ ] **Step 4: Rodar testes**

Run: `uv run pytest tests/test_aggregate.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

- [ ] **Step 5: Commit**

```powershell
git add src/busc/aggregate.py tests/test_aggregate.py; git commit -m "feat: agregacao concorrente, dedupe, ordenacao e cancelamento"
```

---

### Task 6: HTTP compartilhado e resolução segura de `/goto`

**Files:**
- Create: `src/busc/http.py`, `tests/test_http.py`

**Interfaces:**
- Consumes: `is_http_url` (Task 2).
- Produces: `USER_AGENT: str` (Chrome 131 no Windows, `Accept-Language: en-US,en;q=0.9`); `make_client() -> httpx.AsyncClient` (headers `User-Agent`/`Accept-Language`, `timeout=httpx.Timeout(10.0, connect=5.0)`, `follow_redirects=True`); `async is_public_url(url: str) -> bool`; `async resolve_goto_urls(urls: Sequence[str], client: httpx.AsyncClient, *, concurrency: int = 4, timeout: float = 5.0, max_hops: int = 5) -> dict[str, str | None]`.

- [ ] **Step 1: Escrever `tests/test_http.py`**

```python
import asyncio, socket
import httpx, pytest, respx
import busc.http as http

@pytest.fixture
def publico(monkeypatch):
    checadas = []
    async def fake(url):
        checadas.append(url)
        return "interno" not in url
    monkeypatch.setattr(http, "is_public_url", fake)
    return checadas

def fake_gai(*ips):
    def gai(host, port, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]
    return gai

@pytest.mark.parametrize("url,esperado", [
    ("https://93.184.216.34/x", True),
    ("http://127.0.0.1/", False),
    ("http://10.0.0.1/", False),
    ("http://192.168.1.10/", False),
    ("http://169.254.169.254/latest", False),
    ("http://[::1]/", False),
    ("http://[fc00::1]/", False),
    ("http://localhost:8080/", False),
    ("ftp://93.184.216.34/", False),
    ("file:///etc/passwd", False),
])
async def test_is_public_url_literais_e_esquema(url, esperado):
    assert await http.is_public_url(url) is esperado

async def test_is_public_url_resolve_hostname(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_gai("93.184.216.34"))
    assert await http.is_public_url("https://example.com/") is True
    monkeypatch.setattr(socket, "getaddrinfo", fake_gai("93.184.216.34", "10.0.0.5"))
    assert await http.is_public_url("https://example.com/") is False
    def boom(*a, **k): raise socket.gaierror("falhou")
    monkeypatch.setattr(socket, "getaddrinfo", boom)
    assert await http.is_public_url("https://example.com/") is False

async def test_make_client():
    async with http.make_client() as client:
        assert client.headers["user-agent"] == http.USER_AGENT
        assert client.headers["accept-language"].startswith("en-US")

@respx.mock
async def test_resolve_segue_saltos_e_valida_cada_um(publico):
    respx.get("https://www.google.com/goto?url=abc").mock(
        return_value=httpx.Response(302, headers={"Location": "https://meio.example/r"}))
    respx.get("https://meio.example/r").mock(
        return_value=httpx.Response(301, headers={"Location": "https://dest.com/a"}))
    respx.get("https://dest.com/a").mock(return_value=httpx.Response(200))
    async with http.make_client() as client:
        out = await http.resolve_goto_urls(["https://www.google.com/goto?url=abc"], client)
    assert out == {"https://www.google.com/goto?url=abc": "https://dest.com/a"}
    assert publico == [
        "https://www.google.com/goto?url=abc", "https://meio.example/r", "https://dest.com/a"]

@respx.mock(assert_all_called=False)
async def test_resolve_descarta_privado_sem_requisitar(publico):
    respx.get("https://www.google.com/goto?url=abc").mock(
        return_value=httpx.Response(302, headers={"Location": "https://interno.example/x"}))
    rota = respx.get("https://interno.example/x").mock(return_value=httpx.Response(200))
    async with http.make_client() as client:
        out = await http.resolve_goto_urls(["https://www.google.com/goto?url=abc"], client)
    assert out == {"https://www.google.com/goto?url=abc": None}
    assert not rota.called

@respx.mock(assert_all_called=False)
async def test_resolve_limites_e_falhas(publico):
    # 200 direto
    respx.get("https://ok.example/direto").mock(return_value=httpx.Response(200))
    # esquema proibido no Location
    respx.get("https://ok.example/file").mock(
        return_value=httpx.Response(302, headers={"Location": "file:///etc/passwd"}))
    # cadeia longa demais (6 saltos)
    for i in range(6):
        respx.get(f"https://ok.example/h{i}").mock(
            return_value=httpx.Response(302, headers={"Location": f"https://ok.example/h{i+1}"}))
    respx.get("https://ok.example/h6").mock(return_value=httpx.Response(200))
    # erro de rede
    respx.get("https://ok.example/erro").mock(side_effect=httpx.ConnectError("x"))
    async with http.make_client() as client:
        out = await http.resolve_goto_urls([
            "https://ok.example/direto", "https://ok.example/file", "https://ok.example/h0",
            "https://ok.example/erro"], client)
    assert out == {
        "https://ok.example/direto": "https://ok.example/direto",
        "https://ok.example/file": None, "https://ok.example/h0": None, "https://ok.example/erro": None}

@respx.mock
async def test_resolve_timeout_individual(publico):
    async def lento(request):
        await asyncio.sleep(1)
        return httpx.Response(200)
    respx.get("https://ok.example/lento").mock(side_effect=lento)
    async with http.make_client() as client:
        out = await http.resolve_goto_urls(["https://ok.example/lento"], client, timeout=0.05)
    assert out == {"https://ok.example/lento": None}

@respx.mock
async def test_resolve_limita_concorrencia(publico):
    estado = {"agora": 0, "pico": 0}
    async def handler(request):
        estado["agora"] += 1; estado["pico"] = max(estado["pico"], estado["agora"])
        await asyncio.sleep(0.02); estado["agora"] -= 1
        return httpx.Response(200)
    respx.get(url__regex=r"https://ok\.example/\d+").mock(side_effect=handler)
    urls = [f"https://ok.example/{i}" for i in range(8)]
    async with http.make_client() as client:
        out = await http.resolve_goto_urls(urls, client)
    assert all(out[u] == u for u in urls)
    assert 1 < estado["pico"] <= 4
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_http.py -q` — Expected: FAIL.

- [ ] **Step 3: Implementar `src/busc/http.py`**

- `is_public_url`: `urlsplit`; esquema em `{"http","https"}`; host presente; `host` em minúsculas em `{"localhost","localhost.localdomain"}` ou terminando em `.localhost` → `False`; tenta `ipaddress.ip_address(host.strip("[]"))`: se for IP, devolve `ip.is_global`; senão `addrs = await asyncio.to_thread(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)` dentro de `try/except (OSError, ValueError)` → `False`; devolve `bool(addrs) and all(ipaddress.ip_address(a[4][0]).is_global for a in addrs)` (tratar `ValueError` → `False`).
- `resolve_goto_urls`: `sem = asyncio.Semaphore(concurrency)`;para cada URL única uma task `_resolve_one(url)`; retorno em `dict` mantendo a ordem de entrada. `_resolve_one`: dentro de `async with asyncio.timeout(timeout):`; `atual = url`; se `not await is_public_url(atual)` → `None`; para `hop in range(max_hops + 1)`: `resp = await client.get(atual, follow_redirects=False)`; se status 200 → `return atual`; se status em `{301,302,303,307,308}` e houver `Location` → `nxt = urljoin(atual, location)`; se `hop == max_hops` ou `not await is_public_url(nxt)` → `None`; `atual = nxt`; senão → `None`. `TimeoutError`, `httpx.HTTPError`, `ValueError` → `None`. Sempre libera o semáforo.
- `make_client`: constrói `httpx.AsyncClient(headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}, timeout=httpx.Timeout(10.0, connect=5.0), follow_redirects=True)`.

- [ ] **Step 4: Rodar testes**

Run: `uv run pytest tests/test_http.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

- [ ] **Step 5: Commit**

```powershell
git add src/busc/http.py tests/test_http.py; git commit -m "feat: cliente HTTP e resolucao segura de redirecionamentos /goto"
```

---

### Task 7: Motor Bing

**Files:**
- Create: `src/busc/engines/bing.py`, `tests/fixtures/bing.html` (real, capturado), `tests/test_bing.py`
- Modify: `src/busc/engines/__init__.py`

**Interfaces:**
- Consumes: `SearchEngine`, `EngineContext`; `register`; `SearchResult`, `EngineBlocked`, `EngineParseError`; `is_http_url`; `USER_AGENT`.
- Produces: `decode_bing_url(href: str) -> str | None`; `parse_bing(html: str, limit: int) -> list[SearchResult]`; `class BingEngine(SearchEngine)` com `name = "bing"`, `kind = EngineKind.TEXT`, `needs_browser = False`.

- [ ] **Step 1: Capturar fixture real do Bing e commitar**

```powershell
New-Item -ItemType Directory -Force tests/fixtures | Out-Null
uv run python -c "import pathlib, httpx; from busc.http import USER_AGENT; r = httpx.get('https://www.bing.com/search', params={'q': 'python asyncio', 'count': 10, 'setlang': 'en'}, headers={'User-Agent': USER_AGENT, 'Accept-Language': 'en-US,en;q=0.9'}, timeout=20); pathlib.Path('tests/fixtures/bing.html').write_bytes(r.content); print(r.status_code, len(r.content))"
```
Expected: `200` e mais de 50000 bytes. Se vier sem `li.b_algo`, tente de novo com `q=python` — a fixture precisa ter resultados.

- [ ] **Step 2: Escrever `tests/test_bing.py`**

```python
import base64
from pathlib import Path
import httpx, pytest, respx
from busc.engines.base import EngineContext
from busc.engines.bing import BingEngine, decode_bing_url, parse_bing
from busc.models import EngineBlocked, EngineParseError, EngineKind
from busc.registry import all_engines

FIXTURE = Path(__file__).parent / "fixtures" / "bing.html"

def bing_ck(target: str) -> str:
    u = base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    return f"https://www.bing.com/ck/a?!&&p=abc&u=a1{u}&ntb=1"

def test_decode_bing_url():
    alvo = "https://docs.python.org/3/library/asyncio.html?a=1"
    assert decode_bing_url(bing_ck(alvo)) == alvo
    assert decode_bing_url("https://example.com/x") == "https://example.com/x"
    assert decode_bing_url("https://www.bing.com/ck/a?u=a1%%%") is None
    assert decode_bing_url(bing_ck("javascript:alert(1)")) is None

def test_parse_fixture_real():
    html = FIXTURE.read_text(encoding="utf-8", errors="ignore")
    res = parse_bing(html, 10)
    assert 5 <= len(res) <= 10
    assert all(r.url.startswith("https://") and "bing.com/ck/" not in r.url for r in res)
    assert all(r.title and "<strong>" not in r.title for r in res)
    assert len({r.url for r in res}) == len(res)
    assert len(parse_bing(html, 3)) == 3

def test_parse_bloqueio_vazio_e_desconhecido():
    with pytest.raises(EngineBlocked):
        parse_bing('<html><body><form id="captcha-form">captcha</form></body></html>', 10)
    assert parse_bing('<ol id="b_results"><li class="b_no">There are no results</li></ol>', 10) == []
    with pytest.raises(EngineParseError):
        parse_bing("<html><body>nada</body></html>", 10)

@respx.mock
async def test_engine_usa_consulta_moldada_e_limite():
    html = FIXTURE.read_text(encoding="utf-8", errors="ignore")
    rota = respx.get(url__startswith="https://www.bing.com/search").mock(
        return_value=httpx.Response(200, text=html))
    async with httpx.AsyncClient() as client:
        eng = BingEngine(EngineContext(http=client, browser=None))
        res = await eng.search('"busca reversa"', limit=4)
    assert len(res) == 4
    req = rota.calls[0].request
    assert req.url.params["q"] == '"busca reversa"' and req.url.params["count"] == "4"

def test_registro_do_bing():
    cls = all_engines()["bing"]
    assert cls.kind is EngineKind.TEXT and cls.needs_browser is False
```

- [ ] **Step 3: Rodar e ver falhar**

Run: `uv run pytest tests/test_bing.py -q` — Expected: FAIL.

- [ ] **Step 4: Implementar `src/busc/engines/bing.py` e registrá-lo**

- `decode_bing_url`: `p = urlsplit(href)`; se host em `{"www.bing.com","bing.com"}` e caminho começa com `/ck/`: pega `u = parse_qs(p.query).get("u", [""])[0]`; exige prefixo `"a1"`; `s = u[2:] + "=" * (-len(u[2:]) % 4)`; `base64.urlsafe_b64decode(s)` → utf-8 (qualquer erro de decodificação → `None`); devolve o alvo só se `is_http_url(alvo)`, senão `None`. Fora do `/ck/`, devolve `href` se `is_http_url(href)` senão `None`.
- `parse_bing`: `BeautifulSoup(html, "html.parser")`; `blocks = soup.select("li.b_algo")`; para cada bloco até `limit`: `a = bloco.select_one("h2 a[href]")`; `url = decode_bing_url(a["href"])`; se `url` nulo pula; `title = a.get_text(" ", strip=True)`; `p = bloco.select_one(".b_caption p") or bloco.select_one("p")`; `snippet = p.get_text(" ", strip=True) if p else ""`; adiciona `SearchResult(url=url, title=title, snippet=snippet)`. Se não achou nenhum bloco: `re.search(r"captcha|unusual traffic", html, re.I)` → `EngineBlocked("Bing pediu verificação (CAPTCHA)")`; `"b_no" in html or "There are no results" in html` → `[]`; senão `EngineParseError("não consegui interpretar a página do Bing")`.
- `BingEngine` decorado com `@register`: `async def search(self, query, *, image=None, limit=10)`: `resp = await self.ctx.http.get("https://www.bing.com/search", params={"q": query, "count": limit, "setlang": "en"})`; `resp.raise_for_status()`; `return parse_bing(resp.text, limit)`.
- `src/busc/engines/__init__.py`: `from busc.engines import bing` (e `__all__ = ["bing"]`).

- [ ] **Step 5: Rodar testes e commitar**

Run: `uv run pytest tests/test_bing.py tests/test_registry.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

```powershell
git add src/busc/engines/bing.py src/busc/engines/__init__.py tests/test_bing.py tests/fixtures/bing.html; git commit -m "feat: motor Bing com decodificacao de links ck/a"
```

---

### Task 8: Navegador headless e fixtures reais

**Files:**
- Create: `src/busc/browser.py`, `tools/capture_fixtures.py`, `tests/test_browser.py`, fixtures `tests/fixtures/google.html` e `tests/fixtures/lens.html`
- Modify: `src/busc/engines/base.py` (troca `browser: Any` por `BrowserManager` via `TYPE_CHECKING`), `pyproject.toml` (`[tool.basedpyright] include = ["src", "tools"]`)

**Interfaces:**
- Consumes: `BrowserUnavailable` (Task 2).
- Produces:
  - `CHANNELS: tuple[str | None, ...]` = `("msedge", "chrome", None)` no Windows, `("chrome", None)` no resto.
  - `async def wait_and_content(page, url: str, *, wait_for: str | None = None, timeout: float = 12.0) -> str`.
  - `class BrowserSession`: `__init__(self, context: BrowserContext)`; `@asynccontextmanager async def page(self, *, block_resources: bool = True) -> AsyncIterator[Page]` (cria a página no contexto compartilhado, bloqueia recursos e fecha só a página ao sair); `async def load_html(self, url: str, *, wait_for: str | None = None, timeout: float = 12.0) -> str`.
  - `async def _start_playwright() -> Playwright: return await async_playwright().start()`; `class BrowserManager`: `__init__(self, *, playwright_factory: Callable[[], Awaitable[Playwright]] = _start_playwright)`; `@asynccontextmanager async def search(self) -> AsyncIterator[BrowserSession]` (um contexto do navegador por busca; fecha o contexto ao sair, inclusive em cancelamento); `async def load_html(self, url: str, *, wait_for: str | None = None, timeout: float = 12.0) -> str` (conveniência: `async with self.search() as sessao: return await sessao.load_html(...)`); `async def close(self) -> None`.

- [ ] **Step 1: Escrever `tests/test_browser.py` com fakes (sem navegador real)**

```python
import asyncio
import pytest
from playwright.async_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError
from busc.browser import CHANNELS, BrowserManager, wait_and_content
from busc.models import BrowserUnavailable

class FakeRequest:
    def __init__(self, resource_type): self.resource_type = resource_type
class FakeRoute:
    def __init__(self, resource_type): self.request = FakeRequest(resource_type); self.acao = None
    async def abort(self): self.acao = "abort"
    async def continue_(self): self.acao = "continue"
class FakePage:
    def __init__(self, *, html="<html>ok</html>", wait_timeout=False):
        self.html = html; self.wait_timeout = wait_timeout; self.acoes = []; self.handlers = []; self.closed = False
    async def route(self, pattern, handler): self.handlers.append(handler)
    async def goto(self, url, **kw): self.acoes.append(("goto", url, kw))
    async def wait_for_selector(self, selector, **kw):
        self.acoes.append(("wait", selector))
        if self.wait_timeout: raise PlaywrightTimeoutError("tempo")
    async def content(self): return self.html
    async def close(self): self.closed = True
class FakeContext:
    def __init__(self, page_factory, **kw): self.page_factory = page_factory; self.pages = []; self.closed = False; self.kwargs = kw
    async def new_page(self):
        p = self.page_factory(); self.pages.append(p); return p
    async def close(self): self.closed = True
class FakeBrowser:
    def __init__(self, page_factory): self.page_factory = page_factory; self.contexts = []; self.closed = False
    async def new_context(self, **kw):
        ctx = FakeContext(self.page_factory, **kw); self.contexts.append(ctx); return ctx
    async def close(self): self.closed = True
class FakeChromium:
    def __init__(self, browser, fail=()): self.browser = browser; self.fail = set(fail); self.tried = []
    async def launch(self, channel=None, **kw):
        self.tried.append(channel)
        if channel in self.fail: raise PlaywrightError(f"sem canal {channel}")
        return self.browser
class FakePW:
    def __init__(self, chromium): self.chromium = chromium; self.stopped = False
    async def stop(self): self.stopped = True

def montar(factory=None, *, fail=()):
    browser = FakeBrowser(factory or (lambda: FakePage())); chromium = FakeChromium(browser, fail); pw = FakePW(chromium)
    async def pw_factory(): return pw
    return BrowserManager(playwright_factory=pw_factory), pw, chromium, browser

async def test_fallback_de_canal_reuso_e_contexto_por_busca():
    bm, pw, chromium, browser = montar(fail={CHANNELS[0]})
    async with bm.search():
        pass
    assert chromium.tried == list(CHANNELS[:2])            # pulou o primeiro e ficou no segundo
    ctx = browser.contexts[0]
    assert ctx.closed and ctx.kwargs["locale"] == "en-US"
    async with bm.search():
        pass
    assert chromium.tried == list(CHANNELS[:2])            # reaproveitou o navegador
    assert len(browser.contexts) == 2 and browser.contexts[1].closed
    assert browser.contexts[1] is not ctx                  # contexto novo por busca
    await bm.close(); await bm.close()                     # idempotente
    assert browser.closed and pw.stopped

async def test_paginas_da_mesma_busca_compartilham_contexto():
    bm, pw, chromium, browser = montar()
    async with bm.search() as sessao:
        async with sessao.page() as p1:
            async with sessao.page() as p2:
                assert p1 is not p2
    ctx = browser.contexts[0]
    assert len(browser.contexts) == 1 and len(ctx.pages) == 2
    assert ctx.closed and all(p.closed for p in ctx.pages)  # fecha páginas e contexto

async def test_sem_navegador_erro_acionavel():
    bm, pw, *_ = montar(fail=set(CHANNELS))
    with pytest.raises(BrowserUnavailable, match="playwright install chromium"):
        async with bm.search():
            pass
    assert pw.stopped

async def test_load_html_ignora_timeout_do_seletor_e_bloqueia_recursos():
    page = FakePage(wait_timeout=True)
    bm, pw, chromium, browser = montar(lambda: page)
    assert await bm.load_html("https://x.example/", wait_for="a.zReHs", timeout=3.0) == "<html>ok</html>"
    assert page.acoes[0][1] == "https://x.example/" and page.acoes[0][2]["timeout"] == 3000
    assert page.acoes[1] == ("wait", "a.zReHs")
    handler = page.handlers[0]
    img, js = FakeRoute("image"), FakeRoute("script")
    await handler(img); await handler(js)
    assert img.acao == "abort" and js.acao == "continue"
    assert page.closed and browser.contexts[0].closed   # load_html abriu e fechou um contexto próprio

async def test_cancelamento_fecha_pagina_e_contexto():
    bm, pw, chromium, browser = montar()
    with pytest.raises(asyncio.CancelledError):
        async with bm.search() as sessao:
            async with sessao.page():
                raise asyncio.CancelledError
    ctx = browser.contexts[0]
    assert ctx.pages[0].closed and ctx.closed

async def test_cancelamento_durante_lancamento_nao_vaza_navegador():
    class ChromiumLento:
        async def launch(self, channel=None, **kw): await asyncio.sleep(10)
    pw = FakePW(ChromiumLento())
    async def factory(): return pw
    bm = BrowserManager(playwright_factory=factory)
    task = asyncio.create_task(bm.load_html("https://x.example/"))
    await asyncio.sleep(0); await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert pw.stopped
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_browser.py -q` — Expected: FAIL.

- [ ] **Step 3: Implementar `src/busc/browser.py`**

- `_ensure_started` (sob `asyncio.Lock`): devolve o navegador se aberto; se `_pw` nulo, `self._pw = await self._playwright_factory()`; percorre `CHANNELS` com `await pw.chromium.launch(headless=True, channel=canal)`, aceitando o primeiro que não levantar `PlaywrightError`; qualquer `BaseException` (inclusive `CancelledError`) durante a subida → `await self._cleanup()` e re-levanta; se nenhum canal abrir → `await self._cleanup()` e `BrowserUnavailable("Nenhum navegador disponível. Instale o Chrome/Edge ou execute: uv run playwright install chromium")`.
- `_cleanup`: fecha `_browser` se existir (ignorando `Exception`), chama `_pw.stop()` (ignorando `Exception`), zera ambos. `close()` chama `_cleanup()`; é idempotente.
- `BrowserManager.search()`: `browser = await self._ensure_started()`; `context = await browser.new_context(locale="en-US")`; `try: yield BrowserSession(context)`; no `finally`, fecha `context` (`try/except Exception`). Se `new_context` falhar/cancelar, nada fica aberto e a exceção propaga. (Um contexto por operação de busca de cada motor; buscas diferentes nunca compartilham contexto.)
- `BrowserSession.page(block_resources=True)`: `page = await self._context.new_page()`; se `block_resources`, registra `page.route("**/*", handler)` que aborta quando `route.request.resource_type in {"image", "media", "font"}` e senão `continue_()` (se o registro falhar/cancelar, fecha a página e re-levanta); `yield page`; no `finally`, fecha só a `page` (`try/except Exception`) — o contexto continua aberto para as outras páginas da mesma busca.
- `BrowserSession.load_html`: `async with self.page() as page: return await wait_and_content(page, url, wait_for=wait_for, timeout=timeout)`.
- `BrowserManager.load_html`: `async with self.search() as sessao: return await sessao.load_html(url, wait_for=wait_for, timeout=timeout)`.
- `wait_and_content`: `goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)`; se `wait_for`, `wait_for_selector(wait_for, timeout=timeout * 1000)` engolindo `PlaywrightTimeoutError`; devolve `page.content()`.
- `src/busc/engines/base.py`: agora que `busc.browser` existe, trocar o `browser: Any` temporário por `if TYPE_CHECKING: from busc.browser import BrowserManager` e `browser: "BrowserManager"` no `EngineContext`.

- [ ] **Step 4: Criar `tools/capture_fixtures.py` e capturar fixtures**

```python
"""Captura fixtures reais para os testes offline (precisa de rede; não faz parte do pacote)."""
import asyncio, re
from pathlib import Path
from busc.browser import BrowserManager

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
ALVOS = {
    "google.html": ("https://www.google.com/search?q=python+asyncio&hl=en&num=10", "a.zReHs, #captcha-form"),
    "lens.html": ("https://lens.google.com/uploadbyurl?url=https%3A%2F%2Fen.wikipedia.org%2Fstatic%2Fimages%2Ficons%2Fwikipedia.png&hl=en", "a.zReHs, #captcha-form"),
}

async def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    bm = BrowserManager()
    try:
        for nome, (url, espera) in ALVOS.items():
            html = await bm.load_html(url, wait_for=espera, timeout=20.0)
            (FIXTURES / nome).write_text(html, encoding="utf-8")
            print(nome, len(html), "zReHs:", len(re.findall(r'class="[^"]*zReHs', html)), "captcha:", "captcha-form" in html)
    finally:
        await bm.close()

if __name__ == "__main__":
    asyncio.run(main())
```

No `pyproject.toml`, atualize `[tool.basedpyright]` para `include = ["src", "tools"]` (o diretório `tools/` passa a existir).

Run: `uv run python tools\capture_fixtures.py`
Expected: `google.html` e `lens.html` com `zReHs >= 5` e `captcha: False`. Se vier 0 ou captcha, rode de novo mais tarde; fixture sem resultados não serve.

- [ ] **Step 5: Rodar testes e commitar**

Run: `uv run pytest tests/test_browser.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

```powershell
git add pyproject.toml src/busc/browser.py src/busc/engines/base.py tools/capture_fixtures.py tests/test_browser.py tests/fixtures/google.html tests/fixtures/lens.html; git commit -m "feat: navegador headless reutilizavel e fixtures reais"
```

---

### Task 9: Motores Google e Google Lens

**Files:**
- Create: `src/busc/engines/google.py`, `src/busc/engines/lens.py`, `tests/test_google.py`, `tests/test_lens.py`
- Modify: `src/busc/engines/__init__.py`

**Interfaces:**
- Consumes: `SearchEngine`, `EngineContext`, `register`; `SearchResult`, `EngineBlocked`, `EngineParseError`, `InvalidImage`; `resolve_goto_urls` (Task 6); `BrowserManager.search`/`BrowserSession` (Task 8); `is_http_url`; `read_image` (Task 11 — nesta task, importar de `busc.images`, criado no Step 0 abaixo).
- Produces:
  - `google.py`: `GOOGLE_WAIT = "a.zReHs, #captcha-form"`, `GOTO_PREFIX = "https://www.google.com/goto?"`, `parse_google_dom(html: str, limit: int, *, source: str = "Google") -> list[SearchResult]`, `async finalize_google_links(results: Sequence[SearchResult], client: httpx.AsyncClient) -> list[SearchResult]`, `class GoogleEngine(SearchEngine)` (`name="google"`, `kind=TEXT`, `needs_browser=True`).
  - `lens.py`: `LENS_UPLOAD_URL = "https://lens.google.com/v3/upload"`, `LENS_HOSTS = frozenset({"www.google.com", "lens.google.com"})`, `MAX_LENS_REDIRECTS = 5`, `async lens_search_html(ctx: EngineContext, image: Path, *, timeout: float = 15.0) -> str`, `class LensEngine(SearchEngine)` (`name="lens"`, `kind=IMAGE`, `needs_browser=True`).

- [ ] **Step 0: Criar `src/busc/images.py` mínimo (completo na Task 11)**

```python
from pathlib import Path
from busc.models import InvalidImage

MAGIC = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))

def read_image(path: Path) -> tuple[str, bytes]:
    """Valida existência, tamanho (MAX_IMAGE_BYTES), assinatura; devolve (mime, bytes)."""
```
Regras: não existe/não é arquivo → `InvalidImage(f"arquivo de imagem não encontrado: {path}")`; `stat().st_size > MAX_IMAGE_BYTES` → `InvalidImage("imagem maior que 20 MiB")`; `data = path.read_bytes()`; JPEG/PNG/GIF por `MAGIC`; WebP se `data[:4] == b"RIFF" and data[8:12] == b"WEBP"` → `"image/webp"`; senão `InvalidImage(f"arquivo não é uma imagem suportada (JPEG/PNG/WebP/GIF): {path}")`. `MAX_IMAGE_BYTES = 20 * 1024 * 1024`.

- [ ] **Step 1: Escrever `tests/test_google.py`**

```python
from pathlib import Path
import pytest
from busc.engines import google as g
from busc.engines.base import EngineContext
from busc.engines.google import GOOGLE_WAIT, GoogleEngine, finalize_google_links, parse_google_dom
from busc.models import EngineBlocked, EngineKind, EngineParseError, SearchResult
from busc.registry import all_engines

FIXTURE = Path(__file__).parent / "fixtures" / "google.html"
def html(): return FIXTURE.read_text(encoding="utf-8", errors="ignore")

def test_parse_fixture_real():
    res = parse_google_dom(html(), 10)
    assert 5 <= len(res) <= 10
    assert all(r.url.startswith("https://www.google.com/goto?") for r in res)
    assert all(r.title for r in res)
    assert sum(bool(r.snippet) for r in res) >= len(res) // 2
    assert len({r.url for r in res}) == len(res)
    assert len(parse_google_dom(html(), 2)) == 2

def test_parse_bloqueio_vazio_e_desconhecido():
    with pytest.raises(EngineBlocked):
        parse_google_dom('<html><body><form id="captcha-form"></form></body></html>', 10)
    assert parse_google_dom('<div id="search">did not match any documents</div>', 10) == []
    with pytest.raises(EngineParseError, match="Google"):
        parse_google_dom("<html><body>shell</body></html>", 10)

async def test_finalize_resolve_so_goto_e_descarta_falhas(monkeypatch):
    chamadas = []
    async def fake(urls, client):
        chamadas.append(list(urls))
        return {u: None if "b" in u else "https://ok.example/" + str(i) for i, u in enumerate(urls)}
    monkeypatch.setattr(g, "resolve_goto_urls", fake)
    entrada = [
        SearchResult(url="https://www.google.com/goto?url=a", title="A"),
        SearchResult(url="https://www.google.com/goto?url=b", title="B"),
        SearchResult(url="https://direto.example/", title="D"),
    ]
    saida = await finalize_google_links(entrada, client=None)
    assert [r.url for r in saida] == ["https://ok.example/0", "https://direto.example/"]
    assert saida[0].title == "A"
    assert chamadas == [["https://www.google.com/goto?url=a", "https://www.google.com/goto?url=b"]]

class FakeScope:
    def __init__(self, browser): self.browser = browser
    async def load_html(self, url, *, wait_for=None, timeout=12.0):
        self.browser.calls.append((url, wait_for)); return self.browser.conteudo
    async def __aenter__(self): return self
    async def __aexit__(self, *a): self.browser.fechados += 1

class FakeBrowser:
    def __init__(self, conteudo): self.conteudo = conteudo; self.calls = []; self.fechados = 0
    def search(self): return FakeScope(self)

async def test_engine_monta_url_renderiza_e_resolve(monkeypatch):
    async def fake(urls, client):
        return {u: f"https://dest.example/{i}" for i, u in enumerate(urls)}
    monkeypatch.setattr(g, "resolve_goto_urls", fake)
    browser = FakeBrowser(html())
    res = await GoogleEngine(EngineContext(http=None, browser=browser)).search('"busca reversa"', limit=5)
    assert len(res) == 5 and all(r.url.startswith("https://dest.example/") for r in res)
    url, espera = browser.calls[0]
    assert url.startswith("https://www.google.com/search?q=%22busca+reversa%22") and "hl=en" in url and "num=5" in url
    assert espera == GOOGLE_WAIT
    assert browser.fechados == 1                # usou um contexto de busca e fechou

def test_registro():
    cls = all_engines()["google"]
    assert cls.kind is EngineKind.TEXT and cls.needs_browser is True
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_google.py -q` — Expected: FAIL.

- [ ] **Step 3: Implementar `src/busc/engines/google.py`**

- `parse_google_dom`: `soup = BeautifulSoup(html, "html.parser")`; `anchors = soup.select("a.zReHs[href]")`. Se vazio: `re.search(r"captcha|unusual traffic|before you continue", html, re.I)` → `EngineBlocked(f"{source} pediu verificação (CAPTCHA) ou consentimento")`; `re.search(r"did not match any documents|no visual matches|didn't find any", html, re.I)` → `[]`; senão `EngineParseError(f"não consegui interpretar a página do {source}")`. Para cada âncora até `limit`: `h3 = a.find("h3")`; sem `h3` ou sem texto → pula; `href = a["href"]`; começa com `/goto?` → `"https://www.google.com" + href`; começa com `http` → `href`; senão pula. `card = a.find_parent("div", class_="MjjYud")`; `s = card.select_one("div.VwiC3b") if card else None`; `snippet = s.get_text(" ", strip=True) if s else ""`. Devolve `SearchResult(url, title, snippet)`.
- `finalize_google_links`: `gotos = list(dict.fromkeys(r.url for r in results if r.url.startswith(GOTO_PREFIX)))`; `mapa = await resolve_goto_urls(gotos, client) if gotos else {}`; para cada `r`: goto → `alvo = mapa.get(r.url)`; nulo → descarta; senão `replace(r, url=alvo)`; URL direta só passa se `is_http_url`.
- `GoogleEngine` (`@register`): `url = "https://www.google.com/search?" + urlencode({"q": query, "hl": "en", "num": limit})`; `async with self.ctx.browser.search() as sessao: html = await sessao.load_html(url, wait_for=GOOGLE_WAIT, timeout=12.0)`; `return await finalize_google_links(parse_google_dom(html, limit), self.ctx.http)` (o contexto da busca fecha ao sair do bloco, inclusive por cancelamento).

- [ ] **Step 4: Escrever `tests/test_lens.py` e implementar `src/busc/engines/lens.py`**

```python
from pathlib import Path
import httpx, pytest, respx
from busc.engines import lens as lens_mod
from busc.engines.base import EngineContext
from busc.engines.google import GOOGLE_WAIT
from busc.engines.lens import LENS_UPLOAD_URL, MAX_LENS_REDIRECTS, LensEngine, lens_search_html
from busc.models import EngineKind, EngineParseError, InvalidImage
from busc.registry import all_engines

FIXTURE = Path(__file__).parent / "fixtures" / "lens.html"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

class FakeScope:
    def __init__(self, browser): self.browser = browser
    async def load_html(self, url, *, wait_for=None, timeout=12.0):
        self.browser.calls.append((url, wait_for)); return self.browser.conteudo
    async def __aenter__(self): return self
    async def __aexit__(self, *a): self.browser.fechados += 1

class FakeBrowser:
    def __init__(self, conteudo): self.conteudo = conteudo; self.calls = []; self.fechados = 0
    def search(self): return FakeScope(self)

@respx.mock
async def test_upload_e_render(tmp_path):
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    respx.post(url__startswith=LENS_UPLOAD_URL).mock(return_value=httpx.Response(
        302, headers={"Location": "https://www.google.com/search?vsrid=xyz"}))
    final = respx.get("https://www.google.com/search?vsrid=xyz").mock(return_value=httpx.Response(200, text="ok"))
    browser = FakeBrowser("<html>lens</html>")
    async with httpx.AsyncClient() as client:              # sem follow_redirects: o Lens segue à mão
        html = await lens_search_html(EngineContext(http=client, browser=browser), img)
    assert html == "<html>lens</html>" and final.called
    corpo = respx.calls[0].request.content
    assert b'name="encoded_image"' in corpo and b"foto.png" in corpo
    assert browser.calls[0] == ("https://www.google.com/search?vsrid=xyz", GOOGLE_WAIT)
    assert browser.fechados == 1

@respx.mock(assert_all_called=False)
async def test_upload_para_host_inesperado_falha_sem_requisitar(tmp_path):
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    respx.post(url__startswith=LENS_UPLOAD_URL).mock(return_value=httpx.Response(
        302, headers={"Location": "https://evil.example/x"}))
    evil = respx.get("https://evil.example/x").mock(return_value=httpx.Response(200, text="x"))
    browser = FakeBrowser("nunca")
    async with httpx.AsyncClient() as client:
        with pytest.raises(EngineParseError):
            await lens_search_html(EngineContext(http=client, browser=browser), img)
    assert not evil.called and browser.calls == [] and browser.fechados == 0

@respx.mock(assert_all_called=False)
async def test_cadeia_de_redirecionamentos_valida_cada_salto(tmp_path):
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    respx.post(url__startswith=LENS_UPLOAD_URL).mock(return_value=httpx.Response(
        302, headers={"Location": "https://lens.google.com/ok"}))
    respx.get("https://lens.google.com/ok").mock(return_value=httpx.Response(
        302, headers={"Location": "http://www.google.com/inseguro"}))
    inseguro = respx.get("http://www.google.com/inseguro").mock(return_value=httpx.Response(200, text="x"))
    browser = FakeBrowser("nunca")
    async with httpx.AsyncClient() as client:
        with pytest.raises(EngineParseError):
            await lens_search_html(EngineContext(http=client, browser=browser), img)
    assert not inseguro.called and browser.calls == []

@respx.mock(assert_all_called=False)
async def test_excesso_de_saltos_falha_sem_requisitar(tmp_path):
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    respx.post(url__startswith=LENS_UPLOAD_URL).mock(return_value=httpx.Response(
        302, headers={"Location": "https://lens.google.com/0"}))
    for i in range(MAX_LENS_REDIRECTS):
        respx.get(f"https://lens.google.com/{i}").mock(return_value=httpx.Response(
            302, headers={"Location": f"https://lens.google.com/{i + 1}"}))
    alem = respx.get(f"https://lens.google.com/{MAX_LENS_REDIRECTS}").mock(return_value=httpx.Response(200, text="x"))
    async with httpx.AsyncClient() as client:
        with pytest.raises(EngineParseError):
            await lens_search_html(EngineContext(http=client, browser=FakeBrowser("nunca")), img)
    assert not alem.called

async def test_imagem_invalida_falha_antes_da_rede(tmp_path):
    ruim = tmp_path / "x.png"; ruim.write_bytes(b"nao e imagem")
    with pytest.raises(InvalidImage):
        await lens_search_html(EngineContext(http=None, browser=None), ruim)

async def test_engine_parseia_e_resolve(monkeypatch):
    async def fake_resolve(urls, client):
        return {u: f"https://match.example/{i}" for i, u in enumerate(urls)}
    async def fake_html(ctx, image, *, timeout=15.0):
        return FIXTURE.read_text(encoding="utf-8", errors="ignore")
    monkeypatch.setattr("busc.engines.google.resolve_goto_urls", fake_resolve)
    monkeypatch.setattr(lens_mod, "lens_search_html", fake_html)
    res = await LensEngine(EngineContext(http=None, browser=None)).search(None, image=Path("foto.png"), limit=10)
    assert 5 <= len(res) <= 10 and all(r.url.startswith("https://match.example/") for r in res)
    assert len(await LensEngine(EngineContext(http=None, browser=None)).search(None, image=Path("foto.png"), limit=3)) == 3

def test_registro():
    cls = all_engines()["lens"]
    assert cls.kind is EngineKind.IMAGE and cls.needs_browser is True
```

Implementação de `lens_search_html`: `mime, data = read_image(image)`; `upload = f"{LENS_UPLOAD_URL}?stcs={int(time.time() * 1000)}"`; `resp = await ctx.http.post(upload, files={"encoded_image": (image.name, data, mime)}, follow_redirects=False)`; para `_ in range(MAX_LENS_REDIRECTS)`: se `resp.status_code` não estiver em `{301, 302, 303, 307, 308}` → `break`; `location = resp.headers.get("location")`; `nxt = urljoin(str(resp.url), location or "")`; `p = urlsplit(nxt)`; se `not location` ou `p.scheme != "https"` ou `(p.hostname or "").lower() not in LENS_HOSTS` → `EngineParseError("Google Lens redirecionou para um endereço inesperado")` **antes** de qualquer requisição; `resp = await ctx.http.get(nxt, follow_redirects=False)`; se o laço terminar sem `break` (saltos esgotados) → mesma `EngineParseError`. Depois: `final = str(resp.url)`; `p = urlsplit(final)`; se `resp.status_code >= 400` ou `p.scheme != "https"` ou `(p.hostname or "").lower() not in LENS_HOSTS` → mesma `EngineParseError`; `async with ctx.browser.search() as sessao: return await sessao.load_html(final, wait_for=GOOGLE_WAIT, timeout=timeout)`. Nunca usar `follow_redirects=True` no POST nem nos saltos (o cliente compartilhado continua com `follow_redirects=True` para o resto). `LensEngine.search` (`@register`): sem `image` → `InvalidImage("busca de imagem requer um arquivo")`; `html = await lens_search_html(self.ctx, image)`; `return await finalize_google_links(parse_google_dom(html, limit, source="Google Lens"), self.ctx.http)` (importa `finalize_google_links`/`parse_google_dom`/`GOOGLE_WAIT` de `busc.engines.google`). `engines/__init__.py` passa a importar `bing, google, lens`.

- [ ] **Step 5: Rodar testes e commitar**

Run: `uv run pytest tests/test_google.py tests/test_lens.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

```powershell
git add src/busc/images.py src/busc/engines/google.py src/busc/engines/lens.py src/busc/engines/__init__.py tests/test_google.py tests/test_lens.py; git commit -m "feat: motores Google e Google Lens"
```

---

### Task 10: Motor DuckDuckGo

**Files:**
- Create: `src/busc/engines/duckduckgo.py`, `tests/test_duckduckgo.py`
- Modify: `src/busc/engines/__init__.py`

**Interfaces:**
- Consumes: `SearchEngine`, `EngineContext`, `register`; `SearchResult`, `EngineBlocked`, `EngineParseError`; `is_http_url`.
- Produces: `DDG_WAIT = "a.result__a"`; `parse_ddg(html: str, limit: int) -> list[SearchResult]`; `class DuckDuckGoEngine(SearchEngine)` (`name="duckduckgo"`, `kind=TEXT`, `needs_browser=True`).

- [ ] **Step 1: Escrever `tests/test_duckduckgo.py`**

```python
import pytest
from busc.engines.base import EngineContext
from busc.engines.duckduckgo import DDG_WAIT, DuckDuckGoEngine, parse_ddg
from busc.models import EngineBlocked, EngineKind, EngineParseError
from busc.registry import all_engines

RESULTADOS = """
<html><body>
<div class="result results_links">
  <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpage%3Fa%3D1&rut=abc">Example <b>Page</b></a>
  <a class="result__snippet">Primeiro trecho</a>
</div>
<div class="result results_links">
  <a class="result__a" href="https://direct.example/doc">Documento direto</a>
  <div class="result__snippet">Segundo trecho</div>
</div>
</body></html>
"""
BLOQUEIO = '<html><body><div class="anomaly-modal__title">Unfortunately, bots use DuckDuckGo too.</div></body></html>'

def test_parse_resultados_e_uddg():
    res = parse_ddg(RESULTADOS, 10)
    assert [r.url for r in res] == ["https://example.com/page?a=1", "https://direct.example/doc"]
    assert res[0].title == "Example Page" and res[0].snippet == "Primeiro trecho"
    assert res[1].snippet == "Segundo trecho"
    assert len(parse_ddg(RESULTADOS, 1)) == 1

def test_parse_bloqueio_e_desconhecido():
    with pytest.raises(EngineBlocked, match="anti-bot"):
        parse_ddg(BLOQUEIO, 10)
    with pytest.raises(EngineParseError):
        parse_ddg("<html><body>nada</body></html>", 10)

class FakeScope:
    def __init__(self, browser): self.browser = browser
    async def load_html(self, url, *, wait_for=None, timeout=12.0):
        self.browser.calls.append((url, wait_for)); return self.browser.conteudo
    async def __aenter__(self): return self
    async def __aexit__(self, *a): self.browser.fechados += 1

class FakeBrowser:
    def __init__(self, conteudo): self.conteudo = conteudo; self.calls = []; self.fechados = 0
    def search(self): return FakeScope(self)

async def test_engine_url_e_render():
    browser = FakeBrowser(RESULTADOS)
    res = await DuckDuckGoEngine(EngineContext(http=None, browser=browser)).search('"x y"', limit=7)
    assert len(res) == 2
    url, espera = browser.calls[0]
    assert url.startswith("https://duckduckgo.com/?") and "q=%22x+y%22" in url and "ia=web" in url and "kl=us-en" in url
    assert espera == DDG_WAIT and browser.fechados == 1

def test_registro():
    cls = all_engines()["duckduckgo"]
    assert cls.kind is EngineKind.TEXT and cls.needs_browser is True
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_duckduckgo.py -q` — Expected: FAIL.

- [ ] **Step 3: Implementar `src/busc/engines/duckduckgo.py`**

- `parse_ddg`: `soup = BeautifulSoup(html, "html.parser")`; `anchors = soup.select("a.result__a")`; se vazio: `html` contém `anomaly-modal`, `bots use DuckDuckGo too` ou `anomalyDetectionBlock` (case-insensitive) → `EngineBlocked("DuckDuckGo exibiu página anti-bot")`; senão `EngineParseError("não consegui interpretar a página do DuckDuckGo")`. Para cada âncora até `limit`: `href = a.get("href") or ""`; `url = urljoin("https://duckduckgo.com/", href)`; se tiver parâmetro `uddg` na query, `url = parse_qs(urlsplit(url).query).get("uddg", [""])[0]`; se `not is_http_url(url)` pula; `title = a.get_text(" ", strip=True)`; `card = a.find_parent("div", class_=re.compile(r"\bresult\b"))`; `s = card.select_one(".result__snippet, [data-result='snippet']") if card else None`; `snippet = s.get_text(" ", strip=True) if s else ""`; adiciona.
- `DuckDuckGoEngine` (`@register`): `params = {"q": query, "ia": "web", "kl": "us-en"}`; `url = "https://duckduckgo.com/?" + urlencode(params)`; `async with self.ctx.browser.search() as sessao: html = await sessao.load_html(url, wait_for=DDG_WAIT, timeout=6.0)`; `return parse_ddg(html, limit)` (o `wait_for_selector` estoura em ~6 s em página bloqueada e o conteúdo é avaliado pelo `parse_ddg`; o contexto da busca fecha ao sair do bloco, inclusive por cancelamento).
- `engines/__init__.py`: importa também `duckduckgo`.

- [ ] **Step 4: Rodar testes**

Run: `uv run pytest tests/test_duckduckgo.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

- [ ] **Step 5: Commit**

```powershell
git add src/busc/engines/duckduckgo.py src/busc/engines/__init__.py tests/test_duckduckgo.py; git commit -m "feat: motor DuckDuckGo com deteccao de bloqueio"
```

---

### Task 11: Imagens locais e `Session`

**Files:**
- Create: `tests/test_images.py`, `tests/test_runtime.py`; `tests/conftest.py` (se necessário)
- Modify: `src/busc/images.py` (completar), criar `src/busc/runtime.py`

**Interfaces:**
- Consumes: `InvalidImage`, `UsageError`, `SearchRequest`, `SearchMode`, `EngineKind`, `SearchResult`; `registry.all_engines/resolve_engines`; `http.make_client`; `browser.BrowserManager`; `aggregate.SearchRun`; `engines.base.EngineContext`; `read_image` (Task 9).
- Produces:
  - `images.py`: `IMAGE_SUFFIXES: frozenset[str]`, `MAX_IMAGE_BYTES = 20 * 1024 * 1024`, `QueryInput` (frozen, slots: `text: str | None = None`, `image: Path | None = None`), `looks_like_image(text: str) -> bool`, `detect_query(text: str) -> QueryInput`, `read_image(path: Path) -> tuple[str, bytes]`; helpers privados `_file_uri_path(text: str) -> Path` e `_as_image_path(text: str) -> Path | None`.
  - `runtime.py`: `class Session`: `__init__(self, *, browser: BrowserManager | None = None)` (cria `self.http = make_client()` e `self.browser = browser or BrowserManager()`); `async __aenter__ -> Session`; `async __aexit__` (fecha `browser`, depois `http`); `start(self, request: SearchRequest, *, on_update: Callable[[SearchSnapshot], None] | None = None) -> SearchRun`.
  - `SearchRun.request` passa a ser atributo público (além de `warnings`).

- [ ] **Step 1: Escrever `tests/test_images.py`**

```python
import pytest
from busc.images import QueryInput, detect_query, looks_like_image, read_image
from busc.models import InvalidImage, UsageError

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

def test_looks_like_image(tmp_path):
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    assert looks_like_image(str(img)) is True
    assert looks_like_image(img.as_uri()) is True                       # file:// existente
    assert looks_like_image(str(tmp_path / "nao_existe.png")) is True   # intenção de imagem
    assert looks_like_image("foto.png") is True                         # nome solto com extensão
    assert looks_like_image((tmp_path / "sumiu.jpg").as_uri()) is True  # file:// inexistente
    nota = tmp_path / "nota.txt"; nota.write_text("x")
    assert looks_like_image(nota.as_uri()) is True                      # file:// é sempre intenção de imagem
    assert looks_like_image(str(nota)) is False
    assert looks_like_image("busca reversa") is False
    assert looks_like_image("   ") is False

def test_detect_query(tmp_path):
    assert detect_query("  busca reversa ") == QueryInput(text="busca reversa")
    img = tmp_path / "foto.jpg"; img.write_bytes(b"\xff\xd8\xff" + b"0" * 10)
    assert detect_query(str(img)) == QueryInput(image=img)
    assert detect_query(img.as_uri()) == QueryInput(image=img)
    with pytest.raises(InvalidImage, match="não encontrado"):
        detect_query(str(tmp_path / "sumiu.png"))
    with pytest.raises(InvalidImage, match="não encontrado"):
        detect_query((tmp_path / "sumiu.png").as_uri())
    with pytest.raises(InvalidImage, match="não encontrado"):
        detect_query("foto.png")                     # extensão identifica a intenção de imagem
    with pytest.raises(InvalidImage, match="não encontrado"):
        detect_query("relatorios/grafico.png")       # caminho inexistente com sufixo de imagem
    with pytest.raises(UsageError):
        detect_query("   ")
    assert detect_query("versão 2.0") == QueryInput(text="versão 2.0")   # .0 não é sufixo de imagem
    nota = tmp_path / "nota.txt"; nota.write_text("x")
    assert detect_query(nota.as_uri()) == QueryInput(image=nota)         # read_image valida na busca

def test_read_image_assinaturas_e_limites(tmp_path, monkeypatch):
    png = tmp_path / "a.png"; png.write_bytes(PNG)
    assert read_image(png) == ("image/png", PNG)
    for nome, dados, mime in [
        ("a.jpg", b"\xff\xd8\xff\xe0" + b"0" * 8, "image/jpeg"),
        ("a.gif", b"GIF89a" + b"0" * 8, "image/gif"),
        ("a.webp", b"RIFF" + b"\x00" * 4 + b"WEBP" + b"0" * 8, "image/webp"),
    ]:
        p = tmp_path / nome; p.write_bytes(dados)
        assert read_image(p) == (mime, dados)
    ruim = tmp_path / "b.png"; ruim.write_bytes(b"nao e imagem")
    with pytest.raises(InvalidImage, match="não é uma imagem"):
        read_image(ruim)
    monkeypatch.setattr("busc.images.MAX_IMAGE_BYTES", 10)
    with pytest.raises(InvalidImage, match="maior que"):
        read_image(png)
    with pytest.raises(InvalidImage, match="não encontrado"):
        read_image(tmp_path / "sumiu.png")
```

- [ ] **Step 2: Completar `src/busc/images.py` e implementar `src/busc/runtime.py`**

- `IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})`; `MAX_IMAGE_BYTES`/`MAGIC`/`read_image` vêm do Step 0 da Task 9.
- `_file_uri_path(text)`: `p = Path(unquote(urlsplit(text.strip()).path))`; se `re.match(r"^/[A-Za-z]:", str(p))` → `Path(str(p)[1:])` (trata `file:///C:/...` no Windows); devolve `Path`.
- `_as_image_path(text)`: `s = text.strip()`; se não `s` → `None`; se `s.lower().startswith("file://")` → `_file_uri_path(s)`; `p = Path(s).expanduser()`; devolve `p` se `p.suffix.lower() in IMAGE_SUFFIXES` senão `None`. Não verifica existência.
- `looks_like_image(text)`: `_as_image_path(text) is not None`.
- `detect_query(text)`: `s = text.strip()`; vazio → `UsageError("consulta vazia")`; `p = _as_image_path(s)`; se `p is not None`: se `not p.is_file()` → `InvalidImage(f"arquivo de imagem não encontrado: {p}")`; devolve `QueryInput(image=p)`; senão devolve `QueryInput(text=s)`.
- `Session.start`: `(request.text is None) == (request.image is None)` → `UsageError("informe uma consulta de texto ou uma imagem, não ambos")`; `kind = IMAGE if request.image is not None else TEXT`; se imagem, `read_image(request.image)` (valida cedo); `names, warnings = resolve_engines(kind, request.engines)`; `ctx = EngineContext(http=self.http, browser=self.browser)`; `engines_map = all_engines()`; `engines = [engines_map[n](ctx) for n in names]`; `effective = replace(request, engines=names, mode=SearchMode.BROAD if kind is EngineKind.IMAGE else request.mode)`; devolve `SearchRun(effective, engines, on_update=on_update, warnings=warnings)`.

- [ ] **Step 3: Escrever `tests/test_runtime.py`**

```python
import pytest
from busc import registry
from busc.aggregate import SearchRun
from busc.engines.base import SearchEngine
from busc.models import EngineKind, InvalidImage, SearchMode, SearchRequest, SearchResult, UsageError
from busc.runtime import Session

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
class FakeBrowser:
    def __init__(self): self.closed = False
    async def close(self): self.closed = True

@pytest.fixture
def fakes(monkeypatch):
    reg = {}
    monkeypatch.setattr(registry, "_REGISTRY", reg)
    monkeypatch.setattr(registry, "_loaded", True)
    monkeypatch.setattr(registry, "_plugin_warnings", ())
    return reg

def fake_cls(name, kind=EngineKind.TEXT, results=(), error=None):
    class Eng(SearchEngine):
        async def search(self, query, *, image=None, limit=10):
            self.last = (query, image, limit)
            if error: raise error
            return list(results)
    Eng.name = name; Eng.kind = kind
    return Eng

async def test_start_instancia_e_executa(fakes):
    fakes["alpha"] = fake_cls("alpha", results=[SearchResult(url="https://a.com/")])
    fakes["pict"] = fake_cls("pict", EngineKind.IMAGE, results=[SearchResult(url="https://img.com/")])
    async with Session(browser=FakeBrowser()) as s:
        run = s.start(SearchRequest(text="x"))
        assert isinstance(run, SearchRun) and run.request.engines == ("alpha",)
        snap = await run.wait()
        assert [r.url for r in snap.results] == ["https://a.com/"]

async def test_start_avisa_tipo_incompativel_e_valida(fakes, tmp_path):
    fakes["alpha"] = fake_cls("alpha", results=[SearchResult(url="https://a.com/")])
    fakes["pict"] = fake_cls("pict", EngineKind.IMAGE, results=[SearchResult(url="https://img.com/")])
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    async with Session(browser=FakeBrowser()) as s:
        run = s.start(SearchRequest(text="x", engines=("alpha", "pict")))
        assert run.request.engines == ("alpha",)
        assert run.warnings == ("pict só busca imagens e foi ignorado",)
        run = s.start(SearchRequest(image=img, mode=SearchMode.STRICT, engines=()))
        assert run.request.engines == ("pict",) and run.request.mode is SearchMode.BROAD
        snap = await run.wait()
        assert [r.url for r in snap.results] == ["https://img.com/"]
        with pytest.raises(UsageError): s.start(SearchRequest())
        with pytest.raises(UsageError): s.start(SearchRequest(text="x", image=img))
        with pytest.raises(UsageError, match="motor desconhecido"): s.start(SearchRequest(text="x", engines=("zzz",)))
        ruim = tmp_path / "r.png"; ruim.write_bytes(b"xxx")
        with pytest.raises(InvalidImage): s.start(SearchRequest(image=ruim))

async def test_session_fecha_navegador_e_http():
    browser = FakeBrowser()
    async with Session(browser=browser) as s:
        assert not s.http.is_closed
    assert browser.closed and s.http.is_closed

async def test_builtins_registrados():
    registry.load_plugins()
    esperado = {"bing": (EngineKind.TEXT, False), "duckduckgo": (EngineKind.TEXT, True),
                "google": (EngineKind.TEXT, True), "lens": (EngineKind.IMAGE, True)}
    for nome, (kind, navegador) in esperado.items():
        cls = registry.all_engines()[nome]
        assert cls.kind is kind and cls.needs_browser is navegador
```

- [ ] **Step 4: Rodar testes**

Run: `uv run pytest tests/test_images.py tests/test_runtime.py tests/test_lens.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

- [ ] **Step 5: Commit**

```powershell
git add src/busc/images.py src/busc/runtime.py src/busc/aggregate.py tests/test_images.py tests/test_runtime.py; git commit -m "feat: deteccao de imagem local e Session"
```

---

### Task 12: CLI

**Files:**
- Create: `src/busc/cli.py`, `src/busc/__main__.py`, `src/busc/tui/__init__.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `Session`; `SearchRequest`, `SearchMode`, `EngineState`/`SearchSnapshot`, `UsageError`, `InvalidImage`, `SearchResult`; `registry.load_plugins/all_engines/plugin_warnings`; `images.detect_query/read_image`; `cli._execute`.
- Produces: `main(argv: Sequence[str] | None = None) -> int`; `entry() -> None` (reconfigura stdout/stderr para UTF-8 com `errors="replace"` quando possível e chama `sys.exit(main())`); `format_table(results: Sequence[SearchResult]) -> str`; `async _execute(session, request, *, on_update=None) -> tuple[SearchSnapshot, tuple[str, ...]]`; `busc.tui.run_tui() -> None` (stub nesta task; a Task 13 troca por `from busc.tui.app import run_tui`).

- [ ] **Step 1: Escrever `tests/test_cli.py`**

```python
import json
import sys
import pytest
from busc import cli, registry
from busc.engines.base import SearchEngine
from busc.models import EngineBlocked, EngineKind, SearchRequest, SearchResult

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

@pytest.fixture
def fakes(monkeypatch):
    reg = {}
    monkeypatch.setattr(registry, "_REGISTRY", reg)
    monkeypatch.setattr(registry, "_loaded", True)
    monkeypatch.setattr(registry, "_plugin_warnings", ())
    return reg

def text_engine(name, results=(), error=None):
    class Eng(SearchEngine):
        calls = []
        async def search(self, query, *, image=None, limit=10):
            Eng.calls.append((query, image, limit))
            if error: raise error
            return list(results)
    Eng.name = name; Eng.kind = EngineKind.TEXT
    return Eng

def image_engine(name, results=()):
    class Eng(SearchEngine):
        calls = []
        async def search(self, query, *, image=None, limit=10):
            Eng.calls.append((query, image, limit)); return list(results)
    Eng.name = name; Eng.kind = EngineKind.IMAGE
    return Eng

A = SearchResult(url="https://a.com/1?utm_source=x", title="Busca reversa A", snippet="trecho A")
B = SearchResult(url="https://a.com/2", title="Busca reversa B")

def test_json_consulta_moldada_e_campos(fakes, capsys):
    alpha = text_engine("alpha", [A, B])
    fakes["alpha"] = alpha
    code = cli.main(["busca reversa", "--mode", "strict", "--engines", "alpha", "--json"])
    assert code == 0
    assert alpha.calls == [('"busca reversa"', None, 10)]
    dados = json.loads(capsys.readouterr().out)
    assert dados[0] == {"url": "https://a.com/1?utm_source=x", "title": "Busca reversa A",
                        "snippet": "trecho A", "engines": ["alpha"], "score": 1.0}
    assert set(dados[0]) == {"url", "title", "snippet", "engines", "score"}

def test_saida_simples_quando_nao_e_terminal(fakes, capsys):
    fakes["alpha"] = text_engine("alpha", [A, B])
    assert cli.main(["busca reversa", "--mode", "strict", "--engines", "alpha"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [A.url, B.url]            # URL original, com rastreio preservado

def test_format_table():
    tabela = cli.format_table([A])
    assert A.url in tabela and "Busca reversa A" in tabela and "alpha" not in tabela

def test_falha_de_motor_nao_derruba_busca(fakes, capsys):
    fakes["alpha"] = text_engine("alpha", [A])
    fakes["beta"] = text_engine("beta", error=EngineBlocked("página anti-bot"))
    assert cli.main(["busca reversa", "--mode", "strict", "--engines", "alpha,beta"]) == 0
    out, err = capsys.readouterr()
    assert A.url in out and "beta" in err and "bloqueado" in err and "página anti-bot" in err

def test_todos_falham_sai_com_um(fakes, capsys):
    fakes["beta"] = text_engine("beta", error=RuntimeError("boom"))
    assert cli.main(["x", "--mode", "broad", "--engines", "beta"]) == 1
    assert "erro" in capsys.readouterr().err

def test_imagem_posicional_e_por_flag(fakes, tmp_path, capsys):
    pict = image_engine("pict", [SearchResult(url="https://img.com/1", title="Match")])
    fakes["pict"] = pict
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    assert cli.main([str(img), "--json"]) == 0
    assert pict.calls[-1] == (None, img, 10)
    json.loads(capsys.readouterr().out)
    assert cli.main(["--image", str(img), "--json"]) == 0
    assert pict.calls[-1] == (None, img, 10)
    json.loads(capsys.readouterr().out)

def test_erros_de_uso(fakes, tmp_path, capsys, monkeypatch):
    fakes["alpha"] = text_engine("alpha", [A]); fakes["pict"] = image_engine("pict")
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    assert cli.main(["x", "--image", str(img)]) == 2
    assert cli.main([str(tmp_path / "sumiu.png")]) == 2 and "não encontrado" in capsys.readouterr().err
    assert cli.main(["x", "--engines", "zzz"]) == 2 and "motor desconhecido" in capsys.readouterr().err
    assert cli.main(["x", "--limit", "0"]) == 2
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert cli.main([]) == 2 and "usage" in capsys.readouterr().out.lower()

def test_sem_argumentos_em_terminal_abre_tui(fakes, monkeypatch):
    chamou = []
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("busc.tui.run_tui", lambda: chamou.append(True))
    monkeypatch.setattr(sys, "argv", ["busc"])
    assert cli.main() == 0 and chamou == [True]

def test_list_engines(fakes, capsys):
    fakes["alpha"] = text_engine("alpha", [A]); fakes["pict"] = image_engine("pict")
    assert cli.main(["--list-engines"]) == 0
    out = capsys.readouterr().out
    assert "alpha" in out and "pict" in out and "text" in out and "image" in out

async def test_execute_cancela_em_interrupcao():
    chamado = []
    class RunFake:
        warnings = ()
        async def wait(self): raise KeyboardInterrupt
        async def cancel(self): chamado.append(True)
    class SessFake:
        def start(self, request, *, on_update=None): return RunFake()
    with pytest.raises(KeyboardInterrupt):
        await cli._execute(SessFake(), SearchRequest(text="x"))
    assert chamado == [True]
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_cli.py -q` — Expected: FAIL.

- [ ] **Step 3: Implementar `src/busc/cli.py` e `src/busc/tui/__init__.py`**

- Parser (`argparse.ArgumentParser(prog="busc")`): `query` posicional `nargs="?"`; `--image`; `--mode` choices `[m.value for m in SearchMode]` default `"broad"`; `--engines` (string separada por vírgula); `--limit` int default 10; `--fuzzy-threshold` int default 80; `--timeout` float default 20.0; `--json` store_true; `--list-engines` store_true.
- `main(argv=None)`: `raw = list(sys.argv[1:] if argv is None else argv)`; `args = parser.parse_args(raw)`; `warnings = registry.load_plugins()`; imprime cada aviso como `aviso: {w}` em stderr. `--list-engines` → imprime `f"{nome}\t{cls.kind.value}\t{'navegador' if cls.needs_browser else 'http'}"` por motor em ordem alfabética e retorna 0. Validações que retornam 2 com `erro: ...` em stderr: `query` e `--image` juntos; `limit < 1`; `timeout <= 0`; `not 0 <= fuzzy_threshold <= 100`. Sem `query`/`--image`/`--list-engines`: se `raw == []` e `sys.stdout.isatty()` → `from busc.tui import run_tui; run_tui(); return 0`; senão `parser.print_help()` e retorna 2. Monta `SearchRequest`: `--image` → `image=Path(args.image)`; senão `qi = detect_query(args.query)`; `text=qi.text, image=qi.image`; `mode=SearchMode(args.mode)`; `engines=tuple(e.strip() for e in args.engines.split(",") if e.strip())` se houver. `except (UsageError, InvalidImage) as exc` → `erro: {exc}`, retorna 2.
- `_execute(session, request, *, on_update=None)`: `run = session.start(request, on_update=on_update)`; `try: snap = await run.wait() except BaseException: await run.cancel(); raise`; devolve `(snap, run.warnings)`. Fora do `async with` (cliente HTTP já existe desde `Session.__init__`).
- Execução: `async def _go(): async with Session() as s: return await _execute(s, request)`; `snapshot, warns = asyncio.run(_go())`; `KeyboardInterrupt` → stderr `busca interrompida`, retorna 130.
- stderr: avisos `aviso: {w}`; para cada `EngineStatus` com estado diferente de `DONE`/`PENDING`/`RUNNING`: rótulos `blocked→bloqueado`, `timeout→tempo esgotado`, `error→erro`, `cancelled→cancelado`; linha `f"{s.engine}: {rotulo} — {s.error}"` (omite o `—` quando `error` for nulo).
- stdout: `--json` → `json.dumps([{"url","title","snippet","engines"(lista),"score"}], ensure_ascii=False, indent=2)` (nunca `normalized_url`); senão se `sys.stdout.isatty()` → `format_table(results)`; senão um `result.url` por linha. `format_table`: cabeçalho e linhas `f"{i:>2}  {titulo:<60.60}  {motores:<14}  {url}"` (título vazio → `"(sem título)"`, corte com `…` quando exceder 60). Retorno: `0` se algum motor em `DONE`; senão `1`.
- `src/busc/tui/__init__.py` (stub até a Task 13, para `from busc.tui import run_tui` resolver no `cli.py` e no basedpyright sem importar um módulo que ainda não existe): `def run_tui() -> None: raise NotImplementedError("TUI chega na Task 13")`.
- `src/busc/__main__.py` (criado aqui, não na Task 1, para não importar `busc.cli` antes de existir): `from busc.cli import entry` / `entry()`.

- [ ] **Step 4: Rodar testes**

Run: `uv run pytest tests/test_cli.py -q` — Expected: PASS; `uv run basedpyright` sem erros.

- [ ] **Step 5: Commit**

```powershell
git add src/busc/__main__.py src/busc/cli.py src/busc/tui/__init__.py tests/test_cli.py; git commit -m "feat: CLI com JSON, saida simples, tabela e codigos de saida"
```

---

### Task 13: TUI com Textual

**Files:**
- Create: `src/busc/tui/app.py`, `src/busc/tui/app.tcss`, `tests/test_tui.py`
- Modify: `src/busc/tui/__init__.py` (passa a fazer `from busc.tui.app import run_tui`)

**Interfaces:**
- Consumes: `Session`, `SearchRun`, `SearchSnapshot`, `EngineState`, `SearchRequest`, `SearchMode`, `EngineKind`, `UsageError`, `InvalidImage`; `detect_query`, `looks_like_image`; `registry.all_engines`.
- Produces: `class BuscApp(App[None])` com `__init__(self, session: Session)`, `async shutdown(self) -> None`, atributos `_run: SearchRun | None`, `_search_task: asyncio.Task | None`, `_engine_classes`; `async _run_app(session: Session) -> None`; `run_tui() -> None` (`asyncio.run(_run_app(Session()))`).

- [ ] **Step 1: Escrever `tests/test_tui.py`**

```python
import asyncio
from pathlib import Path
import pytest
from textual.widgets import Checkbox, DataTable, Input, RadioSet, Static
from busc import registry
from busc.engines.base import SearchEngine
from busc.models import EngineBlocked, EngineKind, SearchResult
from busc.runtime import Session
from busc.tui import app as tui_app
from busc.tui.app import BuscApp

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

@pytest.fixture
def fakes(monkeypatch):
    reg = {}
    monkeypatch.setattr(registry, "_REGISTRY", reg)
    monkeypatch.setattr(registry, "_loaded", True)
    monkeypatch.setattr(registry, "_plugin_warnings", ())
    return reg

def engine(name, kind=EngineKind.TEXT, results=(), *, gate=None, started=None, cleanup=None, error=None):
    class Eng(SearchEngine):
        calls = []
        async def search(self, query, *, image=None, limit=10):
            Eng.calls.append((query, image, limit))
            if started: started.set()
            try:
                if gate: await gate.wait()
                if error: raise error
                return list(results)
            finally:
                if cleanup is not None: cleanup.append(name)
    Eng.name = name; Eng.kind = kind
    return Eng

class FakeBrowser:
    async def close(self): pass

async def settle(pilot):
    for _ in range(6): await pilot.pause()

def texto(app, selector):
    return str(app.query_one(selector, Static).render())

async def test_busca_mostra_tabela_status_e_detalhe(fakes):
    fakes["alpha"] = engine("alpha", results=[SearchResult(url="https://a.com/1", title="Alpha um", snippet="trecho alpha")])
    fakes["beta"] = engine("beta", results=[SearchResult(url="https://b.com/1", title="Beta um")])
    fakes["pict"] = engine("pict", EngineKind.IMAGE, results=[SearchResult(url="https://img.com/1")])
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input); inp.value = "consulta"; inp.focus()
            await pilot.press("enter"); await settle(pilot)
            table = app.query_one("#results", DataTable)
            assert table.row_count == 2
            st = texto(app, "#status")
            assert "alpha" in st and "beta" in st and "1 resultado" in st
            table.focus(); table.move_cursor(row=0); await pilot.pause()
            assert "Alpha um" in texto(app, "#detail") and "trecho alpha" in texto(app, "#detail")

async def test_motor_bloqueado_aparece_no_status(fakes):
    fakes["alpha"] = engine("alpha", results=[SearchResult(url="https://a.com/1", title="A")])
    fakes["beta"] = engine("beta", error=EngineBlocked("página anti-bot"))
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input); inp.value = "x"; inp.focus()
            await pilot.press("enter"); await settle(pilot)
            st = texto(app, "#status")
            assert "bloqueado" in st and "página anti-bot" in st
            assert app.query_one("#results", DataTable).row_count == 1

async def test_esc_cancela_de_verdade_e_preserva_parciais(fakes):
    gate = asyncio.Event(); started = asyncio.Event(); cleanup = []
    fakes["alpha"] = engine("alpha", results=[SearchResult(url="https://a.com/1", title="Alpha")])
    fakes["lento"] = engine("lento", results=[SearchResult(url="https://l.com/", title="Lento")], gate=gate, started=started, cleanup=cleanup)
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input); inp.value = "x"; inp.focus()
            await pilot.press("enter")
            await asyncio.wait_for(started.wait(), 1); await settle(pilot)
            table = app.query_one("#results", DataTable)
            assert table.row_count == 1                 # alpha já chegou
            await pilot.press("escape"); await settle(pilot)
            assert cleanup == ["lento"]                 # finally do motor rodou
            assert table.row_count == 1                 # parciais continuam visíveis
            assert "cancelada" in texto(app, "#status")
            gate.set()
            inp.value = "outra"; inp.focus(); await pilot.press("enter"); await settle(pilot)
            assert table.row_count == 2                 # nova busca funciona

async def test_modo_imagem_troca_motores_e_desabilita_modo(fakes, tmp_path):
    fakes["alpha"] = engine("alpha", results=[SearchResult(url="https://a.com/", title="A")])
    pict = engine("pict", EngineKind.IMAGE, results=[SearchResult(url="https://img.com/1", title="Match")])
    fakes["pict"] = pict
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input); inp.value = str(img); await pilot.pause()
            assert app.query_one("#engine-alpha", Checkbox).display is False
            assert app.query_one("#engine-pict", Checkbox).display is True
            assert app.query_one("#mode", RadioSet).disabled is True
            inp.focus(); await pilot.press("enter"); await settle(pilot)
            assert pict.calls == [(None, img, 10)]
            assert app.query_one("#results", DataTable).row_count == 1
            inp.value = "consulta"; await pilot.pause()
            assert app.query_one("#engine-alpha", Checkbox).display is True
            assert app.query_one("#mode", RadioSet).disabled is False

async def test_file_uri_e_caminho_inexistente_ativam_modo_imagem(fakes, tmp_path):
    fakes["alpha"] = engine("alpha", results=[SearchResult(url="https://a.com/", title="A")])
    pict = engine("pict", EngineKind.IMAGE, results=[SearchResult(url="https://img.com/1", title="Match")])
    fakes["pict"] = pict
    img = tmp_path / "foto.png"; img.write_bytes(PNG)
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input)
            inp.value = img.as_uri(); await pilot.pause()          # file:// existente
            assert app.query_one("#engine-pict", Checkbox).display is True
            assert app.query_one("#engine-alpha", Checkbox).display is False
            inp.value = str(tmp_path / "sumiu.png"); inp.focus(); await pilot.pause()   # intenção de imagem
            assert app.query_one("#engine-pict", Checkbox).display is True
            assert app.query_one("#engine-alpha", Checkbox).display is False
            await pilot.press("enter"); await settle(pilot)
            assert "não encontrado" in texto(app, "#status")
            assert pict.calls == [] and app.query_one("#results", DataTable).row_count == 0
            inp.value = "consulta"; await pilot.pause()
            assert app.query_one("#engine-alpha", Checkbox).display is True
            assert app.query_one("#engine-pict", Checkbox).display is False

async def test_enter_abre_url_e_c_copia(fakes, monkeypatch):
    fakes["alpha"] = engine("alpha", results=[SearchResult(url="https://a.com/1?utm_source=x", title="Alpha")])
    aberto, copiado = [], []
    monkeypatch.setattr("busc.tui.app.webbrowser.open", lambda url: aberto.append(url) or True)
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input); inp.value = "x"; inp.focus()
            await pilot.press("enter"); await settle(pilot)
            table = app.query_one("#results", DataTable)
            table.focus(); table.move_cursor(row=0); await pilot.pause()
            await pilot.press("enter"); await settle(pilot)
            assert aberto == ["https://a.com/1?utm_source=x"]
            monkeypatch.setattr(app, "copy_to_clipboard", lambda t: copiado.append(t))
            await pilot.press("c"); await settle(pilot)
            assert copiado == ["https://a.com/1?utm_source=x"]

async def test_q_e_shutdown_cancelam_busca_em_andamento(fakes):
    for tecla in ("q", None):
        gate = asyncio.Event(); started = asyncio.Event(); cleanup = []
        fakes["lento"] = engine("lento", gate=gate, started=started, cleanup=cleanup)
        async with Session(browser=FakeBrowser()) as session:
            app = BuscApp(session)
            async with app.run_test(size=(120, 40)) as pilot:
                inp = app.query_one("#query", Input); inp.value = "x"; inp.focus()
                await pilot.press("enter")
                await asyncio.wait_for(started.wait(), 1); await settle(pilot)
                if tecla == "q":
                    app.query_one("#results", DataTable).focus()
                    await pilot.press("q")
                else:
                    await app.shutdown()
                assert cleanup == ["lento"] and app._run is None

async def test_run_app_fecha_sessao_mesmo_com_erro(monkeypatch):
    fechou = []
    class Sess:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): fechou.append("sessao")
    class AppFake:
        def __init__(self, session): pass
        async def run_async(self): raise RuntimeError("falhou")
        async def shutdown(self): fechou.append("shutdown")
    monkeypatch.setattr(tui_app, "BuscApp", AppFake)
    with pytest.raises(RuntimeError):
        await tui_app._run_app(Sess())
    assert fechou == ["shutdown", "sessao"]
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_tui.py -q` — Expected: FAIL.

- [ ] **Step 3: Implementar `src/busc/tui/app.py` e `app.tcss`**

- Widgets/ids (fixos, usados pelos testes): `Input#query`; `Button#search`; `RadioSet#mode` com `RadioButton` ids `mode-broad`, `mode-strict`, `mode-fuzzy`, `mode-substr`, `mode-word` (o BROAD com `value=True`); checkboxes `Checkbox#engine-<nome>` com classes `text-engine` ou `image-engine` (label = nome + `" · navegador"` se `needs_browser`), criados em `compose` a partir de `registry.all_engines()` (ordem alfabética, ambos os grupos sempre criados, todos marcados); rótulos `Static` de grupo com ids `text-engines-label`/`image-engines-label`; `Static#mode-help`; `Static#status`; `DataTable#results` (`cursor_type="row"`); `Static#detail`; `Footer`.
- `BINDINGS = [Binding("escape", "cancel_search", "Cancelar", priority=True), Binding("c", "copy_url", "Copiar URL"), Binding("q", "quit", "Sair")]`; `CSS_PATH = "app.tcss"`.
- `app.tcss` mínimo: `#bar { height: auto; }`, `#query { width: 1fr; }`, `#options { height: auto; max-height: 10; }`, `#mode-box { width: auto; margin-right: 2; }`, `#engines-box { width: 1fr; height: auto; }`, `.rotulo { text-style: bold; }`, `#results { height: 1fr; }`, `#detail { height: auto; max-height: 6; }`.
- Reactive `image_mode: reactive[bool] = reactive(False)`; `on_input_changed` faz `self.image_mode = looks_like_image(event.value)` (como `looks_like_image` e `detect_query` usam o mesmo `_as_image_path`, `file://` e caminhos inexistentes com extensão de imagem já ativam o modo imagem; ao pesquisar, `detect_query` levanta `InvalidImage` e o status mostra `erro: arquivo de imagem não encontrado: ...` sem iniciar busca). `def watch_image_mode(self, value: bool) -> None: self._apply_image_mode()`; `_apply_image_mode()` também é chamado no `on_mount` e aplica: checkboxes/rótulos do grupo ativo visíveis e o outro grupo com `display = False`; `RadioSet#mode` com `disabled = self.image_mode`; `#mode-help` mostra `MODO_AJUDA[modo_atual]` ou `"Modo não se aplica a imagens (roda como BROAD)."`. `on_radio_set_changed` atualiza `#mode-help`.
- `MODO_AJUDA` (valores exatos): BROAD `"BROAD — consulta como digitada, sem filtro local."`; STRICT `"STRICT — frase exata entre aspas; filtro exige a frase inteira (maiúsculas ignoradas)."`; FUZZY `"FUZZY — tolera erros de digitação; similaridade mínima 80."`; SUBSTR `"SUBSTR — a frase como substring literal, inclusive dentro de palavras."`; WORD `"WORD — todos os termos como palavras inteiras, em qualquer ordem."`.
- `on_mount`: `table.add_columns("#", "Título", "Motores", "URL")`; `self.query_one("#mode", RadioSet).pressed_index = 0` (garante BROAD selecionado); `self._apply_image_mode()`; `inp.focus()`.
- `on_input_submitted` e `on_button_pressed` chamam `await self.action_search()`.
- `action_search`: lê `#query`; vazio → status `"digite uma consulta ou o caminho de uma imagem"`; `detect_query` com `except (UsageError, InvalidImage)` → status `f"erro: {exc}"`; `kind = IMAGE if qi.image else TEXT`; selecionados = checkboxes da classe correspondente (ordem de `self._engine_classes`) com `.value`; nenhum → status `"selecione ao menos um motor"`; `modo = BROAD` para imagem; senão `pressed = radio.pressed_button`, `modo = SearchMode(pressed.id.removeprefix("mode-")) if pressed is not None else SearchMode.BROAD`; `await self._cancel_current()`; limpa tabela/detalhe/`_highlighted`; `try: run = self._session.start(request, on_update=self._apply_snapshot)` com `except (UsageError, InvalidImage)` → status do erro; `self._run = run`; `self._search_task = asyncio.create_task(self._finish(run))`; `_finish`: `try: await run.wait() finally: if self._run is run: self._run = None`.
- `_apply_snapshot(snapshot)`: `self._last = snapshot`; status = linhas `f"{s.engine} · {rótulo}"` unidas por `"  |  "` com rótulos: `DONE → f"{count} resultado(s) · {elapsed:.1f} s"`, `PENDING → "aguardando"`, `RUNNING → "consultando…"`, `BLOCKED → f"bloqueado — {error}"`, `TIMEOUT → f"tempo esgotado — {error}"`, `ERROR → f"erro — {error}"`, `CANCELLED → "cancelado"`; avisos de `run.warnings` prefixados por `"aviso: "` no início do status. Tabela: guarda `chave_atual` da linha selecionada; `table.clear()`; para cada resultado `i, r`: `table.add_row(str(i + 1), r.title or "(sem título)", ",".join(r.engines), r.url, key=r.normalized_url)`; se `chave_atual` ainda existe, reposiciona o cursor nela.
- `on_data_table_row_highlighted(event)`: busca em `self._last.results` o item com `normalized_url == event.row_key.value`; guarda em `self._highlighted` e atualiza `#detail` com `r.title`, `r.url` e `r.snippet` em linhas separadas.
- `on_data_table_row_selected(event)`: se `self._highlighted` e `is_http_url(url)` → `webbrowser.open(url)`.
- `action_copy_url`: se `self._highlighted` → `self.copy_to_clipboard(self._highlighted.url)` e status `"URL copiada"`.
- `action_cancel_search`: se `self._run is None` → nada; senão status `"cancelando…"`, `await self._cancel_current()`, status `"busca cancelada"` (tabela permanece como está).
- `_cancel_current`: guarda `run, task`; se `run` → `await run.cancel()`; se `task` → `await task` (não cancela a task, apenas espera `wait()` retornar); zera `_run`/`_search_task`.
- `action_quit`: `await self.shutdown(); self.exit()`. `shutdown`: `await self._cancel_current()`; se `_search_task` ainda pendente, cancela e aguarda ignorando `CancelledError`.
- `_run_app(session)`: `async with session:` cria `app = BuscApp(session)`; `try: await app.run_async() finally: await app.shutdown()`. `run_tui()`: `asyncio.run(_run_app(Session()))`.
- `src/busc/tui/__init__.py`: `from busc.tui.app import run_tui` e `__all__ = ["run_tui"]`.

- [ ] **Step 4: Rodar testes e ajustar detalhes do Textual**

Run: `uv run pytest tests/test_tui.py -q` — Expected: PASS; `uv run basedpyright` sem erros. Se `pilot.press("escape")` não chegar à ação com foco no input, confirme `priority=True` no binding; se `Static.render()` devolver objeto Rich, converta com `str(...)` (já previsto no helper `texto`).

- [ ] **Step 5: Commit**

```powershell
git add src/busc/tui tests/test_tui.py; git commit -m "feat: TUI Textual com streaming, cancelamento efetivo e modo imagem"
```

---

### Task 14: README, teste live e verificação final

**Files:**
- Create: `README.md`, `tests/test_live.py`

**Interfaces:**
- Consumes: tudo das tasks anteriores. `pytest.mark.live` já está registrado no `pyproject.toml` (Task 1) e excluído por `addopts = -m "not live"`.

- [ ] **Step 1: Escrever `tests/test_live.py`**

```python
import os, struct, zlib
import pytest
from busc.models import SearchRequest
from busc.runtime import Session

pytestmark = [pytest.mark.live, pytest.mark.skipif(os.environ.get("BUSC_LIVE") != "1", reason="defina BUSC_LIVE=1")]

def png_gradiente(w=64, h=64) -> bytes:
    raw = b"".join(b"\x00" + bytes(v for x in range(w) for v in ((x * 4) % 256, (y * 4) % 256, 128)) for y in range(h))
    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

async def test_busca_real_texto():
    async with Session() as s:
        snap = await s.start(SearchRequest(text="python asyncio", engines=("bing", "google", "duckduckgo"), limit=5, timeout=30.0)).wait()
    st = {e.engine: e for e in snap.engines}
    print({k: (v.state.value, v.count, v.error) for k, v in st.items()})
    assert st["bing"].state.value == "done" and st["bing"].count >= 1
    assert st["google"].state.value in ("done", "blocked")
    assert any(r.url.startswith("http") for r in snap.results)

async def test_busca_real_imagem(tmp_path):
    img = tmp_path / "gradiente.png"; img.write_bytes(png_gradiente())
    async with Session() as s:
        snap = await s.start(SearchRequest(image=img, limit=5, timeout=40.0)).wait()
    print([(e.engine, e.state.value, e.count, e.error) for e in snap.engines])
    assert snap.engines[0].engine == "lens"
    assert snap.engines[0].state.value in ("done", "blocked")
```

- [ ] **Step 2: Escrever `README.md` (em português) com estas seções**

1. **busc** — uma frase: busca texto ou imagem local em Bing, Google, DuckDuckGo e Google Lens, em paralelo, com filtro por modo, deduplicação e saída única; CLI e TUI.
2. **Instalação** — `uv` (https://docs.astral.sh/uv/getting-started/installation/) e Python 3.15 (fixado em `.python-version`; o `uv` usa o 3.15 instalado ou baixa com `uv python install 3.15`); `uv sync` cria `.venv/` com Python 3.15 e instala o projeto + dependências de desenvolvimento (inclui `basedpyright`); execute com `uv run busc ...` ou `uv run pytest`; navegador: usa Edge/Chrome já instalado via Playwright; se não houver, `uv run playwright install chromium`.
3. **CLI** — exemplos: `busc "python asyncio"`; `busc "busca reversa" --mode strict --engines bing,google --limit 5`; `busc "busca reversa" --json`; `busc --image foto.png`; `busc --list-engines`. Tabela de opções (`--image`, `--mode`, `--engines`, `--limit`, `--fuzzy-threshold`, `--timeout`, `--json`, `--list-engines`). Códigos de saída: `0` sucesso (ao menos um motor respondeu), `1` nenhum motor respondeu, `2` erro de uso/entrada, `130` interrompido. Saída em pipe: só URLs; `--json`: campos `url, title, snippet, engines, score`. Sem argumentos em terminal: abre a TUI.
4. **TUI** — `busc`; campo único aceita frase, palavra-chave ou caminho de imagem (inclusive `file://`; caminho inexistente com extensão de imagem ativa o modo imagem e mostra "não encontrado" ao pesquisar); modos e motores selecionáveis; resultados aparecem conforme cada motor termina e são reordenados no fim; teclas: Enter busca (ou abre a URL com a tabela focada), Esc cancela de verdade (fechando páginas e contexto; parciais ficam), `c` copia a URL, `q` sai.
5. **Modos** — tabela com as 5 linhas de "Decisões fixadas" (consulta enviada × filtro local × pontuação); nota: modos não se aplicam a imagem.
6. **Motores** — tabela: `bing` texto/http; `google` texto/navegador; `duckduckgo` texto/navegador (costuma responder página anti-bot e aparecer como "bloqueado"); `lens` imagem/navegador.
7. **Adicionar um motor** — exemplo curto e o entry point:

```python
from busc.engines.base import SearchEngine
from busc.models import EngineKind, SearchResult
from busc.registry import register

@register
class MeuMotor(SearchEngine):
    name = "meu"; kind = EngineKind.TEXT
    async def search(self, query, *, image=None, limit=10):
        return [SearchResult(url="https://exemplo.com/", title="Exemplo")]
```
```toml
# pyproject.toml do pacote do plugin
[project.entry-points."busc.engines"]
meu = "pacote.modulo"
```
8. **Limitações** — busca por HTML/DOM sujeita a mudanças de layout (erro aparece como "não consegui interpretar a página", nunca lista vazia silenciosa); Google/Lens podem pedir CAPTCHA; o upload do Lens só segue redirecionamentos HTTPS para `www.google.com`/`lens.google.com` (qualquer outro destino é recusado); DDG bloqueado nesta rede; único provedor de imagem é o Lens; sem proxy, config, cache ou persistência.
9. **Testes e tipos** — `uv run pytest` (offline, padrão); `$env:BUSC_LIVE = "1"; uv run pytest -m live -q -s` no PowerShell (Linux: `BUSC_LIVE=1 uv run pytest -m live -q -s`; rede real); `uv run basedpyright` (checagem de tipos de `src` e `tools`).

- [ ] **Step 3: Rodar a suíte completa**

Run: `uv sync; uv run pytest -q; uv run basedpyright`
Expected: todos os testes passam; nenhum `live` executado; `basedpyright` termina com `0 errors`.

- [ ] **Step 4: Verificação manual / live**

```powershell
$env:BUSC_LIVE = "1"; uv run pytest -m live -q -s
uv run busc --list-engines
uv run busc "python asyncio" --mode broad --engines bing,google
uv run busc "python asyncio" --json --engines bing
uv run busc "x" --engines duckduckgo; $LASTEXITCODE
uv run busc
```
Expected: live mostra `bing done` com resultados, `google` em `done` ou `blocked`, `lens` em `done` ou `blocked`; `--list-engines` lista os 4; a busca mista mostra tabela com URLs originais; JSON válido; DDG sai com código 1 e mensagem de bloqueado; a TUI abre, busca, cancela com Esc, abre URL com Enter, copia com `c` e sai com `q`. Se o Lens falhar especificamente no upload sem cookies (redirecionar para consentimento/CAPTCHA mesmo com a página carregando), troque o POST em `lens_search_html` pela API de requisições do contexto Playwright da busca (expondo o contexto em `BrowserSession`), mantendo os redirecionamentos manuais e a validação de cada salto em `LENS_HOSTS`, e registre a decisão no README.

- [ ] **Step 5: Commit**

```powershell
git add README.md tests/test_live.py; git commit -m "docs: README e testes live"
```

---

## Auto-revisão do plano (feita na escrita)

- **Cobertura:** texto/imagem, 5 modos, 4 motores, paralelismo, dedupe com URL original preservada, relevância antes de diversidade, resolução segura de `/goto`, CLI, TUI com cancelamento efetivo, limpeza de recursos, extensibilidade por registro/entry point e testes offline — cada item tem task e teste.
- **Ajustes do usuário incorporados:** (1) STRICT remove só o par externo de aspas no filtro local (`strip_outer_quotes`, idempotente em `shape_query`, aspas internas literais); (2) detecção de imagem unificada em `_as_image_path` (arquivo existente, `file://`, caminho inexistente ou nome solto com sufixo de imagem) usada por `looks_like_image` e `detect_query`; (3) upload do Lens com `follow_redirects=False` e validação manual de cada salto HTTPS/host antes de requisitar; (4) `BrowserManager.search()`/`BrowserSession` com um contexto Playwright por busca de motor, compartilhado pelas páginas dela e fechado no `with`.
- **Contratos conferidos:** `SearchEngine.search`, `SearchRun(request, engines, *, on_update, warnings)` com `.request/.warnings/.snapshot`, `Session.start`, `strip_outer_quotes` no STRICT (idempotente em `shape_query`), `parse_google_dom` compartilhado entre Google e Lens, `LensEngine` com redirecionamentos manuais validados por salto, `BrowserManager.search()`/`BrowserSession` (contexto por busca; motores usam `search()` e fecham no `with`), `_as_image_path` único para `looks_like_image`/`detect_query`, `merge_results` (scores/floats), `EngineState` e rótulos usados em CLI/TUI.
- **Ferramentas (uv + basedpyright):** ambiente, dependências e comandos unificados em `uv` (`uv sync` cria `.venv/` e `uv.lock`; `uv run pytest|basedpyright|busc|playwright|python`; deps de desenvolvimento em `[dependency-groups] dev` com `basedpyright>=1.20`; `uv.lock` versionado, não ignorado). `[tool.basedpyright]` com `typeCheckingMode = "standard"` e `include = ["src"]` (vira `["src", "tools"]` na Task 8; testes ficam fora por usarem fakes duck-typed); toda task termina com `uv run basedpyright` sem erros. Para `src` não ter imports quebrados antes de o módulo existir: `src/busc/__main__.py` foi movido da Task 1 para a Task 12 (junto com `cli.py`), `EngineContext.browser` nasce como `Any` na Task 4 e vira `BrowserManager` via `TYPE_CHECKING` na Task 8, e `busc/tui/__init__.py` nasce como stub com `NotImplementedError` na Task 12 até a Task 13 trocar pelo import real.
- **Python 3.15:** alvo fixado em `.python-version` (`3.15`) e `requires-python = ">=3.15"`; a máquina já tem Python 3.15, então o primeiro `uv sync` (Task 1, Step 4) deve criar a `.venv` com ele sem baixar interpretador e é onde se confirma que `textual`, `playwright`, `httpx`, `rapidfuzz`, `basedpyright` etc. instalam e passam em 3.15; se não houver build para 3.15, parar e reportar antes de seguir.
- **Pendências conhecidas (aceitas):** seletores de Google/Lens e o upload cookie-less do Lens só são comprovados no teste live; DDG não é verificável nesta rede; `uv` e `basedpyright` ainda não foram executados nesta máquina (nenhum código existe).

