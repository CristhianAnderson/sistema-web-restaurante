"""SDGS-56: consulta y mantenimiento manual de disponibilidad de productos."""
from decimal import Decimal
from django.test import TestCase
from django.urls import reverse
from .models import Categoria, Producto, Pedido, DetallePedido
from .negocio.menu import ConsultaMenu


class ConsultaProductosSDGS56Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.bebidas = Categoria.objects.create(nombre='Bebidas')
        cls.platos = Categoria.objects.create(nombre='Platos')
        cls.cola = Producto.objects.create(nombre='Coca-Cola', categoria=cls.bebidas, precio='12.00')
        cls.pollo = Producto.objects.create(nombre='Pollo al horno', categoria=cls.platos, precio='15.00', activo=False)

    def lista(self, **params):
        return self.client.get(reverse('lista_productos'), params)

    def test_listado_y_resumen_general(self):
        r = self.lista()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['resumen'], {'total': 2, 'disponibles': 1, 'no_disponibles': 1})
        self.assertContains(r, 'Consulta de productos')
        self.assertContains(r, 'No disponible')
        self.assertContains(r, reverse('editar_producto', args=[self.pollo.pk]))
        self.assertContains(r, reverse('eliminar_producto', args=[self.pollo.pk]))
        self.assertContains(r, reverse('crear_producto'))

    def test_busqueda_sin_distinguir_mayusculas(self):
        self.assertEqual(list(self.lista(q='HORNO').context['productos']), [self.pollo])

    def test_filtro_categoria_y_resumen_global(self):
        r = self.lista(categoria=self.platos.pk)
        self.assertEqual(list(r.context['productos']), [self.pollo])
        self.assertEqual(r.context['resumen']['total'], 2)
        self.assertEqual([x['nombre'] for x in r.context['enlaces_categorias'] if x['seleccionada']], ['Platos'])

    def test_combinacion_busqueda_categoria(self):
        r = self.lista(q='Coca', categoria=self.platos.pk)
        self.assertEqual(list(r.context['productos']), [])
        self.assertContains(r, 'No se encontraron productos')
        self.assertContains(r, 'Limpiar filtros')

    def test_categorias_preservan_busqueda(self):
        r = self.lista(q='Coca-Cola', categoria=self.platos.pk)
        self.assertIn('q=Coca-Cola', r.context['enlaces_categorias'][0]['url'])
        self.assertNotIn('categoria=', r.context['enlaces_categorias'][0]['url'])

    def test_filtro_invalido_y_categoria_inexistente(self):
        self.assertEqual(self.lista(categoria='abc').context['productos'].count(), 2)
        self.assertEqual(self.lista(categoria='999999').context['productos'].count(), 0)

    def test_editar_datos_y_activar(self):
        r = self.client.post(reverse('editar_producto', args=[self.pollo.pk]), {
            'nombre': 'Pollo especial', 'categoria': self.bebidas.pk, 'precio': '20.00', 'activo': 'on'})
        self.assertRedirects(r, reverse('lista_productos'))
        self.pollo.refresh_from_db()
        self.assertEqual(self.pollo.nombre, 'Pollo especial')
        self.assertEqual(self.pollo.categoria_id, self.bebidas.pk)
        self.assertEqual(self.pollo.precio, Decimal('20.00'))
        self.assertTrue(self.pollo.activo)
        self.assertIn(self.pollo, ConsultaMenu.disponibles_para_pedido())
        self.assertEqual(self.lista().context['resumen']['disponibles'], 2)

    def test_desactivar_manualmente(self):
        r = self.client.post(reverse('editar_producto', args=[self.cola.pk]), {
            'nombre': self.cola.nombre, 'categoria': self.bebidas.pk, 'precio': '12.00'})
        self.assertRedirects(r, reverse('lista_productos'))
        self.cola.refresh_from_db()
        self.assertFalse(self.cola.activo)
        self.assertNotIn(self.cola, ConsultaMenu.disponibles_para_pedido())
        self.assertEqual(self.lista().context['resumen']['no_disponibles'], 2)

    def test_datos_invalidos_no_guardan(self):
        r = self.client.post(reverse('editar_producto', args=[self.cola.pk]), {
            'nombre': 'Modificado', 'categoria': self.bebidas.pk, 'precio': '-1.00'})
        self.assertContains(r, 'El precio no puede ser negativo.')
        self.cola.refresh_from_db()
        self.assertEqual(self.cola.nombre, 'Coca-Cola')
        self.assertTrue(self.cola.activo)

    def test_eliminar_requiere_post(self):
        url = reverse('eliminar_producto', args=[self.cola.pk])
        self.assertContains(self.client.get(url), 'Confirmar eliminación')
        self.assertTrue(Producto.objects.filter(pk=self.cola.pk).exists())
        self.assertRedirects(self.client.post(url), reverse('lista_productos'))
        self.assertFalse(Producto.objects.filter(pk=self.cola.pk).exists())
        self.assertEqual(self.lista().context['resumen']['total'], 1)

    def test_eliminacion_protegida_get_y_post(self):
        pedido = Pedido.objects.create()
        detalle = DetallePedido.objects.create(pedido=pedido, producto=self.cola, cantidad=1, precio_unitario='12.00')
        url = reverse('eliminar_producto', args=[self.cola.pk])
        self.assertContains(self.client.get(url), 'Eliminación bloqueada')
        self.assertContains(self.client.post(url), 'Eliminación bloqueada')
        self.assertTrue(Producto.objects.filter(pk=self.cola.pk).exists())
        self.assertTrue(DetallePedido.objects.filter(pk=detalle.pk).exists())

    def test_crear_producto_original_se_conserva(self):
        r = self.client.post(reverse('crear_producto'), {
            'nombre': 'Jugo', 'categoria': self.bebidas.pk, 'precio': '9.00', 'activo': 'on'})
        self.assertRedirects(r, reverse('lista_productos'))
        self.assertTrue(Producto.objects.filter(nombre='Jugo', activo=True).exists())
