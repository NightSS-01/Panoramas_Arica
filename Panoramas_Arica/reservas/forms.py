import re
from django import forms
from django.utils import timezone
from django.db.models import F, Q, Sum
from actividades.models import Disponibilidad
from .models import Reserva, Asistente
from cuentas.forms_cuentas import NombrePersonaMixin, TelefonoMixin, PATRON_NOMBRE

MAX_CUPOS_POR_PERSONA = 6
def rut_valido(texto):
    """Valida el dígito verificador de un RUT chileno (módulo 11)."""
    rut = re.sub(r'[.\-\s]', '', texto).upper()
    if not 8 <= len(rut) <= 9 or not rut[:-1].isdigit():
        return False
    cuerpo, digito = rut[:-1], rut[-1]
    suma, factor = 0, 2
    for numero in reversed(cuerpo):
        suma += int(numero) * factor
        factor = 2 if factor == 7 else factor + 1
    resto = 11 - suma % 11
    esperado = '0' if resto == 11 else 'K' if resto == 10 else str(resto)
    return digito == esperado
class ReservaForm(forms.Form):
    disponibilidad = forms.ModelChoiceField(
        queryset=Disponibilidad.objects.none(),
        label='Fecha y hora',
        empty_label=None,
        widget=forms.RadioSelect,
    )
    cantidad = forms.IntegerField(
        label='Cantidad de personas',
        min_value=1,
        max_value=MAX_CUPOS_POR_PERSONA,
        initial=1,
        widget=forms.NumberInput(attrs={'class': 'form-control'}),
    )
    acepta_politicas = forms.BooleanField(
        required=True,
        label='He leído y acepto las políticas de reserva y cancelación',
        error_messages={'required': 'Debes aceptar las políticas para continuar.'},
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, actividad,usuario,  **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        ahora = timezone.localtime()
        campo = self.fields['disponibilidad']
        campo.queryset = actividad.disponibilidades.filter(
            Q(fecha__gt=ahora.date())
            | Q(fecha=ahora.date(), hora__isnull=True)
            | Q(fecha=ahora.date(), hora__gte=ahora.time()),
            cupos_totales__gt=F('cupos_reservados'),
        )
        campo.label_from_instance = self._etiqueta
        if not self.is_bound:
            primera = campo.queryset.first()
            if primera:
                campo.initial = primera.pk

    @staticmethod
    def _etiqueta(d):
        hora = f' · {d.hora:%H:%M}' if d.hora else ''
        return f'{d.fecha:%d/%m/%Y}{hora} — {d.cupos_disponibles} cupos disponibles'

    def clean(self):
        datos = super().clean()
        disponibilidad = datos.get('disponibilidad')
        cantidad = datos.get('cantidad')
        acepta_politicas = forms.BooleanField(
        required=True,
        label='He leído y acepto las políticas de reserva y cancelación',
        error_messages={'required': 'Debes aceptar las políticas para continuar.'},
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        )
        if not (disponibilidad and cantidad):
            return datos

        if cantidad > disponibilidad.cupos_disponibles:
            self.add_error(
                'cantidad', f'Solo quedan {disponibilidad.cupos_disponibles} cupos para esa salida.'
            )
            return datos

        ya_tiene = Reserva.objects.filter(
            usuario=self.usuario,
            disponibilidad=disponibilidad,
            estado__in=[Reserva.Estado.PENDIENTE, Reserva.Estado.CONFIRMADA],
        ).aggregate(total=Sum('cantidad'))['total'] or 0
        puede = MAX_CUPOS_POR_PERSONA - ya_tiene

        if cantidad > puede:
            if puede <= 0:
                mensaje = (f'Ya tienes {MAX_CUPOS_POR_PERSONA} cupos en esta salida, '
                           'que es el máximo por persona.')
            else:
                mensaje = (f'Ya tienes {ya_tiene} cupos en esta salida; '
                           f'puedes reservar como máximo {puede} más.')
            self.add_error('cantidad', mensaje)
        return datos

class AsistenteForm(NombrePersonaMixin, TelefonoMixin, forms.ModelForm):
    class Meta:
        model = Asistente
        fields = ['nombre', 'documento_tipo', 'documento', 'pais', 'telefono',
                  'email', 'genero', 'edad', 'observaciones']
        labels = {
            'nombre': 'Nombre completo',
            'documento_tipo': 'Tipo de documento',
            'documento': 'Número de documento',
            'pais': 'País',
            'telefono': 'Teléfono',
            'email': 'Correo electrónico',
            'genero': 'Género',
            'edad': 'Edad',
            'observaciones': 'Observaciones adicionales',
        }
        widgets = {
            'nombre': forms.TextInput(attrs={'placeholder': 'Nombre y apellido'}),
            'documento': forms.TextInput(attrs={'placeholder': 'Ej. 12.345.678-5'}),
            'pais': forms.TextInput(attrs={'placeholder': 'Ej. Chile'}),
            'telefono': forms.TextInput(attrs={'placeholder': '+56 9 1234 5678'}),
            'edad': forms.NumberInput(attrs={'min': 0, 'max': 120}),
            'observaciones': forms.Textarea(attrs={
                'rows': 2, 'placeholder': 'Alergias, movilidad reducida, otra información útil…',
            }),
        }

    def __init__(self, *args, es_titular=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.es_titular = es_titular
        self.fields['telefono'].required = es_titular
        self.fields['email'].required = es_titular
        for campo in self.fields.values():
            clase = 'form-select' if isinstance(campo.widget, forms.Select) else 'form-control'
            campo.widget.attrs['class'] = clase

    def clean_nombre(self):
        nombre = self._limpiar_nombre('nombre', 'El nombre')
        if len(nombre.split()) < 2:
            raise forms.ValidationError('Escribe el nombre completo (nombre y apellido).')
        return nombre

    def clean_pais(self):
        pais = ' '.join(self.cleaned_data['pais'].split())
        if len(pais) < 2 or not PATRON_NOMBRE.fullmatch(pais):
            raise forms.ValidationError('Indica un país válido.')
        return pais

    def clean_edad(self):
        edad = self.cleaned_data['edad']
        if edad > 120:
            raise forms.ValidationError('Indica una edad entre 0 y 120 años.')
        return edad

    def clean(self):
        datos = super().clean()
        tipo = datos.get('documento_tipo')
        documento = datos.get('documento', '').strip()
        if tipo and documento:
            if tipo == Asistente.TipoDocumento.RUT:
                if rut_valido(documento):
                    limpio = re.sub(r'[.\-\s]', '', documento).upper()
                    datos['documento'] = f'{limpio[:-1]}-{limpio[-1]}'
                else:
                    self.add_error('documento', 'RUT inválido. Revisa el número y el dígito verificador.')
            else:
                limpio = re.sub(r'[\s\-]', '', documento).upper()
                if re.fullmatch(r'[A-Z0-9]{5,20}', limpio):
                    datos['documento'] = limpio
                else:
                    self.add_error('documento', 'Usa solo letras y números (entre 5 y 20 caracteres).')
        return datos

    
class BaseAsistenteFormSet(forms.BaseFormSet):
    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        kwargs['es_titular'] = index == 0        # el primero es el titular
        if index is not None:                    # el molde (index None) no lleva esto
            kwargs['empty_permitted'] = False    # ningún formulario puede quedar vacío
        return kwargs

AsistenteFormSet = forms.formset_factory(
    AsistenteForm,
    formset=BaseAsistenteFormSet,
    extra=0,
    max_num=MAX_CUPOS_POR_PERSONA,
    validate_max=True,
)