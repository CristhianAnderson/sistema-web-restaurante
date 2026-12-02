"""SDGS-14: lógica de negocio para consultar y seleccionar platos.

La disponibilidad se basa en Producto.activo. No se presume un inventario
con cantidades: el esquema existente no tiene existencias ni movimientos.
"""

from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db.models import Count, Q

from restaurante.models import Categoria, Producto


@dataclass(frozen=True)
class FiltrosMenu:
    """Criterios normalizados para consultar el catálogo."""

    busqueda: str = ''
    categoria_id: str = ''
    disponibilidad: str = 'todos'

    @classmethod
    def desde_parametros(cls, parametros):
        busqueda = str(parametros.get('q', '')).strip()[:100]
        categoria_id = str(parametros.get('categoria', '')).strip()
        # Evitar que entradas no numéricas o de tamaño excesivo lleguen al ORM.
        if not (categoria_id.isascii() and categoria_id.isdecimal() and len(categoria_id) <= 15):
            categoria_id = ''
        disponibilidad = parametros.get('disponibilidad', 'todos')
        if disponibilidad not in ('todos', 'disponibles', 'no_disponibles'):
            disponibilidad = 'todos'
        return cls(busqueda, categoria_id, disponibilidad)


class ConsultaMenu:
    """Consultas del menú independientes de la vista y del HTML."""

    @staticmethod
    def categorias():
        return Categoria.objects.order_by('nombre', 'pk')

    @staticmethod
    def consultar(filtros=None):
        """Retorna (productos filtrados, resumen antes del filtro de disponibilidad).

        El resumen mantiene la semántica de la pantalla SDGS-11: considera
        búsqueda y categoría, pero no descuenta el filtro de disponibilidad.
        """
        filtros = filtros or FiltrosMenu()
        consulta = Producto.objects.select_related('categoria')
        if filtros.categoria_id:
            consulta = consulta.filter(categoria_id=filtros.categoria_id)
        if filtros.busqueda:
            consulta = consulta.filter(
                Q(nombre__icontains=filtros.busqueda) |
                Q(categoria__nombre__icontains=filtros.busqueda)
            )

        resumen = consulta.aggregate(
            total=Count('pk'),
            disponibles=Count('pk', filter=Q(activo=True)),
            no_disponibles=Count('pk', filter=Q(activo=False)),
        )
        if filtros.disponibilidad == 'disponibles':
            consulta = consulta.filter(activo=True)
        elif filtros.disponibilidad == 'no_disponibles':
            consulta = consulta.filter(activo=False)
        return consulta.order_by('categoria__nombre', 'nombre', 'pk'), resumen

    @staticmethod
    def disponibles_para_pedido():
        """Platos habilitados para seleccionar al registrar una comanda."""
        return Producto.objects.filter(activo=True).order_by('categoria__nombre', 'nombre', 'pk')


class SeleccionPlatos:
    """Valida selección y disponibilidad actual antes de guardar pedidos."""

    @staticmethod
    def validar_producto(producto):
        """Validación individual al interpretar un formulario de pedido."""
        if producto is not None and not producto.activo:
            raise ValidationError(
                'El plato seleccionado no está disponible en este momento.'
            )
        return producto

    @staticmethod
    def validar_cantidad(cantidad):
        if not isinstance(cantidad, int) or isinstance(cantidad, bool) or cantidad < 1:
            raise ValidationError('La cantidad debe ser mayor que cero.')
        return cantidad

    @staticmethod
    def validar_antes_de_guardar(detalles):
        """Revalida desde la BD; ejecutar dentro de transaction.atomic().

        ``detalles`` recibe pares (producto_id, cantidad). select_for_update
        bloquea las filas cuando el motor de BD lo soporta. En SQLite esta
        operación no ofrece bloqueo por fila; sí se reconsulta al guardar.
        """
        items = list(detalles)
        if not items:
            raise ValidationError('Debe agregar al menos un producto al pedido.')

        ids = set()
        for producto_id, cantidad in items:
            SeleccionPlatos.validar_cantidad(cantidad)
            ids.add(producto_id)

        disponibles = set(
            Producto.objects.select_for_update()
            .filter(pk__in=ids, activo=True)
            .values_list('pk', flat=True)
        )
        if ids != disponibles:
            raise ValidationError(
                'Uno o más platos seleccionados ya no están disponibles. '
                'Actualice el pedido y elija platos disponibles.'
            )
