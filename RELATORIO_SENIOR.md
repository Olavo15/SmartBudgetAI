# Relatório de Auditoria Sênior — SmartBudget AI

**Data:** 23/12/2026, terceira varredura, com a interface aberta e a API em execução
**Substitui:** a versão das 09:06, feita só por leitura
**Escopo:** `backend/`, `packages/app-core`, `packages/app-ui`, `apps/{web,desktop,mobile}`, infraestrutura e scripts.

**Veredito: não lançar, nem em beta fechado.** São 13 bloqueadores. No uso normal da tela, o app perdeu uma compra sem avisar, gravou R$ 1,50 no lugar de R$ 1.500 e mostrou R$ 391,50 de despesas em uma tela e R$ 41,50 em outra. No celular, sobram 56 px para o conteúdo.

## Como ler

Perspectivas: **QA** (engenharia), **SEC** (AppSec), **DBA**, **PM** (produto), **UX** (design), **USR** (usuário cético).

- **[Tela]**: reproduzido na interface web, em Chromium (1280 px e emulação de celular de 360 px).
- **[API]**: reproduzido por HTTP no backend real, com RLS ativa e a role `smartbudget_app`.
- **[Executado]**: reproduzido em função isolada do projeto.
- **[Código]**: conclusão por leitura, sem execução.

**Método:** usuários fictícios em um banco separado, criado pelas migrações do projeto e removido ao final.

**Não coberto:** aparelho físico, apps desktop e Android, leitor de tela, o modelo de IA real (Ollama não está instalado; usamos um servidor que não responde), teste de carga, `pytest` e a restauração de backup.

## Resumo

| Seção | Itens | Tema dominante |
|---|---|---|
| 1. Bloqueadores de lançamento | 13 | Números errados, MFA contornável, celular inutilizável, fluxos sem saída |
| 2. Riscos altos | 19 | Concorrência em dinheiro, isolamento entre usuários, sessão, backup |
| 3. Conversão e UX | 15 | Acessibilidade, textos, promessas não cumpridas |
| 4. Dívida técnica | 10 | Testes sem HTTP nem RLS, índices, dependências |

Os códigos são os mesmos das versões anteriores. O antigo A3 virou B15 e o antigo U1 virou B16, porque a tela mostrou impacto maior. B4, B5 e B14 estão fechados (seção 5).

---

# 1. Bloqueadores de lançamento

### B1. Despesa estornada conta em dobro, e cada tela mostra um total diferente
**QA · PM · USR** · [API] [Tela]

- **Onde:** `backend/app/modules/accounts/repository.py:116`; `backend/app/modules/transactions/service.py:358-376`; `packages/app-ui/src/pages/transactions.rs:155-156`; `backend/app/modules/planning/service.py:85-87`; `backend/app/modules/smartai/tools.py:69-77`
- **Reprodução:**
  - Compra de R$ 300 no cartão: despesa do mês 300. Depois do estorno: **600**. Obrigação de R$ 100 criada e cancelada: mais **200**.
  - Mesmo usuário, mesmo mês: Dashboard **R$ 391,50**, Transações **R$ 41,50**. A compra do cartão não aparece no histórico.
  - Em Relatórios, "Gasto por categoria" mostra R$ 20,00 com barra cheia em um mês com mais de R$ 400 de despesas.
- **Diagnóstico:** a soma usa `func.abs(JournalLine.amount)`, e o estorno é um lançamento com sinal invertido (`backend/app/modules/accounts/service.py:137-140`). O `abs` soma em vez de anular. Transações e orçamento ainda leem a tabela `transactions`, onde compras e obrigações não entram.
- **Correção:**
  1. Somar com sinal:
     ```python
     sign = 1 if account_type == AccountType.EXPENSE else -1
     select(func.coalesce(func.sum(JournalLine.amount), 0) * sign)
     ```
  2. Mover `category_id` para `journal_entries` e aceitá-lo em compras, obrigações e juros, com migração.
  3. Listar compras e obrigações em Transações, usando o total do backend. Mostrar "Sem categoria" no gráfico.
  4. Testes: compra e estorno resultam em `0`; obrigação cancelada resulta em `0`.

### B15. Pagar a fatura antes do fechamento faz as próximas compras sumirem
**QA · USR** · [Tela] [API] · **Antigo A3**

- **Onde:** `backend/app/modules/cards/service.py:129-132,190-199`; `backend/app/modules/payments/service.py:73-74`; `packages/app-ui/src/pages/cards.rs:417-434`
- **Reprodução:** pagar a fatura aberta e registrar uma compra de R$ 70. A tela não mostra erro e segue em "Sem fatura em aberto", sem lista e sem botão de pagar. Só o limite cai, de 5.000 para 4.930. Pela API, pagar responde "Fatura já paga.".
- **Diagnóstico:** a compra é anexada à fatura do ciclo, já `PAID`. A parcela pendente fica dentro de uma fatura que nenhuma tela exibe, e o limite fica preso para sempre.
- **Correção:** em `_get_or_create_invoice`, reabrir a fatura ao anexar parcela (`invoice.status = InvoiceStatus.OPEN`). Solução completa: enquanto o ciclo estiver aberto, registrar o pagamento sem mudar o status e derivar o valor devido das parcelas pendentes. Migrar as parcelas pendentes que já estão em faturas pagas.

### B9. "50,00" é recusado e "1.500" vira R$ 1,50
**UX · USR** · [Tela]

- **Onde:** `Decimal::from_str` em `packages/app-ui/src/pages/transactions.rs:345,439`; `packages/app-ui/src/pages/cards.rs:121,458,654`; `packages/app-ui/src/pages/planning.rs:95,222,302`; `packages/app-ui/src/pages/notifications.rs:189`
- **Reprodução:** `50,00` e `R$ 50` devolvem "Valor inválido.". `1.500` é aceito e aparece no histórico como **R$ 1.50**, sem aviso.
- **Correção:** criar um módulo `money.rs` em `app-ui` com `parse_brl` e `format_brl`. Com vírgula, remover pontos e trocar a vírgula por ponto; sem vírgula, tratar ponto seguido de exatamente três dígitos como milhar. Usar `inputmode="decimal"` e mostrar o valor interpretado antes de salvar. Testar `50,00`, `1.500`, `1.234,56` e `10.5`.

