from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db_avsf

router = APIRouter(
    prefix="/avisos",
    tags=["Avisos"]
)


class MensajeCreate(BaseModel):
    mensaje: str
    id_usuario_alta: str = "1"


def _armar_estado_mensajes(total: int, leidos: int, sin_leer: int, recientes_sin_leer: int, hay_recientes: bool) -> dict:
    total = total or 0
    leidos = leidos or 0
    sin_leer = sin_leer or 0
    recientes_sin_leer = recientes_sin_leer or 0
    hay_recientes = bool(hay_recientes)

    if sin_leer > 0:
        semaforo = "rojo"
    elif total > 0 and not hay_recientes:
        semaforo = "verde"
    else:
        semaforo = "ambar"

    return {
        "leidos": leidos,
        "total": total,
        "semaforo": semaforo,
        "parpadea": recientes_sin_leer > 0,
    }


@router.get("/")
def listar_avisos(db: Session = Depends(get_db_avsf)):
    sql = text("""
        SELECT
            a.id_aviso,
            a.asunto,
            a.fec_alta,
            a.fec_cierre,
            a.incidencia,
            COALESCE(ad.nombre_corto, ad.aduana, '') AS aduana,
            COALESCE(ar.nombre, '') AS area_solicitante,
            COALESCE(ap.desc_apro, 'Pendiente') AS aprobacion,
            COUNT(m.id_msg_aviso) AS total_mensajes,
            COUNT(m.fec_lectura) AS mensajes_leidos,
            COUNT(m.id_msg_aviso) FILTER (WHERE m.fec_lectura IS NULL) AS mensajes_sin_leer,
            COUNT(m.id_msg_aviso) FILTER (
                WHERE m.fec_lectura IS NULL
                  AND m.fec_alta >= NOW() - INTERVAL '7 days'
            ) AS recientes_sin_leer,
            BOOL_OR(m.fec_alta >= NOW() - INTERVAL '7 days') AS hay_recientes
        FROM avsf_det_avisos a
        LEFT JOIN avsf_cat_aduanas ad ON a.clave_aduana_3 = ad.clave_aduana_3
        LEFT JOIN avsf_cat_area ar ON a.id_area = ar.id_area
        LEFT JOIN avsf_cat_est_apro_aviso ap ON a.id_edo_apro = ap.id_edo_apro
        LEFT JOIN avsf_det_mensajes m
            ON m.id_aviso = a.id_aviso
           AND m.b_status = 0
        GROUP BY
            a.id_aviso,
            a.asunto,
            a.fec_alta,
            a.fec_cierre,
            a.incidencia,
            ad.nombre_corto,
            ad.aduana,
            ar.nombre,
            ap.desc_apro
        ORDER BY a.id_aviso DESC
    """)

    rows = db.execute(sql).mappings().all()

    return [
        {
            "id": r["id_aviso"],
            "aviso_num": str(r["id_aviso"]),
            "asunto": r["asunto"] or "",
            "aduana": r["aduana"],
            "area_solicitante": r["area_solicitante"],
            "fecha_solicitud": r["fec_alta"].strftime("%Y-%m-%d %H:%M") if r["fec_alta"] else "",
            "fecha_cierre": r["fec_cierre"].strftime("%Y-%m-%d %H:%M") if r["fec_cierre"] else "Pendiente",
            "aprobacion": r["aprobacion"],
            "incidencia": r["incidencia"] or "Sin Incidencia",
            "estado_mensajes": _armar_estado_mensajes(
                r["total_mensajes"],
                r["mensajes_leidos"],
                r["mensajes_sin_leer"],
                r["recientes_sin_leer"],
                r["hay_recientes"],
            ),
        }
        for r in rows
    ]


@router.post("/{id_aviso}/mensajes/leer")
def marcar_mensajes_leidos(id_aviso: int, db: Session = Depends(get_db_avsf)):
    sql = text("""
        UPDATE avsf_det_mensajes
        SET fec_lectura = NOW()
        WHERE id_aviso = :id_aviso
          AND fec_lectura IS NULL
          AND b_status = 0
    """)
    db.execute(sql, {"id_aviso": id_aviso})
    db.commit()
    return {"ok": True, "id_aviso": id_aviso}


@router.get("/{id_aviso}/mensajes")
def listar_mensajes_aviso(id_aviso: int, db: Session = Depends(get_db_avsf)):
    sql = text("""
        SELECT
            m.id_msg_aviso,
            m.id_aviso,
            m.clave_aduana_3,
            m.mensaje,
            m.fec_alta,
            m.id_usuario_alta,
            m.fec_lectura,
            COALESCE(
                NULLIF(TRIM(CONCAT_WS(' ', u.nombres, u.paterno, u.materno)), ''),
                'Usuario ' || COALESCE(m.id_usuario_alta, 'Sistema')
            ) AS autor
        FROM avsf_det_mensajes m
        LEFT JOIN avsf_det_usuarios u
            ON CAST(u.id_usuario AS TEXT) = m.id_usuario_alta
        WHERE m.id_aviso = :id_aviso
          AND m.b_status = 0
        ORDER BY m.fec_alta ASC, m.id_msg_aviso ASC
    """)
    rows = db.execute(sql, {"id_aviso": id_aviso}).mappings().all()

    return [
        {
            "id": r["id_msg_aviso"],
            "id_aviso": r["id_aviso"],
            "autor": r["autor"],
            "mensaje": r["mensaje"] or "",
            "fecha": r["fec_alta"].strftime("%Y-%m-%d %H:%M") if r["fec_alta"] else "",
            "leido": r["fec_lectura"] is not None,
        }
        for r in rows
    ]


@router.post("/{id_aviso}/mensajes")
def crear_mensaje_aviso(id_aviso: int, payload: MensajeCreate, db: Session = Depends(get_db_avsf)):
    texto = payload.mensaje.strip()
    if not texto:
        raise HTTPException(status_code=400, detail="El mensaje no puede estar vacío")

    aviso = db.execute(
        text("SELECT clave_aduana_3 FROM avsf_det_avisos WHERE id_aviso = :id_aviso"),
        {"id_aviso": id_aviso},
    ).mappings().first()

    if not aviso:
        raise HTTPException(status_code=404, detail="Aviso no encontrado")

    sql_insert = text("""
        INSERT INTO avsf_det_mensajes (
            id_aviso, clave_aduana_3, mensaje, fec_alta, id_usuario_alta, fec_lectura, b_status
        )
        VALUES (
            :id_aviso, :clave_aduana_3, :mensaje, NOW(), :id_usuario_alta, NULL, 0
        )
        RETURNING id_msg_aviso, fec_alta
    """)

    nuevo = db.execute(
        sql_insert,
        {
            "id_aviso": id_aviso,
            "clave_aduana_3": aviso["clave_aduana_3"],
            "mensaje": texto,
            "id_usuario_alta": payload.id_usuario_alta,
        },
    ).mappings().first()
    db.commit()

    return {
        "id": nuevo["id_msg_aviso"],
        "id_aviso": id_aviso,
        "autor": "Usuario actual",
        "mensaje": texto,
        "fecha": nuevo["fec_alta"].strftime("%Y-%m-%d %H:%M") if nuevo["fec_alta"] else "",
        "leido": False,
    }