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

Este programa envia o heartbeat: se ele for encerrado ou a UART cair, o ESP32
para em cerca de 3 s um ensaio iniciado por aqui. Fechar o navegador NAO para
o ensaio. Nada disto substitui o botao de emergencia.

Precisa do pyserial. Nao rode junto com controlar.py nem receber_uart.py.
"""
import argparse
import json
import queue
import threading
import time
from collections import deque
from datetime import datetime
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

import serial

import servidor
from controlar import ESTADOS_ATIVOS, Controlador, SemResposta
from receber_uart import BAUD, EVENTOS_FINAIS, Receptor

INTERVALO_STATUS = 1.0   # tambem e o heartbeat: o ESP32 tolera 3 s
SEM_CONTATO = 3.5        # sem mensagem por este tempo: ESP32 desconectado
PRAZO_STOP = 10.0
VALIDADE_PEDIDO = 3.0    # um pedido de inicio velho nunca e executado
ESPERA_PEDIDO = 20.0
TOTAL_MAX_S = 900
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

    def __init__(self, abrir_porta):
        self.abrir_porta = abrir_porta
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
        self.ultimo_csv = None
        self.paradas = 0
        self.parar_ate = 0.0         # repetir STOP ate este instante

    # ---------- Chamado pela thread da serial ----------
    def anotar_telemetria(self, dados):
        with self.trava:
            self.visto = time.monotonic()
            self.medidas = {k: dados.get(k) for k in ("input_ac", "output_ac", "battery", "test_ms")}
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
                    "parando": bool(self.parar_ate), "aviso_stop": self.aviso_stop}

    def motivo_para_nao_iniciar(self):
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

    def iniciar(self, tempos, rotulo):
        """Devolve None se o ensaio comecou, ou o motivo da recusa."""
        motivo = self.motivo_para_nao_iniciar()
        if motivo:
            return motivo
        self.aviso_stop = None
        return self._pedir(Pedido(tempos, rotulo, self.paradas))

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
            self.json(200, retrato)
        else:
            super().do_GET()

    def do_POST(self):
        rota = urlsplit(self.path).path
        if rota not in ("/api/iniciar", "/api/parar", "/api/rearmar"):
            return super().do_POST()
        # Exigir JSON e a mesma origem impede comandos disparados por outro site
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self.json(415, {"erro": "Envie JSON."})
        origem = self.headers.get("Origin")
        if origem and urlsplit(origem).netloc != self.headers.get("Host"):
            return self.json(403, {"erro": "Origem não permitida."})
        try:
            tamanho = int(self.headers.get("Content-Length", ""))
            if not 0 < tamanho <= 2000:
                raise ValueError
            corpo = json.loads(self.rfile.read(tamanho))
            if not isinstance(corpo, dict):
                raise ValueError
        except ValueError:
            self.close_connection = True
            return self.json(400, {"erro": "Pedido inválido."})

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
        erro = self.painel.iniciar(tempos, str(corpo.get("rotulo", ""))[:40])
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
    args = ap.parse_args()

    servidor.DADOS.mkdir(exist_ok=True)
    http = criar_servidor(None, args.host, args.porta)
    painel = Painel(lambda: serial.Serial(args.serial, BAUD, timeout=0.1, write_timeout=1))
    http.RequestHandlerClass.painel = painel
    leitor = threading.Thread(target=painel.rodar, daemon=True)
    leitor.start()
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
