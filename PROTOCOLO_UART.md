# Comunicação com o Raspberry Pi pela UART

O firmware (`Teste_Hardware/ProtocoloUart.ino`) envia os eventos e as medições do ensaio ao Raspberry Pi, que também pode [configurar, iniciar e parar o ensaio e rearmar a emergência](#comandar-pelo-raspberry). O Monitor Serial continua funcionando.

> **Status:** o envio dos dados funcionou na bancada. Os **comandos e o heartbeat** foram compilados e simulados no computador, mas **ainda não testados na bancada**.

## Ligação

| ESP32 | Raspberry Pi 5 | |
|---|---|---|
| GPIO 17 (TX) | RX: GPIO 15, pino físico 10 | 3,3 V |
| GPIO 16 (RX) | TX: GPIO 14, pino físico 8 | 3,3 V; só para comandar |
| GND | GND: pino físico 6 | ver o aviso abaixo |

Para só receber os dados, o GPIO 16 não precisa ser ligado. A porta é a `Serial1`, a 115200 baud, 8N1. Não ligue os 5 V nem os 3,3 V entre as placas e não use o conector de 3 pinos marcado **UART** no Raspberry Pi 5.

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

## Comandar pelo Raspberry

> ⚠️ **O `START` energiza a bancada.** Rode o script somente junto a ela, com a emergência ao alcance. O heartbeat e o `STOP` são software: **não substituem a emergência nem a proteção física**.

Ligue o segundo jumper (tabela acima), deixe o Monitor Serial no menu ou feche-o, e rode:

```bash
python3 raspberry/controlar.py --rapido --rotulo placa-01
```

Sem `--rapido`, roda o ensaio padrão (125 s). Com `--tempos 5 10 40 40 20 10`, usa os seus tempos. O script envia a receita, pede que você digite `i` para iniciar, acompanha o ensaio e salva o CSV. **Ctrl+C** para o ensaio; um segundo Ctrl+C encerra o script. Rode `controlar.py` **ou** `receber_uart.py`, nunca os dois juntos, porque a porta é a mesma.

Abrir o Monitor Serial pode reiniciar o ESP32. Abra-o antes de iniciar o ensaio.

### Regras

- **Heartbeat:** num ensaio iniciado pelo Raspberry, se o ESP32 ficar **3 s** sem mensagem válida, envia `LINK_LOST` e para o ensaio: abre rede e carga e desliga o nobreak. Na pausa, encerra o ensaio. Se já estava desligando, deixa o desligamento terminar. A regra continua valendo depois de uma retomada feita no Monitor Serial.
- Um ensaio iniciado no **Monitor Serial** não depende do Raspberry.
- O `START` só é aceito com o Monitor Serial no menu, a porta fechada, a emergência solta e um `CONFIG` novo.
- O `STOP` vale para qualquer ensaio, inclusive o iniciado no Monitor Serial, e no modo manual abre os relés. Durante o desligamento ele não faz nada; para cortar a bateria na hora, use `s` no Monitor Serial.
- **Retomar** após a pausa pela porta (`c`) é feito **só no Monitor Serial**, por alguém junto à bancada. O menu continua funcionando como antes.
- O `REARM` só é aceito em emergência e com o **botão físico solto**. Faz o mesmo que o `r`: volta ao menu, sem retomar o ensaio. Como depois de qualquer rearme, **o carregador pode ligar sozinho**. O ESP32 não sabe quem enviou o comando: o `painel.py` só o envia pela tela da bancada.

### Comandos

Um objeto JSON por linha, terminado em `\n`, com até 256 caracteres. Todos têm `v` (sempre `1`), `id` (inteiro, repetido na resposta) e `type`.

```json
{"v":1,"id":1,"type":"CONFIG","data":{"steps_ms":[5000,10000,40000,40000,20000,10000]}}
{"v":1,"id":2,"type":"START"}
```

| `type` | Efeito | Resposta |
|---|---|---|
| `PING` | Mantém o heartbeat; enviar a cada 1 s | `ACK` |
| `GET_STATUS` | Consulta | `STATUS`: `state`, `configured` (há um `CONFIG` ainda não usado), `remote` (ensaio com heartbeat), `relays` e `safety` |
| `CONFIG` | Guarda os 6 tempos, sem alterar os do menu. Recusado com ensaio ativo ou em emergência. Um `CONFIG` recusado descarta o anterior | `ACK` ou `ERROR` |
| `START` | **Energiza a bancada** | `ACK` ou `ERROR` |
| `STOP` | Para, como o `s` (exceção no desligamento, acima) | `ACK` |
| `REARM` | Rearma a emergência, como o `r` | `ACK` ou `ERROR` |

Cada tempo vai de 1000 a 900000 ms, com soma de até 900000 ms. O intervalo das medições é 0,5 s para ensaios de até 60 s e 1 s acima disso.

Respostas: `{"v":1,"type":"ACK","id":2,"data":{"command":"START","status":"OK","state":"STARTING"}}` ou `{"v":1,"type":"ERROR","id":2,"data":{"message":"Porta aberta"}}`. Uma mensagem ilegível recebe `ERROR` com `id` `0`. Os eventos causados por um comando chegam antes da resposta.

### Antes de confiar no controle remoto

Teste na bancada, com a emergência ao alcance:

1. Sem rede e sem bateria: `controlar.py --rapido` deve conversar com o ESP32 e acionar os relés.
2. Ensaio rápido completo e Ctrl+C no meio de outro.
3. No meio de um ensaio, solte o jumper do pino físico 8 do Raspberry: em cerca de 3 s deve aparecer `LINK_LOST` e a rede e a carga devem abrir.
4. Porta e emergência durante um ensaio remoto.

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
| `EMERGENCY_REARMED` | Emergência rearmada, pelo Raspberry ou pelo Monitor Serial |
| `DOOR_OPENED` / `DOOR_CLOSED` | Mudança da porta, mesmo fora de ensaio |
| `LINK_LOST` | Ensaio remoto sem mensagem do Raspberry por 3 s: o ensaio é parado |
| `OUTPUT_NOT_DETECTED` | Saída não apareceu após ligar; o ensaio continua |
| `SHUTDOWN_PULSE_SKIPPED` | Sem saída detectada no desligamento: botão não acionado |
| `OUTPUT_STILL_ON` | **Atenção:** saída ainda energizada após o pulso. Confirme com multímetro |

Estados (`state`): `IDLE`, `CONFIGURED` (aguardando confirmação), `STARTING`, `RUNNING`, `STOPPING`, `PAUSED`, `EMERGENCY`, `MANUAL` e, nos eventos finais, `FINISHED` ou `ABORTED`.

### TELEMETRY

Enviada somente durante o ensaio (`STARTING`, `RUNNING`, `STOPPING` e `PAUSED`), no intervalo do CSV: 1 s, ou 0,5 s no ensaio rápido. `seq` reinicia a cada ensaio.

```json
{"v":1,"type":"TELEMETRY","seq":12,"data":{
  "uptime_ms":45210,"test_ms":15500,"state":"RUNNING","step":2,
  "relays":{"available":true,"grid":true,"load":true,"button":false,"battery":true,"charger":false},
  "safety":{"door_closed":true,"emergency":false},
  "input_ac":{"valid":true,"simulated":false,"voltage_v":115.2,"current_a":1.234,"power_w":140.5,"energy_wh":12,"frequency_hz":60.0,"power_factor":0.93},
  "output_ac":{"valid":false,"simulated":false},
  "battery":{"valid":true,"simulated":false,"voltage_v":12.378,"current_a":-0.800,"power_w":-9.90,"overflow":false}}}
```

(Quebrado em linhas só para leitura; na UART é uma linha.)

- Com `valid: false`, os valores são omitidos: **não há medição**. Um PZEM sem tensão AC não responde.
- Corrente e potência da bateria: **positivo é descarga, negativo é carga**.
- `relays` é o estado comandado pelo firmware, não a confirmação do contato. `charger` é o relé que carrega a bateria pela fonte, sempre desligado durante o ensaio.
- `STARTING` inclui a espera de até 30 s após cortar o carregador, antes de energizar a bancada. Abrir a porta nessa espera cancela o ensaio (`TEST_ABORTED`), mesmo que ela seja fechada em seguida.
- `safety` é a leitura direta dos pinos, sem o filtro usado pelas proteções.

Eventos e telemetria não têm confirmação de recebimento nem reenvio: o que for enviado com o Raspberry desligado se perde. O CSV da opção `5` continua disponível no ESP32.
