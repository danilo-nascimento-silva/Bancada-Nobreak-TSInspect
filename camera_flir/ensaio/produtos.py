"""
Perfis por produto: regioes (ROIs) e criterios termicos de cada placa.

Cada produto e um arquivo produtos/<identificador>.json no formato das receitas
(ver receita.py). Os tempos das etapas nao fazem parte do perfil: vem do painel,
a cada ensaio. O identificador sai do nome do produto, que e a chave: salvar de
novo com o mesmo nome atualiza o perfil.
"""
import json
import os
import re

from . import receita as rc

NOME_MAX = 60
ROIS_MAX = 20
CRITERIOS_MAX = 60
NOME_ROI = re.compile(r"[A-Za-z0-9_-]{1,30}")
ETAPAS_PADRAO = [5000, 10000, 40000, 40000, 20000, 10000]    # so para a receita ficar valida


def pasta():
    return os.environ.get("PASTA_PRODUTOS", os.path.join(os.path.dirname(os.path.dirname(__file__)), "produtos"))


def identificador(nome):
    """Nome do produto -> nome de arquivo (so letras, numeros, - e _)."""
    if not isinstance(nome, str):
        raise ValueError("informe o nome do produto")
    sem_acento = nome.strip().encode("ascii", "ignore").decode()
    ident = re.sub(r"[^A-Za-z0-9_-]+", "-", sem_acento).strip("-_")[:40]
    if not ident:
        raise ValueError("o nome do produto precisa ter letras ou numeros")
    return ident


def _caminho(ident):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}", ident or ""):
        raise ValueError("produto invalido")
    return os.path.join(pasta(), ident + ".json")


def montar(dados):
    """Monta a receita do produto a partir do que o editor enviou. Levanta ValueError."""
    if not isinstance(dados, dict):
        raise ValueError("pedido invalido")
    nome = str(dados.get("nome") or "").strip()
    if not nome or len(nome) > NOME_MAX:
        raise ValueError("informe o nome do produto (ate %d caracteres)" % NOME_MAX)
    rois, criterios = dados.get("rois", {}), dados.get("criterios", [])
    if not isinstance(rois, dict) or not isinstance(criterios, list):
        raise ValueError("rois deve ser um objeto e criterios, uma lista")
    if len(rois) > ROIS_MAX or len(criterios) > CRITERIOS_MAX:
        raise ValueError("no maximo %d regioes e %d criterios" % (ROIS_MAX, CRITERIOS_MAX))
    for r in rois:
        if not NOME_ROI.fullmatch(r) or r == "cena":
            raise ValueError("nome de regiao invalido: '%s' (use letras, numeros, - e _; 'cena' e reservado)" % r)
    camera = dados.get("camera") if isinstance(dados.get("camera"), dict) else {}
    receita = {
        "nome": nome,
        "descricao": str(dados.get("descricao") or "")[:300],
        "etapas_ms": ETAPAS_PADRAO,
        "telemetria_ms": 1000,
        "camera": {k: camera[k] for k in ("emissividade", "distancia_m") if k in camera},
        "limiar_ponto_quente_c": dados.get("limiar_ponto_quente_c", 5.0),
        "rois": rois,
        "criterios": criterios,
    }
    receita["camera"].update(pre_roll_s=10, pos_roll_s=30, intervalo_s=1.0)
    erros = rc.validar(receita)
    for k, lim in (("emissividade", (0.1, 1.0)), ("distancia_m", (0.05, 50.0))):
        v = receita["camera"].get(k)
        if v is not None and not (isinstance(v, (int, float)) and not isinstance(v, bool) and lim[0] <= v <= lim[1]):
            erros.append("camera.%s: numero entre %s e %s" % ((k,) + lim))
    lim = receita["limiar_ponto_quente_c"]
    if not (isinstance(lim, (int, float)) and not isinstance(lim, bool) and 0 < lim <= 100):
        erros.append("limiar_ponto_quente_c: numero entre 0 e 100")
    for i, c in enumerate(criterios):
        for k in ("max", "min"):
            if isinstance(c, dict) and k in c and not (isinstance(c[k], (int, float)) and not isinstance(c[k], bool)):
                erros.append("criterios[%d].%s: informe um numero" % (i, k))
    if erros:
        raise ValueError("; ".join(erros))
    return receita


def salvar(dados):
    """Valida e grava (ou atualiza) o produto. Devolve o identificador."""
    receita = montar(dados)
    ident = identificador(receita["nome"])
    os.makedirs(pasta(), exist_ok=True)
    destino = _caminho(ident)
    provisorio = destino + ".tmp"
    with open(provisorio, "w", encoding="utf-8", newline="\n") as f:
        json.dump(receita, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(provisorio, destino)
    return ident


def ler(ident):
    """O arquivo do produto como o editor o enviou. FileNotFoundError se nao existir."""
    with open(_caminho(ident), encoding="utf-8") as f:
        dados = json.load(f)
    erros = rc.validar(dados)
    if erros:
        raise ValueError("perfil invalido: " + "; ".join(erros))
    return dados


def carregar(ident):
    """Receita normalizada, pronta para gravar e analisar."""
    r = rc.normalizar(ler(ident))
    r["produto"] = ident
    return r


def apagar(ident):
    os.remove(_caminho(ident))


def listar():
    """[{id, nome, n_rois, n_criterios, erros}] em ordem alfabetica."""
    saida = []
    if not os.path.isdir(pasta()):
        return saida
    for arq in sorted(os.listdir(pasta())):
        if not arq.endswith(".json"):
            continue
        ident = arq[:-5]
        try:
            with open(os.path.join(pasta(), arq), encoding="utf-8") as f:
                d = json.load(f)
            erros = rc.validar(d)
            saida.append({"id": ident, "nome": d.get("nome") or ident, "n_rois": len(d.get("rois", {})),
                          "n_criterios": len(d.get("criterios", [])), "erros": erros})
        except (ValueError, OSError, AttributeError, TypeError) as e:
            saida.append({"id": ident, "nome": ident, "n_rois": 0, "n_criterios": 0,
                          "erros": ["arquivo ilegivel: %s" % e]})
    return saida
