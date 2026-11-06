import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOWS = RAIZ / ".github" / "workflows"
IMAGEM = "ghcr.io/gabrielkaring/luxclin-ml-service"
CONDICAO_DA_PONTA = "steps.tip.outputs.current == 'true'"


def _carrega(caminho: Path) -> dict[str, Any]:
    dados: dict[str, Any] = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    return dados


def _gatilhos(workflow: dict[Any, Any]) -> dict[str, Any]:
    gatilhos: dict[str, Any] = workflow.get("on") or workflow[True]
    return gatilhos


@pytest.fixture(scope="module")
def deploy() -> dict[str, Any]:
    return _carrega(WORKFLOWS / "deploy.yml")


@pytest.fixture(scope="module")
def job(deploy: dict[str, Any]) -> dict[str, Any]:
    job_de_deploy: dict[str, Any] = deploy["jobs"]["deploy"]
    return job_de_deploy


@pytest.fixture(scope="module")
def passos(job: dict[str, Any]) -> list[dict[str, Any]]:
    lista: list[dict[str, Any]] = job["steps"]
    return lista


def _passo_que_roda(passos: list[dict[str, Any]], trecho: str) -> dict[str, Any]:
    encontrados = [p for p in passos if trecho in p.get("run", "")]
    assert len(encontrados) == 1, trecho
    return encontrados[0]


def _parser_do_filtro_da_guarda(passos: list[dict[str, Any]]) -> str:
    guarda = next(p for p in passos if p.get("id") == "tip")
    achado = re.search(r"python3 -I -c '(.*?)'\)", guarda["run"], re.DOTALL)
    assert achado is not None
    return achado.group(1)


def _roda_o_parser_da_guarda(
    passos: list[dict[str, Any]], ci: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-c", _parser_do_filtro_da_guarda(passos)],
        input=ci,
        capture_output=True,
        text=True,
        check=False,
    )


def test_publica_so_o_commit_da_main_que_passou_no_ci_disparado_por_push(
    deploy: dict[str, Any], job: dict[str, Any]
) -> None:
    nome_do_ci = _carrega(WORKFLOWS / "ci.yml")["name"]
    gatilho = _gatilhos(deploy)

    assert gatilho == {
        "workflow_run": {
            "workflows": [nome_do_ci],
            "types": ["completed"],
            "branches": ["main"],
        }
    }
    assert "github.event.workflow_run.conclusion == 'success'" in job["if"]
    assert "github.event.workflow_run.event == 'push'" in job["if"]
    assert "||" not in job["if"]
    assert deploy["concurrency"] == {"group": "deploy-production", "cancel-in-progress": False}


def test_nao_publica_commit_que_veio_de_fork(job: dict[str, Any]) -> None:
    assert "github.event.workflow_run.head_repository.full_name == github.repository" in job["if"]


def test_todo_passo_roda_em_bash_com_pipefail(
    job: dict[str, Any], passos: list[dict[str, Any]]
) -> None:
    assert job["defaults"]["run"]["shell"] == "bash"
    assert [p for p in passos if "shell" in p and p["shell"] != "bash"] == []


def test_so_publica_depois_da_guarda_e_quando_ela_confirma_a_ponta_com_a_chave_sempre_removida(
    passos: list[dict[str, Any]],
) -> None:
    indice_da_guarda = next(i for i, p in enumerate(passos) if p.get("id") == "tip")
    antes, depois = passos[:indice_da_guarda], passos[indice_da_guarda + 1 :]

    assert [p.get("uses", "").split("@")[0] for p in antes] == ["actions/checkout"]
    limpeza = [p for p in depois if p.get("if") == "always()"]
    assert len(limpeza) == 1
    assert 'rm -rf "$RUNNER_TEMP/ssh-deploy"' in limpeza[0]["run"]
    assert [p for p in depois if p not in limpeza and p.get("if") != CONDICAO_DA_PONTA] == []


def test_constroi_o_commit_que_passou_no_ci_e_publica_com_a_tag_dele_sem_latest(
    deploy: dict[str, Any], passos: list[dict[str, Any]]
) -> None:
    checkout = next(p for p in passos if p.get("uses", "").startswith("actions/checkout"))
    build = next(p for p in passos if p.get("uses", "").startswith("docker/build-push-action"))
    tags = build["with"]["tags"]

    assert checkout.get("with", {}).get("ref") in {
        "${{ env.SHA }}",
        "${{ github.event.workflow_run.head_sha }}",
    }
    assert deploy["env"]["IMAGE"] == IMAGEM
    assert deploy["env"]["SHA"] == "${{ github.event.workflow_run.head_sha }}"
    assert tags == "${{ env.IMAGE }}:${{ env.SHA }}"
    assert build["with"]["push"] is True
    assert build["with"]["platforms"] == "linux/amd64"


