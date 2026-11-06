import json
import shutil
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import joblib
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import get_feature_store_gateway
from app.core.config import Settings, get_settings
from app.gateways.feature_store import ClientNotFoundError
from app.main import create_app
from app.models.features import FeatureSnapshot, FeatureValues
from app.models.next_procedure import (
    PatientNextProcedure,
    ProcedureSequenceSnapshot,
    ProcedureTransition,
)
from app.services.next_procedure_service import last_procedure_of
from app.services.next_procedure_vector import age_band_of, feature_vector
from app.training import EXIT_OK
from tests.test_next_procedure_vector import valores
from tests.test_training_cli import (
    PROC_E,
    PROC_F,
    PROCEDIMENTOS_B,
    dados_da_clinica,
    fonte_de,
    treinar,
)
from tests.test_training_dataset import CLINICA_A, CLINICA_B, PROC_A, PROC_B, PROC_C, T

SERVICE_TOKEN = "token-de-servico-valido"  # noqa: S105
REGRA = "age-band-sequence-0.3.0"
PREFIXO_DO_TREINADO = "trained-next-procedure-0.4.0+"
CLIENTE = "cliente-1"
CLINICA_SEM_MODELO = "clinica-sem-modelo"
FAIXA = "25-34"
DIAS_DESDE_O_ULTIMO = 10.0
ULTIMO_DIA = T - timedelta(days=DIAS_DESDE_O_ULTIMO)
VALORES_DA_PACIENTE_A = valores(
    idade=25.0, historico={PROC_A: (DIAS_DESDE_O_ULTIMO, 2.0), PROC_C: (100.0, 1.0)}
)
VALORES_DA_PACIENTE_B = valores(
    idade=35.0, historico={PROC_F: (DIAS_DESDE_O_ULTIMO, 1.0), PROC_C: (80.0, 2.0)}
)

Chave = tuple[str, str, str | None]
Subir = Callable[..., FastAPI]


class FonteDoPacienteFalsa:
    """Dublê da feature store: snapshot por clínica e sequências por clínica, procedimento e faixa.

    Clínica sem snapshot registrado responde como a fonte real responde ao cliente sem features.
    """

    def __init__(
        self,
        snapshots: dict[str, FeatureSnapshot],
        agregados: dict[Chave, ProcedureSequenceSnapshot] | None = None,
    ) -> None:
        self._snapshots = snapshots
        self._agregados = agregados or {}

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        snapshot = self._snapshots.get(tenant_id)
        if snapshot is None:
            raise ClientNotFoundError("Cliente sem features nesta clínica.")
        return snapshot

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        return self._agregados.get((tenant_id, procedure_id, age_band))


def snapshot_de(
    tenant_id: str,
    values: FeatureValues,
    *,
    feature_version: str = "v3",
    client_id: str = CLIENTE,
) -> FeatureSnapshot:
    return FeatureSnapshot(
        tenant_id=tenant_id,
        client_id=client_id,
        feature_date=T,
        feature_version=feature_version,
        history_days=400,
        values=values,
    )


def transicao(
    procedure_id: str,
    pacientes: int,
    *,
    nome: str = "Procedimento seguinte",
    dias: tuple[float, float, float] = (30.0, 60.0, 90.0),
) -> ProcedureTransition:
    return ProcedureTransition(
        procedure_id=procedure_id,
        procedure_name=nome,
        patients_count=pacientes,
        band_count=100,
        days_p25=dias[0],
        days_median=dias[1],
        days_p75=dias[2],
    )


def agregado(
    tenant_id: str,
    procedure_id: str,
    age_band: str | None,
    transicoes: list[ProcedureTransition],
    *,
    cohort_size: int,
) -> ProcedureSequenceSnapshot:
    return ProcedureSequenceSnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        procedure_id=procedure_id,
        procedure_name="Último procedimento",
        feature_date=T,
        feature_version="v3",
        horizon_days=180,
        cohort_size=cohort_size,
        band_size=400,
        next_procedures=transicoes,
    )


def manifest_de(diretorio: Path, tenant_id: str) -> dict[str, Any]:
    conteudo: dict[str, Any] = json.loads((diretorio / tenant_id / "manifest.json").read_text())
    return conteudo


