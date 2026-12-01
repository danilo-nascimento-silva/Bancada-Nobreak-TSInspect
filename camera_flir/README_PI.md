# Bancada térmica de nobreak (Raspberry Pi 5)

Container (Ubuntu 22.04 ARM64 + Spinnaker 4.4.0.246 + PySpin) que grava a câmera FLIR A70 e, quando houver,
fala com o ESP32 da bancada pela UART, tudo sincronizado, com um **gerente de testes web**.

## Organização

```
pi/                          -> copiado para ~/flir_ensaio no Pi (no PC: Z:\flir_ensaio)
├── Dockerfile, docker-compose.yml
├── sdk/                     pacotes Spinnaker/PySpin ARM64 (baixados da Teledyne; fora do git)
├── receitas/                *.json: tempos, câmera, ROIs e critérios de aprovação
├── ensaio/                  biblioteca (roda no container)
│   ├── config.py  camera.py  esp32.py  registro.py
│   ├── receita.py           carrega/valida receitas
│   ├── analise.py           características por ROI/etapa + critérios -> veredito
│   └── orquestra.py         roteiro do ensaio (pré-roll, START, etapas, pós-roll, análise)
├── servidor/                gerente de testes web (Flask)
├── modos/                   linha de comando: so_camera, ensaio_simulado, ensaio_completo
├── analise/                 roda no PC: verificar_ensaio.py, extrair_features.py
└── ensaios/                 gravações (uma pasta por ensaio)
```

O código (`ensaio/`, `modos/`, `servidor/`) e as `receitas/` são montados do host: editar **não exige rebuild**
(só reiniciar o gerente: `docker compose restart gerente`). Só `Dockerfile`/SDK exigem `docker compose build`.

## Gerente de testes (web)

```bash
cd ~/flir_ensaio
docker compose build            # 1ª vez / quando o Dockerfile mudar (agora inclui Flask)
docker compose up -d gerente    # fica ligado; reinicia sozinho com o Pi
```

Abra **http://172.16.10.112:8000** (IP do Pi; porta em `PORTA_WEB`). Na página:
- escolha a **receita**, a **placa**, o **ESP32** (Simulado / Real) e a **câmera** (Real / Sintética) e clique em *Iniciar*;
- acompanhe fase, etapa, temperatura da câmera, telemetria e log; *Cancelar* envia `STOP` ao ESP32;
- o **histórico** lista os ensaios (lidos das pastas); clique num para ver veredito, critérios, características,
  gráfico de temperatura com as etapas e as imagens (com as ROIs desenhadas).

Só roda **um ensaio por vez**. A câmera é aberta apenas durante o ensaio, então ela fica livre entre eles
(o `flir_camera_server` da máquina cepedi continua precisando estar parado). Sem autenticação: só em rede confiável.

Logs do serviço: `docker compose logs -f gerente`.

## Receitas (receitas/<nome>.json)

```json
{
  "nome": "completo", "descricao": "...",
  "etapas_ms": [5000, 10000, 40000, 40000, 20000, 10000],
  "telemetria_ms": 1000,
  "camera": {"intervalo_s": 1.0, "pre_roll_s": 10, "pos_roll_s": 30, "emissividade": 0.95, "distancia_m": 0.30},
  "limiar_ponto_quente_c": 5.0,
  "rois": {"transformador": [100, 80, 220, 200]},
  "criterios": [
    {"roi": "transformador", "etapa": 3, "metrica": "tmax_c", "max": 85.0},
    {"roi": "transformador", "etapa": "todas", "metrica": "taxa_c_min", "max": 8.0}
  ]
}
```

- `etapas_ms`: 6 etapas, como o firmware. Etapas: 0 baseline, 1 rede s/ carga, 2 rede c/ carga, 3 bateria c/ carga,
  4 rede restaurada c/ carga, 5 rede s/ carga final.
- `rois`: `[x0, y0, x1, y1]` em pixels (imagem 640×480). Sem ROIs (ou `"cena"`) = imagem inteira.
- Métricas dos critérios (`max` e/ou `min`; `etapa` = 0..5 ou `"todas"`):

