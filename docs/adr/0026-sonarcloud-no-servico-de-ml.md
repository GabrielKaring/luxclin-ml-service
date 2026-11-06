# ADR 0026 — SonarCloud no serviço de ML

- **Status:** Aceito
- **Data:** 2026-11-06
- **Substitui:** o ADR [0007](0007-sem-analise-estatica-externa.md), que recusava análise estática
  externa neste serviço.

## Contexto

O ADR 0007 decidiu, na US-INFRA-006, que o serviço não adotaria o SonarCloud: a régua de qualidade
seria só a que já rodava no CI, e a decisão seria substituída, e não editada, quando o serviço
passasse a ter pipeline de treino e superfície maior que rotas finas sobre serviços pequenos.

As duas condições chegaram. O serviço tem hoje treino de modelo (`app/training/`), avaliação
(`app/evaluation/`) e serving de mais de uma versão do próximo procedimento, e o CA 09 da LUX-327
pede o Sonar no ML como o backend e o frontend já o têm. As perdas que o 0007 aceitou, e registrou
como consequências negativas, passam a pesar: a análise de fluxo entre funções, o histórico de
dívida e cobertura e a comparabilidade com os outros dois repositórios da LuxClin.

## Decisão

1. **O serviço é analisado pelo SonarCloud, no projeto `GabrielKaring_luxclin-ml-service` da
   organização `gabhenkar`.** A configuração mora em `sonar-project.properties`, na raiz: fontes em
   `app`, testes em `tests` e cobertura lida de `coverage.xml`. Nenhuma credencial vai no arquivo.

2. **O scan espera o quality gate.** `sonar.qualitygate.wait=true` faz o job reprovar quando o gate
   do projeto reprova, em vez de só publicar a análise. Sem isso, o Sonar seria um painel que
   ninguém precisa olhar para o PR passar.

3. **A cobertura é a do job `qualidade`, e não uma segunda execução da suíte.** O passo de testes
   gera o `coverage.xml` e o publica como artifact; o job `sonarcloud` roda depois dele
   (`needs: qualidade`), baixa o artifact e faz o scan com `SonarSource/sonarqube-scan-action` v8,
   fixada pelo SHA completo do commit com a tag em comentário, como todas as actions dos workflows.
   O checkout desse job traz o histórico inteiro (`fetch-depth: 0`), que o Sonar usa para atribuir
   o código novo do PR.

4. **O job roda no mesmo gatilho do backend:** só em pull request que não é draft, contra `main` ou
   `develop`. O `SONAR_TOKEN` vem de `secrets` e aparece num lugar só do workflow, o passo do scan.

5. **Os quatro gates locais do 0007 continuam, e continuam sendo o piso.** `ruff check` e
   `ruff format --check`, `mypy` estrito, cobertura de branch com piso de 85% e
   `poetry check --lock` seguem no job `qualidade`, na mesma ordem. O piso de cobertura continua em
   `fail_under = 85` no `pyproject.toml`: o passo de testes não passa `--cov-fail-under`, então a
   régua segue morando num lugar só e valendo igual na máquina de quem desenvolve e no CI. O Sonar
   se soma a eles; não substitui nenhum.

6. **O projeto no SonarCloud e o secret `SONAR_TOKEN` do repositório são criados pelo humano.**
   Eles não são código e não saem deste repositório. Enquanto não existirem, o job `sonarcloud`
   falha em todo PR elegível, e é a falha que avisa que falta configurar.

## Alternativas consideradas

- **Manter o 0007.** Descartada: o gatilho de revisão que ele mesmo nomeou foi atingido, e o
  critério da história pede o Sonar.
- **Rodar a suíte de novo dentro do job `sonarcloud`.** Descartada: dobra o tempo de teste do PR
  para produzir o mesmo `coverage.xml`, e abre a chance de o Sonar ver uma cobertura diferente da
  que o gate local aprovou.
- **Mover o piso de cobertura para o quality gate do Sonar.** Descartada: o piso deixaria de valer
  na máquina de quem desenvolve e passaria a depender de uma configuração fora do repositório.
- **Publicar a análise sem esperar o quality gate.** Descartada pelo motivo do item 2.

## Consequências

**Positivas:** o ML entra na mesma régua externa do backend e do frontend, com histórico de dívida
e de cobertura; a análise de fluxo que o `ruff` não faz passa a existir; os gates locais seguem
dando o feedback de segundos que o 0007 valorizava.

**Negativas:**

- **Uma credencial de terceiro para administrar.** O `SONAR_TOKEN` precisa existir, ser rotacionado
  e ser recriado se o projeto for. O 0007 citava esse custo como motivo de recusa; ele passa a ser
  pago.
- **A regra de qualidade mora em dois lugares.** O piso local fica no `pyproject.toml`; o quality
  gate do Sonar fica na configuração do projeto no SonarCloud, fora do repositório. Mudar este não
  aparece em nenhum diff.
- **O PR depende de um serviço externo.** Indisponibilidade do SonarCloud, ou o projeto e o secret
  ainda não criados, reprovam o job mesmo com o código correto.
- **A cobertura só chega ao Sonar em pull request.** O push na `main` e na `develop` roda o job
  `qualidade`, mas não o scan, como no backend.