def ordem_do_modelo(
    diretorio: Path, tenant_id: str, values: FeatureValues
) -> list[tuple[str, float]]:
    manifest = manifest_de(diretorio, tenant_id)
    modelo: Any = joblib.load(diretorio / tenant_id / "model.joblib")
    faixas = Settings(_env_file=None).age_bands
    ultimo = last_procedure_of(values)
    assert ultimo is not None
    vetor = feature_vector(
        age_band_of(values, faixas), ultimo.procedure_id, manifest["catalog"], age_bands=faixas
    )
    probabilidades = dict(
        zip(manifest["classes"], (float(p) for p in modelo.predict_proba([vetor])[0]), strict=True)
    )
    candidatos = sorted(set(manifest["catalog"]) | set(manifest["classes"]))
    return sorted(
        ((candidato, probabilidades.get(candidato, 0.0)) for candidato in candidatos),
        key=lambda item: (-item[1], item[0]),
    )


def cabecalhos(tenant_id: str) -> dict[str, str]:
    return {"X-Tenant-Id": tenant_id, "Authorization": f"Bearer {SERVICE_TOKEN}"}


def do_paciente(cliente: TestClient, tenant_id: str) -> Any:
    return cliente.get(f"/api/ml/next-procedure/{CLIENTE}", headers=cabecalhos(tenant_id))


def da_faixa(cliente: TestClient, tenant_id: str) -> Any:
    return cliente.get(
        "/api/ml/next-procedure",
        params={"procedure_id": PROC_A, "age_band": FAIXA},
        headers=cabecalhos(tenant_id),
    )


def treinar_clinicas(destino: Path) -> Path:
    fonte = fonte_de(dados_da_clinica(CLINICA_A), dados_da_clinica(CLINICA_B, PROCEDIMENTOS_B))
    assert treinar(fonte, destino, CLINICA_A, CLINICA_B) == EXIT_OK
    return destino


