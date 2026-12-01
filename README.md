# Bancada de Teste de Nobreak

Firmware para ESP32 que testa o hardware de uma bancada de ensaio de nobreak. Ele aciona a rede, a carga, a bateria e o botão do nobreak, monitora a emergência e a porta, carrega a bateria entre os ensaios e mede entrada, saída e bateria. A operação é feita pelo Monitor Serial; um Raspberry Pi também pode iniciar, acompanhar e parar o ensaio.

> **Status:** ensaio e fita de LED testados em bancada. Emergência, porta, relé da bateria e carregador foram compilados, mas **ainda não testados no hardware**. Os valores medidos não são aprovados nem reprovados automaticamente.

## ⚠️ Segurança

- A bancada trabalha com tensão da rede. Use o botão de emergência e os fusíveis, e nunca dependa só do software.
- **Abrir os relés não garante a placa ou a saída desenergizada:** com o relé da bateria fechado, o nobreak pode continuar ligado; um relé pode colar; e os capacitores podem continuar carregados.
- "Saída não detectada" não prova que o nobreak está desligado. Um PZEM com defeito ou desconectado dá o mesmo resultado, então confirme com um multímetro.
- O GND da placa do nobreak pode não ser isolado da rede. Verifique antes de ligá-lo ao ESP32, porque a tensão pode chegar ao computador pelo USB.

## Hardware

- ESP32 DevKit V1 (ESP32-WROOM-32)
- Módulo de 4 relés acionado em nível LOW, com contatos NA
- 2 medidores PZEM-004T v3.0
- INA226 com shunt externo de 20 A / 75 mV
- Botão liga/desliga do nobreak substituído pelo contato NA (COM e NA) do relé IN3

| Função | GPIO / endereço |
|---|---|
| Relé IN1: rede | GPIO 25 |
| Relé IN2: carga | GPIO 26 |
| Relé IN3: botão do nobreak | GPIO 32 |
| Relé IN4: tensão da bateria (DC) | GPIO 33 |
| Botão de emergência (contato auxiliar NA; HIGH = acionado) | GPIO 23 |
| Sensor da porta (HIGH = fechada) | GPIO 13 |
| Relé do carregador da bateria (módulo novo, IN1) | GPIO 4 |
| ESP32 RX / TX dos PZEM | GPIO 19 / 18 |
| PZEM de entrada / saída | `0x06` / `0x07` |
| INA226 SDA / SCL | GPIO 21 / 22 |
| INA226 | `0x44` |
| Dados da fita de LED (12 V, por buffer de 5 V) | GPIO 27 |
| ESP32 TX / RX para o Raspberry Pi | GPIO 17 / 16 |

Para desenhar o circuito, veja [PINAGEM.md](PINAGEM.md).

O PZEM de entrada fica depois do relé de rede. Por isso, com a rede cortada, ele fica sem tensão e o CSV registra zero com `ent_ok` em `0`. Depois que o relé fecha, ele leva cerca de 3 s para voltar a responder.

## Instalação

1. Instale na Arduino IDE o pacote **esp32** (compilado com a versão 3.3.12).
2. Em **File > Preferences > Sketchbook location**, selecione a pasta deste projeto. As bibliotecas já estão em `libraries/`:
   - PZEM004Tv30 1.2.1
   - INA226_WE 1.3.0
   - Adafruit NeoPixel 1.15.5
   - ArduinoJson 7.4.2
3. Abra `Teste_Hardware/Teste_Hardware.ino`.
4. Em **Tools > Board > esp32**, escolha **DOIT ESP32 DEVKIT V1** (ou **ESP32 Dev Module**).
5. Escolha a porta em **Tools > Port** e grave.
6. Abra o Monitor Serial em **115200 baud**.

## Modo de uso

Digite a opção no Monitor Serial e pressione Enter.

| Opção | Função |
|---|---|
| `1` | Ensaio padrão (125 s) |
| `2` | Ensaio rápido (8 s) |
| `3` | Ensaio com tempos personalizados |
| `4` | Modo manual |
| `5` | Imprime o CSV do último ensaio |
| `6` | Procura os PZEM nos endereços `0x01` a `0x10` |
| `s` | **Para o ensaio** e abre os relés |

Os tempos de 125 s e 8 s são os das etapas; ligar e desligar o nobreak soma alguns segundos.

### Modo manual

Serve para testar cada item separadamente. Digite `4` no menu para entrar.

| Comando | Função |
|---|---|
| `r` | Liga ou desliga a **rede** |
| `c` | Liga ou desliga a **carga** |
| `d` | Liga ou desliga a **bateria** |
| `b` | Pressiona o **botão do nobreak** por 3 s |
| `g` | Liga ou desliga o **carregador** da bateria |
| `f` | Testa a fita: vermelho, verde, azul e branco |
| `l` | Lê os sensores uma vez |
| `t` | Liga ou desliga a leitura contínua (a cada 1 s) |
| `s` | Abre todos os relés, inclusive bateria e carregador, sem sair do modo manual |
| `m` | Abre todos os relés e volta ao menu |

