# ADR 0005 — Rastreabilidade de modelo

- **Status:** Aceito
- **Data:** 2026-09-11

## Contexto

Um serviço que devolve número precisa responder, meses depois, quem produziu aquele número. Em
software comum a resposta está no commit que estava em produção. Em ML não: o mesmo código serve
modelos diferentes, treinados em datas diferentes, sobre dados diferentes. Saber a versão do
serviço não diz nada sobre a versão do modelo que respondeu.

Isso aparece em três situações concretas. Uma recomendação é contestada e é preciso reconstruir a
decisão. A qualidade cai e é preciso descobrir se foi troca de modelo, mudança de dado ou mudança
de código. Um modelo se revela defeituoso e é preciso saber quais decisões ele influenciou e em
quais clínicas.

## Decisão

1. **Toda inferência devolve os três eixos de identidade na resposta**: `model_version`,
   `feature_version` e `feature_date`, conforme o ADR
   [0003](0003-reprodutibilidade-de-treino-e-inferencia.md). Não são metadados opcionais: são parte
   do contrato, declarados no schema Pydantic.
2. **Toda inferência registra em log** os três eixos mais o `tenant_id` e o `request_id`. Nunca o
   dado de entrada, nunca o corpo da requisição: as regras do documento
   [`../arquitetura/05-lgpd-e-logs.md`](../arquitetura/05-lgpd-e-logs.md) valem inteiras aqui.
3. **`model_version` identifica o artefato, não o serviço.** Dois deploys do mesmo código com
   modelos diferentes têm `model_version` diferente; dois deploys do mesmo modelo com código
   diferente têm o mesmo. São eixos independentes e confundi-los inutiliza a rastreabilidade.
4. **O modelo carregado é declarado na subida**, e o serviço recusa subir sem saber qual modelo está
   servindo. Falhar na subida é barato; descobrir três semanas depois que o serviço respondia com um
   modelo desconhecido, não.
5. **O `/health` continua sem dado de modelo.** Ele responde sobre o processo. A informação de qual
   modelo está carregado pertence a um endpoint próprio ou às métricas, não ao health check que o
   orquestrador consulta.

## Alternativas consideradas

- **Amarrar a versão do modelo à versão do serviço.** Descartada: obrigaria a fazer deploy de código
  para trocar de modelo, e ainda assim não distinguiria retreino do mesmo código.
- **Registrar as versões só no log, sem devolver na resposta.** Descartada: quem consome a
  recomendação é o backend Laravel, e é lá que a decisão vai ser exibida e registrada. Sem as
  versões na resposta, o outro lado não consegue guardar com o que ele mostrou.
- **Devolver o modelo inteiro ou seus parâmetros na resposta.** Descartada: parâmetro de modelo é
  dado derivado da população de treino, e devolvê-lo é vazamento por outro caminho.

## Consequências

**Positivas:** uma decisão pode ser reconstruída meses depois; troca de modelo fica separável de
mudança de código na investigação; um modelo defeituoso tem raio de impacto determinável.

**Negativas:** o contrato de resposta passa a carregar três metadados que o consumidor precisa
armazenar, e isso tem que ser combinado com o backend antes de virar contrato; recusar subir sem
modelo declarado transforma erro de configuração em indisponibilidade, que é o compromisso desejado
mas precisa estar claro para quem opera.
