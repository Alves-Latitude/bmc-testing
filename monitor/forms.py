from django import forms
from .models import Host


class HostForm(forms.ModelForm):
    class Meta:
        model = Host
        fields = ["hostname", "ip", "modelo", "datacenter", "usuario", "senha", "timeout_sensores", "ativo"]
        widgets = {
            "senha": forms.PasswordInput(render_value=True),
        }