No modo manual, o carregador só liga com `g`, mas as proteções da carga continuam valendo. Os comandos `r`, `c`, `d`, `g` e `t` alternam: o primeiro envio liga e o segundo desliga. O comando `b` não verifica se o nobreak já está ligado.

**Exemplo: ligar, testar na bateria e desligar o nobreak**

1. `4`: entra no modo manual.
2. `t`: ativa a leitura contínua.
3. `d` e `r`: ligam a bateria e a rede.
4. `b`: liga o nobreak. Aguarde a tensão aparecer em `SAI`.
5. `c`: liga a carga. A corrente de `SAI` deve subir.
6. `r`: corta a rede. O nobreak passa para a bateria, e `BAT` deve indicar `descarga`.
7. `r`: religa a rede.
8. `c`: desliga a carga.
9. `r`: corta a rede.
10. `b`: desliga o nobreak. Confirme com um multímetro.
11. `m`: corta a bateria e volta ao menu.

> **Atenção:** `s` e `m` cortam rede, carga e bateria. Prefira desligar o nobreak com `b` antes. Capacitores da placa podem continuar carregados.

### Ensaio automático

1. Escolha `1`, `2` ou `3`. Na opção `3`, envie seis tempos inteiros em segundos, por exemplo `5 10 40 40 20 10` (mínimo de 1 s por etapa, 900 s no total).
2. Confira os tempos e envie `i` para iniciar. Qualquer outra tecla cancela, e `s` também volta ao menu.
3. Com a porta fechada, o ESP32 desliga o carregador e, se ele estava ligado há menos de 30 s, espera esse tempo para a tensão da bateria assentar. Depois liga a bateria e a rede, espera 5 s e, se a saída estiver sem tensão, pressiona o botão do nobreak por 3 s. As etapas começam quando a saída aparece ou, com um aviso, após 10 s.
4. São executadas as seis etapas:

| Etapa | Descrição | Rede | Carga | Padrão | Rápido |
|---|---|---|---|---|---|
| 1 | Estabilização inicial | ON | OFF | 5 s | 1 s |
| 2 | Rede sem carga | ON | OFF | 10 s | 1 s |
| 3 | Rede com carga | ON | ON | 40 s | 2 s |
| 4 | Bateria com carga | OFF | ON | 40 s | 2 s |
| 5 | Rede restaurada com carga | ON | ON | 20 s | 1 s |
| 6 | Rede sem carga final | ON | OFF | 10 s | 1 s |

5. No fim, a rede e a carga abrem, o nobreak é desligado se a saída ainda tiver tensão, a bateria é cortada e o relatório mostra média, mínimo e máximo por etapa.

Enviar `s` durante o ensaio abre rede e carga na hora e inicia o desligamento do nobreak. Um segundo `s` cancela o pulso e corta a bateria.

Se um sensor parar de responder, o programa avisa e o ensaio continua.

### Carga da bateria

Fora dos ensaios, a fonte de 13,5 V carrega a bateria pelo relé do GPIO 4. O menu mostra a situação: `aguardando`, `carregando`, `carregada` ou `FALHA`. O Serial avisa ao começar, ao terminar e em caso de falha.

| Situação | O que acontece |
|---|---|
| ESP32 ligado ou fim de qualquer ensaio | Começa a carregar |
| Tensão ≥ 12,8 V, variando menos de 0,05 V e corrente de carga < 0,15 A por 5 min | Bateria carregada: corta |
| Carregada e tensão < 12,6 V por 1 min | Volta a carregar |
| Início de ensaio, modo manual ou emergência | Corta |
| Porta aberta | Continua carregando |

Proteções, com 2 s de tolerância: corrente de carga acima de 1,5 A, tensão acima de 14,6 V ou abaixo de 10 V, INA226 sem resposta ou em overflow. Também há um limite de 8 h. Em falha, o carregador só volta depois do próximo ensaio ou com `g` no manual. Os limites ficam no início do firmware (`CARGA_*`).

Os 12,8 V consideram a queda do diodo. Com a fonte em 13,5 V, a bateria fica em cerca de 12,8 a 13,1 V: a tensão se mantém estável, mas a carga não chega a 100 %.

### Emergência e porta

