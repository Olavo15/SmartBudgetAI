# mobile

Scaffold Dioxus para Android/iOS, compartilhando a lógica de API e os tipos de `packages/app-core` com o app web.

## Status

**Build Android real: compilado e empacotado com sucesso, reaproveitando 100% da UI compartilhada.** Android SDK (platform 34, build-tools 34.0.0), NDK r27 e um JDK 21 (necessário — o JDK do sistema aqui é a versão 25, nova demais para o Android Gradle Plugin atual) foram instalados, e `dx build --platform android` roda do início ao fim: cross-compila o crate Rust para o target Android, gera um projeto Gradle automaticamente e empacota um APK de verdade. `src/main.rs` agora renderiza `app_ui::App` — a mesma tela de login/dashboard/etc. usada por `apps/web` e `apps/desktop`, não mais um placeholder — confirmado pelo asset do mascote (`robot-mascot.png`) aparecendo de verdade dentro do APK gerado (~159MB, `lib/x86_64/libmain.so`, `classes.dex`, `AndroidManifest.xml` reais).

```sh
# Variáveis de ambiente necessárias (ajuste os caminhos se instalar em outro lugar):
export ANDROID_HOME=$HOME/Android/sdk
export ANDROID_SDK_ROOT=$ANDROID_HOME
export ANDROID_NDK_HOME=$ANDROID_HOME/ndk/27.0.12077973
export JAVA_HOME=$HOME/jdks/jdk-21.0.9+10   # qualquer JDK 17 ou 21 funciona
export PATH=$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH

cd apps/mobile
dx build --platform android
# APK gerado em: target/dx/mobile/debug/android/app/app/build/outputs/apk/debug/app-debug.apk
```

**O que ainda falta para rodar de verdade num aparelho/emulador** (não testado neste ambiente):

- Este ambiente não tem `/dev/kvm` liberado para o usuário atual (sem o grupo `kvm`), então não foi possível subir um emulador Android (AVD) aqui para instalar e abrir o APK de fato — só a compilação e o empacotamento foram verificados (incluindo conferir que os assets reais, como o mascote, estão dentro do APK).
- `src/main.rs` já confia explicitamente na mesma CA TLS local de desenvolvimento do app desktop (`ApiClient::new_with_trusted_ca`, mesmo padrão de `apps/desktop/src/main.rs`) — não testado contra um emulador/aparelho real neste ambiente (sem KVM), mas o código já existe.
- Build iOS real exige Xcode, disponível apenas em macOS — segue não testável neste ambiente Linux.

## Rodando em outro ambiente

Para de fato instalar e usar o APK: `adb install app-debug.apk` num emulador ou aparelho Android real (API 34+), ou use `dx serve --platform android` com um dispositivo/emulador conectado via `adb devices` (não testado aqui por falta de KVM).

## Build de release

A CA de dev acima só é embutida/confiada em builds de **debug**
(`#[cfg(debug_assertions)]` em `src/main.rs`) — um build de release nunca a
embute (B12), e precisa de um backend com certificado de uma CA pública
confiável. Builds de release também exigem `SMARTBUDGET_API_URL` definida —
sem ela, a compilação falha de propósito (ver `packages/app-ui/src/lib.rs`):

```sh
SMARTBUDGET_API_URL=https://api.smartbudget.example/api/v1 dx build --platform android --release
```
