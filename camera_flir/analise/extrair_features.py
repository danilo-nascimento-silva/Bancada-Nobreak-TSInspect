"""Extrai caracteristicas termicas por etapa de um ensaio gravado (usa ensaio/analise.py).

    python extrair_features.py <pasta_do_ensaio>
    python extrair_features.py <pasta> --rois rois.json --limiar 5

rois.json (opcional; pixels x0 y0 x1 y1):  {"transformador": [100, 80, 220, 200]}
Sem ROIs usa a cena inteira. Grava features.csv na pasta do ensaio.
(O gerenciador web ja faz esta analise sozinho ao fim de cada ensaio, com as ROIs e criterios da receita.)
"""
import argparse
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ensaio import analise  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pasta")
    ap.add_argument("--rois", help="arquivo JSON com as ROIs")
    ap.add_argument("--limiar", type=float, default=5.0, help="aquecimento (C) que define 'ponto quente'")
    a = ap.parse_args()

    rois = json.load(open(a.rois, encoding="utf-8")) if a.rois else None
    try:
        linhas = analise.calcular_features(a.pasta, rois, a.limiar)
    except analise.SemDados as e:
        raise SystemExit("Sem dados para analisar: %s" % e)
    saida = os.path.join(a.pasta, "features.csv")
    with open(saida, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=analise.COLUNAS)
        w.writeheader()
        w.writerows(linhas)
    print("features gravadas em", saida)
    for l in linhas:
        print("  %-14s etapa %d | tmax %6.2f | dT_baseline %6.2f | taxa %7.3f C/min | area_quente %5d px" % (
            l["roi"], l["etapa"], l["tmax_c"], l["dt_baseline_c"], l["taxa_c_min"], l["area_quente_px"]))


if __name__ == "__main__":
    main()
