"""Historico dos ensaios gravados, lido das pastas em SAIDA (sem banco de dados)."""
import csv
import json
import os
import re

import cv2

from ensaio import config
from ensaio.imagem import jpeg

NOME_OK = re.compile(r"^[A-Za-z0-9_.-]+$")


class Historico:
    # ------------------------------------------------------------------ historico
    @staticmethod
    def _pasta(nome):
        if not NOME_OK.match(nome or ""):
            raise ValueError("nome invalido")
        p = os.path.join(config.SAIDA, nome)
        if not os.path.isdir(p):
            raise FileNotFoundError(nome)
        return p

    @staticmethod
    def _json(p):
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def listar_ensaios(self):
        if not os.path.isdir(config.SAIDA):
            return []
        out = []
        for nome in sorted(os.listdir(config.SAIDA), reverse=True):
            p = os.path.join(config.SAIDA, nome)
            if not os.path.isdir(p):
                continue
            m = self._json(os.path.join(p, "metadados.json")) or {}
            out.append({"nome": nome, "test_id": m.get("test_id"), "placa": m.get("placa"),
                        "receita": (m.get("receita") or {}).get("nome") if isinstance(m.get("receita"), dict) else None,
                        "inicio": m.get("inicio"), "resultado": m.get("resultado"), "veredito": m.get("veredito"),
                        "frames": m.get("frames_salvos"), "esp32": m.get("esp32"), "camera": m.get("camera")})
        return out

    def detalhe(self, nome):
        p = self._pasta(nome)
        out = {"nome": nome, "metadados": self._json(os.path.join(p, "metadados.json")),
               "resultado": self._json(os.path.join(p, "resultado.json")), "features": [], "eventos": [], "serie": []}
        for chave, arq in (("features", "features.csv"), ("eventos", "eventos.csv"), ("serie", "frames.csv")):
            f = os.path.join(p, arq)
            if os.path.isfile(f):
                with open(f, encoding="utf-8") as fh:
                    out[chave] = list(csv.DictReader(fh))
        return out

    def imagem(self, nome, n, mostrar_rois=True, lo=None, hi=None):
        """JPEG colorido do frame n (escala automatica ou fixa), com as ROIs desenhadas."""
        p = self._pasta(nome)
        with open(os.path.join(p, "frames.csv"), encoding="utf-8") as f:
            linhas = list(csv.DictReader(f))
        if not linhas:
            raise FileNotFoundError("sem frames")
        linha = next((l for l in linhas if int(l["n"]) == n), None) or linhas[min(max(n, 0), len(linhas) - 1)]
        raw = cv2.imread(os.path.join(p, "frames", linha["arquivo"]), cv2.IMREAD_UNCHANGED)
        rois = None
        if mostrar_rois:
            m = self._json(os.path.join(p, "metadados.json")) or {}
            rois = (m.get("receita") or {}).get("rois")
        return jpeg(raw, rois, lo, hi)
