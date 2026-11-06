# Arquitetura do LuxClin ML Service

Documentação dos padrões do microsserviço de análise preditiva: **por que** cada decisão foi tomada
e **como** ela funciona por dentro, sempre apontando para os arquivos reais do código.

## Documentos

| # | Documento | Tema central |
|---|-----------|--------------|
| 1 | [Camadas: rota, serviço, gateway, schema](01-camadas.md) | Onde cada tipo de código vive e por quê |
| 2 | [Isolamento multi-tenant](02-multi-tenancy.md) | O header `X-Tenant-Id` e o que ele ainda não protege |
| 3 | [Configuração e ambiente](03-configuracao.md) | `Settings`, prefixo `ML_` e por que `os.environ` não aparece |
| 4 | [Estratégia de testes](04-testes-pytest.md) | Como o projeto testa e o que a suíte se recusa a fazer |
| 5 | [LGPD: o que nunca entra em log](05-lgpd-e-logs.md) | A superfície de vazamento real deste serviço, no log e no Sentry |
| 6 | [Containerização e build reprodutível](06-containerizacao.md) | A imagem em dois estágios, o lockfile e o usuário não-root |
| 7 | [Dicionário de features](07-dicionario-de-features.md) | O tipo dos valores, os campos do vetor, a janela mínima e o vetor do modelo treinado |
| 8 | [Pipeline de deploy](08-pipeline-de-deploy.md) | Do CI verde na `main` à imagem no GHCR e ao container na VPS |

As decisões que **precedem** o código ficam nos ADRs em [`../adr/`](../adr/). A separação é
proposital: documento desta pasta descreve código que existe e aponta arquivo real; ADR registra
uma decisão e pode falar do que ainda não foi escrito sem mentir.

**Em divergência entre a documentação e o código, o código na `develop` é a fonte da verdade e a
documentação deve ser corrigida.**

## Convenções que valem para tudo

- Código e identificadores em inglês; prosa em pt-BR (docstring, nome de teste, commit, documentação).
- Type hint em toda função. `mypy` roda em modo estrito sobre `app/` e `tests/`.
- `ruff check` e `ruff format` antes de fechar qualquer mudança.
- Dependência nova entra no `pyproject.toml` **e** no `poetry.lock` no mesmo commit.
- Comentário só existe para dizer o que o código não consegue dizer sozinho. Nenhum rastro de task
  (chave, CA, RN) no fonte: o código sobrevive ao card.
