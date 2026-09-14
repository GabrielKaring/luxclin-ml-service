# 3. Configuração e ambiente

## A regra

Toda configuração entra por uma única porta: a classe `Settings` em `app/core/config.py`, lida de
variáveis de ambiente com o prefixo `ML_`.

```python
# app/core/config.py
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="ML_", extra="ignore")

    app_name: str = "luxclin-ml-service"
    version: str = "0.1.0"
    environment: str = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    feature_store_url: str = "http://localhost:8000/api/internal/feature-store"
    service_token: str = ""
```

`os.environ` e `os.getenv` não aparecem em nenhum lugar de `app/`, e não devem passar. O motivo é
prático: com `Settings`, a configuração tem tipo, tem valor padrão declarado e falha na subida do
processo quando está errada. Com `os.environ` espalhado, ela falha no meio de uma requisição, em
produção, quando alguém encosta no caminho que lê aquela variável.

## Como o valor chega ao código

Por injeção, nunca por import de um objeto global:

```python
# app/api/routes/health.py
async def health(settings: Settings = Depends(get_settings)) -> HealthStatus:
```

`get_settings` é decorada com `@lru_cache`, então o objeto é construído uma vez por processo. O
efeito colateral útil é o teste: quem precisa de outra configuração troca a dependência ou limpa o
cache, em vez de mexer em variável de ambiente do processo inteiro e contaminar os testes vizinhos.

## O token de serviço

`service_token` é o único campo sem padrão utilizável, e isso é proposital: um token com valor
default vira token de produção no dia em que alguém esquecer de configurá-lo. Vazio, ele não
autentica ninguém, e a rota que depende dele responde `503` em vez de abrir. A decisão está no ADR
[`0010`](../adr/0010-credencial-de-servico-no-metrics.md).

## Nível de log e caixa

`log_level` é um `Literal` com os cinco níveis do `logging`, e não uma `str` livre: um valor
inválido reprova na subida do processo, com erro de validação do Pydantic, em vez de estourar lá
dentro do `setLevel` ou passar despercebido.

O `Literal` sozinho traria um efeito indesejado: `ML_LOG_LEVEL=info`, em minúscula, seria recusado.
Por isso um `field_validator(mode="before")` normaliza a caixa antes da validação. `info`, `Info` e
`INFO` são o mesmo nível; `verbose` continua sendo erro. O modo `before` é o que permite isso, já
que um validador `after` só receberia o valor depois de o `Literal` já o ter reprovado.

## Variável nova

Três passos, todos no mesmo commit:

1. campo tipado em `Settings`, com valor padrão quando existir um padrão honesto para
   desenvolvimento local;
2. entrada em `.env.example`, que é a documentação executável do que o serviço espera;
3. linha na tabela de variáveis do `README.md`.

O `.env.example` não carrega segredo real, e o próprio arquivo abre dizendo isso. `.env` está no
`.gitignore`.

## O que `ML_FEATURE_STORE_URL` significa

É a única porta de dados declarada do serviço, e está lá por decisão de arquitetura: este serviço
não acessa o banco transacional do Laravel. O valor padrão aponta para o ambiente local; o endereço
real é configuração de deploy. O ADR
[`0001`](../adr/0001-servico-de-ml-em-repositorio-separado.md) registra o porquê dessa fronteira.

Consequência prática que vale antecipar: nenhum driver de banco transacional (`psycopg`,
`SQLAlchemy`, `PyMySQL`) deve aparecer no `pyproject.toml`. A presença de um é sinal de que a
fronteira foi atravessada, e é mais fácil de ver na revisão de dependência do que no meio do código.