### B2. Vencimento da fatura sai um mês atrasado na configuração padrão
**QA · USR** · [Tela] [API]

- **Onde:** `backend/app/modules/cards/domain.py:33-34,41-42`; valores padrão em `packages/app-ui/src/pages/cards.rs:100-101`
- **Reprodução:** cartão criado com os dias já preenchidos (fecha 10, vence 18) e compra em 23/12. A tela mostra "fecha 10/01" e "Vencimento **18/02**". O correto é 18/01. Como o vencimento cai longe demais, o painel exibe R$ 350,00 em faturas abertas e, logo abaixo, "Nada por aqui" em Próximos vencimentos.
- **Diagnóstico:** o vencimento é sempre fixado no mês seguinte ao fechamento. Os testes fixam a regra errada (`backend/tests/unit/test_cards_domain.py:16,22,29,35`).
- **Correção:** usar a mesma função em `cycle_for_date` e `next_cycle`:
  ```python
  def _due_date(closing: date, closing_day: int, due_day: int) -> date:
      base = closing if due_day > closing_day else add_months(closing, 1)
      return with_day(base.year, base.month, due_day)
  ```
  Corrigir os testes e migrar `invoices.due_date` e `card_installments.due_date` das faturas não pagas. Em `domain.py:65`, trocar `>=` por `>`: a fatura aparece fechada no dia do fechamento, quando ainda recebe compras.

### B3. O cartão é vinculado, por padrão, à carteira do usuário
**QA · UX** · [Tela]

- **Onde:** `packages/app-ui/src/pages/cards.rs:102-105,185-190,533-544`; `backend/app/modules/cards/service.py:64-72`
- **Reprodução:** o formulário abre com "Carteira" selecionada, sem rótulo, e oferece também "Mercado" (despesa) e "Salário" (receita). Após compras de R$ 350, a carteira cai para **R$ -391,50** (com R$ 41,50 de gastos anteriores), e a conta "Cartão Nu" continua em R$ 0. "Pagar fatura" oferece as mesmas quatro contas.
- **Correção:** remover o campo da tela e criar a conta de passivo dentro de `create_card`. Enquanto o campo existir na API:
  ```python
  account = await self._ledger.get_account(user_id, liability_account_id)
  if account.type != AccountType.LIABILITY:
      raise ValidationAppError("O cartão exige uma conta do tipo passivo.")
  ```
  Em `register_payment`, exigir que `source_account_id` seja do tipo ativo. Filtrar a lista na tela.

### B6. Uma sessão roubada pode plantar o segredo do MFA da vítima
**SEC** · [API]

- **Onde:** `backend/app/modules/identity/service.py:148-153,162-168,246-251`; `backend/app/modules/identity/routes.py:141-165`
- **Reprodução:** chamar `enroll/start`, sair, entrar de novo e chamar outra vez devolve **o mesmo segredo**. Ativar o MFA respondeu 200 sem pedir senha.
- **Diagnóstico:** o segredo pendente é reaproveitado sem prazo.
  1. Quem tiver uma sessão por alguns minutos guarda o segredo. Quando a vítima ativar o MFA, recebe esse mesmo segredo, e o invasor passa a gerar códigos válidos.
  2. Redefinir a senha revoga as sessões, mas não apaga o segredo pendente.
  3. Uma sessão roubada pode ativar o MFA no aparelho do invasor e trancar o dono.
- **Correção:**
  - Exigir a senha atual em `enroll/start` e `disable`.
  - Guardar o segredo pendente em coluna própria, com validade de 10 minutos e vínculo à sessão que o criou. Dentro do prazo e na mesma sessão, reaproveitar; fora disso, gerar outro.
  - Limpar o segredo pendente em `confirm_password_reset` e revogar as outras sessões ao mudar o MFA.

### B7. Código MFA pode ser adivinhado por força bruta
**SEC** · [API]

- **Onde:** `backend/app/modules/identity/routes.py:75-76,115-123,168-177`; `backend/app/modules/identity/service.py:112-127,170-177`
- **Reprodução:** 100 códigos errados seguidos em `/mfa/disable` e 100 em `/mfa/verify`, no mesmo desafio, responderam 401. Nenhum 429, e o desafio não foi invalidado.
- **Diagnóstico:** com três códigos válidos por vez, cerca de 231 mil tentativas dão 50% de chance, perto de 77 minutos a 50 req/s. O login com senha correta zera os contadores mesmo quando ainda falta o MFA.
- **Correção:** coluna `attempts` em `mfa_challenges`, invalidando após 5 erros em transação própria; `enforce_rate_limit(f"mfa:{user_id}", 10, 900)` em `verify`, `confirm` e `disable`; zerar os contadores de login só quando `mfa_required` for falso.

### B10. O primeiro gasto exige conhecer contabilidade
**PM · UX · USR** · [Tela]

- **Onde:** `backend/app/modules/identity/service.py:77-85`; `packages/app-ui/src/pages/transactions.rs:109-135,443-446,598-642`; `packages/app-ui/src/pages/accounts.rs:324-351`
- **Reprodução:** conta nova, "+ Nova transação", descrição e valor preenchidos: "Selecione as contas.", sem nenhuma conta para escolher. Foi preciso criar uma conta "Ativo" e outra "Despesa". Sem saldo inicial, o primeiro gasto deixa o patrimônio negativo. A tela exibe "Categoria de despesa" (uma conta) e, abaixo, outro campo de categoria sem rótulo.
- **Correção:**
  1. No cadastro, criar "Carteira", as contas internas de receita, despesa e saldo inicial, e cerca de 10 categorias.
  2. Esconder contas de receita, despesa e patrimônio; pedir só valor, categoria e "pago com".
  3. Adicionar "Quanto você tem hoje?" em Nova conta, lançando contra a conta de patrimônio.
  4. Trocar "Ativo/Passivo" por "Conta corrente", "Poupança", "Dinheiro" e "Empréstimo".

### B16. Interface inutilizável no celular
**UX · USR** · [Tela] · **Antigo U1**

