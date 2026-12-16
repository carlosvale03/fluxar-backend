from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    TransactionViewSet, RecurringTransactionViewSet,
    CategoryViewSet, ClasseDeDespesaViewSet, TagViewSet,
)

router = DefaultRouter()
router.register(r'transactions', TransactionViewSet, basename='transactions')
router.register(r'recurring', RecurringTransactionViewSet, basename='recurring')
# Rotas auxiliares para dependências
router.register(r'categories', CategoryViewSet, basename='categories')
router.register(r'tags', TagViewSet, basename='tags')
router.register(r'expense-classes', ClasseDeDespesaViewSet, basename='expense-classes')

urlpatterns = [
    path('', include(router.urls)),
]
