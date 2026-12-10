from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.core.exceptions import ValidationError
from .negocio.menu import ConsultaMenu, FiltrosMenu, SeleccionPlatos
from django.contrib import messages
from django.utils import timezone  # #limbus delibery

from .models import Pedido, Producto, EntregaDelivery  # #limbus delibery
from .forms import PedidoForm, DetallePedidoFormSet

from .models import Categoria, Producto
from .forms import CategoriaForm, ProductoForm

# ----- Consulta de menú (SDGS-11 + negocio SDGS-14) -----
from urllib.parse import urlencode


def consultar_menu(request):
    """Presentación del catálogo; reglas y filtros centralizados en ConsultaMenu."""
    filtros = FiltrosMenu.desde_parametros(request.GET)
    categorias = list(ConsultaMenu.categorias())
    productos, resumen = ConsultaMenu.consultar(filtros)
    cantidad_resultados = productos.count()

    ruta = reverse('consultar_menu')

    def url_categoria(pk):
        params = {}
        if filtros.busqueda:
            params['q'] = filtros.busqueda
        if pk is not None:
            params['categoria'] = str(pk)
        if filtros.disponibilidad != 'todos':
            params['disponibilidad'] = filtros.disponibilidad
        return ruta + ('?' + urlencode(params) if params else '')

    enlaces_categorias = [
        {'nombre': 'Todas las categorías', 'url': url_categoria(None), 'seleccionada': not filtros.categoria_id}
    ] + [
        {'nombre': c.nombre, 'url': url_categoria(c.pk), 'seleccionada': str(c.pk) == filtros.categoria_id}
        for c in categorias
    ]

    return render(request, 'menu/consultar_menu.html', {
        'productos': productos,
        'categorias': categorias,
        'enlaces_categorias': enlaces_categorias,
        'busqueda': filtros.busqueda,
        'categoria_id': filtros.categoria_id,
        'disponibilidad': filtros.disponibilidad,
        'resumen': resumen,
        'cantidad_resultados': cantidad_resultados,
    })

# ----- Categoría -----
def lista_categorias(request):
    categorias = Categoria.objects.all()
    return render(request, 'categorias/lista_categorias.html', {'categorias': categorias})

def crear_categoria(request):
    if request.method == "POST":
        form = CategoriaForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Categoría creada correctamente")
            return redirect('lista_categorias')
    else:
        form = CategoriaForm()
    return render(request, 'categorias/crear_categoria.html', {'form': form})

# ----- Producto -----
def lista_productos(request):
    # SDGS-56: consulta del catálogo con disponibilidad manual.
    filtros = FiltrosMenu.desde_parametros(request.GET)
    filtros = FiltrosMenu(busqueda=filtros.busqueda, categoria_id=filtros.categoria_id)
    productos, _ = ConsultaMenu.consultar(filtros)
    _, resumen = ConsultaMenu.consultar()
    categorias = list(ConsultaMenu.categorias())
    ruta = reverse('lista_productos')

    def url_categoria(pk=None):
        params = {}
        if filtros.busqueda:
            params['q'] = filtros.busqueda
        if pk is not None:
            params['categoria'] = str(pk)
        return ruta + ('?' + urlencode(params) if params else '')

    enlaces_categorias = [
        {'nombre': 'Todos', 'url': url_categoria(), 'seleccionada': not filtros.categoria_id},
    ] + [
        {'nombre': c.nombre, 'url': url_categoria(c.pk),
         'seleccionada': filtros.categoria_id == str(c.pk)}
        for c in categorias
    ]
    return render(request, 'productos/lista_productos.html', {
        'productos': productos, 'resumen': resumen, 'categorias': categorias,
        'enlaces_categorias': enlaces_categorias, 'busqueda': filtros.busqueda,
        'categoria_id': filtros.categoria_id,
    })

def gestionar_producto(request, pk=None):

    is_editing = pk is not None
    
  
    producto = get_object_or_404(Producto, pk=pk) if is_editing else Producto()
    
    if request.method == "POST":
       
        form = ProductoForm(request.POST, instance=producto)
        
        if form.is_valid():
            form.save()
            if is_editing:
                messages.success(request, f"Producto '{producto.nombre}' actualizado correctamente.")
            else:
                messages.success(request, f"Producto '{producto.nombre}' creado correctamente.")
            return redirect('lista_productos')
    else:
        
        form = ProductoForm(instance=producto)
        
    context = {
        'form': form,
        'is_editing': is_editing, 
        'producto': producto,
    }
 
    return render(request, 'productos/crear_producto.html', context)


