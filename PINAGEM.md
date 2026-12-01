# Pinagem do ESP32 para o desenho do circuito

Bancada de teste de nobreak. Placa: **ESP32 DevKit V1 (ESP32-WROOM-32)**, lógica de 3,3 V. Os pinos correspondem ao firmware `Teste_Hardware/Teste_Hardware.ino`.

## IOs em uso

| GPIO | Direção | Liga em | Função | Nível / protocolo |
|---|---|---|---|---|
| 25 | Saída | Módulo de relés, IN1 | Relé da **rede** (entrada AC do nobreak) | Ativo em LOW |
| 26 | Saída | Módulo de relés, IN2 | Relé da **carga** (saída AC do nobreak) | Ativo em LOW |
| 32 | Saída | Módulo de relés, IN3 | **Botão liga/desliga** do nobreak (pulso de 3 s) | Ativo em LOW |
| 33 | Saída | Módulo de relés, IN4 | Relé da **bateria** (DC) | Ativo em LOW |
| 23 | Entrada | Contato auxiliar NA do botão de emergência | HIGH = emergência | 3,3 V, pull-down de 10 kΩ |
| 4 | Saída | Módulo de relés novo, IN1 | Relé do **carregador** da bateria | Ativo em LOW |
| 13 | Entrada | Sensor da porta | HIGH = fechada, LOW = aberta | 3,3 V, pull-down de 10 kΩ |
| 19 | Entrada (RX) | **TX** dos dois PZEM | Recebe dados dos medidores | UART2, 9600 8N1 |
| 18 | Saída (TX) | **RX** dos dois PZEM | Envia comandos aos medidores | UART2, 9600 8N1 |
| 21 | Bidirecional | INA226 SDA | Dados I²C | I²C |
| 22 | Saída | INA226 SCL | Clock I²C | I²C |
| 27 | Saída | Conector da fita de LED, por buffer de nível | Dados da fita (WS2811) | 3,3 V no ESP32, 5 V na fita |
| 17 | Saída (TX) | **RX** do Raspberry Pi | Envio dos dados do ensaio ([PROTOCOLO_UART.md](PROTOCOLO_UART.md)) | UART1, 115200 8N1, 3,3 V. Ver o aviso de GND abaixo |
| 16 | Entrada (RX) | **TX** do Raspberry Pi | Comandos do Raspberry (mesma UART). Pull-up interno | UART1, 115200 8N1, **só 3,3 V**. Ver o aviso de GND abaixo |
| USB | - | Computador | Monitor Serial e gravação (usa GPIO 1 e 3; não ligar nada neles) | 115200 baud |

## Dispositivos

| Dispositivo | Endereço | Posição no circuito |
|---|---|---|
| PZEM-004T v3.0 de entrada | `0x06` | Rede → relé IN1 → **PZEM** → entrada do nobreak |
| PZEM-004T v3.0 de saída | `0x07` | Saída do nobreak → **PZEM** → relé IN2 → carga |
| INA226 | `0x44` | Bateria, com shunt externo de 20 A / 75 mV (3,75 mΩ) |

## Contatos dos relés

| Relé | COM e NA | Em repouso |
|---|---|---|
| IN1 | Em série com a entrada AC do nobreak | Aberto: rede cortada |
| IN2 | Em série com a carga | Aberto: carga desligada |
| IN3 | Nos dois fios do antigo botão do nobreak (contato seco) | Aberto: botão solto |
| IN4 | Em série com o positivo da bateria, com fusível | Aberto: bateria desconectada |
| Carregador (GPIO 4) | Fonte de 13,5 V → relé → diodo → fusível → ponto entre o shunt e o IN4 | Aberto: sem carga |

## Emergência e porta

Cada entrada: contato entre **3,3 V** (nunca 5 V ou 12 V) e o GPIO, com pull-down de 10 kΩ, 1 kΩ em série com o GPIO e 100 nF do GPIO ao GND.

