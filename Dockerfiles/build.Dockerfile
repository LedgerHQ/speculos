# Dockerfile to have a container with everything ready to build speculos,
# assuming that neither OpenSSL nor cmocka were updated.
#
# Support Debian buster & Ubuntu Bionic

FROM docker.io/library/python:3.12-slim
ENV LANG=C.UTF-8

RUN export DEBIAN_FRONTEND=noninteractive && \
  apt-get update && \
  apt-get install -qy \
    cmake \
    curl \
    gcc-arm-linux-gnueabihf \
    git \
    libc6-dev-armhf-cross \
    libvncserver-dev \
    python3-pip \
    qemu-user-static && \
  apt-get clean && \
  rm -rf /var/lib/apt/lists/

# There are issues with PYTHONHOME if using distro packages, use pip instead.
RUN pip3 install construct flake8 flask flask_restful jsonschema mnemonic pbkdf2 Pillow pyelftools pytest requests

# Create SHA256SUMS, download dependencies and verify their integrity
RUN \
  echo cb6a1080edd2f71fd0cf785d57df479fe67998aa166151f407cb50e50db8fc62 openssl.tar.gz >> SHA256SUMS && \
  echo f0ccd8242d55e2fd74b16ba518359151f6f8383ff8aef4976e48393f77bba8b6 cmocka.tar.xz >> SHA256SUMS && \
  echo 70127766f8031cde3df4224d88f7b33dec6c33fc7ac6b8e4308d4f7d0bdffd7b blst.tar.gz >> SHA256SUMS && \
  curl -fsSL --proto '=https' https://github.com/openssl/openssl/releases/download/openssl-4.1.1/openssl-4.1.1.tar.gz -o openssl.tar.gz && \
  curl -fsSL --proto '=https' https://cmocka.org/files/1.1/cmocka-1.1.5.tar.xz -o cmocka.tar.xz && \
  curl -fsSL --proto '=https' https://github.com/supranational/blst/archive/d0bc304a132df43856d8302e15dabee97d3d8a95.tar.gz -o blst.tar.gz && \
  sha256sum --check SHA256SUMS && \
  rm SHA256SUMS

# Build dependencies and install them in /install
RUN mkdir install openssl && \
  tar xf openssl.tar.gz -C openssl --strip-components=1 && \
  cd openssl && \
  ./Configure --cross-compile-prefix=arm-linux-gnueabihf- \
    no-asm no-dso no-threads no-shared no-sock no-tests linux-armv4 -mthumb --prefix=/install && \
  make -j"$(nproc)" build_libs && \
  make install_dev && \
  cd .. && \
  rm -r openssl/ openssl.tar.gz

RUN mkdir cmocka && \
  tar xf cmocka.tar.xz -C cmocka --strip-components=1 && \
  cmake -Scmocka -Bcmocka-build \
    -DCMAKE_C_COMPILER=arm-linux-gnueabihf-gcc \
    -DCMAKE_C_FLAGS=-mthumb \
    -DWITH_STATIC_LIB=true \
    -DCMAKE_INSTALL_PREFIX=/install && \
  make -C cmocka-build install && \
  rm -r cmocka/ cmocka-build/ cmocka.tar.xz

RUN mkdir blst && \
  tar xf blst.tar.gz -C blst --strip-components=1 && \
  cd blst && \
  sh build.sh CC=arm-linux-gnueabihf-gcc && \
  cp libblst.a ../install/lib/ && \
  cp bindings/blst.h ../install/include/ && \
  cp bindings/blst_aux.h ../install/include/ && \
  cd .. && \
  rm -r blst/ blst.tar.gz

CMD ["/bin/bash"]
