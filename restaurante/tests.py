from django.test import TestCase
from django.urls import reverse
from .models import Categoria, Producto


class ConsultaMenuTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.bebidas = Categoria.objects.create(nombre='Bebidas')
        cls.platos = Categoria.objects.create(nombre='Platos')
        cls.cola = Producto.objects.create(nombre='Cola', categoria=cls.bebidas, precio='12.00', activo=True)
        cls.pollo = Producto.objects.create(nombre='Pollo al horno', categoria=cls.platos, precio='25.50', activo=False)

    def test_menu_muestra_disponibles_y_no_disponibles(self):
        response = self.client.get(reverse('consultar_menu'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Cola')
        self.assertContains(response, 'Pollo al horno')
        self.assertContains(response, 'No disponible')
        self.assertEqual(response.context['resumen']['total'], 2)

    def test_filtrar_por_categoria(self):
        response = self.client.get(reverse('consultar_menu'), {'categoria': self.bebidas.pk})
        self.assertEqual(list(response.context['productos']), [self.cola])

    def test_buscar_por_nombre_o_categoria(self):
        response = self.client.get(reverse('consultar_menu'), {'q': 'horno'})
        self.assertEqual(list(response.context['productos']), [self.pollo])
        response = self.client.get(reverse('consultar_menu'), {'q': 'bebidas'})
        self.assertEqual(list(response.context['productos']), [self.cola])

    def test_filtrar_por_disponibilidad(self):
        response = self.client.get(reverse('consultar_menu'), {'disponibilidad': 'disponibles'})
        self.assertEqual(list(response.context['productos']), [self.cola])
        response = self.client.get(reverse('consultar_menu'), {'disponibilidad': 'no_disponibles'})
        self.assertEqual(list(response.context['productos']), [self.pollo])

    def test_estado_vacio_con_filtros(self):
        response = self.client.get(reverse('consultar_menu'), {'q': 'sin coincidencias'})
        self.assertContains(response, 'No se encontraron platos')

    def test_valores_de_filtro_invalidos_no_rompen_la_pagina(self):
        response = self.client.get(reverse('consultar_menu'), {'categoria': 'abc', 'disponibilidad': 'invalid'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['cantidad_resultados'], 2)

    def test_dashboard_tiene_acceso_visible_a_consultar_menu(self):
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ver menú y disponibilidad')
        self.assertContains(response, 'href="' + reverse('consultar_menu') + '"')


# SDGS-14: validación de las clases de negocio y de su integración con pedidos.
from django.core.exceptions import ValidationError
from django.db import transaction
from decimal import Decimal
from .forms import DetallePedidoForm
from .models import Pedido, DetallePedido
from .negocio.menu import ConsultaMenu, FiltrosMenu, SeleccionPlatos


class NegocioMenuTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.bebidas = Categoria.objects.create(nombre='Bebidas')
        cls.platillos = Categoria.objects.create(nombre='Platillos')
        cls.agua = Producto.objects.create(nombre='Agua', categoria=cls.bebidas, precio='8.00', activo=True)
        cls.pollo = Producto.objects.create(nombre='Pollo al horno', categoria=cls.platillos, precio='25.00', activo=True)
        cls.sopa = Producto.objects.create(nombre='Sopa', categoria=cls.platillos, precio='17.00', activo=False)

    def test_consulta_por_nombre_categoria_y_estado(self):
        filtros = FiltrosMenu.desde_parametros({
            'q': 'platillos', 'categoria': str(self.platillos.pk), 'disponibilidad': 'disponibles'
        })
        productos, resumen = ConsultaMenu.consultar(filtros)
        self.assertEqual(list(productos), [self.pollo])
        self.assertEqual(resumen, {'total': 2, 'disponibles': 1, 'no_disponibles': 1})

    def test_disponibles_para_pedido_excluye_inactivos(self):
        self.assertEqual(set(ConsultaMenu.disponibles_para_pedido()), {self.agua, self.pollo})
        self.assertNotIn(self.sopa, ConsultaMenu.disponibles_para_pedido())

    def test_filtros_invalidos_se_normalizan(self):
        filtros = FiltrosMenu.desde_parametros({
            'q': '  sopa  ', 'categoria': '1' * 100, 'disponibilidad': 'cualquier cosa'
        })
        self.assertEqual(filtros.busqueda, 'sopa')
        self.assertEqual(filtros.categoria_id, '')
        self.assertEqual(filtros.disponibilidad, 'todos')

    def test_seleccion_individual_rechaza_plato_inactivo(self):
        with self.assertRaisesMessage(ValidationError, 'no está disponible'):
            SeleccionPlatos.validar_producto(self.sopa)
        self.assertEqual(SeleccionPlatos.validar_producto(self.pollo), self.pollo)

    def test_cantidad_debe_ser_entera_positiva(self):
        for cantidad in (0, -1, 1.5, None, True):
            with self.subTest(cantidad=cantidad):
                with self.assertRaises(ValidationError):
                    SeleccionPlatos.validar_cantidad(cantidad)
        self.assertEqual(SeleccionPlatos.validar_cantidad(2), 2)

    def test_seleccion_se_revalida_cuando_cambia_disponibilidad(self):
        # Estaba disponible al abrir la pantalla, pero se desactiva antes de guardar.
        self.assertIn(self.pollo, ConsultaMenu.disponibles_para_pedido())
        self.pollo.activo = False
        self.pollo.save(update_fields=['activo'])
        with transaction.atomic():
            with self.assertRaisesMessage(ValidationError, 'ya no están disponibles'):
                SeleccionPlatos.validar_antes_de_guardar([(self.pollo.pk, 1)])

    def test_seleccion_multiple_disponible_y_productos_inexistentes(self):
        with transaction.atomic():
            SeleccionPlatos.validar_antes_de_guardar([(self.agua.pk, 2), (self.pollo.pk, 1)])
            with self.assertRaises(ValidationError):
                SeleccionPlatos.validar_antes_de_guardar([(self.agua.pk, 2), (99999999, 1)])

    def test_seleccion_vacia_es_rechazada(self):
        with self.assertRaisesMessage(ValidationError, 'al menos un producto'):
            SeleccionPlatos.validar_antes_de_guardar([])

    def test_detalle_formulario_rechaza_inactivo(self):
        formulario = DetallePedidoForm(data={
            'producto': self.sopa.pk, 'cantidad': 1, 'precio_unitario': '0'
        })
        self.assertFalse(formulario.is_valid())
        self.assertIn('producto', formulario.errors)
        self.assertIn('no está disponible', str(formulario.errors))


class SeleccionPedidoIntegracionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.categoria = Categoria.objects.create(nombre='Menú')
        cls.disponible = Producto.objects.create(nombre='Hamburguesa', categoria=cls.categoria, precio='20.00', activo=True)
        cls.inactivo = Producto.objects.create(nombre='Pasta', categoria=cls.categoria, precio='15.00', activo=False)

    def datos_pedido(self, producto, cantidad='2'):
        return {
            'tipo': Pedido.TipoPedido.MESA,
            'estado': Pedido.Estado.PENDIENTE,
            'mesa': '4',
            'cliente_nombre': 'Cliente de prueba',
            'detalles-TOTAL_FORMS': '1',
            'detalles-INITIAL_FORMS': '0',
            'detalles-MIN_NUM_FORMS': '0',
            'detalles-MAX_NUM_FORMS': '1000',
            'detalles-0-producto': str(producto.pk),
            'detalles-0-cantidad': cantidad,
            'detalles-0-precio_unitario': '0',
        }

    def test_selector_solo_ofrece_platos_activos(self):
        respuesta = self.client.get(reverse('crear_pedido'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, '<option value="%s"' % self.disponible.pk)
        self.assertNotContains(respuesta, '<option value="%s"' % self.inactivo.pk)

    def test_registra_pedido_si_plato_esta_disponible(self):
        respuesta = self.client.post(reverse('crear_pedido'), self.datos_pedido(self.disponible))
        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(Pedido.objects.count(), 1)
        detalle = DetallePedido.objects.get()
        self.assertEqual(detalle.producto, self.disponible)
        self.assertEqual(detalle.cantidad, 2)
        self.assertEqual(detalle.precio_unitario, Decimal('20.00'))

    def test_rechaza_envio_manual_de_plato_no_disponible(self):
        respuesta = self.client.post(reverse('crear_pedido'), self.datos_pedido(self.inactivo))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(Pedido.objects.count(), 0)
        self.assertEqual(DetallePedido.objects.count(), 0)
        self.assertIn('no está disponible', str(respuesta.context['formset'].errors))

    def test_cambio_de_disponibilidad_antes_de_enviar(self):
        self.client.get(reverse('crear_pedido'))
        self.disponible.activo = False
        self.disponible.save(update_fields=['activo'])
        respuesta = self.client.post(reverse('crear_pedido'), self.datos_pedido(self.disponible))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(Pedido.objects.count(), 0)
        self.assertEqual(DetallePedido.objects.count(), 0)

    def test_cantidad_cero_impide_crear_pedido(self):
        respuesta = self.client.post(reverse('crear_pedido'), self.datos_pedido(self.disponible, cantidad='0'))
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(Pedido.objects.count(), 0)