def eliminar_producto(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    bloqueado = producto.detallepedido_set.exists()
    if request.method == 'POST':
        nombre_producto = producto.nombre
        try:
            # PROTECT mantiene intacto el historial de pedidos, incluso si
            # se intenta eliminar directamente mediante una solicitud POST.
            with transaction.atomic():
                producto.delete()
        except ProtectedError:
            bloqueado = True
        else:
            messages.success(request, f"Producto '{nombre_producto}' eliminado correctamente.")
            return redirect('lista_productos')
    return render(request, 'productos/confirmar_eliminar.html', {
        'producto': producto, 'bloqueado': bloqueado,
    })

import logging


logger = logging.getLogger(__name__)

# ----- Pedido -----
def crear_pedido(request):
    productos = ConsultaMenu.disponibles_para_pedido()

    if request.method == 'POST':
        form = PedidoForm(request.POST)

        if form.is_valid():
            pedido = form.save(commit=False)
            formset = DetallePedidoFormSet(request.POST, instance=pedido)
        else:
            formset = DetallePedidoFormSet(request.POST)

        is_fs_valid = formset.is_valid()

        if form.is_valid() and is_fs_valid:
            try:
                with transaction.atomic():
                    # No confiar solo en las opciones mostradas en el navegador:
                    # el estado activo puede cambiar entre abrir y enviar el formulario.
                    seleccion = [
                        (f.cleaned_data['producto'].pk, f.cleaned_data['cantidad'])
                        for f in formset.forms
                        if not (formset.can_delete and formset._should_delete_form(f))
                        and f.cleaned_data.get('producto')
                    ]
                    SeleccionPlatos.validar_antes_de_guardar(seleccion)

                    pedido.save()

                    detalles = formset.save(commit=False)
                    detalles_validos = [det for det in detalles if getattr(det, 'producto', None)]

                    if not detalles_validos:
                        messages.error(request, "Debe agregar al menos un producto al pedido.")
                        raise ValueError("No hay productos en el pedido")

                    for det in detalles_validos:
                        det.pedido = pedido
                        det.save()

                    for det_del in formset.deleted_objects:
                        det_del.delete()

                    if pedido.tipo == Pedido.TipoPedido.DELIVERY:  # #limbus delibery
                        EntregaDelivery.objects.create(  # #limbus delibery
                            pedido=pedido,  # #limbus delibery
                            direccion=form.cleaned_data['direccion'].strip(),  # #limbus delibery
                            referencia=(form.cleaned_data.get('referencia') or '').strip() or None,  # #limbus delibery
                            telefono_cliente=(form.cleaned_data.get('telefono_cliente') or '').strip() or None,  # #limbus delibery
                        )  # #limbus delibery

                    messages.success(request, f"Pedido #{pedido.id} creado correctamente. Total: Bs{pedido.total}")
                    return redirect(reverse('detalle_pedido', args=[pedido.id]))

            except ValidationError as e:
                # Rechazo esperado: avisar sin guardar un pedido parcial.
                messages.error(request, ' '.join(e.messages))
            except Exception as e:
                # Registrar el error y mostrar mensaje al usuario
                logger.exception("Error al guardar el pedido")
                messages.error(request, f"Error al guardar el pedido: {e}")
        else:
            # Mostrar errores al usuario
            if not form.is_valid():
                messages.error(request, f"Errores en el formulario: {form.errors}")
            if not is_fs_valid:
                messages.error(request, f"Errores en los detalles: {formset.errors}")

    else:
        form = PedidoForm()
        formset = DetallePedidoFormSet()

    return render(request, 'pedidos/order_form.html', {
        'form': form,
        'formset': formset,
        'productos': productos,
        'is_create': True,
    })


def cambiar_estado_pedido(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    if request.method == "POST":
        nuevo_estado = request.POST.get("nuevo_estado")
        with transaction.atomic():
            pedido = get_object_or_404(Pedido.objects.select_for_update(), pk=pk)
            if nuevo_estado not in [Pedido.Estado.ENTREGADO, Pedido.Estado.CANCELADO]:
                messages.error(request, "Estado no válido")
                return redirect('lista_pedidos')
            if pedido.estado == Pedido.Estado.CANCELADO and nuevo_estado != Pedido.Estado.CANCELADO:
                messages.error(request, 'No se puede reabrir un pedido cancelado.')
                return redirect('lista_pedidos')
            if nuevo_estado == Pedido.Estado.CANCELADO and (hasattr(pedido, 'venta') or pedido.pagos.exists()):
                messages.error(request, 'No se puede cancelar un pedido con pago o venta registrada sin gestionar la devolución.')
                return redirect('lista_pedidos')
            pedido.estado = nuevo_estado
            pedido.save(update_fields=['estado'])
            if hasattr(pedido, 'entrega'):
                entrega = pedido.entrega
                if nuevo_estado == Pedido.Estado.ENTREGADO:
                    entrega.estado_entrega = EntregaDelivery.EstadoEntrega.ENTREGADO
                    if not entrega.hora_entrega:
                        entrega.hora_entrega = timezone.now()
                elif nuevo_estado == Pedido.Estado.CANCELADO:
                    entrega.estado_entrega = EntregaDelivery.EstadoEntrega.CANCELADO
                entrega.save()
            messages.success(request, f"Estado actualizado a {nuevo_estado}")
    return redirect('lista_pedidos')

# views.py
def detalle_pedido(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    # Si es una petición AJAX, devolvemos un template pequeño sin el "extends base.html"
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return render(request, 'pedidos/includes/modal_detalle_body.html', {'pedido': pedido})
    # Si entran directo por URL, se ve la página normal
    return render(request, 'pedidos/order_detail.html', {'pedido': pedido})


from django.db.models import F, Sum, DecimalField 
from .models import Pedido 

from django.utils import timezone
from django.db.models import Sum
from datetime import datetime, time

def lista_pedidos(request):
  
    estado_filtro = request.GET.get('estado')
    tipo_filtro = request.GET.get('tipo')
    fecha_desde = request.GET.get('desde')
    fecha_hasta = request.GET.get('hasta')
    solo_hoy = request.GET.get('hoy') == 'true'
   
    qs = Pedido.objects.select_related('venta', 'entrega', 'entrega__repartidor').all().order_by('-fecha')  # #limbus delibery
    
    if solo_hoy:
        hoy = timezone.now().date()
       
        qs = qs.filter(fecha__date=hoy)
    elif fecha_desde and fecha_hasta:
      
        qs = qs.filter(fecha__date__range=[fecha_desde, fecha_hasta])

    if estado_filtro and estado_filtro != 'TODOS':
        qs = qs.filter(estado=estado_filtro)

    if tipo_filtro and tipo_filtro != 'TODOS':
        qs = qs.filter(tipo=tipo_filtro)
    
    total_registros = qs.count()

    pedidos_entregados = qs.filter(estado='ENTREGADO')
    
   
    ganancia_solo_entregados = sum(p.total for p in pedidos_entregados)
    from .models import Venta
    total_ventas_registradas = Venta.objects.filter(pedido__in=qs).aggregate(total=Sum('total'))['total'] or 0
    
   
    context = {
        'pedidos': qs,
        'estados_choices': Pedido.Estado.choices,
        'tipos_choices': Pedido.TipoPedido.choices,
        'estado_seleccionado': estado_filtro or 'TODOS',
        'tipo_seleccionado': tipo_filtro or 'TODOS',
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'es_hoy': solo_hoy,
        'total_registros': total_registros,
        'ganancia_total': ganancia_solo_entregados,
        'total_ventas_registradas': total_ventas_registradas,
    }
    
    return render(request, 'pedidos/listar_pedidos.html', context)

def login_view(request):
    return render(request, 'login.html')

def home(request):
    return render(request, 'dashboard.html')



from django.shortcuts import get_object_or_404
from django.http import HttpResponse
from django.template.loader import get_template
from .models import Pedido

def exportar_ticket_pdf(request, pk):
    from xhtml2pdf import pisa
    pedido = get_object_or_404(Pedido, pk=pk)
    template_path = 'pedidos/ticket_pdf.html'
    context = {'pedido': pedido}
    
    # Creamos el objeto de respuesta de Django y definimos el tipo de contenido como PDF
    response = HttpResponse(content_type='application/pdf')
    
    # 'inline' hace que se abra en el navegador. 'attachment' obligaría a la descarga.
    response['Content-Disposition'] = f'inline; filename="ticket_{pedido.id}.pdf"'
    
    # Buscamos el template y lo renderizamos con el contexto
    template = get_template(template_path)
    html = template.render(context)

    # Creamos el PDF
    pisa_status = pisa.CreatePDF(html, dest=response)
    
    # Si hay errores, los mostramos
    if pisa_status.err:
       return HttpResponse('Error al generar el ticket <pre>' + html + '</pre>')
    
    return response