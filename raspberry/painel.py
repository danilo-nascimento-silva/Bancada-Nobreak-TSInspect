#!/usr/bin/env python3
"""Painel web da bancada: opera, acompanha e mostra os resultados.

ATENCAO: iniciar um ensaio ENERGIZA a bancada.
  python3 painel.py                      -> http://localhost:8080 na bancada e
                                            http://IP_DO_RASPBERRY:8080 na rede
  python3 painel.py --host 127.0.0.1     -> so no proprio Raspberry
  python3 painel.py --serial COM5        -> outra porta serial

Iniciar e rearmar a emergencia: somente pelo navegador do proprio Raspberry,
aberto em localhost.
Pela rede: acompanhar, ver resultados e PARAR. Nao ha senha.

Camera termica (servico em camera_flir/, porta 8000): obrigatoria por padrao.
Sem ela o ensaio nao comeca; se ela falhar durante o ensaio, o painel manda
PARAR. Rodar sem camera exige confirmacao propria e o ensaio fica marcado como
sem analise termica. Isso vale so para ensaios iniciados por aqui.

Este programa envia o heartbeat: se ele for encerrado ou a UART cair, o ESP32
para em cerca de 3 s um ensaio iniciado por aqui. Fechar o navegador NAO para
o ensaio. Nada disto substitui o botao de emergencia.

Precisa do pyserial. Nao rode junto com controlar.py nem receber_uart.py.
"""
import argparse
import json
import queue
import re
import signal
import threading
import time
from collections import deque
from datetime import datetime
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

import serial

import servidor
from camera_cliente import CameraErro, ClienteCamera, Termica
from controlar import ESTADOS_ATIVOS, Controlador, SemResposta
from receber_uart import BAUD, EVENTOS_FINAIS, Receptor

INTERVALO_STATUS = 1.0   # tambem e o heartbeat: o ESP32 tolera 3 s
SEM_CONTATO = 3.5        # sem mensagem por este tempo: ESP32 desconectado
PRAZO_STOP = 10.0
VALIDADE_PEDIDO = 3.0    # um pedido de inicio velho nunca e executado
ESPERA_PEDIDO = 20.0
SEM_FIM_APOS = 8.0       # ensaio parado sem evento final: encerra a gravacao
MARCA_SEM_TERMICA = "sem-termica"
TOTAL_MAX_S = 900
NOME_PRODUTO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
TAMANHO_PRODUTO = 30000
ENDERECOS_LOCAIS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
NOMES_LOCAIS = ("localhost", "127.0.0.1", "::1")


class Registro(Receptor):
    """Alem de salvar o CSV, guarda o que a pagina mostra."""

    def __init__(self, painel):
        super().__init__("")
        self.painel = painel

    def telemetria(self, mensagem):
        super().telemetria(mensagem)
        self.painel.anotar_telemetria(mensagem["data"])

    def evento(self, mensagem):
        dados = mensagem["data"]
        super().evento(mensagem)
        self.painel.anotar_evento(dados)
        if dados["event"] in EVENTOS_FINAIS:
            self.rotulo = ""   # o proximo pode ser iniciado no Monitor Serial

    def salvar_ensaio(self):
        tinha = bool(self.linhas)
        antes = set(servidor.DADOS.glob("*.csv"))
        super().salvar_ensaio()
        novos = set(servidor.DADOS.glob("*.csv")) - antes
        if tinha and novos:
            self.painel.ultimo_csv = novos.pop().name
            self.painel.anotar_csv(self.painel.ultimo_csv)


class Pedido:
    """Inicio de ensaio ou, sem tempos, rearme da emergencia."""

    def __init__(self, tempos, rotulo, paradas):
        self.tempos = tempos
        self.rotulo = rotulo
        self.paradas = paradas       # um STOP posterior cancela o pedido
        self.criado = time.monotonic()
        self.pronto = threading.Event()
        self.erro = None

    def concluir(self, erro=None):
        self.erro = erro
        self.pronto.set()


