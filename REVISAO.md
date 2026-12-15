# VulnLab | Revisão documental

## Experimentar localmente

O painel requer Python 3.11 ou posterior. No Windows, extraia a pasta e abra **Abrir-demonstracao.cmd** se já tiver Python e Flask. Entre em [127.0.0.1:5050](http://127.0.0.1:5050) com o usuário **demo** e a senha temporária exibida no terminal. Encerre com Ctrl+C.

Para instalar em ambiente isolado no PowerShell, execute na pasta extraída.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-review.txt
.\.venv\Scripts\python.exe painel.py --demo
```

A demonstração cria um banco temporário e responde com exemplos fixos. Não precisa de credenciais de IA. Os exemplos são ilustrativos e não constituem uma avaliação do texto digitado. Os perfis salvos durante essa sessão são temporários. A ativação de provedores fica bloqueada.

1. Em **Nova revisão**, descreva o objetivo. Em **Conferir dados e destinos**, abra os textos dos documentos.
2. Execute a demonstração. Confira as citações, a cobertura e as métricas. O resultado fica marcado como fictício e não aceita decisão real.
3. Reabra uma revisão pelo histórico ou baixe uma cópia em texto. A página de relatórios também permite filtrar as últimas cem revisões.

## Uso com documentação própria

O ponto de entrada `python painel.py` abre somente o painel documental em loopback. A versão integrada usa o mesmo módulo no aplicativo Flask do projeto. Execute uma única instância por diretório de dados. Use armazenamento privado com acesso restrito ao operador. O servidor de desenvolvimento serve para uso local.

O modo real exige DASHBOARD_USER e DASHBOARD_PASSWORD no ambiente ou no arquivo local .env. Não salve credenciais em perfis. A revisão exige um registro local válido em scopes.json, com active apontando para um item de scopes cujo source_code corresponda ao código do snapshot oficial já obtido. Sem vínculo válido, o painel não envia documentos. O painel independente não cria, ativa nem sincroniza engajamentos.

- O snapshot local é lido de `scope/snapshots/bugcrowd/<código>/latest.json`. O código em engagement.code deve corresponder ao registro e as listas de scope precisam estar presentes. O painel não autentica criptograficamente a origem do arquivo.
- A pasta de texto é `data/engagements/<código>/evidence/`. A revisão lê arquivos .md e .txt do primeiro nível. Para o código de exemplo original, na ausência da pasta, mantém a lista fixa anterior. Não use links simbólicos. Máximo de 100 arquivos e 20 MB por inventário. A prévia identifica cortes e omissões.
- Até 20 mil caracteres de cada documento e 40 mil no total entram na revisão. O painel tenta mascarar alguns segredos, e-mails e caminhos. Verifique manualmente a prévia. Se houver informação sensível, cancele a revisão e prepare uma cópia segura.
- O banco local `data/reviews/reviews.sqlite3` guarda perfis, decisões e textos autorizados. Pré-visualizações pendentes armazenam os excertos filtrados. O aplicativo descarta o campo de excertos ao cancelar ou finalizar. Pareceres podem conservar citações. Não há criptografia própria nem garantia de apagamento físico. Proteja o diretório e seus backups.
- Ao reabrir o painel após uma interrupção, a tarefa em andamento vira erro e não é reenviada. Cada tarefa conserva o perfil e os destinos aprovados. Uma alteração no material, no snapshot ou no destino invalida o envio.

## Perfis e custos

O primeiro perfil documental usa as variáveis AGENT_REVIEWER_PROVIDER, AGENT_REVIEWER_MODEL, AGENT_AUDITOR2_SHADOW_PROVIDER, AGENT_AUDITOR2_SHADOW_MODEL, AGENT_CONSOLIDATOR_PROVIDER e AGENT_CONSOLIDATOR_MODEL. Depois da inicialização, use **Configurações**. Salvar cria uma versão. Aplicar exige configuração para os três papéis. Confirme o identificador de cada modelo disponível na sua conta. O aplicativo não valida disponibilidade ou preço por uma chamada automática.

Os destinos são definidos apenas no servidor. Anthropic usa ANTHROPIC_API_KEY e Messages. Para os provedores de Chat Completions compatíveis, defina o prefixo CUSTOM, MUSE ou REFUSELESS com sufixos _API_KEY e _BASE_URL. Use somente uma base HTTPS autorizada, sem credenciais ou parâmetros na URL. Cada provedor recebe somente o conteúdo indicado na prévia e as instruções de revisão. O auditor não recebe o parecer do revisor. O consolidador recebe os dois pareceres validados.

O teto é de 2 mil tokens de saída por chamada e até duas tentativas por etapa, incluindo a primeira. Só o limite HTTP 429 admite repetição automática, respeitando esperas curtas. O prazo de 120 segundos é verificado entre chamadas e inclui a fila. Um transporte em andamento pode terminar depois desse prazo. Recusa, resposta vazia, conteúdo truncado e JSON inválido interrompem a tarefa. Uma citação inválida torna a afirmação inconclusiva.

REVIEW_PRICES_JSON é um mapa opcional de provedor/modelo retornado para os campos numéricos input e output, em USD por milhão de tokens. As estimativas não incluem cobranças especiais ou impostos. O controle por quantidade de chamadas e tokens não garante um teto monetário. Para comparar as opções guiada e condicional, use os mesmos documentos e revise as interpretações manualmente. Não conclua economia com base no modo de demonstração.

## Integração e compatibilidade

O patch foi preparado sobre o commit 807bd85eeb3ee82dfd599a7529e6d73a09966b9a. Preserve uma cópia dos dados antes de migrar. A integração substitui a tela inicial, os contratos de tarefas documentais e presets. A nova tela é exclusiva para documentos. Não contém controles de operação externa. Os arquivos de perfis e tarefas anteriores permanecem no disco e não são importados. Os relatórios Markdown arquivados continuam acessíveis pelo aplicativo integrado. O novo histórico inclui apenas revisões criadas por este módulo.

Para clientes da API, consulte primeiro GET /api/reviews/overview e GET /api/presets. POST /api/tasks recebe JSON com agent, text, demo, version, snapshot e confirm_local_review, além do cabeçalho Idempotency-Key. O retorno aponta para GET /api/tasks/<id>. A aprovação exige o approval_id da prévia e confirm_send ou confirm_demo. A rota cancel encerra uma prévia. A rota decision aceita uma decisão humana após um parecer real. O cliente atualiza o estado por consultas autenticadas e reduz a frequência quando a janela está oculta.

Em uma cópia limpa do projeto, confira o patch com `git apply --check LabVulns-revisao.patch`. Para integrar, use `git apply LabVulns-revisao.patch`. Para reverter em uma cópia sem outras mudanças, confira `git apply -R --check LabVulns-revisao.patch` antes de `git apply -R LabVulns-revisao.patch`. O banco local e os documentos ficam fora do patch.

## Testes sem dados reais

Instale pytest no ambiente de testes. Rode `python -m pytest -q tests/test_reviews.py` na edição independente. Na versão integrada, inclua tests/test_review_integration.py, tests/test_engagements.py e tests/test_engagements_api.py. Para a verificação da interface, use Node.js com Playwright e Chrome já disponíveis, defina REVIEW_BROWSER com o caminho do executável se necessário e rode `node tests/browser/panel.cjs`. O teste de navegador usa Flask em memória, dados temporários e um provedor fictício. Não abre porta de rede.
