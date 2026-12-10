from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from .forms import DetallePedidoForm
from .models import Categoria, Producto, Pedido, DetallePedido
from .negocio.menu import ConsultaMenu, FiltrosMenu, SeleccionPlatos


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


# ----- Pruebas SDGS-1 (Unitarias, Integridad y Validación) -----
class MenuFuncionalidadUnitariaTest(TestCase):
    """
    1. PRUEBAS DE FUNCIONALIDAD UNITARIA
    Evalúan de forma aislada la creación, valores por defecto, formato de texto
    y cambios de estado de disponibilidad en los modelos Categoria y Producto.
    """

    def setUp(self):
        self.categoria = Categoria.objects.create(
            nombre="Platos Fuertes",
            descripcion="Especialidades principales de la casa"
        )

    def test_creacion_categoria_y_representacion_str(self):
        """Verifica que la categoría almacene sus atributos y retorne su nombre en __str__."""
        self.assertEqual(self.categoria.nombre, "Platos Fuertes")
        self.assertEqual(self.categoria.descripcion, "Especialidades principales de la casa")
        self.assertEqual(str(self.categoria), "Platos Fuertes")

    def test_producto_disponible_por_defecto(self):
        """Verifica que al crear un plato sin definir 'activo', quede disponible (True) por defecto."""
        producto = Producto.objects.create(
            nombre="Majadito Batido",
            categoria=self.categoria,
            precio=Decimal("35.00")
        )
        self.assertTrue(producto.activo)
        self.assertEqual(producto.precio, Decimal("35.00"))

    def test_formato_str_producto(self):
        """Verifica que el método __str__ de Producto devuelva el formato 'Nombre (Precio Bs.)'."""
        producto = Producto.objects.create(
            nombre="Keperí al Horno",
            categoria=self.categoria,
            precio=Decimal("45.50")
        )
        self.assertEqual(str(producto), "Keperí al Horno (45.50 Bs.)")

    def test_cambio_estado_disponibilidad_producto(self):
        """Verifica la transición de disponibilidad de un plato (Activo <-> Inactivo)."""
        producto = Producto.objects.create(
            nombre="Pacú Frito",
            categoria=self.categoria,
            precio=Decimal("50.00"),
            activo=True
        )
        # Marcar como agotado / inactivo
        producto.activo = False
        producto.save()
        producto.refresh_from_db()
        self.assertFalse(producto.activo)

        # Rehabilitar disponibilidad en el menú
        producto.activo = True
        producto.save()
        producto.refresh_from_db()
        self.assertTrue(producto.activo)

    def test_relacion_inversa_categoria_productos(self):
        """Verifica el acceso a los platos desde la categoría mediante related_name='productos'."""
        Producto.objects.create(
            nombre="Pique Macho",
            categoria=self.categoria,
            precio=Decimal("60.00"),
            activo=True
        )
        Producto.objects.create(
            nombre="Charque",
            categoria=self.categoria,
            precio=Decimal("45.00"),
            activo=False
        )
        self.assertEqual(self.categoria.productos.count(), 2)
        self.assertEqual(self.categoria.productos.filter(activo=True).count(), 1)


