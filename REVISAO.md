# VulnLab | Revisão documental

## Experimentar localmente

O painel requer Python 3.11 ou posterior. No Windows, extraia a pasta e abra **Abrir-demonstracao.cmd** se já tiver instalado as dependências de `requirements-review.txt`. O atalho usa o Python de `.venv` quando disponível. Entre em [127.0.0.1:5050](http://127.0.0.1:5050) com o usuário **demo** e a senha temporária exibida no terminal. Encerre com Ctrl+C.

Para instalar em ambiente isolado no PowerShell, execute na pasta extraída.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-review.txt
.\.venv\Scripts\python.exe painel.py --demo
```

A demonstração cria um banco temporário e responde com exemplos fixos. Não precisa de credenciais de IA. Os exemplos são ilustrativos e não constituem uma avaliação do texto digitado. Os perfis salvos durante essa sessão são temporários. A ativação de provedores fica bloqueada.

1. Na **Visão geral**, escolha **Nova revisão** e descreva o objetivo. Em **Conferir dados e destinos**, abra os textos dos documentos.
2. Execute a demonstração. Confira as citações, a cobertura e as métricas. O resultado fica marcado como fictício e não aceita decisão real.
3. Reabra uma revisão pelo histórico ou abra o **Mapa de evidências** e baixe uma cópia em PDF, Markdown, JSON ou texto. O histórico e os relatórios têm paginação independente. O atalho Ctrl+K ou ⌘K abre a busca por número, projeto e tipo.

## O que mudou no painel 2.0

- **Visão geral** reúne registros de todos os projetos, inclusive demonstrações e diagnósticos. Clique nos indicadores para abrir a lista correspondente. A contagem de pendências considera todo o banco. As seis atividades mais recentes aparecem na abertura. O gráfico semanal usa UTC e a lista mostra a data local do navegador.
- **Histórico** permite filtrar por situação, projeto e tipo. A pesquisa por número é exata. Os filtros e a pesquisa ficam no armazenamento da aba durante a sessão. Evite inserir dados sensíveis na busca. Em **Relatórios** aparecem apenas pareceres com resultado. Os registros de diagnóstico ficam no histórico.
- **Revisões** separa a classificação do modelo, a conferência local da citação e a decisão humana. Uma citação localizada pode estar fora de contexto. No modo condicional, só se dispensa a segunda leitura se todos os documentos estiverem completos e citados e todas as afirmações forem transcrições literais sustentadas de linhas inteiras com ao menos 12 caracteres. Paráfrases e citações parciais ficam inconclusivas na verificação local e exigem a segunda leitura. O programa não determina automaticamente a verdade de uma interpretação.
- Os dois pareceres são independentes. A comparação usa enunciados iguais após normalizar espaços. Ela registra desacordos explícitos, coincidências de classificação e textos sem par. Uma coincidência entre modelos não constitui confirmação humana. **Preparar relatório manual** exige pelo menos uma citação localizada e sua confirmação de que as conclusões escolhidas têm apoio no contexto. Nenhum relatório é enviado.
- A **Linha do tempo** registra prévia, autorização, fila, etapas, tentativas, interrupções e decisão. O registro não grava outra cópia dos textos e não é uma trilha inviolável. O painel usa eventos SSE autenticados para avisar sobre mudanças e volta a consultar a API se o canal ficar indisponível. O servidor deve aceitar conexões simultâneas. Desative o armazenamento intermediário de respostas para a rota de eventos caso use um proxy.
- A **Central de IA** agrupa chamadas reais por mês UTC, projeto, provedor e modelo informado na resposta. Na ausência dessa identificação, mostra o modelo solicitado. Os tokens, custos e tempos referem-se às etapas registradas. Os totais indicam cobranças desconhecidas. **Comparar revisões equivalentes** agrupa as mesmas fontes, versões de documentos, objetivo filtrado e versão das instruções, exigindo pelo menos dois modos ou perfis. Os resultados são observacionais e não acionam modelos.
- Em **Teste de conexão**, selecione um papel do perfil ativo e confira a prévia. O teste usa dois textos fictícios fixos. O servidor lê o vínculo do projeto para contabilização, sem abrir a pasta de evidências. Só a confirmação da prévia permite a chamada real à IA. Pode haver cobrança. O teste verifica o transporte e o formato básico da resposta. Não mede qualidade. Ele é desativado no modo de demonstração.

## Mapa e exportação

Em uma revisão com resultado, abra **Mapa de evidências** para selecionar um documento, uma afirmação e os pareceres relacionados. O painel destaca divergências entre revisor e auditor independente, lacunas, classificações coincidentes e afirmações sem par. A síntese aparece como contexto e não conta como voto independente. A ligação usa o enunciado, o documento e as linhas citadas. Uma paráfrase pode ficar sem par.

Selecione o formato e clique em **Baixar parecer**. O PDF agrupa citações e classificações idênticas com os respectivos papéis. O JSON segue o esquema `vulnlab.review/1`. Os quatro formatos incluem o objetivo, nome do projeto, decisão, citações, identificadores e hashes das fontes. Eles omitem notas locais, nomes de arquivos, documentos integrais, URLs de provedores e autorizações. Uma citação ainda pode conter dados confidenciais. Revise o arquivo antes de compartilhar. Para caracteres ausentes na fonte do PDF, o painel mostra o código Unicode entre colchetes. Prefira JSON para preservar o texto original.

As exportações são geradas em memória a partir de uma revisão em demonstração, aguardando decisão ou concluída. A prévia, os diagnósticos e os resultados parciais ficam de fora. Exportar não chama a IA. Os arquivos baixados não são cifrados pelo painel nem seguem a política de descarte do banco.

## Modelos no próprio computador

1. Disponibilize um modelo de texto em um serviço local compatível com Chat Completions em `http://127.0.0.1:11434/v1/chat/completions`. Para alterar somente a porta, defina `REVIEW_LOCAL_PORT` de 1024 a 65535 no servidor. O painel não instala nem inicia o modelo. O serviço deve aceitar chamadas sem chave e retornar o JSON solicitado.
2. Em **Configurações**, escolha **Local** nos três papéis, informe os nomes dos modelos instalados e salve e aplique o perfil. Para bloquear os provedores externos do módulo documental, configure `REVIEW_LOCAL_ONLY=1` no ambiente do servidor e reinicie. Com o valor padrão 0, perfis mistos podem encaminhar documentos aos destinos externos da prévia.
3. Confira o destino e o modelo em **Central de IA**. Use **Teste de conexão** com os dados fictícios antes de autorizar documentos próprios. O teste exige um projeto ativo para contabilizar a chamada.

O adaptador local usa apenas o endereço de loopback, sem credenciais, redirecionamentos ou troca automática de provedor. Verifique se o serviço local não encaminha as requisições para terceiros. O limite de chamadas também vale para modelos locais. A cobrança de API externa consta como zero nessas etapas. O cálculo não mede os custos de hardware ou energia.

## Proteção e retenção

A proteção dos textos é opcional. Com o painel parado, faça uma cópia privada do SQLite e guarde a chave Fernet em um gerenciador de segredos, separada do banco. Uma forma de gerar uma chave em um terminal privado, após instalar as dependências, é executar `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Não compartilhe esse valor nem o grave no repositório.

Defina `REVIEW_DATA_KEY` no ambiente do servidor antes de reiniciar. No primeiro acesso ao banco, o painel cifra os corpos das revisões antigas em uma transação. Novos textos ficam cifrados. A chave precisa ser a mesma a cada inicialização. Retirá-la ou substituí-la bloqueia a leitura. Sem a chave original, os textos protegidos não podem ser recuperados. Confira o estado em **Configurações → Privacidade e retenção**.

O recurso protege objetivos, documentos da prévia, pareceres e notas no corpo da revisão. Os índices do histórico, identificadores, nomes de projetos, perfis, estados, eventos e contabilidade permanecem legíveis. Proteja também os arquivos originais, o diretório do banco e os backups antigos.

Os dois prazos por projeto começam desativados. Use **Conferir impacto** antes de **Aplicar política**. Uma alteração na lista afetada exige nova conferência. Cada prazo aceita de 1 a 3.650 dias inteiros desde a última atualização. Deixe o campo em branco para desativar o descarte correspondente. O conteúdo vencido é removido após confirmação da regra e nos acessos seguintes ao banco. Com o painel desligado, o descarte só ocorre na próxima abertura. A operação não pode ser desfeita pela interface.

- O prazo de encerradas inclui decisões registradas, revisões canceladas, erros e testes de conexão finalizados.
- O prazo de prévias inclui somente revisões aguardando autorização. Uma prévia vencida não pode ser enviada.
- Revisões em fila, em andamento, aguardando decisão e demonstrações ficam preservadas. Os registros expirados conservam metadados, eventos, informações de idempotência e consumo para manter a contabilidade.

## Uso com documentação própria

O ponto de entrada `python painel.py` abre somente o painel documental em loopback. A versão integrada usa o mesmo módulo no aplicativo Flask do projeto. Execute uma única instância por diretório de dados. Use armazenamento privado com acesso restrito ao operador. O servidor de desenvolvimento serve para uso local.

O modo real exige DASHBOARD_USER e DASHBOARD_PASSWORD no ambiente ou no arquivo local .env. Não salve credenciais em perfis. A revisão exige um registro local válido em scopes.json, com active apontando para um item de scopes cujo source_code corresponda ao código do snapshot oficial já obtido. Sem vínculo válido, o painel não envia documentos. O painel independente não cria, ativa nem sincroniza engajamentos.

- O snapshot local é lido de `scope/snapshots/bugcrowd/<código>/latest.json`. O código em engagement.code deve corresponder ao registro e as listas de scope precisam estar presentes. O painel não autentica criptograficamente a origem do arquivo.
- A pasta de texto é `data/engagements/<código>/evidence/`. A revisão lê arquivos .md e .txt do primeiro nível. Para o código de exemplo original, na ausência da pasta, mantém a lista fixa anterior. Não use links simbólicos. Máximo de 100 arquivos e 20 MB por inventário. A prévia identifica cortes e omissões.
- Até 20 mil caracteres de cada documento e 40 mil no total entram na revisão. O painel tenta mascarar alguns segredos, e-mails e caminhos. Verifique manualmente a prévia. Se houver informação sensível, cancele a revisão e prepare uma cópia segura.
- O banco local `data/reviews/reviews.sqlite3` guarda perfis, decisões e textos autorizados. Pré-visualizações pendentes armazenam os excertos filtrados. O aplicativo descarta o campo de excertos ao cancelar ou finalizar. Pareceres podem conservar citações. A criptografia dos textos é opcional. Não há garantia de apagamento físico. Proteja o diretório e seus backups.
- Ao reabrir o painel após uma interrupção, a tarefa em andamento vira erro e não é reenviada. Cada tarefa conserva o perfil e os destinos aprovados. Uma alteração no material, no snapshot ou no destino invalida o envio.

## Perfis e custos

O primeiro perfil documental usa as variáveis AGENT_REVIEWER_PROVIDER, AGENT_REVIEWER_MODEL, AGENT_AUDITOR2_SHADOW_PROVIDER, AGENT_AUDITOR2_SHADOW_MODEL, AGENT_CONSOLIDATOR_PROVIDER e AGENT_CONSOLIDATOR_MODEL. Depois da inicialização, use **Configurações**. Salvar cria uma versão. Aplicar exige configuração para os três papéis. Confirme o identificador de cada modelo disponível na sua conta. O aplicativo não valida disponibilidade ou preço por uma chamada automática.

Os destinos são definidos apenas no servidor. Anthropic usa ANTHROPIC_API_KEY e Messages. Para os provedores de Chat Completions compatíveis, defina o prefixo CUSTOM, MUSE ou REFUSELESS com sufixos _API_KEY e _BASE_URL. Use somente uma base HTTPS autorizada, sem credenciais ou parâmetros na URL. Cada provedor recebe somente o conteúdo indicado na prévia e as instruções de revisão. O auditor não recebe o parecer do revisor. O consolidador recebe os dois pareceres validados.

O teto é de 2 mil tokens de saída por chamada e até duas tentativas por etapa, incluindo a primeira. Só o limite HTTP 429 admite repetição automática, respeitando esperas curtas. O prazo de 120 segundos é verificado entre chamadas e inclui a fila. Um transporte em andamento pode terminar depois desse prazo. Recusa, resposta vazia, conteúdo truncado e JSON inválido interrompem a tarefa. Uma citação inválida torna a afirmação inconclusiva.

REVIEW_PRICES_JSON é um mapa opcional de provedor/modelo retornado para os campos numéricos input e output, em USD por milhão de tokens. As estimativas não incluem cobranças especiais ou impostos. O controle por quantidade de chamadas e tokens não garante um teto monetário. Para comparar as opções guiada e condicional, use os mesmos documentos e revise as interpretações manualmente. Não conclua economia com base no modo de demonstração.

### Limites por projeto

Na **Central de IA**, edite o orçamento do projeto ativo. São permitidas de uma a seis chamadas por revisão, contando repetições. O padrão é seis. Os limites opcionais em USD por revisão e por mês do projeto vêm em branco. Valor em branco desativa o respectivo limite. A política mais restritiva entre a prévia e a configuração atual prevalece antes de cada tentativa. O painel interrompe a tarefa se faltar orçamento para uma etapa necessária. Um resultado parcial não produz uma decisão final.

Para usar limites financeiros, preencha `REVIEW_PRICES_JSON` com os preços dos identificadores solicitados e dos que o provedor retorna. Um exemplo com preços fictícios é `{"custom/exemplo":{"input":1.0,"output":2.0}}`. Antes da chamada o painel estima a entrada pelos bytes do JSON mais uma margem de 256 e reserva o máximo de saída. Quando o provedor responde, o cálculo usa os tokens informados. Sem tarifa conhecida ou com consumo anterior desconhecido no período limitado, a próxima chamada é bloqueada. Conferir o extrato do provedor é indispensável. Mudanças de modelo, cobrança de cache, tarifas especiais e imprecisões na estimativa podem alterar o valor final. Para um teto de cobrança, configure também os controles do provedor.

O agrupamento mensal atribui a etapa ao mês UTC da última tentativa. Uma interrupção pode deixar consumo desconhecido. O painel não repete automaticamente uma chamada após reiniciar.

## Integração e compatibilidade

Na branch `melhoria-revisao-documental`, atualize o ambiente com `python -m pip install -r requirements-review.txt` para a edição independente ou `python -m pip install -r requirements.txt` para a integrada. Pare o painel e faça um backup privado do banco antes de atualizar ou habilitar a criptografia. A versão anterior não consegue ler os corpos cifrados. Voltar apenas o código não desfaz a migração.

A atualização preserva perfis e registros documentais anteriores. A instalação não importa arquivos de interfaces anteriores ao painel documental. Se as regras, os documentos ou os destinos de uma prévia tiverem mudado, cancele a prévia e crie outra.

### API do painel

Todos os caminhos usam autenticação. Escritas exigem JSON da mesma origem.

| Método e rota | Comportamento |
|---|---|
| GET /api/reviews/overview | Resumo global, atividade recente, contadores, perfil, projetos, consumo e cursor. O campo tasks contém até 100 registros ou seis com compact=1 |
| GET /api/reviews/history | Filtros page, size de 1 a 100, q, status, project e target. O grupo pending inclui confirmações e decisões. O grupo reports filtra pareceres |
| GET /api/reviews/privacy | Informa o estado da criptografia, o modo local e os prazos do projeto ativo |
| POST /api/reviews/privacy | Envie project, snapshot, closed_days e preview_days. Confira count e reenvie com confirm verdadeiro e o código confirmation recebido. Um prazo nulo desativa a regra |
| GET /api/tasks/&lt;id&gt;/export/&lt;formato&gt; | Baixa pdf, md, json ou txt da revisão pronta |
| GET /api/reviews/events | Fluxo text/event-stream. Use after ou Last-Event-ID. O evento change entrega apenas o último cursor numérico. Consulte o resumo após uma alteração |
| GET /api/reviews/usage | Aceita project e month no formato AAAA-MM. A resposta informa custos parciais e tentativas |
| POST /api/reviews/limits | Exige project, snapshot, calls, review_usd e month_usd. Use null para cada teto financeiro desativado |
| GET /api/reviews/comparison | Use matched=1 para comparar somente grupos equivalentes |
| GET /api/presets | Lista perfis e versão ativa |
| POST /api/tasks | Cria a prévia com cabeçalho Idempotency-Key e campos agent, text, demo, version, snapshot e confirm_local_review. O modo diagnostic exige test_role e confirm_test, ignora text e usa dados fictícios |
| GET /api/tasks/&lt;id&gt; | Detalhes, eventos e evidence_map quando houver um parecer |
| POST /api/tasks/&lt;id&gt;/approve | Exige approval_id da prévia e confirm_send ou confirm_demo |
| POST /api/tasks/&lt;id&gt;/cancel | Cancela uma prévia |
| POST /api/tasks/&lt;id&gt;/decision | Recebe decision, note opcional e confirm_evidence obrigatório para reportar |

O campo verified indica exclusivamente localização literal. model_status preserva a classificação sugerida pela IA. support indica literal, review ou missing. status fica inconclusiva quando não há transcrição integral. A decisão humana e evidence_confirmed são registradas à parte.

## Testes sem dados reais

Instale pytest e pypdf no ambiente de testes. Rode `python -m pytest -q tests/test_reviews.py tests/test_review_extensions.py` na edição independente. Na versão integrada, inclua tests/test_review_integration.py, tests/test_engagements.py e tests/test_engagements_api.py. Para a verificação da interface, use Node.js com Playwright e Chrome já disponíveis, defina REVIEW_BROWSER com o caminho do executável se necessário e rode `node tests/browser/panel.cjs`. O teste de navegador usa Flask em memória, dados temporários e um provedor fictício. Não abre porta de rede.
