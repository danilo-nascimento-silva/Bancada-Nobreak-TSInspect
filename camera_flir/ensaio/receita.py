"""
Receitas de ensaio (arquivos JSON em receitas/).

{
  "nome": "completo",
  "descricao": "Receita real da bancada",
  "etapas_ms": [5000, 10000, 40000, 40000, 20000, 10000],   // 6 etapas (como o firmware)
  "telemetria_ms": 1000,
  "camera": {"intervalo_s": 1.0, "pre_roll_s": 10, "pos_roll_s": 30, "emissividade": 0.95, "distancia_m": 0.30},
  "limiar_ponto_quente_c": 5.0,
  "rois": {"transformador": [100, 80, 220, 200]},            // x0 y0 x1 y1 (pixels, imagem 640x480)
  "criterios": [
    {"roi": "transformador", "etapa": 3, "metrica": "tmax_c", "max": 85.0},
    {"roi": "transformador", "etapa": "todas", "metrica": "taxa_c_min", "max": 6.0}
  ]
}

Metricas: tmax_c, tmedia_c, dt_baseline_c, dtmax_pixel_c, taxa_c_min, area_quente_px
(ver analise.py). "etapa" = 0..5 ou "todas"; o criterio aceita "max" e/ou "min".
"""
import json
import os

from . import config

LARGURA, ALTURA = 640, 480
METRICAS = ("tmax_c", "tmedia_c", "dt_baseline_c", "dtmax_pixel_c", "taxa_c_min", "area_quente_px")
CAMERA_PADRAO = {"intervalo_s": 1.0, "pre_roll_s": 5.0, "pos_roll_s": 10.0, "emissividade": 0.95, "distancia_m": 0.30}


def pasta_receitas():
    return os.environ.get("PASTA_RECEITAS", os.path.join(os.path.dirname(os.path.dirname(__file__)), "receitas"))


def validar(r):
    """Retorna a lista de erros (vazia = valida)."""
    e = []
    if not isinstance(r, dict):
        return ["a receita deve ser um objeto JSON"]
    et = r.get("etapas_ms")
    if not (isinstance(et, list) and len(et) == 6 and all(isinstance(t, int) and 100 <= t <= 600000 for t in et)):
        e.append("etapas_ms: lista de 6 inteiros entre 100 e 600000 (ms)")
    tele = r.get("telemetria_ms", 1000)
    if not (isinstance(tele, int) and 100 <= tele <= 60000):
        e.append("telemetria_ms: inteiro entre 100 e 60000")
    cam = r.get("camera", {})
    if not isinstance(cam, dict):
        e.append("camera: deve ser um objeto")
    else:
        for k in ("intervalo_s", "pre_roll_s", "pos_roll_s"):
            if k in cam and not (isinstance(cam[k], (int, float)) and cam[k] >= 0):
                e.append("camera.%s: numero >= 0" % k)
    rois = r.get("rois", {})
    if not isinstance(rois, dict):
        e.append("rois: deve ser um objeto {nome: [x0,y0,x1,y1]}")
        rois = {}
    for nome, c in rois.items():
        ok = (isinstance(c, list) and len(c) == 4 and all(isinstance(v, int) for v in c)
              and 0 <= c[0] < c[2] <= LARGURA and 0 <= c[1] < c[3] <= ALTURA)
        if not ok:
            e.append("rois.%s: [x0,y0,x1,y1] inteiros com x0<x1<=%d e y0<y1<=%d" % (nome, LARGURA, ALTURA))
    for i, c in enumerate(r.get("criterios", [])):
        p = "criterios[%d]" % i
        if not isinstance(c, dict):
            e.append(p + ": deve ser um objeto"); continue
        if c.get("roi") not in rois and c.get("roi") != "cena":
            e.append("%s.roi: '%s' nao existe em rois" % (p, c.get("roi")))
        if c.get("metrica") not in METRICAS:
            e.append("%s.metrica: use uma de %s" % (p, ", ".join(METRICAS)))
        if "max" not in c and "min" not in c:
            e.append(p + ": informe max e/ou min")
        et_c = c.get("etapa", "todas")
        if not (et_c == "todas" or (isinstance(et_c, int) and 0 <= et_c <= 5)):
            e.append(p + ".etapa: 0..5 ou \"todas\"")
    return e


def normalizar(r):
    """Preenche os padroes. Assume receita ja validada."""
    n = dict(r)
    n.setdefault("nome", "sem_nome")
    n.setdefault("descricao", "")
    n.setdefault("telemetria_ms", 1000)
    n["camera"] = dict(CAMERA_PADRAO, **r.get("camera", {}))
    n.setdefault("limiar_ponto_quente_c", 5.0)
    n.setdefault("rois", {})
    n.setdefault("criterios", [])
    return n


def duracao_total_s(r):
    return sum(r["etapas_ms"]) / 1000.0 + r["camera"]["pre_roll_s"] + r["camera"]["pos_roll_s"]


def carregar(nome_ou_caminho):
    """Carrega receitas/<nome>.json (ou um caminho). Levanta ValueError se invalida."""
    caminho = nome_ou_caminho
    if not os.path.isfile(caminho):
        if os.sep in nome_ou_caminho or "/" in nome_ou_caminho or ".." in nome_ou_caminho:
            raise ValueError("nome de receita invalido")
        caminho = os.path.join(pasta_receitas(), nome_ou_caminho + ".json")
    with open(caminho, encoding="utf-8") as f:
        bruta = json.load(f)
    erros = validar(bruta)
    if erros:
        raise ValueError("receita invalida: " + "; ".join(erros))
    r = normalizar(bruta)
    r["nome"] = r.get("nome") or os.path.splitext(os.path.basename(caminho))[0]
    return r


def listar():
    """[{nome, descricao, duracao_s, n_rois, n_criterios, erros}] das receitas em receitas/."""
    out = []
    pasta = pasta_receitas()
    if not os.path.isdir(pasta):
        return out
    for arq in sorted(os.listdir(pasta)):
        if not arq.endswith(".json"):
            continue
        nome = arq[:-5]
        try:
            with open(os.path.join(pasta, arq), encoding="utf-8") as f:
                bruta = json.load(f)
            erros = validar(bruta)
            r = None if erros else normalizar(bruta)
            out.append({"nome": nome, "descricao": bruta.get("descricao", "") if isinstance(bruta, dict) else "",
                        "duracao_s": None if r is None else duracao_total_s(r),
                        "n_rois": len(bruta.get("rois", {})) if isinstance(bruta, dict) else 0,
                        "n_criterios": len(bruta.get("criterios", [])) if isinstance(bruta, dict) else 0,
                        "erros": erros})
        except (ValueError, OSError) as e:
            out.append({"nome": nome, "descricao": "", "duracao_s": None, "n_rois": 0, "n_criterios": 0,
                        "erros": ["JSON ilegivel: %s" % e]})
    return out


def da_config():
    """Receita montada com as variaveis de ambiente (uso dos modos de linha de comando sem --receita)."""
    return normalizar({
        "nome": "env", "descricao": "montada das variaveis de ambiente",
        "etapas_ms": config.TEMPOS_MS, "telemetria_ms": config.TELEMETRIA_MS,
        "camera": {"intervalo_s": config.FRAME_INTERVALO_S, "pre_roll_s": config.PRE_ROLL_S,
                   "pos_roll_s": config.POS_ROLL_S},
    })
