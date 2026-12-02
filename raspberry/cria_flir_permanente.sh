#!/bin/sh
# Torna permanente o endereco link-local da eth0 (rede da camera FLIR): sobrevive a reinicio do Pi.
# Sem rota padrao (never-default): nao mexe no acesso pelo Wi-Fi. Rodar uma vez, no Pi.
set -e
if nmcli -g NAME connection show | grep -qx flir-temp; then
  sudo nmcli connection delete flir-temp          # remove a versao temporaria, se existir
fi
sudo nmcli connection add type ethernet ifname eth0 con-name flir-bancada \
  ipv4.method link-local ipv4.never-default yes ipv6.method disabled \
  connection.autoconnect yes connection.autoconnect-priority 10
sudo nmcli --wait 30 connection up flir-bancada
sleep 8
ip -4 -br addr show dev eth0
ip route
