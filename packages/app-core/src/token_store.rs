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

#[cfg(not(target_arch = "wasm32"))]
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

pub fn save_token(token: &str) {
    imp::save(token);
}

pub fn load_token() -> Option<String> {
    imp::load()
}

pub fn clear_token() {
    imp::clear();
}
