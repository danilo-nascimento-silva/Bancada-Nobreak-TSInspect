"""
Gravacao de frames termicos 16 bits.

* Gravador       -> camera FLIR A70 real (PySpin).
* GravadorFalso  -> camera sintetica, para testar o fluxo sem hardware (--sem-camera).

Os dois tem a mesma interface: iniciar(), comecar_gravacao(), t_ms(), parar_gravacao(), encerrar().
"""
import csv
import os
import threading
import time
from datetime import datetime

import cv2
import numpy as np

from . import config


# Imagens logo apos abrir a camera podem vir zeradas ou ser de uma captura anterior
DESCARTE_INICIAL = 30
INTERVALO_VIVO_S = 0.25      # pre-visualizacao: ate 4 imagens por segundo
TEMP_MIN_C, TEMP_MAX_C = -40.0, 700.0    # fora disto a imagem nao e uma leitura valida


def raw_para_celsius(raw):
    return raw.astype(np.float32) / 100.0 - 273.15


def frame_valido(raw):
    if raw is None or raw.dtype != np.uint16:
        return False
    c = raw_para_celsius(raw)
    return bool(c.min() >= TEMP_MIN_C and c.max() <= TEMP_MAX_C)


class _GravadorBase:
    def __init__(self):
        self.gravando = False
        self.pasta = None
        self.t0 = None
        self.n = 0
        self.incompletos = 0
        self.descartados = 0                          # leituras impossiveis, nao salvas
        self.erro = None                              # falha que impede continuar gravando
        self._instante = None                         # quando o ultimo frame foi salvo
        self.intervalo_s = config.FRAME_INTERVALO_S   # segundos entre frames salvos (0 = todos)
        self.ultimo = None                            # {"t_ms","tmin_c","tmedia_c","tmax_c"} do ultimo frame salvo
        self._ultimo = -1e9
        self.vivo = None                              # (frame bruto, instante) mais recente, gravando ou nao
        self._t_vivo = -1e9
        self._csv = None
        self._w = None
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self.thread = None

    # ---- ciclo de vida
    def iniciar(self):
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def encerrar(self):
        self._parar.set()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=3)

    # ---- gravacao
    def comecar_gravacao(self, test_id):
        agora = datetime.now()
        pasta = os.path.join(config.SAIDA, "%s_%s" % (test_id, agora.strftime("%Y%m%d_%H%M%S")))
        self.ultimo = None
        os.makedirs(os.path.join(pasta, "frames"), exist_ok=True)
        with self._lock:
            self.pasta = pasta
            self.n = 0
            self.incompletos = 0
            self.descartados = 0
            self.erro = None
            self._instante = None
            self._ultimo = -1e9
            self._csv = open(os.path.join(pasta, "frames.csv"), "w", newline="", encoding="utf-8")
            self._w = csv.writer(self._csv)
            self._w.writerow(["n", "arquivo", "t_ms", "tmin_c", "tmedia_c", "tmax_c"])
            self.t0 = time.monotonic()
            self.gravando = True
        print("Gravando em", pasta)
        return pasta, agora

    def t_ms(self):
        return int((time.monotonic() - self.t0) * 1000)

    def idade_frame_s(self):
        """Segundos desde o ultimo frame salvo; None antes do primeiro."""
        return None if self._instante is None else round(time.monotonic() - self._instante, 1)

    def parar_gravacao(self):
        with self._lock:
            if not self.gravando:
                return
            self.gravando = False
            if self._csv:
                self._csv.close()
                self._csv = None
        print("Gravacao encerrada: %d frames, %d incompletos descartados." % (self.n, self.incompletos))

    def _quer_vivo(self):
        return time.monotonic() - self._t_vivo >= INTERVALO_VIVO_S

    def _guardar_vivo(self, raw):
        """Guarda o frame para a pre-visualizacao (nao grava nada)."""
        self._t_vivo = time.monotonic()
        if frame_valido(raw):
            self.vivo = (raw, self._t_vivo)

    def idade_vivo_s(self):
        return None if self.vivo is None else time.monotonic() - self.vivo[1]

    def _deve_salvar(self):
        with self._lock:
            if not self.gravando:
                return False
            t = time.monotonic() - self.t0
            return self.intervalo_s <= 0 or (t - self._ultimo) >= self.intervalo_s

    def _salvar(self, raw):
        with self._lock:
            if not self.gravando:
                return
            if not frame_valido(raw):
                self.descartados += 1
                return
            t = time.monotonic() - self.t0
            self._ultimo = t
            nome = "frame_%06d_%d.png" % (self.n, int(t * 1000))
            if not cv2.imwrite(os.path.join(self.pasta, "frames", nome), raw):
                self.erro = "nao foi possivel salvar a imagem (disco cheio?)"
                return
            c = raw_para_celsius(raw)
            self._w.writerow([self.n, nome, int(t * 1000), "%.2f" % c.min(), "%.2f" % c.mean(), "%.2f" % c.max()])
            self._csv.flush()
            self._instante = time.monotonic()
            self.ultimo = {"n": self.n, "arquivo": nome, "t_ms": int(t * 1000), "tmin_c": round(float(c.min()), 2),
                           "tmedia_c": round(float(c.mean()), 2), "tmax_c": round(float(c.max()), 2)}
            self.n += 1

    def _loop(self):
        raise NotImplementedError


