import uuid

import requests
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from transbank.error.transbank_error import TransbankError
from django.contrib import messages

from django.views.decorators.http import require_POST
from django.db.models import Q
from django.utils import timezone
from datetime import timedelta

from actividades.models import Actividad, Disponibilidad
from cuentas.decorador import rol_requerido

from . import transbank
from .forms import ReservaForm, MAX_CUPOS_POR_PERSONA, AsistenteFormSet
from .models import Reserva, Asistente

ERRORES_DE_RED = (TransbankError, requests.RequestException)
MINUTOS_RETENCION = 10
HORAS_CANCELACION = 48

def _motivo_bloqueo(actividad):
    if actividad.modalidad == Actividad.Modalidad.DIFUSION:
        return 'Esta actividad es de difusión y no admite reservas.'
    if actividad.precio is None:
        return 'El precio de esta actividad aún no está confirmado.'
    return ''


def _nueva_orden():
    return 'PA' + uuid.uuid4().hex[:20]

def _retener_cupos(disponibilidad_id, cantidad):
    """Suma los cupos a los reservados. Devuelve la salida, o None si ya no alcanzan."""
    with transaction.atomic():
        disp = Disponibilidad.objects.select_for_update().get(pk=disponibilidad_id)
        if disp.cupos_disponibles < cantidad:
            return None
        disp.cupos_reservados += cantidad
        disp.save(update_fields=['cupos_reservados'])
        return disp


def _liberar_cupos(reserva):
    """Devuelve los cupos retenidos por una reserva. Llamar dentro de transaction.atomic."""
    if not reserva.disponibilidad_id:
        return
    disp = Disponibilidad.objects.select_for_update().get(pk=reserva.disponibilidad_id)
    disp.cupos_reservados = max(disp.cupos_reservados - reserva.cantidad, 0)
    disp.save(update_fields=['cupos_reservados'])


def _cerrar_pendiente(reserva, estado):
    """Pasa una reserva PENDIENTE a un estado final sin cobro y devuelve sus cupos."""
    with transaction.atomic():
        reserva = Reserva.objects.select_for_update().get(pk=reserva.pk)
        if reserva.estado != Reserva.Estado.PENDIENTE:
            return reserva
        _liberar_cupos(reserva)
        reserva.estado = estado
        reserva.expira_en = None
        reserva.save(update_fields=['estado', 'expira_en', 'actualizada_en'])
    return reserva

def liberar_vencidas():
    """Cierra las reservas pendientes cuyo plazo de pago se agotó y devuelve sus cupos."""
    vencidas = Reserva.objects.filter(
        estado=Reserva.Estado.PENDIENTE, expira_en__lt=timezone.now()
    )
    for reserva in vencidas:
        _cerrar_pendiente(reserva, Reserva.Estado.EXPIRADA)

def cancelar_reserva(reserva, por):
    """Cancela una reserva confirmada, devuelve sus cupos y anota si corresponde devolución."""
    with transaction.atomic():
        reserva = Reserva.objects.select_for_update().get(pk=reserva.pk)
        if reserva.estado != Reserva.Estado.CONFIRMADA:
            return None
        _liberar_cupos(reserva)
        reserva.estado = Reserva.Estado.CANCELADA
        reserva.cancelada_por = por
        reserva.cancelada_en = timezone.now()
        if reserva.monto > 0:
            reserva.devolucion = Reserva.Devolucion.PENDIENTE
        reserva.save()
    return reserva

def _consultar_transbank(token):
    """Confirma el pago; si falla la conexión, consulta su estado. None si no se pudo saber."""
    try:
        return transbank.confirmar(token)
    except ERRORES_DE_RED:
        pass
    try:
        return transbank.estado(token)
    except ERRORES_DE_RED:
        return None

def _crear_reserva(request, actividad, disponibilidad, cantidad, estado, asistentes, expira_en=None):
    reserva = Reserva.objects.create(
        usuario=request.user,
        actividad=actividad,
        disponibilidad=disponibilidad,
        actividad_titulo=actividad.titulo,
        fecha=disponibilidad.fecha,
        hora=disponibilidad.hora,
        cantidad=cantidad,
        monto=actividad.precio * cantidad,
        estado=estado,
        expira_en=expira_en,
        buy_order=_nueva_orden(),
        acepta_politicas=True,
        politicas_aceptadas_en=timezone.now(),
    )
    Asistente.objects.bulk_create(
        [Asistente(reserva=reserva, **datos) for datos in asistentes]
    )
    return reserva


