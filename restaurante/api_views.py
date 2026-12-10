#delibery
from django.contrib.auth import authenticate
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import EntregaDelivery, Pedido
from .serializers import (
    ActualizarEstadoEntregaSerializer,
    EntregaDeliverySerializer,
)


class LoginRepartidorAPIView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        username = request.data.get('username', '').strip()
        password = request.data.get('password', '')

        user = authenticate(username=username, password=password)
        if user is None:
            return Response(
                {'detail': 'Credenciales incorrectas.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        token, _ = Token.objects.get_or_create(user=user)
        return Response({
            'token': token.key,
            'user_id': user.id,
            'username': user.username,
            'nombre': user.get_full_name() or user.username,
        })


class ListaEntregasAPIView(generics.ListAPIView):
    serializer_class = EntregaDeliverySerializer

    def get_queryset(self):
        qs = (
            EntregaDelivery.objects
            .select_related('pedido', 'repartidor')
            .prefetch_related('pedido__detalles__producto')
            .order_by('-pedido__fecha')
        )

        estado = self.request.query_params.get('estado')
        if estado and estado != 'TODOS':
            qs = qs.filter(estado_entrega=estado)

        if self.request.query_params.get('mias') == 'true':
            qs = qs.filter(repartidor=self.request.user)
        elif self.request.query_params.get('disponibles') == 'true':
            qs = qs.filter(
                repartidor__isnull=True,
                estado_entrega=EntregaDelivery.EstadoEntrega.PENDIENTE,
            )

        return qs


class DetalleEntregaAPIView(generics.RetrieveAPIView):
    queryset = (
        EntregaDelivery.objects
        .select_related('pedido', 'repartidor')
        .prefetch_related('pedido__detalles__producto')
    )
    serializer_class = EntregaDeliverySerializer


class TomarEntregaAPIView(APIView):
    """El repartidor autenticado se asigna una entrega pendiente y sale a reparto."""

    @transaction.atomic
    def post(self, request, pk):
        entrega = get_object_or_404(EntregaDelivery.objects.select_for_update(), pk=pk)
        pedido = get_object_or_404(Pedido.objects.select_for_update(), pk=entrega.pedido_id)
        if pedido.estado in [Pedido.Estado.CANCELADO, Pedido.Estado.ENTREGADO] or hasattr(pedido, "venta"):
            return Response({"detail": "El pedido ya está cerrado."}, status=status.HTTP_400_BAD_REQUEST)

        if entrega.estado_entrega != EntregaDelivery.EstadoEntrega.PENDIENTE:
            return Response(
                {'detail': 'Esta entrega ya no está pendiente.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if entrega.repartidor and entrega.repartidor != request.user:
            return Response(
                {'detail': 'Esta entrega ya fue tomada por otro repartidor.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        entrega.repartidor = request.user
        entrega.estado_entrega = EntregaDelivery.EstadoEntrega.EN_CAMINO
        entrega.hora_salida = timezone.now()
        entrega.save()

        return Response(EntregaDeliverySerializer(entrega).data)


class ActualizarEstadoEntregaAPIView(APIView):
    """Actualiza el estado de la entrega y sincroniza el estado del Pedido en la web."""

    @transaction.atomic
    def patch(self, request, pk):
        entrega = get_object_or_404(EntregaDelivery.objects.select_for_update(), pk=pk)
        pedido = get_object_or_404(Pedido.objects.select_for_update(), pk=entrega.pedido_id)
        serializer = ActualizarEstadoEntregaSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        nuevo_estado = serializer.validated_data['estado_entrega']
        if entrega.repartidor_id and entrega.repartidor_id != request.user.pk:
            return Response({'detail': 'Esta entrega pertenece a otro repartidor.'}, status=status.HTTP_403_FORBIDDEN)
        if nuevo_estado == EntregaDelivery.EstadoEntrega.CANCELADO and (hasattr(pedido, 'venta') or pedido.pagos.exists()):
            return Response({'detail': 'El pedido tiene un pago o venta registrada; gestione la devolución antes de anularlo.'}, status=status.HTTP_400_BAD_REQUEST)
        if hasattr(pedido, 'venta') and nuevo_estado != EntregaDelivery.EstadoEntrega.ENTREGADO:
            return Response({'detail': 'La venta ya está registrada.'}, status=status.HTTP_400_BAD_REQUEST)
        if pedido.estado == Pedido.Estado.CANCELADO and nuevo_estado != EntregaDelivery.EstadoEntrega.CANCELADO:
            return Response({'detail': 'No se puede reabrir un pedido cancelado.'}, status=status.HTTP_400_BAD_REQUEST)
        if pedido.estado == Pedido.Estado.ENTREGADO and nuevo_estado not in (EntregaDelivery.EstadoEntrega.ENTREGADO, EntregaDelivery.EstadoEntrega.CANCELADO):
            return Response({'detail': 'No se puede reabrir un pedido entregado.'}, status=status.HTTP_400_BAD_REQUEST)
        entrega.estado_entrega = nuevo_estado

        if not entrega.repartidor:
            entrega.repartidor = request.user

        if nuevo_estado == EntregaDelivery.EstadoEntrega.EN_CAMINO and not entrega.hora_salida:
            entrega.hora_salida = timezone.now()
        elif nuevo_estado == EntregaDelivery.EstadoEntrega.ENTREGADO:
            if not entrega.hora_entrega:
                entrega.hora_entrega = timezone.now()
            entrega.pedido.estado = Pedido.Estado.ENTREGADO
            entrega.pedido.save(update_fields=['estado'])
        elif nuevo_estado == EntregaDelivery.EstadoEntrega.CANCELADO:
            entrega.pedido.estado = Pedido.Estado.CANCELADO
            entrega.pedido.save(update_fields=['estado'])

        entrega.save()
        return Response(EntregaDeliverySerializer(entrega).data)