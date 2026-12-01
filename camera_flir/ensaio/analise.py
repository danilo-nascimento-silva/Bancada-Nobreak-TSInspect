"""
Analise termica de um ensaio gravado: caracteristicas por (ROI, etapa) e avaliacao dos criterios.

Entrada (na pasta do ensaio): frames.csv, frames/*.png, eventos.csv.
Saida: features.csv e resultado.json.

Baseline = media pixel a pixel dos frames gravados ANTES de TEST_STARTED (pre-roll).
Etapas = de cada STEP_STARTED ate o evento que a encerra (ver intervalos_etapas).
Conversao: celsius = raw / 100.0 - 273.15
"""
import csv
import json
import os

import cv2
import numpy as np

COLUNAS = ["roi", "etapa", "t_ini_ms", "t_fim_ms", "n_frames", "tmax_c", "tmedia_c",
           "dt_baseline_c", "dtmax_pixel_c", "taxa_c_min", "area_quente_px"]


class SemDados(Exception):
    pass


def _ler_csv(p):
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


# Eventos do firmware que encerram o trecho de uma etapa
FIM_DE_ETAPA = ("STEP_STARTED", "TEST_PAUSED", "TEST_STOPPING", "TEST_FINISHED", "TEST_ABORTED")


def intervalos_etapas(eventos):
    """[(etapa, t_ini_ms, t_fim_ms)]. Uma etapa vai do STEP_STARTED ao evento seguinte que a
    encerra: o tempo de ligar e desligar o nobreak e as pausas ficam de fora. Se a etapa
    recomecou apos uma pausa, vale so a ultima tentativa (como no relatorio do firmware)."""
    trechos, aberta = {}, None
    for e in eventos:
        if e["evento"] not in FIM_DE_ETAPA:
            continue
        t = int(e["t_ms"])
        if aberta:
            trechos[aberta[0]] = (aberta[1], t)
            aberta = None
        if e["evento"] == "STEP_STARTED":
            aberta = (int(e["etapa"]), t)
    if not trechos:
        raise SemDados("eventos.csv sem nenhuma etapa completa")
    return [(etapa, ini, fim) for etapa, (ini, fim) in sorted(trechos.items())]


def calcular_features(pasta, rois=None, limiar=5.0):
    """Lista de dicts (uma linha por ROI x etapa). rois: {nome: [x0,y0,x1,y1]}; padrao = cena inteira."""
    frames = _ler_csv(os.path.join(pasta, "frames.csv"))
    eventos = _ler_csv(os.path.join(pasta, "eventos.csv"))
    etapas = intervalos_etapas(eventos)
    # referencia da placa fria: so o que foi gravado antes de a bancada comecar o ensaio
    t_start = next((int(e["t_ms"]) for e in eventos if e["evento"] == "TEST_STARTED"), None)
    if t_start is None:
        raise SemDados("eventos.csv sem TEST_STARTED")
    rois = rois or {"cena": [0, 0, 640, 480]}

    def carregar(f):
        r = cv2.imread(os.path.join(pasta, "frames", f["arquivo"]), cv2.IMREAD_UNCHANGED)
        return r.astype(np.float32) / 100.0 - 273.15

    pre = [f for f in frames if int(f["t_ms"]) < t_start]
    if not pre:
        raise SemDados("nao ha frames antes do START (aumente pre_roll_s): sem baseline")
    base = np.mean([carregar(f) for f in pre], axis=0)

    imagens = {int(f["n"]): carregar(f) for f in frames if int(f["t_ms"]) >= t_start}
    linhas = []
    for nome, (x0, y0, x1, y1) in rois.items():
        b = base[y0:y1, x0:x1]
        for et, ti, tf in etapas:
            fs = [f for f in frames if ti <= int(f["t_ms"]) < tf]
            if not fs:
                continue
            ims = [imagens[int(f["n"])][y0:y1, x0:x1] for f in fs]
            medias = np.array([im.mean() for im in ims])
            ts = np.array([int(f["t_ms"]) for f in fs]) / 60000.0
            taxa = float(np.polyfit(ts, medias, 1)[0]) if len(fs) >= 2 and ts[-1] > ts[0] else 0.0
            linhas.append({
                "roi": nome, "etapa": et, "t_ini_ms": ti, "t_fim_ms": tf, "n_frames": len(fs),
                "tmax_c": round(float(max(im.max() for im in ims)), 2),
                "tmedia_c": round(float(medias.mean()), 2),
                "dt_baseline_c": round(float(medias.mean() - b.mean()), 2),
                "dtmax_pixel_c": round(float(max((im - b).max() for im in ims)), 2),
                "taxa_c_min": round(taxa, 3),
                "area_quente_px": int(((ims[-1] - b) > limiar).sum()),
            })
    return linhas


def avaliar(features, criterios):
    """Aplica os criterios. Retorna (veredito, [resultado por criterio])."""
    res = []
    for c in criterios:
        etapa = c.get("etapa", "todas")
        alvo = [f for f in features if f["roi"] == c["roi"] and (etapa == "todas" or f["etapa"] == etapa)]
        item = dict(c)
        if not alvo:
            item.update(valor=None, ok=False, motivo="sem dados para esta ROI/etapa")
            res.append(item)
            continue
        valores = [f[c["metrica"]] for f in alvo]
        ok, valor = True, None
        if "max" in c:
            valor = max(valores)
            ok = ok and valor <= c["max"]
        if "min" in c:
            v = min(valores)
            valor = v if valor is None else valor
            ok = ok and v >= c["min"]
        item.update(valor=valor, ok=bool(ok))
        res.append(item)
    if not criterios:
        return "sem_criterios", res
    return ("aprovado" if all(r["ok"] for r in res) else "reprovado"), res


def analisar_ensaio(pasta, receita):
    """Calcula as features, avalia os criterios e grava features.csv e resultado.json. Retorna o resultado."""
    features = calcular_features(pasta, receita.get("rois") or None, receita.get("limiar_ponto_quente_c", 5.0))
    with open(os.path.join(pasta, "features.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS)
        w.writeheader()
        w.writerows(features)
    veredito, criterios = avaliar(features, receita.get("criterios", []))
    resultado = {"veredito": veredito, "criterios": criterios, "receita": receita.get("nome")}
    with open(os.path.join(pasta, "resultado.json"), "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2)
    return resultado
