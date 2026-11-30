#!/usr/bin/env python3
"""Recebe os dados da bancada pela UART e salva um CSV por ensaio.

So le a porta serial: nao envia nada ao ESP32. Precisa do pyserial.
  python3 receber_uart.py                      -> /dev/ttyAMA0
  python3 receber_uart.py COM5                 -> outra porta
  python3 receber_uart.py --rotulo placa-01    -> identificacao no nome do arquivo

/dev/ttyAMA0 e a UART dos GPIO 14/15 no Raspberry Pi 5 (ver
PROTOCOLO_UART.md). No Pi 5, /dev/serial0 costuma ser o conector de 3 pinos.

Os arquivos vao para raspberry/dados/, no mesmo formato da opcao 5 do
firmware, e aparecem na pagina de graficos (servidor.py).
"""
import argparse
import json

import serial

from servidor import CABECALHO_EV, DADOS, salvar

BAUD = 115200
EVENTOS_FINAIS = ("TEST_FINISHED", "TEST_ABORTED")
# Valor da coluna "evento" do CSV
EVENTOS_CSV = {"TEST_PAUSED": 1, "TEST_RESUMED": 2, "EMERGENCY": 3}


def campos_ac(grupo):
    if not grupo.get("valid"):
        return ["0.0", "0.000", "0.0", "0.000", "0.0", "0.00"]  # ver coluna _ok
    return [
        f"{grupo['voltage_v']:.1f}",
        f"{grupo['current_a']:.3f}",
        f"{grupo['power_w']:.1f}",
        f"{grupo['energy_wh'] / 1000:.3f}",
        f"{grupo['frequency_hz']:.1f}",
        f"{grupo['power_factor']:.2f}",
    ]


def campos_bateria(grupo):
    if not grupo.get("valid"):
        return ["0.000", "0.000", "0.00", "0"]
    return [
        f"{grupo['voltage_v']:.3f}",
        f"{grupo['current_a']:.3f}",
        f"{grupo['power_w']:.2f}",
        str(int(grupo["overflow"])),
    ]


def linha_csv(tempo_ms, etapa, rede, carga, medidas, evento):
    entrada = medidas.get("input_ac", {})
    saida = medidas.get("output_ac", {})
    bateria = medidas.get("battery", {})
    campos = [str(tempo_ms), str(etapa), str(int(rede)), str(int(carga))]
    campos += campos_ac(entrada) + campos_ac(saida) + campos_bateria(bateria)
    campos += [str(int(bool(g.get("valid")))) for g in (entrada, saida, bateria)]
    campos.append(str(evento))
    return ",".join(campos)


class Receptor:
    def __init__(self, rotulo):
        self.rotulo = rotulo
        self.limpar()

    def limpar(self):
        self.linhas = []
        self.em_ensaio = False
        self.medidas = {}
        self.ultima_seq = None

    def salvar_ensaio(self):
        if self.linhas:
            texto = "\n".join([CABECALHO_EV] + self.linhas)
            try:
                nome = salvar(self.rotulo, texto)
                print("CSV salvo:", DADOS / nome)
            except (OSError, ValueError) as erro:
                print("ERRO ao salvar o CSV:", erro)
                print(texto)  # para nao perder os dados
        self.limpar()

    def telemetria(self, mensagem):
        d = mensagem["data"]
        seq = mensagem.get("seq")
        if self.ultima_seq is not None and seq != self.ultima_seq + 1:
            print(f"AVISO: telemetria fora de sequencia ({self.ultima_seq} -> {seq})")
        self.ultima_seq = seq
        self.medidas = d
        self.em_ensaio = True

        reles = d["relays"]
        if d["state"] == "RUNNING":  # o CSV so tem amostras das etapas
            self.linhas.append(linha_csv(d["test_ms"], d["step"] + 1,
                                         reles["grid"], reles["load"], d, 0))

        resumo = []
        for nome, chave in (("ENT", "input_ac"), ("SAI", "output_ac"), ("BAT", "battery")):
            g = d[chave]
            if g.get("valid"):
                resumo.append(f"{nome} {g['voltage_v']:.1f}V {g['current_a']:.2f}A")
            else:
                resumo.append(f"{nome} sem leitura")
        print(f"#{seq} {d['state']} etapa {d['step'] + 1} | " + " | ".join(resumo))

    def evento(self, mensagem):
        d = mensagem["data"]
        nome = d["event"]
        print(f"EVENTO {nome} (estado {d['state']}, etapa {d['step'] + 1})")

        if nome == "TEST_STARTED":
            self.salvar_ensaio()  # sobra de um ensaio cujo fim nao chegou
            self.em_ensaio = True
        elif nome in EVENTOS_CSV and self.em_ensaio:
            # Nestes momentos os reles estao abertos; as medidas sao as ultimas recebidas.
            self.linhas.append(linha_csv(d["test_ms"], d["step"] + 1, False, False,
                                         self.medidas, EVENTOS_CSV[nome]))
        elif nome in EVENTOS_FINAIS:
            self.salvar_ensaio()
        elif nome == "OUTPUT_STILL_ON":
            print("ATENCAO: a saida continuou energizada. Confirme com multimetro.")

    def processar(self, linha):
        try:
            mensagem = json.loads(linha)
            if mensagem["type"] == "TELEMETRY":
                self.telemetria(mensagem)
            elif mensagem["type"] == "EVENT":
                self.evento(mensagem)
        except (ValueError, KeyError, TypeError):
            print("Mensagem invalida:", linha)


def main():
    ap = argparse.ArgumentParser(description="Recebe os dados da bancada pela UART")
    ap.add_argument("porta", nargs="?", default="/dev/ttyAMA0")
    ap.add_argument("--rotulo", default="", help="identificacao no nome do CSV")
    args = ap.parse_args()

    receptor = Receptor(args.rotulo)
    try:
        with serial.Serial(args.porta, BAUD, timeout=1) as porta:
            print(f"Aguardando dados em {args.porta} (Ctrl+C para sair)", flush=True)
            while True:
                bruto = porta.readline()
                linha = bruto.decode("utf-8", errors="replace").strip()
                if linha:
                    receptor.processar(linha)
    except serial.SerialException as erro:
        print("Erro na UART:", erro)
    except KeyboardInterrupt:
        pass
    finally:
        receptor.salvar_ensaio()  # guarda o que chegou de um ensaio incompleto


if __name__ == "__main__":
    main()