- **Onde:** `packages/app-ui/assets/main.css:145-154,223-228,514,965-969`
- **Medição em 360 px:** o menu ocupa 240 px fixos, e o conteúdo útil fica com **56 px**. A tabela de transações tem 605 px, cortada por `overflow-x: hidden`, então valor, editar e excluir ficam inalcançáveis. O formulário mede 842 px em uma área de 123 px. O título do painel quebra em 7 linhas, e o botão principal aparece como "+ Nova".
- **Correção:** abaixo de 768 px, trocar o menu por barra inferior com 5 itens e "Mais"; reduzir a margem para 1 rem; empilhar os formulários; mostrar cada transação como cartão.

### B11. "Vencimentos e dívidas" não permite cadastrar nem pagar nada
**PM · USR** · [Tela]

- **Onde:** `packages/app-ui/src/pages/upcoming.rs:25-53,139-165`; único uso de `create_payment` em `packages/app-ui/src/pages/cards.rs:321`; `backend/app/scheduler.py:119-145`
- **Reprodução:** com um aluguel criado pela API, a tela mostra "Aluguel · R$ 1000.00 · Em 2 dia(s)" e um único botão: "Cancelar". Quem já pagou só pode cancelar, o que dobra a despesa (B1).
- **Correção:** adicionar "+ Conta a pagar" (única ou mensal), "+ Dívida" e "Marcar como paga", usando as rotas existentes. Gerar recorrências no job diário. Se não couber no prazo, retirar a aba e o passo do tutorial (`packages/app-ui/src/components/tutorial_overlay.rs:27-28`).

### B8. A recuperação de senha não entrega o código a ninguém
**PM · QA · USR** · [Tela]

- **Onde:** `backend/app/core/email.py:18-19`; `packages/app-ui/src/pages/password_reset.rs:94`
- **Reprodução:** a tela informa "Se o e-mail existir, enviamos instruções de redefinição" e pede o "Código recebido". Nada foi enviado, e nada apareceu no log do servidor. Esquecer a senha significa perder a conta.
- **Diagnóstico:** `_deliver` só chama `logger.info`, nível desabilitado. Se alguém ativá-lo, o token passa a ser gravado **em texto puro**.
- **Correção:** integrar um provedor transacional, enviando em segundo plano. Nunca registrar `body`. Fora de desenvolvimento, falhar na inicialização sem provedor configurado.

### B12. Os três aplicativos apontam para `127.0.0.1`, e os nativos confiam em uma CA de desenvolvimento
**QA · SEC** · [Código]

- **Onde:** `packages/app-ui/src/lib.rs:18`; `apps/web/src/main.rs:15`; `apps/desktop/src/main.rs:7,17-18`; `apps/mobile/src/main.rs:10,20-21`
- **Diagnóstico:** qualquer build publicada procura a API na máquina do próprio usuário. Os binários nativos confiam na CA local: quem tiver `backend/certs/ca.key` pode interceptar o tráfego de quem instalou.
- **Correção:** ler `option_env!("SMARTBUDGET_API_URL")` e falhar a compilação de release sem ela. Colocar o certificado atrás de `#[cfg(debug_assertions)]`. Incluir a origem de produção em `cors_allow_origins` (`backend/app/core/config.py:26`).

### B13. Não há exclusão de conta, e a política exibida promete que há
**PM · SEC** · [Tela] [Código]

- **Onde:** `packages/app-ui/src/pages/legal.rs:18-20,35-36`; `backend/app/modules/identity/schemas.py:25-28`; lacuna já registrada em `docs/LGPD.md:46,52`
- **Reprodução:** o cadastro obriga a aceitar um texto que começa com "⚠ Minuta para fins de desenvolvimento" e diz não ser "juridicamente válido". O aceite não é enviado ao backend. Não existe rota de exclusão nem de exportação.
- **Correção:** criar `DELETE /auth/me`, com senha e MFA, e `GET /auth/me/export`. Adicionar `terms_version` e `terms_accepted_at` em `users`. Publicar texto validado por advogado e um canal de contato real.

---

# 2. Riscos altos

### A2. Operações simultâneas perdem ou duplicam dinheiro
**QA · DBA** · [API]

- **Onde:** `backend/app/modules/payments/service.py:97-137`; `backend/app/modules/cards/service.py:129-143,160-162`; `backend/app/modules/planning/service.py:132`; `backend/app/modules/obligations/service.py:147-154`

| Teste | Esperado | Obtido |
|---|---|---|
| 5 pagamentos paralelos da mesma obrigação de R$ 100 | 1 aceito | **4 aceitos**, saldo de R$ -400 |
| A mesma obrigação 2 vezes no mesmo pedido | Recusa | **Aceito**, R$ 200 debitados |
| 8 aportes paralelos de R$ 10 na mesma meta | R$ 80 | **R$ 20** |
| 5 compras paralelas de R$ 100, limite de R$ 100 | 1 aceita | **3 aceitas**, limite de R$ -200, mais dois erros 500 |

- **Correção:** `.with_for_update()` ao carregar obrigação, parcela, fatura, cartão e meta; criar a fatura com `ON CONFLICT DO NOTHING`; rejeitar alvos repetidos; recusar `PAID` em `mark_paid`; aceitar `Idempotency-Key` com índice único `(user_id, key)`.

### A18. Duplo clique duplica lançamentos
**QA · USR** · [Tela]

- **Onde:** `packages/app-ui/src/pages/transactions.rs:632,648`; `packages/app-ui/src/pages/cards.rs:191,713`; `packages/app-ui/src/pages/accounts.rs:350`
- **Reprodução:** um duplo clique em "Registrar" gravou **duas despesas** iguais. Os botões de criação não têm `disabled` durante o envio.
- **Correção:** aplicar o padrão `is_loading` de `planning.rs:84-86,130-134`, ligando o estado **antes** do `spawn`, e enviar uma `Idempotency-Key` por formulário aberto.

### A1. Chaves estrangeiras aceitam contas de outros usuários
**SEC · DBA** · [API]

- **Onde:** `backend/app/modules/cards/service.py:64-73`, `backend/app/modules/obligations/service.py:32-43`, `backend/app/modules/debts/service.py:53-62`
- **Reprodução:** o usuário A criou um cartão ligado à conta de B: **201**. Com ID inexistente: 500, o que revela quais IDs existem. Depois disso, B recebeu **500** ao excluir a própria conta. A leitura cruzada de saldo foi barrada (404).
- **Diagnóstico:** a verificação de FK do Postgres ignora RLS, e o serviço não checa o dono. Cartão foi reproduzido; recorrência e dívida têm o mesmo padrão no código.
- **Correção:** chamar `self._ledger.get_account(user_id, id)` para cada conta recebida. No banco, criar `UNIQUE (id, user_id)` em `accounts` e FKs compostas.

