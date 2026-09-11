from fastapi import Header, HTTPException, status

TENANT_HEADER = "X-Tenant-Id"


async def require_tenant_id(
    x_tenant_id: str | None = Header(default=None, alias=TENANT_HEADER),
) -> str:
    """Dependência de isolamento multi-tenant.

    Toda rota de negócio deve depender dela: sem `tenant_id` explícito não há
    requisição válida, e nenhum dado atravessa a fronteira de uma clínica.
    """
    if not x_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Header {TENANT_HEADER} é obrigatório.",
        )
    return x_tenant_id