| Evento | O que acontece | Para voltar |
|---|---|---|
| Emergência | Abre todos os relés e encerra o ensaio | Solte o botão e envie `r`, ou rearme pelo [painel](raspberry/README.md#painel-de-operação) |
| Porta aberta no ensaio | Abre todos os relés e pausa, sem limite de tempo | Feche a porta e envie `c`: o nobreak é religado e a **etapa recomeça**. `s` encerra |
| Porta aberta na espera do carregador | Cancela o ensaio antes de energizar | Feche a porta e inicie de novo |
| Porta aberta fora do ensaio | Bloqueia o início e, no manual, os relés | Feche a porta |

No CSV, a coluna `evento` vale `0` normal, `1` pausa, `2` retomada e `3` emergência. Na linha do evento, as medições são as últimas antes do corte e não entram nas médias. Depois de uma pausa, a média da etapa usa só a última tentativa.

**Estas entradas não substituem a proteção física.** Um relé pode colar, e a rede continua presente antes dos relés. Um fio solto no botão de emergência (contato NA) não é detectado.

### Fita de LED

| Cor | Significado |
|---|---|
| Branco | Fora de ensaio |
| Azul | Ensaio em andamento, incluindo ligar e desligar o nobreak |
| Verde piscando | Ensaio concluído sem erro |
| Vermelho piscando | Erro no ensaio |
| Vermelho piscando rápido | Parada de emergência |
| Amarelo piscando | Pausa por porta aberta |

São erros: INA226 sem resposta ou overflow da bateria por 2 s, saída ainda presente após desligar e PZEM sem resposta por 2 s quando deveria ter tensão. O PZEM de entrada só conta com o relé de rede fechado, e o de saída, com o relé de carga fechado durante as etapas; os dois têm 5 s de tolerância após o relé fechar. Por isso, o ensaio rápido não chega a verificar o PZEM de saída. O vermelho permanece até o fim do ensaio, e o sinal final fica aceso até o próximo comando. Parar com `s`, sem erro, volta ao branco.

Verde significa apenas que o ensaio terminou, não que a placa foi aprovada. A fita **não é sinalização de segurança**.

### Como ler as medições

- `ENT`: entrada AC. `SAI`: saída AC. `BAT`: bateria.
- Corrente da bateria **positiva** é descarga; **negativa** é carga.
- `SEM RESPOSTA`: sensor com falha ou, no caso do PZEM, sem tensão AC.
- `OVERFLOW!`: corrente da bateria acima da faixa de medição (cerca de 20 A).

### Salvar o CSV

1. Após o ensaio, envie `5`.
2. Copie o texto entre `INICIO CSV` e `FIM CSV`.
3. Salve em um arquivo com extensão `.csv`.

Os dados ficam na RAM e se perdem quando o ESP32 reinicia. Reabrir o Monitor Serial pode reiniciá-lo.

As colunas `ent_ok`, `sai_ok` e `bat_ok` valem `1` com leitura válida e `0` sem leitura. Sem leitura, o valor gravado é zero e **não é uma medição**.

### Raspberry Pi

Os eventos e as medições do ensaio também saem pela UART (GPIO 17), em JSON. No Raspberry, `python3 raspberry/receber_uart.py` mostra os dados e salva o CSV de cada ensaio automaticamente.

Para operar pelo navegador, use o [painel](raspberry/README.md#painel-de-operação): `python3 raspberry/painel.py`. Pelo terminal, use `python3 raspberry/controlar.py --rapido`. **O início energiza a bancada.** Num ensaio iniciado pelo Raspberry, o ESP32 para se ficar 3 s sem mensagem dele; isso não substitui a emergência. A emergência pode ser rearmada pelo painel, na tela da bancada, com o botão físico solto. Retomar após a pausa continua no Monitor Serial. **Os comandos ainda não foram testados na bancada.** Ligação, aviso de isolação, regras e formato em [PROTOCOLO_UART.md](PROTOCOLO_UART.md).

### Ver os gráficos

A página em `raspberry/` mostra o CSV em gráficos e precisa só do Python 3. Na pasta do projeto:

```bash
python raspberry/servidor.py
```

No Raspberry Pi, use `python3`. Abra `http://localhost:8080`. Mais detalhes em [raspberry/README.md](raspberry/README.md).

## Estrutura do projeto

| Caminho | Conteúdo |
|---|---|
| `Teste_Hardware/` | Firmware da bancada, incluindo emergência, porta e fita de LED |
| `camera_flir/` | Gravação e análise da câmera térmica FLIR, comandada pelo painel ([detalhes](camera_flir/README_PI.md)) |
| `libraries/` | Bibliotecas usadas |
| `raspberry/` | Painel web, recepção e comando pela UART e página de gráficos dos resultados |
| `PROTOCOLO_UART.md` | Comunicação com o Raspberry |
| `PINAGEM.md` | Relação de IOs para o desenho do circuito |
| `teste_ina/` | Varredura I²C e identificação do INA226 |
| `Algoritmo_Pzem004t.ino` | Exemplo de leitura dos PZEM (usa os pinos 16/17 e os endereços `0x05`/`0x06`) |
| `INA226_ESP32_calibrado/` | Exemplo calibrado do INA226 |
| `Contexto.md` | Contexto do projeto completo (ESP32 e Raspberry Pi) |

O `Contexto.md` descreve a versão com Raspberry Pi e adota o sinal oposto para a corrente da bateria. Neste firmware vale a convenção descrita acima.
