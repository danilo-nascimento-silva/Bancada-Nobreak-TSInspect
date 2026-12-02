"""
Sessao de gravacao comandada pelo painel da bancada.

Este servico so grava e analisa: quem fala com o ESP32 e o painel. Uma sessao
por vez: iniciar() abre a camera e so retorna com a primeira imagem salva;
dados() recebe eventos e medicoes e serve de sinal de vida; encerrar() grava o
pos-roll, analisa e libera a camera. Sem contato do painel por SEM_CONTATO_S, a
sessao se encerra sozinha.
"""
import os
import threading
import time
from datetime import datetime

from . import analise, config, produtos, receita as rc
from .registro import Registro

ESPERA_PRIMEIRO_FRAME_S = 10.0
SEM_CONTATO_S = 20.0
DURACAO_MAX_S = 3600.0       # limita o disco ocupado por um ensaio esquecido em pausa
FRAME_VELHO_S = 6.0
PREVIA_OCIOSA_S = 12.0       # fecha a camera da pre-visualizacao sem pedidos por este tempo
PREVIA_ESPERA_S = 15.0       # abrir a camera para a pre-visualizacao
RECEITA = "painel"
COM_POS_ROLL = ("TEST_FINISHED", "TEST_ABORTED")
RESULTADOS = COM_POS_ROLL + ("CANCELADO", "INTERROMPIDO", "CAMERA_FALHOU")


class Ocupada(Exception):
    pass


class CameraErro(Exception):
    pass


class SemSessao(Exception):
    pass


class SemImagem(Exception):
    """A pre-visualizacao ainda nao tem imagem (a camera esta abrindo ou falhou)."""


class _Sessao:
    def __init__(self):
        self.id = None
        self.fase = "abrindo"
        self.gravador = None
        self.registro = None
        self.pasta = None
        self.receita = None
        self.meta = None
        self.inicio = self.contato = time.monotonic()