def test_nenhum_run_interpola_expressao_do_github_no_shell(passos: list[dict[str, Any]]) -> None:
    assert [p.get("name", p.get("id")) for p in passos if "${{" in p.get("run", "")] == []


def test_grava_o_ml_env_do_secret_e_so_depois_publica_o_servico_ml_com_o_sha(
    passos: list[dict[str, Any]],
) -> None:
    grava_env = _passo_que_roda(passos, "/deploy/write-env.sh' ml.env")
    publica = _passo_que_roda(passos, "/deploy/deploy.sh' ml '$SHA'")

    assert grava_env["env"]["ML_ENV"] == "${{ secrets.ML_ENV }}"
    assert re.search(r"printf '%s\\n' \"\$ML_ENV\"\s*\|\s*ssh ", grava_env["run"])
    assert passos.index(grava_env) < passos.index(publica)


@pytest.mark.parametrize(
    ("ci", "saida_esperada"),
    [
        pytest.param(
            "on:\n  push:\n    paths-ignore: ['**/*.md', 'docs/**']\n",
            ".\n:(exclude,glob)**/*.md\n:(exclude,glob)docs/**\n",
            id="paths-ignore-em-lista",
        ),
        pytest.param("on:\n  push:\n    paths-ignore: '*.md'\n", None, id="paths-ignore-escalar"),
        pytest.param(
            "on:\n  push:\n    paths-ignore:\n      md: x\n", None, id="paths-ignore-mapa"
        ),
        pytest.param("on:\n  push:\n    paths: ['app/**']\n", None, id="paths-no-lugar-de-ignore"),
    ],
)
def test_guarda_le_o_filtro_do_push_do_ci_ou_fica_vermelha_quando_nao_sabe_le_lo(
    passos: list[dict[str, Any]], ci: str, saida_esperada: str | None
) -> None:
    resultado = _roda_o_parser_da_guarda(passos, ci)

    if saida_esperada is None:
        assert resultado.returncode != 0
        assert resultado.stdout == ""
    else:
        assert resultado.returncode == 0, resultado.stderr
        assert resultado.stdout == saida_esperada


def test_guarda_sabe_ler_o_filtro_do_push_do_ci_yml_do_repositorio(
    passos: list[dict[str, Any]],
) -> None:
    resultado = _roda_o_parser_da_guarda(passos, (WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))

    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout.splitlines()[:1] == ["."]


def test_imagem_final_parte_de_base_fixada_por_digest_e_roda_sem_root_e_sem_poetry_na_8001() -> (
    None
):
    linhas = (RAIZ / "Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ").splitlines()
    instrucoes = [
        linha.strip() for linha in linhas if linha.strip() and not linha.lstrip().startswith("#")
    ]
    indice_do_primeiro_from = next(i for i, x in enumerate(instrucoes) if x.startswith("FROM "))
    args_globais = dict(
        re.findall(r"^ARG (\w+)=(\S+)$", "\n".join(instrucoes[:indice_do_primeiro_from]), re.M)
    )

    def resolve(texto: str) -> str:
        return re.sub(r"\$\{(\w+)\}", lambda m: args_globais.get(m.group(1), m.group(0)), texto)

    froms = [resolve(x) for x in instrucoes if x.startswith("FROM ")]
    indice_do_ultimo_from = max(i for i, x in enumerate(instrucoes) if x.startswith("FROM "))
    final = instrucoes[indice_do_ultimo_from + 1 :]
    texto_final = "\n".join(final)
    usuario = [x.split()[1] for x in final if x.startswith("USER ")]

    assert froms
    assert all(re.search(r"@sha256:[0-9a-f]{64}\b", x) for x in froms), froms
    assert "org.opencontainers.image.base.name=" in texto_final
    assert "org.opencontainers.image.base.digest=" in texto_final
    assert [
        x for x in final if x.startswith("RUN ") and ("poetry" in x or "pip install" in x)
    ] == []
    assert "EXPOSE 8001" in final
    assert usuario and usuario[-1] not in {"root", "0"} and not usuario[-1].startswith("0:")
    assert re.search(r"HEALTHCHECK .*localhost:8001/health", texto_final)


