#delibery
from django.urls import path
from .api_views import (
    ActualizarEstadoEntregaAPIView,
    DetalleEntregaAPIView,
    ListaEntregasAPIView,
    LoginRepartidorAPIView,
    TomarEntregaAPIView,
)

urlpatterns = [
    path('auth/login/', LoginRepartidorAPIView.as_view(), name='api_login'),
    path('entregas/', ListaEntregasAPIView.as_view(), name='api_lista_entregas'),
    path('entregas/<int:pk>/', DetalleEntregaAPIView.as_view(), name='api_detalle_entrega'),
    path('entregas/<int:pk>/tomar/', TomarEntregaAPIView.as_view(), name='api_tomar_entrega'),
    path('entregas/<int:pk>/estado/', ActualizarEstadoEntregaAPIView.as_view(), name='api_estado_entrega'),
]