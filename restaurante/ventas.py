"""GUI propuesta SDGS-47: registrar pago y venta sin duplicar cobros."""
from decimal import Decimal

from django.db import IntegrityError, OperationalError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .models import Pago, Pedido, Venta
from .pagos import RegistroPagoForm


def _datos(pedido):
    detalles = list(pedido.detalles.select_related('producto').all())
    total = sum((d.subtotal for d in detalles), Decimal('0.00'))
    pagos = list(pedido.pagos.order_by('fecha_pago', 'pk'))
    pagado = sum((p.monto for p in pagos), Decimal('0.00'))
    venta = Venta.objects.filter(pedido=pedido).first()
    bloqueo = ''
    if venta:
        bloqueo = 'Este pedido ya tiene una venta registrada.'
    elif pedido.estado != Pedido.Estado.ENTREGADO:
        bloqueo = 'El pedido debe estar entregado para registrar la venta.'
    elif not detalles or not Decimal('0.00') < total <= Decimal('99999999.99'):
        bloqueo = 'El pedido no tiene un total válido para registrar la venta.'
    elif pagos and pagado != total:
        bloqueo = 'El importe de los pagos existentes no coincide con el total del pedido. Revise los pagos antes de registrar la venta.'
    return detalles, total, pagos, pagado, venta, bloqueo


@require_http_methods(['GET', 'POST'])
def registrar_pago_venta(request, pk):
    error = ''
    confirmacion = None
    if request.method == 'POST':
        try:
            with transaction.atomic():
                pedido = get_object_or_404(Pedido.objects.select_for_update(), pk=pk)
                detalles, total, pagos, pagado, venta, bloqueo = _datos(pedido)
                form = RegistroPagoForm(request.POST, total=total)
                if not bloqueo and (pagos or form.is_valid()):
                    recibido = cambio = None
                    if not pagos:
                        recibido = form.cleaned_data['monto_recibido']
                        cambio = recibido - total
                        Pago.objects.create(pedido=pedido, metodo_pago=form.cleaned_data['metodo_pago'], monto=total)
                    # El pago nuevo y la venta se guardan en una única transacción.
                    venta = Venta.objects.create(pedido=pedido, total=total)
                    confirmacion = {'venta_id': venta.pk, 'reutilizado': bool(pagos),
                                    'recibido': str(recibido) if recibido is not None else None,
                                    'cambio': str(cambio) if cambio is not None else None}
            if confirmacion:
                request.session['confirmacion_pago_venta'] = confirmacion
                return redirect('registrar_pago_venta', pk=pk)
        except (IntegrityError, OperationalError) as exc:
            if isinstance(exc, OperationalError) and 'locked' not in str(exc).lower():
                raise
            # No se reintenta un cobro automáticamente; ambas escrituras se revierten.
            pedido = get_object_or_404(Pedido, pk=pk)
            detalles, total, pagos, pagado, venta, bloqueo = _datos(pedido)
            form = RegistroPagoForm(request.POST, total=total)
            error = 'No se pudo completar el registro. Verifique el estado del pedido antes de volver a intentar.'
    else:
        pedido = get_object_or_404(Pedido, pk=pk)
        detalles, total, pagos, pagado, venta, bloqueo = _datos(pedido)
        form = RegistroPagoForm(total=total, initial={'metodo_pago': Pago.MetodoPago.EFECTIVO, 'monto_recibido': total})
        guardada = request.session.get('confirmacion_pago_venta')
        if venta and guardada and guardada['venta_id'] == venta.pk:
            confirmacion = request.session.pop('confirmacion_pago_venta')
            for campo in ('recibido', 'cambio'):
                if confirmacion[campo] is not None:
                    confirmacion[campo] = Decimal(confirmacion[campo])
    # Los pagos previos conservan solamente el monto neto; no inventar efectivo ni cambio.
    metodos = ', '.join(dict.fromkeys(str(p.get_metodo_pago_display()) for p in pagos))
    return render(request, 'pagos/registrar_pago_venta.html', {
        'pedido': pedido, 'detalles': detalles, 'total': total, 'pagos': pagos,
        'pagado': pagado, 'metodos': metodos, 'venta': venta, 'bloqueo': bloqueo,
        'form': form, 'confirmacion': confirmacion, 'error_registro': error,
    })
