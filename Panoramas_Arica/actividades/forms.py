from django import forms
from django.db import transaction
from django.utils import timezone

from .models import Actividad, Disponibilidad


class ActividadForm(forms.ModelForm):

    class Meta:
        model = Actividad
        fields = ['titulo', 'descripcion', 'categoria', 'modalidad', 'precio', 'imagen']
        widgets = {
            'titulo': forms.TextInput(attrs={'placeholder': 'Ej. Ruta fotográfica por el humedal'}),
            'descripcion': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'Describe la experiencia, qué incluye y qué podrán descubrir…',
            }),
            'precio': forms.NumberInput(attrs={'placeholder': '$ CLP', 'min': 0}),
            'imagen': forms.FileInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nombre, campo in self.fields.items():
            if nombre != 'imagen':
                campo.widget.attrs['class'] = 'campo__control'
        self.fields['categoria'].empty_label = 'Sin categoría'
        self.fields['imagen'].widget.attrs.update(
            {'hidden': True, 'accept': 'image/jpeg,image/png'}
        )
    def clean_imagen(self):
        imagen = self.cleaned_data.get('imagen')
        if imagen and imagen.size > 2 * 1024 * 1024:
            raise forms.ValidationError('La imagen no puede pesar más de 2 MB.')
        return imagen

    def clean(self):
        datos = super().clean()
        modalidad = datos.get('modalidad')
        precio = datos.get('precio')

        if modalidad == Actividad.Modalidad.SIN_FINES_DE_LUCRO:
            if precio:
                self.add_error(
                    'precio',
                    'Una actividad sin fines de lucro no puede tener precio. Déjalo vacío o en 0.',
                )
            else:
                datos['precio'] = 0  # sin costo: se reserva directo, sin pasar por Webpay
        elif modalidad == Actividad.Modalidad.RESERVABLE:
            if precio is None:
                self.add_error('precio', 'Indica el precio por persona (usa 0 si es gratuita).')
        return datos
    
    @transaction.atomic
    def guardar(self, proveedor):
        actividad = super().save(commit=False)
        actividad.proveedor = proveedor
        actividad.save()
        return actividad

        fecha = self.cleaned_data.get('fecha')
        cupos = self.cleaned_data.get('cupos') or 0
        existente = actividad.disponibilidades.first()

        if fecha:
            if existente:
                existente.fecha = fecha
                existente.cupos = cupos
                existente.save()
            else:
                Disponibilidad.objects.create(actividad=actividad, fecha=fecha, cupos=cupos)
        elif existente:
            existente.delete()
        return actividad

class DisponibilidadForm(forms.ModelForm):
    class Meta:
        model = Disponibilidad
        fields = ['fecha', 'hora', 'cupos_totales']
        widgets = {
            'fecha': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'hora': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'cupos_totales': forms.NumberInput(attrs={'min': 1}),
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

    def save(self, commit=True):
        d = super().save(commit=False)
        d.cupos = d.cupos_disponibles  # mantiene sincronizado el campo antiguo
        if commit:
            d.save()
        return d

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


DisponibilidadFormSet = forms.inlineformset_factory(
    Actividad, Disponibilidad,
    form=DisponibilidadForm,
    formset=BaseDisponibilidadFormSet,
    extra=1,
    can_delete=True,
)