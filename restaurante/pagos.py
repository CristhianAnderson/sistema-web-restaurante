"""SDGS-38: formulario y registro de pago completo de un pedido."""
from decimal import Decimal

from django import forms
from django.db import OperationalError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .models import Pago, Pedido


class RegistroPagoForm(forms.Form):
    metodo_pago = forms.ChoiceField(
        label='Método de pago', choices=Pago.MetodoPago.choices,
        widget=forms.Select(attrs={'class': 'form-select'}),
        error_messages={'required': 'Seleccione un método de pago.', 'invalid_choice': 'Método de pago no válido.'},
    )
    monto_recibido = forms.DecimalField(
        label='Monto recibido', max_digits=10, decimal_places=2,
        min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0.01', 'inputmode': 'decimal'}),
        error_messages={'required': 'Ingrese el monto recibido.', 'invalid': 'Ingrese un monto válido.'},
    )

    def __init__(self, *args, total, **kwargs):
        super().__init__(*args, **kwargs)
        self.total = total

    def clean(self):
        datos = super().clean()
        metodo = datos.get('metodo_pago')
        monto = datos.get('monto_recibido')
        if monto is not None and metodo:
            if metodo == Pago.MetodoPago.EFECTIVO and monto < self.total:
                self.add_error('monto_recibido', 'El monto recibido debe cubrir el total del pedido.')
            elif metodo == Pago.MetodoPago.QR and monto != self.total:
                self.add_error('monto_recibido', 'El monto recibido por QR debe ser igual al total del pedido.')
        return datos


def _total(pedido):
    return Decimal(pedido.total)


def _motivo_bloqueo(pedido, total, pagos):
    if pagos:
        return 'Este pedido ya tiene pagos registrados. No se puede registrar otro pago desde esta pantalla.'
    if pedido.estado == Pedido.Estado.CANCELADO:
        return 'No se puede registrar un pago para un pedido cancelado.'
    if total <= 0 or total > Decimal('99999999.99'):
        return 'El pedido no tiene un total válido para registrar el pago.'
    return ''


@require_http_methods(['GET', 'POST'])
def registrar_pago(request, pk):
    # El total y los pagos existentes se verifican del lado del servidor.
    # La interfaz registra un pago completo; el esquema SDGS-42 no se modifica.
    if request.method == 'POST':
        try:
            with transaction.atomic():
                pedido = get_object_or_404(Pedido.objects.select_for_update(), pk=pk)
                total = _total(pedido)
                pagos = list(pedido.pagos.order_by('fecha_pago', 'pk'))
                bloqueo = _motivo_bloqueo(pedido, total, pagos)
                form = RegistroPagoForm(request.POST, total=total)
                if not bloqueo and form.is_valid():
                    recibido = form.cleaned_data['monto_recibido']
                    pago = Pago.objects.create(
                        pedido=pedido, metodo_pago=form.cleaned_data['metodo_pago'], monto=total,
                    )
                    # PRG: evita repetir el POST al actualizar la página.
                    # Recibido y cambio se muestran una vez en la sesión; Pago.monto
                    # representa el importe neto cobrado, no el efectivo entregado.
                    request.session['sdgs38_confirmacion'] = {
                        'pago_id': pago.pk, 'recibido': str(recibido), 'cambio': str(recibido - total),
                    }
                    return redirect('registrar_pago', pk=pk)
        except OperationalError as exc:
            if 'locked' not in str(exc).lower():
                raise
            # SQLite puede rechazar una escritura concurrente. No reintentar
            # automáticamente un cobro; la pantalla permite verificar su estado.
            pedido = get_object_or_404(Pedido, pk=pk)
            total = _total(pedido)
            pagos = list(pedido.pagos.order_by('fecha_pago', 'pk'))
            bloqueo = _motivo_bloqueo(pedido, total, pagos)
            form = RegistroPagoForm(request.POST, total=total)
            form.add_error(None, 'No se pudo completar el registro. Verifique el estado del pedido antes de volver a intentarlo.')
    else:
        pedido = get_object_or_404(Pedido, pk=pk)
        total = _total(pedido)
        pagos = list(pedido.pagos.order_by('fecha_pago', 'pk'))
        bloqueo = _motivo_bloqueo(pedido, total, pagos)
        form = RegistroPagoForm(total=total, initial={'metodo_pago': Pago.MetodoPago.EFECTIVO, 'monto_recibido': total})

    confirmacion = None
    if request.method == 'GET':
        guardada = request.session.get('sdgs38_confirmacion')
        if guardada and any(p.pk == guardada['pago_id'] for p in pagos):
            confirmacion = request.session.pop('sdgs38_confirmacion')
            confirmacion['recibido'] = Decimal(confirmacion['recibido'])
            confirmacion['cambio'] = Decimal(confirmacion['cambio'])
    return render(request, 'pagos/registrar_pago.html', {
        'pedido': pedido, 'total': total, 'form': form, 'pagos': pagos,
        'bloqueo': bloqueo, 'confirmacion': confirmacion,
        'detalles': pedido.detalles.select_related('producto').all(),
    })
