"""Grava a camera por N segundos, sem ESP32. Util para posicionar a camera e definir as ROIs.

    python3.10 -m modos.so_camera --duracao 60
    python3.10 -m modos.so_camera --duracao 10 --sem-camera     # camera sintetica (teste)
"""
import argparse
import json
import os
import time

from ensaio import config
from ensaio.camera import Gravador, GravadorFalso


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--duracao", type=float, default=30.0, help="segundos de gravacao")
    ap.add_argument("--test-id", default="SO_CAMERA")
    ap.add_argument("--sem-camera", action="store_true", help="usa camera sintetica")
    args = ap.parse_args()

    g = GravadorFalso() if args.sem_camera else Gravador()
    try:
        g.iniciar()
        pasta, inicio = g.comecar_gravacao(args.test_id)
        with open(os.path.join(pasta, "metadados.json"), "w", encoding="utf-8") as f:
            json.dump({"test_id": args.test_id, "modo": "so_camera", "inicio": inicio.isoformat(timespec="seconds"),
                       "duracao_s": args.duracao, "frame_intervalo_s": config.FRAME_INTERVALO_S,
                       "conversao": config.CONVERSAO}, f, ensure_ascii=False, indent=2)
        time.sleep(args.duracao)
        g.parar_gravacao()
    except KeyboardInterrupt:
        print("Interrompido.")
        g.parar_gravacao()
    finally:
        g.encerrar()


if __name__ == "__main__":
    main()
