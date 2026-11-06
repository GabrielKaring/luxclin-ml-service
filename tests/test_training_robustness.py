import errno
import io
from datetime import date
from pathlib import Path
from typing import Any

import joblib
import pytest

from app.core.config import Settings
from app.gateways.feature_store import FeatureStoreRateLimitedError, FeatureStoreUnavailableError
from app.models.next_procedure import ProcedureSequenceSnapshot
from app.training import EXIT_ABORTED, EXIT_NOT_CONVERGED, EXIT_OK, EXIT_USAGE, run
from app.training.train import HYPERPARAMETERS
from tests.test_evaluation_rate_limit import SonoFalso
from tests.test_next_procedure_evaluation import FonteDeAvaliacaoFalsa
from tests.test_training_cli import (
    PISO,
    PROCEDIMENTOS_B,
    argumentos,
    arquivos_gravados,
    dados_com_soma,
    dados_da_clinica,
    fabrica_de,
    fonte_de,
    sha256_do_modelo,
    treinar,
)
from tests.test_training_dataset import CLINICA_A, CLINICA_B

CLINICA_C = "clinica-c"
MENSAGEM_DA_FONTE = "corpo-devolvido-pela-fonte-que-nao-pode-ir-para-o-log"


class FonteQueFalhaNasSequenciasDeUmaClinica:
    """Repassa à fonte falsa, mas as buscas de sequência da clínica indicada levantam o erro.

    Com `vezes`, só as primeiras buscas falham, como um 429 que passa depois do Retry-After.
    """

    def __init__(
        self,
        fonte: FonteDeAvaliacaoFalsa,
        *,
        tenant_id: str,
        erro: Exception,
        vezes: int | None = None,
    ) -> None:
        self.fonte = fonte
        self._tenant_id = tenant_id
        self._erro = erro
        self._vezes = vezes
        self.falhas = 0

    async def fetch_age_band_propensity(self, **kwargs: Any) -> Any:
        return await self.fonte.fetch_age_band_propensity(**kwargs)

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        if tenant_id == self._tenant_id and (self._vezes is None or self.falhas < self._vezes):
            self.falhas += 1
            raise self._erro
        return await self.fonte.fetch_procedure_sequences(
            tenant_id=tenant_id,
            procedure_id=procedure_id,
            age_band=age_band,
            feature_date=feature_date,
        )


def executar(argv: list[str], fonte: Any, *, sono: SonoFalso | None = None) -> tuple[int, str]:
    erro = io.StringIO()
    codigo = run(
        argv,
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=io.StringIO(),
        stderr=erro,
        sleep=sono if sono is not None else SonoFalso(),
    )
    return codigo, erro.getvalue()


def test_clinica_que_falha_nao_grava_nada_nao_interrompe_as_outras_e_o_cli_sai_com_o_primeiro_erro(
    tmp_path: Path,
) -> None:
    fonte = FonteQueFalhaNasSequenciasDeUmaClinica(
        fonte_de(
            dados_da_clinica(CLINICA_A),
            dados_da_clinica(CLINICA_B, PROCEDIMENTOS_B),
            dados_com_soma(CLINICA_C, PISO - 1),
        ),
        tenant_id=CLINICA_A,
        erro=FeatureStoreUnavailableError(MENSAGEM_DA_FONTE),
    )

    codigo, erro = executar(argumentos(CLINICA_A, CLINICA_B, CLINICA_C, saida=tmp_path), fonte)

    assert codigo == EXIT_ABORTED
    assert arquivos_gravados(tmp_path) == [
        Path(CLINICA_B, "manifest.json"),
        Path(CLINICA_B, "model.joblib"),
    ]
    assert CLINICA_A in erro
    assert CLINICA_C in erro
    assert MENSAGEM_DA_FONTE not in erro


