"""Pruebas de contrato de API. Ejecutar con DRF y CORS instalados."""
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase
from .models import Categoria, Producto, Pedido, DetallePedido, EntregaDelivery, Pago, Venta


class DeliveryApiIntegracionTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='repartidor_prueba', password='Prueba-local-123!')
        self.pedido = Pedido.objects.create(tipo='DELIVERY', cliente_nombre='Cliente de prueba')
        producto = Producto.objects.create(nombre='Plato', categoria=Categoria.objects.create(nombre='Platos'), precio='22.00')
        DetallePedido.objects.create(pedido=self.pedido, producto=producto, cantidad=1, precio_unitario='22.00')
        self.entrega = EntregaDelivery.objects.create(pedido=self.pedido, direccion='Calle prueba')
        self.lista = reverse('api_lista_entregas')
        self.detalle = reverse('api_detalle_entrega', args=[self.entrega.pk])
        self.tomar = reverse('api_tomar_entrega', args=[self.entrega.pk])
        self.estado = reverse('api_estado_entrega', args=[self.entrega.pk])

    def login(self):
        r = self.client.post(reverse('api_login'), {'username':'repartidor_prueba','password':'Prueba-local-123!'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['user_id'], self.user.pk)
        self.client.credentials(HTTP_AUTHORIZATION='Token '+r.data['token'])

    def test_autenticacion_listado_y_detalle(self):
        self.assertEqual(self.client.get(self.lista).status_code, 401)
        self.login()
        r = self.client.get(self.lista, {'disponibles':'true'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data[0]['id'], self.entrega.pk)
        r = self.client.get(self.detalle)
        self.assertEqual(r.data['pedido_id'], self.pedido.pk)
        self.assertEqual(r.data['total_pedido'], '22.00')
        self.assertEqual(r.data['detalles'][0]['producto_nombre'], 'Plato')

    def test_entrega_por_api_y_registro_venta_web(self):
        self.login()
        self.assertEqual(self.client.post(self.tomar, {}, format='json').status_code, 200)
        self.assertEqual(self.client.get(self.lista, {'mias':'true'}).data[0]['id'], self.entrega.pk)
        self.assertEqual(self.client.patch(self.estado, {'estado_entrega':'ENTREGADO'}, format='json').status_code, 200)
        self.pedido.refresh_from_db(); self.entrega.refresh_from_db()
        self.assertEqual(self.pedido.estado, 'ENTREGADO')
        self.assertIsNotNone(self.entrega.hora_entrega)
        r = self.client.post(reverse('registrar_pago_venta', args=[self.pedido.pk]), {'metodo_pago':'QR','monto_recibido':'22.00'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Venta.objects.count(), 1)
        self.assertEqual(Pago.objects.count(), 1)
        self.assertEqual(self.client.patch(self.estado, {'estado_entrega':'CANCELADO'}, format='json').status_code, 400)
        self.pedido.refresh_from_db(); self.entrega.refresh_from_db()
        self.assertEqual(self.pedido.estado, 'ENTREGADO')
        self.assertEqual(self.entrega.estado_entrega, 'ENTREGADO')

    def test_no_cancelar_entrega_pagada(self):
        self.login()
        Pago.objects.create(pedido=self.pedido, metodo_pago='QR', monto='22.00')
        self.assertEqual(self.client.patch(self.estado, {'estado_entrega':'CANCELADO'}, format='json').status_code, 400)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, 'PENDIENTE')

    def test_cancelacion_sin_pago_sincroniza(self):
        self.login()
        self.assertEqual(self.client.patch(self.estado, {'estado_entrega':'CANCELADO'}, format='json').status_code, 200)
        self.pedido.refresh_from_db(); self.entrega.refresh_from_db()
        self.assertEqual(self.pedido.estado, 'CANCELADO')
        self.assertEqual(self.entrega.estado_entrega, 'CANCELADO')

    def test_cors_preflight(self):
        r = self.client.options(self.lista, HTTP_ORIGIN='http://localhost:5173', HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET', HTTP_ACCESS_CONTROL_REQUEST_HEADERS='authorization')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Access-Control-Allow-Origin'], '*')
