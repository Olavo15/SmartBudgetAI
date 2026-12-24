# SmartBudget AI — Conformidade com a LGPD (rascunho)

> **⚠️ RASCUNHO SEM VALIDAÇÃO JURÍDICA.** Este documento foi redigido a partir da leitura real do código (modelos de dados, módulos, endpoints) para dar um ponto de partida concreto — não a partir de um template genérico. Ele **não substitui** a revisão de um advogado especializado em proteção de dados antes de qualquer uso em produção com dados reais de terceiros. Nenhuma afirmação aqui deve ser tratada como aconselhamento jurídico.

**Relacionado:** [docs/ARCHITECTURE.md](ARCHITECTURE.md) seção 8 (medidas técnicas de segurança: MFA, RLS, TLS, backups).

## 1. Papel do SmartBudget AI na LGPD

O SmartBudget AI é o **controlador** dos dados pessoais que processa (Art. 5º, VI) — é a aplicação, não um terceiro, que decide as finalidades e os meios do tratamento. Não há hoje nenhum **operador** terceirizado envolvido (processamento 100% local: Postgres e Ollama rodam no mesmo host; não há envio de dados a serviços de nuvem de IA de terceiros, já que a inferência é local).

Se no futuro o produto passar a usar um provedor de IA externo (API de terceiros), um serviço de e-mail transacional, um object storage em nuvem, ou o Open Finance (seção 13 do ARCHITECTURE.md), cada um desses passa a ser um **operador** e precisa de um contrato de processamento de dados (DPA) próprio — isso ainda não existe porque nenhuma dessas integrações existe.

## 2. Mapeamento de dados pessoais por módulo (real, lido do código)

| Módulo | Dado pessoal tratado | Sensibilidade |
|---|---|---|
| `identity` | E-mail, nome, hash de senha (Argon2id, nunca a senha em texto puro), secret de MFA (criptografado em repouso), tokens de sessão (hasheados, nunca guardados em texto puro) | Alta (credencial de acesso) |
| `accounts`, `transactions`, `cards`, `debts`, `obligations`, `payments`, `planning` | Saldos, receitas, despesas, dívidas, faturas de cartão, orçamentos, metas — dados financeiros detalhados do usuário | Alta (dado financeiro; não é "dado sensível" na definição do Art. 5º, II da LGPD, mas exige cuidado equivalente) |
| `memory` | Fatos que o próprio usuário pede explicitamente para o SmartAI lembrar (`MemoryFact` — chave/valor livre) | Variável — depende do que o usuário decide contar; pode incluir qualquer coisa |
| `smartai` (`Conversation`, `Message`) | Histórico completo das conversas do usuário com a IA, incluindo o conteúdo de cada mensagem | Alta (pode conter qualquer informação que o usuário tenha digitado) |
| `behavior`, `predictions` | Padrões de gasto e previsões financeiras **derivados automaticamente** dos dados acima — nenhuma tabela própria, calculado sob demanda a partir de `transactions` | Alta (é perfilamento automatizado — ver seção 5) |
| `feedback` | Avaliações do usuário ("útil"/"não útil") sobre sugestões da IA, com comentário livre opcional | Baixa/média |
| `notifications` | Preferências de alerta e o conteúdo dos alertas gerados (referenciam dados financeiros do usuário) | Média |
| `knowledge` | Indicadores econômicos públicos (Selic, IPCA, câmbio) e documentos de conhecimento — **não é dado pessoal**, é compartilhado entre todos os usuários | N/A |
| `evaluation` | Métricas agregadas de acurácia do sistema — **não é dado pessoal** por si só, mas é calculado a partir de dados pessoais | N/A (agregado) |

Dados explicitamente **não coletados** hoje (confirmado no código): senha de banco, CVV ou número completo de cartão de crédito — não há integração bancária real (Open Finance não implementado), então essas informações nunca chegam a existir no sistema.

## 3. Bases legais (Art. 7º da LGPD) — proposta por módulo

Isto é uma **proposta de mapeamento**, não uma decisão jurídica validada:

