# Passo a passo: colocar o painel da bancada em contêiner (Raspberry Pi)

Para quem estiver fisicamente com o Pi. Tempo estimado: 30 a 40 minutos.
Ao final, o painel e a câmera sobem sozinhos quando o Pi liga.

## Antes de começar (segurança)

- **Sem nobreak em teste.** Nenhum nobreak ligado à bancada e **fonte do carregador de bateria desligada**.
- O Pi precisa de **internet** (Wi-Fi) para baixar a imagem do Docker.
- ESP32 ligado ao Pi pela UART e câmera FLIR ligada na porta `eth0` do Pi.
- Abra um terminal no Pi (tela/teclado, ou SSH como `cepedi`, endereço 172.16.9.180).

## 1. Atualizar o código

```
cd ~/Bancada-Nobreak-TSInspect
git checkout feature/camera-flir
git pull
git log --oneline -1
```

O último commit deve ser `bf6eb09` ("Painel em container Docker ..."). Se o `git pull` reclamar de alterações locais, **pare e avise**; não force.

## 2. Tornar permanente a rede da câmera (uma vez)

```
cd ~/Bancada-Nobreak-TSInspect/raspberry
sh cria_flir_permanente.sh
```

No final deve aparecer um endereço `169.254.x.x` na `eth0`. Se o terminal estiver por SSH em Wi-Fi, a conexão continua (a rede da câmera não mexe na rota do Wi-Fi).

## 3. Parar o painel antigo

Só um processo pode usar a UART. Confira se há painel rodando fora do Docker:

```
pgrep -af "painel.py"
```

Se aparecer uma linha com `python3 ... raspberry/painel.py`, anote o número (PID) e pare:

```
kill <PID>
```

Rode `pgrep -af "painel.py"` de novo: não deve listar nada.

## 4. Subir o painel em contêiner

```
cd ~/Bancada-Nobreak-TSInspect/raspberry
docker compose up -d --build
```

Na primeira vez baixa a imagem Python (alguns minutos). Depois:

```
docker ps --format "{{.Names}} {{.Status}}"
docker logs --tail 20 bancada_painel
```

Devem aparecer `bancada_painel Up ...` e `flir_gerente Up ...`. No log do painel deve haver a linha `Painel: http://localhost:8080`.

Se `flir_gerente` não estiver listado:

```
cd ~/flir_ensaio
docker compose up -d gerente
```

## 5. Conferir o serviço

```
curl -s localhost:8080/api/estado | head -c 300; echo
curl -s localhost:8000/api/camera/estado; echo
```

- O primeiro deve responder um JSON (estado do ESP32; ocioso/conectado).
- O segundo deve conter `"fase":"ocioso"`.

No navegador do Pi, abra `http://localhost:8080` e confira: o painel mostra o ESP32 conectado e a **imagem da câmera ao vivo**.

## 6. Teste rápido de um ensaio (sem nobreak)

Na tela do painel, com a bancada vazia (sem nobreak e sem carga), inicie um **ensaio rápido** com a câmera. Confirme:

- o ensaio inicia e termina sem erro;
- surge uma pasta nova em `~/flir_ensaio/ensaios/` com `frames/` e `frames_etapas.csv`;
- surge um CSV novo em `~/Bancada-Nobreak-TSInspect/raspberry/dados/`.

## 7. Teste de queda de energia (o objetivo de tudo isso)

```
sudo reboot
```

Espere cerca de 2 minutos e, **sem rodar nenhum script**, repita:

```
docker ps --format "{{.Names}} {{.Status}}"
ip -4 -br addr show dev eth0
curl -s localhost:8000/api/camera/estado; echo
```

Devem estar no ar `bancada_painel` e `flir_gerente`, a `eth0` com `169.254.x.x`, e a câmera respondendo. Abra `http://localhost:8080` e confira a imagem da câmera.

## O que enviar de volta

Cole a saída destes comandos:

```
cd ~/Bancada-Nobreak-TSInspect && git log --oneline -1
docker ps --format "{{.Names}} {{.Status}}"
docker logs --tail 30 bancada_painel
docker logs --tail 30 flir_gerente
ip -4 -br addr show dev eth0
```

## Se algo der errado

| Sintoma | O que fazer |
|---|---|
| `docker logs bancada_painel` mostra erro de serial / "Device or resource busy" | Ainda há um painel antigo rodando: repita o passo 3 e depois `docker compose restart painel`. |
| `bancada_painel` reinicia em loop | Mande `docker logs --tail 50 bancada_painel`. |
| Painel sem ESP32 | Verifique o cabo da UART; o ESP32 pode precisar ser desligado e religado. Depois `docker compose restart painel`. |
| Câmera não aparece | Confira `ip -4 -br addr show dev eth0` (precisa de `169.254.x.x`) e o cabo da câmera; depois `cd ~/flir_ensaio && docker compose restart gerente`. |
| `docker compose` pede `sudo` | Use `sudo docker compose ...`. |
| Algo grave | Voltar ao modo antigo: `cd ~/Bancada-Nobreak-TSInspect/raspberry && docker compose down`, depois `~/reinicia.sh`. |
