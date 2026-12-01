"""Ensaio completo com ESP32 SIMULADO (sem hardware): mesma receita, eventos, logs e analise do ensaio real.

    python3.10 -m modos.ensaio_simulado --receita rapido                  # camera real + ESP32 simulado
    python3.10 -m modos.ensaio_simulado --receita rapido --sem-camera     # tudo simulado (teste no PC)
Sem --receita usa as variaveis de ambiente (TEMPOS_MS etc.).
"""
import argparse

from ensaio import config, receita as rc
from ensaio.camera import Gravador, GravadorFalso
from ensaio.esp32 import Esp32Simulado
from ensaio.orquestra import executar_ensaio


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receita", help="nome em receitas/ (sem .json)")
    ap.add_argument("--test-id", default=config.TEST_ID)
    ap.add_argument("--placa", default=None, help="identificacao da placa ensaiada")
    ap.add_argument("--sem-camera", action="store_true", help="usa camera sintetica")
    args = ap.parse_args()

    r = rc.carregar(args.receita) if args.receita else rc.da_config()
    g = GravadorFalso() if args.sem_camera else Gravador()
    esp = Esp32Simulado()
    try:
        g.iniciar()
        executar_ensaio(g, esp, "simulado", r, args.test_id, args.placa,
                        "falsa" if args.sem_camera else "real")
    finally:
        esp.fechar()
        g.encerrar()


if __name__ == "__main__":
    main()
