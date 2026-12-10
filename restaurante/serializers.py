from rest_framework import serializers
from .models import DetallePedido, EntregaDelivery


class DetallePedidoAPISerializer(serializers.ModelSerializer):
    producto_nombre = serializers.CharField(source='producto.nombre', read_only=True)
    subtotal = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = DetallePedido
        fields = ['id', 'producto_nombre', 'cantidad', 'precio_unitario', 'subtotal']


class EntregaDeliverySerializer(serializers.ModelSerializer):
    pedido_id = serializers.IntegerField(source='pedido.id', read_only=True)
    fecha_pedido = serializers.DateTimeField(source='pedido.fecha', read_only=True)
    cliente_nombre = serializers.SerializerMethodField()
    estado_pedido = serializers.CharField(source='pedido.estado', read_only=True)
    total_pedido = serializers.DecimalField(
        source='pedido.total', max_digits=10, decimal_places=2, read_only=True
    )
    repartidor_nombre = serializers.SerializerMethodField()
    estado_entrega_display = serializers.CharField(
        source='get_estado_entrega_display', read_only=True
    )
    detalles = DetallePedidoAPISerializer(
        source='pedido.detalles', many=True, read_only=True
    )

    class Meta:
        model = EntregaDelivery
        fields = [
            'id',
            'pedido_id',
            'fecha_pedido',
            'cliente_nombre',
            'telefono_cliente',
            'direccion',
            'referencia',
            'estado_pedido',
            'estado_entrega',
            'estado_entrega_display',
            'repartidor',
            'repartidor_nombre',
            'hora_salida',
            'hora_entrega',
            'total_pedido',
            'detalles',
        ]

    def get_cliente_nombre(self, obj):
        return obj.pedido.cliente_nombre or 'Consumidor Final'

    def get_repartidor_nombre(self, obj):
        return obj.repartidor.username if obj.repartidor else None


class ActualizarEstadoEntregaSerializer(serializers.Serializer):
    estado_entrega = serializers.ChoiceField(choices=EntregaDelivery.EstadoEntrega.choices)