- **Emergência:** use só o contato auxiliar, isolado do contato que corta a rede. Por ser NA, um fio solto não é detectado; um contato NF seria mais seguro.
- **Porta:** contato fechado com a porta fechada. Fio solto equivale a porta aberta.
- **Proteção por hardware:** recomenda-se que a emergência e a porta também cortem rede e bateria diretamente, sem depender do ESP32. Os contatos dos relés podem colar e a rede continua presente antes deles.
- **Relé IN4:** deve ser próprio para **corrente contínua** e suportar a corrente de descarga (até cerca de 20 A com 200 W na saída) e o pico ao conectar a placa. Relés comuns de 10 A podem não servir.
- **Capacitores:** a placa pode continuar carregada depois do corte.

## Carregador da bateria

Fora dos ensaios, a fonte (ajustada para 13,5 V) carrega a bateria por um relé no GPIO 4. O firmware corta a carga quando a bateria estabiliza e sempre que um ensaio começa.

```
Bateria + ── shunt ──┬── IN4 ── placa do nobreak
                     ├── VBUS do INA226
Fonte 13,5 V ── relé ── diodo ── fusível ──┘
```

- **Ponto de ligação:** entre o shunt e o IN4. Assim a corrente de carga passa pelo shunt (aparece negativa) e chega à bateria com o IN4 aberto.
- **VBUS do INA226:** no mesmo ponto, **antes do IN4**. Se ficar do lado da placa, a tensão lida é zero com o IN4 aberto, e o firmware acusa falha.
- **Diodo:** impede a bateria de alimentar a fonte. Deve suportar a corrente de carga com folga e, se aquecer, ter dissipador. Um Schottky reduz a queda (cerca de 0,4 V, contra 0,7 V do comum).
- **Sem limite de corrente:** a fonte vai direto à bateria. Uma bateria descarregada pode puxar vários ampères. O firmware corta acima de 1,5 A após 2 s, mas não limita a corrente. Recomenda-se um resistor de potência em série (por exemplo, 1 Ω / 10 W) ou um módulo com limite de corrente.
- **Fusível:** perto da bateria, dimensionado para a corrente de carga.
- **Outros circuitos na fonte:** com 13,5 V, confirme que a fita e as demais cargas de 12 V aceitam essa tensão.
- **Relé:** próprio para corrente contínua na corrente de carga.

## Conector da fita de LED (3 vias)

Fita **endereçável de 12 V** com CI marcado **FW2811** (tratado como compatível com WS2811) e cerca de **57 LEDs**. A fonte é de 12 V / 30 A, compartilhada com outros circuitos.

| Pino | Sinal | Ligação |
|---|---|---|
| 1 | +12 V | Fonte de 12 V, com fusível |
| 2 | GND | GND da fonte de 12 V e do ESP32 |
| 3 | DADOS | GPIO 27 → buffer → resistor → fita |

- **Buffer:** 74AHCT125 (ou 74HCT equivalente) alimentado em **5 V**, com capacitor de 100 nF. Leva o sinal de 3,3 V para 5 V. Ligue o OE ao GND e as entradas não usadas a um nível fixo.
- **Resistor:** 330 a 470 Ω em série com DADOS, perto do buffer.
- **Entrada do buffer:** 10 kΩ para GND, para não haver dados aleatórios no boot.
- **Capacitor:** 1000 µF, 25 V, entre +12 V e GND, perto da fita.
- **Corrente estimada no branco máximo:** cerca de 1,1 A com um CI a cada 3 LEDs (19 CIs), ou até 3,2 A com um CI por LED (57 CIs). Conte os CIs e meça antes de dimensionar.
- **Fusível:** próprio da fita, perto da fonte. A fonte entrega 30 A e, sem ele, um curto pode queimar os fios. Sugestão inicial: 2 A com 19 CIs ou 5 A com 57 CIs, desde que fios e conector suportem mais que o fusível.
- **Conector:** polarizado e dimensionado para a corrente. Um conector invertido poderia levar 12 V ao sinal de dados.
- **Entrada da fita:** ligue DADOS no lado **DIN**, seguindo a seta da fita.
- **Fonte:** **não use a bateria do nobreak**, pois isso alteraria a medição e o ensaio.
- A fita indica processos, mas **não é sinalização de segurança**: pode estar apagada ou incorreta com a bancada energizada.

