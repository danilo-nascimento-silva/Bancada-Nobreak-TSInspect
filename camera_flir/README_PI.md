# Câmera térmica da bancada (Raspberry Pi 5)

Container (Ubuntu 22.04 ARM64 + Spinnaker 4.4.0.246 + PySpin) que grava a câmera FLIR A70 e analisa a gravação.
**Ele não fala com o ESP32.** Quem comanda a bancada é o [painel](../raspberry/README.md#painel-de-operação),
que manda a câmera gravar e repassa a ela os eventos e as medições do ensaio.

> **Status:** a captura com a câmera real foi testada com o `so_camera`. A integração com o painel foi testada
> só no computador, com câmera sintética e ESP32 simulado; **ainda não foi testada no Raspberry nem na bancada**.

## Organização

```
camera_flir/                 -> no Pi: ~/flir_ensaio
├── Dockerfile, docker-compose.yml
├── sdk/                     pacotes Spinnaker/PySpin ARM64 (baixados da Teledyne; fora do git)
├── receitas/                painel.json: usada nos ensaios do painel sem produto; as outras são exemplos
├── produtos/                um perfil por produto (regiões e critérios), gravado pelo editor do painel
├── ensaio/                  biblioteca (roda no container)
│   ├── camera.py            captura e validação das imagens
│   ├── sessao.py            gravação comandada pelo painel
│   ├── registro.py          eventos.csv, telemetria.csv, metadados.json
│   ├── receita.py           carrega e valida receitas
│   └── analise.py           características por região e etapa + critérios -> veredito
├── servidor/                serviço HTTP (Flask) e página de histórico
├── modos/so_camera.py       grava sem a bancada (posicionar, focar, definir regiões)
├── analise/                 roda no PC: verificar_ensaio.py, extrair_features.py
└── ensaios/                 gravações (uma pasta por ensaio; fora do git)
```

O código e as receitas são montados do host: editar **não exige rebuild**, só `docker compose restart gerente`.

## Serviço de gravação

```bash
cd ~/flir_ensaio
docker compose build            # 1ª vez ou quando o Dockerfile mudar
docker compose up -d gerente    # fica ligado; reinicia sozinho com o Pi
```

| Endereço | Quem acessa | Para quê |
|---|---|---|
| `/api/camera/*` | **só o próprio Pi** (localhost) | O painel inicia, alimenta e encerra a gravação, mostra a pré-visualização e edita os produtos |
| `http://IP_DO_PI:8000` | rede, sem senha | Histórico das gravações: imagens, temperatura e critérios |

A câmera só fica aberta durante uma gravação, uma de cada vez. Sem contato do painel por **20 s**, o serviço
encerra a gravação sozinho; há também um limite de 1 h por gravação, inclusive em pausa.

`CAMERA_FALSA=1 docker compose up -d gerente` usa uma câmera sintética, para testar o fluxo sem a FLIR.
**Não use em um ensaio de verdade:** a imagem é inventada. As gravações ficam com `"camera": "falsa"`.

## Produtos (regiões e critérios)

Cada produto tem um perfil: as regiões (ROIs) desenhadas na imagem e os critérios de temperatura por região e
etapa. Ele é criado na tela da bancada, em `http://localhost:8080/produtos`, desenhando as regiões sobre a imagem
ao vivo da câmera. Os perfis ficam em `produtos/<nome>.json` (no Pi: `~/flir_ensaio/produtos/`) e podem ser
guardados no git. No painel, o produto é escolhido antes de iniciar o ensaio; sem produto, o ensaio só grava e mede.

- As regiões são em pixels da imagem de 640x480. Se a câmera ou a placa mudarem de posição, desenhe de novo.
- A câmera abre para a pré-visualização só enquanto a página de produtos está aberta e fecha em cerca de 12 s sem pedidos.
- O perfil guarda emissividade e distância, mas **elas ainda não são aplicadas na câmera**.
- Os tempos das etapas não fazem parte do perfil: vêm do painel, a cada ensaio.
- O nome do produto e as regiões ficam registrados no `metadados.json` de cada gravação.

## O que acontece num ensaio

1. O painel pede a gravação. O serviço abre a câmera, **descarta as 30 primeiras imagens** e só responde com a
   primeira imagem válida salva. Imagens iniciais podem vir zeradas ou de uma captura anterior.
2. Grava a **referência da placa fria** (`pre_roll_s`, 10 s) antes de o painel enviar o `START`.
3. Durante o ensaio, recebe eventos e medições a cada 1 s.
4. No fim, grava o `pos_roll_s` (30 s) e analisa, se o ensaio completou as etapas.

Imagens com temperatura fora de -40 a 700 °C não são salvas. A regra para falha da câmera está no
[painel](../raspberry/README.md#câmera-térmica).

## Antes de usar as temperaturas

- **A medição não foi validada.** Emissividade e distância da receita **não são aplicadas na câmera**.
- Partes metálicas podem aparecer mais quentes ou frias do que são (reflexo e emissividade).
- A receita `painel.json` **não tem regiões nem critérios**: o resultado é `sem_criterios` (nem aprovado, nem
  reprovado). Os limites de `completo.json` são só exemplos.
- Defina as regiões só depois de ajustar foco e posição; se um deles mudar, refaça.

## Gravar sem a bancada

```bash
cd ~/flir_ensaio
docker compose run --rm ensaio python3.10 -m modos.so_camera --duracao 60
```

Acrescente `--sem-camera` para a câmera sintética. Não rode durante uma gravação do painel.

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

- `etapas_ms`: 6 etapas, como o firmware (nos ensaios do painel, valem os tempos escolhidos nele). Etapas: 0 baseline, 1 rede s/ carga, 2 rede c/ carga, 3 bateria c/ carga,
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
`sem_dados` (sem referência ou sem etapa completa), `erro_camera` e `erro_analise`. **Os valores de `completo.json` são exemplos**: ajuste ROIs e limites à placa.
Para definir ROIs, grave com `so_camera` e abra a imagem no histórico (as ROIs aparecem desenhadas após um ensaio).

## O que sai (ensaios/ensaio_<placa>_<data-hora>/)

| Arquivo | Conteúdo |
|---|---|
| `frames/frame_<n>_<t_ms>.png` | PNG 16 bits, valores brutos. `celsius = raw / 100 − 273,15` |
| `frames.csv` | n, arquivo, t_ms, tmin/tmedia/tmax (°C): 1 imagem por segundo |
| `frames_etapas.csv` | a que fase pertence cada imagem: `referencia`, `etapa` (com o número e o nome), `transicao` ou `pos` |
| `eventos.csv` | eventos do firmware (`TEST_STARTED`, `STEP_STARTED`, `TEST_PAUSED`...) |
| `telemetria.csv` | estado, etapa, relés, Vin/Vout/Vbat |
| `features.csv`, `resultado.json` | características por região e etapa, e os critérios (só em ensaio completo) |
| `metadados.json` | receita, produto, placa, resultado, veredito, imagens salvas, incompletas e descartadas, e `etapas` (início, fim e nº de imagens de cada etapa) |

`t_ms` é o relógio da gravação, o mesmo em todos os CSVs. A referência da placa fria são as imagens anteriores ao
`TEST_STARTED`. Cada etapa vai do `STEP_STARTED` ao evento que a encerra: ligar e desligar o nobreak e as pausas
ficam de fora e, numa etapa recomeçada, vale a última tentativa.

## Análise no PC

```powershell
cd C:\Users\CEPEDI\Documents\camera_flir\pi\analise
python verificar_ensaio.py Z:\flir_ensaio\ensaios\<pasta> --png preview.png
python extrair_features.py Z:\flir_ensaio\ensaios\<pasta> --rois rois.json
```

## Rede da câmera

A câmera é ligada à `eth0` do Pi por um switch e usa endereço automático (`169.254.x.x`). O Pi precisa de um endereço
na mesma faixa na `eth0`; sem endereço IPv4, o SDK nem procura a câmera. Para uma conexão que vale até reiniciar:

```bash
sudo nmcli connection add save no type ethernet ifname eth0 con-name flir-temp \
  ipv4.method link-local ipv4.never-default yes ipv6.method disabled
sudo nmcli connection up flir-temp
```

Num teste curto, a captura funcionou sem outros ajustes. Se houver muitas imagens incompletas, veja abaixo.

## Se algo falhar

- "Nenhuma câmera FLIR encontrada": endereço da `eth0` (acima), câmera desligada ou outro programa usando a câmera
  (erro `-1005`).
- Muitos frames incompletos: jumbo frames (`sudo ip link set eth0 mtu 9000`) ou `FLIR_PACKET_SIZE=1400`.
- Porta 8000 ocupada: defina `PORTA_WEB` ao subir e informe ao painel com `--camera http://127.0.0.1:PORTA`.
