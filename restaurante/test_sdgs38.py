from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse

from .models import Categoria, DetallePedido, Pago, Pedido, Producto


class RegistroPagoTests(TestCase):
    def setUp(self):
        categoria = Categoria.objects.create(nombre='Platillos')
        producto = Producto.objects.create(nombre='Plato de prueba', categoria=categoria, precio=Decimal('22.00'))
        self.pedido = Pedido.objects.create(tipo=Pedido.TipoPedido.LLEVAR, cliente_nombre='Cliente de prueba')
        DetallePedido.objects.create(pedido=self.pedido, producto=producto, cantidad=1, precio_unitario=Decimal('22.00'))
        self.url = reverse('registrar_pago', args=[self.pedido.pk])

    def post(self, metodo='EFECTIVO', monto='30.00', **extra):
        return self.client.post(self.url, {'metodo_pago': metodo, 'monto_recibido': monto, **extra})

    def test_formulario_muestra_datos_del_pedido(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'Registrar pago')
        self.assertContains(response, 'Plato de prueba')
        self.assertContains(response, '22.00')
        self.assertContains(response, 'Cliente de prueba')
        self.assertEqual(Pago.objects.count(), 0)

    def test_acceso_desde_detalle_y_modal(self):
        detalle = reverse('detalle_pedido', args=[self.pedido.pk])
        self.assertContains(self.client.get(detalle), self.url)
        self.assertContains(self.client.get(detalle, HTTP_X_REQUESTED_WITH='XMLHttpRequest'), self.url)

    def test_efectivo_y_cambio(self):
        response = self.post(total='0.01', cambio='1000')
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        pago = Pago.objects.get(pedido=self.pedido)
        self.assertEqual(pago.monto, Decimal('22.00'))
        self.assertEqual(pago.metodo_pago, 'EFECTIVO')
        response = self.client.get(self.url)
        self.assertContains(response, 'Pago registrado correctamente')
        self.assertContains(response, 'Cambio: Bs. 8.00')
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.PENDIENTE)

    def test_efectivo_exacto(self):
        self.assertRedirects(self.post(monto='22.00'), self.url, fetch_redirect_response=False)
        self.assertEqual(Pago.objects.get().monto, Decimal('22.00'))

    def test_qr_exacto(self):
        self.assertRedirects(self.post('QR', '22.00'), self.url, fetch_redirect_response=False)
        self.assertEqual(Pago.objects.get().metodo_pago, 'QR')

    def test_qr_monto_distinto(self):
        for monto in ['21.99', '30.00']:
            with self.subTest(monto=monto):
                self.assertContains(self.post('QR', monto), 'debe ser igual al total')
        self.assertFalse(Pago.objects.exists())

    def test_efectivo_insuficiente(self):
        self.assertContains(self.post(monto='21.99'), 'debe cubrir el total')
        self.assertFalse(Pago.objects.exists())

    def test_monto_o_metodo_invalidos(self):
        for metodo, monto in [('EFECTIVO','0'), ('EFECTIVO','-1'), ('EFECTIVO','22.001'), ('EFECTIVO','abc'), ('EFECTIVO','NaN'), ('EFECTIVO','100000000'), ('TARJETA','22.00'), ('','22.00'), ('QR','')]:
            with self.subTest(metodo=metodo, monto=monto):
                self.assertContains(self.post(metodo, monto), 'Revise los datos del pago')
        self.assertFalse(Pago.objects.exists())

    def test_pedido_cancelado(self):
        self.pedido.estado = Pedido.Estado.CANCELADO
        self.pedido.save()
        self.assertContains(self.client.get(self.url), 'pedido cancelado')
        self.assertContains(self.post(), 'pedido cancelado')
        self.assertFalse(Pago.objects.exists())

    def test_pedido_sin_productos(self):
        self.pedido.detalles.all().delete()
        self.assertContains(self.post(), 'no tiene un total válido')
        self.assertFalse(Pago.objects.exists())

    def test_no_duplicar_pago(self):
        self.post()
        self.assertContains(self.post(), 'ya tiene pagos registrados')
        self.client.get(self.url)
        self.assertEqual(Pago.objects.count(), 1)
        self.assertContains(self.client.get(reverse('detalle_pedido', args=[self.pedido.pk])), 'Consultar pago')

    def test_pago_previo_parcial_no_se_sobrescribe(self):
        Pago.objects.create(pedido=self.pedido, metodo_pago='EFECTIVO', monto=Decimal('10.00'))
        self.assertContains(self.post(), 'ya tiene pagos registrados')
        self.assertEqual(Pago.objects.get().monto, Decimal('10.00'))

    def test_recalcula_total_si_cambia_antes_de_post(self):
        self.client.get(self.url)
        self.pedido.detalles.update(precio_unitario=Decimal('32.00'))
        self.assertContains(self.post(), 'debe cubrir el total')
        self.assertFalse(Pago.objects.exists())

    def test_pedido_inexistente(self):
        self.assertEqual(self.client.get(reverse('registrar_pago', args=[999999])).status_code, 404)

    def test_cancelar_no_registra_pago(self):
        self.client.get(self.url)
        self.client.get(reverse('detalle_pedido', args=[self.pedido.pk]))
        self.assertFalse(Pago.objects.exists())

    def test_post_requiere_csrf(self):
        cliente = Client(enforce_csrf_checks=True)
        self.assertEqual(cliente.post(self.url, {'metodo_pago':'QR','monto_recibido':'22.00'}).status_code, 403)
