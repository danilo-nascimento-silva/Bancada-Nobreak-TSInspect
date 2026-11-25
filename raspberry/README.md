# Página de resultados

Mostra em gráficos o CSV gerado pelo firmware (opção `5`). Roda no Raspberry Pi só com o Python 3: não precisa de internet nem de bibliotecas extras.

## Executar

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
