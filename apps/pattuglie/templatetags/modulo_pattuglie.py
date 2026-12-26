from django import template

from apps.pattuglie import modulo

register = template.Library()

register.simple_tag(modulo.attivo, name="modulo_pattuglie_attivo")