ROTA_DAS_VERSOES = "/users/gabrielkaring/packages/container/luxclin-ml-service/versions"

DUBLE_DO_GH = r"""#!/usr/bin/env bash
# Dublê do gh: "api --paginate <versões>?per_page=100 --jq <programa>" lê as páginas de
# $FAKE_DIR/pages e "api --method DELETE <versões>/<id>" apaga uma versão. Limites: não confere
# token nem escopo, e o --jq só reproduz o programa que o passo usa hoje, página a página como o
# gh; outro programa sai com 64.
set -euo pipefail
[[ $1 == api ]] || exit 64
shift
if [[ $1 == --method ]]; then
    [[ $2 == DELETE && ${3%/*} == "$FAKE_VERSIONS_API" ]] \
        || { echo 'HTTP 404: Not Found' >&2; exit 1; }
    grep -qx "${3##*/}" "$FAKE_DIR/ids" || { echo 'HTTP 404: Not Found' >&2; exit 1; }
    echo "${3##*/}" >> "$FAKE_DIR/deleted"
    exit 0
fi
[[ $1 == --paginate && $2 == "$FAKE_VERSIONS_API?per_page=100" && $3 == --jq ]] \
    || { echo 'HTTP 404: Not Found' >&2; exit 1; }
[[ -z ${FAKE_LIST_FAIL:-} ]] || { echo 'HTTP 401: Bad credentials' >&2; exit 1; }
programa='.[] | [.created_at, .id, .name, (.metadata.container.tags | join(","))] | @tsv'
[[ $4 == "$programa" ]] || exit 64
for page in "$FAKE_DIR"/pages/*.json; do
    python3 -c 'import json, sys
for v in json.load(open(sys.argv[1])):
    tags = ",".join(v["metadata"]["container"]["tags"])
    print("\t".join([v["created_at"], str(v["id"]), v["name"], tags]))' "$page"
done
"""

DUBLE_DO_DOCKER = r"""#!/usr/bin/env bash
# Dublê do docker: só "buildx imagetools inspect --raw <imagem>@<digest>", com o manifesto de
# $FAKE_DIR/manifests/<digest>.json; digest sem manifesto falha como o registry.
# Limite: não autentica.
set -euo pipefail
[[ "$1 $2 $3 $4" == 'buildx imagetools inspect --raw' && ${5%@*} == "$FAKE_IMAGE" ]] || exit 64
[[ -z ${FAKE_INSPECT_FAIL:-} ]] || { echo 'ERROR: unexpected status 401' >&2; exit 1; }
[[ -f $FAKE_DIR/manifests/${5#*@}.json ]] || { echo "ERROR: ${5}: not found" >&2; exit 1; }
cat "$FAKE_DIR/manifests/${5#*@}.json"
"""


def _limpeza_do_ghcr(passos: list[dict[str, Any]]) -> dict[str, Any]:
    return _passo_que_roda(passos, "imagetools inspect")


def _publica_no_registry(fake: Path, deploys: int) -> dict[int, str]:
    versoes: list[dict[str, Any]] = []

    def versao(digest: str, tags: list[str], criada_em: str) -> None:
        versoes.append(
            {
                "id": 5001 + len(versoes),
                "name": digest,
                "created_at": criada_em,
                "metadata": {"package_type": "container", "container": {"tags": tags}},
            }
        )

    versao("sha256:orfao", [], "2026-09-01T00:00:00Z")
    for deploy in range(1, deploys + 1):
        n = f"{deploy:02d}"
        criada_em = f"2026-10-{n}T12:00:00Z"
        versao(f"sha256:img{n}", [], criada_em)
        versao(f"sha256:att{n}", [], criada_em)
        versao(f"sha256:idx{n}", [f"sha{n}"], criada_em)
        indice = {
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [{"digest": f"sha256:img{n}"}, {"digest": f"sha256:att{n}"}],
        }
        (fake / "manifests" / f"sha256:idx{n}.json").write_text(json.dumps(indice))

    mais_novas_primeiro = versoes[::-1]
    for pagina, inicio in enumerate(range(0, len(mais_novas_primeiro), 16)):
        trecho = mais_novas_primeiro[inicio : inicio + 16]
        (fake / "pages" / f"{pagina}.json").write_text(json.dumps(trecho))
    (fake / "ids").write_text("".join(f"{v['id']}\n" for v in versoes))
    return {v["id"]: v["name"] for v in versoes}


