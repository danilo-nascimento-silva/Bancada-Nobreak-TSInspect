"""Registro do ensaio: eventos.csv, telemetria.csv e metadados.json (relogio da gravacao)."""
import csv
import json
import os


class Registro:
    def __init__(self, gravador, pasta):
        self.g = gravador
        self.pasta = pasta
        self.fe = open(os.path.join(pasta, "eventos.csv"), "w", newline="", encoding="utf-8")
        self.ft = open(os.path.join(pasta, "telemetria.csv"), "w", newline="", encoding="utf-8")
        self.we, self.wt = csv.writer(self.fe), csv.writer(self.ft)
        self.we.writerow(["t_ms", "evento", "estado", "etapa", "elapsed_ms"])
        self.wt.writerow(["t_ms", "estado", "etapa", "rele_rede", "rele_carga", "vin_v", "vout_v", "vbat_v"])

    def evento(self, nome, dados=None):
        d = dados or {}
        self.we.writerow([self.g.t_ms(), nome, d.get("state"), d.get("step"), d.get("elapsed_ms")])
        self.fe.flush()

    def telemetria(self, d):
        r = d.get("relays", {})
        self.wt.writerow([self.g.t_ms(), d.get("state"), d.get("step"), r.get("grid"), r.get("load"),
                          d.get("input_ac", {}).get("voltage_v"), d.get("output_ac", {}).get("voltage_v"),
                          d.get("battery", {}).get("voltage_v")])
        self.ft.flush()

    def metadados(self, dados):
        self.escrever_metadados_em(self.pasta, dados)

    @staticmethod
    def escrever_metadados_em(pasta, dados):
        with open(os.path.join(pasta, "metadados.json"), "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)

    def fechar(self):
        self.fe.close()
        self.ft.close()
