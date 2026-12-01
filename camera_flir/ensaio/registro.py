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
        self.we.writerow(["t_ms", "evento", "estado", "etapa", "test_ms"])
        self.wt.writerow(["t_ms", "estado", "etapa", "rele_rede", "rele_carga", "vin_v", "vout_v", "vbat_v"])

    def _t_ms(self, atraso_ms):
        return max(0, self.g.t_ms() - int(atraso_ms))

    def evento(self, nome, dados=None, atraso_ms=0):
        d = dados or {}
        self.we.writerow([self._t_ms(atraso_ms), nome, d.get("state"), d.get("step"), d.get("test_ms")])
        self.fe.flush()

    def telemetria(self, d, atraso_ms=0):
        r = d.get("relays", {})
        self.wt.writerow([self._t_ms(atraso_ms), d.get("state"), d.get("step"), r.get("grid"), r.get("load"),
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
