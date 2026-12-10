from decimal import Decimal
from unittest.mock import patch

from django.db import IntegrityError
from django.test import TestCase, Client
from django.urls import reverse

from .models import Categoria, Producto, Pedido, DetallePedido, Pago, Venta


class RegistroPagoVentaTests(TestCase):
    def setUp(self):
        categoria = Categoria.objects.create(nombre='Platillos')
        self.producto = Producto.objects.create(nombre='Plato de prueba', categoria=categoria, precio=Decimal('22.00'))
        self.pedido = Pedido.objects.create(tipo=Pedido.TipoPedido.LLEVAR, estado=Pedido.Estado.ENTREGADO, cliente_nombre='Cliente de prueba')
        DetallePedido.objects.create(pedido=self.pedido, producto=self.producto, cantidad=1, precio_unitario=Decimal('22.00'))
        self.url = reverse('registrar_pago_venta', args=[self.pedido.pk])

    def post(self, metodo='EFECTIVO', monto='30.00', **extra):
        return self.client.post(self.url, {'metodo_pago': metodo, 'monto_recibido': monto, **extra})

    def pago(self, monto='22.00', metodo='EFECTIVO'):
        return Pago.objects.create(pedido=self.pedido, monto=Decimal(monto), metodo_pago=metodo)

    def test_formulario_y_enlaces(self):
        response = self.client.get(self.url)
        for texto in ('Registrar pago y venta', 'Plato de prueba', 'Cliente de prueba', '22.00', 'Pendiente de registro', 'Al registrar (automática)'):
            self.assertContains(response, texto)
        detalle = reverse('detalle_pedido', args=[self.pedido.pk])
        self.assertContains(self.client.get(detalle), self.url)
        self.assertContains(self.client.get(detalle, HTTP_X_REQUESTED_WITH='XMLHttpRequest'), self.url)
        self.assertFalse(Venta.objects.exists())
        self.assertFalse(Pago.objects.exists())

    def test_efectivo_ignora_total_y_fecha_enviados(self):
        self.assertRedirects(self.post(total='1.00', fecha_venta='2000-01-01', estado='Registrada'), self.url)
        self.assertEqual(Venta.objects.get().total, Decimal('22.00'))
        self.assertEqual(Pago.objects.get().monto, Decimal('22.00'))
        self.assertEqual(Venta.objects.get().pedido_id, self.pedido.pk)
        self.assertNotEqual(Venta.objects.get().fecha_venta.year, 2000)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.ENTREGADO)

    def test_confirmacion_y_cambio(self):
        response = self.post().client.get(self.url)
        self.assertContains(response, 'Pago y venta registrados correctamente')
        self.assertContains(response, 'Cambio: Bs. 8.00')
        self.assertContains(response, 'Registrada')
        self.assertNotContains(self.client.get(self.url), 'name="monto_recibido"')

    def test_qr(self):
        self.assertRedirects(self.post('QR','22.00'), self.url)
        self.assertEqual(Pago.objects.get().metodo_pago, 'QR')
        self.assertEqual(Venta.objects.get().total, Decimal('22.00'))

    def test_monto_invalido(self):
        for metodo,monto in [('EFECTIVO','10'),('EFECTIVO','NaN'),('EFECTIVO','22.001'),('QR','30.00'),('TARJETA','22.00')]:
            with self.subTest(metodo=metodo,monto=monto):
                self.assertContains(self.post(metodo,monto), 'Revise los datos')
        self.assertFalse(Venta.objects.exists())
        self.assertFalse(Pago.objects.exists())

    def test_pago_existente(self):
        pago = self.pago(metodo='QR')
        r = self.client.get(self.url)
        self.assertContains(r, 'sin volver a cobrar')
        self.assertContains(r, 'No disponible')
        self.assertNotContains(r, 'name="monto_recibido"')
        self.assertRedirects(self.post('EFECTIVO','999.00'), self.url)
        self.assertEqual(Pago.objects.get().pk, pago.pk)
        self.assertEqual(Pago.objects.get().metodo_pago, 'QR')
        self.assertEqual(Venta.objects.get().total, Decimal('22.00'))

    def test_pagos_existentes_suman_total(self):
        self.pago('10.00')
        self.pago('12.00','QR')
        self.assertRedirects(self.client.post(self.url), self.url)
        self.assertEqual(Pago.objects.count(), 2)
        self.assertEqual(Venta.objects.count(), 1)

    def test_pago_parcial_o_excesivo(self):
        for monto in ('10.00','30.00'):
            with self.subTest(monto=monto):
                p = self.pago(monto)
                self.assertContains(self.post(), 'no coincide con el total')
                self.assertFalse(Venta.objects.exists())
                self.assertEqual(Pago.objects.count(),1)
                p.delete()

    def test_no_entregado(self):
        for estado in (Pedido.Estado.PENDIENTE, Pedido.Estado.PREPARANDO, Pedido.Estado.CANCELADO):
            self.pedido.estado=estado
            self.pedido.save()
            self.assertContains(self.post(), 'debe estar entregado')
        self.assertFalse(Pago.objects.exists())
        self.assertFalse(Venta.objects.exists())

    def test_duplicado(self):
        self.post()
        self.assertContains(self.post(), 'ya tiene una venta registrada')
        self.assertEqual(Venta.objects.count(),1)
        self.assertEqual(Pago.objects.count(),1)
        self.assertContains(self.client.get(reverse('detalle_pedido',args=[self.pedido.pk])), 'Consultar venta')

    def test_rollback_si_falla_venta(self):
        with patch('restaurante.ventas.Venta.objects.create', side_effect=IntegrityError('Prueba')):
            self.assertContains(self.post(), 'No se pudo completar el registro')
        self.assertFalse(Pago.objects.exists())
        self.assertFalse(Venta.objects.exists())

    def test_listado_solo_suma_ventas_registradas(self):
        url = reverse('lista_pedidos')
        r = self.client.get(url)
        self.assertEqual(r.context['total_ventas_registradas'],0)
        self.assertEqual(r.context['ganancia_total'], Decimal('22.00'))
        self.post()
        r = self.client.get(url)
        self.assertEqual(r.context['total_ventas_registradas'], Decimal('22.00'))
        self.assertContains(r,'Ventas registradas (pedidos filtrados)')
        self.assertContains(r,'Registrada #')
        self.assertEqual(self.client.get(url,{'tipo':'MESA'}).context['total_ventas_registradas'],0)

    def test_cancelar_y_regresar_no_registran(self):
        self.client.get(self.url)
        self.client.get(reverse('detalle_pedido',args=[self.pedido.pk]))
        self.assertFalse(Venta.objects.exists())
        self.assertFalse(Pago.objects.exists())

    def test_total_invalido(self):
        self.pedido.detalles.all().delete()
        self.assertContains(self.post(), 'no tiene un total válido')
        self.assertFalse(Venta.objects.exists())
        self.assertFalse(Pago.objects.exists())

    def test_csrf_y_pedido_inexistente(self):
        c=Client(enforce_csrf_checks=True)
        self.assertEqual(c.post(self.url).status_code,403)
        self.assertEqual(self.client.get(reverse('registrar_pago_venta',args=[999999])).status_code,404)

    def test_total_recalculado_servidor(self):
        self.client.get(self.url)
        self.pedido.detalles.update(precio_unitario=Decimal('32.00'))
        self.assertContains(self.post(), 'debe cubrir el total')
        self.assertFalse(Pago.objects.exists())
        self.assertFalse(Venta.objects.exists())