- **Execução de contrato (Art. 7º, V):** base principal para `identity`, `accounts`, `transactions`, `cards`, `debts`, `obligations`, `payments`, `planning`, `notifications` — são o núcleo do serviço que o usuário contrata ao se cadastrar (gestão financeira pessoal). Pressupõe que os Termos de Uso descrevam claramente esse tratamento (ver seção 7 — Termos de Uso **ainda não existem** como documento formal).
- **Execução de contrato ou legítimo interesse (Art. 7º, V ou IX) — a decidir com o advogado:** `smartai`, `memory`, `behavior`, `predictions`, `feedback`. São funcionalidades centrais anunciadas do produto (o "SmartAI Engine"), o que favorece "execução de contrato"; mas como envolvem perfilamento automatizado e processamento mais amplo do conteúdo do usuário, pode ser mais prudente tratá-las com um consentimento específico e destacado, separado do aceite geral dos Termos de Uso.
- **Nenhuma base identificada ainda para:** qualquer processamento que não seja estritamente necessário para operar o serviço — hoje não parece existir tratamento para finalidades secundárias (ex.: publicidade, venda de dados a terceiros), o que é bom, mas deve ser mantido assim explicitamente nos Termos de Uso.

## 4. Direitos do titular (Art. 18) — status real de suporte hoje

| Direito | Suportado hoje? |
|---|---|
| Confirmação da existência de tratamento | ❌ Não há endpoint; o usuário autenticado só vê os dados através das telas normais do produto |
| Acesso aos dados | 🟡 Parcial — o usuário vê seus dados pelas telas do app, mas não há um export estruturado único |
| Correção de dados incompletos/incorretos | 🟡 Parcial — editável onde a tela permite (ex.: categorias, contas); não há edição de todos os campos (ex.: e-mail/nome do perfil) |
| Anonimização, bloqueio ou eliminação de dados desnecessários/excessivos | 🟡 Parcial — `DELETE /auth/me` apaga a conta; não há anonimização seletiva de campos isolados |
| Portabilidade a outro fornecedor | 🟡 Parcial — `GET /auth/me/export` devolve os dados em JSON; não há um formato padronizado validado com advogado |
| Eliminação dos dados tratados com consentimento | ✅ `DELETE /auth/me` (senha e, se ativo, código de MFA) remove a conta. `DELETE /memory/facts/{id}` continua existindo para apagar um fato isolado da memória do SmartAI |
| Informação sobre compartilhamento com terceiros | ✅ Trivial — hoje não há nenhum compartilhamento (ver seção 1) |
| Informação sobre a possibilidade de não fornecer consentimento | ❌ Não há fluxo de consentimento granular; só o cadastro (tudo ou nada) |
| Revogação do consentimento | ❌ Decorre do ponto anterior — sem consentimento granular, não há o que revogar seletivamente |
| Revisão de decisões automatizadas (Art. 20) | ❌ Não implementado — `behavior`/`predictions` geram recomendações sem um mecanismo formal de contestação/revisão humana |

**Atualização:** `DELETE /auth/me` (exclusão de conta) e `GET /auth/me/export` (exportação) já existem. O gap que permanece é jurídico, não técnico: o formato do export e o texto de confirmação de exclusão ainda não foram validados por advogado, e não há anonimização granular (ex.: apagar só o histórico de conversas do SmartAI mantendo a conta).

## 5. Decisões automatizadas e perfilamento (Art. 20)

Os módulos `behavior` (hábitos recorrentes, tendência de categoria) e `predictions` (previsão de receita/despesa/patrimônio do mês seguinte) processam o histórico financeiro do usuário para gerar inferências sobre o comportamento dele. O `smartai` também decide, de forma autônoma, quando chamar ferramentas (consultar saldo, dívidas, etc.) para responder.

Nenhuma dessas decisões hoje **nega acesso a algo** ou tem efeito jurídico/financeiro direto sobre o usuário (são recomendações informativas, não aprovação/negação de crédito, por exemplo) — isso reduz o risco relativo ao Art. 20, mas não o elimina. Recomendação: documentar explicitamente nos Termos de Uso que essas são estimativas, não aconselhamento financeiro, e considerar um botão de "por que recebi esta recomendação?" como melhoria futura de transparência.

## 6. Retenção de dados

Política proposta (a validar):