@pytest.fixture(scope="module")
def artefatos_treinados(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return treinar_clinicas(tmp_path_factory.mktemp("artefatos"))


@pytest.fixture
def diretorio_de_modelos(artefatos_treinados: Path, tmp_path: Path) -> Path:
    destino = tmp_path / "modelos"
    shutil.copytree(artefatos_treinados, destino)
    return destino


@pytest.fixture
def subir(monkeypatch: pytest.MonkeyPatch, loggers_uvicorn_restaurados: None) -> Iterator[Subir]:
    def _subir(*, modelo: str | None, diretorio: Path, fonte: FonteDoPacienteFalsa) -> FastAPI:
        monkeypatch.setenv("ML_SERVICE_TOKEN", SERVICE_TOKEN)
        monkeypatch.setenv("ML_NEXT_PROCEDURE_MODEL_DIR", str(diretorio))
        if modelo is None:
            monkeypatch.delenv("ML_NEXT_PROCEDURE_SERVED_MODEL", raising=False)
        else:
            monkeypatch.setenv("ML_NEXT_PROCEDURE_SERVED_MODEL", modelo)
        get_settings.cache_clear()
        app = create_app()
        app.dependency_overrides[get_feature_store_gateway] = lambda: fonte
        return app

    yield _subir

    get_settings.cache_clear()


def test_com_trained_cada_clinica_recebe_no_mesmo_contrato_o_model_version_do_proprio_artefato(
    subir: Subir, diretorio_de_modelos: Path
) -> None:
    pacientes = {CLINICA_A: VALORES_DA_PACIENTE_A, CLINICA_B: VALORES_DA_PACIENTE_B}
    ultimos = {CLINICA_A: PROC_A, CLINICA_B: PROC_F}
    agregados: dict[Chave, ProcedureSequenceSnapshot] = {
        (tenant_id, ultimos[tenant_id], None): agregado(
            tenant_id,
            ultimos[tenant_id],
            None,
            [
                transicao(procedimento, 30)
                for procedimento in manifest_de(diretorio_de_modelos, tenant_id)["catalog"]
            ],
            cohort_size=200,
        )
        for tenant_id in pacientes
    }
    fonte = FonteDoPacienteFalsa(
        {tenant_id: snapshot_de(tenant_id, values) for tenant_id, values in pacientes.items()},
        agregados,
    )
    app = subir(modelo="trained", diretorio=diretorio_de_modelos, fonte=fonte)

    with TestClient(app) as cliente:
        respostas = [
            (tenant_id, do_paciente(cliente, tenant_id))
            for tenant_id in (CLINICA_A, CLINICA_B, CLINICA_A)
        ]

    versoes = set()
    for tenant_id, resposta in respostas:
        assert resposta.status_code == 200
        corpo = PatientNextProcedure.model_validate(resposta.json())
        assert set(resposta.json()) == set(PatientNextProcedure.model_fields)
        assert corpo.model_version == manifest_de(diretorio_de_modelos, tenant_id)["model_version"]
        assert corpo.model_version.startswith(PREFIXO_DO_TREINADO)
        esperado = ordem_do_modelo(diretorio_de_modelos, tenant_id, pacientes[tenant_id])[:3]
        assert [item.procedure_id for item in corpo.suggestions] == [
            procedimento for procedimento, _ in esperado
        ]
        assert [item.confidence for item in corpo.suggestions] == pytest.approx(
            [probabilidade for _, probabilidade in esperado], abs=1e-9
        )
        versoes.add(corpo.model_version)
    assert len(versoes) == 2


def test_com_trained_so_a_rota_do_paciente_da_clinica_com_artefato_deixa_a_regra(
    subir: Subir, diretorio_de_modelos: Path
) -> None:
    valores_sem_modelo = valores(
        idade=25.0, historico={PROC_A: (DIAS_DESDE_O_ULTIMO, 1.0), PROC_B: (60.0, 1.0)}
    )
    fonte = FonteDoPacienteFalsa(
        {
            CLINICA_SEM_MODELO: snapshot_de(CLINICA_SEM_MODELO, valores_sem_modelo),
            CLINICA_A: snapshot_de(CLINICA_A, VALORES_DA_PACIENTE_A),
        },
        {
            (CLINICA_SEM_MODELO, PROC_A, FAIXA): agregado(
                CLINICA_SEM_MODELO,
                PROC_A,
                FAIXA,
                [transicao(PROC_B, 25), transicao(PROC_C, 30)],
                cohort_size=50,
            ),
            (CLINICA_SEM_MODELO, PROC_A, None): agregado(
                CLINICA_SEM_MODELO, PROC_A, None, [transicao(PROC_E, 100)], cohort_size=200
            ),
            (CLINICA_A, PROC_A, FAIXA): agregado(
                CLINICA_A,
                PROC_A,
                FAIXA,
                [transicao(PROC_B, 25), transicao(PROC_C, 30)],
                cohort_size=50,
            ),
        },
    )

    with TestClient(
        subir(modelo="trained", diretorio=diretorio_de_modelos, fonte=fonte)
    ) as cliente:
        paciente_sem_modelo = do_paciente(cliente, CLINICA_SEM_MODELO)
        faixa_com_modelo = da_faixa(cliente, CLINICA_A)
        paciente_com_modelo = do_paciente(cliente, CLINICA_A)
    with TestClient(subir(modelo="rule", diretorio=diretorio_de_modelos, fonte=fonte)) as cliente:
        paciente_sem_modelo_na_regra = do_paciente(cliente, CLINICA_SEM_MODELO)
        faixa_na_regra = da_faixa(cliente, CLINICA_A)

    assert paciente_sem_modelo.status_code == 200
    assert paciente_sem_modelo.json()["model_version"] == REGRA
    assert paciente_sem_modelo.json()["suggestions"]
    assert paciente_sem_modelo.json() == paciente_sem_modelo_na_regra.json()
    assert faixa_com_modelo.status_code == 200
    assert faixa_com_modelo.json()["model_version"] == REGRA
    assert faixa_com_modelo.json() == faixa_na_regra.json()
    assert paciente_com_modelo.json()["model_version"].startswith(PREFIXO_DO_TREINADO)


@pytest.mark.parametrize("estado_do_diretorio", ["inexistente", "artefato_corrompido"])
def test_no_padrao_rule_o_diretorio_de_modelos_nao_e_lido_e_a_rota_serve_a_regra(
    subir: Subir, diretorio_de_modelos: Path, tmp_path: Path, estado_do_diretorio: str
) -> None:
    diretorio = tmp_path / "nao-existe"
    if estado_do_diretorio == "artefato_corrompido":
        diretorio = diretorio_de_modelos
        with (diretorio / CLINICA_A / "model.joblib").open("ab") as arquivo:
            arquivo.write(b"corrompido")
    fonte = FonteDoPacienteFalsa(
        {CLINICA_A: snapshot_de(CLINICA_A, VALORES_DA_PACIENTE_A)},
        {
            (CLINICA_A, PROC_A, FAIXA): agregado(
                CLINICA_A, PROC_A, FAIXA, [transicao(PROC_B, 25)], cohort_size=50
            )
        },
    )
    app = subir(modelo=None, diretorio=diretorio, fonte=fonte)

    assert get_settings().next_procedure_served_model == "rule"
    with TestClient(app) as cliente:
        resposta = do_paciente(cliente, CLINICA_A)

    assert resposta.status_code == 200
    assert resposta.json()["model_version"] == REGRA


def test_com_trained_arquivo_partial_e_ignorado_na_subida(
    subir: Subir, diretorio_de_modelos: Path
) -> None:
    (diretorio_de_modelos / CLINICA_A / "model.joblib.partial").write_bytes(
        b"gravacao interrompida"
    )
    (diretorio_de_modelos / CLINICA_A / "manifest.json.partial").write_text("{")
    interrompida = diretorio_de_modelos / CLINICA_SEM_MODELO
    interrompida.mkdir()
    (interrompida / "model.joblib.partial").write_bytes(b"gravacao interrompida")
    (interrompida / "manifest.json.partial").write_text("{")
    fonte = FonteDoPacienteFalsa(
        {
            CLINICA_A: snapshot_de(CLINICA_A, VALORES_DA_PACIENTE_A),
            CLINICA_SEM_MODELO: snapshot_de(CLINICA_SEM_MODELO, VALORES_DA_PACIENTE_A),
        }
    )

    with TestClient(
        subir(modelo="trained", diretorio=diretorio_de_modelos, fonte=fonte)
    ) as cliente:
        com_modelo = do_paciente(cliente, CLINICA_A)
        so_com_partial = do_paciente(cliente, CLINICA_SEM_MODELO)

    assert (
        com_modelo.json()["model_version"]
        == manifest_de(diretorio_de_modelos, CLINICA_A)["model_version"]
    )
    assert so_com_partial.status_code == 200
    assert so_com_partial.json()["model_version"] == REGRA


def test_com_trained_so_sai_par_divulgavel_na_ordem_do_modelo_com_os_campos_do_agregado(
    subir: Subir, diretorio_de_modelos: Path
) -> None:
    ordem = ordem_do_modelo(diretorio_de_modelos, CLINICA_A, VALORES_DA_PACIENTE_A)
    probabilidade = dict(ordem)
    sem_par, na_faixa, so_no_geral, na_faixa_mais_popular = (item for item, _ in ordem[:4])
    fonte = FonteDoPacienteFalsa(
        {CLINICA_A: snapshot_de(CLINICA_A, VALORES_DA_PACIENTE_A)},
        {
            (CLINICA_A, PROC_A, FAIXA): agregado(
                CLINICA_A,
                PROC_A,
                FAIXA,
                [
                    transicao(sem_par, 5),
                    transicao(na_faixa, 12, nome="Nome na faixa", dias=(20.0, 40.0, 60.0)),
                    transicao(na_faixa_mais_popular, 40, nome="Outro na faixa"),
                ],
                cohort_size=50,
            ),
            (CLINICA_A, PROC_A, None): agregado(
                CLINICA_A,
                PROC_A,
                None,
                [
                    transicao(sem_par, 5),
                    transicao(so_no_geral, 30, nome="Nome no geral", dias=(30.0, 50.0, 70.0)),
                    transicao(na_faixa_mais_popular, 90, nome="Outro no geral"),
                ],
                cohort_size=200,
            ),
        },
    )
    retornos = manifest_de(diretorio_de_modelos, CLINICA_A)["training_units"]

    with TestClient(
        subir(modelo="trained", diretorio=diretorio_de_modelos, fonte=fonte)
    ) as cliente:
        resposta = do_paciente(cliente, CLINICA_A)

    assert resposta.status_code == 200
    sugestoes = PatientNextProcedure.model_validate(resposta.json()).suggestions
    assert [(item.procedure_id, item.age_band) for item in sugestoes] == [
        (na_faixa, FAIXA),
        (so_no_geral, None),
        (na_faixa_mais_popular, FAIXA),
    ]
    assert [item.confidence for item in sugestoes] == pytest.approx(
        [probabilidade[item.procedure_id] for item in sugestoes], abs=1e-9
    )
    assert all(item.lift is None for item in sugestoes)
    assert all(
        item.evidence.summary.startswith(f"Modelo treinado com {retornos} retornos desta clínica;")
        for item in sugestoes
    )
    primeira, segunda, _ = sugestoes
    assert primeira.procedure_name == "Nome na faixa"
    assert (primeira.expected_from, primeira.expected_on, primeira.expected_to) == (
        ULTIMO_DIA + timedelta(days=20),
        ULTIMO_DIA + timedelta(days=40),
        ULTIMO_DIA + timedelta(days=60),
    )
    assert segunda.procedure_name == "Nome no geral"
    assert (segunda.expected_from, segunda.expected_on, segunda.expected_to) == (
        ULTIMO_DIA + timedelta(days=30),
        ULTIMO_DIA + timedelta(days=50),
        ULTIMO_DIA + timedelta(days=70),
    )


def test_com_trained_feature_version_diferente_da_do_manifest_e_divergencia_de_identidade(
    subir: Subir, diretorio_de_modelos: Path
) -> None:
    fonte = FonteDoPacienteFalsa(
        {
            CLINICA_A: snapshot_de(CLINICA_A, VALORES_DA_PACIENTE_A, feature_version="v4"),
            CLINICA_B: snapshot_de(CLINICA_B, VALORES_DA_PACIENTE_B, client_id="outra-cliente"),
        }
    )

    with TestClient(
        subir(modelo="trained", diretorio=diretorio_de_modelos, fonte=fonte)
    ) as cliente:
        versao_divergente = do_paciente(cliente, CLINICA_A)
        identidade_divergente = do_paciente(cliente, CLINICA_B)

    assert identidade_divergente.status_code == 502
    assert versao_divergente.status_code == 502
    assert versao_divergente.json() == identidade_divergente.json()


def test_com_trained_historico_alem_do_ultimo_procedimento_nao_muda_a_resposta(
    subir: Subir, diretorio_de_modelos: Path
) -> None:
    outro_historico = valores(
        idade=25.0,
        historico={
            PROC_A: (DIAS_DESDE_O_ULTIMO, 9.0),
            PROC_B: (40.0, 6.0),
            PROC_C: (300.0, 1.0),
        },
        atendimentos=30.0,
        distintos=3.0,
    )
    agregados: dict[Chave, ProcedureSequenceSnapshot] = {
        (CLINICA_A, PROC_A, None): agregado(
            CLINICA_A,
            PROC_A,
            None,
            [
                transicao(procedimento, 30)
                for procedimento in manifest_de(diretorio_de_modelos, CLINICA_A)["catalog"]
            ],
            cohort_size=200,
        )
    }
    respostas = []
    for values in (VALORES_DA_PACIENTE_A, outro_historico):
        fonte = FonteDoPacienteFalsa({CLINICA_A: snapshot_de(CLINICA_A, values)}, agregados)
        with TestClient(
            subir(modelo="trained", diretorio=diretorio_de_modelos, fonte=fonte)
        ) as cliente:
            respostas.append(do_paciente(cliente, CLINICA_A))

    assert [resposta.status_code for resposta in respostas] == [200, 200]
    primeira, segunda = (resposta.json() for resposta in respostas)
    assert primeira["model_version"].startswith(PREFIXO_DO_TREINADO)
    assert len(primeira["suggestions"]) == 3
    assert segunda["suggestions"] == primeira["suggestions"]
