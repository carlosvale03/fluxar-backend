import uuid

from django.conf import settings
from django.db import models


class RegistroDeImportacao(models.Model):
    """Registro de cada importação concluída (cota mensal, histórico e desfazer)."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='registros_importacao',
    )
    tipo = models.CharField(max_length=20)
    batch_id = models.UUIDField(null=True, blank=True, unique=True, db_index=True)
    nome_arquivo = models.CharField(max_length=255, blank=True, default='')
    total_importado = models.PositiveIntegerField(default=0)
    contas_criadas = models.JSONField(default=list, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)
    desfeita_em = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        indexes = [models.Index(fields=['user', 'criado_em'])]

    def __str__(self):
        return f"{self.tipo} ({self.user_id})"
