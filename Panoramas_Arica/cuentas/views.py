from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone 
from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
# Q del ORM de Django para crear consultas complejas en la base de datos usando operadores lógicos (OR, AND y NOT)
# Los argumentos normales en .filter() siempre se combinan con un AND. Con Q puedes escribir condiciones más flexibles
from django.db.models import Q
from .decorador import rol_requerido
from .forms_cuentas import RegistroForm, LoginForm, CrearProveedorForm, EditarProveedorForm, ConsultaForm, ResponderConsultaForm
from .models import Proveedor, Consulta, Usuario
from actividades.models import Actividad
from reservas.models import Reserva

#GOOGLE
from django.conf import settings
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests

DESTINOS = {
    'usuario': 'inicio',
    'proveedor': 'actividades:panel',
    'administrador': 'cuentas:panel_admin',
}

def registro(request):
    if request.user.is_authenticated:
        return redirect('inicio')
    if request.method == 'POST':
        form = RegistroForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect('cuentas:login')
    else:
        form = RegistroForm()
    return render(request, 'cuentas/registro.html', {'form': form})


def ingreso(request, form_class=LoginForm, plantilla='cuentas/login.html'):
    if request.user.is_authenticated:
        return redirect(DESTINOS.get(request.user.rol.codigo, 'inicio'))
    if request.method == 'POST':
        form = form_class(request.POST)
        if form.is_valid():
            login(request, form.get_usuario())
            return redirect(DESTINOS.get(form.get_usuario().rol.codigo, 'inicio'))
    else:
        form = form_class()
    return render(request, plantilla, {'form': form, 'google_client_id': settings.GOOGLE_CLIENT_ID})


@require_POST
def cerrar_sesion(request):
    logout(request)
    return redirect('cuentas:login')

@rol_requerido('administrador', login='cuentas:login_administradores')
def panel_admin(request):
    hora = timezone.localtime().hour
    saludo = 'Buenos días' if hora < 12 else 'Buenas tardes' if hora < 20 else 'Buenas noches'
    pendientes = Consulta.objects.filter(respondida_en__isnull=True)
    contexto = {
        'saludo': saludo,
        'total_proveedores': Proveedor.objects.count(),
        'proveedores_activos': Proveedor.objects.filter(usuario__is_active=True).count(),
        'total_actividades': Actividad.objects.count(),
        'actividades_publicadas': Actividad.objects.filter(publicada=True).count(),
        'total_pendientes': pendientes.count(),
        'pendientes_recientes': pendientes.select_related('autor')[:3],
        'total_reservas': Reserva.objects.filter(estado=Reserva.Estado.CONFIRMADA).count(),
        'devoluciones_pendientes': Reserva.objects.filter(devolucion=Reserva.Devolucion.PENDIENTE).count(),
        'reservas_recientes': Reserva.objects.select_related('usuario')[:5],
    }
    return render(request, 'panel_administrador/resumen.html', contexto)

@rol_requerido('administrador', login='cuentas:login_administradores')
def panel_proveedores(request):
    form = CrearProveedorForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save(creado_por=request.user)
        messages.success(request, 'Proveedor creado correctamente.')
        return redirect('cuentas:panel_proveedores')
    q = request.GET.get('q', '').strip()
    proveedores = Proveedor.objects.select_related('usuario', 'creado_por').order_by('organizacion')
    if q:
        proveedores = proveedores.filter(
            Q(organizacion__icontains=q)
            | Q(usuario__first_name__icontains=q)
            | Q(usuario__last_name__icontains=q)
            | Q(usuario__email__icontains=q)
        )
    return render(request, 'panel_administrador/proveedores.html',
                  {'proveedores': proveedores, 'q': q, 'form': form, 'abrir_modal': request.method == 'POST'})

@rol_requerido('administrador', login='cuentas:login_administradores')
def panel_proveedor_editar(request, pk):
    proveedor = get_object_or_404(Proveedor.objects.select_related('usuario'), pk=pk)
    form = EditarProveedorForm(request.POST or None, proveedor=proveedor)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Proveedor actualizado correctamente.')
        return redirect('cuentas:panel_proveedores')
    return render(request, 'panel_administrador/proveedores_editar.html',
                  {'form': form, 'proveedor': proveedor})

@rol_requerido('administrador', login='cuentas:login_administradores')
@require_POST
def panel_proveedor_estado(request, pk):
    proveedor = get_object_or_404(Proveedor.objects.select_related('usuario'), pk=pk)
    usuario = proveedor.usuario
    usuario.is_active = not usuario.is_active
    usuario.save()
    estado = 'reactivada' if usuario.is_active else 'desactivada'
    messages.success(request, f'Cuenta de {proveedor.organizacion} {estado}.')
    return redirect('cuentas:panel_proveedor_editar', pk=proveedor.pk)

