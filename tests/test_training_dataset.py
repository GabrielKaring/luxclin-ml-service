import asyncio
import re
import uuid
from datetime import date, timedelta

import pytest

from app.core.config import Settings
from app.gateways.feature_store import FeatureDateNotMaterializedError
from app.models.evaluation import EvaluationUnit, EvaluationUnitsSnapshot
from app.services.next_procedure_evaluation import EvaluationIdentityMismatchError
from app.training.dataset import (
    NoTrainingUnitsError,
    TrainingLeakageError,
    TrainingSet,
    build_feature_vector,
    build_training_set,
)

T = date(2026, 4, 18)
HORIZONTE = 180
CORTE_180 = T - timedelta(days=180)
CORTE_210 = T - timedelta(days=210)
CORTE_240 = T - timedelta(days=240)
CORTE_270 = T - timedelta(days=270)
CORTES = [CORTE_180, CORTE_210, CORTE_240, CORTE_270]
FEATURE_VERSION = "v3"
CLINICA_A = "clinica-a"
CLINICA_B = "clinica-b"
PROC_A = "1aaaaaaa-0000-4000-8000-000000000001"
PROC_B = "2bbbbbbb-0000-4000-8000-000000000002"
PROC_C = "3ccccccc-0000-4000-8000-000000000003"
PROC_D = "4ddddddd-0000-4000-8000-000000000004"
CATALOGO = [PROC_A, PROC_B, PROC_C]
COLUNAS_COM_FAIXAS_PADRAO = 11 * len(CATALOGO) + 9

Valores = dict[str, float | None]
Lote = EvaluationUnitsSnapshot | Exception


class FonteDeTreinoFalsa:
    """Dublê da rota `evaluation-units`: responde por clínica e por data de corte.

    Corte sem lote registrado responde como a fonte real responde ao corte não materializado.
    """

    def __init__(self, lotes: dict[tuple[str, date], Lote]) -> None:
        self._lotes = lotes
        self.chamadas: list[tuple[str, date]] = []

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot:
        self.chamadas.append((tenant_id, feature_date))
        lote = self._lotes.get((tenant_id, feature_date))
        if lote is None:
            raise FeatureDateNotMaterializedError("Data de corte não materializada.")
        if isinstance(lote, Exception):
            raise lote
        return lote


def valores(
    *,
    idade: float | None = 25.0,
    historico: dict[str, tuple[float, float]] | None = None,
    atendimentos: float = 5.0,
    distintos: float = 2.0,
) -> Valores:
    procedimentos = historico if historico is not None else {PROC_A: (30.0, 2.0)}
    resultado: Valores = {
        "age_band_years": idade,
        "appointments_count_lifetime": atendimentos,
        "distinct_procedures_lifetime": distintos,
    }
    for procedimento, (dias_desde, contagem) in procedimentos.items():
        resultado[f"procedure_{procedimento}_days_since_last"] = dias_desde
        resultado[f"procedure_{procedimento}_count_lifetime"] = contagem
    return resultado


def unidade(desfecho: list[str], values: Valores | None = None) -> EvaluationUnit:
    return EvaluationUnit(
        unit_id=str(uuid.uuid4()),
        history_days=400,
        values=values if values is not None else valores(),
        outcome_procedure_ids=desfecho,
    )


def lote(
    unidades: list[EvaluationUnit],
    *,
    feature_date: date,
    tenant_id: str = CLINICA_A,
    suprimido: bool = False,
) -> EvaluationUnitsSnapshot:
    return EvaluationUnitsSnapshot(
        tenant_id=tenant_id,
        feature_date=feature_date,
        feature_version=FEATURE_VERSION,
        horizon_days=HORIZONTE,
        suppressed=suprimido,
        units=unidades,
    )


def montar(
    fonte: FonteDeTreinoFalsa,
    cortes: list[date],
    *,
    tenant_id: str = CLINICA_A,
    horizonte: int = HORIZONTE,
) -> TrainingSet:
    return asyncio.run(
        build_training_set(
            fonte,
            Settings(_env_file=None),
            tenant_id=tenant_id,
            evaluation_cutoff=T,
            cutoffs=cortes,
            horizon_days=horizonte,
        )
    )


def triplas(conjunto: TrainingSet) -> list[tuple[list[float], str, float]]:
    return list(zip(conjunto.rows, conjunto.labels, conjunto.weights, strict=True))


HISTORICO_BASE = {PROC_A: (30.0, 2.0), PROC_B: (200.0, 1.0)}


