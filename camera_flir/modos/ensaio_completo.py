"""Ensaio completo REAL: camera FLIR + ESP32 pela UART.

    python3.10 -m modos.ensaio_completo --receita completo --placa P07
Sem --receita usa as variaveis de ambiente (TEMPOS_MS etc.).
"""
import argparse

from ensaio import config, receita as rc
from ensaio.camera import Gravador
from ensaio.esp32 import Esp32Uart
from ensaio.orquestra import executar_ensaio


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receita", help="nome em receitas/ (sem .json)")
    ap.add_argument("--test-id", default=config.TEST_ID)
    ap.add_argument("--placa", default=None, help="identificacao da placa ensaiada")
    args = ap.parse_args()

    r = rc.carregar(args.receita) if args.receita else rc.da_config()
    esp = Esp32Uart(config.PORTA_UART, config.BAUD)  # falha cedo se a UART nao existir
    g = None
    try:
        g = Gravador()
        g.iniciar()
        executar_ensaio(g, esp, "uart", r, args.test_id, args.placa, "real")
    finally:
        esp.fechar()
        if g is not None:
            g.encerrar()


if __name__ == "__main__":
    main()
