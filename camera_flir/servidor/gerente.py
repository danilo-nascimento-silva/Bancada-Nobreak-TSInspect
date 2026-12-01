"""
Gerente de testes: executa UM ensaio por vez em segundo plano (thread), expõe o andamento e
lê o histórico a partir das pastas em SAIDA (sem banco de dados).
"""
import collections
import csv
import json
import os
import re
import sys
import threading
import time

import cv2
import numpy as np

from ensaio import config, receita as rc
from ensaio.camera import Gravador, GravadorFalso
from ensaio.esp32 import Esp32Simulado, Esp32Uart
from ensaio.orquestra import executar_ensaio

NOME_OK = re.compile(r"^[A-Za-z0-9_.-]+$")


class Ocupado(Exception):
    pass


class _Tee:
    """Copia o que o programa imprime para um buffer circular (mostrado na página)."""

    def __init__(self, original, destino):
        self.original, self.destino, self._parcial = original, destino, ""

    def write(self, s):
        self.original.write(s)
        self._parcial += s
        while "\n" in self._parcial:
            linha, self._parcial = self._parcial.split("\n", 1)
            if linha.strip():
                self.destino.append("%s  %s" % (time.strftime("%H:%M:%S"), linha.rstrip()))

    def flush(self):
        self.original.flush()

    def __getattr__(self, nome):
        return getattr(self.original, nome)


def _ocioso():
    return {"ocupado": False, "fase": "ocioso", "receita": None, "placa": None, "test_id": None,
            "esp32": None, "camera": None, "etapa": None, "evento": None, "telemetria": None,
            "inicio_ts": None, "duracao_prevista_s": None, "pasta": None, "resultado": None,
            "veredito": None, "erro": None, "cancelando": False}


class Gerente:
    def __init__(self):
        self.lock = threading.Lock()
        self.cancelar = threading.Event()
        self.thread = None
        self._g = None
        self.log = collections.deque(maxlen=300)
        self.estado = _ocioso()
        if not isinstance(sys.stdout, _Tee):
            sys.stdout = _Tee(sys.stdout, self.log)

    # ------------------------------------------------------------------ execucao
    def iniciar(self, receita_nome, placa, esp32, camera):
        if esp32 not in ("uart", "simulado") or camera not in ("real", "falsa"):
            raise ValueError("esp32 deve ser 'uart' ou 'simulado'; camera 'real' ou 'falsa'")
        placa = (placa or "").strip()
        if placa and not NOME_OK.match(placa):
            raise ValueError("placa: use apenas letras, numeros, '_', '-' e '.'")
        r = rc.carregar(receita_nome)            # ValueError se invalida
        test_id = (r["nome"] + ("_" + placa if placa else ""))[:40]
        with self.lock:
            if self.estado["ocupado"]:
                raise Ocupado("ja existe um ensaio em andamento")
            self.cancelar.clear()
            self.log.clear()
            self.estado = _ocioso()
            self.estado.update(ocupado=True, fase="iniciando", receita=r["nome"], placa=placa or None,
                               test_id=test_id, esp32=esp32, camera=camera, inicio_ts=time.time(),
                               duracao_prevista_s=rc.duracao_total_s(r))
            self.thread = threading.Thread(target=self._rodar, args=(r, test_id, placa or None, esp32, camera),
                                           daemon=True)
            self.thread.start()
        return test_id

    def pedir_cancelamento(self):
        with self.lock:
            if not self.estado["ocupado"]:
                return False
            self.estado["cancelando"] = True
        self.cancelar.set()
        return True

    def _relatar(self, fase, **info):
        with self.lock:
            if fase == "evento":
                self.estado["evento"], self.estado["etapa"] = info.get("evento"), info.get("etapa")
            elif fase == "telemetria":
                d = info.get("dados", {})
                self.estado["telemetria"] = {
                    "estado": d.get("state"), "etapa": d.get("step"),
                    "rele_rede": d.get("relays", {}).get("grid"), "rele_carga": d.get("relays", {}).get("load"),
                    "vin_v": d.get("input_ac", {}).get("voltage_v"), "vout_v": d.get("output_ac", {}).get("voltage_v"),
                    "vbat_v": d.get("battery", {}).get("voltage_v")}
            elif fase == "concluido":
                self.estado.update(fase="concluido", pasta=os.path.basename(info.get("pasta", "")),
                                   resultado=info.get("resultado"), veredito=info.get("veredito"))
            else:
                self.estado["fase"] = fase

    def _rodar(self, r, test_id, placa, esp32, camera):
        g = esp = None
        try:
            g = GravadorFalso() if camera == "falsa" else Gravador()
            esp = Esp32Simulado() if esp32 == "simulado" else Esp32Uart(config.PORTA_UART, config.BAUD)
            g.iniciar()
            self._g = g
            executar_ensaio(g, esp, esp32, r, test_id, placa, camera, relatar=self._relatar, cancelar=self.cancelar)
        except Exception as e:
            print("ERRO no ensaio:", e)
            with self.lock:
                self.estado.update(fase="erro", erro=str(e))
        finally:
            for obj in (esp, g):
                try:
                    if obj is not None:
                        obj.fechar() if obj is esp else obj.encerrar()
                except Exception as e:
                    print("Aviso ao liberar recurso:", e)
            self._g = None
            with self.lock:
                self.estado["ocupado"] = False

    def snapshot(self):
        with self.lock:
            e = dict(self.estado)
        e["decorrido_s"] = None if e["inicio_ts"] is None else round(time.time() - e["inicio_ts"], 1)
        g = self._g
        e["frame"] = g.ultimo if g is not None else None
        e["frames_salvos"] = g.n if g is not None else None
        e["log"] = list(self.log)[-40:]
        return e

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
        c = raw.astype(np.float32) / 100.0 - 273.15
        lo = float(c.min()) if lo is None else lo
        hi = float(c.max()) if hi is None else hi
        if hi - lo < 0.5:
            hi = lo + 0.5
        img = cv2.applyColorMap(np.clip((c - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8), cv2.COLORMAP_INFERNO)
        if mostrar_rois:
            m = self._json(os.path.join(p, "metadados.json")) or {}
            for rn, (x0, y0, x1, y1) in ((m.get("receita") or {}).get("rois") or {}).items():
                cv2.rectangle(img, (x0, y0), (x1, y1), (255, 255, 255), 1)
                cv2.putText(img, rn, (x0 + 3, y0 + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
        cv2.putText(img, "%.1f - %.1f C" % (lo, hi), (6, 470), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
        return buf.tobytes()