class Painel:
    """Dono da porta serial. So a thread de rodar() escreve e le a UART."""

    def __init__(self, abrir_porta, termica=None):
        self.abrir_porta = abrir_porta
        self.termica = termica
        self.trava_inicio = threading.Lock()
        self.preparo = None          # camera abrindo ou gravando a referencia
        self.ensaio = None           # analise termica do ensaio iniciado por aqui
        self.parado_desde = None
        self.trava = threading.Lock()
        self.pedidos = queue.Queue()
        self.encerrar = threading.Event()
        self.registro = Registro(self)
        self.status = None           # estado, reles e seguranca
        self.medidas = None
        self.eventos = deque(maxlen=60)
        self.numero_evento = 0
        self.visto = None
        self.erro_porta = "Abrindo a porta serial..."
        self.aviso_stop = None
        self.aviso_camera = None
        self.ultimo_csv = None
        self.paradas = 0
        self.parar_ate = 0.0         # repetir STOP ate este instante

    # ---------- Chamado pela thread da serial ----------
    def anotar_telemetria(self, dados):
        with self.trava:
            self.visto = time.monotonic()
            self.medidas = {k: dados.get(k) for k in ("input_ac", "output_ac", "battery", "test_ms")}
            if self._gravando_ensaio():
                self.termica.anotar("telemetria", None, dados)
            anterior = self.status or {}
            self.status = dict(anterior, **{k: dados[k] for k in ("state", "step", "relays", "safety")})

    def anotar_evento(self, dados):
        with self.trava:
            self.numero_evento += 1
            self.eventos.appendleft({"n": self.numero_evento, "hora": datetime.now().strftime("%H:%M:%S"),
                                     "evento": dados["event"], "estado": dados["state"],
                                     "etapa": dados["step"]})
            if dados["event"] == "TEST_STARTED":
                self.medidas = None
                self.ultimo_csv = None
                if self.ensaio and self.ensaio["aguardando"]:
                    self.ensaio["aguardando"] = False
                    self.ensaio["iniciado"] = True
                else:
                    # iniciado no Monitor Serial: sem analise por aqui
                    if self._gravando_ensaio():
                        self.termica.encerrar("CANCELADO")
                    self.ensaio = None
            if self._gravando_ensaio():
                self.termica.anotar("evento", dados["event"], dados)
                if dados["event"] in EVENTOS_FINAIS:
                    self.ensaio["encerrado"] = True
                    self.termica.encerrar("CAMERA_FALHOU" if self.ensaio["falha"] else dados["event"])

    def _tratar_respostas(self, controlador, stops):
        for numero, resposta in list(controlador.respostas.items()):
            if resposta["type"] == "STATUS":
                with self.trava:
                    self.visto = time.monotonic()
                    anterior = self.status or {}
                    self.status = dict(anterior, **resposta["data"])
            if numero in stops:
                self.parar_ate = 0.0
                stops.clear()
        controlador.respostas.clear()

    def _executar(self, controlador, pedido):
        if time.monotonic() - pedido.criado > VALIDADE_PEDIDO:
            return pedido.concluir("O pedido demorou demais. Tente de novo.")
        try:
            if pedido.tempos is None:
                if pedido.paradas != self.paradas or pedido.pronto.is_set():
                    return pedido.concluir("Rearme cancelado.")
                # Uma tentativa so: um rearme nunca e repetido sozinho
                controlador.exigir("REARM", tentativas=1)
                return pedido.concluir()
            controlador.exigir("CONFIG", {"steps_ms": [t * 1000 for t in pedido.tempos]})
            if pedido.paradas != self.paradas or pedido.pronto.is_set():
                return pedido.concluir("Início cancelado.")
            self.registro.rotulo = pedido.rotulo
            controlador.iniciar()    # envia STOP se o START ficar sem resposta
            pedido.concluir()
        except SemResposta as erro:
            pedido.concluir(f"O ESP32 não respondeu ao {erro}.")
        except RuntimeError as erro:
            pedido.concluir(str(erro))

    def _atender(self, porta):
        controlador = Controlador(porta, self.registro)
        porta.write(b"\n")   # descarta restos de uma linha anterior
        proximo_status = proximo_stop = 0.0
        stops = set()
        while not self.encerrar.is_set():
            agora = time.monotonic()
            if self.parar_ate:
                if agora > self.parar_ate:
                    self.parar_ate = 0.0
                    stops.clear()
                    self.aviso_stop = "PARAR sem confirmação do ESP32. Verifique a bancada no local."
                elif agora >= proximo_stop:
                    stops.add(controlador.enviar("STOP"))
                    proximo_stop = agora + INTERVALO_STATUS
            try:
                self._executar(controlador, self.pedidos.get_nowait())
            except queue.Empty:
                pass
            if time.monotonic() >= proximo_status:
                controlador.enviar("GET_STATUS")
                proximo_status = time.monotonic() + INTERVALO_STATUS
            controlador.ler()
            self._tratar_respostas(controlador, stops)

    def rodar(self):
        while not self.encerrar.is_set():
            try:
                with self.abrir_porta() as porta:
                    self.erro_porta = None
                    self._atender(porta)
            except (OSError, serial.SerialException) as erro:
                self.erro_porta = f"Erro na porta serial: {erro}"
                print(self.erro_porta, flush=True)
                self.visto = None
                while not self.pedidos.empty():
                    self.pedidos.get_nowait().concluir(self.erro_porta)
                self.encerrar.wait(2)
        self.registro.salvar_ensaio()

    # ---------- Camera termica ----------
    def _gravando_ensaio(self):
        e = self.ensaio
        return bool(e and e["modo"] == "com" and not e["encerrado"])

    def anotar_csv(self, nome):
        """Liga o CSV eletrico a gravacao termica (chamado pela thread da serial)."""
        with self.trava:
            if self.ensaio and self.ensaio["modo"] == "com" and self.ensaio["iniciado"]:
                self.ensaio["csv"] = nome
                self._salvar_marca()

    def _salvar_marca(self):
        e = self.ensaio
        if not e or not e.get("csv") or not e.get("sessao"):
            return
        try:
            marca = {k: e.get(k) for k in ("sessao", "veredito", "falha", "produto")}
            (servidor.DADOS / e["csv"]).with_suffix(".termica.json").write_text(
                json.dumps(marca, ensure_ascii=False), encoding="utf-8")
        except OSError as erro:
            print("ERRO ao salvar a marca da analise termica:", erro, flush=True)

    def vigiar_camera(self):
        """Thread propria: o servico da camera pode demorar a responder."""
        while not self.encerrar.is_set():
            try:
                self._vigiar_uma_vez()
            except Exception as erro:   # a vigilancia nao pode morrer em silencio
                print("ERRO ao vigiar a camera:", repr(erro), flush=True)
            self.encerrar.wait(0.2)

    def _vigiar_uma_vez(self):
        aviso = self.termica.passo()
        if aviso:
            tipo, sessao, conteudo = aviso
            parar = False
            with self.trava:
                e = self.ensaio
                if not e or e.get("sessao") != sessao:
                    if tipo == "falha":
                        self.termica.encerrar("CAMERA_FALHOU")
                    return
                if tipo == "falha":
                    e["falha"] = conteudo
                    # Antes do START quem trata e o inicio; depois, a bancada para
                    parar = e["iniciado"] and not e["encerrado"]
                    if e["encerrado"] or not (e["iniciado"] or e["aguardando"]):
                        self.termica.encerrar("CAMERA_FALHOU")
                else:
                    e["veredito"] = "erro_camera" if e["falha"] else conteudo.get("veredito")
                    e["falha"] = e["falha"] or conteudo.get("falha_camera")
                    self._salvar_marca()
            if parar:
                self._parar_por_camera(conteudo)

        # Sem evento final (ESP32 mudo, por exemplo) a gravacao tambem precisa acabar
        with self.trava:
            e = self.ensaio
            if not (e and e["iniciado"] and self._gravando_ensaio()):
                self.parado_desde = None
                return
            ativo = self.conectado() and bool(self.status) and self.status.get("state") in ESTADOS_ATIVOS
            if ativo:
                self.parado_desde = None
            elif self.parado_desde is None:
                self.parado_desde = time.monotonic()
            elif time.monotonic() - self.parado_desde > SEM_FIM_APOS:
                e["encerrado"] = True
                self.termica.encerrar("CAMERA_FALHOU" if e["falha"] else "INTERROMPIDO")

    def _parar_por_camera(self, motivo):
        print("CAMERA FALHOU, parando a bancada:", motivo, flush=True)
        self.parar()
        self.aviso_camera = f"A câmera falhou ({motivo}). O painel mandou PARAR. Verifique a bancada."

    def _preparar_camera(self, tempos, rotulo, paradas, produto=None):
        """Grava a referencia da placa fria antes do START. Devolve o motivo da recusa."""
        self.preparo = {"fase": "abrindo", "ate": None}
        try:
            resposta = self.termica.abrir(rotulo, [t * 1000 for t in tempos], produto)
        except CameraErro as erro:
            return f"Câmera: {erro}. Ensaio bloqueado."
        with self.trava:
            self.ensaio = {"modo": "com", "sessao": resposta["sessao"], "falha": None, "veredito": None,
                           "produto": resposta.get("produto"),
                           "csv": None, "aguardando": False, "iniciado": False, "encerrado": False}
        ensaio = self.ensaio
        fim = time.monotonic() + resposta["pre_roll_s"]
        self.preparo = {"fase": "referencia", "ate": fim}
        while True:
            if paradas != self.paradas:
                return "Início cancelado."
            if ensaio["falha"]:
                return f"A câmera falhou antes do início ({ensaio['falha']}). Ensaio bloqueado."
            motivo = self._motivo_da_bancada()
            if motivo:
                return motivo
            if self.ensaio is not ensaio:
                return "Outro ensaio foi iniciado no Monitor Serial."
            if time.monotonic() >= fim:
                return None
            time.sleep(0.2)

    def _desistir_da_camera(self):
        with self.trava:
            e = self.ensaio
            if e and e["modo"] == "com" and not e["encerrado"]:
                e["encerrado"] = True
                self.termica.encerrar("CAMERA_FALHOU" if e["falha"] else "CANCELADO")
            if e and not e["iniciado"]:
                self.ensaio = None

    # ---------- Chamado pelas threads HTTP ----------
    def conectado(self):
        return self.visto is not None and time.monotonic() - self.visto < SEM_CONTATO

    def retrato(self):
        with self.trava:
            conectado = self.conectado()
            status = self.status if conectado else None
            ativo = bool(status) and status.get("state") in ESTADOS_ATIVOS
            return {"conectado": conectado, "erro_porta": self.erro_porta, "status": status,
                    "medidas": self.medidas if ativo else None, "ativo": ativo,
                    "eventos": list(self.eventos), "ultimo_csv": self.ultimo_csv,
                    "parando": bool(self.parar_ate), "aviso_stop": self.aviso_stop,
                    "aviso_camera": self.aviso_camera, "camera": self._retrato_camera(),
                    "preparo": self._retrato_preparo(),
                    "termica": {k: self.ensaio.get(k) for k in ("modo", "sessao", "falha", "veredito", "produto")}
                    if self.ensaio else None}

    def _retrato_camera(self):
        return self.termica.retrato() if self.termica else {"servico_ok": False, "gravando": False,
                                                            "erro": "Painel aberto sem câmera."}

    def _retrato_preparo(self):
        p = self.preparo
        if not p:
            return None
        return {"fase": p["fase"], "resta_s": None if p["ate"] is None else max(0, round(p["ate"] - time.monotonic()))}

    def motivo_para_nao_iniciar(self):
        if self.preparo:
            return "Preparando o ensaio."
        return self._motivo_da_bancada()

    def motivo_da_camera(self):
        """Impede um ensaio com analise termica; sem camera ainda e possivel."""
        if not self.termica:
            return "Painel aberto sem câmera."
        c = self.termica.retrato()
        if c["gravando"]:
            return "A câmera ainda está finalizando o ensaio anterior."
        if not c["servico_ok"]:
            return f"Câmera indisponível: {c['erro']}."
        return None

    def _motivo_da_bancada(self):
        retrato = self.retrato()
        status = retrato["status"]
        if not status:
            return "Sem comunicação com o ESP32."
        if status["safety"]["emergency"] or status["state"] == "EMERGENCY":
            return "Emergência: solte o botão e rearme pela tela da bancada."
        if retrato["ativo"]:
            return "Há um ensaio em andamento."
        if status["state"] != "IDLE":
            return "Bancada ocupada no Monitor Serial: volte ao menu."
        if not status["safety"]["door_closed"]:
            return "Porta aberta."
        if retrato["parando"]:
            return "Parada em andamento."
        return None

    def iniciar(self, tempos, rotulo, sem_camera=False, produto=None):
        """Devolve None se o ensaio comecou, ou o motivo da recusa."""
        if not self.trava_inicio.acquire(blocking=False):
            return "Já há um início em andamento."
        try:
            motivo = self.motivo_para_nao_iniciar() or (None if sem_camera else self.motivo_da_camera())
            if motivo:
                return motivo
            self.aviso_stop = self.aviso_camera = None
            paradas = self.paradas
            if sem_camera:
                rotulo = f"{rotulo[:28]} {MARCA_SEM_TERMICA}".strip()
                with self.trava:
                    self.ensaio = {"modo": "sem", "sessao": None, "falha": None, "veredito": None,
                                   "csv": None, "aguardando": False, "iniciado": False, "encerrado": False}
            else:
                motivo = self._preparar_camera(tempos, rotulo, paradas, produto)
                if motivo:
                    self._desistir_da_camera()
                    return motivo
            with self.trava:
                ensaio = self.ensaio
                if not ensaio or ensaio["iniciado"]:
                    return "Outro ensaio foi iniciado no Monitor Serial."
                ensaio["aguardando"] = True
            self.preparo = {"fase": "iniciando", "ate": None}
            erro = self._pedir(Pedido(tempos, rotulo, paradas))
            if erro:
                self._desistir_da_camera()
                return erro
            with self.trava:
                falha = ensaio["falha"]
            if falha:   # a camera falhou enquanto o START era enviado
                self._parar_por_camera(falha)
                return f"A câmera falhou durante o início ({falha}). O painel mandou PARAR."
            return None
        finally:
            self.preparo = None
            self.trava_inicio.release()

    def rearmar(self):
        """Devolve None se rearmou, ou o motivo da recusa."""
        status = self.retrato()["status"]
        if not status:
            return "Sem comunicação com o ESP32."
        if status["state"] != "EMERGENCY":
            return "Não há emergência para rearmar."
        if status["safety"]["emergency"]:
            return "O botão de emergência ainda está acionado."
        return self._pedir(Pedido(None, "", self.paradas))

    def _pedir(self, pedido):
        self.pedidos.put(pedido)
        if not pedido.pronto.wait(ESPERA_PEDIDO):
            pedido.concluir("O painel não respondeu a tempo.")
        return pedido.erro

    def parar(self):
        self.paradas += 1
        self.aviso_stop = None
        self.parar_ate = time.monotonic() + PRAZO_STOP


