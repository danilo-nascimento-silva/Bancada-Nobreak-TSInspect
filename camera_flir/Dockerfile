# Imagem ARM64 (Raspberry Pi 5) -- Ubuntu 22.04 + Spinnaker 4.4.0.246 + PySpin (Python 3.10)
# Construir NO Pi (arm64):  docker compose build
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    python3.10 python3-pip python3.10-dev \
    libavcodec58 libavformat58 libswscale5 libswresample3 libavutil56 \
    libusb-1.0-0 libpcre2-16-0 libdouble-conversion3 \
    qtbase5-dev qtchooser qt5-qmake qtbase5-dev-tools \
    ethtool \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Pacotes oficiais baixados do site da Teledyne (ficam em ./sdk, fora do git)
COPY sdk/spinnaker-4.4.0.246-jammy-arm64-pkg.tar.gz /tmp/sdk.tar.gz
COPY sdk/spinnaker_python-4.4.0.246-cp310-cp310-linux_aarch64.tar.gz /tmp/pyspin.tar.gz

# Extrai os .deb com dpkg-deb -x (sem scripts de pos-instalacao, que quebram sem udev).
# Pula pacotes de desenvolvimento, documentacao e SpinView.
# (spinupdate precisa ficar: o PySpin carrega libSpinUpdate.so.4 dele)
RUN mkdir /tmp/sdk && tar -xzf /tmp/sdk.tar.gz -C /tmp/sdk --strip-components=1 \
    && for deb in /tmp/sdk/*.deb; do \
         case "$deb" in *-dev_*|*-doc_*|*spinview*) continue;; esac; \
         dpkg-deb -x "$deb" /; \
       done \
    && ldconfig

ENV LD_LIBRARY_PATH=/opt/spinnaker/lib:/usr/lib:/usr/local/lib
ENV GENICAM_GENTL64_PATH=/opt/spinnaker/lib/spinnaker-gentl

# PySpin: extrai so o wheel do tar.gz
RUN mkdir /tmp/pyspin && tar -xzf /tmp/pyspin.tar.gz -C /tmp/pyspin --wildcards '*.whl' \
    && python3.10 -m pip install --upgrade pip \
    && python3.10 -m pip install "$(find /tmp/pyspin -name '*.whl' | head -1)" \
    && python3.10 -m pip install opencv-python-headless "numpy<2.0" pyserial flask \
    && rm -rf /tmp/sdk /tmp/sdk.tar.gz /tmp/pyspin /tmp/pyspin.tar.gz

COPY ensaio/ /app/ensaio/
COPY modos/ /app/modos/
COPY servidor/ /app/servidor/
COPY receitas/ /app/receitas/

# Padrao: ensaio real (camera + ESP32). Outros modos: ver README_PI.md
CMD ["python3.10", "-u", "-m", "modos.ensaio_completo"]