def test_vetor_depende_so_das_chaves_da_lista_fechada_e_nao_da_ordem_delas() -> None:
    base = valores(historico=HISTORICO_BASE)
    copia_da_base = dict(base)
    com_chaves_de_fora = {
        "revenue_365d": 4321.5,
        "completed_appointments_count_lifetime": 7.0,
        "appointments_count_365d": 3.0,
        **dict(reversed(list(base.items()))),
    }

    vetor = build_feature_vector(base, CATALOGO)

    assert len(vetor) == COLUNAS_COM_FAIXAS_PADRAO
    assert all(isinstance(coluna, float) for coluna in vetor)
    assert build_feature_vector(com_chaves_de_fora, list(CATALOGO)) == vetor
    assert build_feature_vector(base, CATALOGO) == vetor
    assert base == copia_da_base


@pytest.mark.parametrize(
    ("alteracao", "removidas"),
    [
        ({"age_band_years": 45.0}, ()),
        ({"age_band_years": None}, ()),
        ({f"procedure_{PROC_A}_count_lifetime": 6.0}, ()),
        ({f"procedure_{PROC_B}_days_since_last": 400.0}, ()),
        (
            {},
            (f"procedure_{PROC_B}_days_since_last", f"procedure_{PROC_B}_count_lifetime"),
        ),
        (
            {
                f"procedure_{PROC_D}_days_since_last": 5.0,
                f"procedure_{PROC_D}_count_lifetime": 1.0,
            },
            (),
        ),
        ({"appointments_count_lifetime": 9.0}, ()),
        ({"distinct_procedures_lifetime": 3.0}, ()),
    ],
    ids=[
        "outra_faixa",
        "sem_idade",
        "contagem_do_procedimento",
        "dias_desde_o_procedimento",
        "procedimento_nunca_feito",
        "ultimo_procedimento_fora_do_catalogo",
        "atendimentos",
        "procedimentos_distintos",
    ],
)
def test_cada_feature_da_lista_fechada_muda_o_vetor(
    alteracao: Valores, removidas: tuple[str, ...]
) -> None:
    base = valores(historico=HISTORICO_BASE)
    alterado = {chave: valor for chave, valor in base.items() if chave not in removidas}
    alterado |= alteracao

    assert build_feature_vector(alterado, CATALOGO) != build_feature_vector(base, CATALOGO)


def test_retorno_com_varios_procedimentos_vira_uma_linha_por_procedimento_de_peso_1_sobre_k() -> (
    None
):
    tres_no_dia = unidade([PROC_A, PROC_B, PROC_C], valores(historico=HISTORICO_BASE))
    um_no_dia = unidade([PROC_B], valores(historico={PROC_C: (60.0, 3.0)}))
    fonte = FonteDeTreinoFalsa(
        {(CLINICA_A, CORTE_180): lote([tres_no_dia, um_no_dia], feature_date=CORTE_180)}
    )

    conjunto = montar(fonte, [CORTE_180])

    vetor_tres = build_feature_vector(tres_no_dia.values, conjunto.catalog)
    vetor_um = build_feature_vector(um_no_dia.values, conjunto.catalog)
    um_terco = round(1 / 3, 9)
    assert sorted(
        (rotulo, round(peso, 9), linha) for linha, rotulo, peso in triplas(conjunto)
    ) == sorted(
        [
            (PROC_A, um_terco, vetor_tres),
            (PROC_B, um_terco, vetor_tres),
            (PROC_C, um_terco, vetor_tres),
            (PROC_B, 1.0, vetor_um),
        ]
    )
    assert sum(conjunto.weights) == pytest.approx(2.0)


@pytest.mark.parametrize(
    ("cortes", "horizonte"),
    [
        ([CORTE_180, T - timedelta(days=179)], HORIZONTE),
        ([CORTE_180], HORIZONTE + 1),
    ],
    ids=["corte_com_desfecho_depois_de_t", "horizonte_que_passa_de_t"],
)
def test_recusa_corte_cujo_desfecho_passa_da_data_de_avaliacao_antes_de_pedir_dado(
    cortes: list[date], horizonte: int
) -> None:
    fonte = FonteDeTreinoFalsa(
        {(CLINICA_A, corte): lote([unidade([PROC_B])], feature_date=corte) for corte in cortes}
    )

    with pytest.raises(TrainingLeakageError):
        montar(fonte, cortes, horizonte=horizonte)

    assert fonte.chamadas == []


def test_conjunto_de_uma_clinica_so_pede_e_so_contem_dado_dela() -> None:
    fonte = FonteDeTreinoFalsa(
        {
            (CLINICA_A, CORTE_180): lote([unidade([PROC_B])], feature_date=CORTE_180),
            (CLINICA_A, CORTE_210): lote([unidade([PROC_B])], feature_date=CORTE_210),
            (CLINICA_B, CORTE_180): lote(
                [unidade([PROC_D], valores(historico={PROC_C: (10.0, 4.0)}))],
                feature_date=CORTE_180,
                tenant_id=CLINICA_B,
            ),
        }
    )

    conjunto = montar(fonte, [CORTE_180, CORTE_210])

    assert {tenant for tenant, _ in fonte.chamadas} == {CLINICA_A}
    assert conjunto.catalog == [PROC_A]
    assert conjunto.labels == [PROC_B, PROC_B]


