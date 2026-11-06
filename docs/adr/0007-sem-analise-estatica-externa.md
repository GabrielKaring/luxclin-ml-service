# ADR 0007 — Sem análise estática externa neste serviço

- **Status:** Substituído por [0026](0026-sonarcloud-no-servico-de-ml.md)
- **Data:** 2026-09-14

## Contexto

A US-INFRA-006 deixou a adoção do SonarCloud em aberto, com duas saídas explícitas: configurar a
integração espelhando a US-INFRA-004, que é o que o backend e o frontend fazem, ou registrar em ADR
a decisão de não usar, dizendo qual alternativa foi adotada. Este ADR é a segunda saída.

O que já existe no serviço, entregue nesta mesma história e no ferramental da US-INFRA-005:

- `ruff check`, com as regras de segurança (`S`), de `async` (`ASYNC`) e a proibição de `print`
  (`T20`), mais o `ruff format --check`;
- `mypy` em modo estrito sobre `app/` e `tests/`, com o plugin do Pydantic;
- `pytest --cov` com cobertura de branch e piso de 85%, que reprova o build;
- `poetry check --lock`, que reprova quando o lock diverge do `pyproject.toml`.

Os quatro rodam no CI a cada push e pull request para `main` e `develop`
(`.github/workflows/ci.yml`).

## Decisão

**Este serviço não adota análise estática externa.** A verificação de qualidade é a que já roda no
CI: `ruff`, `mypy` estrito e o gate de cobertura.

A decisão vale para este repositório e não propõe nada sobre o backend Laravel ou o frontend, que
seguem com o que a US-INFRA-004 decidiu para eles. Um serviço não precisa herdar a ferramenta do
outro; precisa herdar o nível de exigência, e é isso que os quatro gates acima sustentam.

## Alternativas consideradas

- **Adotar o SonarCloud espelhando a US-INFRA-004.** Descartada pelo custo de operação frente ao
  ganho marginal num repositório deste tamanho: uma conta e um token a mais para administrar, um
  quality gate a calibrar, e um segundo lugar onde a regra de qualidade passa a morar. Boa parte do
  que o Sonar apontaria em Python já é apontada pelo `ruff` e pelo `mypy` estrito, que rodam em
  segundos e sem sair do repositório.
- **Adotar mais tarde, quando o serviço crescer.** Não é alternativa concorrente: é o gatilho de
  revisão desta decisão, registrado nas consequências.
- **Não registrar nada e simplesmente não usar.** Descartada porque é o pior resultado possível: a
  próxima pessoa reabriria a discussão sem saber que ela já aconteceu, e o CA 06 ficaria sem
  resposta.

## Consequências

**Positivas:** a régua de qualidade mora num lugar só, o `pyproject.toml`, e é a mesma na máquina de
quem desenvolve e no CI; não há credencial de terceiro para administrar; o feedback é de segundos.

**Negativas, e elas existem:**

- **Perde-se a análise que só uma ferramenta dedicada faz.** Fluxo entre funções, duplicação de
  código e certos padrões de vulnerabilidade não são cobertos por linter de arquivo. O `ruff` com as
  regras `S` pega o caso local e óbvio, não o encadeamento.
- **Perde-se o histórico de qualidade.** O Sonar mostra tendência de dívida e cobertura ao longo do
  tempo; o CI daqui responde apenas "passou ou não passou" no commit atual.
- **Perde-se a comparabilidade com os outros repositórios da LuxClin.** Quem olhar os três projetos
  de fora vai ter métrica para dois e não para este.

**Quando revisitar:** se o serviço passar a ter ecossistema de ML de verdade, com pipeline de
treino, e a superfície crescer para além de rotas finas sobre serviços pequenos, a análise de fluxo
passa a valer o custo. Nesse caso este ADR é **substituído** por outro, não editado.
