from django.urls import path

from . import views

app_name = 'reservas'

urlpatterns = [
    path('actividad/<int:actividad_id>/', views.iniciar, name='iniciar'),
    path('retorno/', views.retorno, name='retorno'),
    path('resultado/<int:pk>/', views.resultado, name='resultado'),
    path('mis-reservas/', views.mis_reservas, name='mis_reservas'),
    path('cancelar/<int:pk>/', views.cancelar, name='cancelar'),
    path('cancelar-proveedor/<int:pk>/', views.cancelar_proveedor, name='cancelar_proveedor'),
    path('politicas/', views.politicas, name='politicas'),
    path('proveedor/<int:pk>/asistentes/', views.asistentes_proveedor, name='asistentes_proveedor'),
]