@pytest.mark.parametrize(
    "lote_devolvido",
    [
        lote([unidade([PROC_B])], feature_date=CORTE_180, tenant_id=CLINICA_B),
        lote([unidade([PROC_B])], feature_date=T),
    ],
    ids=["outra_clinica", "outra_data_de_corte"],
)
def test_recusa_unidades_de_outra_clinica_ou_de_outro_corte(
    lote_devolvido: EvaluationUnitsSnapshot,
) -> None:
    fonte = FonteDeTreinoFalsa({(CLINICA_A, CORTE_180): lote_devolvido})

    with pytest.raises(EvaluationIdentityMismatchError):
        montar(fonte, [CORTE_180])


def test_corte_suprimido_ou_nao_materializado_fica_registrado_e_o_treino_segue() -> None:
    fonte = FonteDeTreinoFalsa(
        {
            (CLINICA_A, CORTE_180): lote([], feature_date=CORTE_180, suprimido=True),
            (CLINICA_A, CORTE_240): lote([unidade([PROC_B])], feature_date=CORTE_240),
            (CLINICA_A, CORTE_270): lote([unidade([PROC_C])], feature_date=CORTE_270),
        }
    )

    conjunto = montar(fonte, CORTES)

    assert list(conjunto.suppressed_cutoffs) == [CORTE_180]
    assert list(conjunto.missing_cutoffs) == [CORTE_210]
    assert sorted(conjunto.used_cutoffs) == [CORTE_270, CORTE_240]
    assert sorted(conjunto.labels) == [PROC_B, PROC_C]


@pytest.mark.parametrize(
    "lotes",
    [
        {(CLINICA_A, CORTE_180): lote([], feature_date=CORTE_180, suprimido=True)},
        {(CLINICA_A, CORTE_180): lote([], feature_date=CORTE_180)},
    ],
    ids=["suprimido_ou_ausente", "sem_unidade"],
)
def test_recusa_o_conjunto_quando_nenhum_corte_traz_unidade(
    lotes: dict[tuple[str, date], Lote],
) -> None:
    fonte = FonteDeTreinoFalsa(lotes)

    with pytest.raises(NoTrainingUnitsError):
        montar(fonte, [CORTE_180, CORTE_210])


def test_catalogo_ordenado_e_sha256_canonico_independem_da_ordem_e_do_unit_id() -> None:
    def fonte_de(rotulo_do_ultimo: str, *, invertida: bool) -> FonteDeTreinoFalsa:
        primeiro_corte = [
            (
                [PROC_D],
                valores(historico={PROC_C: (15.0, 1.0), PROC_A: (90.0, 3.0)}, idade=35.0),
            ),
            ([PROC_A, PROC_C], valores(historico={PROC_A: (40.0, 1.0)})),
        ]
        segundo_corte = [([rotulo_do_ultimo], valores(historico={PROC_B: (70.0, 2.0)}))]
        lotes: dict[tuple[str, date], Lote] = {}
        for corte, especificacao in ((CORTE_180, primeiro_corte), (CORTE_210, segundo_corte)):
            unidades = [unidade(desfecho, values) for desfecho, values in especificacao]
            if invertida:
                unidades.reverse()
            lotes[(CLINICA_A, corte)] = lote(unidades, feature_date=corte)
        return FonteDeTreinoFalsa(lotes)

    original = montar(fonte_de(PROC_B, invertida=False), [CORTE_180, CORTE_210])
    reordenado = montar(fonte_de(PROC_B, invertida=True), [CORTE_210, CORTE_180])
    com_rotulo_trocado = montar(fonte_de(PROC_C, invertida=False), [CORTE_180, CORTE_210])

    assert original.catalog == [PROC_A, PROC_B, PROC_C]
    assert re.fullmatch(r"[0-9a-f]{64}", original.sha256)
    assert reordenado.sha256 == original.sha256
    assert com_rotulo_trocado.sha256 != original.sha256


def test_unidade_que_a_rota_nao_serviria_fica_fora_do_conjunto() -> None:
    servida = unidade([PROC_B])
    sem_ultimo_procedimento = unidade([PROC_A], valores(historico={}))
    menor_de_idade = unidade([PROC_C], valores(idade=0.0))
    fonte = FonteDeTreinoFalsa(
        {
            (CLINICA_A, CORTE_180): lote(
                [servida, sem_ultimo_procedimento, menor_de_idade], feature_date=CORTE_180
            )
        }
    )

    conjunto = montar(fonte, [CORTE_180])

    assert conjunto.labels == [PROC_B]
    assert conjunto.weights == [1.0]
