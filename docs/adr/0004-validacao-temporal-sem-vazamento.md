# ADR 0004 — Validação temporal e proibição de vazamento

- **Status:** Aceito
- **Data:** 2026-09-11

## Contexto

O erro mais caro em projeto de ML não é o modelo ruim: é o modelo que parece excelente na avaliação
e fracassa em produção. A causa quase sempre é a mesma, vazamento de informação do futuro para
dentro do treino.

Ele entra por caminhos que parecem inofensivos. Split aleatório num dado com tempo coloca o
atendimento de dezembro no treino e o de outubro na avaliação, e o modelo "acerta" outubro porque
já viu o que aconteceu depois. Uma feature como "total de procedimentos do paciente" calculada sobre
a tabela inteira inclui procedimentos posteriores à data que se quer prever. Normalização calculada
antes do split usa a média do conjunto todo, incluindo a parte de avaliação.

Neste domínio há um agravante: as decisões são sobre pessoas em tratamento. Um modelo com métrica
inflada leva a clínica a recomendar procedimento com confiança que o modelo não tem.

## Decisão

1. **Split sempre temporal, nunca aleatório.** Treino no passado, avaliação no futuro, com corte por
   data explícito. `train_test_split` com embaralhamento é proibido em dado com dimensão temporal.
2. **Nenhuma feature usa informação posterior à `feature_date`.** Toda agregação é calculada sobre a
   janela que termina na data de referência. Esta é a regra que mais exige atenção na revisão,
   porque a violação não quebra nada: ela melhora a métrica.
3. **Transformação ajustada só no treino.** Normalização, imputação e codificação aprendem os
   parâmetros na partição de treino e são aplicadas à de avaliação, nunca ajustadas antes do split.
4. **Avaliação reporta o recorte temporal** usado, com as datas. Métrica sem janela declarada não é
   verificável.
5. **Cold start é resposta declarada, não imputação silenciosa.** Paciente ou clínica sem histórico
   mínimo devolve o estado de dado insuficiente, em vez de um número calculado sobre média da
   população. Recomendação baseada em média populacional apresentada como personalizada é pior que
   nenhuma recomendação, porque parece informação.
6. **Exceção só por ADR.** Problema genuinamente sem dimensão temporal pode usar k-fold, mas a
   exceção vive no ADR do modelo, com a justificativa escrita. Exceção decidida em comentário de PR
   não conta.

## Alternativas consideradas

- **Validação cruzada aleatória (k-fold).** Descartada para dado com tempo: infla a métrica pelo
  motivo descrito. Continua válida para problema genuinamente sem ordem temporal, e aí vale o rito
  do item 6: a exceção é registrada no ADR do modelo, com a justificativa de por que aquele problema
  não tem dimensão temporal. Exceção combinada em comentário de PR não conta, porque seis meses
  depois ninguém sabe por que aquele modelo usa k-fold.
- **Janela deslizante com múltiplos cortes.** Não descartada, é o refinamento natural do split
  temporal simples quando houver histórico suficiente. Fica como evolução, e não muda nenhuma regra
  acima.
- **Imputar na ausência de histórico.** Descartada: transfere a incerteza para dentro do número, onde
  ela fica invisível para quem lê a recomendação.

## Consequências

**Positivas:** a métrica de avaliação passa a significar o que promete; regressão real fica visível;
a recusa explícita em cold start protege quem usa o sistema de confiar em recomendação sem base.

**Negativas:** métricas vão parecer piores do que com split aleatório, e essa queda precisa ser
explicada para não ser lida como modelo ruim; split temporal exige histórico suficiente, o que
atrasa clínica nova; tratar cold start explicitamente é caminho de código a mais em toda rota que
serve modelo.

E uma negativa que não pode ser varrida para baixo do tapete: **abrir mão do k-fold reduz a
avaliação a uma janela única**, e uma janela só dá uma métrica mais ruidosa do que a média de
vários cortes.

Vale distinguir, porque são coisas diferentes e confundi-las leva à conclusão errada. O ADR
[0003](0003-reprodutibilidade-de-treino-e-inferencia.md) pede medir a **variância de semente**, com
sementes múltiplas sobre o mesmo recorte: ela responde "quanto do resultado é sorte do treino". A
variância de que se fala aqui é a **de janela temporal**: ela responde "quanto do resultado é sorte
do período escolhido". Sementes múltiplas não medem a segunda, e janela deslizante não mede a
primeira; quem quiser as duas precisa medir as duas.

A resposta a uma métrica instável por janela é a janela deslizante com múltiplos cortes temporais,
citada acima como evolução, **nunca** voltar ao embaralhamento. Esta frase existe porque a primeira
métrica instável vai ser usada como argumento para furar a regra.
