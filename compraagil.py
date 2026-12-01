#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compra Ágil (API v2 de Mercado Público).

Diferencias con la API v1 que usa radar.py para licitaciones:
  · otro host: api2.mercadopublico.cl
  · el ticket va en una CABECERA, no en la URL
  · exige User-Agent, si no el WAF responde 403
  · tamano_pagina tope 50
  · paginacion.total_resultados nunca pasa de 10.000, y hay más publicadas que
    eso, así que el listado nacional deja cosas fuera. Por eso se recorre
    region=1..16 y se deduplica por código.

Todo esto está sin documentar oficialmente: viene de ingeniería inversa
publicada por terceros y verificada contra la API real en octubre de 2026.
Puede cambiar sin aviso, así que NADA aquí puede voltear el radar de
licitaciones: ante cualquier falla se devuelve lo que se alcanzó a juntar y se
marca `truncado`.
"""

from __future__ import annotations

import time
from typing import Any

import requests

BASE = "https://api2.mercadopublico.cl/v2/compra-agil"
UA = "radar-mp/2.0 (monitoreo de compras publicas)"
TAMANO_PAGINA = 50          # el máximo que acepta la API
REGIONES = range(1, 17)
PAUSA = 1.05                # ~1 consulta por segundo; más rápido da 429


class CompraAgil:
    def __init__(self, ticket: str, pausa: float = PAUSA, max_paginas: int = 40):
        self.s = requests.Session()
        self.s.headers.update({"ticket": ticket, "User-Agent": UA,
                               "Accept": "application/json"})
        self.pausa = pausa
        self.max_paginas = max_paginas      # tope por región, para no eternizarse
        self.llamadas = 0
        self.errores: list[str] = []

    # ------------------------------------------------------------------
    def _get(self, url: str, params: dict | None = None) -> dict | None:
        espera = 2.0
        for intento in range(5):
            try:
                self.llamadas += 1
                r = self.s.get(url, params=params, timeout=60)
                if r.status_code == 200:
                    js = r.json()
                    if isinstance(js, dict) and js.get("success") == "NOK":
                        self.errores.append(_mensaje_error(js))
                        return None
                    time.sleep(self.pausa)
                    return js
                if r.status_code == 401:
                    self.errores.append("ticket rechazado por la API v2 (401)")
                    return None
                if r.status_code == 400:
                    try:
                        self.errores.append(_mensaje_error(r.json()))
                    except Exception:
                        self.errores.append(f"HTTP 400 en {url}")
                    return None
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(espera)
                    espera = min(espera * 1.8, 30)
                    continue
                self.errores.append(f"HTTP {r.status_code} en {url}")
                return None
            except Exception as e:
                if intento == 4:
                    self.errores.append(f"{type(e).__name__} en {url}")
                    return None
                time.sleep(espera)
                espera = min(espera * 1.8, 30)
        return None

    # ------------------------------------------------------------------
    def publicadas(self) -> tuple[list[dict], bool]:
        """Todas las Compras Ágiles publicadas. Devuelve (lista, truncado)."""
        vistos: dict[str, dict] = {}
        truncado = False
        for region in REGIONES:
            pagina = 1
            while pagina <= self.max_paginas:
                js = self._get(BASE, {"estado": "publicada",
                                      "tamano_pagina": TAMANO_PAGINA,
                                      "numero_pagina": pagina,
                                      "region": region})
                if js is None:
                    truncado = True
                    break
                items = _items(js)
                for it in items:
                    cod = _codigo(it)
                    if cod:
                        vistos.setdefault(cod, it)
                if len(items) < TAMANO_PAGINA:
                    break
                pagina += 1
            else:
                truncado = True          # se acabaron las páginas permitidas
        return list(vistos.values()), truncado

    def detalle(self, codigo: str) -> dict | None:
        return self._get(f"{BASE}/{codigo}")


# ----------------------------------------------------------------------
# La forma exacta de la respuesta no está documentada. Estas funciones
# aceptan varios nombres de campo para que un cambio de la API no bote el
# radar completo: si algo no calza, el campo queda vacío y se sigue.
# ----------------------------------------------------------------------

def _mensaje_error(js: Any) -> str:
    """Convierte {"errors":[{"mensaje":..,"detalle":..}]} en una línea legible."""
    if isinstance(js, dict):
        errs = js.get("errors")
        if isinstance(errs, list) and errs and isinstance(errs[0], dict):
            e = errs[0]
            partes = [str(e.get(k)) for k in ("mensaje", "detalle") if e.get(k)]
            if partes:
                return " — ".join(partes)
    return "la API respondió un error sin detalle"


def _items(js: Any) -> list[dict]:
    """Saca la lista de compras del sobre que devuelve la API v2.

    El sobre real, confirmado contra la API el 01-12-2026, es
    {"success": "OK"|"NOK", "trace": ..., "payload": ..., "errors": [...]}.
    `payload` puede traer la lista directamente o un objeto con la lista
    adentro, así que se desenvuelve antes de buscar.
    """
    if isinstance(js, list):
        return [x for x in js if isinstance(x, dict)]
    if not isinstance(js, dict):
        return []
    if isinstance(js.get("payload"), (list, dict)):
        js = {"payload": js["payload"]} if isinstance(js["payload"], list) else js["payload"]
        if isinstance(js, dict) and isinstance(js.get("payload"), list):
            return [x for x in js["payload"] if isinstance(x, dict)]
    if not isinstance(js, dict):
        return []
    for clave in ("datos", "data", "resultados", "items", "listado", "Listado",
                  "compras", "elementos", "content", "payload", "compras_agiles"):
        v = js.get(clave)
        if isinstance(v, list):
            return [x for x in v if isinstance(x, dict)]
        if isinstance(v, dict):
            for k2 in ("datos", "data", "items", "resultados"):
                if isinstance(v.get(k2), list):
                    return [x for x in v[k2] if isinstance(x, dict)]
    return []


def _primero(d: dict, *claves: str) -> Any:
    for k in claves:
        if k in d and d[k] not in (None, ""):
            return d[k]
        for kk in d:
            if kk.lower().replace("_", "") == k.lower().replace("_", ""):
                if d[kk] not in (None, ""):
                    return d[kk]
    return None


def _codigo(it: dict) -> str:
    v = _primero(it, "codigo", "Codigo", "id", "numero", "CodigoExterno")
    return str(v) if v is not None else ""


def normaliza_item(it: dict) -> dict:
    """Lleva un elemento de la API v2 a la forma que usa el resto del radar."""
    inst = _primero(it, "institucion", "comprador", "organismo") or {}
    if not isinstance(inst, dict):
        inst = {}
    return {
        "codigo": _codigo(it),
        "nombre": str(_primero(it, "nombre", "titulo", "descripcion", "Nombre") or "").strip(),
        "organismo": str(_primero(inst, "organismo_comprador", "nombre", "razon_social")
                         or _primero(it, "organismo_comprador", "organismo") or "").strip(),
        "unidad": str(_primero(inst, "unidad_compra", "unidad") or "").strip(),
        "region": str(_primero(inst, "nombre_region", "region")
                      or _primero(it, "nombre_region", "region") or "").strip(),
        "monto_bruto": _primero(it, "monto_disponible", "monto", "montoDisponible",
                                "presupuesto", "monto_estimado"),
        "moneda": str(_primero(it, "moneda", "Moneda") or "CLP"),
        "fecha_publicacion": _primero(it, "fecha_publicacion", "fechaPublicacion",
                                      "fecha_inicio"),
        "fecha_cierre": _primero(it, "fecha_cierre", "fechaCierre", "fecha_termino"),
        "cotizaciones": _primero(it, "cantidad_cotizaciones", "cotizaciones_enviadas",
                                 "total_cotizaciones"),
        "_crudo": it,
    }


def ficha_url(codigo: str) -> str:
    return f"https://buscador.mercadopublico.cl/compra-agil?texto={codigo}"
