from django import forms
from django.db import transaction
from django.utils import timezone
from reservas.models import Reserva
from .models import Actividad, Disponibilidad, ImagenActividad, MAX_IMAGENES
from urllib.parse import urlsplit
from cuentas.forms_cuentas import TelefonoMixin

MAX_CUPOS_POR_SALIDA = 500
MAX_PRECIO = 500000
LARGO_MIN_TITULO = 5
LARGO_MIN_DESCRIPCION = 30
MIN_ANCHO_IMAGEN = 1200
MIN_ALTO_IMAGEN = 675

class ActividadForm(TelefonoMixin,forms.ModelForm):

    class Meta:
        model = Actividad
        fields = ['titulo', 'descripcion', 'categoria', 'modalidad', 'ubicacion', 'precio','correo', 'telefono', 'sitio_web', 'facebook', 'instagram']
        widgets = {
            'titulo': forms.TextInput(attrs={'placeholder': 'Ej. Ruta fotográfica por el humedal'}),
            'descripcion': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'Describe la experiencia, qué incluye y qué podrán descubrir…',
            }),
            'ubicacion': forms.TextInput(attrs={'placeholder': 'Ej. Muelle de pescadores, Arica'}),
            'precio': forms.NumberInput(attrs={'placeholder': '$ CLP', 'min': 0, 'max': MAX_PRECIO}),
            'correo': forms.EmailInput(attrs={'placeholder': 'contacto@tuempresa.cl'}),
            'telefono': forms.TextInput(attrs={'placeholder': '+56 9 1234 5678'}),
            'sitio_web': forms.TextInput(attrs={'placeholder': 'www.tuempresa.cl'}),
            'facebook': forms.TextInput(attrs={'placeholder': 'facebook.com/tuempresa'}),
            'instagram': forms.TextInput(attrs={'placeholder': 'instagram.com/tuempresa'}),
        }
    def _validar_red(self, campo, dominio):
        url = self.cleaned_data.get(campo, '')
        if url:
            host = urlsplit(url).hostname or ''
            if host != dominio and not host.endswith('.' + dominio):
                raise forms.ValidationError(f'Ingresa un enlace de {dominio}.')
        return url

    def clean_facebook(self):
        return self._validar_red('facebook', 'facebook.com')

    def clean_instagram(self):
        return self._validar_red('instagram', 'instagram.com')
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for campo in self.fields.values():
            campo.widget.attrs['class'] = 'campo__control'
        self.fields['categoria'].empty_label = 'Sin categoría'
    
    def clean_titulo(self):
        titulo = self.cleaned_data['titulo']
        if len(titulo) < LARGO_MIN_TITULO:
            raise forms.ValidationError(f'El nombre debe tener al menos {LARGO_MIN_TITULO} caracteres.')
        return titulo

    def clean_descripcion(self):
        descripcion = self.cleaned_data['descripcion']
        if len(descripcion) < LARGO_MIN_DESCRIPCION:
            raise forms.ValidationError(
                f'La descripción debe tener al menos {LARGO_MIN_DESCRIPCION} caracteres.'
            )
        return descripcion

    def clean_precio(self):
        precio = self.cleaned_data.get('precio')
        if precio is not None and precio > MAX_PRECIO:
            maximo = f'${MAX_PRECIO:,}'.replace(',', '.')
            raise forms.ValidationError(
                f'El precio máximo es {maximo}. Revisa que no tenga ceros de más.'
            )
        return precio

    def clean(self):
        datos = super().clean()
        modalidad = datos.get('modalidad')
        precio = datos.get('precio')

        if modalidad and modalidad != Actividad.Modalidad.DIFUSION and not datos.get('ubicacion'):
            self.add_error('ubicacion', 'Indica el lugar de encuentro.')

        if 'precio' not in self.errors:  # si el precio ya tiene un error, no repetirlo
            if modalidad == Actividad.Modalidad.SIN_FINES_DE_LUCRO:
                if precio:
                    self.add_error(
                        'precio',
                        'Una actividad sin fines de lucro no puede tener precio. Déjalo vacío o en 0.',
                    )
                else:
                    datos['precio'] = 0
            elif modalidad == Actividad.Modalidad.RESERVABLE and precio is None:
                self.add_error('precio', 'Indica el precio por persona (usa 0 si es gratuita).')
        if modalidad == Actividad.Modalidad.DIFUSION and self.instance.pk:
            ahora = timezone.now()
            vigentes = [
                r for r in self.instance.reservas.filter(
                    estado__in=[Reserva.Estado.PENDIENTE, Reserva.Estado.CONFIRMADA]
                )
                if r.inicio_salida > ahora
            ]
            if vigentes:
                self.add_error(
                    'modalidad',
                    'No puedes cambiar a difusión: la actividad tiene reservas vigentes.',
                ) 
        return datos
    
    @transaction.atomic
    def guardar(self, proveedor):
        actividad = super().save(commit=False)
        actividad.proveedor = proveedor
        actividad.save()
        return actividad
    