## Alimentação e GND da montagem atual

| Item | Ligação |
|---|---|
| Módulo de relés | 5 V para as bobinas e 3,3 V como referência do sinal |
| PZEM (lado TTL) | 3,3 V, vindo de um conversor step-down |
| INA226, VBUS | No lado da placa do nobreak, depois do shunt |
| GND | **Comum** entre a fonte, o ESP32 e a bateria do nobreak |

## ⚠️ GND comum com a bateria

O GND do ESP32 está ligado ao negativo da bateria. Se a placa do nobreak **não for isolada da rede**, o ESP32, a fonte, o lado TTL dos PZEM e o computador (pelo USB) podem ficar no potencial da rede. **Não há confirmação de isolação.** Verifique antes de fechar o esquema, por pessoa habilitada:

1. Confirme no esquema da placa se o negativo da bateria é isolado da rede.
2. Com o ESP32, a fonte e o USB desconectados da bateria, meça a tensão AC e DC do negativo da bateria para o terra e para o neutro, com o nobreak na rede e na bateria. Use multímetro e pontas com categoria adequada. Um multímetro de alta impedância pode mostrar tensão induzida; em caso de dúvida, considere não isolado.

Se a isolação não for confirmada, separe os lados:

- isolador I²C entre o ESP32 e o INA226, com fonte isolada para o lado do INA226, cujo GND fica no negativo da bateria;
- GND do ESP32, da fonte e do USB **sem ligação** com o negativo da bateria;
- distâncias de isolação adequadas na placa, entre o lado da bateria e o lado do ESP32.

O contato seco do relé IN3 já separa o botão do ESP32, desde que nenhum outro ponto una os GNDs.

## Cuidados no circuito

1. **PZEM:** os dois ficam em paralelo no mesmo barramento (TX com TX, RX com RX). Mantenha o TTL em 3,3 V: com 5 V, o GPIO 19 precisaria de adaptação de nível.
2. **Relés:** mantenha 3,3 V na referência do sinal (VCC) e 5 V nas bobinas (JD-VCC), sem o jumper entre eles.
3. **I²C:** INA226 alimentado em 3,3 V e pull-ups para 3,3 V. Verifique se o módulo já tem pull-ups.
4. **Shunt:** se o módulo INA226 tiver um resistor R100 entre IN+ e IN−, normalmente ele deve ser removido ao usar shunt externo. Coloque fusíveis nos fios de medição, perto da bateria.
5. **Polaridade do shunt:** corrente positiva deve significar descarga da bateria.
6. **Proteções:** os fusíveis e o contato de emergência que corta a rede não passam pelo ESP32. O corte da bateria (IN4) depende do ESP32: se ele travar ou o relé colar, a placa e a saída podem seguir energizadas pela bateria.

## A confirmar antes de fechar o esquema

- Isolação entre o negativo da bateria e a rede (seção acima).
- Corrente nominal dos contatos dos relés, considerando o pico de partida do nobreak. No IN4, confirme também a capacidade em corrente contínua.
- Corrente de pico da carga com a bateria descarregada, para escolher o diodo, o fusível e o resistor.
- Tipo de contato do sensor da porta (o firmware supõe fechado com a porta fechada).
- Capacidade da fonte de 5 V e do step-down de 3,3 V.
- Quantidade de CIs da fita e corrente medida no branco. Confirme também que a soma das cargas cabe na fonte de 12 V.