@rol_requerido('administrador', login='cuentas:login_administradores')
def panel_proveedor_detalle(request, pk):
    proveedor = get_object_or_404(
        Proveedor.objects.select_related('usuario', 'creado_por'), pk=pk
    )
    actividades = proveedor.usuario.actividades.prefetch_related('disponibilidades')
    reservas = Reserva.objects.filter(
        actividad__proveedor=proveedor.usuario
    ).select_related('usuario')
    return render(request, 'panel_administrador/proveedores_detalles.html',
                  {'proveedor': proveedor, 'actividades': actividades, 'reservas': reservas})

@login_required
@require_POST
def consulta_enviar(request):
    form = ConsultaForm(request.POST)
    if form.is_valid():
        consulta = form.save(commit=False)
        consulta.autor = request.user
        consulta.save()
        messages.success(request, 'Consulta enviada. Te responderemos a la brevedad.')
    else:
        messages.error(request, 'No pudimos enviar tu consulta. Revisa el asunto y el mensaje.')
    destino = request.POST.get('next', '')
    if not url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()}):
        destino = DESTINOS.get(request.user.rol.codigo, 'inicio')
    return redirect(destino)

@rol_requerido('administrador', login='cuentas:login_administradores')
def panel_consultas(request):
    consultas = Consulta.objects.select_related('autor__rol')
    return render(request, 'panel_administrador/consultas.html', {'consultas': consultas})


@rol_requerido('administrador', login='cuentas:login_administradores')
def panel_consulta_detalle(request, pk):
    consulta = get_object_or_404(
        Consulta.objects.select_related('autor__rol', 'respondida_por'), pk=pk
    )
    form = ResponderConsultaForm(request.POST or None, instance=consulta) if consulta.pendiente else None
    if form and request.method == 'POST' and form.is_valid():
        respuesta = form.save(commit=False)
        respuesta.respondida_en = timezone.now()
        respuesta.respondida_por = request.user
        respuesta.save()
        messages.success(request, f'Respuesta guardada para {consulta.codigo}.')
        return redirect('cuentas:panel_consultas')
    return render(request, 'panel_administrador/consulta_detalle.html',
                  {'consulta': consulta, 'form': form})

@rol_requerido('administrador', login='cuentas:login_administradores')
def panel_reservas(request):
    reservas = Reserva.objects.select_related(
        'usuario', 'actividad__proveedor__perfil_proveedor'
    )
    pendientes = reservas.filter(devolucion=Reserva.Devolucion.PENDIENTE).count()
    return render(request, 'panel_administrador/reservas.html',
                  {'reservas': reservas, 'pendientes': pendientes})

@rol_requerido('administrador', login='cuentas:login_administradores')
@require_POST
def panel_devolucion_realizada(request, pk):
    reserva = get_object_or_404(Reserva, pk=pk, devolucion=Reserva.Devolucion.PENDIENTE)
    reserva.devolucion = Reserva.Devolucion.REALIZADA
    reserva.devolucion_nota = request.POST.get('nota', '').strip()[:200]
    reserva.devolucion_en = timezone.now()
    reserva.save()
    messages.success(request, f'Devolución de PA-{reserva.pk:04d} marcada como realizada.')
    return redirect('cuentas:panel_reservas')

@require_POST
def google_login(request):
    token = request.POST.get('credential', '')
    try:
        datos = id_token.verify_oauth2_token(
            token, google_requests.Request(), settings.GOOGLE_CLIENT_ID,
            clock_skew_in_seconds=10,
        )
    except ValueError:
        messages.error(request, 'No pudimos validar tu cuenta de Google. Inténtalo de nuevo.')
        return redirect('cuentas:login')

    email = (datos.get('email') or '').strip().lower()
    if not email or not datos.get('email_verified'):
        messages.error(request, 'Tu correo de Google no está verificado.')
        return redirect('cuentas:login')

    usuario = Usuario.objects.filter(email__iexact=email).first()
    if usuario is None:
        usuario = Usuario(
            username=email, email=email,
            first_name=datos.get('given_name', ''),
            last_name=datos.get('family_name', ''),
        )
        usuario.set_unusable_password()
        usuario.save()
    elif usuario.rol_id != 'usuario' or not usuario.is_active:
        messages.error(request, 'No pudimos iniciar sesión con esa cuenta.')
        return redirect('cuentas:login')

    login(request, usuario)
    return redirect(DESTINOS['usuario'])