### A6. Erros de validação mostram JSON cru, e a senha, na tela
**SEC · UX** · [Tela]

- **Onde:** `backend/app/main.py:51-56`; `packages/app-core/src/error.rs:29,42-45`; `packages/app-ui/src/pages/register.rs:29`; `packages/app-ui/src/pages/password_reset.rs:33`
- **Reprodução:**
  - Cadastro com a senha `Segredo1ç`: a tela marca a senha como válida e exibe `Erro 422: {"detail":[..."input":"Segredo1ç"...}`.
  - Valor `0` ou `-50` em Nova transação: `Input should be greater than 0`, dentro de um JSON.
  - Falha de rede: "Falha de rede: error sending request".
- **Correção:** tratar `RequestValidationError` e devolver `{"error": {"code": "validation_error", "message": ..., "fields": {...}}}` sem `input`. Em `error.rs`, nunca exibir `body` nem o texto do `reqwest`. Igualar a regra de caractere especial nos dois lados.

### A7. Errar o código MFA na tela de Segurança desloga o usuário
**QA · UX** · [Tela]

- **Onde:** `backend/app/modules/identity/service.py:165-166,173-174`; `packages/app-core/src/api.rs:144-146`; `packages/app-ui/src/api_state.rs:37-40`
- **Reprodução:** um código errado em "Confirmar e ativar" levou à tela de login, sem mensagem, e apagou a sessão salva. Pela API, desativar com o mesmo código usado para ativar também devolve 401.
- **Correção:** devolver 422 com código `invalid_mfa_code` nos fluxos autenticados. No cliente, encerrar a sessão só com `code == "session_expired"`.

### A8. "Sair" não encerra a sessão no servidor
**SEC** · [Tela] [API]

- **Onde:** `packages/app-ui/src/api_state.rs:100-108,118-122`; `packages/app-core/src/api.rs:202-204`
- **Reprodução:** clicar em "Sair" não gerou nenhuma chamada à API. O token continuou válido (`/auth/me` respondeu 200) e vale por até 30 dias. Ele fica em `localStorage`, legível por qualquer XSS.
- **Diagnóstico adicional [Código]:** entrar sem "Lembrar de mim" não apaga um token salvo antes, e o próximo reinício pode restaurar a conta anterior.
- **Correção:** chamar `/auth/logout` antes de limpar o estado, e limpar mesmo se a rede falhar. Em `set_session`, chamar `token_store::clear_token()` quando `remember_me` for falso. Criar "Sair de todos os dispositivos".

### A15. O patrimônio atual já desconta contas futuras
**QA · PM** · [API]

- **Onde:** `backend/app/modules/accounts/repository.py:71-89`; `backend/app/modules/obligations/service.py:58-67`; `backend/app/modules/debts/service.py:43-51`
- **Reprodução:** com patrimônio de R$ 6.000, gerar 12 meses de aluguel de R$ 1.000 levou o patrimônio **de hoje** a **R$ -6.000**.
- **Diagnóstico:** o saldo não filtra por data, e o histórico filtra, então painel e relatório divergem. Toda dívida cadastrada também credita o principal no caixa na data da primeira parcela, mesmo em empréstimos antigos.
- **Correção:** filtrar `occurred_on <= hoje` nas duas funções de saldo. Em dívidas, pedir a data de contratação e oferecer "dívida já existente", com contrapartida em patrimônio.

### A5. O razão grava lançamento desbalanceado e valor zero
**QA · DBA** · [API]

- **Onde:** `backend/app/modules/accounts/domain.py:39-52`; `backend/app/modules/transactions/schemas.py:27,37,47,60`; `backend/app/modules/cards/schemas.py:11,46`; `backend/app/modules/debts/schemas.py:12,17`
- **Reprodução:**
  - `0.004` respondeu 201 e foi gravado como **0,00**.
  - `0.005 + 0.005 − 0.01` em `/ledger/entries` respondeu 201 e deixou no banco um lançamento com soma **diferente de zero**.
  - Valor de 20 dígitos, nome de 121 caracteres e moeda de 5 letras: **500** nos três casos.
- **Correção:** tipos compartilhados em todos os schemas:
  ```python
  Money = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]
  Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
  ```
  Em `JournalLineRequest`, usar a mesma precisão sem `gt=0`. Adicionar gatilho `DEFERRABLE` que exija soma zero por lançamento e tratador global para `IntegrityError` e `DataError`.

### A17. Alertas falham ao abrir e ignoram a preferência do usuário
**QA · USR** · [API] [Tela]

- **Onde:** `backend/app/modules/notifications/service.py:78-81,138-140,148-165`; `backend/app/modules/notifications/domain.py:56,66-73`; `backend/app/modules/notifications/models.py:30-32`; `packages/app-ui/src/pages/notifications.rs:139-146,300`
- **Reprodução:**
  - Com um alerta novo a gerar, 6 aberturas simultâneas de `/notifications` deram **5 erros 500** (`uq_notification_dedup`).
  - Apagar o horário silencioso exibe "Preferências salvas.", mas o servidor mantém 22h e 7h.
  - A hora **99** foi aceita e gravada.
  - O texto do alerta é "Aluguel vence em 2026-12-25 (R$ 1000.00).".
- **Diagnóstico adicional [Código]:** a deduplicação do saldo negativo usa só o ID da conta, então o alerta toca uma única vez na vida. O horário silencioso compara com UTC: "22h às 7h" vira 19h às 4h em Brasília. Não há push nem e-mail.
- **Correção:** inserir com `ON CONFLICT DO NOTHING`; ler `payload.model_fields_set` para distinguir ausente de nulo; `Field(ge=0, le=23)`; usar `period_scoped_id("negative-balance", conta, semana)`; guardar `users.timezone`, com padrão `America/Sao_Paulo`.

### A14. O SmartAI perde a pergunta quando o modelo demora
**QA · DBA · USR** · [Tela: tempo limite; Código: demais pontos]

