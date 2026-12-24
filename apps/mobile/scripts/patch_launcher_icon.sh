#!/usr/bin/env bash
# BL-08: substitui o ícone genérico do launcher Android e reempacota o
# APK/AAB. Necessário porque dioxus-cli 0.7.10 ignora `[bundle].icon` e
# `[android].icon` para o alvo Android (confirmado lendo
# dioxus-cli-0.7.10/src/build/android.rs: os arquivos de
# res/mipmap-*/drawable* são sempre os mesmos bytes embutidos no próprio
# binário do dx-cli, incondicionalmente). Sem este passo, `dx build
# --platform android` sozinho sempre produz o ícone de exemplo, mesmo com
# `icon` configurado no Dioxus.toml.
#
# Uso: rodar DEPOIS de `dx build --platform android [--release] [--target ...]`
#   ./scripts/patch_launcher_icon.sh [debug|release]
set -euo pipefail

BUILD_TYPE="${1:-debug}"
MOBILE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ICON_SOURCE="$MOBILE_DIR/assets/icon.png"

GEN_APP_DIR=$(find "$MOBILE_DIR/target/dx" -maxdepth 4 -type d -path "*/android/app" | head -1)
if [ -z "$GEN_APP_DIR" ]; then
    echo "Não encontrei o projeto Gradle gerado em target/dx/*/*/android/app — rode 'dx build --platform android' primeiro." >&2
    exit 1
fi

RES_DIR="$GEN_APP_DIR/app/src/main/res"
echo "Projeto Gradle: $GEN_APP_DIR"
echo "Substituindo ícone do launcher em: $RES_DIR"
python3 "$MOBILE_DIR/scripts/generate_launcher_icon.py" "$ICON_SOURCE" "$RES_DIR"

GRADLE_TASK="assembleDebug"
if [ "$BUILD_TYPE" = "release" ]; then
    GRADLE_TASK="assembleRelease"
fi

echo "Reempacotando ($GRADLE_TASK)..."
(cd "$GEN_APP_DIR" && ./gradlew "$GRADLE_TASK")

echo "Pronto. APK em: $GEN_APP_DIR/app/build/outputs/apk/${BUILD_TYPE}/app-${BUILD_TYPE}.apk"
