from django.db.models import Q,F
from django.shortcuts import get_object_or_404, render
from reservas.views import liberar_vencidas
from actividades.models import Actividad
from django.utils import timezone


def inicio(request):
    liberar_vencidas()
    q = request.GET.get("q", "").strip()
    modalidad = request.GET.get("modalidad", "")
    participantes = request.GET.get("participantes", "")

    actividades = Actividad.objects.filter(publicada=True, proveedor__is_active=True).prefetch_related("disponibilidades","imagenes")
    hoy = timezone.localdate()
    actividades = actividades.filter(
        Q(modalidad=Actividad.Modalidad.DIFUSION)
        | Q(disponibilidades__fecha__gte=hoy)
    ).distinct()

    if q:
        actividades = actividades.filter(
            Q(titulo__icontains=q)
            | Q(descripcion__icontains=q)
            | Q(ubicacion__icontains=q)
        )

    if modalidad:
        actividades = actividades.filter(modalidad=modalidad)

    if participantes.isdigit():
        actividades = actividades.filter(
            disponibilidades__fecha__gte=timezone.localdate(),
            disponibilidades__cupos_totales__gte=F('disponibilidades__cupos_reservados') + int(participantes),
        ).distinct()

    return render(request, "inicio.html", {"actividades": actividades})


def detalle(request, id):
    liberar_vencidas()
    actividad = get_object_or_404(Actividad, pk=id, publicada=True, proveedor__is_active=True)
    return render(request, "detalle.html", {"actividad": actividad})