@rol_requerido('usuario')
def iniciar(request, actividad_id):
    liberar_vencidas()
    actividad = get_object_or_404(
        Actividad, pk=actividad_id, publicada=True, proveedor__is_active=True
    )
    form = ReservaForm(request.POST or None, actividad=actividad, usuario=request.user)
    if request.method == 'POST':
        formset = AsistenteFormSet(request.POST, prefix='asistentes')
    else:
        # el primer asistente (el titular) se precarga con los datos de la cuenta
        formset = AsistenteFormSet(prefix='asistentes', initial=[{
            'nombre': request.user.get_full_name(),
            'email': request.user.email,
        }])

    motivo = _motivo_bloqueo(actividad)
    if not motivo and not form.fields['disponibilidad'].queryset.exists():
        motivo = 'Esta actividad no tiene fechas con cupos disponibles.'

    if not motivo and request.method == 'POST' and form.is_valid():
        cantidad = form.cleaned_data['cantidad']
        if formset.total_form_count() != cantidad:
            form.add_error('cantidad', 'La cantidad de personas no coincide con los formularios enviados.')
        elif formset.is_valid():
            disponibilidad = form.cleaned_data['disponibilidad']
            asistentes = [f.cleaned_data for f in formset.forms]
            if actividad.precio * cantidad == 0:
                reserva = _reservar_sin_costo(request, actividad, disponibilidad, cantidad, asistentes)
                if reserva:
                    return redirect('reservas:resultado', pk=reserva.pk)
            else:
                respuesta = _iniciar_pago(request, actividad, disponibilidad, cantidad, asistentes)
                if respuesta is not None:
                    return respuesta
            form.add_error('cantidad', 'Ya no quedan cupos suficientes para esa salida.')

    return render(request, 'reservas/iniciar.html', {
        'actividad': actividad, 'form': form, 'formset': formset, 'motivo': motivo,
    })


def _reservar_sin_costo(request, actividad, disponibilidad, cantidad, asistentes):
    """Reserva directa, sin pasar por Transbank. Devuelve None si ya no hay cupos."""
    with transaction.atomic():
        disp = _retener_cupos(disponibilidad.pk, cantidad)
        if disp is None:
            return None
        return _crear_reserva(
            request, actividad, disp, cantidad, Reserva.Estado.CONFIRMADA, asistentes
        )


def _iniciar_pago(request, actividad, disponibilidad, cantidad, asistentes):
    vence = timezone.now() + timedelta(minutes=MINUTOS_RETENCION)
    with transaction.atomic():
        disp = _retener_cupos(disponibilidad.pk, cantidad)
        if disp is None:
            return None
        reserva = _crear_reserva(
            request, actividad, disp, cantidad, Reserva.Estado.PENDIENTE, asistentes,
            expira_en=vence,
        )
    return_url = request.build_absolute_uri(reverse('reservas:retorno'))
    try:
        respuesta = transbank.crear(
            reserva.buy_order, f'usuario-{request.user.pk}', reserva.monto, return_url
        )
    except ERRORES_DE_RED:
        _cerrar_pendiente(reserva, Reserva.Estado.RECHAZADA)
        return redirect('reservas:resultado', pk=reserva.pk)

    reserva.token = respuesta['token']
    reserva.save(update_fields=['token', 'actualizada_en'])
    return render(request, 'reservas/redireccion.html',
                  {'url': respuesta['url'], 'token': respuesta['token']})


@csrf_exempt  # Transbank vuelve a este sitio con un POST que no trae token CSRF
def retorno(request):
    datos = {**request.GET.dict(), **request.POST.dict()}
    token_ws = datos.get('token_ws', '')
    tbk_token = datos.get('TBK_TOKEN', '')
    orden = datos.get('TBK_ORDEN_COMPRA', '')

    if token_ws and not tbk_token:
        # Camino normal: el cliente pagó (o intentó pagar) en Webpay
        reserva = get_object_or_404(Reserva, token=token_ws)
        _confirmar_pago(reserva)
    elif tbk_token or orden:
        # El cliente anuló el pago, o se acabó el tiempo del formulario
        reserva = None
        if tbk_token:
            reserva = Reserva.objects.filter(token=tbk_token).first()
        if reserva is None and orden:
            reserva = Reserva.objects.filter(buy_order=orden).first()
        if reserva is None:
            raise Http404
        reserva = _cerrar_pendiente(reserva, Reserva.Estado.ANULADA)
    else:
        return redirect('inicio')

    return redirect('reservas:resultado', pk=reserva.pk)


