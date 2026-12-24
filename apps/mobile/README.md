# mobile

Scaffold Dioxus para Android/iOS, compartilhando a lógica de API e os tipos de `packages/app-core` com o app web.

## Status (BL-08)

**Identidade definitiva, SDK alvo exigido pela Play Store, build ARM real e ícone próprio — todos verificados neste ambiente** (compilação, empacotamento e inspeção do APK gerado; não há emulador/aparelho disponível aqui, ver seção abaixo).

- **Identificador definitivo:** `com.olavoregis.smartbudgetai` (ver `Dioxus.toml`, `[bundle].identifier`) — antes saía como `com.example.Mobile`, a identidade de exemplo do `dx-cli`. **Não é mais possível trocar este valor depois do primeiro envio à Play Store** — confirme com o responsável pelo app antes de publicar.
- **Nome exibido:** o nome do app vem do nome do *binário* Rust (`[[bin]].name` em `Cargo.toml`), convertido para PascalCase pelo `dx-cli` — não há campo de config que sobrescreva isso nesta versão (`dioxus-cli` 0.7.10; confirmado lendo `src/build/request.rs::bundled_app_name`, que só olha `self.executable_name()`, e `src/build/windows.rs`, único lugar que lê `[application].name`, exclusivo do Windows). O binário se chama `smart_budget_ai`, que vira **"SmartBudgetAi"** no launcher (a conversão de caixa da ferramenta sempre deixa só a primeira letra de cada palavra maiúscula — não dá para preservar "AI" todo em maiúsculas sem trocar de versão do `dx-cli`).
- **`target_sdk`/`compile_sdk` = 36** (ver `Dioxus.toml`, `[android]`) — [a Play Store recusa apps NOVOS com `target_sdk` abaixo de 36 desde 31/08/2026](https://support.google.com/googleplay/android-developer/answer/11926878). Build-tools e platform 36 foram instalados neste ambiente (`sdkmanager --install "platforms;android-36" "build-tools;36.0.0"`).
- **Build para ARM real** (`aarch64-linux-android`, `--target aarch64-linux-android`) — antes só havia build para `x86_64` (o alvo do host, só roda em emulador). A maioria dos celulares é ARM.
- **Ícone próprio**, não mais o de exemplo do `dx-cli` — ver "Ícone do launcher" abaixo, porque `[bundle].icon`/`[android].icon` são **ignorados pelo `dx-cli` 0.7.10 ao empacotar para Android** (confirmado lendo `src/build/android.rs`: os bytes de `res/mipmap-*`/`drawable*` são sempre os mesmos, embutidos no binário do `dx-cli`, incondicionalmente — não há bug no `Dioxus.toml`, é uma limitação desta versão da ferramenta).
- **"Lembrar de mim" (sessão persistida) agora funciona no Android** — `packages/app-core/src/token_store.rs` usava `dirs::data_dir()`, que no Android só lê a variável de ambiente `HOME` (o *fallback* via `getpwuid` é desligado de propósito para este alvo pela própria crate `dirs-sys`); como um processo Android normal não tem `HOME` definida, a gravação sempre falhava em silêncio e a pessoa precisava logar a cada abertura. Agora usa o diretório privado do próprio app (`Context.getFilesDir()`, via JNI/`ndk-context`) — isolado de outros apps pelo sandbox por UID do Android, a mesma garantia de confidencialidade que o `chmod 600` dá nas outras plataformas. Criptografia em repouso via Android Keystore (`EncryptedSharedPreferences` ou equivalente) continua sendo uma melhoria futura razoável, mas o bug que bloqueava o lançamento (gravação sempre falhando) está corrigido.

### O que ainda falta (não verificável neste ambiente)

- **Teste em aparelho/emulador real.** Este ambiente não tem `/dev/kvm` liberado para o usuário atual, então não dá para subir um emulador Android (AVD) aqui. Tudo acima foi confirmado por compilação + inspeção direta do APK (`aapt dump badging`, descompactação e leitura dos recursos) — não por abrir o app de verdade. Antes de publicar, instale o APK de debug num aparelho ou emulador real e confirme especialmente o fluxo de login com "Lembrar de mim" (reabra o app depois de fechar e verifique que a sessão persiste).
- Build iOS real exige Xcode, disponível apenas em macOS — segue não testável neste ambiente Linux.
- `src/main.rs` confia explicitamente na mesma CA TLS local de desenvolvimento do app desktop (`ApiClient::new_with_trusted_ca`) só em build de **debug** — não testado contra um emulador/aparelho real neste ambiente (sem KVM), mas o código já existe e é o mesmo padrão do desktop.

## Build

```sh
# Variáveis de ambiente necessárias (ajuste os caminhos se instalar em outro lugar):
export ANDROID_HOME=$HOME/Android/sdk
export ANDROID_SDK_ROOT=$ANDROID_HOME
export ANDROID_NDK_HOME=$ANDROID_HOME/ndk/27.0.12077973
export JAVA_HOME=$HOME/jdks/jdk-21.0.9+10   # qualquer JDK 17 ou 21 funciona
export PATH=$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH

cd apps/mobile
dx build --platform android --target aarch64-linux-android
# APK gerado em: target/dx/smart_budget_ai/debug/android/app/app/build/outputs/apk/debug/app-debug.apk
# (o caminho usa o nome do BINÁRIO — "smart_budget_ai" — não o nome do pacote Cargo, "mobile")

./scripts/patch_launcher_icon.sh debug   # substitui o ícone de exemplo pelo mascote e reempacota
```

Platform 36 e build-tools 36.0.0 precisam estar instalados (além do 34, que o `dx-cli` ainda usa para alguma ferramenta auxiliar):

```sh
yes | $ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager --install "platforms;android-36" "build-tools;36.0.0"
```

O Android Gradle Plugin usado pelo `dx-cli` (8.7.0) avisa que só foi testado até `compileSdk 35` — é só um aviso (`WARNING`), o build completa normalmente com `compileSdk 36`; não é necessário suprimir.

## Ícone do launcher

`dx build --platform android` sozinho **sempre** gera o ícone de exemplo do `dx-cli`, mesmo com `[bundle].icon` configurado — é uma limitação da versão `0.7.10` desta ferramenta (não lê esse campo para o alvo Android; ver nota no topo deste arquivo). Depois de QUALQUER `dx build --platform android` (debug ou release), rode:

```sh
./scripts/patch_launcher_icon.sh debug    # ou: release
```

Isso gera o ícone legado (`mipmap-*/ic_launcher.webp`) e o ícone adaptativo (API 26+, `drawable/ic_launcher_background.png` + `drawable-v24/ic_launcher_foreground.png`) a partir de `assets/icon.png`, e roda `./gradlew assembleDebug`/`assembleRelease` de novo no projeto Gradle já gerado para reempacotar com o ícone novo. Para trocar o ícone, substitua `assets/icon.png` (precisa ser quadrada) e rode o script de novo.

## Rodando em outro ambiente

Para de fato instalar e usar o APK: `adb install app-debug.apk` num emulador ou aparelho Android real (API 24+), ou use `dx serve --platform android` com um dispositivo/emulador conectado via `adb devices` (não testado aqui por falta de KVM).

## Build de release

A CA de dev acima só é embutida/confiada em builds de **debug**
(`#[cfg(debug_assertions)]` em `src/main.rs`) — um build de release nunca a
embute (B12), e precisa de um backend com certificado de uma CA pública
confiável. Builds de release também exigem `SMARTBUDGET_API_URL` definida —
sem ela, a compilação falha de propósito (ver `packages/app-ui/src/lib.rs`):

```sh
SMARTBUDGET_API_URL=https://api.smartbudget.example/api/v1 \
  dx build --platform android --target aarch64-linux-android --release
./scripts/patch_launcher_icon.sh release
```

Um build de release para a Play Store também precisa ser **assinado** com uma chave própria (`[android.signing]` no `Dioxus.toml`, ou `jks_file`/`jks_password`/`key_alias`/`key_password`) — ainda não configurado aqui; sem isso, a Play Store recusa o upload.
