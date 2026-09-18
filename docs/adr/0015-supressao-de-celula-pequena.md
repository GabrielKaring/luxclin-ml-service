# ADR 0015 — Supressão de célula pequena na propensão

- **Status:** Aceito
- **Data:** 2026-09-17

## Contexto

A US-ML-006 pede que cada recomendação de procedimento venha acompanhada da evidência que a
sustenta, no formato "62% das pacientes de 35–44 nesta clínica realizaram este procedimento". A
evidência é montada só com o agregado que a feature store devolve: a fração de pacientes da faixa que
realizou o procedimento e o tamanho da amostra por trás dela.

O problema aparece quando a amostra é pequena. `"100% das 2 pacientes de 65 anos ou mais nesta
clínica realizaram <procedimento>"` não é estatística agregada: é a afirmação de que **as duas**
fizeram aquele procedimento. Quem conhece a composição daquela faixa naquela clínica — recepção e
comercial veem a tela de recomendação, e não precisam de acesso a prontuário — reidentifica as
pacientes e descobre um dado de saúde delas, que a LGPD trata como categoria sensível. O mesmo vale
para `0%`, que revela quem **não** fez.

Isso não é hipotético neste serviço. A rota de faixa etária não recai no agregado geral: ela serve a
faixa pedida mesmo com amostra abaixo de `ML_PROPENSITY_MIN_SAMPLE`, só marcando `low_confidence`. E
uma clínica nova tem agregado geral minúsculo, então a rota do paciente alcança o mesmo estado pela
recaída.

A primeira versão desta decisão suprimia **só o campo de evidência** e mantinha a recomendação, com o
argumento de que o `propensity_score` sozinho não reconstruiria a célula. Esse argumento estava
errado, e a revisão o derrubou antes do merge: `propensity_score` **é** o mesmo `share`, servido cru
enquanto a evidência mostrava o arredondado. Com `n = 2` e `share = 1.0`, a resposta continuava
dizendo "todas fizeram"; e como `share` é `k/n` em ponto flutuante, `0.3333333333333333` denuncia
`n = 3` por fração contínua — dois ou três procedimentos da mesma célula fixam o denominador e
devolvem `k` para cada um. A supressão escondia a forma declarada do dado e publicava a
reconstruível.

## Decisão

Abaixo de `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` (default `10`), a célula **não é divulgada**:
`recommendations` sai vazio, sem score e sem evidência. Acima do piso, toda recomendação carrega a
evidência completa.

Decorre daí:

1. **O piso é próprio, e não o `ML_PROPENSITY_MIN_SAMPLE`.** Os dois comparam o mesmo `sample_size`,
   e seria tentador reaproveitar um só. São regras com motivos diferentes: o de confiança responde
   "esse número é estável o bastante para orientar decisão?", o de divulgação responde "publicar esse
   número expõe uma paciente?". Amarrados, afrouxar a confiança afrouxaria a privacidade em silêncio,
   e é o tipo de acoplamento que ninguém percebe até vazar.
2. **Suprimir a célula inteira, e não um campo dela.** É a correção do erro descrito no Contexto: o
   critério não é "qual campo parece sensível", e sim "quais campos, juntos, permitem reconstruir
   `k` e `n`". Score e evidência são o mesmo número em duas roupas, então ou saem os dois ou não sai
   nenhum. Qualquer campo futuro derivado do `share` entra nessa mesma conta.
3. **Suprimir em vez de arredondar ou faixear.** Devolver "menos de 10 pacientes" ou arredondar o
   percentual reduz a precisão sem eliminar o ataque: com `share` em 0% ou 100% a conclusão sobre
   cada integrante da célula continua de pé, seja qual for o arredondamento.
4. **O default é `10`, e é um piso, não um número mágico.** É a ordem de grandeza usada em supressão
   de célula em estatística de saúde. Clínica que queira ser mais conservadora sobe a variável;
   abaixar exige decisão consciente de quem opera.
5. **`ML_PROPENSITY_MIN_AGE` acima do início das faixas não é incoerência.** Barrar a recomendação
   individual de quem tem 20 anos e ainda servir o agregado `18-24` pela rota de faixa é uma
   combinação legítima: a rota de faixa não recomenda para ninguém em particular. Por isso o
   `Settings` não recusa essa configuração no boot.

## Alternativas consideradas

- **Reaproveitar `ML_PROPENSITY_MIN_SAMPLE`.** Descartada pelo item 1: economiza uma variável e
  acopla privacidade a uma decisão de qualidade estatística.
- **Suprimir só o campo de evidência.** Foi a primeira versão desta decisão, e está descartada pelo
  item 2 — ela publica o mesmo dado pelo `propensity_score`.
- **Evidência qualitativa sem número** ("a maioria das pacientes desta faixa"). Descartada porque com
  `share` em 100% a frase qualitativa carrega a mesma conclusão sobre cada integrante da célula, e
  ainda dá a impressão de que algo foi protegido.
- **Suprimir só quando `share` é `0%` ou `100%`.** Descartada por ser frágil: `50%` de uma amostra de
  2 identifica igualmente bem, e a regra viraria um jogo de casos particulares.
- **Ruído diferencial no percentual.** Descartada por desproporção: exige orçamento de privacidade e
  calibração para um campo que é texto de apoio numa tela comercial.

## Consequências

**Positivas:** nenhum canal da resposta publica o `n` de célula abaixo do piso, nem declarado nem
reconstruível; o piso é explícito, configurável e auditável; e a separação entre o piso de confiança
e o de divulgação deixa as duas regras alteráveis sem que uma arraste a outra.

**Negativas:** clínica pequena ou faixa rara recebe a resposta sem recomendação nenhuma, que é
justamente onde o profissional mais gostaria de uma sugestão. Na rota do paciente, com o default em
que `ML_PROPENSITY_MIN_SAMPLE` é maior que o piso de divulgação, ele não distingue "não há base" de
"há base, mas é pequena demais para divulgar", porque as duas saem como `200` com lista vazia — e
pelo item 1 os dois pisos são independentes, então na configuração inversa a faixa é servida, com
`age_band` preenchido e `low_confidence` falso, e aí os dois casos se distinguem. Na de faixa a
diferença é sempre visível, porque agregado ausente responde `404`. A própria lista vazia é um
sinal: ela publica que a célula tem menos de `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` casos, o que é
informação sobre a clínica, não sobre uma paciente, e por isso foi aceita.

**Limitações conhecidas, não resolvidas aqui.** Duas, e as duas são sobre a célula que passa do
piso — abaixo dele não sai nada, e nenhum dos dois ataques tem por onde começar.

O piso olha o denominador, não o numerador. Numa célula com `n` folgado, um `share` baixo publica um
`k` pequeno, e `k` sai exato de `share_percent` com `sample_size`: `2,0%` de `50` é uma paciente
identificável realizando aquele procedimento. O simétrico vale para o `share` perto de `100%`, que
denuncia quem **não** fez. É o critério do item 2 aplicado ao outro lado da fração, e a supressão de
hoje não cobre esse lado.

`feature_date` é parâmetro livre, então uma célula acima do piso pode ser consultada em duas datas
de corte e diferenciada — a variação entre `k/n` e `(k+1)/(n+1)` denuncia uma paciente entrando na
faixa e o procedimento que ela fez. Defesa de verdade exige orçamento de consulta ou ruído, que é
decisão maior que esta. Fica registrado para quando o serviço passar a ser consumido por mais de um
chamador.
