#!/usr/bin/env python3
"""Configura, inicia e acompanha um ensaio pela UART, e salva o CSV.

ATENCAO: o START energiza a bancada. Rode somente junto a ela.
  python3 controlar.py                        -> ensaio padrao (125 s)
  python3 controlar.py --rapido               -> ensaio rapido (8 s)
  python3 controlar.py --tempos 5 10 40 40 20 10
  python3 controlar.py --rotulo placa-01      -> identificacao no nome do CSV
  python3 controlar.py --porta COM5           -> outra porta

Ctrl+C para o ensaio. Enquanto o ensaio dura, o script envia PING a cada 1 s:
se ele for encerrado ou a UART cair, o ESP32 para o ensaio sozinho em cerca
de 3 s. Isso NAO substitui o botao de emergencia.

Nao rode junto com o receber_uart.py: so um programa pode usar a porta.
"""
import argparse
import json
import signal
import time

import serial

from receber_uart import BAUD, EVENTOS_FINAIS, Receptor

TEMPOS_PADRAO = [5, 10, 40, 40, 20, 10]
TEMPOS_RAPIDO = [1, 1, 2, 2, 1, 1]
ESTADOS_ATIVOS = ("STARTING", "RUNNING", "STOPPING", "PAUSED")
INTERVALO_PING = 1.0     # o ESP32 para o ensaio apos 3 s sem mensagem
ESPERA_RESPOSTA = 2.0
TENTATIVAS = 3
SEM_DADOS_AVISO = 5.0


class SemResposta(Exception):
    pass


class Controlador:
    def __init__(self, porta, receptor):
        self.porta = porta
        self.receptor = receptor
        self.sobra = b""
        self.ultimo_id = 0
        self.respostas = {}      # id -> ACK, STATUS ou ERROR
        self.terminou = False    # chegou TEST_FINISHED ou TEST_ABORTED
        self.estado = None       # ultimo estado informado numa resposta
        self.ultimo_recebido = time.monotonic()
        self.parar_pedido = False
        # Para o diagnostico quando o ESP32 nao responde
        self.bytes_recebidos = 0
        self.mensagens_esp = 0   # EVENT ou TELEMETRY
        self.eco = False         # recebeu de volta o proprio comando

    def enviar(self, tipo, dados=None):
        self.ultimo_id += 1
        mensagem = {"v": 1, "id": self.ultimo_id, "type": tipo}
        if dados is not None:
            mensagem["data"] = dados
        self.porta.write((json.dumps(mensagem, separators=(",", ":")) + "\n").encode())
        return self.ultimo_id

    def ler(self):
        """Processa o que chegou; espera no maximo o timeout da porta."""
        # Nao usa readline(): com timeout curto ele devolveria linhas pela metade
        chegou = self.porta.read(self.porta.in_waiting or 1)
        self.bytes_recebidos += len(chegou)
        self.sobra += chegou
        *linhas, self.sobra = self.sobra.split(b"\n")
        for bruta in linhas:
            linha = bruta.decode("utf-8", errors="replace").strip()
            if linha:
                self.tratar(linha)

    def tratar(self, linha):
        self.ultimo_recebido = time.monotonic()
        try:
            mensagem = json.loads(linha)
            tipo = mensagem["type"]
            if tipo in ("PING", "GET_STATUS", "CONFIG", "START", "STOP", "REARM"):
                self.eco = True
                return
            if tipo in ("EVENT", "TELEMETRY"):
                self.mensagens_esp += 1
            if tipo in ("ACK", "STATUS", "ERROR"):
                self.respostas[mensagem["id"]] = mensagem
                if tipo != "ERROR":
                    self.estado = mensagem["data"]["state"]
                elif mensagem["id"] == 0:
                    print("ESP32 recusou uma mensagem:", mensagem["data"]["message"])
                return
            final = tipo == "EVENT" and mensagem["data"]["event"] in EVENTOS_FINAIS
        except (ValueError, KeyError, TypeError):
            print("Mensagem invalida:", linha)
            return
        self.receptor.processar(linha)
        if final:
            self.terminou = True

    def comando(self, tipo, dados=None, tentativas=TENTATIVAS):
        """Envia e espera a resposta. O START nunca deve ser repetido."""
        for _ in range(tentativas):
            numero = self.enviar(tipo, dados)
            limite = time.monotonic() + ESPERA_RESPOSTA
            while time.monotonic() < limite:
                self.ler()
                if numero in self.respostas:
                    return self.respostas.pop(numero)
        raise SemResposta(tipo)

    def exigir(self, tipo, dados=None, tentativas=TENTATIVAS):
        resposta = self.comando(tipo, dados, tentativas)
        if resposta["type"] == "ERROR":
            raise RuntimeError(f"{tipo} recusado: {resposta['data']['message']}")
        return resposta

    def diagnostico(self):
        """Explica a falta de resposta a partir do que chegou pela porta."""
        if self.eco:
            return """Os proprios comandos voltaram: o TX do Raspberry (pino 8) esta ligado
no RX dele (pino 10), ou os dois fios estao em curto."""
        if self.mensagens_esp:
            return """O Raspberry RECEBE do ESP32, mas o comando nao e respondido. Confira:
  1. se o firmware novo foi gravado no ESP32;
  2. o fio do pino fisico 8 do Raspberry ate o GPIO 16 do ESP32;
  3. pinctrl get 14 deve mostrar TXD0."""
        if self.bytes_recebidos:
            return f"""Chegaram {self.bytes_recebidos} bytes sem nenhuma mensagem valida. Confira o GND,
os fios e se outro programa ou o console serial usa a porta."""
        return """Nada chegou pela porta. Fora de um ensaio, o ESP32 so envia dados ao
responder a um comando ou quando a porta da bancada muda. Confira:
  1. se o firmware novo foi gravado no ESP32;
  2. pino fisico 8 -> GPIO 16, pino fisico 10 -> GPIO 17 e pino 6 -> GND;
  3. pinctrl get 14,15 deve mostrar TXD0 e RXD0;
  4. para testar ESP32 -> Raspberry: rode receber_uart.py e abra a porta
     da bancada; deve aparecer DOOR_OPENED."""

    def preparar(self, tempos_s):
        self.porta.write(b"\n")  # descarta restos de uma linha anterior
        status = self.exigir("GET_STATUS")["data"]
        porta = "fechada" if status["safety"]["door_closed"] else "ABERTA"
        emergencia = "ACIONADA" if status["safety"]["emergency"] else "solta"
        print(f"ESP32 respondeu: estado {status['state']}, porta {porta}, emergencia {emergencia}")
        self.exigir("CONFIG", {"steps_ms": [t * 1000 for t in tempos_s]})

    def iniciar(self):
        self.terminou = False
        try:
            self.exigir("START", tentativas=1)
        except SemResposta:
            # O START pode ter chegado e so a resposta se perdido
            print("START sem resposta: enviando STOP.")
            self.comando("STOP")
            raise

    def acompanhar(self):
        """Mantem o heartbeat ate o ensaio acabar."""
        self.estado = None
        self.ultimo_recebido = time.monotonic()
        proximo_ping = 0.0
        proximo_stop = 0.0
        parada_confirmada = False
        stops = set()
        avisou = False
        while not self.terminou:
            agora = time.monotonic()
            # Repete o STOP ate a confirmacao; o ESP32 aceita repeticoes
            if self.parar_pedido and not parada_confirmada and agora >= proximo_stop:
                stops.add(self.enviar("STOP"))
                proximo_stop = agora + INTERVALO_PING
            if agora >= proximo_ping:
                self.enviar("PING")
                proximo_ping = agora + INTERVALO_PING
            self.ler()
            if stops & self.respostas.keys():
                parada_confirmada = True
            self.respostas.clear()
            # Caso o evento final se perca, o estado das respostas encerra
            if self.estado is not None and self.estado not in ESTADOS_ATIVOS:
                print(f"Ensaio encerrado (estado {self.estado}).")
                return
            sem_dados = time.monotonic() - self.ultimo_recebido > SEM_DADOS_AVISO
            if sem_dados and not avisou:
                print("ATENCAO: sem dados do ESP32. Verifique a bancada no local.")
            avisou = sem_dados
            if sem_dados and self.parar_pedido:
                return


