# Autoria

## Autor

Gabriel Karing é o autor deste repositório, o serviço de análise preditiva do Luxclin.

O projeto foi desenvolvido no contexto acadêmico da Disciplina de Portfólio da Católica SC, em 2026.

## Originalidade

O código, a documentação e as configurações deste repositório são originais e foram escritos para o
Luxclin. A exceção são as dependências de terceiros, usadas como bibliotecas e ferramentas e nunca
copiadas para dentro do repositório; elas estão listadas, com versão e licença, em
[LICENCAS-TERCEIROS.md](LICENCAS-TERCEIROS.md).

## Uso de assistente de IA

O desenvolvimento usou um assistente de IA, o Claude Code, conduzido pelo plugin luxclin, que organiza
cada tarefa em etapas: entrada do card, plano, implementação em partes pequenas, revisão e testes, e
fechamento.

O que o assistente fez:

- rascunhou o plano de cada tarefa a partir do card, para o autor revisar e aprovar;
- escreveu o rascunho do código, dos testes e da documentação de cada parte da tarefa;
- rodou a revisão e o QA automáticos sobre cada parte, apontando defeitos e lacunas de teste antes de
  qualquer commit.

O que ficou com o autor:

- o card e os critérios de aceite de cada tarefa;
- a aprovação do plano antes de qualquer linha de código;
- as decisões de produto e de arquitetura, registradas nos ADRs em [docs/adr/](docs/adr/);
- a leitura do diff de cada parte antes de aceitá-la;
- todos os commits, os pull requests e os merges.

O assistente não commita, não abre pull request e não faz merge. O autor responde por cada decisão e por
cada linha deste repositório, inclusive pelas que o assistente rascunhou.

O processo completo, com as etapas, os papéis e o que cada etapa produz, está descrito na
[metodologia de desenvolvimento](https://github.com/GabrielKaring/luxclin-backend/blob/main/docs/metodologia.md),
mantida no repositório do backend.

## Licença

Licença proprietária, todos os direitos reservados; ver [LICENSE](LICENSE).
