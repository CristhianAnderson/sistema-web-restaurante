"""SDGS-51: pruebas del esquema, no de la GUI ni de reglas de negocio."""
from decimal import Decimal

from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from .models import Categoria, DetallePedido, Pago, Pedido, Producto, Venta


class EsquemaVentaTests(TestCase):
    def setUp(self):
        categoria = Categoria.objects.create(nombre='Platillos')
        self.producto = Producto.objects.create(
            nombre='Plato de prueba', categoria=categoria, precio=Decimal('22.00')
        )
        self.pedido = Pedido.objects.create(
            tipo=Pedido.TipoPedido.LLEVAR, estado=Pedido.Estado.ENTREGADO
        )
        self.detalle = DetallePedido.objects.create(
            pedido=self.pedido, producto=self.producto, cantidad=1,
            precio_unitario=Decimal('22.00')
        )
        self.pago = Pago.objects.create(
            pedido=self.pedido, metodo_pago=Pago.MetodoPago.EFECTIVO,
            monto=Decimal('22.00')
        )

    def crear_venta(self):
        return Venta.objects.create(pedido=self.pedido, total=self.pedido.total)

    def test_registro_y_relacion(self):
        venta = self.crear_venta()
        venta.refresh_from_db()
        self.assertEqual(venta.pedido, self.pedido)
        self.assertEqual(self.pedido.venta, venta)
        self.assertEqual(venta.total, Decimal('22.00'))

    def test_fecha_automatica(self):
        antes = timezone.now()
        venta = self.crear_venta()
        self.assertGreaterEqual(venta.fecha_venta, antes)
        self.assertLessEqual(venta.fecha_venta, timezone.now())

    def test_pedido_sin_venta_permitido(self):
        self.assertFalse(Venta.objects.filter(pedido=self.pedido).exists())
        self.assertEqual(Pedido.objects.count(), 1)

    def test_venta_duplicada_rechazada(self):
        self.crear_venta()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.crear_venta()
        self.assertEqual(Venta.objects.count(), 1)

    def test_total_no_positivo_rechazado(self):
        for total in (Decimal('0.00'), Decimal('-1.00')):
            with self.subTest(total=total), self.assertRaises(IntegrityError), transaction.atomic():
                Venta.objects.create(pedido=self.pedido, total=total)

    def test_pedido_obligatorio(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Venta.objects.create(total=Decimal('22.00'))

    def test_pedido_inexistente_rechazado(self):
        inexistente = self.pedido.pk + 10000
        with self.assertRaises(IntegrityError), transaction.atomic():
            Venta.objects.create(pedido_id=inexistente, total=Decimal('22.00'))
            connection.check_constraints(table_names=['restaurante_venta'])

    def test_proteger_pedido_con_venta(self):
        self.crear_venta()
        # Aislar la protección de Venta: Pago también protege el pedido.
        self.pago.delete()
        with self.assertRaises(ProtectedError) as exc:
            self.pedido.delete()
        self.assertTrue(any(isinstance(obj, Venta) for obj in exc.exception.protected_objects))

    def test_total_historico_y_pago_conservado(self):
        venta = self.crear_venta()
        self.producto.precio = Decimal('25.00')
        self.producto.save(update_fields=['precio'])
        venta.refresh_from_db()
        self.pago.refresh_from_db()
        self.assertEqual(venta.total, Decimal('22.00'))
        self.assertEqual(self.pago.monto, Decimal('22.00'))
        self.assertEqual(self.pedido.detalles.count(), 1)