class Gravador(_GravadorBase):
    """Camera FLIR A70 real, via PySpin."""

    def __init__(self):
        super().__init__()
        import PySpin  # so existe no container; importado aqui para permitir --sem-camera no PC
        self.PySpin = PySpin
        self.system = PySpin.System.GetInstance()
        self.cam_list = self.system.GetCameras()
        if self.cam_list.GetSize() == 0:
            self.cam_list.Clear()
            self.system.ReleaseInstance()
            raise RuntimeError("Nenhuma camera FLIR encontrada (rede? outra aplicacao usando a camera?)")
        self.cam = self.cam_list.GetByIndex(0)
        self.cam.Init()
        self._configurar()

    def _configurar(self):
        P = self.PySpin
        nm = self.cam.GetNodeMap()

        def enum(nome, entrada):
            p = P.CEnumerationPtr(nm.GetNode(nome))
            if P.IsAvailable(p) and P.IsWritable(p):
                p.SetIntValue(p.GetEntryByName(entrada).GetValue())
                print("%s -> %s" % (nome, entrada))

        enum("PixelFormat", "Mono16")
        enum("IRFormat", "TemperatureLinear10mK")
        enum("PixelFormat", "Mono16")  # a A70 pode resetar o PixelFormat ao mudar o IRFormat
        enum("AcquisitionMode", "Continuous")
        if config.PACOTE_GEV:
            p = P.CIntegerPtr(nm.GetNode("GevSCPSPacketSize"))
            if P.IsWritable(p):
                p.SetValue(int(config.PACOTE_GEV))
                print("GevSCPSPacketSize ->", p.GetValue())
        try:
            r = P.CBooleanPtr(self.cam.GetTLStreamNodeMap().GetNode("StreamPacketResendEnable"))
            if P.IsWritable(r):
                r.SetValue(True)
                print("StreamPacketResendEnable -> True")
        except Exception as e:
            print("Aviso resend:", e)

    def iniciar(self):
        self.cam.BeginAcquisition()
        super().iniciar()
        print("Camera adquirindo.")

    def _loop(self):
        P = self.PySpin
        descartar = DESCARTE_INICIAL
        while not self._parar.is_set():
            try:
                im = self.cam.GetNextImage(1000)
            except P.SpinnakerException:
                continue  # timeout sem frame
            try:
                if im.IsIncomplete():
                    self.incompletos += 1
                    continue
                if descartar:
                    descartar -= 1
                    continue
                salvar, vivo = self._deve_salvar(), self._quer_vivo()
                if not (salvar or vivo):
                    continue
                raw = im.GetNDArray().copy()
                if vivo:
                    self._guardar_vivo(raw)
                if salvar:
                    self._salvar(raw)
            finally:
                im.Release()

    def encerrar(self):
        super().encerrar()
        try:
            if self.cam.IsStreaming():
                self.cam.EndAcquisition()
            self.cam.DeInit()
        except Exception as e:
            print("Aviso ao encerrar camera:", e)
        del self.cam
        self.cam_list.Clear()
        self.system.ReleaseInstance()


class GravadorFalso(_GravadorBase):
    """Camera sintetica 640x480: cena ~25 C com um ponto quente que cresce com o tempo."""

    def iniciar(self):
        print("[camera falsa] gerando frames sinteticos.")
        super().iniciar()

    def _loop(self):
        yy, xx = np.mgrid[0:480, 0:640]
        rng = np.random.default_rng(0)
        t_ini = time.monotonic()
        while not self._parar.is_set():
            time.sleep(0.1)
            salvar, vivo = self._deve_salvar(), self._quer_vivo()
            if not (salvar or vivo):
                continue
            t = time.monotonic() - t_ini
            quente = 15.0 * (1 - np.exp(-t / 20.0)) * np.exp(-(((xx - 400) ** 2 + (yy - 200) ** 2) / (2 * 40.0 ** 2)))
            celsius = 25.0 + quente + rng.normal(0, 0.05, (480, 640))
            raw = np.clip((celsius + 273.15) * 100.0, 0, 65535).astype(np.uint16)
            if vivo:
                self._guardar_vivo(raw)
            if salvar:
                self._salvar(raw)