class DisponibilidadForm(forms.ModelForm):
    class Meta:
        model = Disponibilidad
        fields = ['fecha', 'hora', 'cupos_totales']
        widgets = {
            'fecha': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'hora': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'cupos_totales': forms.NumberInput(attrs={'min': 1, 'max': MAX_CUPOS_POR_SALIDA}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['hora'].required = True
        for campo in self.fields.values():
            campo.widget.attrs['class'] = 'campo__control'
        if not self.instance.pk:
            self.initial['cupos_totales'] = None

    def clean_fecha(self):
        fecha = self.cleaned_data.get('fecha')
        es_la_misma = self.instance.pk and fecha == self.instance.fecha
        if fecha and fecha < timezone.localdate() and not es_la_misma:
            raise forms.ValidationError('La fecha no puede ser anterior a hoy.')
        return fecha

    def clean(self):
        datos = super().clean()
        if self.instance.pk and self.instance.cupos_reservados > 0:
            if {'fecha', 'hora'} & set(self.changed_data):
                raise forms.ValidationError(
                    'Esta salida ya tiene reservas: no se puede cambiar su fecha ni su hora.'
                )
        return datos
    
    def clean_cupos_totales(self):
        total = self.cleaned_data['cupos_totales']
        reservados = self.instance.cupos_reservados if self.instance.pk else 0
        if total < max(reservados, 1):
            raise forms.ValidationError(
                f'Ya hay {reservados} cupos reservados; el total no puede ser menor.'
            )
        return total

    
class BaseDisponibilidadFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        vistas = set()
        for form in self.forms:
            if not hasattr(form, 'cleaned_data'):
                continue
            if form.cleaned_data.get('DELETE'):
                if form.instance.pk and form.instance.cupos_reservados > 0:
                    raise forms.ValidationError(
                        'No puedes eliminar una salida que ya tiene reservas.'
                    )
                continue
            clave = (form.cleaned_data.get('fecha'), form.cleaned_data.get('hora'))
            if None in clave:
                continue
            if clave in vistas:
                raise forms.ValidationError('Hay dos salidas con la misma fecha y hora.')
            vistas.add(clave)

class ImagenActividadForm(forms.ModelForm):
    class Meta:
        model = ImagenActividad
        fields = ['imagen']
        widgets = {
            'imagen': forms.FileInput(attrs={'accept': 'image/jpeg,image/png', 'hidden': True}),
        }

    def clean_imagen(self):
        imagen = self.cleaned_data.get('imagen')
        # Solo se revisa si se subió un archivo nuevo (si no cambió, llega la imagen ya guardada)
        if imagen and hasattr(imagen, 'image'):
            if imagen.size > 2 * 1024 * 1024:
                raise forms.ValidationError('La imagen no puede pesar más de 2 MB.')
            if imagen.image.format not in ('JPEG', 'PNG'):
                raise forms.ValidationError('Solo se aceptan imágenes JPG o PNG.')
            ancho, alto = imagen.image.width, imagen.image.height
            if ancho < MIN_ANCHO_IMAGEN or alto < MIN_ALTO_IMAGEN:
                raise forms.ValidationError(
                    f'La imagen mide {ancho}×{alto} px; el mínimo es '
                    f'{MIN_ANCHO_IMAGEN}×{MIN_ALTO_IMAGEN} px para que se vea nítida.'
                )
        return imagen

ImagenFormSet = forms.inlineformset_factory(
    Actividad, ImagenActividad,
    form=ImagenActividadForm,
    extra=MAX_IMAGENES,
    max_num=MAX_IMAGENES,
    validate_max=True,
    can_delete=True,
)

DisponibilidadFormSet = forms.inlineformset_factory(
    Actividad, Disponibilidad,
    form=DisponibilidadForm,
    formset=BaseDisponibilidadFormSet,
    extra=1,
    can_delete=True,
)

