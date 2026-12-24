//! Persistência do token de sessão entre reinícios do app/recarregamentos de
//! página. Sem isso, qualquer F5 (web) ou reinício do processo (desktop/
//! mobile) derrubava a sessão mesmo com um token válido por 30 dias no
//! servidor (ver `SESSION_EXPIRE_DAYS` no backend).
//!
//! Guardar o bearer token em localStorage (web) é um risco conhecido de
//! exfiltração via XSS — aceito aqui porque a API é consumida por Bearer
//! token em todas as plataformas (não há sessão por cookie httpOnly); trocar
//! o esquema de autenticação é uma mudança de arquitetura maior, fora deste
//! escopo.

#[cfg(target_arch = "wasm32")]
mod imp {
    const STORAGE_KEY: &str = "smartbudget_session_token";

    fn storage() -> Option<web_sys::Storage> {
        web_sys::window()?.local_storage().ok()?
    }

    pub fn save(token: &str) {
        if let Some(storage) = storage() {
            let _ = storage.set_item(STORAGE_KEY, token);
        }
    }

    pub fn load() -> Option<String> {
        storage()?.get_item(STORAGE_KEY).ok()?
    }

    pub fn clear() {
        if let Some(storage) = storage() {
            let _ = storage.remove_item(STORAGE_KEY);
        }
    }
}

#[cfg(all(not(target_arch = "wasm32"), not(target_os = "android")))]
mod imp {
    use std::fs;
    use std::path::PathBuf;

    fn session_path() -> Option<PathBuf> {
        let mut dir = dirs::data_dir()?;
        dir.push("smartbudget-ai");
        fs::create_dir_all(&dir).ok()?;
        dir.push("session_token");
        Some(dir)
    }

    pub fn save(token: &str) {
        if let Some(path) = session_path() {
            if fs::write(&path, token).is_ok() {
                restrict_permissions(&path);
            }
        }
    }

    #[cfg(unix)]
    fn restrict_permissions(path: &std::path::Path) {
        use std::os::unix::fs::PermissionsExt;
        // Mesma disciplina já usada para as chaves TLS de dev (ver
        // backend/scripts/generate_dev_certs.sh, `chmod 600`): o token de
        // sessão é tão sensível quanto uma senha e não deveria ser legível
        // por outros usuários do mesmo host.
        let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o600));
    }

    #[cfg(not(unix))]
    fn restrict_permissions(_path: &std::path::Path) {}

    pub fn load() -> Option<String> {
        let path = session_path()?;
        let contents = fs::read_to_string(path).ok()?;
        let trimmed = contents.trim();
        if trimmed.is_empty() {
            None
        } else {
            Some(trimmed.to_string())
        }
    }

    pub fn clear() {
        if let Some(path) = session_path() {
            let _ = fs::remove_file(path);
        }
    }
}

// BL-08: `dirs::data_dir()` (usado pelo módulo acima) lê só a variável de
// ambiente `HOME` no Android (o fallback via `getpwuid` é explicitamente
// desativado para este alvo pela própria crate `dirs-sys`) — e um processo
// Android normal não tem `HOME` definida. `session_path()` sempre
// retornava `None`, `save`/`load` falhavam em silêncio (sem painc, sem
// erro visível) e "Lembrar de mim" nunca persistia nada: a pessoa fazia
// login a cada abertura do app. Usa o diretório privado do próprio app
// (`Context.getFilesDir()`, via JNI) em vez de um diretório de usuário
// genérico que não existe neste SO — já isolado de outros apps pelo
// sandbox por UID do Android, a mesma garantia de confidencialidade que o
// `chmod 600` dá nas outras plataformas.
#[cfg(target_os = "android")]
mod imp {
    use std::fs;
    use std::path::PathBuf;

    fn session_path() -> Option<PathBuf> {
        let mut dir = app_files_dir()?;
        dir.push("smartbudget-ai");
        fs::create_dir_all(&dir).ok()?;
        dir.push("session_token");
        Some(dir)
    }

    /// Caminho de `Context.getFilesDir()` da Activity atual — diretório
    /// interno privado do app (não visível a outros apps, não precisa de
    /// nenhuma permissão de armazenamento). `ndk_context`/`jni` só
    /// funcionam aqui porque a runtime do Dioxus mobile já inicializou o
    /// contexto Android antes de qualquer tela carregar.
    fn app_files_dir() -> Option<PathBuf> {
        let ctx = ndk_context::android_context();
        let vm = unsafe { jni::JavaVM::from_raw(ctx.vm().cast()) }.ok()?;
        let mut env = vm.attach_current_thread().ok()?;
        let context = unsafe { jni::objects::JObject::from_raw(ctx.context().cast()) };

        let files_dir = env
            .call_method(&context, "getFilesDir", "()Ljava/io/File;", &[])
            .ok()?
            .l()
            .ok()?;
        let path_jstring = env
            .call_method(&files_dir, "getAbsolutePath", "()Ljava/lang/String;", &[])
            .ok()?
            .l()
            .ok()?;
        let path_jstring = jni::objects::JString::from(path_jstring);
        let path: String = env.get_string(&path_jstring).ok()?.into();
        Some(PathBuf::from(path))
    }

    pub fn save(token: &str) {
        if let Some(path) = session_path() {
            let _ = fs::write(&path, token);
        }
    }

    pub fn load() -> Option<String> {
        let path = session_path()?;
        let contents = fs::read_to_string(path).ok()?;
        let trimmed = contents.trim();
        if trimmed.is_empty() {
            None
        } else {
            Some(trimmed.to_string())
        }
    }

    pub fn clear() {
        if let Some(path) = session_path() {
            let _ = fs::remove_file(path);
        }
    }
}

pub fn save_token(token: &str) {
    imp::save(token);
}

pub fn load_token() -> Option<String> {
    imp::load()
}

pub fn clear_token() {
    imp::clear();
}
