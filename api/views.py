from rest_framework import exceptions, generics, serializers, status, permissions, filters
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView
from django.contrib.auth import get_user_model
from django.contrib.auth.models import update_last_login
from django.shortcuts import get_object_or_404
from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.http import HttpResponse, JsonResponse
from django.conf import settings as django_settings
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Count
import hmac
import uuid
from .serializers import (
    EMAIL_JA_CADASTRADO,
    UserRegisterSerializer,
    UserProfileSerializer,
    UserAvatarSerializer,
    CustomTokenObtainPairSerializer,
    ChangePasswordSerializer,
    ForgotPasswordSerializer,
    ResetPasswordSerializer,
    AdminUserSerializer,
    SystemLogSerializer,
    AdminResetPasswordSerializer,
    GlobalSettingSerializer,
    AlteracaoDePlanoSerializer,
    conta_do_token_de_cancelamento,
)
from .models import (
    DecisaoDeConsentimento,
    EmailVerificationToken,
    GlobalSetting,
    PasswordResetToken,
    PrecoDePlano,
    RegistroDeExclusao,
    SystemLog,
    TravaDePlano,
    TrialExtensaoToken,
)
from .auditoria import Acoes, registrar
from .exclusao import ExclusaoFalhou, excluir_contas_vencidas, excluir_definitivamente
from .limpeza import LimpezaFalhou, limpar_dados
from .saude import saude
from .winback import enviar_emails_winback_trial
from transactions.recorrencias import materializar_recorrencias
from .cookies import (
    NOME_DO_COOKIE,
    apagar_cookie_de_renovacao,
    gravar_cookie_de_renovacao,
    origem_permitida,
)
from .sessoes import SessaoInvalida, criar_sessao, encerrar, encerrar_outras, encerrar_todas, renovar, sid_do_token
from core.throttles import (
    CadastroIPThrottle,
    EsqueciSenhaEmailThrottle,
    EsqueciSenhaIPThrottle,
    LinkIPThrottle,
    LoginFalhasEmailThrottle,
    LoginIPThrottle,
    ReenvioEmailThrottle,
    ReenvioIPThrottle,
)
from .utils.email_service import (
    _mask_email,
    send_account_deletion_email,
    send_password_reset_email,
    send_verification_email,
)
from core.manutencao import invalidar as invalidar_manutencao, manutencao_ligada
from core.datas import BRASILIA, ler_data
from core.filtros import PAGINACAO, ParametrosConhecidosMixin
from core.permissions import EhAdministrador
from core import termos, travas
from core.pagination import PaginacaoPadrao
from core.uploads import com_nome_aleatorio
import logging

User = get_user_model()
logger = logging.getLogger(__name__)


class SemTransacaoPorRequisicao:
    """
    Deixa a rota fora do ATOMIC_REQUESTS (SALDO-10). Serve às rotas com limite
    de tentativas: os contadores moram no cache do banco, e o rollback de uma
    tentativa recusada apagaria a contagem (AUTH-31 a AUTH-35).
    """

    @method_decorator(transaction.non_atomic_requests)
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)

    def handle_exception(self, exc):
        # Ao tratar o erro, o DRF marca para rollback o bloco atomic mais
        # interno; este bloco vazio recebe a marca, e nada do que a rota já
        # gravou, como os contadores, é desfeito
        with transaction.atomic():
            return super().handle_exception(exc)

# --- Auth Views ---

class RegisterView(SemTransacaoPorRequisicao, generics.CreateAPIView):
    """
    Endpoint para cadastro de novos usuários.
    Cria usuário e envia e-mail de verificação.
    """
    queryset = User.objects.all()
    permission_classes = (permissions.AllowAny,)
    # Rota pública: um token vencido ou malformado não gera 401 (AUTH-40)
    authentication_classes = ()
    throttle_classes = (CadastroIPThrottle,)
    serializer_class = UserRegisterSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # A conta nasce pendente: email_verified=False e is_active=True (AD-035)
        try:
            with transaction.atomic():
                user = serializer.save()
                token = EmailVerificationToken.objects.create(
                    user=user,
                    expires_at=timezone.now() + timedelta(hours=24)
                )
        except IntegrityError:
            # Outro cadastro gravou o mesmo e-mail depois da validação (AUTH-06)
            return Response({"email": [EMAIL_JA_CADASTRADO]}, status=status.HTTP_400_BAD_REQUEST)

        # Envio na própria requisição; a falha não desfaz o cadastro (AD-011)
        email_sent = send_verification_email(user, token)
        if email_sent:
            message = "Conta criada. Enviamos um link de verificação para o seu e-mail."
        else:
            message = (
                'Conta criada, mas não conseguimos enviar o e-mail de verificação. '
                'Use "Reenviar e-mail".'
            )
        return Response({"message": message, "email_sent": email_sent}, status=status.HTTP_201_CREATED)

class CustomLoginView(SemTransacaoPorRequisicao, TokenObtainPairView):
    """
    Login customizado que retorna JWT com dados extras do usuário no payload.
    """
    permission_classes = (permissions.AllowAny,)
    # Rota pública: um token vencido ou malformado não gera 401 (AUTH-40)
    authentication_classes = ()
    throttle_classes = (LoginIPThrottle, LoginFalhasEmailThrottle)
    serializer_class = CustomTokenObtainPairSerializer

    def post(self, request, *args, **kwargs):
        # O acesso fica no corpo e a renovação só no cookie httpOnly (SESSAO-01)
        response = super().post(request, *args, **kwargs)
        gravar_cookie_de_renovacao(response, response.data.pop('refresh'))
        return response

class CancelarExclusaoView(APIView):
    """
    Cancela a exclusão marcada com o token que o login devolveu, reativa a
    conta com todos os dados e abre a sessão como o login: o acesso no corpo
    e a renovação no cookie httpOnly (LGPD-08, SESSAO-01).
    """
    permission_classes = (permissions.AllowAny,)
    # Rota pública: quem vale é o token de cancelamento (AUTH-40)
    authentication_classes = ()

    TOKEN_INVALIDO = {
        "detail": "O prazo para cancelar a exclusão por aqui terminou. Entre de novo.",
        "code": "invalid_cancel_token",
    }

    def post(self, request):
        user = conta_do_token_de_cancelamento(request.data.get('cancel_token'))
        if user is None:
            return Response(self.TOKEN_INVALIDO, status=status.HTTP_400_BAD_REQUEST)

        user.is_active = True
        user.exclusao_pedida_em = None
        user.exclusao_agendada_para = None
        user.save(update_fields=['is_active', 'exclusao_pedida_em', 'exclusao_agendada_para'])

        access, refresh = criar_sessao(user)
        update_last_login(None, user)
        response = Response({"access": access}, status=status.HTTP_200_OK)
        gravar_cookie_de_renovacao(response, refresh)
        return response

ORIGEM_RECUSADA = {"detail": "Origem não permitida.", "code": "origin_not_allowed"}
SESSAO_EXPIRADA = {"detail": "Sessão expirada. Entre de novo.", "code": "session_expired"}