class Servico:
    def __init__(self, criar_gravador, nome_camera="real"):
        self.criar_gravador = criar_gravador
        self.nome_camera = nome_camera
        self.lock = threading.RLock()
        self.sessao = None
        self.ultima = None       # resumo da ultima sessao encerrada
        self._previa = None      # gravador aberto so para a pre-visualizacao
        self._previa_pedido = 0.0
        self._previa_erro = None
        self._previa_erro_em = 0.0
        self._abrindo_previa = False
        self._trava_camera = threading.Lock()    # so um abre a camera por vez
        threading.Thread(target=self._vigiar, daemon=True).start()

    # ------------------------------------------------------------ comandos
    def iniciar(self, placa, tempos_ms, produto=None):
        if not (isinstance(tempos_ms, list) and len(tempos_ms) == 6
                and all(type(t) is int and 0 < t <= 900000 for t in tempos_ms)):
            raise ValueError("tempos_ms: lista de 6 inteiros em milissegundos")
        try:
            r = produtos.carregar(produto) if produto else rc.carregar(RECEITA)
        except FileNotFoundError:
            raise ValueError("produto inexistente: %s" % produto)
        r["etapas_ms"] = tempos_ms
        with self.lock:
            if self.sessao:
                raise Ocupada("a camera ainda esta em outra gravacao")
            s = self.sessao = _Sessao()
        try:
            with self._trava_camera:
                self._fechar_previa()
                s.gravador = self.criar_gravador()
                s.gravador.intervalo_s = r["camera"]["intervalo_s"]
                s.gravador.iniciar()
            placa = "".join(c if c.isascii() and c.isalnum() else "-" for c in (placa or "")).strip("-")[:30]
            pasta, inicio = s.gravador.comecar_gravacao("ensaio" + ("_" + placa if placa else ""))
            limite = time.monotonic() + ESPERA_PRIMEIRO_FRAME_S
            while s.gravador.n == 0:
                if s.gravador.erro:
                    raise CameraErro(s.gravador.erro)
                if time.monotonic() > limite:
                    raise CameraErro("a camera abriu, mas nao entregou imagem valida")
                time.sleep(0.05)
            registro = Registro(s.gravador, pasta)
            meta = {"test_id": "ensaio", "placa": placa or None, "inicio": inicio.isoformat(timespec="seconds"),
                    "esp32": "painel", "camera": self.nome_camera, "receita": r, "conversao": config.CONVERSAO,
                    "produto": r.get("nome") if produto else None,
                    "resultado": None, "veredito": None}
            registro.metadados(meta)
        except Exception as e:
            self._liberar(s.gravador)
            with self.lock:
                self.sessao = None
            if isinstance(e, CameraErro):
                raise
            raise CameraErro(str(e)) from e
        with self.lock:
            s.pasta, s.receita, s.registro, s.meta = pasta, r, registro, meta
            s.id = os.path.basename(pasta)
            s.inicio = s.contato = time.monotonic()
            s.fase = "gravando"
        return {"sessao": s.id, "pre_roll_s": r["camera"]["pre_roll_s"], "produto": r.get("nome") if produto else None}

    def dados(self, sessao, eventos=(), telemetria=()):
        """Registra o que o painel recebeu. atraso_ms: idade do dado ao ser enviado."""
        with self.lock:
            s = self._atual(sessao)
            s.contato = time.monotonic()
            if s.registro:
                for item in eventos:
                    s.registro.evento(item["nome"], item.get("dados"), item.get("atraso_ms", 0))
                for item in telemetria:
                    s.registro.telemetria(item.get("dados") or {}, item.get("atraso_ms", 0))
        return self.estado()

    def encerrar(self, sessao, resultado):
        if resultado not in RESULTADOS:
            raise ValueError("resultado desconhecido")
        with self.lock:
            s = self._atual(sessao)
            s.contato = time.monotonic()
            if s.fase == "gravando":
                s.fase = "pos_roll"
                threading.Thread(target=self._finalizar, args=(s, resultado), daemon=True).start()
        return self.estado()

    def _atual(self, sessao):
        if not self.sessao or not sessao or self.sessao.id != sessao:
            raise SemSessao("sessao de gravacao inexistente ou ja encerrada")
        return self.sessao

    # ------------------------------------------------------------ consulta
    def estado(self):
        with self.lock:
            s = self.sessao
            e = {"sessao": s.id if s else None, "fase": s.fase if s else "ocioso", "erro": None,
                 "frames": None, "frame": None, "idade_frame_s": None, "descartados": None,
                 "ultima": self.ultima, "previa": self._previa is not None}
            g = s.gravador if s else None
            if g is not None:
                e.update(erro=g.erro, frames=g.n, frame=g.ultimo, descartados=g.descartados,
                         idade_frame_s=g.idade_frame_s())
        return e

    def imagem_atual(self):
        """(caminho do PNG mais recente) ou None."""
        with self.lock:
            s = self.sessao
            if not s or not s.pasta or not s.gravador.ultimo:
                return None
            return os.path.join(s.pasta, "frames", s.gravador.ultimo["arquivo"])

    # ------------------------------------------------------------ pre-visualizacao
    def previa(self):
        """Frame bruto mais recente para enquadrar e desenhar regioes, sem gravar.

        Abre a camera sob demanda e a fecha quando os pedidos param. Durante uma
        gravacao usa a propria gravacao. Levanta SemImagem enquanto abre.
        """
        with self.lock:
            s = self.sessao
            if s:
                g = s.gravador
            else:
                self._previa_pedido = time.monotonic()
                repetir = self._previa_erro is None or time.monotonic() - self._previa_erro_em > 5.0
                if self._previa is None and not self._abrindo_previa and repetir:
                    self._abrindo_previa = True
                    self._previa_erro = None
                    threading.Thread(target=self._abrir_previa, daemon=True).start()
                g = self._previa
            erro = self._previa_erro
        if erro and g is None:
            raise CameraErro(erro)
        if g is None or g.vivo is None:
            raise SemImagem("abrindo a camera...")
        if g.idade_vivo_s() > FRAME_VELHO_S:
            raise CameraErro("a camera parou de enviar imagens")
        return g.vivo[0]

    def _abrir_previa(self):
        g = None
        try:
            with self._trava_camera:
                with self.lock:
                    if self.sessao:
                        return
                g = self.criar_gravador()
                g.iniciar()
                limite = time.monotonic() + PREVIA_ESPERA_S
                while g.vivo is None:
                    if g.erro or time.monotonic() > limite:
                        raise CameraErro(g.erro or "a camera abriu, mas nao entregou imagem valida")
                    time.sleep(0.05)
                with self.lock:
                    if self.sessao:
                        raise CameraErro("a camera foi usada por uma gravacao")
                    self._previa = g
                g = None
        except Exception as e:
            with self.lock:
                self._previa_erro, self._previa_erro_em = str(e), time.monotonic()
        finally:
            self._liberar(g)
            with self.lock:
                self._abrindo_previa = False

    def _fechar_previa(self):
        with self.lock:
            g, self._previa = self._previa, None
        self._liberar(g)

    # ------------------------------------------------------------ internos
    def _vigiar(self):
        while True:
            time.sleep(0.5)
            if self._previa is not None and time.monotonic() - self._previa_pedido > PREVIA_OCIOSA_S:
                with self._trava_camera:
                    self._fechar_previa()
            with self.lock:
                s = self.sessao
                if not s or s.fase != "gravando":
                    continue
                agora = time.monotonic()
                if agora - s.contato <= SEM_CONTATO_S and agora - s.inicio <= DURACAO_MAX_S:
                    continue
                print("Sem contato do painel ou tempo maximo atingido: encerrando a gravacao.")
                s.fase = "pos_roll"
            self._finalizar(s, "INTERROMPIDO", pos_roll=False)

    def _finalizar(self, s, resultado, pos_roll=True):
        veredito = "nao_concluido"
        falha = None
        try:
            if pos_roll and resultado in COM_POS_ROLL:
                time.sleep(s.receita["camera"]["pos_roll_s"])
            idade = s.gravador.idade_frame_s()
            falha = s.gravador.erro or ("sem imagens novas no fim da gravacao"
                                        if idade is None or idade > FRAME_VELHO_S else None)
            s.gravador.parar_gravacao()
            with self.lock:
                s.fase = "analisando"
                s.registro.fechar()
                s.registro = None
            try:    # a que fase/etapa cada imagem pertence (frames_etapas.csv)
                resumo = analise.rotular_frames(s.pasta)
                s.meta["etapas"], s.meta["frames_por_fase"] = resumo["etapas"], resumo["fases"]
            except Exception as e:
                print("Aviso: nao foi possivel rotular as imagens por etapa:", e)
            s.meta.update(fim=datetime.now().isoformat(timespec="seconds"), resultado=resultado,
                          frames_salvos=s.gravador.n, frames_incompletos=s.gravador.incompletos,
                          frames_descartados=s.gravador.descartados, falha_camera=falha)
            if falha or resultado == "CAMERA_FALHOU":
                veredito = "erro_camera"
            elif resultado == "TEST_FINISHED":
                try:
                    veredito = analise.analisar_ensaio(s.pasta, s.receita)["veredito"]
                except analise.SemDados as e:
                    veredito = "sem_dados"
                    print("Analise nao realizada:", e)
        except Exception as e:   # a gravacao nao pode se perder por falha na analise
            veredito = "erro_analise"
            print("Erro ao finalizar a gravacao:", e)
        finally:
            try:
                s.meta["veredito"] = veredito
                Registro.escrever_metadados_em(s.pasta, s.meta)
            except OSError as e:
                print("Erro ao salvar os metadados:", e)
            self._liberar(s.gravador)
            with self.lock:
                self.ultima = {"sessao": s.id, "resultado": resultado, "veredito": veredito,
                               "falha_camera": falha, "frames": s.gravador.n}
                self.sessao = None

    @staticmethod
    def _liberar(gravador):
        if gravador is None:
            return
        try:
            gravador.parar_gravacao()
        except Exception as e:
            print("Aviso ao parar a gravacao:", e)
        try:
            gravador.encerrar()
        except Exception as e:
            print("Aviso ao liberar a camera:", e)
