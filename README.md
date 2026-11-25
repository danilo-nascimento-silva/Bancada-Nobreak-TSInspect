# Bancada de Teste de Nobreak

Firmware para ESP32 que testa o hardware de uma bancada de ensaio de nobreak. Ele aciona a rede, a carga e o botão do nobreak, e mede entrada, saída e bateria. Toda a operação é feita pelo Monitor Serial.

> **Status:** testado em bancada. Os valores medidos não são aprovados nem reprovados automaticamente.

## ⚠️ Segurança

- A bancada trabalha com tensão da rede. Use o botão de emergência e os fusíveis, e nunca dependa só do software.
- **Desligar os relés não garante a saída desenergizada:** o nobreak pode continuar alimentando a carga pela bateria.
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
| Relé IN4: reserva (sempre OFF) | GPIO 33 |
| ESP32 RX / TX dos PZEM | GPIO 19 / 18 |
| PZEM de entrada / saída | `0x06` / `0x07` |
| INA226 SDA / SCL | GPIO 21 / 22 |
| INA226 | `0x44` |

Para desenhar o circuito, veja [PINAGEM.md](PINAGEM.md).

O PZEM de entrada fica antes do relé de rede. Por isso, com a rede cortada, a tensão continua aparecendo e só a corrente cai.

## Instalação

1. Instale na Arduino IDE o pacote **esp32** (compilado com a versão 3.3.12).
2. Em **File > Preferences > Sketchbook location**, selecione a pasta deste projeto. As bibliotecas já estão em `libraries/`:
   - PZEM004Tv30 1.2.1
   - INA226_WE 1.3.0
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
| `b` | Pressiona o **botão do nobreak** por 3 s |
| `l` | Lê os sensores uma vez |
| `t` | Liga ou desliga a leitura contínua (a cada 1 s) |
| `s` | Abre os relés e solta o botão, sem sair do modo manual |
| `m` | Abre os relés e volta ao menu |

Os comandos `r`, `c` e `t` alternam: o primeiro envio liga e o segundo desliga. O comando `b` não verifica se o nobreak já está ligado.

**Exemplo: ligar, testar na bateria e desligar o nobreak**

1. `4`: entra no modo manual.
2. `t`: ativa a leitura contínua.
3. `r`: liga a rede.
4. `b`: liga o nobreak. Aguarde a tensão aparecer em `SAI`.
5. `c`: liga a carga. A corrente de `SAI` deve subir.
6. `r`: corta a rede. O nobreak passa para a bateria, e `BAT` deve indicar `descarga`.
7. `r`: religa a rede.
8. `c`: desliga a carga.
9. `r`: corta a rede.
10. `b`: desliga o nobreak. Confirme com um multímetro.
11. `m`: volta ao menu.

> **Atenção:** `s` e `m` abrem os relés, mas **não desligam o nobreak**. Use `b` antes de sair.

### Ensaio automático

1. Escolha `1`, `2` ou `3`. Na opção `3`, envie seis tempos inteiros em segundos, por exemplo `5 10 40 40 20 10` (mínimo de 1 s por etapa, 900 s no total).
2. Confira os tempos e envie `i` para iniciar. Qualquer outra tecla cancela, e `s` também volta ao menu.
3. O ESP32 liga a rede e, se a saída estiver sem tensão, pressiona o botão do nobreak por 3 s. As etapas começam quando a saída aparece ou, com um aviso, após 10 s.
4. São executadas as seis etapas:

| Etapa | Descrição | Rede | Carga | Padrão | Rápido |
|---|---|---|---|---|---|
| 1 | Estabilização inicial | ON | OFF | 5 s | 1 s |
| 2 | Rede sem carga | ON | OFF | 10 s | 1 s |
| 3 | Rede com carga | ON | ON | 40 s | 2 s |
| 4 | Bateria com carga | OFF | ON | 40 s | 2 s |
| 5 | Rede restaurada com carga | ON | ON | 20 s | 1 s |
| 6 | Rede sem carga final | ON | OFF | 10 s | 1 s |

5. No fim, os relés abrem, o nobreak é desligado se a saída ainda tiver tensão, e o relatório mostra média, mínimo e máximo por etapa.

Enviar `s` durante o ensaio abre os relés na hora e inicia o desligamento do nobreak. Um segundo `s` cancela esse desligamento.

Se um sensor parar de responder, o programa avisa e o ensaio continua.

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

### Ver os gráficos

A página em `raspberry/` mostra o CSV em gráficos e precisa só do Python 3. Na pasta do projeto:

```bash
python raspberry/servidor.py
```

No Raspberry Pi, use `python3`. Abra `http://localhost:8080`. Mais detalhes em [raspberry/README.md](raspberry/README.md).

## Estrutura do projeto

| Caminho | Conteúdo |
|---|---|
| `Teste_Hardware/` | Firmware da bancada |
| `libraries/` | Bibliotecas usadas |
| `raspberry/` | Página de gráficos dos resultados |
| `PINAGEM.md` | Relação de IOs para o desenho do circuito |
| `teste_ina/` | Varredura I²C e identificação do INA226 |
| `Algoritmo_Pzem004t.ino` | Exemplo de leitura dos PZEM (usa os pinos 16/17 e os endereços `0x05`/`0x06`) |
| `INA226_ESP32_calibrado/` | Exemplo calibrado do INA226 |
| `Contexto.md` | Contexto do projeto completo (ESP32 e Raspberry Pi) |

O `Contexto.md` descreve a versão com Raspberry Pi e adota o sinal oposto para a corrente da bateria. Neste firmware vale a convenção descrita acima.
