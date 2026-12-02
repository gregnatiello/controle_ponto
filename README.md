# Olieplan | Registro de horas

Aplicativo desktop em Python para registrar atividades por hora, consultar o histórico, corrigir registros com trilha de auditoria e exportar relatórios mensais em Excel ou PDF.

## Requisitos

- Windows 10 ou superior
- Python 3.10+
- PostgreSQL acessível a partir do computador

## Configuração

1. Instale o PostgreSQL e crie um banco chamado `olieplan_ponto` no pgAdmin (**Databases > Create > Database...**).
2. Copie `.env.example` para `.env` e preencha os dados de conexão.
3. Abra esta pasta no VS Code e execute `executar.bat` pelo terminal integrado.

Na primeira execução, o aplicativo cria as tabelas necessárias no banco. O usuário PostgreSQL precisa ter permissão para criar tabelas e índices no banco escolhido.

Também é possível configurar a conexão com a variável `DATABASE_URL`, em vez dos campos `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` e `PGPASSWORD`.

## Uso

- Informe a descrição e, se necessário, as observações antes de iniciar.
- Informe também o contratante em cada atividade; você pode escolher um nome já usado ou digitar um novo.
- Use **Iniciar atividade** e **Finalizar** para registrar os horários automaticamente.
- Cada contratante tem seu próprio cronômetro; atividades de contratantes diferentes podem ficar em andamento simultaneamente. Selecione o contratante no campo da atividade para iniciar ou finalizar o cronômetro correspondente.
- Selecione uma atividade e use **Corrigir registro** para ajustar horários, textos ou contratante. O aplicativo salva os dados anteriores e posteriores na trilha de alterações.
- Configure o valor por hora de cada contratante em **Configurar tarifa**. O cronômetro, as horas do dia, o total mensal e as exportações usam a tarifa do contratante selecionado.
- Use os filtros separados de mês e ano (a partir de 2026); a seleção permanece ao atualizar a tela.
- Filtre o histórico pelo contratante e selecione um contratante específico antes de exportar. Os relatórios conterão somente as atividades dele.
- Em **Dados do relatório**, informe prestador/MEI, CPF/CNPJ, empresa contratante, CNPJ da contratante e colaborador. Esses dados ficam salvos no PostgreSQL e aparecem nos próximos relatórios.
- Exporte o **PDF — Relatório de horas trabalhadas** para conferência/aprovação. Ele traz o período, cadastro das partes, data de emissão, total de horas e valor, além de campos de assinatura.
- Exporte o **Excel — Memória de cálculo** como complemento detalhado, com horários, duração, descrição, observações, tarifa e valor calculado por atividade.
- Os dois arquivos incluem os dados do cadastro e a data/hora de exportação. O cálculo considera o tempo trabalhado dentro do mês, inclusive atividades que atravessam a virada do mês.

Atividades antigas sem contratante recebem, quando disponível, o nome da empresa contratante que já está salvo em **Dados do relatório**. Você pode ajustar cada registro em **Corrigir registro**.

Na atualização do banco, a tarifa geral anterior é copiada como valor inicial para os contratantes já cadastrados. Novos contratantes começam com tarifa zero até que um valor próprio seja configurado.

## Gerar executável

Execute `gerar_executavel.bat` após a primeira execução de `executar.bat`. O arquivo único `OlieplanPonto.exe` será criado diretamente nesta pasta (`Olieplan`). Mantenha o `.env` ao lado do executável; ele já é lido dessa pasta.

O executável precisa de acesso ao servidor PostgreSQL. O PostgreSQL não é embutido no executável.
