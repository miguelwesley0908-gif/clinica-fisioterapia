"""Entrada HTTP da aplicação na Vercel."""

from clinica.server import ClinicHandler


class handler(ClinicHandler):
    """Expõe o servidor HTTP como função Python reconhecida pela Vercel."""
