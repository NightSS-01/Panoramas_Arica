from django.conf import settings
from django.db import models
from django.templatetags.static import static
from django.utils import timezone

MAX_IMAGENES = 4
class Categoria(models.Model):
    nombre = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ['nombre']
        verbose_name_plural = 'categorías'

    def __str__(self):
        return self.nombre

class Actividad(models.Model):
    class Modalidad(models.TextChoices):
        RESERVABLE = 'reservable', 'Reservable'
        DIFUSION = 'difusion', 'Difusión'
        SIN_FINES_DE_LUCRO = 'reservable_sin_fines_de_lucro', 'Reservable sin fines de lucro'

    proveedor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='actividades',
        limit_choices_to={'rol': 'proveedor'},
    )
    titulo = models.CharField(max_length=120)
    descripcion = models.TextField()
    modalidad = models.CharField(
        max_length=40, choices=Modalidad.choices, default=Modalidad.RESERVABLE
    )
    categoria = models.ForeignKey(
        Categoria,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='actividades',
    )
    ubicacion = models.CharField(max_length=150, blank=True)
    imagen = models.ImageField(upload_to='actividades/', blank=True)
    precio = models.PositiveIntegerField(null=True, blank=True)
    correo = models.EmailField(blank=True)
    telefono = models.CharField(max_length=20, blank=True)
    sitio_web = models.URLField(blank=True)
    facebook = models.URLField(blank=True)
    instagram = models.URLField(blank=True)
    publicada = models.BooleanField(default=True)
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-creada_en']
        verbose_name_plural = 'actividades'

    def __str__(self):
        return self.titulo
    
    @property
    def tiene_precio(self):
        return bool(self.precio)

    @property
    def precio_texto(self):
        if self.precio is None:
            return 'Precio por confirmar'
        if self.precio == 0:
            return 'Sin costo'
        return '$' + f'{self.precio:,}'.replace(',', '.')
    
    @property
    def disponibilidades_futuras(self):
        ahora = timezone.localtime()
        hoy = ahora.date()
        return [
            d for d in self.disponibilidades.all()
            if d.fecha > hoy or (d.fecha == hoy and (d.hora is None or d.hora >= ahora.time()))
        ]
    @property
    def proxima_disponibilidad(self):
        futuras = self.disponibilidades_futuras
        con_cupos = [d for d in futuras if d.cupos_disponibles > 0]
        if con_cupos:
            return con_cupos[0]
        return futuras[0] if futuras else None

    @property
    def es_reservable(self):
        if self.modalidad == self.Modalidad.DIFUSION:
            return False
        return any(d.cupos_disponibles > 0 for d in self.disponibilidades_futuras)

    @property
    def imagen_url(self):
        imagenes = list(self.imagenes.all())
        if imagenes:
            return imagenes[0].imagen.url
        if self.imagen:  # respaldo mientras exista el campo antiguo
            return self.imagen.url
        return static('actividades/img/sin-imagen.png')


class Disponibilidad(models.Model):
    actividad = models.ForeignKey(
        Actividad, on_delete=models.CASCADE, related_name='disponibilidades'
    )
    fecha = models.DateField()
    hora = models.TimeField(null=True, blank=True)
    cupos_totales = models.PositiveIntegerField(default=0)
    cupos_reservados = models.PositiveIntegerField(default=0)

    @property
    def cupos_disponibles(self):
        return max(self.cupos_totales - self.cupos_reservados, 0)

    class Meta:
        ordering = ['fecha', 'hora']
        verbose_name_plural = 'disponibilidades'
        constraints = [
        models.CheckConstraint(
            condition=models.Q(cupos_reservados__lte=models.F('cupos_totales')),
            name='reservados_no_superan_totales',
            ),
        ]

    def __str__(self):
        return f'{self.actividad} · {self.fecha} {self.hora or ""} · {self.cupos_disponibles} cupos'

class ImagenActividad(models.Model):
    actividad = models.ForeignKey(
        Actividad, on_delete=models.CASCADE, related_name='imagenes'
    )
    imagen = models.ImageField(upload_to='actividades/')
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['orden', 'id']
        verbose_name_plural = 'imágenes de actividad'

    def __str__(self):
        return f'{self.actividad} · imagen {self.orden + 1}'