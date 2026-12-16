"""
Envio diário de e-mail de resgate (win-back) com +16 dias grátis após o fim
do trial inicial de 14 dias (total de 30 dias sem cartão).
"""
from datetime import timedelta
import logging

from django.db import transaction
from django.utils import timezone

from .models import TrialExtensaoToken, User
from .utils.email_service import send_trial_winback_email

logger = logging.getLogger(__name__)

JANELA_MINIMA_APOS_FIM = timedelta(days=1)
JANELA_MAXIMA_APOS_FIM = timedelta(days=30)
VALIDADE_TOKEN_EXTENSAO = timedelta(days=7)


def usuarios_elegiveis_winback(agora=None):
    """Contas verificadas no plano Comum cujo trial venceu entre 1 e 30 dias atrás."""
    agora = agora or timezone.now()
    return User.objects.filter(
        is_active=True,
        email_verified=True,
        plan='COMMON',
        exclusao_pedida_em__isnull=True,
        trial_ends_at__isnull=False,
        trial_ends_at__lte=agora - JANELA_MINIMA_APOS_FIM,
        trial_ends_at__gte=agora - JANELA_MAXIMA_APOS_FIM,
        trial_winback_email_enviado_em__isnull=True,
        trial_extensao_usada_em__isnull=True,
    ).order_by('trial_ends_at')


def enviar_emails_winback_trial(agora=None):
    """
    Envia, no máximo uma vez por conta elegível, o convite com token de uso único
    para estender o teste por +16 dias. Devolve `(enviados, falhas)`.
    """
    agora = agora or timezone.now()
    elegiveis = list(usuarios_elegiveis_winback(agora).values_list('pk', flat=True))
    enviados = falhas = 0

    for usuario_id in elegiveis:
        try:
            with transaction.atomic():
                usuario = User.objects.select_for_update().filter(
                    pk=usuario_id,
                    is_active=True,
                    email_verified=True,
                    plan='COMMON',
                    exclusao_pedida_em__isnull=True,
                    trial_winback_email_enviado_em__isnull=True,
                    trial_extensao_usada_em__isnull=True,
                ).first()
                if usuario is None:
                    continue
                token = TrialExtensaoToken.objects.create(
                    user=usuario,
                    expires_at=agora + VALIDADE_TOKEN_EXTENSAO,
                )
                ok = send_trial_winback_email(usuario, token)
                if ok:
                    usuario.trial_winback_email_enviado_em = agora
                    usuario.save(update_fields=['trial_winback_email_enviado_em'])
                    enviados += 1
                else:
                    token.delete()
                    falhas += 1
        except Exception as erro:
            logger.error("Falha ao enviar win-back usuario=%s (%s).", usuario_id, type(erro).__name__)
            falhas += 1

    return enviados, falhas