def _confirmar_pago(reserva):
    if reserva.estado not in (Reserva.Estado.PENDIENTE, Reserva.Estado.EXPIRADA):
        return  # ya se procesó (por ejemplo, el cliente recargó la página)

    respuesta = _consultar_transbank(reserva.token)
    if respuesta is None:
        # No sabemos si se cobró: no la rechazamos y mantenemos los cupos 30 minutos más
        Reserva.objects.filter(pk=reserva.pk, estado=Reserva.Estado.PENDIENTE).update(
            expira_en=timezone.now() + timedelta(minutes=30)
        )
        return

    aprobado = (
        respuesta.get('status') == 'AUTHORIZED'
        and respuesta.get('response_code') == 0
        and respuesta.get('amount') == reserva.monto  # el monto debe coincidir con el nuestro
    )

    with transaction.atomic():
        reserva = Reserva.objects.select_for_update().get(pk=reserva.pk)
        if reserva.estado not in (Reserva.Estado.PENDIENTE, Reserva.Estado.EXPIRADA):
            return
        venia_vencida = reserva.estado == Reserva.Estado.EXPIRADA
        reserva.codigo_autorizacion = respuesta.get('authorization_code') or ''
        reserva.expira_en = None
        if not aprobado:
            if not venia_vencida:
                _liberar_cupos(reserva)  # si ya estaba vencida, sus cupos ya se devolvieron
            reserva.estado = Reserva.Estado.RECHAZADA
        elif not venia_vencida:
            reserva.estado = Reserva.Estado.CONFIRMADA
        else:
            # Pagó cuando el plazo ya había vencido: intentamos retener los cupos otra vez
            hay = reserva.disponibilidad_id and _retener_cupos(
                reserva.disponibilidad_id, reserva.cantidad
            )
            if hay:
                reserva.estado = Reserva.Estado.CONFIRMADA
            else:
                reserva.estado = Reserva.Estado.SIN_CUPOS
                reserva.devolucion = Reserva.Devolucion.PENDIENTE
        reserva.save()


@rol_requerido('usuario')
def resultado(request, pk):
    reserva = get_object_or_404(Reserva, pk=pk, usuario=request.user)
    if reserva.estado == Reserva.Estado.PENDIENTE and reserva.token:
        _confirmar_pago(reserva)
        reserva.refresh_from_db()
    return render(request, 'reservas/resultado.html', {'reserva': reserva})


@rol_requerido('usuario')
@require_POST
def cancelar(request, pk):
    reserva = get_object_or_404(Reserva, pk=pk, usuario=request.user)
    limite = reserva.inicio_salida - timedelta(hours=HORAS_CANCELACION)
    if reserva.estado != Reserva.Estado.CONFIRMADA:
        messages.error(request, 'Esta reserva no se puede cancelar.')
    elif timezone.now() > limite:
        messages.error(
            request,
            f'Ya no puedes cancelar: el plazo es hasta {HORAS_CANCELACION} horas antes de la actividad.',
        )
    elif cancelar_reserva(reserva, Reserva.CanceladaPor.USUARIO):
        if reserva.monto > 0:
            messages.success(request, 'Reserva cancelada. Registramos tu devolución y te contactaremos para realizarla.')
        else:
            messages.success(request, 'Reserva cancelada.')
    return redirect('reservas:mis_reservas')

@rol_requerido('proveedor', login='cuentas:login_proveedores')
@require_POST
def cancelar_proveedor(request, pk):
    reserva = get_object_or_404(Reserva, pk=pk, actividad__proveedor=request.user)
    if reserva.estado != Reserva.Estado.CONFIRMADA:
        messages.error(request, 'Esta reserva no se puede cancelar.')
    elif reserva.inicio_salida <= timezone.now():
        messages.error(request, 'La actividad ya comenzó o terminó; no se puede cancelar.')
    elif cancelar_reserva(reserva, Reserva.CanceladaPor.PROVEEDOR):
        messages.success(request, 'Reserva cancelada. El cliente tiene devolución total pendiente.')
    return redirect('actividades:panel')

@rol_requerido('proveedor', login='cuentas:login_proveedores')
def asistentes_proveedor(request, pk):
    reserva = get_object_or_404(
        Reserva.objects.select_related('usuario').prefetch_related('asistentes'),
        pk=pk,
        actividad__proveedor=request.user,
        estado=Reserva.Estado.CONFIRMADA,
    )
    return render(request, 'reservas/asistentes_proveedor.html', {'reserva': reserva})

@rol_requerido('usuario')
def mis_reservas(request):
    liberar_vencidas()
    pestana = 'historial' if request.GET.get('pestana') == 'historial' else 'proximas'
    hoy = timezone.localdate()
    vigentes = Q(
        estado__in=[Reserva.Estado.PENDIENTE,
                    Reserva.Estado.CONFIRMADA, Reserva.Estado.SIN_CUPOS],
        fecha__gte=hoy,
    )
    propias = Reserva.objects.filter(usuario=request.user).select_related(
        'actividad__proveedor__perfil_proveedor'
    )
    proximas = propias.filter(vigentes).order_by('fecha')
    historial = propias.exclude(vigentes)
    return render(request, 'reservas/mis_reservas.html', {
        'pestana': pestana,
        'reservas': proximas if pestana == 'proximas' else historial,
        'total_proximas': proximas.count(),
        'total_historial': historial.count(),
    })

def politicas(request):
    return render(request, 'reservas/politicas.html', {
        'horas_cancelacion': HORAS_CANCELACION,
        'minutos_retencion': MINUTOS_RETENCION,
        'max_cupos': MAX_CUPOS_POR_PERSONA,
    })