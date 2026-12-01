"""
Cliente do ESP32 da bancada de nobreak (protocolo JSON Lines, ver bancada_comm.c).

* Esp32Uart      -> ESP32 real pela UART.
* Esp32Simulado  -> imita o firmware (mesmos eventos, telemetria e tabela de reles), sem hardware.

Interface comum:
    ping(), configurar(tempos_ms, telemetria_ms), status(), iniciar(test_id), parar(),
    monitorar(limite_s) -> "TEST_FINISHED" | "TEST_ABORTED" | None,
    escutar(segundos), fechar()
Callbacks (opcionais): on_evento(nome, dados) e on_telemetria(dados).
"""
import json
import time

TOTAL_ETAPAS = 6
EVENTOS_FINAIS = ("TEST_FINISHED", "TEST_ABORTED")

# Tabela fixa do firmware (bancada_ensaio.c): (rele_rede, rele_carga) por etapa 0..5
ETAPA_RELES = [
    (True, False),   # 0 baseline / estabilizacao
    (True, False),   # 1 rede sem carga
    (True, True),    # 2 rede com carga
    (False, True),   # 3 bateria com carga (rede retirada)
    (True, True),    # 4 rede restaurada com carga
    (True, False),   # 5 rede sem carga final
]


class Esp32Erro(Exception):
    pass


class _Base:
    on_evento = None
    on_telemetria = None
    cancelar = None          # threading.Event opcional: ao ser ligado, monitorar() envia STOP
    _stop_enviado = False

    def _checar_cancelar(self):
        """Se pediram cancelamento durante o ensaio, manda STOP uma vez (idempotente no firmware)."""
        if self.cancelar is not None and self.cancelar.is_set() and not self._stop_enviado:
            self._stop_enviado = True
            print("Cancelamento pedido: enviando STOP.")
            try:
                self.parar()
            except Esp32Erro as e:
                print("Aviso: STOP falhou:", e)

    def _cancelado(self):
        return self.cancelar is not None and self.cancelar.is_set()

    def _evento(self, nome, dados):
        print("EVENT: %s etapa=%s t=%s ms" % (nome, dados.get("step"), dados.get("elapsed_ms")))
        if self.on_evento:
            self.on_evento(nome, dados)

    def _telemetria(self, dados):
        if self.on_telemetria:
            self.on_telemetria(dados)

    def fechar(self):
        pass


# --------------------------------------------------------------------------- UART real
class Esp32Uart(_Base):
    TIMEOUT_COMANDO = 3.0

    def __init__(self, porta, baud):
        import serial
        self._serial = serial
        self.s = serial.Serial(porta, baud, timeout=0.2)
        self._id = 0
        print("UART aberta em", porta)

    def _enviar(self, msg):
        texto = json.dumps(msg, separators=(",", ":")) + "\n"
        self.s.write(texto.encode("utf-8"))
        self.s.flush()
        print("TX:", texto.strip())

    def _receber(self):
        linha = self.s.readline()
        if not linha:
            return None
        try:
            d = json.loads(linha.decode("utf-8"))
            return d if isinstance(d, dict) else None
        except (UnicodeDecodeError, ValueError):
            return None

    def _tratar(self, r):
        """Despacha TELEMETRY/EVENT. Retorna o nome do evento (ou None)."""
        tipo = r.get("type")
        if tipo == "TELEMETRY":
            self._telemetria(r.get("data", {}))
        elif tipo == "EVENT":
            d = r.get("data", {})
            self._evento(d.get("event"), d)
            return d.get("event")
        return None

    def _executar(self, tipo, dados=None, test_id=None, esperado="ACK"):
        self._id += 1
        msg = {"v": 1, "type": tipo, "id": self._id}
        if dados is not None:
            msg["data"] = dados
        if test_id is not None:
            msg["test_id"] = test_id
        self._enviar(msg)
        limite = time.monotonic() + self.TIMEOUT_COMANDO
        while time.monotonic() < limite:
            r = self._receber()
            if r is None:
                continue
            if r.get("type") in ("TELEMETRY", "EVENT"):
                self._tratar(r)
                continue
            if r.get("id") != self._id:
                continue
            if r.get("type") == "ERROR":
                raise Esp32Erro("%s recusado: %s" % (tipo, r.get("data")))
            if r.get("type") != esperado or r.get("v") != 1:
                raise Esp32Erro("resposta inesperada a %s: %s" % (tipo, r))
            if esperado == "ACK":
                d = r.get("data", {})
                if d.get("status") != "OK" or d.get("command") != tipo:
                    raise Esp32Erro("ACK inconsistente: %s" % r)
            print("%s confirmado!" % tipo)
            return r
        raise Esp32Erro("timeout aguardando %s de %s" % (esperado, tipo))

    def ping(self):
        self._executar("PING")

    def configurar(self, tempos_ms, telemetria_ms):
        self._executar("CONFIG", {"steps_ms": tempos_ms, "telemetry_ms": telemetria_ms})

    def status(self):
        return self._executar("GET_STATUS", esperado="STATUS").get("data", {})

    def iniciar(self, test_id):
        self._executar("START", test_id=test_id)

    def parar(self):
        self._executar("STOP")

    def monitorar(self, limite_s):
        fim = time.monotonic() + limite_s
        while time.monotonic() < fim:
            self._checar_cancelar()
            r = self._receber()
            if r is None:
                continue
            nome = self._tratar(r)
            if nome in EVENTOS_FINAIS:
                return nome
        print("Tempo limite de monitoramento atingido")
        return None

    def escutar(self, segundos):
        fim = time.monotonic() + segundos
        while time.monotonic() < fim and not self._cancelado():
            r = self._receber()
            if r is not None:
                self._tratar(r)

    def fechar(self):
        self.s.close()