| Métrica | Significado |
|---|---|
| `tmax_c` | maior temperatura da ROI na etapa |
| `tmedia_c` | temperatura média da ROI |
| `dt_baseline_c` | aumento da média em relação à baseline (frames antes do START) |
| `dtmax_pixel_c` | maior aquecimento de um pixel em relação à baseline |
| `taxa_c_min` | inclinação (°C/min) da temperatura média na etapa |
| `area_quente_px` | pixels que aquecem mais que `limiar_ponto_quente_c` acima da baseline (último frame da etapa) |

Veredito: `aprovado` (todos os critérios ok), `reprovado`, `sem_criterios`, `nao_concluido` (cancelado/abortado),
`sem_dados` (sem frames antes do START). **Os valores de `completo.json` são exemplos**: ajuste ROIs e limites à placa.
Para definir ROIs, grave com `so_camera` e abra a imagem no histórico (as ROIs aparecem desenhadas após um ensaio).

## Linha de comando (sem a página)

```bash
# só a câmera (posicionar a câmera, definir ROIs)
docker compose run --rm ensaio python3.10 -m modos.so_camera --duracao 60

# ensaio com ESP32 SIMULADO, câmera real
docker compose run --rm ensaio python3.10 -m modos.ensaio_simulado --receita rapido --placa P07

# ensaio REAL (câmera + ESP32 pela UART)
docker compose run --rm ensaio python3.10 -m modos.ensaio_completo --receita completo --placa P07
```
Acrescente `--sem-camera` ao simulado para usar câmera sintética. Ctrl+C num ensaio real envia `STOP` ao ESP32.

## O que sai (ensaios/<receita>_<placa>_<data-hora>/)

| Arquivo | Conteúdo |
|---|---|
| `frames/frame_<n>_<t_ms>.png` | PNG 16 bits, valores brutos. `celsius = raw / 100 − 273,15` |
| `frames.csv` | n, arquivo, t_ms, tmin/tmedia/tmax (°C) |
| `eventos.csv` | `START_ENVIADO`, `TEST_STARTED`, `STEP_STARTED`, `TEST_FINISHED`/`TEST_ABORTED` |
| `telemetria.csv` | estado, etapa, relés, Vin/Vout/Vbat |
| `features.csv`, `resultado.json` | características por ROI/etapa e avaliação dos critérios |
| `metadados.json` | receita usada, placa, parâmetros, resultado, veredito, frames salvos/incompletos |

`t_ms` é o relógio da gravação (o mesmo em todos os CSVs); as etapas vão de 0 a 5 como no firmware.

## Análise no PC

```powershell
cd C:\Users\CEPEDI\Documents\camera_flir\pi\analise
python verificar_ensaio.py Z:\flir_ensaio\ensaios\<pasta> --png preview.png
python extrair_features.py Z:\flir_ensaio\ensaios\<pasta> --rois rois.json
```

## Preparação do Pi (uma vez)

```bash
# rede da câmera (não persiste após reiniciar)
sudo sysctl -w net.core.rmem_max=33554432 net.core.rmem_default=33554432 net.core.netdev_max_backlog=10000
sudo sysctl -w net.ipv4.conf.all.rp_filter=0 net.ipv4.conf.default.rp_filter=0 net.ipv4.conf.eth0.rp_filter=0
# UART do ESP32: raspi-config -> Interface Options -> Serial Port: login shell = NÃO, hardware serial = SIM
ls -l /dev/serial0
```

## Se algo falhar

- "Nenhuma câmera FLIR encontrada": rede/RPF, câmera em outra sub-rede, ou outro cliente com ela (erro `-1005`).
- Muitos frames incompletos: jumbo frames (`sudo ip link set eth0 mtu 9000`) ou `FLIR_PACKET_SIZE=1400`.
- `could not open port /dev/serial0`: serial desabilitada ou ESP32 não ligado (use ESP32 "Simulado").
- Porta 8000 ocupada: defina `PORTA_WEB=8080` ao subir (`PORTA_WEB=8080 docker compose up -d gerente`).