class MenuIntegridadBaseDatosTest(TestCase):
    """
    2. PRUEBAS DE INTEGRIDAD
    Evalúan las restricciones relacionales de la base de datos: unicidad (UK),
    obligatoriedad de llaves foráneas (NOT NULL) y protección contra borrado (PROTECT).
    """

    def setUp(self):
        self.categoria = Categoria.objects.create(nombre="Bebidas")
        self.producto = Producto.objects.create(
            nombre="Chicha de Maíz",
            categoria=self.categoria,
            precio=Decimal("10.00"),
            activo=True
        )

    def test_unicidad_nombre_categoria(self):
        """Verifica que no se permitan dos categorías con el mismo nombre (unique=True)."""
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Categoria.objects.create(nombre="Bebidas")

    def test_producto_requiere_categoria_obligatoria(self):
        """Verifica que no se pueda registrar un producto sin categoría asignada (FK NOT NULL)."""
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Producto.objects.create(
                    nombre="Plato Sin Categoría",
                    categoria=None,
                    precio=Decimal("25.00")
                )

    def test_proteccion_eliminar_categoria_con_productos(self):
        """Verifica que on_delete=models.PROTECT impida borrar una categoría que tiene platos asociados."""
        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.categoria.delete()

    def test_proteccion_eliminar_producto_asociado_a_pedido(self):
        """Verifica que on_delete=models.PROTECT impida eliminar un plato que figura en un DetallePedido."""
        pedido = Pedido.objects.create(
            tipo=Pedido.TipoPedido.MESA,
            estado=Pedido.Estado.PENDIENTE,
            mesa="Mesa 4",
            cliente_nombre="Cliente Prueba"
        )
        DetallePedido.objects.create(
            pedido=pedido,
            producto=self.producto,
            cantidad=2,
            precio_unitario=self.producto.precio
        )

        with self.assertRaises(ProtectedError):
            with transaction.atomic():
                self.producto.delete()


class MenuValidacionHistoriaUsuarioTest(TestCase):
    """
    3. PRUEBAS DE VALIDACIÓN (SDGS-1)
    Validan el cumplimiento de la Historia de Usuario:
    'Como Responsable de Venta quiero consultar el menú para conocer los platos
    disponibles y brindar información al cliente.'
    """

    def setUp(self):
        self.cat_platos = Categoria.objects.create(nombre="Especiales")
        self.cat_bebidas = Categoria.objects.create(nombre="Refrescos")

        self.plato_disponible = Producto.objects.create(
            nombre="Locro de Gallina",
            categoria=self.cat_platos,
            precio=Decimal("30.00"),
            activo=True
        )
        self.plato_agotado = Producto.objects.create(
            nombre="Sudado de Surubí",
            categoria=self.cat_platos,
            precio=Decimal("55.00"),
            activo=False
        )

    def test_consulta_menu_sin_productos_registrados(self):
        """Valida que cuando el menú está vacío se informe adecuadamente en la interfaz."""
        Producto.objects.all().delete()
        response = self.client.get(reverse('lista_productos'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'productos/lista_productos.html')
        self.assertContains(response, "Aún no tienes productos registrados.")

    def test_consulta_menu_visualiza_informacion_y_disponibilidad(self):
        """
        Valida que el Responsable de Venta pueda consultar el catálogo y visualizar
        nombre, categoría, precio en Bs. y estado ('Activo' / 'Inactivo') de cada plato.
        """
        response = self.client.get(reverse('lista_productos'))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'productos/lista_productos.html')

        # Verificar que ambos platos llegan en el contexto de la vista
        productos_contexto = list(response.context['productos'])
        self.assertIn(self.plato_disponible, productos_contexto)
        self.assertIn(self.plato_agotado, productos_contexto)

        # Verificar información para brindar al cliente en el HTML renderizado
        self.assertContains(response, "Locro de Gallina")
        self.assertContains(response, "Sudado de Surubí")
        self.assertContains(response, "Especiales")
        self.assertContains(response, "30.00 Bs.")
        self.assertContains(response, "55.00 Bs.")

        # Verificar indicadores visuales de disponibilidad (badges)
        self.assertContains(response, "Activo")
        self.assertContains(response, "badge-active")
        self.assertContains(response, "Inactivo")
        self.assertContains(response, "badge-inactive")

    def test_filtro_exclusivo_platos_disponibles_en_toma_de_pedido(self):
        """
        Valida que al pasar a la creación de un pedido ('crear_pedido') solo se habiliten
        en el contexto los platos disponibles (activo=True).
        """
        response = self.client.get(reverse('crear_pedido'))

        self.assertEqual(response.status_code, 200)
        productos_disponibles = list(response.context['productos'])

        self.assertIn(self.plato_disponible, productos_disponibles)
        self.assertNotIn(self.plato_agotado, productos_disponibles)