- **Onde:** `packages/app-core/src/api.rs:10,132`; `backend/app/core/config.py:29`; `backend/app/database/session.py:12-18`; `backend/app/modules/smartai/orchestrator.py:29-60`; `backend/app/modules/smartai/service.py:46-55`; `backend/app/modules/smartai/tools.py:413-423`
- **Reprodução:** com um modelo que não responde, a tela exibiu "Falha de rede: error sending request" após **15,3 s**, e **nenhuma mensagem** foi gravada.
- **Diagnóstico:**
  - O servidor pode levar até 240 s (4 chamadas de 60 s), muito além dos 15 s do cliente.
  - A transação fica aberta durante a inferência. Com 40 conexões no total, 40 conversas lentas param a API.
  - `execute_tool` captura exceções sem `SAVEPOINT`: se a falha vier do banco, a gravação seguinte quebra. O texto da exceção vai para o modelo.
- **Correção:** gravar a mensagem do usuário e fazer commit antes de chamar o modelo, chamando `set_rls_user` de novo na transação seguinte. Responder por streaming ou 202 com consulta posterior. Usar `begin_nested()` em cada ferramenta, devolver erro genérico e limitar às últimas 20 mensagens, com 2.000 caracteres cada.

### A13. `months` sem teto permite derrubar a API
**SEC · QA** · [API]

- **Onde:** `backend/app/modules/reports/routes.py:27,36`; `backend/app/modules/behavior/routes.py:19,29`; `backend/app/modules/reports/service.py:242-260`
- **Reprodução:** `months=0` e `-1` deram 500 em `/reports/overview`; `months=30000` deu 500 nas quatro rotas. `months=240` ocupou 1,3 s em uma conta quase vazia.
- **Correção:** `months: int = Query(6, ge=1, le=36)` nas quatro rotas e limite de requisições por usuário autenticado.

### A20. Mudar o dia de fechamento cria duas faturas abertas no mesmo período
**QA** · [API]

- **Onde:** `backend/app/modules/cards/service.py:107-108,129-140`; `packages/app-ui/src/pages/cards.rs:496-514`
- **Reprodução:** cartão com fechamento 28 alterado para 27, com uma compra antes e outra depois: duas faturas, fechando em **27/12 e 28/12**, ambas com vencimento em 05/01.
- **Correção:** ao mudar os dias, recalcular na mesma transação `closing_date`, `due_date` e `period_start` das faturas ainda não fechadas, junto com o vencimento das parcelas. Avisar a partir de qual fatura a mudança vale.

### A4. Estornar a única compra trava o cartão em uma fatura de R$ 0
**QA** · [API]

- **Onde:** `backend/app/modules/cards/service.py:296-299`; `backend/app/modules/payments/schemas.py:13`; `backend/app/modules/payments/service.py:80-81`
- **Reprodução:** após o estorno, a fatura segue `open` com valor 0, e pagar 0 responde 422. Ela continua sendo a "atual" e esconde as seguintes. Hoje só ocorre pela API, porque a tela não oferece estorno.
- **Correção:** escolher a primeira fatura com saldo maior que zero e capturar também `InvalidAllocationError`.

### A16. Persistem consultas N+1 nas telas mais acessadas
**DBA** · [Código]

- **Onde e volume:**
  - Painel: `backend/app/modules/reports/service.py:131-138`, cartões × faturas × 3 consultas.
  - Contas: `backend/app/modules/reports/service.py:208-213`, meses × contas × 2; mais uma chamada HTTP por conta em `packages/app-ui/src/pages/accounts.rs:157-160`.
  - Relatórios: `backend/app/modules/reports/service.py:230-231,248-269`; `backend/app/modules/behavior/service.py:53-63`; `backend/app/modules/predictions/service.py:37-38`.
  - Orçamento: `backend/app/modules/planning/service.py:83-87`. Fatura: `backend/app/modules/cards/service.py:282-283`. SmartAI: `backend/app/modules/smartai/tools.py:47-50,72-75,85-86,104-108`.
- **Agravante:** `GET /notifications` executa os três níveis de alerta a cada abertura (`backend/app/modules/notifications/routes.py:29-31`).
- **Correção:** agregar com `GROUP BY date_trunc('month', occurred_on), category_id` em uma consulta, reutilizar `list_pending_invoices_for_user`, incluir o saldo em `GET /accounts` e gerar alertas só no job.

### A9. Perder o celular com MFA significa perder a conta
**SEC · PM** · [Código]

- **Onde:** `backend/app/modules/identity/service.py:162-177`; `packages/app-ui/src/pages/security.rs:65-86`
- **Diagnóstico:** não há códigos de recuperação nem aviso, e redefinir a senha não remove o MFA. Trocar `SECRET_KEY` torna todos os segredos indecifráveis (`backend/app/core/crypto.py:13-16`).
- **Correção:** gerar 10 códigos de uso único, guardados com hash e mostrados na ativação. Usar chave própria para o TOTP, com `MultiFernet`.

### A10. O limite de tentativas quebra atrás de proxy e permite bloquear vítimas
**SEC** · [Código]

- **Onde:** `backend/app/modules/identity/routes.py:54,70-73,94`; `backend/app/core/rate_limit.py:34-39`; `backend/Dockerfile:13`
- **Diagnóstico:** atrás de um proxy, `request.client.host` tende a ser o IP do proxy. Com isso, **10 cadastros por hora valem para o mundo inteiro**. Qualquer pessoa bloqueia o login de um e-mail com 20 tentativas a cada 15 minutos. `INCR` e `EXPIRE` são separados: uma queda entre os dois deixa a chave sem expiração.
- **Correção:** configurar `--forwarded-allow-ips` com o endereço do proxy, usar `SET key 0 EX n NX` seguido de `INCR` e trocar o bloqueio por e-mail por atraso progressivo ou desafio.

### A11. Configuração insegura por padrão, e o README não funciona
**SEC · QA** · [Código]

- **Onde:** `backend/app/core/config.py:10-15`; `docker-compose.yml:9,21,26-36`; `README.md:12-21`; `.env.example:2-3`
- **Diagnóstico:**
  - `SECRET_KEY` e `RLS_APP_PASSWORD` têm padrões públicos, e nada impede subir com eles.
  - Postgres e Redis (sem senha) são publicados em todas as interfaces da máquina. Confirmado nos contêineres em execução: `0.0.0.0:5432` e `0.0.0.0:6379`.
  - O README cria `.env` na raiz e roda o backend em `backend/`, onde esse arquivo não é lido. Anuncia a porta 8010, mas o comando sobe na 8000.
