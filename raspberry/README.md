# Painel e resultados

## Painel de operação

Opera o ensaio, mostra estado, relés, porta, emergência e medições ao vivo, e abre os ensaios salvos. Precisa do pyserial e da [ligação pela UART](../PROTOCOLO_UART.md).

> ⚠️ **Iniciar um ensaio energiza a bancada.** O botão **PARAR** é software e não substitui a emergência. Os comandos e o heartbeat ainda estão em teste na bancada.

```bash
python3 raspberry/painel.py
```

| Onde | Endereço | O que pode |
|---|---|---|
| Tela da bancada (navegador do próprio Raspberry) | `http://localhost:8080` | Iniciar, parar, rearmar a emergência, acompanhar e ver resultados |
| Outro aparelho na mesma rede | `http://IP_DO_RASPBERRY:8080` | Acompanhar, ver resultados e **parar** |

- Na tela da bancada, use o endereço com `localhost`. Pelo IP, o painel trata o acesso como de rede e não permite iniciar nem rearmar.
- **Não há senha.** Qualquer pessoa na rede pode ver, parar um ensaio e adicionar um CSV. Não exponha à internet. Para bloquear a rede: `--host 127.0.0.1`.
- Acesso remoto à área de trabalho (VNC) ou um túnel SSH contam como a tela da bancada e **permitem iniciar e rearmar de longe**.
- Antes de iniciar, o painel pede para confirmar que você está junto à bancada.
- **Fechar o navegador não para o ensaio.** Encerrar o `painel.py` ou perder a UART para, em cerca de 3 s, um ensaio iniciado pelo Raspberry (veja as [regras](../PROTOCOLO_UART.md#regras)).
- PARAR vale para qualquer ensaio. No desligamento ele não faz nada, e não desliga o carregador fora do modo manual.
- **Rearmar a emergência:** o botão aparece na tela da bancada e só é liberado com o botão físico solto. O ensaio não é retomado, e o carregador pode ligar sozinho. Exige o firmware com o comando `REARM`.
- Retomar após a pausa pela porta é feito no Monitor Serial.
- As medições ao vivo só chegam durante o ensaio. Os eventos listados são os recebidos desde que o `painel.py` foi aberto.
- Ensaios iniciados no Monitor Serial também aparecem e têm o CSV salvo.
- Só um programa pode usar a porta serial: não rode junto com `controlar.py` nem `receber_uart.py`.

### Câmera térmica

O painel comanda o [serviço da câmera](../camera_flir/README_PI.md), que precisa estar rodando no mesmo Raspberry
(`http://127.0.0.1:8000`; outro endereço com `--camera`). **A integração ainda não foi testada no Raspberry nem na
bancada.**

| Situação | O que o painel faz |
|---|---|
| Antes do `START` | Abre a câmera e grava 10 s da placa fria. **PARAR**, porta aberta ou falha cancelam sem energizar |
| Câmera ou serviço indisponível | **Bloqueia o início** |
| Câmera ou serviço falha durante o ensaio (cerca de 6 a 10 s para perceber) | Manda **PARAR** e mostra o aviso |
| Depois do fim | A câmera grava mais 30 s; até terminar, não inicia outro ensaio com câmera |
| **Rodar sem câmera térmica** | Exige uma segunda confirmação; o CSV leva `sem-termica` no nome. Vale para um ensaio |

- **Isso não é proteção contra aquecimento:** nenhum limite de temperatura para a bancada, e a parada por falha é um comando por software.
- A regra vale **só para ensaios iniciados pelo painel**. `controlar.py` e o Monitor Serial não usam a câmera.
- Se um ensaio estiver em pausa há mais de 1 h, a gravação é encerrada e o painel manda parar.
- Ao lado de cada CSV analisado fica um `.termica.json` com o nome da gravação e o resultado.
- A imagem aparece no painel durante a gravação, inclusive pela rede.

#### Produtos

Em **Produtos e regiões térmicas** (`/produtos`, só na tela da bancada) você desenha as regiões sobre a imagem ao
vivo da câmera, define os critérios (temperatura máxima, subida sobre a placa fria, taxa em °C/min...) e salva por
produto. No painel, escolha o produto antes de iniciar: o resultado passa a ser aprovado ou reprovado pelos
critérios dele, e o nome do produto fica registrado ao lado do CSV. Sem produto, o ensaio só grava e mede.
Os limites precisam sair de ensaios com placas boas: o editor não os sugere.

## Página de resultados

Mostra em gráficos o CSV gerado pelo firmware (opção `5`). Roda no Raspberry Pi só com o Python 3: não precisa de internet nem de bibliotecas extras.

### Executar sem o painel

O `painel.py` já inclui esta página. Para só ver resultados, sem pyserial e sem a UART, use o `servidor.py`. Os dois usam a porta 8080: rode um de cada vez.

```bash
cd raspberry
python3 servidor.py
```

Abra `http://localhost:8080` no navegador do Raspberry.

Para acessar de outro computador da mesma rede:

```bash
python3 servidor.py --host 0.0.0.0
```

Abra `http://IP_DO_RASPBERRY:8080`. **A página não tem senha:** com essa opção, qualquer pessoa na rede pode ver e adicionar ensaios. Não exponha à internet.

## Usar

1. No Monitor Serial, envie `5` ao fim do ensaio e copie o texto.
2. Na página, abra **Adicionar ensaio** e cole o texto ou escolha um arquivo. O texto inteiro do Monitor Serial também é aceito.
3. Se quiser, informe uma identificação, como `placa-01`.
4. Clique em **Salvar e mostrar**.

Os ensaios ficam em `raspberry/dados/`, um CSV por ensaio, e nunca são sobrescritos. O nome usa a data e a hora do Raspberry ao **salvar**, não a hora do ensaio.

## Ler os gráficos

- Passe o mouse ou toque para ver os valores. Com o gráfico selecionado, use as setas do teclado.
- Faixa cinza: rede cortada.
- Sem leitura: a curva desce a zero e a página avisa. Esses zeros não entram nas médias nem no resumo.
- No CSV, `ent_ok`, `sai_ok` e `bat_ok` valem `1` com leitura válida e `0` sem leitura. CSVs antigos, sem essas colunas, continuam aceitos.
- Faixa amarela: pausa por porta aberta. Linha vermelha: parada de emergência. No CSV, `evento` vale `0` normal, `1` pausa, `2` retomada e `3` emergência.
- `▲`: overflow na corrente da bateria; o valor real pode ser maior.
- Corrente e potência da bateria: positivo é descarga, negativo é carga.
- Transferências mais rápidas que o intervalo entre amostras não aparecem.

## Iniciar junto com o Raspberry

Para o painel, use `painel.py` no `ExecStart`. O usuário precisa estar no grupo `dialout`. Com o painel rodando como serviço, pare-o (`sudo systemctl stop bancada`) antes de usar `controlar.py` ou `receber_uart.py`. O exemplo abaixo é o da página de resultados.

Crie `/etc/systemd/system/bancada.service`, trocando o usuário e o caminho:

```ini
[Unit]
Description=Pagina de resultados da bancada
After=network.target

[Service]
User=pi
WorkingDirectory=/home/pi/Bancada-Nobreak-TSInspect/raspberry
ExecStart=/usr/bin/python3 servidor.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Para acesso pela rede, acrescente `--host 0.0.0.0` ao fim de `ExecStart`. Depois:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now bancada
```

## Painel em contêiner (sobe com o Pi)

O painel pode rodar no Docker, como a câmera. Ele reinicia sozinho quando o Pi liga (`restart: unless-stopped`).

```
cd ~/Bancada-Nobreak-TSInspect/raspberry
docker compose up -d --build      # primeira vez
docker compose restart painel     # depois de git pull (o código é montado do host)
docker compose logs -f painel
```

- A UART (`/dev/ttyAMA0`) é passada ao contêiner; só ele pode usá-la. Pare o painel antigo (`~/reinicia.sh` / `python3 painel.py`) antes de subir o contêiner.
- Usa a rede do host, então a câmera (`flir_gerente`, porta 8000) continua em `127.0.0.1:8000` e as rotas só locais seguem valendo.
- Os CSVs ficam em `raspberry/dados` (volume).
- A rede da câmera (eth0 link-local) é do sistema, não do Docker: rode uma vez `sh cria_flir_permanente.sh` para que ela volte sozinha depois de reiniciar.
