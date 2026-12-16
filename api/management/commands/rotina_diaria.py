"""
Rotina diária do backend (AD-048): apaga as contas cuja exclusão definitiva
venceu (LGPD-10, LGPD-12).

O workflow agendado do GitHub chama `POST /api/rotina-diaria/`, que roda o
mesmo código; este comando serve para rodar à mão no Render Shell. A saída
traz só as contagens, sem identificar ninguém (LGPD-21).
"""
from django.core.management.base import BaseCommand

from api.exclusao import excluir_contas_vencidas
from api.winback import enviar_emails_winback_trial
from transactions.recorrencias import materializar_recorrencias


class Command(BaseCommand):
    help = 'Roda a rotina diária: exclusões definitivas, win-back e geração de recorrentes.'

    def handle(self, *args, **options):
        excluidas, falhas = excluir_contas_vencidas()
        winback_enviados, winback_falhas = enviar_emails_winback_trial()
        recorrentes_geradas, recorrentes_falhas = materializar_recorrencias()
        self.stdout.write(
            f'Contas excluídas: {excluidas}. Falhas: {falhas}. '
            f'Win-back enviados: {winback_enviados}. Win-back falhas: {winback_falhas}. '
            f'Recorrentes geradas: {recorrentes_geradas}. Recorrentes falhas: {recorrentes_falhas}.'
        )
