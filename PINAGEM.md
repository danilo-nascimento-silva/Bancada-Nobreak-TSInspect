# Pinagem do ESP32 para o desenho do circuito

Bancada de teste de nobreak. Placa: **ESP32 DevKit V1 (ESP32-WROOM-32)**, lógica de 3,3 V. Os pinos correspondem ao firmware `Teste_Hardware/Teste_Hardware.ino`.

## IOs em uso

| GPIO | Direção | Liga em | Função | Nível / protocolo |
|---|---|---|---|---|
| 25 | Saída | Módulo de relés, IN1 | Relé da **rede** (entrada AC do nobreak) | Ativo em LOW |
| 26 | Saída | Módulo de relés, IN2 | Relé da **carga** (saída AC do nobreak) | Ativo em LOW |
| 32 | Saída | Módulo de relés, IN3 | **Botão liga/desliga** do nobreak (pulso de 3 s) | Ativo em LOW |
| 33 | Saída | Módulo de relés, IN4 | Reserva, sempre desligado | Ativo em LOW |
| 19 | Entrada (RX) | **TX** dos dois PZEM | Recebe dados dos medidores | UART2, 9600 8N1 |
| 18 | Saída (TX) | **RX** dos dois PZEM | Envia comandos aos medidores | UART2, 9600 8N1 |
| 21 | Bidirecional | INA226 SDA | Dados I²C | I²C |
| 22 | Saída | INA226 SCL | Clock I²C | I²C |
| USB | - | Computador | Monitor Serial e gravação (usa GPIO 1 e 3; não ligar nada neles) | 115200 baud |

## Dispositivos

| Dispositivo | Endereço | Posição no circuito |
|---|---|---|
| PZEM-004T v3.0 de entrada | `0x06` | Rede → **PZEM** → relé IN1 → entrada do nobreak |
| PZEM-004T v3.0 de saída | `0x07` | Saída do nobreak → **PZEM** → relé IN2 → carga |
| INA226 | `0x44` | Bateria, com shunt externo de 20 A / 75 mV (3,75 mΩ) |

## Contatos dos relés

| Relé | COM e NA | Em repouso |
|---|---|---|
| IN1 | Em série com a entrada AC do nobreak | Aberto: rede cortada |
| IN2 | Em série com a carga | Aberto: carga desligada |
| IN3 | Nos dois fios do antigo botão do nobreak (contato seco) | Aberto: botão solto |
| IN4 | Sem uso | Aberto |

## Cuidados no circuito

1. **PZEM:** os dois ficam em paralelo no mesmo barramento (TX com TX, RX com RX). Se o TTL deles for alimentado em 5 V, proteja o GPIO 19 com adaptação de nível: os pinos do ESP32 não são tolerantes a 5 V.
2. **Relés:** o sinal do ESP32 é de 3,3 V. Em módulos com jumper JD-VCC, a ligação recomendada é sem o jumper, com VCC em 3,3 V e JD-VCC em 5 V.
3. **I²C:** INA226 alimentado em 3,3 V e pull-ups para 3,3 V. Verifique se o módulo já tem pull-ups.
4. **Shunt:** se o módulo INA226 tiver um resistor R100 entre IN+ e IN−, normalmente ele deve ser removido ao usar shunt externo. Coloque fusíveis nos fios de medição, perto da bateria.
5. **Polaridade do shunt:** corrente positiva deve significar descarga da bateria.
6. **Isolação:** o GND da placa do nobreak pode não ser isolado da rede, e o INA226 liga o ESP32 a ela pela bateria. Verifique a isolação (INA226 e USB) antes de unir os GNDs.
7. **Proteções:** o botão de emergência e os fusíveis são físicos e não passam pelo ESP32. Com os relés abertos, a saída do nobreak pode seguir energizada pela bateria.

## A confirmar antes de fechar o esquema

- Corrente nominal dos relés e dos contatos, considerando o pico de partida do nobreak.
- Tensão de alimentação do módulo de relés e do TTL dos PZEM na montagem atual.
- Lado do shunt em que o VBUS do INA226 está ligado. O firmware supõe o lado da placa do nobreak.
- Endereço do INA226: `0x44` é o do firmware; um módulo novo pode vir com outro.
- Isolação entre ESP32, placa do nobreak e rede.