class RenovarSessaoView(APIView):
    """
    Renova a sessão pelo cookie, com rotação do token de renovação
    (SESSAO-04, SESSAO-08 e SESSAO-09).
    """
    permission_classes = (permissions.AllowAny,)
    # O token de acesso pode estar vencido; quem vale aqui é o cookie
    authentication_classes = ()

    def post(self, request):
        if not origem_permitida(request):
            return Response(ORIGEM_RECUSADA, status=status.HTTP_403_FORBIDDEN)
        try:
            access, refresh = renovar(request.COOKIES.get(NOME_DO_COOKIE))
        except SessaoInvalida:
            response = Response(SESSAO_EXPIRADA, status=status.HTTP_401_UNAUTHORIZED)
            apagar_cookie_de_renovacao(response)
            return response
        response = Response({"access": access}, status=status.HTTP_200_OK)
        gravar_cookie_de_renovacao(response, refresh)
        return response

class LogoutView(APIView):
    """
    Encerra a sessão do cookie e apaga o cookie (SESSAO-04 e SESSAO-13).
    Responde 204 também sem cookie, para o logout ser idempotente.
    """
    permission_classes = (permissions.AllowAny,)
    # O token de acesso pode estar vencido; quem vale aqui é o cookie
    authentication_classes = ()

    def post(self, request):
        if not origem_permitida(request):
            return Response(ORIGEM_RECUSADA, status=status.HTTP_403_FORBIDDEN)
        sid = sid_do_token(request.COOKIES.get(NOME_DO_COOKIE))
        if sid:
            encerrar(sid)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        apagar_cookie_de_renovacao(response)
        return response

