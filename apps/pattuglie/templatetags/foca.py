from django import template

from apps.anagrafica.foca import etichetta_livello

register = template.Library()

register.filter("livello_foca", etichetta_livello)
