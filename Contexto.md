Contexto completo — Desenvolvimento ESP32 ↔ Raspberry Pi 4
Projeto: GIGA / Bancada de Testes Funcionais de PCB de Nobreak, TS Shara
Data do repasse: 20/10/2026
Status do pacote: congelamento da versão de software de teste 05 para continuidade por outro desenvolvedor.
Escopo do responsável que recebe: assumir o desenvolvimento e manutenção do firmware no ESP32 e do programa Python e da integração UART no Raspberry Pi 4. O mesmo hardware, a mesma porta serial lógica e as conexões já testadas continuam em uso. A responsabilidade é pela integração ponta a ponta entre os dispositivos, e não somente pelos sensores ou pelo script Python.
Regra de transição: preservar o código-fonte entregue como base de referência (Teste 05), validar o funcionamento real antes de declarar aprovação e documentar qualquer alteração de protocolo ou comportamento. Não modificar de imediato a arquitetura para Tasks/multicore. O projeto elétrico e a energização de potência exigem revisão e validação específicas.
1. Objetivo e equipamentos
Construir bancada de engenharia para ensaio funcional de placas de nobreak. Referência adotada: TS Shara UPS Mini 600 VA, monovolt 115 V entrada/saída, código 4004, bateria interna 12 V / 5 Ah. A plataforma deverá executar uma sequência reprodutível de energização, carga e retirada/restituição da rede; registrar grandezas elétricas; futuramente correlacionar dados com imagens térmicas da FLIR A70 gerenciada pelo Raspberry Pi.
Arquitetura de instrumentação proposta:
- Entrada AC: rede elétrica → PZEM-004T de entrada → relé de corte de rede → placa do nobreak.
- Saída AC: placa do nobreak → PZEM-004T de saída → circuito de comando da carga → carga fixa aproximada 150–200 W.
- Bateria DC: bateria real 12 V / 5 Ah monitorada via INA226 I²C e shunt externo devidamente dimensionado para correntes elevadas.
- ESP32: medições elétricas, lógica das etapas, controle de relés (futuramente físico), recepção/transmissão UART, estados e condições de segurança.
- Raspberry Pi 4: configuração e início/fim do ensaio, logs e armazenamento, interface supervisória futura, FLIR A70 (Ethernet/PoE), sincronização e histórico de medições.
- Proteção: parada de emergência física, intertravamentos e desligamento seguro ainda dependem de projeto e validação de hardware. A bateria pode manter a saída do nobreak energizada após cortar a entrada AC.
Fora do escopo da versão atual: variação contínua da tensão de entrada; fonte AC variável, sobretensão e carga variável. Pretende-se fazer cortes de rede / possível subtensão por relé conforme escopo elétrico validado. Não se pretende usar PZEM como osciloscópio ou medir o instante exato de transferência. Falhas que persistam o bastante para afetar a carga deverão ser observadas nas medições periódicas, respeitadas as limitações dos sensores.
2. Decisões fundamentais e justificativas
1. ESP32 é o executor autônomo; Raspberry é o supervisor. O Raspberry envia CONFIG com tempos e periodicidade e depois START. O ESP32 percorre sozinho seis etapas. Motivo: independência da latência do Linux e do tráfego UART; a Raspberry não precisa comandar cada relé em cada transição.
2. Receita fixa no firmware; tempos configuráveis. A sequência, estados dos relés e número de etapas são conhecidos pelo ESP32. Motivo: testes padronizados e configuração leve. Há exatamente seis durações steps_ms.
3. Aquisição separada da transmissão. A função atualizarSensores() atualiza uma struct Sensores; atualizarTelemetria() monta uma fotografia dos dados disponíveis no intervalo telemetry_ms. Futuramente cada sensor terá seu intervalo/estado de validade próprio. Motivo: não bloquear a máquina de estados aguardando leituras.
4. Protocolo UART textual JSON Lines (NDJSON): cada objeto JSON ocupa uma linha, terminada em \n; 115200 baud, 8N1 e lógica 3,3 V. Motivo: legível, depurável com terminal, extensível. Padrão de mensagem v, type, id, data; test_id/seq quando aplicável.
5. Arquitetura simples Arduino. Preferência expressa: setup() + loop(), funções curtas, temporização millis(), sem criar FreeRTOS Tasks, sem fixar atividades em núcleos. Isso foi discutido e deliberadamente adiado para não interromper o avanço com estudo de infraestrutura.
6. Falha de comunicação deverá provocar parada segura. Intenção: PING 1 vez/segundo, timeout inicial 3 segundos, desligamento seguro e estado de falha/aborto. Não implementado no Teste 05; não supor que esteja ativo.
7. Modo manual foi decidido para futura implementação. Haverá leitura pontual e controle individual dos relés, com bloqueio durante RUNNING e intertravamentos. Não implementado no Teste 05.
8. FLIR A70 gerenciada pelo Raspberry com taxa própria, independente da aquisição elétrica. Sincronizar registros via ID de ensaio e tempo/timestamps; o esquema definitivo de relógios ainda será projetado.
9. Software incremental: inicialmente JSON PING/ACK; CONFIG; GET_STATUS; stream; máquina de estados e START/STOP; heartbeat; integração de sensores; acionamentos físicos apenas após segurança.
3. Sequência de seis etapas
Os tempos e estados abaixo são o modelo de receita para ensaio. Estado de relé ON/OFF significa conexão lógica desejada, não o nível GPIO nem uma evidência de contato físico.
Etapa	Descrição	Rede	Carga	Duração padrão
1	Baseline / estabilização inicial	ON	OFF	5 s (5000 ms)
2	Rede sem carga	ON	OFF	10 s (10000 ms)
3	Rede com carga	ON	ON	40 s (40000 ms)
4	Bateria com carga (rede retirada)	OFF	ON	40 s (40000 ms)
5	Rede restaurada com carga	ON	ON	20 s (20000 ms)
6	Rede sem carga final	ON	OFF	10 s (10000 ms)
	Total			125 s


