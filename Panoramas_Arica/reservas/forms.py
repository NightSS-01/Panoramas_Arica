from django import forms
from django.utils import timezone
from django.db.models import F, Q, Sum
from actividades.models import Disponibilidad
from .models import Reserva

MAX_CUPOS_POR_PERSONA = 6
class ReservaForm(forms.Form):
    disponibilidad = forms.ModelChoiceField(
        queryset=Disponibilidad.objects.none(),
        label='Fecha y hora',
        empty_label=None,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    cantidad = forms.IntegerField(
        label='Cantidad de personas',
        min_value=1,
        max_value=MAX_CUPOS_POR_PERSONA,
        initial=1,
        widget=forms.NumberInput(attrs={'class': 'form-control'}),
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

    @staticmethod
    def _etiqueta(d):
        hora = f' · {d.hora:%H:%M}' if d.hora else ''
        return f'{d.fecha:%d/%m/%Y}{hora} — {d.cupos_disponibles} cupos disponibles'

    def clean(self):
        datos = super().clean()
        disponibilidad = datos.get('disponibilidad')
        cantidad = datos.get('cantidad')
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