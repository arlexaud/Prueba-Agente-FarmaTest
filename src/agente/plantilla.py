"""Redacción de plantilla: reordena y cita las evidencias sin añadir nada. La usan el LLM simulado y el respaldo del
verificador (cuando el texto del LLM no se puede verificar, se muestran las evidencias tal como salen de las fuentes)."""
from __future__ import annotations


def plantilla_evidencias(evidencias: list[dict], sin_informacion: list[str] | None = None) -> str:
    bloques = []
    for ev in evidencias:
        cuerpo = ev["texto"].strip()
        if "\n" in cuerpo:
            cuerpo = "\n".join(f"  {l}" for l in cuerpo.split("\n"))
            bloques.append(f"**{ev['titulo']}** [{ev['id']}]\n{cuerpo}")
        else:
            cuerpo = cuerpo[2:] if cuerpo.startswith("- ") else cuerpo     # viñeta suelta: sin «: -»
            bloques.append(f"**{ev['titulo']}** [{ev['id']}]: {cuerpo}")
    for m in sin_informacion or []:
        bloques.append(f"No hay información para una parte de la consulta: {m}")
    return "\n\n".join(bloques)