class VerifyEmailView(ParametrosConhecidosMixin, SemTransacaoPorRequisicao, APIView):
    """
    Verifica o e-mail do usuário através do token recebido.
    """
    permission_classes = (permissions.AllowAny,)
    # Rota pública: um token vencido ou malformado não gera 401 (AUTH-40)
    authentication_classes = ()
    throttle_classes = (LinkIPThrottle,)
    # O link de verificação traz o token (CONTRATO-14)
    parametros_permitidos = frozenset({'token'})

    @staticmethod
    def _token_valido(token_str):
        """
        Devolve o token só se ele existir, não tiver sido usado, não tiver
        vencido e for o mais recente do usuário (AUTH-09).
        """
        if not token_str:
            return None
        try:
            uuid.UUID(str(token_str))
        except ValueError:
            return None
        token = EmailVerificationToken.objects.filter(token=token_str).select_related('user').first()
        if token is None or not token.is_valid():
            return None
        mais_recente = (
            EmailVerificationToken.objects.filter(user=token.user).order_by('-created_at', '-pk').first()
        )
        if mais_recente.pk != token.pk:
            return None
        return token

    def get(self, request):
        token = self._token_valido(request.query_params.get('token'))
        if token is None:
            return Response(
                {"detail": "Link inválido ou expirado.", "code": "invalid_link"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Confirma o e-mail sem mexer em is_active: uma conta desativada pelo
        # administrador continua desativada (AD-035)
        # O link vale uma vez só, mesmo com duas aberturas simultâneas
        if not EmailVerificationToken.objects.filter(pk=token.pk, used=False).update(used=True):
            return Response(
                {"detail": "Link inválido ou expirado.", "code": "invalid_link"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = token.user
        user.email_verified = True
        user.save(update_fields=['email_verified'])

        # Registra a ação no log
        SystemLog.objects.create(
            user=user,
            action="EMAIL_VERIFIED",
            description=f"E-mail verificado com sucesso via token.",
            admin_name="Sistema"
        )

        if not user.is_active:
            # SPEC_DEVIATION: a spec não define a verificação de uma conta desativada.
            # Reason: devolver tokens daria sessão a uma conta que o administrador
            # desativou; a resposta usa a mesma mensagem do login (AUTH-16).
            return Response(
                {"detail": "Esta conta está desativada.", "code": "account_disabled"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Abre a sessão para o login automático: o acesso no corpo e a
        # renovação só no cookie httpOnly (SESSAO-01)
        access, refresh = criar_sessao(user)
        response = Response({
            "message": "E-mail verificado com sucesso! Sua conta está ativa.",
            "access": access,
        }, status=status.HTTP_200_OK)
        gravar_cookie_de_renovacao(response, refresh)
        return response

class ResendVerificationView(SemTransacaoPorRequisicao, APIView):
    """
    Envia um novo link de verificação para uma conta pendente.
    A resposta é sempre a mesma, exista ou não a conta (AUTH-11).
    """
    permission_classes = (permissions.AllowAny,)
    # Rota pública: um token vencido ou malformado não gera 401 (AUTH-40)
    authentication_classes = ()
    throttle_classes = (ReenvioIPThrottle, ReenvioEmailThrottle)

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            user = User.objects.get_by_natural_key(serializer.validated_data['email'])
        except User.DoesNotExist:
            user = None

        # Pendente é e-mail não verificado numa conta ativa (AD-035)
        if user is not None and user.is_active and not user.email_verified:
            with transaction.atomic():
                EmailVerificationToken.objects.filter(user=user, used=False).update(used=True)
                token = EmailVerificationToken.objects.create(
                    user=user,
                    expires_at=timezone.now() + timedelta(hours=24)
                )
            # A falha no envio fica no log do serviço de e-mail; a resposta não muda
            send_verification_email(user, token)

        return Response(
            {"message": "Se houver uma conta aguardando verificação com este e-mail, enviamos um novo link."},
            status=status.HTTP_200_OK,
        )

class ForgotPasswordView(SemTransacaoPorRequisicao, APIView):
    """
    Envia um link de redefinição de senha. A resposta é sempre a mesma,
    exista ou não a conta, e mesmo quando o envio falha (AUTH-18, AUTH-27).
    """
    permission_classes = (permissions.AllowAny,)
    # Rota pública: um token vencido ou malformado não gera 401 (AUTH-40)
    authentication_classes = ()
    throttle_classes = (EsqueciSenhaIPThrottle, EsqueciSenhaEmailThrottle)

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            user = User.objects.get_by_natural_key(serializer.validated_data['email'])
        except User.DoesNotExist:
            user = None

        # Vale também para a conta desativada; a redefinição não a reativa (AUTH-20)
        if user is not None:
            with transaction.atomic():
                PasswordResetToken.objects.filter(user=user, used=False).update(used=True)
                token = PasswordResetToken.objects.create(
                    user=user,
                    expires_at=timezone.now() + timedelta(hours=1)
                )
            # Envio na própria requisição (AD-011)
            if not send_password_reset_email(user, token):
                logger.warning(
                    "Redefinição de senha não enviada destinatario=%s", _mask_email(user.email),
                )

        return Response(
            {"message": "Se o e-mail estiver cadastrado, enviamos um link para redefinir a senha."},
            status=status.HTTP_200_OK,
        )

class ResetPasswordView(SemTransacaoPorRequisicao, APIView):
    """
    Redefine a senha com um link de redefinição válido (AUTH-20 a AUTH-22).
    """
    permission_classes = (permissions.AllowAny,)
    # Rota pública: um token vencido ou malformado não gera 401 (AUTH-40)
    authentication_classes = ()
    throttle_classes = (LinkIPThrottle,)

    LINK_INVALIDO = {"detail": "Link inválido ou expirado.", "code": "invalid_link"}

    @staticmethod
    def _token_valido(token_str):
        """Devolve o token só se ele existir, não tiver sido usado e não tiver vencido."""
        try:
            valor = uuid.UUID(str(token_str))
        except ValueError:
            return None
        token = PasswordResetToken.objects.filter(token=valor).select_related('user').first()
        if token is None or not token.is_valid():
            return None
        return token

    def post(self, request):
        token = self._token_valido(request.data.get('token'))
        if token is None:
            return Response(self.LINK_INVALIDO, status=status.HTTP_400_BAD_REQUEST)

        user = token.user
        serializer = ResetPasswordSerializer(data=request.data, context={'user': user})
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            # Marca o uso só se ninguém o marcou antes, para o link valer uma vez
            if not PasswordResetToken.objects.filter(pk=token.pk, used=False).update(used=True):
                return Response(self.LINK_INVALIDO, status=status.HTTP_400_BAD_REQUEST)
            user.set_password(serializer.validated_data['new_password'])
            # Confirma o e-mail sem mexer em is_active: a conta desativada
            # continua desativada (AUTH-20, AD-035)
            user.email_verified = True
            user.save(update_fields=['password', 'email_verified'])
            # A senha nova derruba todas as sessões abertas (SESSAO-16)
            encerrar_todas(user)

        return Response({"message": "Senha redefinida com sucesso."}, status=status.HTTP_200_OK)

class MeView(ParametrosConhecidosMixin, APIView):
    """
    Gerencia o perfil do usuário logado.
    GET: Retorna dados do usuário.
    PUT: Atualiza dados permitidos (nome, avatar).
    """
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        # Com o acesso do usuário aos recursos e limites do plano (PERM-17)
        serializer = UserProfileSerializer(request.user, context={'request': request, 'com_acesso': True})
        return Response(serializer.data)

    def put(self, request):
        user = request.user
        serializer = UserProfileSerializer(
            user, data=request.data, partial=True, context={'request': request, 'com_acesso': True},
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    def patch(self, request):
        return self.put(request)

class PlansView(ParametrosConhecidosMixin, APIView):
    """
    Página de planos (PERM-27): o que cada plano libera, pela configuração
    atual, e o plano do usuário. Exige login, mas não exige ser admin.
    """
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        config = travas.configuracao()
        return Response({
            "plan": request.user.plan,
            "catalog": travas.catalogo_com_valores(config),
            "prices": travas.precos_na_api(config),
        })


class PlansDowngradeStatusView(APIView):
    """Retorna se o usuário precisa adequar contas/categorias após o trial."""
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        return Response(travas.adequacao_necessaria(request.user))


class PlansAdequarView(APIView):
    """
    Adequação pós-trial no plano COMMON: mantém até 1 WALLET + 1 CHECKING
    escolhidas pelo usuário, desativa o restante e desativa categorias customizadas.
    """
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        from accounts.models import Account
        from transactions.models import Category

        keep_ids = request.data.get('keep_account_ids', [])
        if not isinstance(keep_ids, list) or not all(isinstance(i, (str, int)) and not isinstance(i, bool) for i in keep_ids):
            return Response(
                {'keep_account_ids': ['Informe uma lista válida de IDs de contas.']},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            # Trava o usuário para evitar race condition com criação simultânea de conta
            get_user_model().objects.select_for_update().filter(pk=request.user.pk).exists()
            status_atual = travas.adequacao_necessaria(request.user)
            if not status_atual['required']:
                return Response({
                    'detail': 'Nenhuma adequação pendente.',
                    'downgrade_required': False,
                    'deactivated_accounts': 0,
                    'deactivated_categories': 0,
                })

            contas_elegiveis = travas.contas_ativas_do_plano(request.user)
            elegiveis_por_id = {str(c.id): c for c in contas_elegiveis}
            keep_set = {str(i) for i in keep_ids}
            if not keep_set.issubset(elegiveis_por_id.keys()):
                return Response(
                    {'keep_account_ids': ['Uma ou mais contas informadas não pertencem à sua conta ativa.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            mantidas = [elegiveis_por_id[cid] for cid in keep_set]
            wallets = sum(1 for c in mantidas if c.type == 'WALLET')
            checkings = sum(1 for c in mantidas if c.type == 'CHECKING')
            outros = [c for c in mantidas if c.type not in ('WALLET', 'CHECKING')]
            if outros or wallets > 1 or checkings > 1:
                return Response(
                    {'keep_account_ids': ['No plano Comum você pode manter no máximo 1 Carteira e 1 Conta Corrente.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            desativar_ids = [c.id for c in contas_elegiveis if str(c.id) not in keep_set]
            deactivated_accounts = 0
            if desativar_ids:
                deactivated_accounts = Account.objects.filter(
                    user=request.user, id__in=desativar_ids, is_active=True
                ).update(is_active=False)

            deactivated_categories = 0
            if not travas.acesso(request.user).recurso_liberado('categorias_customizadas'):
                deactivated_categories = Category.objects.filter(
                    user=request.user, is_active=True, is_default=False
                ).update(is_active=False)

        return Response({
            'detail': 'Adequação concluída com sucesso.',
            'downgrade_required': False,
            'deactivated_accounts': deactivated_accounts,
            'deactivated_categories': deactivated_categories,
        })


class PlansEstenderTrialView(SemTransacaoPorRequisicao, APIView):
    """
    Valida e ativa o convite de win-back enviado por e-mail (+16 dias grátis
    do plano Premium, totalizando 30 dias sem cartão).
    """
    permission_classes = (permissions.AllowAny,)
    authentication_classes = ()
    throttle_classes = (LinkIPThrottle,)

    TOKEN_INVALIDO = 'Link inválido, expirado ou já utilizado.'
    DIAS_EXTENSAO = 16

    def _buscar_token_valido(self, valor):
        try:
            chave = uuid.UUID(str(valor).strip())
        except (ValueError, AttributeError):
            return None
        registro = TrialExtensaoToken.objects.select_related('user').filter(token=chave).first()
        if registro is None or not registro.is_valid():
            return None
        usuario = registro.user
        if not usuario.is_active or usuario.plan != 'COMMON' or usuario.trial_extensao_usada_em is not None:
            return None
        return registro

    def get(self, request):
        token = request.query_params.get('token', '')
        registro = self._buscar_token_valido(token)
        if registro is None:
            return Response({'valid': False, 'detail': self.TOKEN_INVALIDO}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'valid': True, 'days': self.DIAS_EXTENSAO})

    def post(self, request):
        token = request.data.get('token', '') if hasattr(request.data, 'get') else ''
        try:
            chave = uuid.UUID(str(token).strip())
        except (ValueError, AttributeError):
            return Response({'detail': self.TOKEN_INVALIDO}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            registro = TrialExtensaoToken.objects.select_for_update().filter(token=chave).first()
            if registro is None or not registro.is_valid():
                return Response({'detail': self.TOKEN_INVALIDO}, status=status.HTTP_400_BAD_REQUEST)
            usuario = User.objects.select_for_update().get(pk=registro.user_id)
            if not usuario.is_active or usuario.plan != 'COMMON' or usuario.trial_extensao_usada_em is not None:
                return Response({'detail': self.TOKEN_INVALIDO}, status=status.HTTP_400_BAD_REQUEST)

            agora = timezone.now()
            base = usuario.trial_ends_at if usuario.trial_ends_at and usuario.trial_ends_at > agora else agora
            usuario.trial_ends_at = base + timedelta(days=self.DIAS_EXTENSAO)
            usuario.trial_extensao_usada_em = agora
            usuario.save(update_fields=['trial_ends_at', 'trial_extensao_usada_em'])

            registro.used = True
            registro.save(update_fields=['used'])

            registrar(
                None,
                Acoes.EXTEND_TRIAL,
                usuario=usuario,
                antes='TRIAL_EXPIRED',
                depois='TRIAL_EXTENDED_16D',
                descricao=f'Extensão de trial (+{self.DIAS_EXTENSAO} dias) ativada via convite por e-mail.',
            )

        return Response({
            'activated': True,
            'days': self.DIAS_EXTENSAO,
            'trial_ends_at': _data_na_api(usuario.trial_ends_at),
        })

class UserAvatarView(APIView):
    """
    Endpoint para upload de avatar do usuário.
    POST: Recebe arquivo multipart e salva no perfil.
    """
    permission_classes = (permissions.IsAuthenticated,)
    
    def post(self, request):
        user = request.user
        
        # Compatibilidade com frontend que envia key='file'
        if 'file' in request.FILES and 'avatar' not in request.FILES:
            # Cria um novo dict apenas com o arquivo mapeado, evitando copy() do QueryDict
            # que pode falhar com deepcopy em arquivos abertos
            data = {'avatar': request.FILES['file']}
        else:
            data = request.data
        # Vai ao Cloudinary com nome aleatório, sem o nome original (LGPD-20)
        com_nome_aleatorio(data.get('avatar'))

        serializer = UserAvatarSerializer(user, data=data)
        
        if serializer.is_valid():
            serializer.save()
            user.refresh_from_db() # Garante que temos o estado atualizado do banco/arquivo
            
            if user.avatar:
                # Retorna URL pública
                avatar_url = request.build_absolute_uri(user.avatar.url)
                return Response({"avatar_url": avatar_url}, status=status.HTTP_200_OK)
            else:
                # Erro no formato do DRF, em português (CONTRATO-29)
                raise exceptions.APIException('Não foi possível salvar o arquivo.')
            
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

class ChangePasswordView(APIView):
    """
    Permite que usuário logado altere sua senha.
    Exige a senha atual para segurança.
    """
    permission_classes = (permissions.IsAuthenticated,)

    def put(self, request):
        user = request.user
        serializer = ChangePasswordSerializer(data=request.data)

        if serializer.is_valid():
            # Verifica se a senha atual está correta
            if not user.check_password(serializer.data.get("current_password")):
                return Response({"current_password": ["Senha incorreta."]}, status=status.HTTP_400_BAD_REQUEST)

            # Define a nova senha e salva
            user.set_password(serializer.data.get("new_password"))
            user.save()
            # Derruba as outras sessões e mantém a atual (SESSAO-15)
            encerrar_outras(user, request.auth.get('sid'))
            return Response({"message": "Senha atualizada com sucesso."}, status=status.HTTP_200_OK)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

PRAZO_PARA_DESISTIR = timedelta(days=30)
SENHA_OBRIGATORIA = "Este campo é obrigatório."


def _data_na_api(valor):
    """Data e hora no mesmo formato ISO dos serializers."""
    return serializers.DateTimeField().to_representation(valor)


class PedidoDeExclusaoView(APIView):
    """
    O usuário pede a exclusão da própria conta, confirmando a senha atual
    (LGPD-03 a LGPD-06, LGPD-09, AD-018).

    A conta é desativada na hora, perde todas as sessões e fica marcada para
    a exclusão definitiva 30 dias depois. O e-mail com a data sai na própria
    requisição, e a falha no envio não desfaz o pedido (AD-011).
    """
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        user = request.user
        senha = request.data.get('password')
        if not isinstance(senha, str) or not senha:
            return Response({"password": [SENHA_OBRIGATORIA]}, status=status.HTTP_400_BAD_REQUEST)
        if not user.check_password(senha):
            return Response({"password": ["Senha incorreta."]}, status=status.HTTP_400_BAD_REQUEST)
        # O último administrador ativo não sai (LGPD-09)
        garantir_admin_restante([user])

        agora = timezone.now()
        user.is_active = False
        user.exclusao_pedida_em = agora
        user.exclusao_agendada_para = agora + PRAZO_PARA_DESISTIR
        user.save(update_fields=['is_active', 'exclusao_pedida_em', 'exclusao_agendada_para'])
        # Desconecta todos os aparelhos (LGPD-05, SESSAO-17)
        encerrar_todas(user)

        email_sent = send_account_deletion_email(user, user.exclusao_agendada_para)
        if not email_sent:
            logger.warning("Aviso de exclusão não enviado destinatario=%s", _mask_email(user.email))

        return Response({
            "deletion_scheduled_for": _data_na_api(user.exclusao_agendada_para),
            "email_sent": email_sent,
        }, status=status.HTTP_200_OK)

class ExportarMeusDadosView(ParametrosConhecidosMixin, APIView):
    """
    Download dos dados financeiros do usuário em XLSX, antes de pedir a
    exclusão da conta (LGPD-02). Liberado em todos os planos: fica fora da
    trava `exportacao_xlsx`, que vale só para a exportação de transações
    (AD-018, AD-044).
    """
    permission_classes = (permissions.IsAuthenticated,)

    def get(self, request):
        from data_exchange.services import ExportService

        buffer = ExportService.generate_dados_da_conta(request.user)
        response = HttpResponse(
            buffer, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = 'attachment; filename="meus_dados_fluxar.xlsx"'
        return response

# --- Admin Views ---

ULTIMO_ADMIN = "O sistema precisa ter pelo menos um administrador ativo."
PROPRIA_CONTA = (
    "Você não pode remover o próprio acesso de administrador nem arquivar ou excluir "
    "a própria conta pelo painel."
)


class AcaoDeAdminRecusada(exceptions.APIException):
    """HTTP 400 com `detail` e `code` (PERM-05, PERM-06)."""
    status_code = status.HTTP_400_BAD_REQUEST


SENHA_DO_ADMIN_INCORRETA = "Senha do administrador incorreta."


class SenhaDoAdminIncorreta(exceptions.APIException):
    """HTTP 403 com a mensagem no campo `admin_password` (ADMIN-18)."""
    status_code = status.HTTP_403_FORBIDDEN

    def __init__(self):
        super().__init__({"admin_password": [SENHA_DO_ADMIN_INCORRETA]})


def conferir_senha_do_admin(request):
    """
    As ações sensíveis exigem a senha do administrador (ADMIN-17): excluir,
    arquivar, limpar os dados, redefinir a senha, mudar o papel e desativar.
    Sem a senha, ou com a senha errada, recusa com 403 (ADMIN-18).
    """
    senha = request.data.get('admin_password')
    if not isinstance(senha, str) or not senha or not request.user.check_password(senha):
        raise SenhaDoAdminIncorreta()


def garantir_admin_restante(afetados):
    """
    Recusa com 400 quando tirar o papel, arquivar ou excluir os usuários
    `afetados` deixaria o sistema sem nenhum administrador ativo (PERM-05).

    Trava os administradores ativos até o fim da requisição, para duas
    mudanças simultâneas não rebaixarem os dois últimos.
    """
    ids = {u.pk for u in afetados if u.role == 'ADMIN' and u.is_active}
    if not ids:
        return
    ativos = set(
        User.objects.select_for_update().filter(role='ADMIN', is_active=True).values_list('pk', flat=True)
    )
    if not ativos - ids:
        raise AcaoDeAdminRecusada(ULTIMO_ADMIN, code='last_admin')


def recusar_a_propria_conta(request, afetados):
    """
    O administrador não tira o próprio papel nem arquiva ou exclui a própria
    conta pelo painel (PERM-06). Conferido depois de `garantir_admin_restante`,
    porque o último administrador só é afetado por uma ação sobre si mesmo.
    """
    if any(u.pk == request.user.pk for u in afetados):
        raise AcaoDeAdminRecusada(PROPRIA_CONTA, code='own_account')


def recusar_remocao_de_admin(request, afetados):
    """As duas regras da remoção de um administrador, na ordem (PERM-05, PERM-06)."""
    garantir_admin_restante(afetados)
    recusar_a_propria_conta(request, afetados)

EXCLUSAO_FALHOU = {
    "detail": "Não foi possível concluir a exclusão agora. Nada foi apagado; tente de novo mais tarde.",
    "code": "deletion_failed",
}


def excluir_pelo_admin(request, usuario, chave="detail"):
    """
    Exclusão definitiva pelo painel, inclusive de conta com exclusão já
    pendente (LGPD-13). Com o Cloudinary falhando, nada é apagado (LGPD-12).

    O `DELETE_ACCOUNT` é gravado antes, para a exclusão mantê-lo só com o id
    interno do usuário (ADMIN-08, ADMIN-11); se a exclusão falhar, ele sai.
    """
    log = registrar(request.user, Acoes.DELETE_ACCOUNT, usuario, descricao="Conta excluída pelo administrador.")
    try:
        excluir_definitivamente(usuario, RegistroDeExclusao.ADMIN)
    except ExclusaoFalhou:
        log.delete()
        return Response(EXCLUSAO_FALHOU, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response({chave: "Usuário excluído permanentemente."}, status=status.HTTP_200_OK)


# Cada campo que o painel muda vira um registro próprio no log (ADMIN-08, AD-049)
CAMPOS_AUDITADOS = (
    ('plan', Acoes.CHANGE_PLAN),
    ('role', Acoes.CHANGE_ROLE),
    ('is_active', Acoes.CHANGE_STATUS),
)


def _descricao_da_mudanca(campo, depois):
    if campo == 'plan':
        return "Plano alterado pelo administrador."
    if campo == 'role':
        return "Papel alterado pelo administrador."
    return "Conta reativada pelo administrador." if depois else "Conta desativada pelo administrador."


def registrar_mudancas(request, antes, depois):
    """Um registro por campo auditado que mudou; campo sem mudança não gera registro."""
    for campo, acao in CAMPOS_AUDITADOS:
        valor_antes, valor_depois = getattr(antes, campo), getattr(depois, campo)
        if valor_antes != valor_depois:
            registrar(
                request.user, acao, depois, antes=valor_antes, depois=valor_depois,
                descricao=_descricao_da_mudanca(campo, valor_depois),
            )


class AdminUserListView(ParametrosConhecidosMixin, generics.ListAPIView):
    """
    Lista todos os usuários cadastrados na plataforma.
    Acesso: só administradores, pelo papel (PERM-02).
    """
    queryset = User.objects.all().order_by('-created_at')
    permission_classes = (EhAdministrador,)
    serializer_class = AdminUserSerializer
    # Lista paginada (CONTRATO-02, AD-021)
    pagination_class = PaginacaoPadrao
    # Parâmetros conhecidos da lista (CONTRATO-14)
    parametros_permitidos = PAGINACAO | {'search', 'show_archived', 'role', 'plan'}
    filter_backends = [filters.SearchFilter]
    search_fields = ['name', 'email']

    def get_queryset(self):
        queryset = User.objects.all().order_by('-created_at')
        show_archived = self.request.query_params.get('show_archived') == 'true'
        role = self.request.query_params.get('role')
        plan = self.request.query_params.get('plan')
        
        if show_archived:
            queryset = queryset.filter(is_active=False)
        else:
            queryset = queryset.filter(is_active=True)

        if role:
            queryset = queryset.filter(role=role)
        if plan:
            queryset = queryset.filter(plan=plan)
            
        return queryset

    def delete(self, request, *args, **kwargs):
        """Arquivamento em lote, com a senha do administrador (ADMIN-17)"""
        conferir_senha_do_admin(request)
        user_ids = request.data.get('user_ids', [])

        if not user_ids:
            return Response({"detail": "Nenhum usuário selecionado."}, status=status.HTTP_400_BAD_REQUEST)

        # Nem o último administrador ativo nem a própria conta (PERM-05, PERM-06)
        users_to_delete = User.objects.filter(id__in=user_ids)
        recusar_remocao_de_admin(request, users_to_delete)

        alvos = list(users_to_delete)
        users_to_delete.update(is_active=False)
        for user in alvos:
            # A conta arquivada perde as sessões abertas (SESSAO-17)
            encerrar_todas(user)
            if user.is_active:
                registrar(
                    request.user, Acoes.CHANGE_STATUS, user, antes=True, depois=False,
                    descricao="Conta arquivada pelo administrador.",
                )
        return Response({"detail": f"{len(alvos)} usuários arquivados com sucesso."}, status=status.HTTP_200_OK)

class AdminUserDetailView(ParametrosConhecidosMixin, generics.RetrieveUpdateDestroyAPIView):
    """
    Gerencia um usuário específico. Permite ao admin alterar planos, 
    roles ou desativar contas manualmente.
    Acesso: Apenas administradores.
    """
    queryset = User.objects.all()
    permission_classes = (EhAdministrador,)
    serializer_class = AdminUserSerializer

    def update(self, request, *args, **kwargs):
        """
        O painel muda só o plano, o papel e o status (AD-049). Mudar o papel
        ou desativar a conta pede a senha do administrador; mudar só o plano
        e reativar a conta não pedem (ADMIN-17, ADMIN-19).
        """
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        antes = User.objects.get(pk=instance.pk)
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        dados = serializer.validated_data

        muda_o_papel = dados.get('role', instance.role) != instance.role
        desativa = instance.is_active and dados.get('is_active', True) is False
        if muda_o_papel or desativa:
            conferir_senha_do_admin(request)

        self.perform_update(serializer)
        # A conta desativada perde as sessões abertas (SESSAO-17)
        if not instance.is_active:
            encerrar_todas(instance)
        registrar_mudancas(request, antes, instance)
        return Response(serializer.data)

    def destroy(self, request, *args, **kwargs):
        conferir_senha_do_admin(request)
        permanent = request.data.get('permanent') is True

            
        instance = self.get_object()
        # Nem o último administrador ativo nem a própria conta (PERM-05, PERM-06)
        recusar_remocao_de_admin(request, [instance])

        if permanent:
            # O mesmo caminho da rotina diária, na hora (LGPD-13)
            return excluir_pelo_admin(request, instance)
        else:
            estava_ativa = instance.is_active
            instance.is_active = False
            instance.save()
            # A conta arquivada perde as sessões abertas; na exclusão, elas
            # são apagadas em cascata com a conta (SESSAO-17)
            encerrar_todas(instance)

            if estava_ativa:
                registrar(
                    request.user, Acoes.CHANGE_STATUS, instance, antes=True, depois=False,
                    descricao="Conta arquivada pelo administrador.",
                )

            return Response({"detail": "Usuário arquivado com sucesso."}, status=status.HTTP_200_OK)

    def perform_update(self, serializer):
        instance = serializer.instance
        dados = serializer.validated_data
        # Tirar o papel ou desativar a conta de um administrador (PERM-05, PERM-06)
        perde_o_acesso = dados.get('role', instance.role) != 'ADMIN' or not dados.get('is_active', instance.is_active)
        if perde_o_acesso:
            recusar_remocao_de_admin(self.request, [instance])

        serializer.save()

class AdminStatsView(ParametrosConhecidosMixin, APIView):
    """
    Endpoint para fornecer métricas globais da plataforma para o dashboard admin.
    Acesso: Apenas administradores.
    """
    permission_classes = (EhAdministrador,)

    def get(self, request):
        # Todos os cadastros, ativos e arquivados; a porcentagem de planos
        # pagos usa a mesma base (ADMIN-07)
        por_plano = dict(User.objects.order_by().values_list('plan').annotate(total=Count('pk')))
        users_by_plan = {plano: por_plano.get(plano, 0) for plano, _ in User.PLAN_CHOICES}
        total_users = sum(por_plano.values())
        pagos = users_by_plan.get('PREMIUM', 0) + users_by_plan.get('PREMIUM_PLUS', 0)
        porcentagem = (Decimal(pagos) * 100 / total_users) if total_users else Decimal('0')

        # Cadastros recentes para o feed de atividade
        recent_users = [{
            "id": str(u.id),
            "name": u.name,
            "email": u.email,
            "created_at": u.created_at
        } for u in User.objects.order_by('-created_at')[:5]]

        # Sem receita nem conversão até existir cobrança (ADMIN-05); saúde
        # medida na hora (ADMIN-02) e versão do deploy (ADMIN-03, AD-051)
        return Response({
            "total_users": total_users,
            "users_by_plan": users_by_plan,
            "paid_users_percentage": str(porcentagem.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)),
            "recent_users": recent_users,
            "health": saude(),
            "version": django_settings.VERSAO_DO_SISTEMA,
        })

class AdminSystemSettingsView(ParametrosConhecidosMixin, APIView):
    """
    Gerencia configurações globais do sistema (ex: modo manutenção).
    """
    permission_classes = (EhAdministrador,)

    def get(self, request):
        settings = GlobalSetting.objects.all()
        # Retorna como um dicionário para facilitar no front
        data = {s.key: s.value for s in settings}
        return Response(data)

    def post(self, request):
        # Suporta múltiplos formatos: { "key": "k", "value": "v" } ou { "maintenance_mode": true }
        if 'key' in request.data:
            key = request.data.get('key')
            value = request.data.get('value')
            settings_to_update = {key: value}
        else:
            settings_to_update = request.data

        # A liberação para testes muda só pela rota dos planos, que grava o
        # log com os valores antigo e novo (PERM-13)
        if 'testing_unlock' in settings_to_update:
            return Response(
                {"testing_unlock": ["A liberação para testes muda só em /api/admin/plans/."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        for key, value in settings_to_update.items():
            str_value = str(value).lower() if isinstance(value, bool) else str(value)
            self.gravar(request, key, str_value)

        invalidar_manutencao()
        return Response({"message": "Configurações atualizadas com sucesso."})

    def gravar(self, request, key, valor):
        """
        Grava uma configuração e registra no log só quando o valor muda, com
        o antes e o depois (ADMIN-09). A linha fica travada até o fim da
        requisição, para duas mudanças simultâneas gravarem o antes certo.
        """
        setting = GlobalSetting.objects.select_for_update().filter(key=key).first()
        anterior = setting.value if setting is not None else None
        if setting is None:
            GlobalSetting.objects.create(key=key, value=valor)
        elif anterior != valor:
            setting.value = valor
            setting.save(update_fields=['value', 'updated_at'])

        if key == 'maintenance_mode':
            # Sem a linha, a manutenção está desligada (SESSAO-24)
            antes, depois = (anterior or '').lower() == 'true', valor.lower() == 'true'
            if antes != depois:
                texto = {True: 'ligado', False: 'desligado'}
                registrar(
                    request.user, Acoes.UPDATE_MAINTENANCE, antes=antes, depois=depois,
                    descricao=f"Modo manutenção: {texto[antes]} -> {texto[depois]}.",
                )
        elif anterior != valor:
            registrar(
                request.user, Acoes.UPDATE_SETTING, antes=anterior, depois=valor,
                descricao=f"Configuração '{key}' alterada.",
            )

def _texto_da_trava(chave, valor):
    """O valor de uma trava como aparece no log."""
    if travas.CATALOGO[chave].tipo == travas.RECURSO:
        return 'liberado' if valor is not False else 'bloqueado'
    return 'sem limite' if valor is None else str(valor)


class AdminPlansView(ParametrosConhecidosMixin, APIView):
    """
    Configuração das travas dos planos e da liberação para testes
    (PERM-10 a PERM-13, PERM-24).

    GET devolve o catálogo com o valor de cada plano, lido do banco e não do
    cache. PATCH grava uma mudança, registra no log só quando o valor muda e
    chama `travas.invalidar()`, para valer na requisição seguinte; os outros
    processos veem a mudança em até 30 segundos.
    """
    permission_classes = (EhAdministrador,)

    def resposta(self):
        config = travas.ler_configuracao()
        return Response({
            "testing_unlock": config.testing_unlock,
            "catalog": travas.catalogo_com_valores(config),
            "prices": travas.precos_na_api(config),
        })

    def get(self, request):
        return self.resposta()

    def patch(self, request):
        serializer = AlteracaoDePlanoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        dados = serializer.validated_data
        if 'testing_unlock' in dados:
            self.gravar_liberacao(request, dados['testing_unlock'])
        elif 'monthly_price' in dados:
            self.gravar_preco(request, dados)
        else:
            self.gravar_trava(request, dados)
        travas.invalidar()
        return self.resposta()

    def gravar_preco(self, request, dados):
        plano = dados['plan']
        mensal_padrao, anual_padrao = travas.PRECOS_PADRAO[plano]
        registro, _ = PrecoDePlano.objects.get_or_create(
            plano=plano,
            defaults={
                'valor_mensal': mensal_padrao,
                'valor_anual_mensal': anual_padrao,
            },
        )
        registro = PrecoDePlano.objects.select_for_update().get(pk=registro.pk)
        antes_mensal = f'{registro.valor_mensal:.2f}'
        antes_anual = f'{registro.valor_anual_mensal:.2f}'
        depois_mensal = f"{dados['monthly_price']:.2f}"
        depois_anual = f"{dados['annual_monthly_price']:.2f}"
        if (antes_mensal, antes_anual) == (depois_mensal, depois_anual):
            return
        antes = f"R$ {antes_mensal}/mês (anual R$ {antes_anual}/mês)"
        depois = f"R$ {depois_mensal}/mês (anual R$ {depois_anual}/mês)"
        registro.valor_mensal = dados['monthly_price']
        registro.valor_anual_mensal = dados['annual_monthly_price']
        registro.atualizado_por = request.user
        registro.save(update_fields=['valor_mensal', 'valor_anual_mensal', 'atualizado_por', 'atualizado_em'])
        registrar(
            request.user,
            Acoes.UPDATE_PLAN_PRICE,
            antes=antes,
            depois=depois,
            descricao=f"Preço do plano {plano}: {antes} -> {depois}.",
        )

    def gravar_liberacao(self, request, ligada):
        setting, _ = GlobalSetting.objects.get_or_create(key='testing_unlock', defaults={'value': 'true'})
        setting = GlobalSetting.objects.select_for_update().get(pk=setting.pk)
        antes = travas.liberacao_ligada(setting.value)
        if antes == ligada:
            return
        setting.value = 'true' if ligada else 'false'
        setting.save(update_fields=['value', 'updated_at'])
        texto = {True: 'ligada', False: 'desligada'}
        registrar(
            request.user, Acoes.UPDATE_TESTING_UNLOCK, antes=antes, depois=ligada,
            descricao=f"Liberação para testes: {texto[antes]} -> {texto[ligada]}.",
        )

    def gravar_trava(self, request, dados):
        chave, plano = dados['key'], dados['plan']
        recurso = travas.CATALOGO[chave].tipo == travas.RECURSO
        # Sem a linha, os campos nulos valem liberado e sem limite (AD-044)
        linha, _ = TravaDePlano.objects.get_or_create(chave=chave, plano=plano)
        # Trava a linha: com dois admins ao mesmo tempo, vale a última
        # gravação e as duas ficam no log com o valor certo (PERM-13)
        linha = TravaDePlano.objects.select_for_update().get(pk=linha.pk)
        if recurso:
            antes, depois = linha.liberado is not False, dados['enabled']
        else:
            antes, depois = linha.limite, dados['limit']
        if antes == depois:
            return
        if recurso:
            linha.liberado = depois
        else:
            linha.limite = depois
        linha.atualizada_por = request.user
        linha.save()
        # Recurso: liberado (true) ou bloqueado (false); limite: o número, ou
        # nulo para sem limite (ADMIN-09)
        registrar(
            request.user, Acoes.UPDATE_PLAN_LOCK if recurso else Acoes.UPDATE_PLAN_LIMIT,
            antes=antes, depois=depois,
            descricao=(
                f"Trava '{chave}' no plano {plano}: "
                f"{_texto_da_trava(chave, antes)} -> {_texto_da_trava(chave, depois)}."
            ),
        )


ADMIN_INVALIDO = "Informe o identificador de um administrador."


def _inicio_do_dia(dia):
    """Meia-noite do dia no fuso de Brasília (AD-008)."""
    return datetime.combine(dia, datetime.min.time(), tzinfo=BRASILIA)


class AdminGlobalLogsView(ParametrosConhecidosMixin, generics.ListAPIView):
    """
    O log de auditoria, do registro mais recente para o mais antigo, filtrado
    por `action`, `admin` (id do administrador), `inicio` e `fim`
    (AAAA-MM-DD, dias de Brasília, os dois incluídos). Parâmetro vazio vale
    como ausente. Somente leitura: escrita recebe 405 (ADMIN-12, ADMIN-13,
    ADMIN-15).
    """
    serializer_class = SystemLogSerializer
    permission_classes = (EhAdministrador,)
    # Lista paginada (CONTRATO-02, AD-021)
    pagination_class = PaginacaoPadrao
    parametros_permitidos = PAGINACAO | {'action', 'admin', 'inicio', 'fim'}

    def get_queryset(self):
        params = self.request.query_params
        queryset = SystemLog.objects.all()
        if params.get('action'):
            queryset = queryset.filter(action=params['action'])
        if params.get('admin'):
            try:
                admin = uuid.UUID(params['admin'])
            except ValueError:
                raise exceptions.ValidationError({'admin': [ADMIN_INVALIDO]})
            queryset = queryset.filter(admin_ref=admin)
        if params.get('inicio'):
            inicio = ler_data(params['inicio'], 'inicio')
            queryset = queryset.filter(timestamp__gte=_inicio_do_dia(inicio))
        if params.get('fim'):
            fim = ler_data(params['fim'], 'fim')
            queryset = queryset.filter(timestamp__lt=_inicio_do_dia(fim + timedelta(days=1)))
        return queryset.order_by('-timestamp')

class AdminUserFinancialStatsView(ParametrosConhecidosMixin, APIView):
    """
    Endpoint para fornecer métricas financeiras de um usuário específico.
    Acesso: Apenas administradores.
    """
    permission_classes = (EhAdministrador,)

    def get(self, request, pk):
        from reports.services import ReportService
        user = get_object_or_404(User, pk=pk)
        stats = ReportService.get_user_financial_stats(user)
        return Response(stats)

class AdminUserLogsView(ParametrosConhecidosMixin, generics.ListAPIView):
    """
    Retorna os logs de atividade de um usuário específico.
    """
    permission_classes = (EhAdministrador,)
    serializer_class = SystemLogSerializer
    # Lista paginada (CONTRATO-02, AD-021)
    pagination_class = PaginacaoPadrao
    parametros_permitidos = PAGINACAO

    def get_queryset(self):
        user_id = self.kwargs.get('pk')
        # Pelo id interno, que continua no registro depois da exclusão (AD-030)
        return SystemLog.objects.filter(usuario_ref=user_id).order_by('-timestamp')

class AdminResetPasswordView(APIView):
    """
    Permite que um administrador redefina a senha de um usuário.
    """
    permission_classes = (EhAdministrador,)

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        conferir_senha_do_admin(request)
        serializer = AdminResetPasswordSerializer(data=request.data)

        if serializer.is_valid():
            new_password = serializer.validated_data['new_password']

            user.set_password(new_password)
            user.save()
            # A senha nova derruba todas as sessões do usuário (SESSAO-16)
            encerrar_todas(user)
            
            registrar(request.user, Acoes.RESET_PASSWORD, user, descricao="Senha redefinida pelo administrador.")

            return Response({"message": "Senha do usuário redefinida com sucesso."}, status=status.HTTP_200_OK)
            
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


LIMPEZA_FALHOU = {
    "detail": "Não foi possível limpar os dados agora. Nada foi apagado; tente de novo mais tarde.",
    "code": "clear_failed",
}
LIMPAR_OS_PROPRIOS_DADOS = "Você não pode limpar os próprios dados pelo painel."


class AdminClearUserDataView(SemTransacaoPorRequisicao, APIView):
    """
    Limpa os dados do usuário e o deixa como um cadastro novo, tudo ou nada,
    mantendo login, senha, perfil, plano e papel (ADMIN-21 a ADMIN-27).

    Fica fora da transação por requisição, como a exclusão: as imagens das
    metas saem do Cloudinary antes, e a limpeza no banco roda no próprio
    `atomic`. Responde com as estatísticas novas do usuário.
    """
    permission_classes = (EhAdministrador,)

    def post(self, request, pk):
        from reports.services import ReportService

        user = get_object_or_404(User, pk=pk)
        conferir_senha_do_admin(request)
        # O administrador não limpa os próprios dados pelo painel (ADMIN-27)
        if user.pk == request.user.pk:
            raise AcaoDeAdminRecusada(LIMPAR_OS_PROPRIOS_DADOS, code='own_account')

        # Erro inesperado desfaz a limpeza e vira 500, sem o texto da exceção
        # (ADMIN-25, CONTRATO-29). O CLEAR_DATA é gravado na mesma transação
        try:
            limpar_dados(user, request.user)
        except LimpezaFalhou:
            return Response(LIMPEZA_FALHOU, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        return Response({
            "message": "Dados do usuário limpos com sucesso.",
            "financial_stats": ReportService.get_user_financial_stats(user),
        }, status=status.HTTP_200_OK)

class AdminHardDeleteView(APIView):
    """
    Exclui um usuário e todos os seus dados permanentemente do banco de dados.
    """
    permission_classes = (EhAdministrador,)

    def delete(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        conferir_senha_do_admin(request)

        # Nem o último administrador ativo nem a própria conta (PERM-05, PERM-06)
        recusar_remocao_de_admin(request, [user])

        # O mesmo caminho da rotina diária, na hora, e sem o nome na resposta
        # (LGPD-13, LGPD-21)
        return excluir_pelo_admin(request, user, chave="message")

# --- Termos e consentimento ---

class TermosView(ParametrosConhecidosMixin, APIView):
    """
    A versão vigente dos termos e da política, com a data, o que mudou e os
    serviços que tratam os dados (LGPD-28, LGPD-31). Pública.
    """
    permission_classes = (permissions.AllowAny,)
    # Rota pública: um token vencido ou malformado não gera 401 (AUTH-40)
    authentication_classes = ()

    def get(self, request):
        return Response(termos.termos_vigentes())


VERSAO_NAO_VIGENTE = "Esta não é a versão vigente dos termos. Recarregue a página para ver a atual."


class AceiteDosTermosView(APIView):
    """
    O usuário aceita a versão vigente dos termos (LGPD-28, LGPD-30). Outra
    versão recebe 400 no campo `version`. Os aceites anteriores continuam
    gravados; repetir o aceite da vigente não grava outro.
    """
    permission_classes = (permissions.IsAuthenticated,)

    def post(self, request):
        versao = request.data.get('version')
        if not isinstance(versao, str) or not versao:
            return Response({"version": [SENHA_OBRIGATORIA]}, status=status.HTTP_400_BAD_REQUEST)
        if versao != termos.VERSAO_VIGENTE:
            return Response({"version": [VERSAO_NAO_VIGENTE]}, status=status.HTTP_400_BAD_REQUEST)

        user = request.user
        if not termos.aceitou_a_vigente(user):
            termos.registrar_aceite(user)
        return Response({
            "accepted_version": user.versao_dos_termos_aceita,
            "current_version": termos.VERSAO_VIGENTE,
        }, status=status.HTTP_200_OK)

CONSENTIMENTO_INVALIDO = "Informe true ou false."


class ConsentimentoView(APIView):
    """
    O consentimento para o uso de dados anonimizados na melhoria do produto
    (LGPD-34, LGPD-35). GET devolve o estado atual e a última decisão; PUT
    com `{consent}` grava uma decisão nova, com a data e a versão vigente da
    política, sem apagar as anteriores, e atualiza o cache do usuário.
    """
    permission_classes = (permissions.IsAuthenticated,)

    def resposta(self, user):
        ultima = DecisaoDeConsentimento.objects.filter(user=user).order_by('-decidido_em').first()
        return Response({
            "consent": user.consentimento_melhoria,
            "decided_at": _data_na_api(ultima.decidido_em) if ultima else None,
            "policy_version": ultima.versao_da_politica if ultima else None,
        }, status=status.HTTP_200_OK)

    def get(self, request):
        return self.resposta(request.user)

    def put(self, request):
        consentiu = request.data.get('consent')
        if not isinstance(consentiu, bool):
            return Response({"consent": [CONSENTIMENTO_INVALIDO]}, status=status.HTTP_400_BAD_REQUEST)
        termos.registrar_decisao(request.user, consentiu)
        return self.resposta(request.user)

# --- System Views ---

class RotinaDiariaView(APIView):
    """
    Roda a rotina diária, chamada pelo workflow agendado do GitHub (AD-048).

    Exige `Authorization: Bearer <ROTINA_DIARIA_TOKEN>`, comparado em tempo
    constante. Sem o token configurado, a rota não existe (404). Fica fora
    da transação por requisição: cada conta é apagada na própria transação,
    e a falha de uma não desfaz as outras (LGPD-12).
    """
    permission_classes = (permissions.AllowAny,)
    # Quem vale é o token da rotina, não o JWT de um usuário
    authentication_classes = ()

    NAO_ENCONTRADA = {"detail": "Não encontrado.", "code": "not_found"}
    TOKEN_RECUSADO = {"detail": "Token da rotina inválido.", "code": "invalid_token"}

    @method_decorator(transaction.non_atomic_requests)
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)

    def post(self, request):
        esperado = django_settings.ROTINA_DIARIA_TOKEN
        if not esperado:
            return Response(self.NAO_ENCONTRADA, status=status.HTTP_404_NOT_FOUND)
        cabecalho = request.META.get('HTTP_AUTHORIZATION', '')
        prefixo = 'Bearer '
        enviado = cabecalho[len(prefixo):] if cabecalho.startswith(prefixo) else ''
        if not enviado or not hmac.compare_digest(enviado.encode(), esperado.encode()):
            return Response(self.TOKEN_RECUSADO, status=status.HTTP_401_UNAUTHORIZED)

        excluidas, falhas = excluir_contas_vencidas()
        winback_enviados, winback_falhas = enviar_emails_winback_trial()
        recorrentes_geradas, recorrentes_falhas = materializar_recorrencias()
        return Response({
            "excluidas": excluidas,
            "falhas": falhas,
            "winback_enviados": winback_enviados,
            "winback_falhas": winback_falhas,
            "recorrentes_geradas": recorrentes_geradas,
            "recorrentes_falhas": recorrentes_falhas,
        }, status=status.HTTP_200_OK)

# Sem transação de banco por requisição: o health responde mesmo sem acesso
# ao banco (SESSAO-23), e o ATOMIC_REQUESTS abriria a conexão antes da view
@transaction.non_atomic_requests
def health_check(request):
    """
    Endpoint simples para monitoramento de uptime (Render/Kubernetes).

    Responde 200 enquanto a aplicação estiver no ar, com ou sem manutenção
    (SESSAO-23). A página de manutenção lê o `maintenance` para voltar sozinha.
    """
    try:
        em_manutencao = manutencao_ligada()
    except DatabaseError as erro:
        # Só o tipo do erro: a mensagem do banco pode trazer o endereço dele
        logger.error("Health check sem acesso ao banco (%s).", type(erro).__name__)
        # Estado desconhecido: a página de manutenção só volta com false
        em_manutencao = None
    return JsonResponse({"status": "ok", "maintenance": em_manutencao})
