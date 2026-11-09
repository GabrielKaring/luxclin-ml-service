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

O desenvolvimento usa o Claude Code, assistente de programação da Anthropic, conduzido por um conjunto de agentes e travas mantido pelo autor (o processo está em [docs/metodologia.md](https://github.com/GabrielKaring/luxclin-backend/blob/main/docs/metodologia.md), no repositório do backend).

**O que o assistente faz:**

- lê o card e o código e monta o plano da tarefa, com os checkpoints;
- escreve o código de produção e os testes, em agentes separados;
- revisa o diff e roda os testes, em agentes que dão o veredito de cada checkpoint;
- sugere a mensagem de commit;
- abre o PR e redige a descrição quando o autor pede.

**O que fica com o autor:**

- escrever e aprovar o card no Jira e os critérios de aceite;
- aprovar o plano antes de qualquer código;
- decidir produto, escopo e exceções, inclusive quando o assistente para com uma pergunta;
- revisar o diff de cada checkpoint;
- fazer todo commit e push, decidir quando abrir o PR e fazer o merge.

O assistente não roda git de escrita. O autor responde por cada linha deste repositório.

Os commits não levam marca de coautoria do assistente, por regra do próprio processo: esta seção é o lugar onde o uso é declarado.

## Licença

Licença proprietária, todos os direitos reservados; ver [LICENSE](LICENSE).