- **Correção:** remover os padrões dos segredos e validar na inicialização. Publicar em `127.0.0.1:5432:5432` e `127.0.0.1:6379:6379`, com senha no Redis. Corrigir o caminho do `.env` e adicionar `--port 8010`. Criar um compose de produção sem `--reload` nem volume.

### A12. O backup restaurado deixa a aplicação sem acesso ao banco
**DBA** · [Código]

- **Onde:** `backend/scripts/restore_db.sh:38,41`; `backend/scripts/backup_db.sh:30`
- **Diagnóstico:** `--no-privileges` descarta os `GRANT` da role `smartbudget_app`. Promover o banco restaurado, como o script orienta, deve fazer toda consulta falhar com "permission denied". O Alembic não resolve, porque a versão já consta como aplicada. Os dumps ficam sem criptografia, no mesmo host.
- **Correção:** retirar `--no-privileges`, criar a role antes da restauração e reaplicar `all_setup_statements` ao final. Encerrar o script com uma consulta feita **como `smartbudget_app`**. Criptografar os dumps e enviá-los para fora do servidor.

### A19. Reset de senha, razão e classificador têm brechas de integridade
**SEC · QA** · [Código, exceto onde indicado]

| Onde | Falha | Correção |
|---|---|---|
| `backend/app/modules/identity/service.py:233-253` | Trocar a senha não invalida os **outros** códigos de reset. Dois pedidos paralelos consomem o mesmo código. | `UPDATE ... SET consumed_at = now() WHERE token_hash = :h AND consumed_at IS NULL RETURNING user_id`, depois invalidar os demais |
| `backend/app/modules/accounts/service.py:124-143` | Um lançamento pode ser estornado várias vezes, inclusive os de compras e obrigações, fora do módulo de origem. | Índice único parcial em `reverses_entry_id` e recusa de lançamentos de outro módulo |
| `backend/app/modules/transactions/service.py:282-334` | Transação conciliada foi editada (200) e excluída (204) sem aviso **[API]**. Excluir uma já estornada viola a FK. | Exigir desfazer a conciliação e checar o estorno antes |
| `backend/app/modules/categorization/service.py:30` | `pickle.loads` sobre dado do banco: quem escrever nessa tabela executa código no servidor. | Persistir contadores em JSON |
| `backend/app/modules/identity/repository.py:16` | `C@…` e `c@…` foram aceitos como contas distintas **[API]**. O login falha conforme o teclado do celular. | Normalizar para minúsculas e criar índice único em `lower(email)` |

---

# 3. Melhorias de conversão e UX

### U4. A sugestão grava uma categoria que a tela não mostra
**UX · QA** · [Tela] · `packages/app-ui/src/pages/transactions.rs:489-495,509-513,636-642`
Ao digitar "uber centro", aparece "Sugestão automática: Transporte (98%)", mas o campo segue em **"Sem categoria"**. O gasto é gravado como Transporte. O lançamento seguinte, "remedio", com a tela ainda em "Sem categoria", **também foi gravado como Transporte**. O classificador aprende com esses erros.
**Correção:** ligar `selected: category_id() == Some(category.id)`, limpar no sucesso, filtrar a sugestão por tipo e exibi-la como botão "Usar Transporte". Selecionar a categoria recém-criada, o que hoje também não ocorre.

### U2. A tecla Enter não faz nada, e faltam rótulos
**UX** · [Tela: login e cadastro; Código: demais] · `packages/app-ui/src/pages/login.rs:69-93,116,164-177`; `packages/app-ui/src/pages/register.rs:63-111`; `packages/app-ui/src/pages/chat.rs:119-134,200-207`; `packages/app-ui/src/pages/notifications.rs:259-291`; `packages/app-ui/src/pages/security.rs:73-79,117-123`; `packages/app-ui/src/pages/cards.rs:539,688-712`
Enter no campo de senha não disparou nenhuma ação. Todos os campos de texto de login e cadastro têm zero rótulos associados e nenhum `autocomplete` no login (WCAG 1.3.1, 1.3.5, 3.3.2 e 4.1.2).
**Correção:** `form { onsubmit: ... }` com botão `submit`, `label` associado e `autocomplete` com `email`, `current-password`, `new-password` e `one-time-code`. Marcar erros com `role="alert"`.

### U7. O tutorial prende o usuário se a API falhar
**PM · QA** · [Tela] · `packages/app-ui/src/components/tutorial_overlay.rs:32,60-63,69-70`; `packages/app-ui/src/lib.rs:97`; `backend/app/modules/notifications/service.py:219`
Com `/tutorial-complete` falhando, três cliques em "Pular" não fecharam a janela, e nenhum erro apareceu. São 9 telas antes de qualquer valor, Esc não fecha, não há `role="dialog"` e o foco fica no `body`. O texto promete aviso de orçamento "perto de estourar", mas o alerta só existe para orçamento **já estourado**.
**Correção:** fechar localmente mesmo com erro, alertar também em `WARNING` e trocar o tutorial por 3 tarefas: informar saldo, lançar um gasto, definir um orçamento. Adicionar `aria-modal`, foco preso e tecla Esc.

### U10. O painel diz que não há contas a quem já tem contas
**UX** · [Tela] · `packages/app-ui/src/pages/dashboard.rs:123-130`
Com 4 contas, 2 cartões e R$ 350,00 em faturas, o painel afirma "Ainda não há contas, cartões ou obrigações cadastradas aqui" e oferece "Cadastrar minha primeira conta".
**Correção:** decidir pela existência de contas. Com contas, mostrar "Nenhum vencimento nos próximos 30 dias".

### U13. Estados confusos na tela de cartões
**UX · QA** · [Tela] · `packages/app-ui/src/pages/cards.rs:218-219,261,377-380,387,417-434,534-536,686`; `backend/app/modules/cards/service.py:156-162`
- Após pagar a única fatura, **nenhuma confirmação** aparece: a mensagem fica dentro do bloco que some.
- Renomear "Inter" para "Inter Black" atualiza o detalhe, mas a aba continua "Inter".
- Excluir um cartão deixa a aba visível e mostra "Erro: Cartão não encontrado.".
- "Nova compra parcelada" é o único formulário, com "1x" selecionado.
- [Código] "Fatura atual" é a mais antiga não paga, então compras novas podem não aparecer na lista. Cartões e contas arquivados continuam aceitando lançamentos.

