"""Widget comuni ai form del progetto."""

from django import forms


class DataInput(forms.DateInput):
    """Campo data del browser. Il valore va sempre scritto in formato ISO: con quello italiano
    di `forms.DateInput` il browser lo rifiuta e mostra il campo vuoto."""

    input_type = "date"

    def __init__(self, attrs=None):
        super().__init__(attrs=attrs, format="%Y-%m-%d")
