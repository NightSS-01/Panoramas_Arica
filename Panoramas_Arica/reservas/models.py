from django.conf import settings
from django.db import models
from datetime import datetime, time
from django.utils import timezone

class Reserva(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'pendiente', 'Pendiente de pago'
        CONFIRMADA = 'confirmada', 'Confirmada'
        RECHAZADA = 'rechazada', 'Pago rechazado'
        ANULADA = 'anulada', 'Pago anulado'
        SIN_CUPOS = 'sin_cupos', 'Pagada sin cupos'
        EXPIRADA = 'expirada', 'Tiempo de pago agotado'
        CANCELADA = 'cancelada', 'Cancelada'

    class Devolucion(models.TextChoices):
        PENDIENTE = 'pendiente', 'Devolución pendiente'
        REALIZADA = 'realizada', 'Devolución realizada'

    class CanceladaPor(models.TextChoices):
        USUARIO = 'usuario', 'El usuario'
        PROVEEDOR = 'proveedor', 'El proveedor'

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='reservas'
    )
    actividad = models.ForeignKey(
        'actividades.Actividad', on_delete=models.SET_NULL, null=True, related_name='reservas'
    )
    disponibilidad = models.ForeignKey(
        'actividades.Disponibilidad', on_delete=models.SET_NULL, null=True, related_name='reservas'
    )
    # Copias para que la reserva siga siendo legible si el proveedor borra la actividad
    actividad_titulo = models.CharField(max_length=120)
    fecha = models.DateField()
    hora = models.TimeField(null=True, blank=True)
    cantidad = models.PositiveSmallIntegerField()
    monto = models.PositiveIntegerField(default=0)
    estado = models.CharField(max_length=20, choices=Estado.choices, default=Estado.PENDIENTE)
    expira_en = models.DateTimeField(null=True, blank=True)
    buy_order = models.CharField(max_length=26, unique=True)
    token = models.CharField(max_length=64, blank=True)
    codigo_autorizacion = models.CharField(max_length=20, blank=True)
    creada_en = models.DateTimeField(auto_now_add=True)
    actualizada_en = models.DateTimeField(auto_now=True)
    cancelada_por = models.CharField(max_length=10, choices=CanceladaPor.choices, blank=True)
    cancelada_en = models.DateTimeField(null=True, blank=True)
    devolucion = models.CharField(max_length=10, choices=Devolucion.choices, blank=True)
    devolucion_nota = models.CharField(max_length=200, blank=True)
    devolucion_en = models.DateTimeField(null=True, blank=True)
    acepta_politicas = models.BooleanField(default=False)
    politicas_aceptadas_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creada_en']

    def __str__(self):
        return f'{self.buy_order} · {self.actividad_titulo} · {self.get_estado_display()}'

    @property
    def exitosa(self):
        return self.estado == self.Estado.CONFIRMADA

    @property
    def monto_texto(self):
        if self.monto == 0:
            return 'Sin costo'
        return '$' + f'{self.monto:,}'.replace(',', '.')
    
    @property
    def inicio_salida(self):
        return timezone.make_aware(datetime.combine(self.fecha, self.hora or time(0, 0)))

class Asistente(models.Model):
    class TipoDocumento(models.TextChoices):
        RUT = 'rut', 'RUT'
        DNI = 'dni', 'DNI'
        PASAPORTE = 'pasaporte', 'Pasaporte'

    class Genero(models.TextChoices):
        FEMENINO = 'femenino', 'Femenino'
        MASCULINO = 'masculino', 'Masculino'
        OTRO = 'otro', 'Otro'
        NO_INDICA = 'no_indica', 'Prefiero no indicarlo'

    reserva = models.ForeignKey(Reserva, on_delete=models.CASCADE, related_name='asistentes')
    nombre = models.CharField(max_length=120)
    documento_tipo = models.CharField(max_length=10, choices=TipoDocumento.choices)
    documento = models.CharField(max_length=20)
    pais = models.CharField(max_length=60)
    telefono = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    genero = models.CharField(max_length=10, choices=Genero.choices)
    edad = models.PositiveSmallIntegerField()
    observaciones = models.TextField(max_length=500, blank=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.nombre} ({self.reserva.buy_order})'