def validar_tempos(valor):
    if (not isinstance(valor, list) or len(valor) != 6
            or not all(type(t) is int and 1 <= t <= TOTAL_MAX_S for t in valor)
            or sum(valor) > TOTAL_MAX_S):
        raise ValueError("Informe 6 tempos inteiros >= 1 s, com soma de até 900 s.")
    return valor


class PaginaPainel(servidor.Pagina):
    painel = None   # definido em criar_servidor()

    def log_message(self, formato, *args):
        if "/api/estado" not in str(args[0] if args else ""):
            super().log_message(formato, *args)

    def local(self):
        """Navegador do proprio Raspberry, acessando por localhost.

        O nome no cabecalho Host tambem e conferido para outro site nao
        conseguir usar o navegador da bancada (DNS rebinding).
        """
        nome = urlsplit("//" + self.headers.get("Host", "")).hostname
        return self.client_address[0] in ENDERECOS_LOCAIS and nome in NOMES_LOCAIS

    def do_GET(self):
        rota = urlsplit(self.path).path
        if rota in ("/", "/painel.html"):
            self.responder(200, (servidor.PASTA / "painel.html").read_bytes(), "text/html; charset=utf-8")
        elif rota == "/resultados":
            self.responder(200, (servidor.PASTA / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif rota == "/api/estado":
            retrato = self.painel.retrato()
            retrato["local"] = self.local()
            retrato["bloqueio"] = self.painel.motivo_para_nao_iniciar()
            retrato["bloqueio_camera"] = self.painel.motivo_da_camera()
            self.json(200, retrato)
        elif rota == "/produtos":
            self.responder(200, (servidor.PASTA / "produtos.html").read_bytes(), "text/html; charset=utf-8")
        elif rota in ("/api/camera/previa", "/api/produtos") or rota.startswith("/api/produtos/"):
            self.produtos_get(rota)
        elif rota == "/api/camera/imagem":
            # Repassa a imagem: o servico da camera so atende o proprio Raspberry
            try:
                if not (self.painel.termica and self.painel.termica.ocupada()):
                    raise CameraErro("sem gravação em andamento")
                self.responder(200, self.painel.termica.cliente.imagem(), "image/jpeg")
            except CameraErro as erro:
                self.json(404, {"erro": str(erro)})
        else:
            super().do_GET()

    def produtos_get(self, rota):
        """Editor de produtos e previa: so na tela da bancada. Repassa ao servico da camera."""
        if not self.local():
            return self.json(403, {"erro": "Só na tela da bancada (localhost)."})
        cliente = self.painel.termica.cliente if self.painel.termica else None
        if cliente is None:
            return self.json(503, {"erro": "Painel aberto sem câmera."})
        try:
            if rota == "/api/camera/previa":
                return self.responder(200, cliente.previa(), "image/jpeg")
            if rota == "/api/produtos":
                return self.json(200, cliente.produtos())
            ident = rota[len("/api/produtos/"):]
            if not NOME_PRODUTO.fullmatch(ident):
                return self.json(400, {"erro": "Produto inválido."})
            return self.json(200, cliente.produto(ident))
        except CameraErro as erro:
            self.json(erro.codigo if erro.codigo in (400, 404, 502, 503) else 502, {"erro": str(erro), "abrindo": erro.codigo == 503})

    def produtos_post(self, rota, corpo):
        if not self.local():
            return self.json(403, {"erro": "Só é possível alterar produtos pela tela da bancada (localhost)."})
        cliente = self.painel.termica.cliente if self.painel.termica else None
        if cliente is None:
            return self.json(503, {"erro": "Painel aberto sem câmera."})
        try:
            if rota == "/api/produtos":
                return self.json(200, cliente.salvar_produto(corpo))
            ident = rota[len("/api/produtos/"):-len("/apagar")]
            if not NOME_PRODUTO.fullmatch(ident):
                return self.json(400, {"erro": "Produto inválido."})
            if corpo.get("confirmo") is not True:
                return self.json(400, {"erro": "Falta a confirmação."})
            return self.json(200, cliente.apagar_produto(ident))
        except CameraErro as erro:
            self.json(erro.codigo if erro.codigo in (400, 404) else 502, {"erro": str(erro)})

    def do_POST(self):
        rota = urlsplit(self.path).path
        de_produto = rota == "/api/produtos" or (rota.startswith("/api/produtos/") and rota.endswith("/apagar"))
        if rota not in ("/api/iniciar", "/api/parar", "/api/rearmar") and not de_produto:
            return super().do_POST()
        # Exigir JSON e a mesma origem impede comandos disparados por outro site
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self.json(415, {"erro": "Envie JSON."})
        origem = self.headers.get("Origin")
        if origem and urlsplit(origem).netloc != self.headers.get("Host"):
            return self.json(403, {"erro": "Origem não permitida."})
        try:
            tamanho = int(self.headers.get("Content-Length", ""))
            if not 0 < tamanho <= (TAMANHO_PRODUTO if de_produto else 2000):
                raise ValueError
            corpo = json.loads(self.rfile.read(tamanho))
            if not isinstance(corpo, dict):
                raise ValueError
        except ValueError:
            self.close_connection = True
            return self.json(400, {"erro": "Pedido inválido."})

        if de_produto:
            return self.produtos_post(rota, corpo)
        if rota == "/api/parar":     # parar e aceito de qualquer lugar
            print(f"STOP pedido por {self.client_address[0]}", flush=True)
            self.painel.parar()
            return self.json(202, {})
        if not self.local():
            return self.json(403, {"erro": "Só é possível iniciar ou rearmar pela tela da bancada (localhost)."})
        if corpo.get("confirmo") is not True:
            return self.json(400, {"erro": "Falta a confirmação."})
        if rota == "/api/rearmar":
            erro = self.painel.rearmar()
            return self.json(409, {"erro": erro}) if erro else self.json(200, {})
        try:
            tempos = validar_tempos(corpo.get("tempos"))
        except ValueError as erro:
            return self.json(400, {"erro": str(erro)})
        sem_camera = corpo.get("sem_camera") is True
        if sem_camera and corpo.get("confirmo_sem_camera") is not True:
            return self.json(400, {"erro": "Falta confirmar o ensaio sem análise térmica."})
        produto = corpo.get("produto") or None
        if produto is not None and not (isinstance(produto, str) and NOME_PRODUTO.fullmatch(produto)):
            return self.json(400, {"erro": "Produto inválido."})
        erro = self.painel.iniciar(tempos, str(corpo.get("rotulo", ""))[:40], sem_camera, None if sem_camera else produto)
        if erro:
            return self.json(409, {"erro": erro})
        self.json(200, {})


def criar_servidor(painel, host, porta):
    pagina = type("PaginaDoPainel", (PaginaPainel,), {"painel": painel})
    return ThreadingHTTPServer((host, porta), pagina)


def main():
    ap = argparse.ArgumentParser(description="Painel web da bancada de nobreak")
    ap.add_argument("--host", default="0.0.0.0", help="127.0.0.1 bloqueia o acesso pela rede")
    ap.add_argument("--porta", type=int, default=8080, help="porta da pagina")
    ap.add_argument("--serial", default="/dev/ttyAMA0", help="porta serial do ESP32")
    ap.add_argument("--camera", default="http://127.0.0.1:8000", help="servico da camera termica")
    args = ap.parse_args()

    # docker stop envia SIGTERM: tratar como Ctrl+C para encerrar do mesmo jeito
    signal.signal(signal.SIGTERM, signal.default_int_handler)

    servidor.DADOS.mkdir(exist_ok=True)
    http = criar_servidor(None, args.host, args.porta)
    painel = Painel(lambda: serial.Serial(args.serial, BAUD, timeout=0.1, write_timeout=1),
                    Termica(ClienteCamera(args.camera)))
    http.RequestHandlerClass.painel = painel
    leitor = threading.Thread(target=painel.rodar, daemon=True)
    leitor.start()
    threading.Thread(target=painel.vigiar_camera, daemon=True).start()
    print(f"Painel: http://localhost:{args.porta} (Ctrl+C para sair)", flush=True)
    if args.host != "127.0.0.1":
        print("Pela rede (sem senha): ver e parar. Iniciar e rearmar so na tela da bancada.", flush=True)
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrando. Um ensaio iniciado pelo painel para em cerca de 3 s.")
    finally:
        painel.encerrar.set()
        leitor.join(timeout=3)


if __name__ == "__main__":
    main()