**Correção:** `on_changed` incrementando também `refresh_signal`, aviso global com valor e cartão, seletor de fatura, bloqueio de `is_active = false` no backend e título "Nova compra".

### U15. Sem endereços, sem menu ativo após atualizar, e queda de rede parece logout
**UX · USR** · [Tela] · `packages/app-ui/src/lib.rs:35,53,77,84-95`; `packages/app-ui/src/api_state.rs:79`
A URL não muda entre telas, então "voltar" deixa o site e nenhuma tela pode ser salva. Após F5 em Relatórios, a pessoa volta ao Dashboard, e **nenhum item do menu fica marcado**, porque `view` recomeça em `Login`. Com a API fora do ar, o app abre no login sem aviso, embora o token continue salvo.
**Correção:** usar `dioxus-router` com uma rota por `View`. Em falha de rede, mostrar "Sem conexão" com "Tentar de novo" em vez do login.

### U16. A página se chama "dioxus | ⛺" e não declara idioma
**UX · PM** · [Tela] · **Novo** · `apps/web/src/main.rs:3-5` (não há `Dioxus.toml` em `apps/web/`)
A aba do navegador e os favoritos mostram o nome do framework. Sem `lang`, leitores de tela podem ler o português com pronúncia de outro idioma (WCAG 2.4.2 e 3.1.1).
**Correção:** criar `apps/web/Dioxus.toml` com `[web.app] title = "SmartBudget AI"` e um `index.html` próprio com `<html lang="pt-BR">`. Atualizar o título por tela com `document::Title`.

### U3. Não dá para informar a data ao lançar
**USR** · [Tela] · `packages/app-ui/src/pages/transactions.rs:448`; `packages/app-ui/src/pages/cards.rs:665`
Transação e compra usam sempre a data de hoje. Para registrar o gasto de ontem, é preciso criar errado e depois editar. Compra no cartão nem edição tem.
**Correção:** campo de data com hoje como padrão e atalhos "Hoje" e "Ontem".

### U5. A previsão trata meses sem uso como meses de renda zero
**PM · USR** · [API] · `backend/app/modules/predictions/service.py:42-70,82-90`; `backend/app/modules/predictions/domain.py:20-21`
Com um único mês fechado de R$ 6.000, a previsão é de **R$ 1.000**. Com dois, R$ 2.000. Sem nenhum mês fechado, a tela informa corretamente que falta histórico. O histórico sempre tem 6 posições, então o mínimo de 2 meses nunca atua. A média de hábitos tem a mesma distorção (`backend/app/modules/behavior/service.py:74-78`).
**Correção:** começar no primeiro mês com movimento e exigir ao menos 3 meses reais.

### U6. Destaques afirmam o que os dados não dizem
**PM** · [Código] · `backend/app/modules/reports/service.py:276-297`
Estar 1% abaixo da **média** gera "teve o menor gasto do período", mesmo não sendo o menor. O mês corrente, incompleto, é comparado com meses fechados.
**Correção:** comparar com `min` e `max` e usar só meses fechados.

### U8. Ações falham em silêncio
**UX** · [Código] · `packages/app-ui/src/pages/transactions.rs:248-250,533-541`; `packages/app-ui/src/pages/notifications.rs:80-82`; `packages/app-ui/src/pages/chat.rs:67-69`; `packages/app-ui/src/pages/reports.rs:445,465`; `packages/app-ui/src/pages/cards.rs:558`
Conciliar, criar categoria, marcar como lido, apagar memória e enviar feedback descartam o erro. Se as contas não carregarem, o botão "Pagar fatura" desaparece.
**Correção:** tratar o ramo `Err` e exibir um aviso global com "Tentar de novo".

### U9. O total a pagar ignora faturas e parcelas
**USR** · [Código] · `packages/app-ui/src/pages/upcoming.rs:60-76`; `backend/app/modules/reports/service.py:150-153`
"R$ X a pagar nos próximos 15 dias" soma só obrigações. No gráfico semanal do painel, itens **atrasados** somem, porque o índice da semana fica negativo.
**Correção:** usar a lista unificada `upcoming` nas duas telas e mostrar uma coluna "Atrasado".

### U11. Dinheiro e datas fora do padrão brasileiro
**UX** · [Tela] · `packages/app-ui/src/pages/dashboard.rs:81-93`; `backend/app/modules/notifications/domain.py:56`
Aparecem `R$ -391.50`, `R$ 4700.00`, `2026-12-25` e "Quarta, 23 De Dezembro".
**Correção:** usar `format_brl` (B9), com `-R$ 391,50`, e `%d/%m/%Y`. Retirar o `capitalize` da data do painel.

### U12. Gráficos sem legenda, valores ou alternativa textual
**UX** · [Tela] · `packages/app-ui/src/pages/reports.rs:283-292`; `packages/app-ui/src/pages/accounts.rs:91-94,126-136`
Em Relatórios, barras verdes e laranjas aparecem sem legenda nem números (WCAG 1.4.1 e 1.1.1). Meses sem movimento exibem uma barra, como se houvesse valor.
**Correção:** legenda, valor visível, tabela equivalente para leitor de tela, zero sem barra e valores negativos para baixo.

### U14. Falta gestão básica da conta e do planejamento
**PM** · [Código] · `backend/app/modules/identity/routes.py`; `backend/app/modules/planning/routes.py:63-125`; `packages/app-ui/src/pages/planning.rs:229`; `packages/app-ui/src/pages/chat.rs:120-133`
Não dá para trocar senha, nome ou e-mail estando logado. Orçamento e meta não podem ser excluídos, nem aporte desfeito. A meta é criada sem prazo, então o alerta "fora do previsto" nunca dispara. A memória do SmartAI pede "Chave (ex: limite_alerta)".
**Correção:** tela de perfil, `PATCH` e `DELETE` em orçamentos, metas e aportes, campo de prazo na meta e um único campo livre: "O que devo lembrar?".

---

# 4. Dívida técnica