@pytest.fixture
def registry(tmp_path: Path) -> Path:
    for pasta in ("bin", "pages", "manifests"):
        (tmp_path / pasta).mkdir()
    for nome, conteudo in (("gh", DUBLE_DO_GH), ("docker", DUBLE_DO_DOCKER)):
        executavel = tmp_path / "bin" / nome
        executavel.write_text(conteudo)
        executavel.chmod(0o755)
    return tmp_path


def _roda_a_limpeza(
    passos: list[dict[str, Any]],
    deploy: dict[str, Any],
    fake: Path,
    sha: str,
    extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    passo = _limpeza_do_ghcr(passos)
    script = fake / "limpeza.sh"
    script.write_text(passo["run"])
    ambiente = {
        "PATH": f"{fake / 'bin'}:{os.environ['PATH']}",
        "IMAGE": deploy["env"]["IMAGE"],
        "SHA": sha,
        "KEEP": str(passo["env"]["KEEP"]),
        "GH_TOKEN": "token-do-teste",
        "FAKE_DIR": str(fake),
        "FAKE_IMAGE": IMAGEM,
        "FAKE_VERSIONS_API": ROTA_DAS_VERSOES,
        **(extra or {}),
    }
    return subprocess.run(  # noqa: S603
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", str(script)],  # noqa: S607
        env=ambiente,
        capture_output=True,
        text=True,
        check=False,
    )


def _apagadas(fake: Path, digests_por_id: dict[int, str]) -> list[str]:
    registro = fake / "deleted"
    if not registro.exists():
        return []
    return sorted(digests_por_id[int(i)] for i in registro.read_text().split())


def test_limpeza_do_ghcr_roda_logo_depois_da_publicacao_com_o_token_do_workflow_e_mantem_ao_menos_duas_tags(  # noqa: E501
    deploy: dict[str, Any], passos: list[dict[str, Any]]
) -> None:
    limpeza = _limpeza_do_ghcr(passos)
    publica = _passo_que_roda(passos, "/deploy/deploy.sh' ml '$SHA'")
    remove_a_chave = _passo_que_roda(passos, 'rm -rf "$RUNNER_TEMP/ssh-deploy"')

    assert passos.index(limpeza) == passos.index(publica) + 1
    assert passos.index(limpeza) < passos.index(remove_a_chave)
    assert limpeza["if"] == CONDICAO_DA_PONTA
    assert limpeza["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"  # noqa: S105
    assert int(limpeza["env"]["KEEP"]) >= 2
    assert deploy["permissions"] == {"contents": "read", "packages": "write"}


def test_limpeza_do_ghcr_mantem_as_10_tags_mais_novas_com_imagem_e_atestacao_e_apaga_o_resto_inclusive_orfao(  # noqa: E501
    deploy: dict[str, Any], passos: list[dict[str, Any]], registry: Path
) -> None:
    digests_por_id = _publica_no_registry(registry, 13)

    resultado = _roda_a_limpeza(passos, deploy, registry, "sha13")

    assert resultado.returncode == 0, resultado.stderr
    assert _apagadas(registry, digests_por_id) == [
        "sha256:att01",
        "sha256:att02",
        "sha256:att03",
        "sha256:idx01",
        "sha256:idx02",
        "sha256:idx03",
        "sha256:img01",
        "sha256:img02",
        "sha256:img03",
        "sha256:orfao",
    ]


@pytest.mark.parametrize(
    ("sha", "extra", "motivo"),
    [
        pytest.param("sha02", {}, "::error", id="sha-publicado-fora-das-10-mais-novas"),
        pytest.param("sha99", {}, "::error", id="sha-publicado-ausente-do-registry"),
        pytest.param(
            "sha13", {"FAKE_LIST_FAIL": "1"}, "HTTP 401: Bad credentials", id="listagem-recusada"
        ),
        pytest.param(
            "sha13",
            {"FAKE_INSPECT_FAIL": "1"},
            "ERROR: unexpected status 401",
            id="inspect-de-um-indice-recusado",
        ),
    ],
)
def test_limpeza_do_ghcr_fica_vermelha_sem_apagar_nada(
    deploy: dict[str, Any],
    passos: list[dict[str, Any]],
    registry: Path,
    sha: str,
    extra: dict[str, str],
    motivo: str,
) -> None:
    _publica_no_registry(registry, 13)

    resultado = _roda_a_limpeza(passos, deploy, registry, sha, extra)

    assert resultado.returncode != 0
    assert motivo in resultado.stdout + resultado.stderr
    assert not (registry / "deleted").exists()