Receita rápida de desenvolvimento: [1000,1000,2000,2000,1000,1000], duração total de 8 s; mesma sequência lógica.
Observação de engenharia: a ordem efetiva de comutação de contatos, o comportamento inicial da rede e as condições seguras precisam ser validadas antes de adicionar GPIO e energização.
4. Fluxo completo previsto
flowchart TD
 A[RPi abre UART] --> B[PING]
 B --> C[CONFIG com tempos e telemetria]
 C --> D[ESP valida e grava na RAM]
 D --> E[GET_STATUS confirma valores]
 E --> F[RPi envia START + test_id]
 F --> G[ESP RUNNING etapa 1]
 G --> H[Loop nao bloqueante: receber UART / atualizar etapa / sensores / telemetria / seguranca futura]
 H --> I{STOP, falha ou fim?}
 I -->|Etapa terminou| J[Avanca para proxima e envia EVENT]
 J --> H
 I -->|STOP| K[Reles simulados OFF, ABORTED, EVENT]
 I -->|Fim normal| L[Reles simulados OFF, FINISHED, EVENT]
 I -->|Falha futura| M[Parada segura, FAULT/ABORTED]
Atenção: esta visão inclui um ramo de falha futura; o código atual não o implementa.
5. Organização real do firmware ESP32 (Teste 05)
Arquivo: esp32/bancada_esp32.ino. Arduino IDE + ArduinoJson 7.x.
- setup(): USB debug Serial e UART Serial2, buffer, estados simulados desligados.
- loop(): receberSerial(), atualizarEnsaio(), atualizarSensores(), atualizarTelemetria(); verificação de segurança apenas como comentário.
- receberSerial(): acumula bytes até \n; ignora \r, descarta mensagem acima de 512 caracteres; chama processarJson().
- processarJson(): deserializeJson(), valida campos v/id/type e roteia comandos.
- comandoPing(), comandoConfig(), comandoGetStatus(), comandoStreamStart(), comandoStreamStop(), comandoStart(), comandoStop(): regras dos comandos.
- enviarJson(), enviarAck(), enviarErro(), enviarEvento(): formato padronizado de saída.
- aplicarEtapa(): atualiza dois bool simulados releRede e releCarga com arranjos fixos.
- atualizarEnsaio(): transições baseadas em millis(); envia evento de mudança e finalização.
- atualizarSensores(): a cada 200 ms atribui grandezas constantes a struct Sensores. Não é uma leitura física de 200 ms.
- atualizarTelemetria(): durante RUNNING ou streaming manual de teste, envia JSON no intervalo da receita; inclui dados simulados.
- nomeEstado() e estruturas Receita, Sensores e EstadoSistema.
Estados realmente implementados no enum: IDLE, CONFIGURED, RUNNING, FINISHED, ABORTED. FAULT e MANUAL foram planejados, mas não existem no código atual.
Detalhe operacional: START só é aceito em CONFIGURED. Após FINISHED ou ABORTED, enviar novo CONFIG para voltar a CONFIGURED antes de outro START. STOP só é aceito em RUNNING.
6. Organização real do Raspberry (Teste 05)
Arquivo: raspberry/bancada_rasp.py; Python 3 + pyserial.
- enviar_json() / receber_json(): serialização de dicionários JSON, escrita UART e leitura por linha.
- gerar_id(): ID inteiro sequencial no processo Python.
- aguardar_resposta() / executar_comando(): associa ACK/STATUS ao id; lida com EVENT/TELEMETRY incidentais (mas de modo simplificado).
- configurar() / conferir_configuracao(): CONFIG e GET_STATUS e verificação dos seis tempos.
- monitorar_ensaio(): recebe EVENT/TELEMETRY e envia STOP opcional em instante predefinido.
- main(): PING → CONFIG → GET_STATUS → START → monitoramento → GET_STATUS final.
- Parâmetros: PORTA_UART='/dev/serial0', BAUD=115200, TESTE_RAPIDO, TEMPOS_MS, TELEMETRIA_MS=1000, TEST_ID='TEST_005', PARAR_APOS_SEGUNDOS.
Importante: a versão atual do Python não envia PING periódico durante RUNNING. Isso é proposital para a etapa atual, pois a lógica de heartbeat ESP32 ainda não foi implementada.
7. Valores atualmente simulados
A função atualizarSensores() atribui constantes em vez de ler sensores:
Fonte	Variável	Valor de teste
PZEM AC entrada	entradaV, entradaA, entradaW	115,2 V; 1,50 A; 160,0 W
PZEM AC saída	saidaV, saidaA, saidaW	114,8 V; 1,30 A; 145,0 W
INA226 bateria	bateriaV, bateriaA	12,5 V; -0,80 A