# --------------------------------------------------------------------------- simulado
class Esp32Simulado(_Base):
    """Imita o firmware: CONFIGURED -> RUNNING -> FINISHED/ABORTED, com a mesma tabela de reles."""

    def __init__(self):
        self.estado = "IDLE"
        self.tempos = None
        self.tele_ms = 1000
        self.etapa = 0
        self._t_ini = 0.0
        self._abortar = False
        self._prox_tele = 0.0
        self._seq = 0
        print("[esp32 simulado] sem UART; eventos gerados pela receita.")

    def ping(self):
        print("PING confirmado! (simulado)")

    def configurar(self, tempos_ms, telemetria_ms):
        if len(tempos_ms) != TOTAL_ETAPAS or any(t < 100 for t in tempos_ms):
            raise Esp32Erro("receita invalida: %s" % tempos_ms)
        self.tempos, self.tele_ms, self.estado = list(tempos_ms), telemetria_ms, "CONFIGURED"
        print("CONFIG confirmado! (simulado)")

    def status(self):
        return {"state": self.estado, "configured": self.tempos is not None,
                "steps_ms": self.tempos, "telemetry_ms": self.tele_ms}

    def iniciar(self, test_id):
        if self.estado != "CONFIGURED":
            raise Esp32Erro("START so e aceito em CONFIGURED (estado: %s)" % self.estado)
        self.estado, self.etapa, self._abortar = "RUNNING", 0, False
        self._t_ini = time.monotonic()
        self._prox_tele = 0.0
        print("START confirmado! (simulado)")
        self._evento("TEST_STARTED", self._dados_evento(0))

    def parar(self):
        if self.estado == "RUNNING":
            self._abortar = True

    # -- internos
    def _elapsed_ms(self):
        return int((time.monotonic() - self._t_ini) * 1000)

    def _dados_evento(self, etapa):
        return {"event": None, "state": self.estado, "step": etapa, "elapsed_ms": self._elapsed_ms()}

    def _emitir(self, nome, etapa):
        d = self._dados_evento(etapa)
        d["event"] = nome
        self._evento(nome, d)

    def _tick(self):
        """Avanca a maquina de estados. Retorna evento final ou None."""
        if self.estado != "RUNNING":
            return None
        if self._abortar:
            self.estado = "ABORTED"
            self._emitir("TEST_ABORTED", self.etapa)
            return "TEST_ABORTED"
        limite_etapa = sum(self.tempos[: self.etapa + 1])
        if self._elapsed_ms() >= limite_etapa:
            self.etapa += 1
            if self.etapa >= TOTAL_ETAPAS:
                self.estado = "FINISHED"
                self._emitir("TEST_FINISHED", TOTAL_ETAPAS - 1)
                return "TEST_FINISHED"
            self._emitir("STEP_STARTED", self.etapa)
        return None

    def _telemetria_tick(self):
        agora = time.monotonic()
        if agora < self._prox_tele:
            return
        self._prox_tele = agora + self.tele_ms / 1000.0
        rodando = self.estado == "RUNNING"
        rede, carga = ETAPA_RELES[self.etapa] if rodando else (False, False)
        self._seq += 1
        self._telemetria({
            "uptime_ms": int(agora * 1000), "state": self.estado, "step": self.etapa if rodando else 0,
            "relays": {"available": True, "grid": rede, "load": carga},
            "input_ac": {"valid": True, "simulated": True, "voltage_v": 220.0 if rede else 0.0,
                         "current_a": 1.2 if (rede and carga) else 0.1},
            "output_ac": {"valid": True, "simulated": True, "voltage_v": 220.0 if rodando else 0.0,
                          "current_a": 1.0 if carga else 0.0},
            "battery": {"valid": True, "simulated": True, "voltage_v": 12.2 if (rodando and not rede) else 12.8},
        })

    def monitorar(self, limite_s):
        fim = time.monotonic() + limite_s
        while time.monotonic() < fim:
            self._checar_cancelar()
            self._telemetria_tick()
            final = self._tick()
            if final:
                return final
            time.sleep(0.02)
        print("Tempo limite de monitoramento atingido")
        return None

    def escutar(self, segundos):
        fim = time.monotonic() + segundos
        while time.monotonic() < fim and not self._cancelado():
            self._telemetria_tick()
            time.sleep(0.05)