def test_ajuste_que_nao_converge_sai_com_codigo_proprio_e_nao_grava_artefato(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(HYPERPARAMETERS, "max_iter", 1)

    codigo = treinar(fonte_de(dados_da_clinica(CLINICA_A)), tmp_path, CLINICA_A)

    assert codigo == EXIT_NOT_CONVERGED
    assert arquivos_gravados(tmp_path) == []


def conteudo_de(diretorio: Path) -> dict[Path, bytes]:
    return {
        caminho.relative_to(diretorio): caminho.read_bytes()
        for caminho in diretorio.rglob("*")
        if caminho.is_file()
    }


@pytest.mark.parametrize(
    "arquivos_antigos",
    [{}, {"model.joblib": b"modelo-antigo", "manifest.json": b'{"model_version": "antigo"}'}],
    ids=["diretorio_vazio", "artefato_anterior"],
)
def test_clinica_com_diretorio_ja_existente_sai_com_uso_sem_pedir_dado_e_sem_tocar_no_que_ha_la(
    arquivos_antigos: dict[str, bytes], tmp_path: Path
) -> None:
    ocupado = tmp_path / CLINICA_A
    ocupado.mkdir()
    for nome, conteudo in arquivos_antigos.items():
        (ocupado / nome).write_bytes(conteudo)
    antes = conteudo_de(ocupado)
    fonte = fonte_de(dados_da_clinica(CLINICA_A), dados_da_clinica(CLINICA_B, PROCEDIMENTOS_B))

    codigo, erro = executar(argumentos(CLINICA_A, CLINICA_B, saida=tmp_path), fonte)

    assert codigo == EXIT_USAGE
    assert [chamada for chamada in fonte.chamadas_propensao if chamada[0] == CLINICA_A] == []
    assert [chamada for chamada in fonte.chamadas_sequencias if chamada[0] == CLINICA_A] == []
    assert conteudo_de(ocupado) == antes
    assert sorted(conteudo_de(tmp_path / CLINICA_B)) == [
        Path("manifest.json"),
        Path("model.joblib"),
    ]
    assert CLINICA_A in erro


class FonteQueVeOutroTreinoOcuparODiretorio:
    """Repassa à fonte falsa, e na primeira busca da clínica outro processo cria o diretório dela.

    Reproduz a corrida entre a checagem de que o diretório não existe e a criação dele: o outro
    processo grava o artefato dele enquanto este ainda lê os agregados.
    """

    def __init__(self, fonte: FonteDeAvaliacaoFalsa, *, ocupado: Path) -> None:
        self.fonte = fonte
        self._ocupado = ocupado

    async def fetch_age_band_propensity(self, **kwargs: Any) -> Any:
        if not self._ocupado.exists():
            self._ocupado.mkdir()
            (self._ocupado / "model.joblib").write_bytes(b"modelo-do-outro-processo")
        return await self.fonte.fetch_age_band_propensity(**kwargs)

    async def fetch_procedure_sequences(self, **kwargs: Any) -> Any:
        return await self.fonte.fetch_procedure_sequences(**kwargs)


def test_diretorio_criado_por_outro_treino_na_corrida_sai_com_uso_sem_apagar_o_artefato_dele(
    tmp_path: Path,
) -> None:
    ocupado = tmp_path / CLINICA_A
    fonte = FonteQueVeOutroTreinoOcuparODiretorio(
        fonte_de(dados_da_clinica(CLINICA_A)), ocupado=ocupado
    )

    codigo, erro = executar(argumentos(CLINICA_A, saida=tmp_path), fonte)

    assert codigo == EXIT_USAGE
    assert conteudo_de(ocupado) == {Path("model.joblib"): b"modelo-do-outro-processo"}
    ultima = erro.rstrip("\n").splitlines()[-1]
    assert CLINICA_A in ultima
    assert "o diretório de saída da clínica já existe" in ultima
    assert "--out" in ultima
    assert "a gravação do artefato falhou" not in ultima
    assert "Traceback" not in erro


def test_429_transitorio_e_repetido_depois_do_retry_after_e_grava_o_mesmo_artefato(
    tmp_path: Path,
) -> None:
    limpa, limitada = tmp_path / "limpa", tmp_path / "limitada"
    assert treinar(fonte_de(dados_da_clinica(CLINICA_A)), limpa, CLINICA_A) == EXIT_OK
    fonte = FonteQueFalhaNasSequenciasDeUmaClinica(
        fonte_de(dados_da_clinica(CLINICA_A)),
        tenant_id=CLINICA_A,
        erro=FeatureStoreRateLimitedError(retry_after_seconds=11),
        vezes=1,
    )
    sono = SonoFalso()

    codigo, _ = executar(argumentos(CLINICA_A, saida=limitada), fonte, sono=sono)

    assert codigo == EXIT_OK
    assert fonte.falhas == 1
    assert sono.esperas == [11]
    assert sha256_do_modelo(limitada, CLINICA_A) == sha256_do_modelo(limpa, CLINICA_A)


@pytest.mark.parametrize(
    ("retry_after", "novas_tentativas", "esperas", "redacao"),
    [
        (None, 2, [60, 60], "429"),
        (301, 2, [], "teto de 300 s"),
    ],
    ids=["tentativas_esgotadas", "retry_after_acima_do_teto"],
)
def test_429_persistente_deixa_a_clinica_sem_artefato_com_mensagem_de_limite_de_taxa(
    retry_after: int | None,
    novas_tentativas: int,
    esperas: list[int],
    redacao: str,
    tmp_path: Path,
) -> None:
    fonte = FonteDeAvaliacaoFalsa(
        erro_propensao=FeatureStoreRateLimitedError(retry_after_seconds=retry_after)
    )
    sono = SonoFalso()
    argv = [
        *argumentos(CLINICA_A, saida=tmp_path),
        *("--rate-limit-retries", str(novas_tentativas)),
    ]

    codigo, erro = executar(argv, fonte, sono=sono)

    assert codigo == EXIT_ABORTED
    assert arquivos_gravados(tmp_path) == []
    assert sono.esperas == esperas
    assert len(fonte.chamadas_propensao) == 1 + len(esperas)
    assert "Traceback" not in erro
    ultima = erro.rstrip("\n").splitlines()[-1]
    assert CLINICA_A in ultima
    assert "limite de taxa" in ultima
    assert redacao in ultima
    assert "a feature store falhou" not in ultima


def test_gravacao_que_falha_no_meio_nao_deixa_resto_da_clinica_e_as_outras_seguem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dump_real = joblib.dump
    falhou: list[Path] = []

    def dump_que_enche_o_disco_na_primeira_vez(valor: Any, destino: Path) -> Any:
        if falhou:
            return dump_real(valor, destino)
        falhou.append(destino)
        Path(destino).write_bytes(b"metade-do-modelo")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("app.training.artifact.joblib.dump", dump_que_enche_o_disco_na_primeira_vez)
    fonte = fonte_de(dados_da_clinica(CLINICA_A), dados_da_clinica(CLINICA_B, PROCEDIMENTOS_B))

    codigo, erro = executar(argumentos(CLINICA_A, CLINICA_B, saida=tmp_path), fonte)

    assert codigo == EXIT_ABORTED
    assert falhou
    assert sorted(caminho.relative_to(tmp_path) for caminho in tmp_path.rglob("*")) == [
        Path(CLINICA_B),
        Path(CLINICA_B, "manifest.json"),
        Path(CLINICA_B, "model.joblib"),
    ]
    assert CLINICA_A in erro
    assert "Traceback" not in erro
