from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from .models import Categoria, Producto, Pedido, DetallePedido


class PagoPedidosFuncionalidadUnitariaTest(TestCase):
    """
    1. PRUEBAS DE FUNCIONALIDAD UNITARIA (SDGS-44 - Borrador base)
    Evalúan el cálculo del monto a pagar en Pedido y DetallePedido,
    y los cambios de estado asociados al cierre del pedido.
    """

    def setUp(self):
        self.categoria = Categoria.objects.create(nombre="Platos Fuertes")
        self.plato_1 = Producto.objects.create(
            nombre="Majadito Batido",
            categoria=self.categoria,
            precio=Decimal("35.00"),
            activo=True,
        )
        self.plato_2 = Producto.objects.create(
            nombre="Keperí al Horno",
            categoria=self.categoria,
            precio=Decimal("45.50"),
            activo=True,
        )

    def test_calculo_monto_total_a_pagar_pedido(self):
        """Verifica que pedido.total calcule correctamente la suma de todos los subtotales."""
        pedido = Pedido.objects.create(
            tipo=Pedido.TipoPedido.MESA,
            estado=Pedido.Estado.PENDIENTE,
            mesa="3",
            cliente_nombre="Carlos Méndez",
        )
        DetallePedido.objects.create(
            pedido=pedido,
            producto=self.plato_1,
            cantidad=2,
            precio_unitario=self.plato_1.precio,
        )
        DetallePedido.objects.create(
            pedido=pedido,
            producto=self.plato_2,
            cantidad=1,
            precio_unitario=self.plato_2.precio,
        )

        self.assertEqual(pedido.total, Decimal("115.50"))
        # TODO (SDGS-37): Verificar que el estado de pago inicie en False / PENDIENTE.

    def test_pedido_sin_detalles_tiene_total_cero(self):
        """Verifica que un pedido sin platos registrados reporte monto total igual a 0."""
        pedido = Pedido.objects.create()
        self.assertEqual(pedido.total, 0)

    def test_cambio_estado_pedido_para_cierre(self):
        """Verifica que el estado del pedido pueda actualizarse a ENTREGADO o CANCELADO."""
        pedido = Pedido.objects.create(estado=Pedido.Estado.PENDIENTE)

        pedido.estado = Pedido.Estado.ENTREGADO
        pedido.save()
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.Estado.ENTREGADO)
        # TODO (SDGS-37): Probar asignación de metodo_pago, pagado=True y fecha_pago.


class PagoPedidosIntegridadTest(TestCase):
    """
    2. PRUEBAS DE INTEGRIDAD (SDGS-44 - Borrador base)
    Evalúan la inmutabilidad del precio cobrado frente a cambios en el menú
    y la protección ante estados o identificadores inválidos.
    """

    def setUp(self):
        self.categoria = Categoria.objects.create(nombre="Especiales")
        self.producto = Producto.objects.create(
            nombre="Pacú Frito",
            categoria=self.categoria,
            precio=Decimal("50.00"),
            activo=True,
        )
        self.pedido = Pedido.objects.create(
            tipo=Pedido.TipoPedido.MESA,
            estado=Pedido.Estado.PENDIENTE,
            mesa="4",
            cliente_nombre="Sofía Vargas",
        )
        self.detalle = DetallePedido.objects.create(
            pedido=self.pedido,
            producto=self.producto,
            cantidad=2,
            precio_unitario=self.producto.precio,
        )

    def test_precio_historico_en_pedido_no_cambia_si_se_edita_producto(self):
        """Verifica que modificar el precio en el menú no altere el monto a pagar de un pedido ya registrado."""
        self.producto.precio = Decimal("70.00")
        self.producto.save()

        self.pedido.refresh_from_db()
        self.assertEqual(self.detalle.precio_unitario, Decimal("50.00"))
        self.assertEqual(self.pedido.total, Decimal("100.00"))

    def test_rechazo_estado_invalido_en_vista_cambiar_estado(self):
        """Verifica que enviar un estado no permitido por POST no modifique el pedido."""
        response = self.client.post(
            reverse("cambiar_estado_pedido", args=[self.pedido.id]),
            {"nuevo_estado": "ESTADO_INEXISTENTE"},
        )
        self.assertEqual(response.status_code, 302)
        self.pedido.refresh_from_db()
        self.assertEqual(self.pedido.estado, Pedido.Estado.PENDIENTE)
        # TODO (SDGS-37): Validar rechazo de metodo_pago inválido y bloqueo de pago en pedidos CANCELADO.

    def test_cambiar_estado_pedido_inexistente_retorna_404(self):
        """Verifica que intentar cerrar/actualizar un pedido inexistente devuelva HTTP 404."""
        response = self.client.post(
            reverse("cambiar_estado_pedido", args=[99999]),
            {"nuevo_estado": Pedido.Estado.ENTREGADO},
        )
        self.assertEqual(response.status_code, 404)