- **Dados de conta ativa:** retidos enquanto a conta existir — sem expiração automática hoje.
- **Sessões (`user_sessions`), desafios de MFA (`mfa_challenges`) e tokens de reset de senha (`password_reset_tokens`):** já têm expiração técnica própria (`session_expire_days`, 5 minutos para desafios de MFA). Um job diário (`run_auth_cleanup_job`, `backend/app/scheduler.py`) remove fisicamente os registros vencidos/consumidos há mais de 7 dias — a janela de 7 dias existe para não apagar algo relevante a uma investigação de incidente em curso.
- **Após exclusão de conta (quando essa funcionalidade existir):** proposta de anonimizar ou apagar os dados pessoais identificáveis em até 30 dias, mantendo apenas o necessário para obrigações legais eventuais (ex.: se algum dado tiver relevância fiscal/contábil — precisa de confirmação jurídica se isso se aplica a um app de uso pessoal, sem CNPJ do usuário envolvido).
- **Backups (`backend/scripts/backup_db.sh`):** retém por padrão os últimos 14 backups (`BACKUP_KEEP_LAST`). Um dado pessoal apagado do banco principal **continua existindo nos backups já feitos** até eles rotacionarem — isso precisa ser comunicado ao titular como uma limitação técnica normal (prática de mercado), não ocultado.

## 7. O que falta para isto deixar de ser rascunho

1. **Revisão por advogado especializado em LGPD** de todo este documento e do texto de Termos de Uso/Política de Privacidade — prioridade máxima, nada abaixo substitui isso.
2. ~~Termos de Uso e Política de Privacidade~~ — texto publicado em `packages/app-ui/src/pages/legal.rs` (versão `CURRENT_TERMS_VERSION`, validada pelo servidor em `app.modules.identity.schemas`), com `terms_version`/`terms_accepted_at` gravados no cadastro e reaceite exigido quando a versão muda; falta a validação jurídica do conteúdo (item 1).
3. ~~Endpoint de exclusão de conta~~ — feito (`DELETE /auth/me`); falta só a validação jurídica do texto de confirmação.
4. ~~Endpoint de exportação de dados~~ — feito (`GET /auth/me/export`); falta validar o formato com advogado.
5. ~~Designação de um Encarregado (DPO)~~ — Olavo Regis, contato `olavoregisdev@gmail.com` (ver seção 8 e o texto de Termos). Falta só a validação jurídica de que este é o arranjo adequado para o porte do produto.
6. Avaliar se `behavior`/`predictions` precisam de consentimento específico separado do cadastro geral (seção 3).
7. Processo formal de resposta a incidente de segurança (ver seção 8).

## 8. Processo de resposta a incidente de segurança (rascunho)

Proposta de fluxo em caso de suspeita ou confirmação de incidente (vazamento, acesso indevido, etc.):

1. **Conter:** revogar sessões afetadas (`UserSession.revoked_at`), rotacionar `SECRET_KEY`/`RLS_APP_PASSWORD` se comprometidos, isolar o host se necessário.
2. **Avaliar o escopo:** quais tabelas/usuários foram afetados — a segmentação por RLS (ver ARCHITECTURE.md seção 8) ajuda a delimitar o escopo de um acesso indevido a um usuário específico, caso a causa não seja uma falha na própria política.
3. **Registrar:** data/hora, vetor, dados potencialmente expostos, ações tomadas — guardar essa documentação (a ANPD pode pedir).
4. **Notificar a ANPD e os titulares afetados em prazo razoável** (Art. 48) se o incidente puder acarretar risco ou dano relevante — **o prazo exato e o modelo de comunicado precisam de validação jurídica**, a LGPD não fixa um número de dias como o GDPR faz.
5. **Corrigir a causa raiz** e, se aplicável, adicionar um teste de regressão (prática já seguida neste projeto para bugs funcionais — ver ARCHITECTURE.md seção 11).

Canal formal: `olavoregisdev@gmail.com` (Encarregado: Olavo Regis — ver o texto de Termos de Uso/Política de Privacidade em `packages/app-ui/src/pages/legal.rs`), para um titular ou pesquisador de segurança reportar uma suspeita de incidente ou exercer qualquer direito da seção 4. Falta formalizar o SLA de resposta e o processo de triagem dessa caixa antes de produção real com dados de terceiros em volume.
