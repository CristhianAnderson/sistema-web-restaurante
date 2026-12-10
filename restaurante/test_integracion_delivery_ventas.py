"""Pruebas de integración web y esquema Delivery + Venta."""
from decimal import Decimal
from django.test import TestCase
from django.urls import reverse
from .models import Categoria, Producto, Pedido, DetallePedido, EntregaDelivery, Pago, Venta


class DeliveryVentasWebTests(TestCase):
    def setUp(self):
        self.producto = Producto.objects.create(nombre='Plato prueba', categoria=Categoria.objects.create(nombre='Platos'), precio='22.00')

    def crear_delivery(self, direccion='Calle de prueba 123'):
        return self.client.post(reverse('crear_pedido'), {
            'tipo': 'DELIVERY', 'estado': 'PENDIENTE', 'mesa': '3', 'cliente_nombre': 'Cliente prueba',
            'direccion': direccion, 'telefono_cliente': '70000000', 'referencia': 'Portón',
            'detalles-TOTAL_FORMS': '1', 'detalles-INITIAL_FORMS': '0',
            'detalles-MIN_NUM_FORMS': '0', 'detalles-MAX_NUM_FORMS': '1000',
            'detalles-0-producto': self.producto.pk, 'detalles-0-cantidad': '1', 'detalles-0-precio_unitario': '22.00',
        })

    def test_creacion_delivery_y_venta_reutiliza_pago(self):
        response = self.crear_delivery()
        self.assertEqual(response.status_code, 302)
        pedido = Pedido.objects.get()
        entrega = pedido.entrega
        self.assertEqual(pedido.tipo, 'DELIVERY')
        self.assertIsNone(pedido.mesa)
        self.assertEqual(entrega.direccion, 'Calle de prueba 123')
        detalle = reverse('detalle_pedido', args=[pedido.pk])
        self.assertContains(self.client.get(detalle), entrega.direccion)
        self.assertContains(self.client.get(detalle, HTTP_X_REQUESTED_WITH='XMLHttpRequest'), entrega.direccion)
        self.client.post(reverse('registrar_pago', args=[pedido.pk]), {'metodo_pago':'EFECTIVO','monto_recibido':'30.00'})
        self.assertEqual(Pago.objects.count(), 1)
        self.client.post(reverse('cambiar_estado_pedido', args=[pedido.pk]), {'nuevo_estado':'ENTREGADO'})
        pedido.refresh_from_db(); entrega.refresh_from_db()
        self.assertEqual(pedido.estado, 'ENTREGADO')
        self.assertEqual(entrega.estado_entrega, 'ENTREGADO')
        self.assertIsNotNone(entrega.hora_entrega)
        self.assertEqual(self.client.post(reverse('registrar_pago_venta', args=[pedido.pk])).status_code, 302)
        self.assertEqual(Venta.objects.get().total, Decimal('22.00'))
        self.assertEqual(Pago.objects.count(), 1)
        listado = self.client.get(reverse('lista_pedidos'), {'tipo':'DELIVERY'})
        self.assertContains(listado, 'Delivery')
        self.assertContains(listado, 'Registrada #')
        self.assertEqual(listado.context['total_ventas_registradas'], Decimal('22.00'))
        self.client.post(reverse('cambiar_estado_pedido', args=[pedido.pk]), {'nuevo_estado':'CANCELADO'})
        pedido.refresh_from_db(); entrega.refresh_from_db()
        self.assertEqual(pedido.estado, 'ENTREGADO')
        self.assertEqual(entrega.estado_entrega, 'ENTREGADO')

    def test_delivery_requiere_direccion(self):
        self.assertEqual(self.crear_delivery('').status_code, 200)
        self.assertFalse(Pedido.objects.exists())
        self.assertFalse(EntregaDelivery.objects.exists())

    def test_cancelacion_sin_pago_sincroniza_delivery(self):
        self.crear_delivery()
        pedido = Pedido.objects.get()
        self.client.post(reverse('cambiar_estado_pedido', args=[pedido.pk]), {'nuevo_estado':'CANCELADO'})
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, 'CANCELADO')
        self.assertEqual(pedido.entrega.estado_entrega, 'CANCELADO')

    def test_cancelacion_con_pago_no_cambia_estado(self):
        self.crear_delivery()
        pedido = Pedido.objects.get()
        Pago.objects.create(pedido=pedido, metodo_pago='QR', monto=pedido.total)
        self.client.post(reverse('cambiar_estado_pedido', args=[pedido.pk]), {'nuevo_estado':'CANCELADO'})
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, 'PENDIENTE')
        self.assertEqual(pedido.entrega.estado_entrega, 'PENDIENTE')
