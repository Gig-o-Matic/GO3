from django import forms
from django.utils.translation import gettext_lazy as _
from band.models import ProtoBand

class BandRequestForm(forms.ModelForm):

    class Meta:
        model = ProtoBand
        fields = ['name', 'hometown', 'description', 'timezone',]

        labels = {
            'name': _('Band Name'),
            'hometown': _("Hometown"),
            'description': _("Band Description"),
        }
