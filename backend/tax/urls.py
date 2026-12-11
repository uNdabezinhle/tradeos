from django.urls import path

from tax.views import tax_report

urlpatterns = [path("report/", tax_report, name="tax-report")]
