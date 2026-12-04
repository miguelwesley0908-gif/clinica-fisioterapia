# Clínica Fisioterapia — MVP em Python

Aplicação para agenda, pacientes, atendimentos e equipe. No desenvolvimento local, os registros ficam em SQLite; na Vercel, ficam em Postgres no esquema privado `clinic`. O login, a confirmação de e-mail e a recuperação de senha usam Supabase Auth. O código é público, mas os dados e as credenciais de cada ambiente ficam fora do repositório.

## Iniciar no Windows

1. Crie um projeto Supabase e configure a autenticação conforme a seção abaixo.
2. Abra esta pasta no PowerShell e execute `.\run.ps1` (ou `python app.py`).
3. Abra [http://127.0.0.1:8010](http://127.0.0.1:8010).
4. Para encerrar uma instância iniciada pelo terminal, pressione `Ctrl+C`. Se o MVP estiver em segundo plano, execute `.\stop.ps1`.

A versão Python usa somente a biblioteca padrão do Python 3.10 ou mais recente. Não é preciso instalar pacotes. O arquivo `data/clinica.sqlite3` é criado na primeira execução.

## O que pode ser testado

- Painel com agenda diária e semanal, navegação por data e filtros por serviço, profissional e status.
- Criação, edição, cancelamento e validação de disponibilidade/conflitos de agendamentos.
- Cadastro, busca, edição e exclusão de pacientes, com ficha consolidada.
- Anamnese única por paciente; plano terapêutico único por paciente com anamnese; evoluções ligadas ao plano.
- Cadastro de serviços e profissionais, ativação/desativação e disponibilidade semanal da equipe.
- Indicadores calculados a partir dos registros e persistência após reiniciar o servidor.

## Configurar autenticação

Copie `auth-config.example.json` para `data/auth-config.json` e substitua os dois valores ilustrativos pelos dados do **seu** projeto. `data/` é ignorado pelo Git. Também é possível usar variáveis de ambiente no PowerShell:

```powershell
$env:CLINICA_SUPABASE_URL = 'https://SEU-PROJETO.supabase.co'
$env:CLINICA_SUPABASE_PUBLISHABLE_KEY = 'SUA-CHAVE-PUBLICAVEL'
```

As variáveis substituem o arquivo local quando definidas. No Supabase, ative **Confirm email**, configure o Site URL como `http://127.0.0.1:8010` e permita os Redirect URLs `http://127.0.0.1:8010/confirmar-email` e `http://127.0.0.1:8010/nova-senha`. Para outra origem ou porta, defina `CLINICA_PUBLIC_URL` e atualize essas URLs no Supabase.

O fluxo de cadastro envia um e-mail de confirmação. Ao abrir o link, a conta entra automaticamente. A recuperação envia um link para a tela de nova senha; depois de salvá-la, o app volta ao login. A chave publicável é a única chave do projeto usada pelo aplicativo. Não configure uma chave secreta ou `service_role` aqui.

No cadastro inicial, informe o nome da sua clínica. O sistema cria uma clínica e torna a conta proprietária. O banco começa vazio e não insere registros fictícios automaticamente; cadastre serviços, profissionais e pacientes antes de criar agendamentos.

Cada clínica mantém seus próprios pacientes, agenda, serviços e equipe. Proprietários e administradores podem convidar pessoas pela tela **Profissionais**. O convite é um link de uso único, válido por sete dias, que deve ser copiado e enviado à pessoa. O e-mail usado para criar/entrar na conta precisa ser igual ao e-mail convidado. Um profissional pode existir na agenda sem conta; vincule-o ao convite apenas se também precisar acessar o sistema. Uma conta pode participar de mais de uma clínica e alternar entre elas.

Papéis disponíveis: **proprietário** e **administrador** gerenciam a equipe; **profissional** pode usar as áreas clínicas; **recepção** pode cuidar da agenda e de cadastros, sem abrir prontuários, anamneses, planos e evoluções.

## Arquitetura e limites

- `app.py`: ponto de entrada.
- `clinica/server.py`: rotas, validação e regras dos formulários.
- `clinica/views.py`: telas HTML responsivas.
- `clinica/db.py`: acesso ao SQLite local ou Postgres de produção.
- `clinica/auth.py`: comunicação com Supabase Auth e sessões no banco configurado.
- `api/index.py` e `vercel.json`: entrada e rotas da Vercel.
- `supabase/migrations/`: esquema privado, RLS e permissões do banco de produção.
- `static/app.css`: interface e comportamento responsivo.
- `auth-config.example.json`: formato da configuração local, sem valores reais.
- `docs/PRODUCAO.md`: separação entre código, dados e requisitos de implantação.

O servidor local escuta somente em `127.0.0.1`. Na Vercel, contas novas criam uma clínica própria; só membros cadastrados ou convidados entram em cada clínica. O banco Postgres aplica RLS usando o usuário e a clínica ativa definidos pelo servidor. Antes de incluir dados reais de pacientes, conclua as medidas de auditoria, backup e privacidade em [docs/PRODUCAO.md](docs/PRODUCAO.md).