Convenção planejada: corrente positiva para carga da bateria e negativa para descarga; orientar a montagem e inversão de sinais do shunt conforme a convenção acordada. Esses números não são medições reais nem coerência elétrica certificada para cada etapa. Os dados atuais permanecem fixos mesmo quando a rede lógica está desligada; não interpretá-los como diagnóstico.
A telemetria marca simulated: true; após integração real, incluir campos de validade por sensor, idade da última amostra e erros. Há um campo sample_age_ms global no código atual.
8. Interface e testes
Requisitos ambientais e conexões em README.md. Histórico factual em HISTORICO_VALIDACAO.md. Contrato em PROTOCOLO_UART.md.
Teste 01 a 04 foram reportados pelo operador como funcionando nos dispositivos reais. Teste 05 não recebeu confirmação de execução na conversa até este repasse. A presença de um arquivo pronto ou de validação estática de Python não equivale a comprovação física de START/STOP.
9. Pendências e limitações conhecidas
- Segurança crítica: sem heartbeat, watchdog de desconexão, intertravamentos ou GPIO real; abortar por STOP desliga somente bools simulados. Não conectar alimentação AC nem carga de potência.
- START/STOP ainda não homologados em bancada; verificar no hardware que as mensagens se intercalam corretamente com telemetria e eventos.
- Perda do EVENT ao esperar ACK: aguardar_resposta() exibe e consome EVENTs. Se um TEST_ABORTED chegar enquanto ela espera o ACK de STOP, monitorar_ensaio() pode não observá-lo e atingir timeout. Acompanhar no Teste 05 e depois refatorar para fila/receptor orientado a eventos.
- Sem receptor UART persistente no Raspberry: readline() e um processamento por vez; suficiente como demonstração, mas pode perder mensagens ou não tratar bem desvios/timeout; futuramente usar loop de distribuição com filas de ACK, EVENT e TELEMETRY.
- Sem persistência de medições: não há CSV/banco de dados final.
- Sem protocolo de segurança física: falta parada de emergência real, contatores/relés especificados, falha de sensor e limites de tensão/corrente. Saída do nobreak pode continuar energizada pela bateria.
- Sem modo manual: comandos previstos GET_DATA, SET_MODE, SET_RELAY não estão presentes.
- Sem FLIR operacional integrada: sincronização térmica futura é gerenciada pelo Raspberry.
- Sem frequências reais calibradas dos sensores; a simulação muda estrutura a cada 200 ms, mas PZEM/INA226 deverão ter cadências, limites e tempos de resposta definidos depois.
- Sem carimbo temporal de relógio comum; hoje millis()/uptime_ms e elapsed_ms são locais ao ESP32.
- Limites de recepção: 512 caracteres por mensagem inbound no ESP32; revisar caso comandos cresçam. Grandeza JSON serializada e carga UART devem ser monitoradas após integrar sensores.
- Sem validação da compilação ESP32 neste pacote: o Python foi verificado sintaticamente; ESP32 precisa ser compilado na IDE e executado.
10. Princípio de continuidade
Não refatorar o projeto para Tasks / núcleos agora. Continuar com funções pequenas, reaproveitar os comandos existentes, implementar uma melhoria testável por vez e documentar resultados reais. O colega deve sempre distinguir decisão aprovada, implementação no código e evidência física validada.