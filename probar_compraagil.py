#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnóstico de la API de Compra Ágil.

Corre en GitHub Actions (donde sí hay red abierta) y reporta exactamente qué
responde api2.mercadopublico.cl: si el ticket sirve, cómo se llaman los campos
y cuántas Compras Ágiles hay publicadas.

    python probar_compraagil.py

No modifica nada. Es para confirmar antes de confiar: la documentación de esta
API no es oficial.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compraagil as ca  # noqa: E402

ticket = os.environ.get("MP_TICKET", "").strip()
if not ticket:
    print("ERROR: falta MP_TICKET", file=sys.stderr)
    sys.exit(2)

print("=" * 70)
print("DIAGNÓSTICO — API Compra Ágil (api2.mercadopublico.cl)")
print("=" * 70)

s = requests.Session()
s.headers.update({"ticket": ticket, "User-Agent": ca.UA, "Accept": "application/json"})

# ---- 1. ¿Responde? ----
print("\n[1] Una página de la región 13 (Metropolitana)")
try:
    r = s.get(ca.BASE, params={"estado": "publicada", "tamano_pagina": 5,
                               "numero_pagina": 1, "region": 13}, timeout=60)
    print(f"    HTTP {r.status_code}  ({len(r.content)} bytes)")
except Exception as e:
    print(f"    FALLÓ la conexión: {type(e).__name__}: {e}")
    sys.exit(1)

if r.status_code == 401:
    print("    El ticket NO sirve para la v2. Cuerpo:", r.text[:300])
    sys.exit(1)
if r.status_code == 403:
    print("    403: el WAF bloqueó. ¿Falta User-Agent?", r.text[:200])
    sys.exit(1)
if r.status_code != 200:
    print("    Respuesta inesperada:", r.text[:400])
    sys.exit(1)

try:
    js = r.json()
except Exception:
    print("    La respuesta no es JSON:", r.text[:300])
    sys.exit(1)

# ---- 2. Forma de la respuesta ----
print("\n[2] Estructura de la respuesta")
print(f"    tipo raíz: {type(js).__name__}")
if isinstance(js, dict):
    print(f"    claves raíz: {list(js.keys())}")
    for k in ("paginacion", "paginación", "meta", "pagination"):
        if isinstance(js.get(k), dict):
            print(f"    {k}: {js[k]}")

items = ca._items(js)
print(f"    elementos detectados en la página: {len(items)}")
if not items:
    print("    !! No se reconoció la lista. JSON recortado:")
    print("   ", json.dumps(js, ensure_ascii=False)[:900])
    sys.exit(1)

print(f"\n[3] Campos del primer elemento ({len(items[0])} claves)")
for k, v in items[0].items():
    muestra = json.dumps(v, ensure_ascii=False)
    print(f"    {k:<28} {muestra[:70]}")

print("\n[4] Cómo lo interpreta el radar")
norm = ca.normaliza_item(items[0])
for k, v in norm.items():
    if k != "_crudo":
        print(f"    {k:<20} {v}")
vacios = [k for k, v in norm.items() if k != "_crudo" and not v]
if vacios:
    print(f"    !! campos que quedaron vacíos: {vacios}")
    print("       (hay que ajustar normaliza_item con los nombres reales de [3])")

# ---- 5. Volumen ----
print("\n[5] Volumen por región (una página por región)")
total = 0
for region in (1, 5, 8, 13):
    try:
        rr = s.get(ca.BASE, params={"estado": "publicada", "tamano_pagina": 1,
                                    "numero_pagina": 1, "region": region}, timeout=60)
        j = rr.json() if rr.status_code == 200 else {}
        pag = j.get("paginacion") or j.get("meta") or {}
        tot = pag.get("total_resultados") or pag.get("total") if isinstance(pag, dict) else None
        print(f"    región {region:>2}: HTTP {rr.status_code}  total_resultados={tot}")
        if isinstance(tot, int):
            total += tot
    except Exception as e:
        print(f"    región {region:>2}: falló ({type(e).__name__})")
import time; time.sleep(1)

# ---- 6. Detalle ----
cod = ca._codigo(items[0])
print(f"\n[6] Detalle de {cod}")
try:
    rd = s.get(f"{ca.BASE}/{cod}", timeout=60)
    print(f"    HTTP {rd.status_code}")
    if rd.status_code == 200:
        d = rd.json()
        raiz = d if isinstance(d, dict) else {}
        print(f"    claves: {list(raiz.keys())[:20]}")
except Exception as e:
    print(f"    falló: {type(e).__name__}")

print("\n" + "=" * 70)
print("RESULTADO: la API de Compra Ágil responde y el radar puede leerla."
      if not vacios else
      "RESULTADO: la API responde, pero hay que ajustar los nombres de campo.")
print("=" * 70)
