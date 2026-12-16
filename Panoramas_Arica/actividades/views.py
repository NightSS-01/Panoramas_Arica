from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.db.models import ProtectedError
from cuentas.decorador import rol_requerido
from .forms import ActividadForm, DisponibilidadFormSet, ImagenFormSet
from django.utils import timezone
from django.db import transaction
from .models import Actividad
from reservas.models import Reserva

proveedor_requerido = rol_requerido('proveedor', login='cuentas:login_proveedores')
def _clp(monto):
    return '$' + f'{monto:,}'.replace(',', '.')

def _hay_salidas(form, formset):
    if form.cleaned_data.get('modalidad') == Actividad.Modalidad.DIFUSION:
        return True
    hay = any(f.cleaned_data and not f.cleaned_data.get('DELETE') for f in formset.forms)
    if not hay:
        form.add_error(None, 'Agrega al menos una fecha con su hora y cupos.')
    return hay

def _es_difusion(form):
    return form.cleaned_data.get('modalidad') == Actividad.Modalidad.DIFUSION


def _validar(form, formset, imagenes):
    form_ok = form.is_valid()
    imagenes_ok = imagenes.is_valid()
    if not (form_ok and imagenes_ok):
        return False
    if _es_difusion(form):
        return True
    return formset.is_valid() and _hay_salidas(form, formset)

def _render_panel(request, form=None, formset=None, form_soporte=None, abrir_modal=False, abrir_soporte=False, imagenes=None):
    actividades = (
        request.user.actividades
        .select_related('categoria')
        .prefetch_related('disponibilidades', 'reservas__usuario','reservas__asistentes','imagenes')
    )
    # Reservas de todas las actividades de este proveedor, las más nuevas primero
    reservas = sorted(
        (r for a in actividades for r in a.reservas.all()),
        key=lambda r: r.creada_en,
        reverse=True,
    )
    exitosas = [r for r in reservas if r.exitosa]
    hoy = timezone.localdate()

    contexto = {
        'actividades': actividades,
        'total_publicadas': sum(1 for a in actividades if a.publicada),
        'reservas': reservas,
        'total_reservas': len(exitosas),
        'ingresos_texto': _clp(sum(r.monto for r in exitosas)),
        'cupos_reservados': sum(r.cantidad for r in exitosas if r.fecha >= hoy),
        'form': form,
        'formset': formset,
        'form_soporte': form_soporte,
        'abrir_modal': abrir_modal,
        'abrir_soporte': abrir_soporte,
        'imagenes': imagenes,
    }
    return render(request, 'actividades/panel.html', contexto)



@proveedor_requerido
def panel_proveedor(request):
    return _render_panel(request, ActividadForm(), formset=DisponibilidadFormSet(instance=Actividad()), imagenes=ImagenFormSet(instance=Actividad()))


@proveedor_requerido
@require_POST
def crear_actividad(request):
    form = ActividadForm(request.POST, request.FILES)
    formset = DisponibilidadFormSet(request.POST, instance=Actividad())
    imagenes = ImagenFormSet(request.POST, request.FILES, instance=Actividad())
    if _validar(form, formset, imagenes):
        with transaction.atomic():
            actividad = form.guardar(request.user)
            if not _es_difusion(form):
                formset.instance = actividad
                formset.save()
            imagenes.instance = actividad
            imagenes.save()
        messages.success(request, f'Actividad «{actividad.titulo}» creada.')
        return redirect('actividades:panel')
    return _render_panel(request, form=form, formset=formset, imagenes=imagenes, abrir_modal=True)

@proveedor_requerido
def editar_actividad(request, pk):
    actividad = get_object_or_404(request.user.actividades, pk=pk)
    if request.method == 'POST':
        form = ActividadForm(request.POST, request.FILES, instance=actividad)
        formset = DisponibilidadFormSet(request.POST, instance=actividad)
        imagenes = ImagenFormSet(request.POST, request.FILES, instance=actividad)
        if _validar(form, formset, imagenes):
            with transaction.atomic():
                form.guardar(request.user)
                if _es_difusion(form):
                    actividad.disponibilidades.all().delete()
                else:
                    formset.save()
                imagenes.save() 
            messages.success(request, 'Los cambios se guardaron.')
            return redirect('actividades:panel')
    else:
        form = ActividadForm(instance=actividad)
        formset = DisponibilidadFormSet(instance=actividad)
        imagenes = ImagenFormSet(instance=actividad)
    return render(request, 'actividades/editar.html', {
        'form': form, 'formset': formset, 'imagenes': imagenes, 'actividad': actividad,
    })

@proveedor_requerido
@require_POST
def alternar_publicacion(request, pk):
    actividad = get_object_or_404(request.user.actividades, pk=pk)

    if actividad.publicada:  # solo al ocultar se revisa; publicar siempre se permite
        ahora = timezone.now()
        futuras = [
            r for r in actividad.reservas.filter(estado=Reserva.Estado.CONFIRMADA)
            if r.inicio_salida > ahora
        ]
        if futuras:
            personas = sum(r.cantidad for r in futuras)
            messages.error(
                request,
                f'No puedes ocultar «{actividad.titulo}»: tiene reservas confirmadas en fechas '
                f'futuras ({len(futuras)} reservas, {personas} personas). '
                'Cancélalas desde la tabla de reservas o espera a que pasen las fechas.',
            )
            return redirect('actividades:panel')

    actividad.publicada = not actividad.publicada
    actividad.save(update_fields=['publicada'])
    estado = 'publicada' if actividad.publicada else 'oculta'
    messages.success(request, f'«{actividad.titulo}» ahora está {estado}.')
    return redirect('actividades:panel')

@proveedor_requerido
@require_POST
def eliminar_actividad(request, pk):
    actividad = get_object_or_404(request.user.actividades, pk=pk)
    titulo = actividad.titulo
    if actividad.reservas.exists():
        messages.error(
            request,
            f'No se puede eliminar «{titulo}» porque tiene reservas. Puedes ocultarla.',
        )
    else:
        actividad.delete()
        messages.success(request, f'Actividad «{titulo}» eliminada.')
    return redirect('actividades:panel')

@proveedor_requerido
def vista_previa(request, pk):
    from reservas.views import liberar_vencidas  # import local, evita importaciones circulares
    liberar_vencidas()
    actividad = get_object_or_404(request.user.actividades, pk=pk)
    return render(request, 'detalle.html', {'actividad': actividad, 'vista_previa': True})