class PagoPedidosValidacionHistoriaUsuarioTest(TestCase):
    """
    3. PRUEBAS DE VALIDACIÓN DE HISTORIA DE USUARIO (SDGS-44 - Borrador base)
    Validan el control de montos, ingresos contabilizados y comprobante del pedido:
    'Como Responsable de Venta quiero registrar el pago del pedido para mantener el control de los pagos realizados.'
    """

    def setUp(self):
        self.categoria = Categoria.objects.create(nombre="Platos")
        self.plato = Producto.objects.create(
            nombre="Locro de Gallina",
            categoria=self.categoria,
            precio=Decimal("30.00"),
            activo=True,
        )

        self.pedido_entregado = Pedido.objects.create(
            tipo=Pedido.TipoPedido.MESA,
            estado=Pedido.Estado.ENTREGADO,
            mesa="1",
            cliente_nombre="Mario Paz",
        )
        DetallePedido.objects.create(
            pedido=self.pedido_entregado,
            producto=self.plato,
            cantidad=2,
            precio_unitario=self.plato.precio,
        )

        self.pedido_pendiente = Pedido.objects.create(
            tipo=Pedido.TipoPedido.LLEVAR,
            estado=Pedido.Estado.PENDIENTE,
            cliente_nombre="Elena Cruz",
        )
        DetallePedido.objects.create(
            pedido=self.pedido_pendiente,
            producto=self.plato,
            cantidad=3,
            precio_unitario=self.plato.precio,
        )

        self.pedido_cancelado = Pedido.objects.create(
            tipo=Pedido.TipoPedido.MESA,
            estado=Pedido.Estado.CANCELADO,
            mesa="6",
            cliente_nombre="Jorge Ruiz",
        )
        DetallePedido.objects.create(
            pedido=self.pedido_cancelado,
            producto=self.plato,
            cantidad=1,
            precio_unitario=self.plato.precio,
        )

    def test_control_ganancia_total_solo_contabiliza_pedidos_entregados(self):
        """Valida que la vista lista_pedidos sume en ganancia_total solo los pedidos ENTREGADO (60.00 Bs.)."""
        response = self.client.get(reverse("lista_pedidos"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "pedidos/listar_pedidos.html")
        self.assertEqual(response.context["ganancia_total"], Decimal("60.00"))
        self.assertContains(response, "Total de pedidos entregados:")
        self.assertContains(response, "60.00")
        # TODO (SDGS-37): Validar que solo se sumen pedidos marcados como pagados y probar filtro por pago.

    def test_visualizacion_total_a_pagar_en_detalle_pedido(self):
        """Valida que el detalle del pedido muestre el monto exacto 'Total a Pagar' en Bs."""
        response = self.client.get(reverse("detalle_pedido", args=[self.pedido_pendiente.id]))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "pedidos/order_detail.html")
        self.assertContains(response, "Total a Pagar")
        self.assertContains(response, "90.00 Bs.")

    def test_generacion_ticket_pdf_comprobante_pedido(self):
        """Valida que el sistema genere el comprobante PDF del pedido para respaldo del pago."""
        response = self.client.get(reverse("exportar_ticket_pdf", args=[self.pedido_entregado.id]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn(f'filename="ticket_{self.pedido_entregado.id}.pdf"', response["Content-Disposition"])