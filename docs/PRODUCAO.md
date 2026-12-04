# Código público e ambiente de produção

O GitHub contém o código Python, arquivos estáticos, configuração de rotas da Vercel e a migração SQL. O banco, as sessões, os registros clínicos, senhas e variáveis de ambiente ficam fora do repositório.

| GitHub público | Vercel e Supabase |
| --- | --- |
| `app.py`, `api/`, `clinica/`, `static/`, `vercel.json`, `requirements.txt` | `CLINICA_DB_PASSWORD`, `CLINICA_PUBLIC_URL` |
| `supabase/migrations/` e exemplos sem credenciais | URL e chave publicável do Supabase em variáveis da Vercel; senha SMTP apenas no Supabase |
| Instruções de implantação | Pacientes, agenda, sessões, backups e logs operacionais |

`data/`, `.vercel/` e arquivos `.env` são ignorados pelo Git. O SQLite serve somente ao desenvolvimento local. Na Vercel, a aplicação recusa a inicialização do armazenamento quando não há configuração de Postgres.

## Configuração da Vercel

Importe o repositório GitHub existente e defina as variáveis abaixo nos ambientes de produção e prévia necessários:

| Nome | Valor |
| --- | --- |
| `CLINICA_PUBLIC_URL` | Origem HTTPS definitiva, sem barra final |
| `CLINICA_SUPABASE_URL` | URL HTTPS do projeto Supabase novo |
| `CLINICA_SUPABASE_PUBLISHABLE_KEY` | Chave publicável do mesmo projeto |
| `CLINICA_DB_HOST` | Host exato do Transaction pooler do projeto novo |
| `CLINICA_DB_USER` | Usuário `clinic_app.<project-ref>` |
| `CLINICA_DB_PASSWORD` | Senha do papel `clinic_app`; armazenar como segredo |

Copie o host exato da janela **Connect → Direct → Transaction pooler** do projeto novo. O aplicativo usa a porta 6543 e TLS. A senha fica em variável separada, sem necessidade de codificação para URI. Como alternativa, `CLINICA_DATABASE_URL` aceita uma URI completa. Não use a senha administrativa `postgres` para a aplicação.

## Banco e acesso

A migração `supabase/migrations/20261203_clinic_private_schema.sql` cria o esquema privado `clinic`, suas nove tabelas, índices, RLS e o papel `clinic_app` sem login. Depois da migração, configure uma senha forte para esse papel no painel do Supabase e permita login. Conceda à Vercel somente a conexão desse papel. O esquema `clinic` não deve ser adicionado aos esquemas expostos pela Data API.

No cadastro sem convite, o novo usuário cria uma clínica e recebe o papel de proprietário. Com um convite, a conta entra na clínica existente e recebe o papel escolhido. Proprietários e administradores geram convites individuais para a equipe. O convite fica vinculado ao e-mail informado, expira em sete dias e só pode ser aceito uma vez. A associação usuário-clínica define qual espaço fica ativo na sessão.

A migração `supabase/migrations/20261204000100_multi_clinic_access.sql` cria as clínicas, membros, convites e estado inicial de assinatura; associa os registros antigos a uma clínica legada; adiciona `clinic_id` a todas as tabelas clínicas; e troca a política de acesso geral por RLS vinculada à clínica. Na primeira ativação, cada usuário que já tinha sessão registrada é associado à clínica legada; se não houver sessão antiga, a primeira conta que entrar assume essa clínica. Revise a migração antes de aplicá-la ao projeto Supabase. A implantação do código novo depende dessa migração.

O papel do banco `clinic_app` continua reservado ao servidor. A aplicação configura `app.user_id` e `app.clinic_id` por conexão; o esquema `clinic` segue privado, fora da Data API. A equipe não recebe acesso direto ao banco. Em produção, a RLS também restringe prontuários, anamneses, planos e evoluções aos papéis Proprietário, Administrador e Profissional. Recepção pode trabalhar com pacientes e agenda, sem abrir as áreas clínicas. Proprietário e Administrador gerenciam convites, profissionais e serviços.

A tabela `clinic_subscriptions` registra a situação da assinatura por clínica para futura integração de checkout. Nesta versão, novos cadastros recebem o estado `trial`, sem cobrança ou bloqueio automático por status.

## E-mails e validação

Depois de obter o domínio HTTPS definitivo, configure no Supabase **Authentication → URL Configuration** o Site URL e as URLs de retorno `/confirmar-email` e `/nova-senha`. Valide cadastro, confirmação com entrada automática, recuperação de senha e login com a nova senha. A configuração SMTP salva no painel, por si só, não comprova a entrega.

Antes de inserir dados reais de pacientes, defina backups e restauração testada, auditoria de acesso e alterações, retenção e exclusão de dados, e as medidas de privacidade necessárias à LGPD.
