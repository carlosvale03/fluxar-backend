"""
Executor da suíte de testes (`TEST_RUNNER`).

Com o bloqueio dos termos (LGPD-29), um usuário sem o aceite da versão
vigente recebe 403 em quase todas as rotas. Nos testes, todo usuário criado
por `User.objects.create_user` já nasce com o aceite da versão vigente, como
um usuário que aceitou os termos no cadastro; os testes do bloqueio criam o
usuário sem o aceite passando `versao_dos_termos_aceita=None`.
"""
from django.test.runner import DiscoverRunner, ParallelTestSuite, _init_worker as django_init_worker
from django.test.utils import override_settings

from api.models import UserManager
from core import termos

_create_user_original = None
_override_de_testes = None


def _aplicar_ambiente_de_testes():
    """
    Aplica o aceite padrão dos termos e configurações rápidas de teste
    (hasher MD5 e cache em memória) de modo idempotente no processo principal
    e nos workers paralelos.
    """
    global _create_user_original, _override_de_testes

    if _create_user_original is None:
        _create_user_original = UserManager.create_user
        original = _create_user_original

        def create_user_com_aceite(manager, email, password=None, **extra_fields):
            extra_fields.setdefault('versao_dos_termos_aceita', termos.VERSAO_VIGENTE)
            return original(manager, email, password, **extra_fields)

        UserManager.create_user = create_user_com_aceite

    if _override_de_testes is None:
        override = override_settings(
            PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
            CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
        )
        override.enable()
        _override_de_testes = override


def _init_worker_fluxar(*args, **kwargs):
    django_init_worker(*args, **kwargs)
    _aplicar_ambiente_de_testes()


class SuiteParalelaDeTestes(ParallelTestSuite):
    # Atribuição direta da função (sem staticmethod) porque ParallelTestSuite
    # acessa `self.init_worker.__func__` ao inicializar o Pool.
    init_worker = _init_worker_fluxar


class ExecutorDeTestes(DiscoverRunner):
    parallel_test_suite = SuiteParalelaDeTestes

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        _aplicar_ambiente_de_testes()

    def teardown_test_environment(self, **kwargs):
        global _create_user_original, _override_de_testes
        if _create_user_original is not None:
            UserManager.create_user = _create_user_original
            _create_user_original = None
        if _override_de_testes is not None:
            _override_de_testes.disable()
            _override_de_testes = None
        super().teardown_test_environment(**kwargs)
