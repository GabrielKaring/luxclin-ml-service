# ADR 0006 — Métrica de aceite declarada antes do treino

- **Status:** Aceito
- **Data:** 2026-09-11

## Contexto

Sem número de corte definido antes, todo modelo é aprovado. O mecanismo é conhecido e não depende de
má-fé: treina-se, olha-se o resultado, e o resultado vira o critério. "78% de acurácia" parece bom
até alguém perguntar quanto acertaria o palpite mais burro possível, e descobrir que 78% dos casos
são de uma classe só, ou seja, o modelo não aprendeu nada e ainda assim seria aprovado.

Em recomendação clínica a pergunta certa também não é "acerta muito". É "acerta mais do que o que já
se faz hoje sem modelo nenhum". Um sistema que recomenda o procedimento mais vendido da clínica
acerta bastante e não acrescenta nada.

As histórias do produto já reconhecem isso: em 11/09/2026, a US-ML-006 exigia `lift >= 1.2` e a
US-ML-007, `lift >= 1.3`. Lift compara justamente com a linha de base. (Referência externa: o
backlog não é versionado neste repositório, então esses números valem como contexto da decisão, não
como fato verificável aqui.)

## Decisão

1. **Nenhum modelo entra em produção sem métrica de aceite declarada antes do treino**, com o valor
   de corte escrito no card ou no ADR do modelo. Declarada antes significa antes de ver o resultado.
2. **Toda métrica é reportada contra um baseline burro explícito**, escolhido junto com a métrica:
   a classe majoritária, o procedimento mais frequente da clínica, a repetição do último valor. Se o
   modelo não supera o baseline, ele não entra, por melhor que pareça o número absoluto.
3. **A métrica é a que importa para a decisão, não a mais conveniente.** Acurácia é enganosa em base
   desbalanceada, que é o caso normal aqui. Para recomendação, lift e precisão no topo da lista; para
   risco de falta, medidas que separam o custo de errar para cada lado.
4. **O erro é reportado com seu custo assimétrico.** Não recomendar um procedimento útil e recomendar
   um inútil não custam o mesmo, e a segunda possui custo clínico e de confiança. A avaliação diz
   qual erro está sendo priorizado.
5. **A avaliação é feita no recorte temporal do ADR [0004](0004-validacao-temporal-sem-vazamento.md).**
   Métrica sobre split aleatório não vale para este julgamento.
6. **Métrica por clínica, não só agregada, e com gate sobre a distribuição.** Média boa esconde
   clínica pequena em que o modelo é inútil ou prejudicial, e é justamente quem tem menos histórico
   que recebe a pior predição. Para essa regra ser aplicável e não virar tabela que ninguém lê, ela
   vem com três definições obrigatórias, fixadas no ADR de cada modelo:
   - **amostra mínima de avaliação**, contada em eventos da clínica dentro do recorte temporal.
     Abaixo dela a clínica não é julgada: ela é declarada **sem avaliação**, porque lift sobre
     poucas dezenas de eventos tem intervalo de confiança largo o bastante para incluir 1.0 e 2.0 ao
     mesmo tempo. Este número é **distinto** do limiar de cold start do item 5 do ADR
     [0004](0004-validacao-temporal-sem-vazamento.md), que mede histórico e não volume na janela:
     uma clínica antiga e de baixo movimento pode ter histórico de sobra e ainda assim ser
     inavaliável naquele recorte. São duas grandezas e dois números, e o ADR de cada modelo declara
     os dois;
   - **o gate é sobre a distribuição, não clínica a clínica.** O corte se aplica a um percentil
     baixo (por exemplo o percentil 10, ou o pior decil), não a cada clínica isolada. Exigir que
     toda clínica supere o baseline reprova qualquer modelo real e, na prática, faz a decisão voltar
     em silêncio para o agregado;
   - **clínica avaliável e abaixo do baseline é nomeada no aceite.** O gate por percentil deixa
     passar clínica individualmente pior que o baseline, e isso é risco assumido, não descuido. A
     avaliação lista essas clínicas, e o ADR do modelo declara o desfecho: servir com o baseline no
     lugar do modelo, não servir, ou aceitar e monitorar. O que não é permitido é o desfecho ficar
     implícito.

## Alternativas consideradas

- **Definir o corte depois de ver o resultado.** É o comportamento padrão quando nada é decidido, e é
  o que esta decisão existe para impedir.
- **Usar só métrica agregada do conjunto todo.** Descartada pelo item 6: esconde exatamente o caso
  que mais precisa de atenção.
- **Adotar um corte único para todos os modelos.** Descartada: o corte depende do custo do erro de
  cada decisão, e um número universal seria arbitrário.

## Consequências

**Positivas:** modelo ruim é reprovado por critério e não por opinião; a comparação com baseline
impede que esforço de ML entre no lugar de uma regra simples que resolveria; a métrica por clínica
protege quem tem menos dado.

**Negativas:** declarar métrica antes exige entender o problema antes de treinar, o que atrasa o
começo; baseline honesto às vezes revela que o modelo não se paga, o que é um resultado incômodo e
correto; e medir por clínica multiplica o trabalho de avaliação.

A negativa mais séria é estatística, e é o motivo de o item 6 ter virado três definições em vez de
uma frase: **em clínica pequena a amostra por clínica é minúscula e a métrica é ruído**. Sem a
amostra mínima e sem o gate por distribuição, o item 6 seria insustentável exatamente no caso que
ele diz proteger, e o desfecho previsível seria a tabela por clínica ser reportada, ignorada, e o
aceite decidido no agregado assim mesmo. O preço de fazer certo é duplo: parte das clínicas fica
declarada sem avaliação, e alguém vai ter que explicar isso para a clínica; e o gate por percentil
**deixa entrar, deliberadamente, clínica em que o modelo é pior que o baseline**. O terceiro bullet
existe para que essa clínica seja nomeada e tenha desfecho declarado, mas não elimina o fato de que
o gate por distribuição escolhe proteger o conjunto, não cada caso.
