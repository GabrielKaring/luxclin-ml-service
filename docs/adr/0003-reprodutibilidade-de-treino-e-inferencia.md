# ADR 0003 — Identidade de um resultado e reprodutibilidade

- **Status:** Aceito
- **Data:** 2026-09-11

## Contexto

Modelo estatístico tem uma propriedade que código comum não tem: ele pode dar resultado diferente a
cada execução sem que nada esteja errado, porque embaralhamento, inicialização e amostragem usam
aleatoriedade. A consequência prática é que "não consigo reproduzir" deixa de ser sintoma de defeito
e vira o estado normal, e nenhuma investigação fecha.

Some-se o dado móvel: as features descrevem histórico de clínica, que muda todo dia. Um resultado
calculado hoje não é comparável com o de ontem, e sem referência explícita ninguém consegue dizer se
o modelo piorou ou se o dado mudou.

Quando uma recomendação clínica for questionada, a pergunta vai ser "por que o sistema recomendou
isso para esta paciente naquele dia". A decisão aqui é sobre **o que precisa estar registrado para
essa pergunta ter resposta**.

## Decisão

**Um resultado é identificado por três eixos, e os três são obrigatórios:**

| Eixo | O que identifica | Muda quando |
|---|---|---|
| `model_version` | o artefato treinado que respondeu | o modelo é retreinado ou trocado |
| `feature_version` | o **código** que constrói o vetor de features | a definição de uma feature muda |
| `feature_date` | a data de corte do histórico usado | a cada execução sobre dado novo |

Os três são independentes, e é por isso que nenhum substitui o outro. O mesmo artefato
(`model_version` igual) sobre a mesma data (`feature_date` igual) devolve resultado diferente se a
definição de uma feature mudou: sem `feature_version`, essa diferença fica inexplicável.

Decorre daí:

1. **A mesma entrada, com a mesma `feature_date` e o mesmo `feature_version`, produz o mesmo
   vetor.** É afirmação testável, e deve ter teste.
2. **Toda fonte de aleatoriedade é fixada e explícita**, com `random_state` declarado em split,
   modelo e amostragem, para que os três eixos sejam suficientes. Semente solta reintroduz variação
   que nenhum dos eixos explica.
3. **A mesma função constrói a feature no treino e na inferência.** Dois caminhos divergem, e a
   divergência aparece como queda de qualidade em produção sem queda na avaliação. Um
   `feature_version` só é honesto se houver um código só a versionar.

Onde esses eixos aparecem na resposta e no log é decisão do ADR
[0005](0005-rastreabilidade-de-modelo.md).

## Fora desta decisão

Duas regras que sustentam reprodutibilidade **já estão decididas em outro lugar** e não são
redecididas aqui: o `poetry.lock` versionado
([`../arquitetura/06-containerizacao.md`](../arquitetura/06-containerizacao.md)), porque versão
menor de biblioteca numérica muda resultado sem mudar o repositório; e o artefato de modelo fora do
git (ADR [0001](0001-servico-de-ml-em-repositorio-separado.md) mais o `.gitignore`).

Uma terceira fica **em aberto de propósito**: como o `feature_version` é gerado. Hash do código que
constrói as features é um caminho plausível, numeração manual é outro. Esta decisão fixa que o eixo
existe e é obrigatório; qual mecanismo o produz cabe à história que criar a primeira feature.

## Alternativas consideradas

- **Identificar um resultado só por `model_version`.** É a alternativa real, e a mais tentadora,
  porque é o que a maioria dos serviços faz. Descartada pelo caso descrito acima: mudança na
  definição de feature, sem retreino, muda a resposta e fica invisível.
- **Identificar por `model_version` e `feature_date`, sem `feature_version`.** Funciona enquanto a
  definição de feature nunca muda, o que é falso por construção num serviço em evolução. O primeiro
  ajuste de janela ou de agregação quebra a comparabilidade histórica sem aviso.
- **Deixar `feature_version` implícito no `model_version`**, retreinando a cada mudança de feature
  para forçar versão nova. Descartada: amarra retreino a mudança de código, encarece qualquer ajuste
  de definição e ainda perde a informação de qual dos dois mudou.

## Consequências

**Positivas:** um resultado pode ser reconstruído a partir dos três eixos; regressão de modelo fica
distinguível de mudança de feature e de mudança de dado, que são três causas com investigações
diferentes; a resposta a um questionamento clínico existe.

**Negativas:** três eixos é mais coisa para propagar, armazenar e combinar com o backend do que um;
`feature_version` obriga a versionar deliberadamente a definição de feature, o que é trabalho que
não existe hoje; e fixar semente esconde a variância real do modelo, então a avaliação precisa medir
essa variância de propósito, com sementes múltiplas, em vez de fingir que ela não existe.