def main():
    ap = argparse.ArgumentParser(description="Comanda um ensaio da bancada pela UART")
    ap.add_argument("--porta", default="/dev/ttyAMA0")
    ap.add_argument("--rotulo", default="", help="identificacao no nome do CSV")
    grupo = ap.add_mutually_exclusive_group()
    grupo.add_argument("--rapido", action="store_true", help="ensaio de 8 s")
    grupo.add_argument("--tempos", type=int, nargs=6, metavar="S",
                       help="tempo das 6 etapas, em segundos")
    args = ap.parse_args()
    tempos = args.tempos or (TEMPOS_RAPIDO if args.rapido else TEMPOS_PADRAO)

    receptor = Receptor(args.rotulo)
    try:
        with serial.Serial(args.porta, BAUD, timeout=0.1, write_timeout=1) as porta:
            controlador = Controlador(porta, receptor)
            controlador.preparar(tempos)

            print(f"Tempos (s): {' '.join(map(str, tempos))} | total {sum(tempos)} s")
            print("O inicio ENERGIZA a bancada. Confira se ninguem esta mexendo nela.")
            if input("Digite 'i' e Enter para iniciar: ").strip().lower() != "i":
                print("Cancelado.")
                return 0

            def pedir_parada(_sinal, _quadro):
                if controlador.parar_pedido:
                    raise KeyboardInterrupt  # segundo Ctrl+C: sai
                controlador.parar_pedido = True
                print("\nParando o ensaio... (Ctrl+C de novo para sair)")

            porta.reset_input_buffer()  # mensagens acumuladas durante a pergunta
            controlador.sobra = b""
            signal.signal(signal.SIGINT, pedir_parada)
            controlador.iniciar()
            print("Ensaio iniciado. Ctrl+C para parar.")
            controlador.acompanhar()
    except SemResposta as erro:
        print(f"ESP32 nao respondeu ao {erro} (porta {args.porta}).")
        print(controlador.diagnostico())
        return 1
    except (RuntimeError, serial.SerialException) as erro:
        print("Erro:", erro)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nSaindo. Sem o heartbeat, o ESP32 para um ensaio em andamento em cerca de 3 s.")
        return 1
    finally:
        receptor.salvar_ensaio()  # guarda o que chegou de um ensaio incompleto
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