| ID | Área | Onde | Diagnóstico | Correção |
|---|---|---|---|---|
| D1 | QA | `backend/tests/conftest.py:47-79`; `backend/tests/integration/test_rls_enforcement.py:136-158` | Nenhum teste faz requisição HTTP, e `db_session` conecta como dona das tabelas, sem RLS. A maioria das falhas marcadas [API] seria detectada por testes HTTP. | Testes com `ASGITransport` e a role `smartbudget_app`, cobrindo cada rota de escrita e os cenários paralelos de A2 |
| D2 | DBA | `backend/migrations/versions/833bc47408b6_*.py`, `backend/migrations/versions/db29339a25e4_*.py` | FKs sem índice: `journal_entry_id` em `payments`, `obligations` e `card_purchases`; `journal_entries.reverses_entry_id`; `transactions.category_id`; `credit_cards.liability_account_id`. Cada exclusão de transação varre tabelas de **todos** os usuários. | `CREATE INDEX CONCURRENTLY` em cada uma, mais `journal_entries (user_id, occurred_on)` |
| D3 | DBA | `backend/app/core/rls.py:53-87` | Políticas indiretas fazem `EXISTS` com junções, avaliado por linha em `journal_lines`, a maior tabela. | Copiar `user_id` para as tabelas filhas, com FK composta e política direta |
| D4 | DBA | `backend/app/modules/transactions/repository.py:60-74`, `backend/app/modules/payments/repository.py:23-30`, `backend/app/modules/smartai/repository.py:45-51` | Listagens sem paginação: a tela baixa o histórico completo, ordenado por criação e não pela data do gasto. | Paginação por cursor `(occurred_on, id)` com filtros no servidor |
| D5 | QA | `backend/app/modules/accounts/service.py:98-108`, `backend/app/modules/reports/service.py:52-57`, `backend/app/modules/accounts/repository.py:115-127` | Uma conta em BRL aceitou despesa em USD **[API]**. Patrimônio e despesas somam moedas diferentes. | Exigir moeda igual à da conta, ou restringir a BRL até haver conversão |
| D6 | QA | `backend/app/scheduler.py:119-145` | Agendador dentro da API, em memória. Se o processo estiver fora do ar às 08:00 UTC do dia 1, o job mensal não roda. | Processo separado, `misfire_grace_time` e `coalesce`, registro de execuções e alerta de falha |
| D7 | SEC | `backend/app/modules/identity/security.py:10-18`, `backend/app/modules/identity/service.py:89` | Argon2 síncrono trava o loop de eventos. E-mail inexistente não passa pela verificação de senha, o que pode revelar pelo tempo quem tem conta. | `asyncio.to_thread` e verificação contra um hash fictício |
| D8 | SEC | `backend/pyproject.toml:6-24` | Dependências só com `>=` e sem arquivo de trava. `python-jose` não é usado: a sessão é um token opaco, não JWT. | `uv lock`, remover `python-jose` e rodar `pip-audit` e `cargo audit` na CI |
| D9 | SEC | `.claude/settings.local.json:68-71`, `.gitignore:1-13` | O arquivo guarda tokens de sessão e senhas de teste em texto puro e não está no `.gitignore`. O projeto não é um repositório Git, então não há como reverter uma correção ruim. | Limpar os comandos, revogar as sessões, ignorar o arquivo e `target/` e iniciar o versionamento |
| D10 | QA | `smartai-engine/`, `backend/app/workers/`, `backend/app/integrations/`, `backend/app/core/config.py:16`, `docs/LGPD.md:46,72` | Pastas sem código, `access_token_expire_minutes` sem uso (a sessão dura 30 dias, não 15 minutos), sessões e desafios vencidos nunca apagados e documentação desatualizada. | Remover as pastas vazias, corrigir a configuração, criar limpeza diária e atualizar os documentos |

---

# 5. O que a execução mudou em relação à versão anterior

| Item | Resultado |
|---|---|
| B4, troca de cartão | **Fechado na tela.** Dados e compra ficam no cartão certo |
| B5, aporte em meta | **Fechado na tela e na API.** Responde 201 com o valor correto |
| B14, confirmação na linha errada | **Fechado na tela.** Excluir não deixa outra linha em "Confirmar" |
| A3, agora B15 | **Agravado.** A compra some sem nenhum erro |
| U1, agora B16 | **Agravado.** Ações da tabela ficam inalcançáveis em 360 px |
| U4 | **Agravado.** O lançamento seguinte também recebe a categoria errada |
| U5 | **Corrigido no texto.** O erro só ocorre com ao menos um mês fechado; sem isso, a tela avisa que falta histórico |
| A17 | **Precisado.** O erro 500 só ocorre quando há alerta novo a gerar |

---

# 6. Onde o usuário impaciente desiste

| Momento | O que acontece | Item |
|---|---|---|
| Abre no celular | O menu ocupa dois terços da tela | B16 |
| Digita a senha e aperta Enter | Nada | U2 |
| Cria senha com "ç" | A própria senha aparece dentro de um JSON | A6 |
| Termina o cadastro | 9 telas de tutorial | U7 |
| Lança o primeiro café | "Selecione as contas.", sem contas para escolher | B10 |
| Digita "12,50" | "Valor inválido." | B9 |
| Registra uma compra no cartão | O dinheiro sai da carteira, e o vencimento aparece um mês depois | B2, B3 |
| Paga a fatura e compra de novo | A compra some | B15 |
| Confere o gasto do mês | Duas telas, dois totais | B1 |
| Quer marcar o aluguel como pago | Só existe "Cancelar" | B11 |
| Erra um dígito ao ativar o MFA | É expulso para o login | A7 |
| Esquece a senha | O código nunca chega | B8 |

---

# 7. Ordem de execução

1. **Antes de tudo:** iniciar o Git (D9) e trocar o `abs` por soma com sinal (B1).
2. **Corrigir os números:** B15, B9, B2, B3, A2, A18, A15, A5, A20 e U4.
3. **Fechar o acesso:** B6, B7, A6, A7, A8 e A1, junto com D1.
4. **Tornar o produto utilizável:** B16, B10, B11, B8, B12, U2 e U3.
5. **Liberar para terceiros:** B13, A9 a A13, A14 e A17.
6. **Depois do beta:** demais itens.

**Critério de saída para o beta:** em um celular real e sem ajuda, uma pessoa sem conhecimento contábil cria a conta, informa o saldo, lança um gasto de "50,00", registra uma compra no cartão, paga a fatura, compra de novo e vê despesa, limite e vencimento corretos em todas as telas.
