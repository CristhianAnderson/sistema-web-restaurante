from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Categoria, Producto, Pedido, DetallePedido


class ConsultaPedidosFuncionalidadUnitariaTest(TestCase):
    """
    1. PRUEBAS DE FUNCIONALIDAD UNITARIA
    Evalúan el comportamiento aislado de los modelos Pedido y DetallePedido:
    valores por defecto, formato de texto, relación inversa y cálculo de subtotales/totales.
    """

    def setUp(self):
        self.categoria = Categoria.objects.create(nombre="Platos Fuertes")
        self.majadito = Producto.objects.create(
            nombre="Majadito Batido",
            categoria=self.categoria,
            precio=Decimal("35.00"),
            activo=True,
        )
        self.keperi = Producto.objects.create(
            nombre="Keperí al Horno",
            categoria=self.categoria,
            precio=Decimal("45.00"),
            activo=True,
        )

    def test_creacion_pedido_valores_por_defecto(self):
        """Verifica que un pedido nuevo inicie como MESA, PENDIENTE, con fecha automática y total 0."""
        pedido = Pedido.objects.create()
        self.assertEqual(pedido.tipo, Pedido.TipoPedido.MESA)
        self.assertEqual(pedido.estado, Pedido.Estado.PENDIENTE)
        self.assertIsNotNone(pedido.fecha)
        self.assertEqual(pedido.total, 0)

    def test_detalle_pedido_subtotal_y_formato_str(self):
        """Verifica el cálculo de subtotal y la representación 'cantidad x producto' para cocina."""
        pedido = Pedido.objects.create(mesa="Mesa 3")
        detalle = DetallePedido.objects.create(
            pedido=pedido,
            producto=self.majadito,
            cantidad=3,
            precio_unitario=self.majadito.precio,
        )
        self.assertEqual(detalle.subtotal, Decimal("105.00"))
        self.assertEqual(str(detalle), "3 x Majadito Batido")

    def test_relacion_inversa_detalles_y_total_pedido(self):
        """Verifica que desde un pedido se recuperen todos los platos a preparar y su total exacto."""
        pedido = Pedido.objects.create(mesa="Mesa 1", cliente_nombre="Carlos López")
        DetallePedido.objects.create(
            pedido=pedido,
            producto=self.majadito,
            cantidad=2,
            precio_unitario=self.majadito.precio,
        )
        DetallePedido.objects.create(
            pedido=pedido,
            producto=self.keperi,
            cantidad=1,
            precio_unitario=self.keperi.precio,
        )

        self.assertEqual(pedido.detalles.count(), 2)
        self.assertEqual(pedido.total, Decimal("115.00"))

    def test_formato_str_pedido(self):
        """Verifica que __str__ de Pedido incluya el identificador y la fecha con hora."""
        pedido = Pedido.objects.create()
        esperado = f"Pedido #{pedido.id} - {pedido.fecha.strftime('%Y-%m-%d %H:%M')}"
        self.assertEqual(str(pedido), esperado)


