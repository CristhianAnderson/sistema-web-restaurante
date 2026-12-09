from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from .models import Pago, Pedido


class EsquemaPagoTests(TestCase):
    def setUp(self):
        self.pedido = Pedido.objects.create(tipo=Pedido.TipoPedido.LLEVAR)

    def test_registrar_pago_efectivo(self):
        pago = Pago.objects.create(pedido=self.pedido, metodo_pago=Pago.MetodoPago.EFECTIVO, monto=Decimal('22.00'))
        pago.refresh_from_db()
        self.assertEqual(pago.monto, Decimal('22.00'))
        self.assertIsNotNone(pago.fecha_pago)
        self.assertEqual(self.pedido.pagos.get(), pago)

    def test_registrar_pago_qr(self):
        pago = Pago.objects.create(pedido=self.pedido, metodo_pago=Pago.MetodoPago.QR, monto=Decimal('30.00'))
        self.assertEqual(pago.get_metodo_pago_display(), 'QR')

    def test_monto_no_positivo(self):
        for monto in (Decimal('0.00'), Decimal('-1.00')):
            with self.subTest(monto=monto), self.assertRaises(IntegrityError), transaction.atomic():
                Pago.objects.create(pedido=self.pedido, metodo_pago=Pago.MetodoPago.QR, monto=monto)

    def test_metodo_invalido(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pago.objects.create(pedido=self.pedido, metodo_pago='INVALIDO', monto=10)

    def test_pedido_obligatorio(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Pago.objects.create(metodo_pago=Pago.MetodoPago.QR, monto=10)

    def test_proteger_pedido_con_pago(self):
        Pago.objects.create(pedido=self.pedido, metodo_pago=Pago.MetodoPago.QR, monto=10)
        with self.assertRaises(ProtectedError):
            self.pedido.delete()

    def test_multiples_pagos_por_pedido(self):
        Pago.objects.create(pedido=self.pedido, metodo_pago=Pago.MetodoPago.QR, monto=10)
        Pago.objects.create(pedido=self.pedido, metodo_pago=Pago.MetodoPago.EFECTIVO, monto=12)
        self.assertEqual(self.pedido.pagos.count(), 2)
