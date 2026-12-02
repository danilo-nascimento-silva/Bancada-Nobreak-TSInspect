"""Conversa do painel com o servico da camera termica (camera_flir/).

So a biblioteca padrao. Nada aqui toca na UART: as chamadas ao servico podem
demorar e nunca sao feitas pela thread que mantem o heartbeat do ESP32.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PRAZO_ABRIR_S = 25.0     # abrir a camera e salvar a primeira imagem
PRAZO_PEDIDO_S = 3.0
FALHA_APOS_S = 6.0       # sem resposta ou sem imagem nova por este tempo: falha
DESISTIR_APOS_S = 30.0   # sem resposta ao encerrar: o servico se encerra sozinho
INTERVALO_ENVIO_S = 1.0
INTERVALO_OCIOSO_S = 3.0


class CameraErro(Exception):
    def __init__(self, mensagem, codigo=None):
        super().__init__(mensagem)
        self.codigo = codigo


class ClienteCamera:
    def __init__(self, url):
        self.url = url.rstrip("/")
        # sem proxy: o servico e sempre local
        self.abrir_url = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def _ler(self, rota, corpo=None, prazo=PRAZO_PEDIDO_S):
        dados = None if corpo is None else json.dumps(corpo).encode()
        pedido = urllib.request.Request(self.url + rota, data=dados,
                                        headers={"Content-Type": "application/json"} if dados else {})
        try:
            with self.abrir_url(pedido, timeout=prazo) as resposta:
                return resposta.read()
        except urllib.error.HTTPError as erro:
            try:
                mensagem = json.loads(erro.read())["erro"]
            except (ValueError, KeyError, TypeError, OSError):
                mensagem = f"o serviço da câmera respondeu {erro.code}"
            raise CameraErro(mensagem, erro.code) from erro
        except (OSError, ValueError) as erro:
            raise CameraErro("o serviço da câmera não responde") from erro

    def _json(self, rota, corpo=None, prazo=PRAZO_PEDIDO_S):
        try:
            resposta = json.loads(self._ler(rota, corpo, prazo))
            if not isinstance(resposta, dict):
                raise ValueError
            return resposta
        except ValueError as erro:
            raise CameraErro("resposta inválida do serviço da câmera") from erro

    def estado(self):
        return self._json("/api/camera/estado")

    def iniciar(self, placa, tempos_ms, produto=None):
        r = self._json("/api/camera/iniciar", {"placa": placa, "tempos_ms": tempos_ms, "produto": produto},
                       PRAZO_ABRIR_S)
        if not isinstance(r.get("sessao"), str) or not isinstance(r.get("pre_roll_s"), (int, float)):
            raise CameraErro("resposta inválida do serviço da câmera")
        return r

    def dados(self, sessao, eventos, telemetria):
        return self._json("/api/camera/dados", {"sessao": sessao, "eventos": eventos, "telemetria": telemetria})

    def encerrar(self, sessao, resultado):
        return self._json("/api/camera/encerrar", {"sessao": sessao, "resultado": resultado})

    def imagem(self):
        return self._ler("/api/camera/imagem")

    def previa(self):
        return self._ler("/api/camera/previa")

    def produtos(self):
        return json.loads(self._ler("/api/camera/produtos"))

    def produto(self, ident):
        return self._json("/api/camera/produtos/" + urllib.parse.quote(ident, safe=""))

    def salvar_produto(self, dados):
        return self._json("/api/camera/produtos", dados)

    def apagar_produto(self, ident):
        return self._json("/api/camera/produtos/" + urllib.parse.quote(ident, safe="") + "/apagar", {})


class Termica:
    """Acompanha uma sessao de gravacao por vez. passo() roda numa thread propria."""

    def __init__(self, cliente):
        self.cliente = cliente
        self.trava = threading.Lock()
        self.sessao = None
        self.info = None             # ultimo estado recebido do servico
        self.servico_ok = False
        self.erro = "Consultando a câmera..."
        self._limpar()

    def _limpar(self):
        self.fila = []               # (tipo, nome, dados, quando)
        self.aceitando = False
        self.encerrar_com = None
        self.encerramento_enviado = False
        self.falha = None
        self.ultimo_contato = time.monotonic()
        self.proximo = 0.0

    def abrir(self, placa, tempos_ms, produto=None):
        """Abre a camera e comeca a gravar. Demora; levanta CameraErro."""
        resposta = self.cliente.iniciar(placa, tempos_ms, produto)
        with self.trava:
            self._limpar()
            self.sessao = resposta["sessao"]
            self.info = None
            self.aceitando = True
            self.servico_ok, self.erro = True, None
        return resposta

    def ocupada(self):
        return self.sessao is not None

    def anotar(self, tipo, nome, dados):
        """Chamado pela thread da serial: so enfileira."""
        with self.trava:
            if self.sessao and self.aceitando:
                self.fila.append((tipo, nome, dados, time.monotonic()))

    def encerrar(self, resultado):
        """Pede o fim da gravacao; o que ja foi anotado e enviado antes."""
        with self.trava:
            if self.sessao and not self.encerrar_com:
                self.encerrar_com = resultado
                self.aceitando = False
                self.proximo = 0.0

    def passo(self):
        """Envia o que falta e confere a camera.

        Devolve None ou ("falha", sessao, motivo) / ("fim", sessao, resumo), uma vez cada.
        """
        agora = time.monotonic()
        with self.trava:
            sessao = self.sessao
            if agora < self.proximo:
                return None
            self.proximo = agora + (INTERVALO_ENVIO_S if sessao else INTERVALO_OCIOSO_S)
            lote, self.fila = self.fila, []
            resultado = self.encerrar_com
        try:
            if not sessao:
                info = self.cliente.estado()
            else:
                eventos = [{"nome": n, "dados": d, "atraso_ms": int((time.monotonic() - q) * 1000)}
                           for t, n, d, q in lote if t == "evento"]
                telemetria = [{"dados": d, "atraso_ms": int((time.monotonic() - q) * 1000)}
                              for t, n, d, q in lote if t == "telemetria"]
                if self.encerramento_enviado:
                    info = self.cliente.estado()
                else:
                    info = self.cliente.dados(sessao, eventos, telemetria)
                    lote = []
                    if resultado:
                        info = self.cliente.encerrar(sessao, resultado)
                        self.encerramento_enviado = True
        except CameraErro as erro:
            return self._sem_resposta(sessao, lote, erro)

        with self.trava:
            if sessao != self.sessao:
                return None
            self.info, self.servico_ok = info, True
            self.erro = info.get("erro")
            self.ultimo_contato = time.monotonic()
            if not sessao:
                return None
            ultima = info.get("ultima") or {}
            terminou = ultima.get("sessao") == sessao
            # Fim que o painel nao pediu e falha: o ensaio pode estar em andamento
            sozinho = terminou or (info.get("sessao") == sessao and info.get("fase") != "gravando")
            if sozinho and not self.encerrar_com and not self.falha:
                return self._falhar(sessao, "o serviço encerrou a gravação antes do fim do ensaio")
            if terminou:
                self.sessao = None
                return ("fim", sessao, ultima)
            if info.get("sessao") != sessao:
                return self._perdida(sessao, "a gravação foi perdida pelo serviço da câmera")
            idade = info.get("idade_frame_s")
            if info.get("erro"):
                return self._falhar(sessao, info["erro"])
            if info.get("fase") == "gravando" and (idade is None or idade > FALHA_APOS_S):
                return self._falhar(sessao, "a câmera parou de enviar imagens")
        return None

    def _sem_resposta(self, sessao, lote, erro):
        with self.trava:
            self.servico_ok, self.erro = False, str(erro)
            if not sessao or sessao != self.sessao:
                return None
            self.fila = lote + self.fila    # tenta de novo no proximo passo
            if erro.codigo == 410:
                self.encerramento_enviado = True   # confere pelo estado se terminou
                return None
            mudo = time.monotonic() - self.ultimo_contato
            if mudo > DESISTIR_APOS_S and (self.falha or self.encerrar_com):
                self.sessao = None
                return ("fim", sessao, {"sessao": sessao, "veredito": "erro_camera", "falha_camera": str(erro)})
            if mudo > FALHA_APOS_S:
                return self._falhar(sessao, str(erro))
        return None

    def _falhar(self, sessao, motivo):
        if self.falha:
            return None
        self.falha = motivo
        return ("falha", sessao, motivo)

    def _perdida(self, sessao, motivo):
        """A sessao sumiu sem resumo: nao ha o que esperar."""
        if not self.falha:
            self.falha = motivo
            return ("falha", sessao, motivo)    # o proximo passo encerra
        self.sessao = None
        return ("fim", sessao, {"sessao": sessao, "veredito": "erro_camera", "falha_camera": motivo})

    def retrato(self):
        with self.trava:
            info = self.info or {}
            return {"servico_ok": self.servico_ok, "erro": self.erro,
                    "fase": info.get("fase") if self.sessao else "ocioso",
                    "gravando": self.sessao is not None, "frames": info.get("frames"),
                    "frame": info.get("frame") if self.sessao else None}
