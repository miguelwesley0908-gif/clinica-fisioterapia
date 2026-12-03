# Separação entre código e produção

Este repositório contém o **código-fonte do MVP Python**. Publicá-lo no GitHub não publica a aplicação nem os dados da clínica.

| No repositório público | Somente no ambiente de execução |
| --- | --- |
| `app.py`, `clinica/`, `static/`, scripts de desenvolvimento e documentação | `data/clinica.sqlite3`, sessões, backups e registros clínicos |
| `auth-config.example.json` com valores ilustrativos | URL e chave publicável do projeto usado pelo ambiente, em variáveis de ambiente ou `data/auth-config.json` |
| Instruções de configuração | Senha de app do Gmail e demais segredos, configurados diretamente no Supabase ou em um gerenciador de segredos |

O diretório `data/` e arquivos de configuração local são ignorados pelo Git. Um clone novo começa sem pacientes, serviços, profissionais e agendamentos. Os protótipos antigos em Blazor e as imagens não usadas pelo Python permanecem no workspace local e não compõem a aplicação a implantar.

## Requisitos antes de colocar no ar

1. **Controlar quem entra.** Hoje o cadastro está aberto e qualquer usuário que confirme o e-mail recebe acesso aos mesmos registros locais. É necessário aprovar ou convidar membros da equipe e aplicar autorização por usuário e clínica antes de incluir dados reais.
2. **Definir hospedagem e banco persistente.** O servidor escuta apenas `127.0.0.1`; o SQLite é local. Escolha uma infraestrutura com HTTPS, armazenamento persistente, backups testados, controle de acesso ao banco e procedimento de restauração. Não publique o arquivo SQLite no GitHub nem o copie para uma pasta pública do servidor.
3. **Configurar o ambiente de produção.** Defina `CLINICA_PUBLIC_URL` com a origem HTTPS definitiva, `CLINICA_SUPABASE_URL` e `CLINICA_SUPABASE_PUBLISHABLE_KEY` no ambiente. Atualize o Site URL e os Redirect URLs do Supabase para `/confirmar-email` e `/nova-senha` nessa origem. O cookie precisa ser usado apenas sobre HTTPS.
4. **Validar os e-mails reais.** Confirme a entrega de cadastro e recuperação, o retorno ao aplicativo e os redirecionamentos finais. A configuração SMTP salva no painel, por si só, não prova a entrega.
5. **Adicionar controles para dados de saúde.** Antes de operar com pacientes reais, implemente trilha de auditoria, política de retenção e exclusão, proteção dos backups, revisão de permissões e medidas de privacidade adequadas à LGPD.

O Supabase atual é usado somente para autenticação. A Data API pode ficar desligada enquanto os registros clínicos permanecerem no SQLite. Se os dados forem migrados para Postgres, revise a arquitetura de acesso, grants e políticas RLS antes de expor qualquer tabela.
