"""Confere a integridade de uma gravacao de ensaio.

    python verificar_ensaio.py Z:\\flir_ensaio\\ensaios\\TEST_005_20261118_150121
    python verificar_ensaio.py <pasta> --png preview.png     # imagem colorida do 1o e do ultimo frame
"""
import argparse
import csv
import os
import sys

import cv2
import numpy as np


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pasta")
    ap.add_argument("--png", help="grava imagem colorida (primeiro e ultimo frame)")
    ap.add_argument("--faixa", nargs=2, type=float, default=[None, None], help="escala de cor (C): min max")
    a = ap.parse_args()

    d = a.pasta
    linhas = list(csv.DictReader(open(os.path.join(d, "frames.csv"), encoding="utf-8")))
    problemas = 0
    print("frames.csv: %d linhas" % len(linhas))

    for l in linhas:
        p = os.path.join(d, "frames", l["arquivo"])
        r = cv2.imread(p, cv2.IMREAD_UNCHANGED) if os.path.exists(p) else None
        if r is None or r.dtype != np.uint16:
            print("PROBLEMA:", l["arquivo"], "ausente ou nao e uint16"); problemas += 1; continue
        c = r.astype(np.float32) / 100.0 - 273.15
        dif = max(abs(c.min() - float(l["tmin_c"])), abs(c.mean() - float(l["tmedia_c"])), abs(c.max() - float(l["tmax_c"])))
        if dif > 0.02:
            print("PROBLEMA: CSV nao bate com o PNG:", l["arquivo"]); problemas += 1
        if r.std() == 0:
            print("PROBLEMA: imagem constante:", l["arquivo"]); problemas += 1
        if r.min() == 0 or r.max() == 65535:
            print("PROBLEMA: valor saturado/zero:", l["arquivo"]); problemas += 1

    ts = [int(l["t_ms"]) for l in linhas]
    if len(ts) > 1:
        i = np.diff(ts)
        print("intervalo entre frames: min %d ms, max %d ms, media %.0f ms" % (i.min(), i.max(), i.mean()))

    ev = os.path.join(d, "eventos.csv")
    if os.path.exists(ev):
        nomes = [r["evento"] for r in csv.DictReader(open(ev, encoding="utf-8"))]
        print("eventos:", ", ".join(nomes))
        for esperado in ("TEST_STARTED", "TEST_FINISHED"):
            if esperado not in nomes:
                print("AVISO: evento ausente:", esperado)
    else:
        print("(sem eventos.csv: gravacao so da camera)")

    print("PROBLEMAS:", problemas)

    if a.png and linhas:
        def colorir(nome, lo, hi):
            c = cv2.imread(os.path.join(d, "frames", nome), cv2.IMREAD_UNCHANGED).astype(np.float32) / 100.0 - 273.15
            return c, lo, hi
        c0 = cv2.imread(os.path.join(d, "frames", linhas[0]["arquivo"]), cv2.IMREAD_UNCHANGED).astype(np.float32) / 100 - 273.15
        c1 = cv2.imread(os.path.join(d, "frames", linhas[-1]["arquivo"]), cv2.IMREAD_UNCHANGED).astype(np.float32) / 100 - 273.15
        lo = a.faixa[0] if a.faixa[0] is not None else float(min(c0.min(), c1.min()))
        hi = a.faixa[1] if a.faixa[1] is not None else float(max(c0.max(), c1.max()))
        conv = lambda c: cv2.applyColorMap(np.clip((c - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
        cv2.imwrite(a.png, np.hstack([conv(c0), conv(c1)]))
        print("imagem gerada: %s (escala %.1f a %.1f C)" % (a.png, lo, hi))
    sys.exit(1 if problemas else 0)


if __name__ == "__main__":
    main()
