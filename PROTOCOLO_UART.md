# Envio de dados ao Raspberry Pi pela UART

O firmware (`Teste_Hardware/ProtocoloUart.ino`) envia os eventos e as medições do ensaio ao Raspberry Pi. **É só envio:** o ESP32 não lê nada dessa UART, e o Raspberry não comanda a bancada. A operação continua pelo Monitor Serial.

> **Status:** compilado e simulado no computador. **Ainda não testado na bancada.**

## Ligação

| ESP32 | Raspberry Pi 5 | |
|---|---|---|
| GPIO 17 (TX) | RX: GPIO 15, pino físico 10 | 3,3 V |
| GND | GND: pino físico 6 | ver o aviso abaixo |

O GPIO 16 fica reservado como RX da mesma porta e não precisa ser ligado. A porta é a `Serial1`, a 115200 baud, 8N1. Não ligue os 5 V nem os 3,3 V entre as placas e não use o conector de 3 pinos marcado **UART** no Raspberry Pi 5.

> ⚠️ **Antes de ligar:** o GND do ESP32 está ligado ao negativo da bateria, e a isolação dele em relação à rede **não está confirmada**. Esta ligação leva esse GND ao Raspberry Pi e a tudo o que estiver conectado nele. Veja [PINAGEM.md](PINAGEM.md#️-gnd-comum-com-a-bateria).

## No Raspberry Pi

No Raspberry Pi 5, a UART dos GPIO 14 e 15 é a **`/dev/ttyAMA0`**. O `/dev/serial0` costuma apontar para o conector de depuração de 3 pinos.

1. Em `/boot/firmware/config.txt`, depois de uma linha `[all]`, adicione `dtparam=uart0=on`.
2. Em `sudo raspi-config` → Interface Options → Serial Port, desative o console pela serial.
3. Reinicie e confira com `pinctrl get 14,15`: os pinos devem aparecer como `TXD0` e `RXD0`.
4. Instale o pyserial (`sudo apt install python3-serial`) e rode:

```bash
python3 raspberry/receber_uart.py --rotulo placa-01
```

A porta padrão do script é `/dev/ttyAMA0`. Para usar outra, informe-a como argumento. Com `Permission denied`, rode `sudo usermod -aG dialout $USER` e entre na sessão de novo.

Fora de um ensaio não há telemetria. Para testar o fio, abra ou feche o sensor da porta no menu: devem aparecer os eventos `DOOR_OPENED` e `DOOR_CLOSED`.

Deixe o script rodando e opere o ensaio pelo Monitor Serial. Ao fim de cada ensaio, ele salva um CSV em `raspberry/dados/`, no formato da opção `5`, que aparece na [página de gráficos](raspberry/README.md). Se o script for encerrado com Ctrl+C no meio de um ensaio, salva o que recebeu.

O CSV é montado com o que chega pela UART e pode diferir um pouco do da opção `5`: os instantes das amostras não são os mesmos, as linhas de pausa e emergência repetem a última medição recebida e a porta aberta durante o desligamento não gera linha de pausa.

## Mensagens

Um objeto JSON por linha, terminado em `\n` (o ESP32 envia `\r\n`).

### EVENT

```json
{"v":1,"type":"EVENT","data":{"event":"STEP_STARTED","state":"RUNNING","step":2,"elapsed_ms":23150,"test_ms":15000}}
```

| Campo | Significado |
|---|---|
| `step` | Etapa, de `0` a `5` (etapa 1 a 6) |
| `elapsed_ms` | Tempo desde o início do ensaio, incluindo ligar o nobreak. Só tem significado em eventos de um ensaio |
| `test_ms` | Tempo desde o início das etapas, igual à coluna `tempo_ms` do CSV; `0` antes delas |

| `event` | Quando |
|---|---|
| `TEST_STARTED` | Ensaio iniciado |
| `STEP_STARTED` | Início de cada etapa, inclusive a que recomeça após uma pausa |
| `TEST_STOPPING` | Rede e carga abertas; começa o desligamento do nobreak |
| `TEST_PAUSED` / `TEST_RESUMED` | Pausa por porta aberta / retomada |
| `TEST_FINISHED` | Fim, com as seis etapas completas. **Não** significa placa aprovada |
| `TEST_ABORTED` | Fim sem completar as etapas, inclusive por emergência |
| `EMERGENCY` | Botão de emergência. Com ensaio em andamento, é seguido de `TEST_ABORTED` |
| `DOOR_OPENED` / `DOOR_CLOSED` | Mudança da porta, mesmo fora de ensaio |
| `OUTPUT_NOT_DETECTED` | Saída não apareceu após ligar; o ensaio continua |
| `SHUTDOWN_PULSE_SKIPPED` | Sem saída detectada no desligamento: botão não acionado |
| `OUTPUT_STILL_ON` | **Atenção:** saída ainda energizada após o pulso. Confirme com multímetro |

Estados (`state`): `IDLE`, `CONFIGURED` (aguardando confirmação), `STARTING`, `RUNNING`, `STOPPING`, `PAUSED`, `EMERGENCY`, `MANUAL` e, nos eventos finais, `FINISHED` ou `ABORTED`.

### TELEMETRY

Enviada somente durante o ensaio (`STARTING`, `RUNNING`, `STOPPING` e `PAUSED`), no intervalo do CSV: 1 s, ou 0,5 s no ensaio rápido. `seq` reinicia a cada ensaio.

```json
{"v":1,"type":"TELEMETRY","seq":12,"data":{
  "uptime_ms":45210,"test_ms":15500,"state":"RUNNING","step":2,
  "relays":{"available":true,"grid":true,"load":true,"button":false,"battery":true},
  "safety":{"door_closed":true,"emergency":false},
  "input_ac":{"valid":true,"simulated":false,"voltage_v":115.2,"current_a":1.234,"power_w":140.5,"energy_wh":12,"frequency_hz":60.0,"power_factor":0.93},
  "output_ac":{"valid":false,"simulated":false},
  "battery":{"valid":true,"simulated":false,"voltage_v":12.378,"current_a":-0.800,"power_w":-9.90,"overflow":false}}}
```

(Quebrado em linhas só para leitura; na UART é uma linha.)

- Com `valid: false`, os valores são omitidos: **não há medição**. Um PZEM sem tensão AC não responde.
- Corrente e potência da bateria: **positivo é descarga, negativo é carga**.
- `relays` é o estado comandado pelo firmware, não a confirmação do contato.
- `safety` é a leitura direta dos pinos, sem o filtro usado pelas proteções.

Não há confirmação de recebimento nem reenvio: o que for enviado com o Raspberry desligado se perde. O CSV da opção `5` continua disponível no ESP32.