class ConsultaPedidosIntegridadTest(TestCase):
    """
    2. PRUEBAS DE INTEGRIDAD
    Evalúan llaves foráneas obligatorias, reglas de borrado (CASCADE / PROTECT)
    y restricciones de dominio en estados, tipos y cantidades.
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
            mesa="2",
            cliente_nombre="Ana Torres",
        )

    def test_detalle_requiere_pedido_y_producto_obligatorios(self):
        """Verifica que no se pueda registrar un DetallePedido sin pedido o sin producto (FK NOT NULL)."""
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                DetallePedido.objects.create(
                    pedido=None,
                    producto=self.producto,
                    cantidad=1,
                    precio_unitario=self.producto.precio,
                )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                DetallePedido.objects.create(
                    pedido=self.pedido,
                    producto=None,
                    cantidad=1,
                    precio_unitario=Decimal("50.00"),
                )

    def test_eliminacion_en_cascada_de_detalles_al_borrar_pedido(self):
        """Verifica que on_delete=models.CASCADE elimine los detalles asociados al borrar un pedido."""
        detalle = DetallePedido.objects.create(
            pedido=self.pedido,
            producto=self.producto,
            cantidad=2,
            precio_unitario=self.producto.precio,
        )
        detalle_id = detalle.id

        self.pedido.delete()
        self.assertFalse(DetallePedido.objects.filter(pk=detalle_id).exists())

    def test_proteccion_eliminar_producto_presente_en_pedido(self):
        """Verifica que on_delete=models.PROTECT impida borrar un plato incluido en un pedido."""
        DetallePedido.objects.create(
            pedido=self.pedido,
            producto=self.producto,
            cantidad=1,
            precio_unitario=self.producto.precio,
        )

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.producto.delete()

    def test_validacion_dominio_estado_tipo_y_cantidad(self):
        """Verifica que full_clean() rechace estados/tipos no válidos y cantidades negativas."""
        pedido_invalido = Pedido(tipo="DELIVERY", estado="DESCONOCIDO")
        with self.assertRaises(ValidationError):
            pedido_invalido.full_clean()

        detalle_invalido = DetallePedido(
            pedido=self.pedido,
            producto=self.producto,
            cantidad=-2,
            precio_unitario=self.producto.precio,
        )
        with self.assertRaises(ValidationError):
            detalle_invalido.full_clean()


class ConsultaPedidosValidacionCocinaTest(TestCase):
    """
    3. PRUEBAS DE VALIDACIÓN DE HISTORIA DE USUARIO
    Validan el cumplimiento de:
    'Como Responsable de Cocina quiero consultar los pedidos para conocer los platos que debo preparar.'
    """

    def setUp(self):
        self.cat_platos = Categoria.objects.create(nombre="Platos")
        self.plato_1 = Producto.objects.create(
            nombre="Majadito Batido",
            categoria=self.cat_platos,
            precio=Decimal("35.00"),
            activo=True,
        )
        self.plato_2 = Producto.objects.create(
            nombre="Locro de Gallina",
            categoria=self.cat_platos,
            precio=Decimal("30.00"),
            activo=True,
        )

        self.pedido_pendiente = Pedido.objects.create(
            tipo=Pedido.TipoPedido.MESA,
            estado=Pedido.Estado.PENDIENTE,
            mesa="5",
            cliente_nombre="Luis Rojas",
        )
        DetallePedido.objects.create(
            pedido=self.pedido_pendiente,
            producto=self.plato_1,
            cantidad=2,
            precio_unitario=self.plato_1.precio,
        )
        DetallePedido.objects.create(
            pedido=self.pedido_pendiente,
            producto=self.plato_2,
            cantidad=1,
            precio_unitario=self.plato_2.precio,
        )

        self.pedido_preparando = Pedido.objects.create(
            tipo=Pedido.TipoPedido.LLEVAR,
            estado=Pedido.Estado.PREPARANDO,
            mesa=None,
            cliente_nombre=None,
        )
        DetallePedido.objects.create(
            pedido=self.pedido_preparando,
            producto=self.plato_2,
            cantidad=3,
            precio_unitario=self.plato_2.precio,
        )

        self.pedido_entregado = Pedido.objects.create(
            tipo=Pedido.TipoPedido.MESA,
            estado=Pedido.Estado.ENTREGADO,
            mesa="8",
            cliente_nombre="María Paz",
        )
        DetallePedido.objects.create(
            pedido=self.pedido_entregado,
            producto=self.plato_1,
            cantidad=1,
            precio_unitario=self.plato_1.precio,
        )

        # Ajustar timestamps para verificar ordenamiento descendente (-fecha)
        ahora = timezone.now()
        Pedido.objects.filter(pk=self.pedido_entregado.pk).update(fecha=ahora - timedelta(hours=3))
        Pedido.objects.filter(pk=self.pedido_pendiente.pk).update(fecha=ahora - timedelta(hours=1))
        Pedido.objects.filter(pk=self.pedido_preparando.pk).update(fecha=ahora)

    def test_consulta_lista_pedidos_vacia(self):
        """Valida el mensaje en pantalla cuando no existen pedidos bajo el filtro actual."""
        Pedido.objects.all().delete()
        response = self.client.get(reverse("lista_pedidos"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "pedidos/listar_pedidos.html")
        self.assertContains(response, "No hay pedidos registrados con el filtro actual.")

    def test_consulta_lista_pedidos_orden_y_datos_operativos(self):
        """Valida que la consulta muestre pedidos ordenados por fecha reciente, mesa/tipo y estado."""
        response = self.client.get(reverse("lista_pedidos"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "pedidos/listar_pedidos.html")

        pedidos = list(response.context["pedidos"])
        self.assertEqual(
            pedidos,
            [self.pedido_preparando, self.pedido_pendiente, self.pedido_entregado],
        )
        self.assertContains(response, "Mesa 5")
        self.assertContains(response, "Para llevar")
        self.assertContains(response, "Consumidor Final")
        self.assertContains(response, "Pendiente")
        self.assertContains(response, "Preparando")

    def test_filtro_pedidos_por_estado_y_tipo_para_cocina(self):
        """Valida que cocina pueda filtrar por estado (PENDIENTE/PREPARANDO) y tipo (MESA/LLEVAR)."""
        resp_pendientes = self.client.get(reverse("lista_pedidos"), {"estado": "PENDIENTE"})
        self.assertEqual(resp_pendientes.status_code, 200)
        self.assertEqual(list(resp_pendientes.context["pedidos"]), [self.pedido_pendiente])

        resp_llevar = self.client.get(
            reverse("lista_pedidos"),
            {"estado": "PREPARANDO", "tipo": "LLEVAR"},
        )
        self.assertEqual(resp_llevar.status_code, 200)
        self.assertEqual(list(resp_llevar.context["pedidos"]), [self.pedido_preparando])
        self.assertNotIn(self.pedido_entregado, resp_llevar.context["pedidos"])

    def test_consulta_detalle_pedido_muestra_platos_y_cantidades_a_preparar(self):
        """Valida que el detalle del pedido muestre exactamente los platos, cantidades y mesa/cliente."""
        response = self.client.get(reverse("detalle_pedido", args=[self.pedido_pendiente.id]))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "pedidos/order_detail.html")
        self.assertContains(response, f"Pedido #{self.pedido_pendiente.id}")
        self.assertContains(response, "Luis Rojas")
        self.assertContains(response, "Número 5")
        self.assertContains(response, "Majadito Batido")
        self.assertContains(response, "Locro de Gallina")
        self.assertContains(response, "70.00 Bs.")
        self.assertContains(response, "100.00 Bs.")

    def test_consulta_detalle_pedido_modal_ajax_y_pedido_inexistente(self):
        """Valida la vista rápida AJAX usada desde el listado y el error 404 para IDs inexistentes."""
        resp_ajax = self.client.get(
            reverse("detalle_pedido", args=[self.pedido_pendiente.id]),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(resp_ajax.status_code, 200)
        self.assertTemplateUsed(resp_ajax, "pedidos/includes/modal_detalle_body.html")
        self.assertEqual(resp_ajax.context["pedido"], self.pedido_pendiente)

        resp_404 = self.client.get(reverse("detalle_pedido", args=[99999]))
        self.assertEqual(resp_404.status_code, 404)