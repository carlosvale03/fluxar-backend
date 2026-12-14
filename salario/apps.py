from django.apps import AppConfig


class SalarioConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'salario'

    def ready(self):
        from . import signals  # noqa: F401
