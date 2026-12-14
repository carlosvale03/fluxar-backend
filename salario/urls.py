from django.urls import path

from . import views

urlpatterns = [
    path('salary/models/', views.SalaryModelsView.as_view(), name='salary-models'),
    path('salary/smart-plan/preview/', views.SmartPlanPreviewView.as_view(), name='salary-smart-plan-preview'),
    path('salary/smart-plan/apply/', views.SmartPlanApplyView.as_view(), name='salary-smart-plan-apply'),
    path('salary/insights/', views.SalaryInsightsView.as_view(), name='salary-insights'),
    path('salary/insights/apply/', views.SalaryInsightApplyView.as_view(), name='salary-insights-apply'),
    path('salary/insights/dismiss/', views.SalaryInsightDismissView.as_view(), name='salary-insights-dismiss'),
    path('salary/plan/', views.SalaryPlanView.as_view(), name='salary-plan'),
    path('salary/categories/', views.SalaryCategoriesView.as_view(), name='salary-categories'),
    path('salary/simulate/', views.SalarySimulateView.as_view(), name='salary-simulate'),
    path('salary/references/', views.SalaryReferencesView.as_view(), name='salary-references'),
    path('salary/pending/',views.SalaryPendingView.as_view(), name='salary-pending'),
    path('salary/divisions/preview/', views.SalaryDivisionPreviewView.as_view(), name='salary-division-preview'),
    path('salary/divisions/', views.SalaryDivisionsView.as_view(), name='salary-divisions'),
    path('salary/divisions/<uuid:pk>/', views.SalaryDivisionDetailView.as_view(), name='salary-division-detail'),
    path('salary/divisions/<uuid:pk>/undo/', views.SalaryDivisionUndoView.as_view(), name='salary-division-undo'),
    path('salary/spending-patterns/', views.SpendingPatternsView.as_view(), name='salary-spending-patterns'),
    path('salary/category-parts/', views.CategoryPartsView.as_view(), name='salary-category-parts'),
    path('salary/category-parts/bulk/', views.CategoryPartsBulkView.as_view(), name='salary-category-parts-bulk'),
    path(
        'salary/category-parts/accept-suggestions/', views.CategoryPartsAcceptSuggestionsView.as_view(),
        name='salary-category-parts-accept-suggestions',
    ),
    path('salary/month-plan/', views.MonthPlanView.as_view(), name='salary-month-plan'),
    path('salary/month-plan/wizard/', views.MonthPlanWizardView.as_view(), name='salary-month-plan-wizard'),
    path('salary/month-plan/incomes/', views.MonthPlanIncomesView.as_view(), name='salary-month-plan-incomes'),
    path(
        'salary/month-plan/incomes/confirm-suggested/', views.MonthPlanIncomesConfirmSuggestedView.as_view(),
        name='salary-month-plan-incomes-confirm-suggested',
    ),
    path(
        'salary/month-plan/incomes/<uuid:transaction_id>/destination/', views.MonthPlanIncomeDestinationView.as_view(),
        name='salary-month-plan-income-destination',
    ),
    path('salary/month-plan/forecast/', views.MonthPlanForecastView.as_view(), name='salary-month-plan-forecast'),
    path('salary/month-plan/apply/', views.MonthPlanApplyView.as_view(), name='salary-month-plan-apply'),
    path('salary/month-plan/accounts/', views.MonthPlanAccountsView.as_view(), name='salary-month-plan-accounts'),
    path('salary/month-plan/repeats/', views.MonthPlanRepeatView.as_view(), name='salary-month-plan-repeats'),
    path('salary/month-plan/planned/', views.MonthPlanPlannedView.as_view(), name='salary-month-plan-planned'),
    path(
        'salary/month-plan/planned/<uuid:pk>/', views.MonthPlanPlannedDetailView.as_view(),
        name='salary-month-plan-planned-detail',
    ),
]
