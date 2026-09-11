# ADR 0001 — Análise preditiva como microsserviço Python em repositório separado

- **Status:** Aceito
- **Data:** 2026-09-09

## Contexto

A análise preditiva exige o ecossistema Python (scikit-learn, pandas,
statsmodels) para treinar e servir modelos. O produto hoje é um monólito Laravel
(PHP), cujo ciclo de release e stack não acomodam bem cargas de ML: dependências
pesadas, versionamento de modelos e um perfil de recursos (CPU/memória)
diferente do tráfego web transacional.

## Decisão

A análise preditiva é implementada como um **microsserviço próprio em Python
(FastAPI)**, hospedado no repositório `luxclin-ml-service`, separado do monólito
Laravel.

Consequências estruturais adotadas já neste esqueleto:

1. **Fronteira de dados** — o serviço não acessa o banco transacional do
   Laravel. Todo consumo de dados passa pela feature store / API interna,
   configurada via `ML_FEATURE_STORE_URL`.
2. **Multi-tenant** — toda requisição de negócio carrega o `tenant_id`, exigido
   pela dependência `app/core/tenancy.py` (header `X-Tenant-Id`).
3. **LGPD** — nenhum dado sensível ou PII é versionado ou logado; o `.gitignore`
   bloqueia `data/`, `artifacts/` e artefatos de modelo.
4. **Deploy independente** — imagem Docker própria, sem release acoplado ao
   backend Laravel.

## Alternativas consideradas

- **Módulo dentro do monólito Laravel** — descartado: o ecossistema de ML em PHP
  é imaturo e o acoplamento de release travaria a evolução dos modelos.
- **Serviço Python dentro do mesmo repositório (monorepo)** — descartado nesta
  fase: exigiria pipeline de CI condicional por caminho e permissões
  compartilhadas, sem benefício claro para um único serviço.

## Consequências

**Positivas:** stack adequada ao ML, deploy e escala independentes, fronteira de
responsabilidade explícita (Clean Architecture).

**Negativas:** mais uma superfície operacional (CI/CD, observabilidade e
qualidade entram em uma etapa posterior), contrato de integração entre serviços
a manter e latência de rede no acesso às features.
