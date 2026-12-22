#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build and validate the experiment's normalized SQLite database from CSV exports.

Usage:
    python build_database.py CSV_FOLDER [--db DATABASE_PATH] [--sin-verificar]

Requires only the Python standard library (Python 3.8 or later).
Each run rebuilds the target database.
"""
import argparse, csv, glob, math, os, re, sqlite3, sys, unicodedata
from collections import Counter, defaultdict

# ------------------------------------------------------------------ PROGRAM CONSTANTS (v1.2.x)
FILAS_Y = [130, 250, 370]
COLUMNAS_X = [90, 270, 450, 630]
COLORES = ['rojo', 'azul', 'verde', 'amarillo']
ST_Y = 500
PARAMS = dict(duracion_ronda_s=120, duracion_nivel_s=30, velocidad_px_s=60, prob_animal=0.3, semilla=20260,
              radio_interruptor_px=18, radio_click_px=26)
INTERVALOS = [3.2, 2.5, 2.0, 1.6]
ANIMALES = {'golden_cachorro': 'cachorro', 'maltes': 'cachorro', 'bichon': 'intermedio', 'pug': 'cachorro',
            'bernes': 'adulto', 'pomerania': 'cachorro', 'golden_adulto': 'adulto', 'husky': 'adulto'}
AUDIOS = {'beep_neutro': ('neutro', 0.12), 'perro_feliz_1': ('feliz', 1.463), 'perro_feliz_2': ('feliz', 0.552),
          'perro_feliz_3': ('feliz', 1.2), 'perro_triste_1': ('triste', 0.792), 'perro_triste_2': ('triste', 1.128),
          'perro_triste_3': ('triste', 0.48)}
# (interview CSV code, group, minimum, maximum, description inferred from the column name)
ITEMS = [
    ('afp_gusto_1a7', 'afinidad_perros', 1, 7, 'Afinidad con los perros: gusto'),
    ('afp_compania_1a7', 'afinidad_perros', 1, 7, 'Afinidad con los perros: compañía'),
    ('afp_tierno_1a7', 'afinidad_perros', 1, 7, 'Afinidad con los perros: ternura que le producen'),
    ('afp_ternura_fotos_1a7', 'afinidad_perros', 1, 7, 'Afinidad con los perros: ternura ante fotos'),
    ('afp_sonidos_1a7', 'afinidad_perros', 1, 7, 'Afinidad con los perros: sonidos'),
    ('afp_desear_1a7', 'afinidad_perros', 1, 7, 'Afinidad con los perros: deseo de tener o cuidar uno'),
    ('afp_apego_1a7', 'afinidad_perros', 1, 7, 'Afinidad con los perros: apego'),
    ('miedo_perro_1a7', 'relacion_perros', 1, 7, 'Miedo a los perros'),
    ('gravedad_alergia_1a7', 'relacion_perros', 1, 7, 'Gravedad de la alergia a los perros'),
    ('cachorro_vs_adulto_1a7', 'relacion_perros', 1, 7, 'Preferencia cachorro frente a adulto'),
    ('sensibilidad_emocional_1a7', 'sensibilidad', 1, 7, 'Sensibilidad emocional'),
    ('afectacion_triste_1a7', 'sensibilidad', 1, 7, 'Afectación ante lo triste'),
    ('afectacion_alegre_1a7', 'sensibilidad', 1, 7, 'Afectación ante lo alegre'),
    ('facilidad_ignorar_1a7', 'sensibilidad', 1, 7, 'Facilidad para ignorar estímulos emocionales'),
    ('ansiedad_tarea_1a7', 'linea_base', 1, 7, 'Ansiedad ante la tarea'),
    ('sam_agrado_base_1a9', 'linea_base', 1, 9, 'SAM de agrado antes de la tarea'),
    ('sam_activacion_base_1a9', 'linea_base', 1, 9, 'SAM de activación antes de la tarea'),
    ('videojuegos_1a7', 'experiencia', 1, 7, 'Experiencia con videojuegos'),
    ('energia_1a7', 'estado', 1, 7, 'Nivel de energía'),
]
# INTERVIEW columns: database name -> CSV name
ENT_BOOL = {'usa_lentes': 'lentes', 'daltonismo': 'daltonismo', 'problema_audicion': 'audicion',
            'dificultad_motora': 'dificultad_motora', 'conoce_juego': 'conoce_juego',
            'experiencia_perros_previa': 'experiencia_perros_previa', 'convive_perro': 'convive_perro',
            'tuvo_perro': 'tuvo_perro', 'alergia_perro': 'alergia_perro', 'experiencia_negativa': 'experiencia_negativa',
            'perdida_mascota_12m': 'perdida_mascota_12m', 'prefiere_no_ver_perros': 'prefiere_no_ver_perros'}
ENT_TXT = {'version_formulario': 'version', 'ts_registro': 'ts_registro', 'genero': 'genero', 'audicion_nota': 'audicion_nota',
           'tiempo_convivencia_perro': 'tiempo_convivencia_perro', 'experiencia_negativa_detalle': 'experiencia_negativa_detalle',
           'precaucion_duelo': 'precaucion_duelo', 'expectativa': 'expectativa', 'expectativa_sonidos': 'expectativa_sonidos',
           'apto': 'apto', 'motivo': 'motivo', 'notas': 'notas'}
ENT_NUM = {'edad': int, 'sueno_h': float, 'n_perros': int}
ALERTA_SUSTANCIAS = 'Consumo de sustancias en las últimas 2 h: registrar como posible confundidor.'

# ------------------------------------------------------------------ SCHEMA (4NF)
SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE PARTICIPANTE (id_participante INTEGER PRIMARY KEY, codigo TEXT NOT NULL UNIQUE);
CREATE TABLE EQUIPO (id_equipo INTEGER PRIMARY KEY, descripcion TEXT NOT NULL UNIQUE);
CREATE TABLE VERSION_PROGRAMA (version TEXT PRIMARY KEY, duracion_ronda_s INTEGER, duracion_nivel_s INTEGER,
    velocidad_px_s REAL, prob_animal REAL, semilla INTEGER, radio_interruptor_px INTEGER, radio_click_px INTEGER);
CREATE TABLE NIVEL_VERSION (version TEXT REFERENCES VERSION_PROGRAMA, nivel INTEGER, intervalo_s REAL, PRIMARY KEY (version, nivel));
CREATE TABLE FILA (id_fila INTEGER PRIMARY KEY, y_px INTEGER NOT NULL);
CREATE TABLE COLUMNA (id_columna INTEGER PRIMARY KEY, x_px INTEGER NOT NULL, color_estacion TEXT NOT NULL UNIQUE);
CREATE TABLE INTERRUPTOR (id_interruptor TEXT PRIMARY KEY, id_fila INTEGER NOT NULL REFERENCES FILA,
    id_columna INTEGER NOT NULL REFERENCES COLUMNA, UNIQUE (id_fila, id_columna));
CREATE TABLE ANIMAL (id_animal INTEGER PRIMARY KEY, nombre TEXT NOT NULL UNIQUE,
    categoria_edad TEXT CHECK (categoria_edad IN ('cachorro','adulto','intermedio','desconocida')));
CREATE TABLE AUDIO (id_audio INTEGER PRIMARY KEY, nombre TEXT NOT NULL UNIQUE,
    tipo_feedback TEXT NOT NULL CHECK (tipo_feedback IN ('neutro','feliz','triste')), duracion_s REAL, volumen_medio_db REAL);
CREATE TABLE ITEM_CUESTIONARIO (id_item INTEGER PRIMARY KEY, codigo TEXT NOT NULL UNIQUE, grupo TEXT NOT NULL,
    enunciado TEXT, escala_min INTEGER NOT NULL, escala_max INTEGER NOT NULL);
CREATE TABLE SESION (id_sesion INTEGER PRIMARY KEY, id_participante INTEGER NOT NULL REFERENCES PARTICIPANTE,
    id_equipo INTEGER NOT NULL REFERENCES EQUIPO, version TEXT NOT NULL REFERENCES VERSION_PROGRAMA,
    fecha TEXT, entrevistador TEXT,
    dispositivo_entrada TEXT NOT NULL CHECK (dispositivo_entrada IN ('mouse','trackpad','tactil')),
    musica_fondo INTEGER NOT NULL CHECK (musica_fondo IN (0,1)), UNIQUE (id_participante, fecha));
CREATE TABLE ENTREVISTA (id_sesion INTEGER PRIMARY KEY REFERENCES SESION, version_formulario TEXT, ts_registro TEXT,
    edad INTEGER, genero TEXT, usa_lentes INTEGER, daltonismo INTEGER, problema_audicion INTEGER, audicion_nota TEXT,
    dificultad_motora INTEGER, sueno_h REAL, conoce_juego INTEGER, experiencia_perros_previa INTEGER, convive_perro INTEGER,
    n_perros INTEGER, tuvo_perro INTEGER, tiempo_convivencia_perro TEXT, alergia_perro INTEGER, experiencia_negativa INTEGER,
    experiencia_negativa_detalle TEXT, perdida_mascota_12m INTEGER, precaucion_duelo TEXT, prefiere_no_ver_perros INTEGER,
    expectativa TEXT, expectativa_sonidos TEXT, apto TEXT, motivo TEXT, notas TEXT);
CREATE TABLE SESION_MASCOTA (id_sesion INTEGER REFERENCES SESION, tipo_mascota TEXT, PRIMARY KEY (id_sesion, tipo_mascota));
CREATE TABLE SESION_SUSTANCIA (id_sesion INTEGER REFERENCES SESION, sustancia TEXT, PRIMARY KEY (id_sesion, sustancia));
CREATE TABLE SESION_DALTONISMO (id_sesion INTEGER REFERENCES SESION, id_columna INTEGER REFERENCES COLUMNA, PRIMARY KEY (id_sesion, id_columna));
CREATE TABLE RESPUESTA_CUESTIONARIO (id_sesion INTEGER REFERENCES SESION, id_item INTEGER REFERENCES ITEM_CUESTIONARIO,
    valor INTEGER NOT NULL, PRIMARY KEY (id_sesion, id_item));
CREATE TABLE RONDA (id_ronda INTEGER PRIMARY KEY, id_sesion INTEGER NOT NULL REFERENCES SESION,
    numero INTEGER NOT NULL CHECK (numero IN (1,2)), condicion TEXT NOT NULL CHECK (condicion IN ('neutro','emocional')),
    agrado_1a9 INTEGER CHECK (agrado_1a9 BETWEEN 1 AND 9), activacion_1a9 INTEGER CHECK (activacion_1a9 BETWEEN 1 AND 9),
    ternura_1a7 INTEGER CHECK (ternura_1a7 BETWEEN 1 AND 7), interrupciones INTEGER, UNIQUE (id_sesion, numero));
CREATE TABLE TREN (id_tren INTEGER PRIMARY KEY, id_ronda INTEGER NOT NULL REFERENCES RONDA, numero_tren INTEGER NOT NULL,
    id_columna_destino INTEGER NOT NULL REFERENCES COLUMNA, id_animal INTEGER REFERENCES ANIMAL,
    id_audio INTEGER NOT NULL REFERENCES AUDIO, acierto INTEGER NOT NULL CHECK (acierto IN (0,1)), t_llegada_ms REAL,
    UNIQUE (id_ronda, numero_tren));
CREATE TABLE DECISION (id_tren INTEGER REFERENCES TREN, id_interruptor TEXT REFERENCES INTERRUPTOR, t_aparicion_ms REAL NOT NULL,
    t_limite_ms REAL NOT NULL CHECK (t_limite_ms > t_aparicion_ms), accion_requerida_t0 INTEGER NOT NULL CHECK (accion_requerida_t0 IN (0,1)),
    resultado TEXT NOT NULL CHECK (resultado IN ('sin_accion_ok','accion_ok','accion_fallida','omision','sin_solucion')),
    trenes_activos INTEGER CHECK (trenes_activos >= 0),
    PRIMARY KEY (id_tren, id_interruptor));
CREATE TABLE CLICK (id_click INTEGER PRIMARY KEY, id_ronda INTEGER NOT NULL REFERENCES RONDA, t_ms REAL NOT NULL,
    click_x REAL NOT NULL, click_y REAL NOT NULL, id_interruptor_cercano TEXT NOT NULL REFERENCES INTERRUPTOR,
    estado_nuevo INTEGER CHECK (estado_nuevo IN (0,1)));
"""

# ------------------------------------------------------------------ VIEWS (derived values are computed here, not stored)
_NIVEL = "MIN((SELECT MAX(nivel) FROM NIVEL_VERSION WHERE version = s.version), CAST({t} / (v.duracion_nivel_s * 1000.0) AS INTEGER) + 1)"
_PREV = """(SELECT {campo} FROM vista_llegadas l WHERE l.id_ronda = {ronda} AND l.t_llegada_ms <= {t}
            ORDER BY l.t_llegada_ms DESC LIMIT 1)"""


def _prev(campo, ronda, t):
    return _PREV.format(campo=campo, ronda=ronda, t=t)


VISTAS = """
CREATE VIEW vista_llegadas AS
SELECT t.id_ronda, t.id_tren, t.t_llegada_ms, a.tipo_feedback AS feedback, a.nombre AS audio,
       CASE t.acierto WHEN 1 THEN 'acierto' ELSE 'error' END AS resultado
FROM TREN t JOIN AUDIO a USING (id_audio) WHERE t.t_llegada_ms IS NOT NULL;

CREATE VIEW vista_sesion AS
SELECT s.id_sesion, s.version, p.codigo AS participante, s.dispositivo_entrada AS dispositivo,
       (SELECT printf('%.2f', AVG(rc.valor)) FROM RESPUESTA_CUESTIONARIO rc
          JOIN ITEM_CUESTIONARIO ic USING (id_item) WHERE rc.id_sesion = s.id_sesion AND ic.grupo = 'afinidad_perros') AS afp_1a7_promedio,
       CASE (SELECT condicion FROM RONDA WHERE id_sesion = s.id_sesion AND numero = 1) WHEN 'neutro' THEN 'NE' WHEN 'emocional' THEN 'EN' END AS orden,
       CASE s.musica_fondo WHEN 1 THEN 'si' ELSE 'no' END AS musica_fondo
FROM SESION s JOIN PARTICIPANTE p USING (id_participante);

CREATE VIEW vista_decisiones AS
SELECT vs.version, vs.participante, vs.dispositivo, vs.orden, vs.musica_fondo,
       r.numero AS ronda, r.condicion, t.numero_tren AS tren,
       CASE WHEN t.id_animal IS NULL THEN 0 ELSE 1 END AS es_animal, COALESCE(an.nombre, '') AS animal,
       t.id_columna_destino AS color_destino,
       __NIVEL_D__ AS nivel,
       d.id_interruptor AS interruptor, d.t_aparicion_ms, d.t_limite_ms, d.accion_requerida_t0,
       (SELECT COUNT(*) FROM CLICK c WHERE c.id_ronda = t.id_ronda AND c.id_interruptor_cercano = d.id_interruptor
          AND c.estado_nuevo IS NOT NULL AND c.t_ms >= d.t_aparicion_ms - 0.06 AND c.t_ms <= d.t_limite_ms + 0.06) AS n_clicks_ventana,
       CASE WHEN d.resultado = 'accion_ok' THEN ROUND((SELECT MAX(c.t_ms) FROM CLICK c WHERE c.id_ronda = t.id_ronda
          AND c.id_interruptor_cercano = d.id_interruptor AND c.estado_nuevo IS NOT NULL
          AND c.t_ms >= d.t_aparicion_ms - 0.06 AND c.t_ms <= d.t_limite_ms + 0.06) - d.t_aparicion_ms, 1) END AS rt_ms,
       CASE WHEN d.resultado = 'accion_ok' THEN ROUND(d.t_limite_ms - (SELECT MAX(c.t_ms) FROM CLICK c WHERE c.id_ronda = t.id_ronda
          AND c.id_interruptor_cercano = d.id_interruptor AND c.estado_nuevo IS NOT NULL
          AND c.t_ms >= d.t_aparicion_ms - 0.06 AND c.t_ms <= d.t_limite_ms + 0.06), 1) END AS margen_ms,
       d.trenes_activos AS trenes_activos,
       COALESCE(__PREV_FB__, 'ninguno') AS feedback_previo,
       CASE WHEN __PREV_T__ IS NOT NULL THEN ROUND(d.t_aparicion_ms - __PREV_T__, 1) END AS ms_desde_feedback_previo,
       COALESCE(__PREV_AU__, '') AS audio_previo, COALESCE(__PREV_RES__, '') AS resultado_previo,
       d.resultado,
       CASE t.acierto WHEN 1 THEN 'acierto' ELSE 'error' END AS resultado_tren,
       au.tipo_feedback AS feedback_tren, au.nombre AS audio_tren, t.t_llegada_ms,
       CASE WHEN s.version = '1.2.0' THEN 1 ELSE 0 END AS t_llegada_aproximado,
       CASE WHEN s.version = '1.2.0' THEN 1 ELSE 0 END AS feedback_previo_aproximado
FROM DECISION d
JOIN TREN t USING (id_tren) JOIN RONDA r USING (id_ronda) JOIN SESION s USING (id_sesion)
JOIN vista_sesion vs USING (id_sesion) JOIN VERSION_PROGRAMA v ON v.version = s.version
JOIN AUDIO au ON au.id_audio = t.id_audio LEFT JOIN ANIMAL an ON an.id_animal = t.id_animal;

CREATE VIEW vista_clicks AS
SELECT vs.version, vs.participante, vs.dispositivo, vs.orden, vs.musica_fondo,
       r.numero AS ronda, r.condicion, c.t_ms,
       __NIVEL_C__ AS nivel,
       c.click_x, c.click_y,
       CASE WHEN __DIST__ <= v.radio_click_px THEN c.id_interruptor_cercano ELSE '' END AS interruptor,
       co.x_px AS centro_x, fi.y_px AS centro_y,
       ROUND(__DIST__, 1) AS dist_px, ROUND(__DIST__ / v.radio_interruptor_px, 2) AS dist_norm,
       CASE WHEN __DIST__ <= v.radio_click_px THEN 1 ELSE 0 END AS sobre_interruptor,
       c.estado_nuevo,
       CASE WHEN __DIST__ <= v.radio_click_px THEN (SELECT COUNT(*) FROM DECISION d JOIN TREN t USING (id_tren)
          WHERE t.id_ronda = c.id_ronda AND d.id_interruptor = c.id_interruptor_cercano
          AND c.t_ms >= d.t_aparicion_ms - 0.06 AND c.t_ms < d.t_limite_ms) ELSE 0 END AS trenes_hacia_interruptor,
       COALESCE(__CPREV_FB__, 'ninguno') AS feedback_previo,
       CASE WHEN __CPREV_T__ IS NOT NULL THEN ROUND(c.t_ms - __CPREV_T__, 1) END AS ms_desde_feedback_previo,
       CASE WHEN s.version = '1.2.0' THEN 1 ELSE 0 END AS feedback_previo_aproximado,
       COALESCE(__CPREV_AU__, '') AS audio_previo, COALESCE(__CPREV_RES__, '') AS resultado_previo
FROM CLICK c
JOIN RONDA r USING (id_ronda) JOIN SESION s USING (id_sesion) JOIN vista_sesion vs USING (id_sesion)
JOIN VERSION_PROGRAMA v ON v.version = s.version
JOIN INTERRUPTOR i ON i.id_interruptor = c.id_interruptor_cercano
JOIN COLUMNA co ON co.id_columna = i.id_columna JOIN FILA fi ON fi.id_fila = i.id_fila;

CREATE VIEW vista_rondas AS
SELECT vs.version, vs.participante, vs.dispositivo, vs.orden, vs.musica_fondo,
       r.numero AS ronda, r.condicion, r.agrado_1a9, r.activacion_1a9, r.ternura_1a7,
       (SELECT COUNT(*) FROM TREN t WHERE t.id_ronda = r.id_ronda AND t.acierto = 1) AS aciertos,
       (SELECT COUNT(*) FROM TREN t WHERE t.id_ronda = r.id_ronda) AS trenes_totales, r.interrupciones
FROM RONDA r JOIN vista_sesion vs USING (id_sesion);
"""


def armar_vistas():
    d_t, c_t = 'd.t_aparicion_ms', 'c.t_ms'
    dist = "SQRT((c.click_x - co.x_px) * (c.click_x - co.x_px) + (c.click_y - fi.y_px) * (c.click_y - fi.y_px))"
    rep = {'__NIVEL_D__': _NIVEL.format(t=d_t), '__NIVEL_C__': _NIVEL.format(t=c_t), '__DIST__': dist,
           '__PREV_FB__': _prev('l.feedback', 't.id_ronda', d_t), '__PREV_T__': _prev('l.t_llegada_ms', 't.id_ronda', d_t),
           '__PREV_AU__': _prev('l.audio', 't.id_ronda', d_t), '__PREV_RES__': _prev('l.resultado', 't.id_ronda', d_t),
           '__CPREV_FB__': _prev('l.feedback', 'c.id_ronda', c_t), '__CPREV_T__': _prev('l.t_llegada_ms', 'c.id_ronda', c_t),
           '__CPREV_AU__': _prev('l.audio', 'c.id_ronda', c_t), '__CPREV_RES__': _prev('l.resultado', 'c.id_ronda', c_t)}
    sql = VISTAS
    for k, v in rep.items():
        sql = sql.replace(k, v)
    return sql + vista_entrevista()


def vista_entrevista():
    yn = lambda col: f"CASE e.{col} WHEN 1 THEN 'Sí' WHEN 0 THEN 'No' END"
    item = lambda cod: (f"(SELECT rc.valor FROM RESPUESTA_CUESTIONARIO rc JOIN ITEM_CUESTIONARIO i USING (id_item) "
                        f"WHERE rc.id_sesion = e.id_sesion AND i.codigo = '{cod}')")
    hay = lambda tabla: f"EXISTS (SELECT 1 FROM {tabla} x WHERE x.id_sesion = e.id_sesion)"
    cols = ["e.version_formulario AS version", "vs.participante AS participante", "s.fecha AS fecha",
            "s.entrevistador AS entrevistador", "q.descripcion AS dispositivo",
            "CASE vs.orden WHEN 'NE' THEN 'Neutro → Emocional' WHEN 'EN' THEN 'Emocional → Neutro' END AS orden",
            "e.edad AS edad", "e.genero AS genero", f"{yn('usa_lentes')} AS lentes", f"{yn('daltonismo')} AS daltonismo",
            "(SELECT group_concat(c.color_estacion, ', ') FROM SESION_DALTONISMO d JOIN COLUMNA c USING (id_columna) "
            "WHERE d.id_sesion = e.id_sesion) AS daltonismo_colores",
            f"{yn('problema_audicion')} AS audicion", "e.audicion_nota AS audicion_nota",
            f"{yn('dificultad_motora')} AS dificultad_motora", "s.dispositivo_entrada AS dispositivo_entrada", "e.sueno_h AS sueno_h",
            f"CASE WHEN {hay('SESION_SUSTANCIA')} THEN 'Sí' ELSE 'No' END AS sustancias",
            "(SELECT group_concat(CASE WHEN x.sustancia = 'no_especificada' THEN NULL ELSE x.sustancia END, ', ') "
            "FROM SESION_SUSTANCIA x WHERE x.id_sesion = e.id_sesion) AS sustancias_cual",
            f"{item('energia_1a7')} AS energia_1a7", f"{yn('experiencia_perros_previa')} AS experiencia_perros_previa",
            f"{yn('conoce_juego')} AS conoce_juego", f"{item('videojuegos_1a7')} AS videojuegos_1a7",
            f"CASE WHEN {hay('SESION_MASCOTA')} THEN 'Sí' ELSE 'No' END AS mascota_actual",
            "(SELECT group_concat(CASE WHEN x.tipo_mascota = 'no_especificada' THEN NULL ELSE x.tipo_mascota END, ', ') "
            "FROM SESION_MASCOTA x WHERE x.id_sesion = e.id_sesion) AS mascota_cuales",
            f"{yn('convive_perro')} AS convive_perro", "e.n_perros AS n_perros", f"{yn('tuvo_perro')} AS tuvo_perro",
            "e.tiempo_convivencia_perro AS tiempo_convivencia_perro"]
    cols += [f"{item(c)} AS {c}" for c, g, *_ in ITEMS if g == 'afinidad_perros']
    cols += [f"{item('miedo_perro_1a7')} AS miedo_perro_1a7", f"{yn('alergia_perro')} AS alergia_perro",
             f"{item('gravedad_alergia_1a7')} AS gravedad_alergia_1a7", f"{yn('experiencia_negativa')} AS experiencia_negativa",
             "e.experiencia_negativa_detalle AS experiencia_negativa_detalle",
             f"{yn('perdida_mascota_12m')} AS perdida_mascota_12m", "e.precaucion_duelo AS precaucion_duelo",
             f"{yn('prefiere_no_ver_perros')} AS prefiere_no_ver_perros"]
    cols += [f"{item(c)} AS {c}" for c in ['cachorro_vs_adulto_1a7', 'sensibilidad_emocional_1a7', 'afectacion_triste_1a7',
                                           'afectacion_alegre_1a7', 'facilidad_ignorar_1a7', 'sam_agrado_base_1a9', 'sam_activacion_base_1a9']]
    cols += ["e.expectativa AS expectativa", "e.expectativa_sonidos AS expectativa_sonidos", f"{item('ansiedad_tarea_1a7')} AS ansiedad_tarea_1a7",
             "e.apto AS apto", "e.motivo AS motivo", "e.notas AS notas",
             "(SELECT printf('%.2f', AVG(rc.valor)) FROM RESPUESTA_CUESTIONARIO rc JOIN ITEM_CUESTIONARIO i USING (id_item) "
             "WHERE rc.id_sesion = e.id_sesion AND i.grupo = 'afinidad_perros') AS afp_1a7",
             "(SELECT COUNT(*) FROM RESPUESTA_CUESTIONARIO rc JOIN ITEM_CUESTIONARIO i USING (id_item) "
             "WHERE rc.id_sesion = e.id_sesion AND i.grupo = 'afinidad_perros') AS afp_n_items",
             # ---- alertas completas (arreglo 4) ----
             "(SELECT group_concat(txt, ' | ') FROM ("
             f"  SELECT '{ALERTA_SUSTANCIAS}' AS txt WHERE {hay('SESION_SUSTANCIA')}"
             "   UNION ALL "
             "  SELECT 'Pérdida de mascota en los últimos 12 meses: reforzar el aviso y ofrecer pausa o reprogramación.' "
             "    WHERE e.perdida_mascota_12m = 1"
             "   UNION ALL "
             "  SELECT 'Experiencia negativa previa con perros: revisar el detalle antes de continuar.' "
             "    WHERE e.experiencia_negativa = 1"
             "   UNION ALL "
             "  SELECT 'Energía muy baja (≤2/7): posible fatiga, considerar reprogramar.' "
             f"    WHERE {item('energia_1a7')} <= 2"
             ")) AS alertas",
             "e.ts_registro AS ts_registro"]
    return ("\nCREATE VIEW vista_entrevista AS SELECT\n  " + ",\n  ".join(cols) +
            "\nFROM ENTREVISTA e JOIN SESION s USING (id_sesion) JOIN vista_sesion vs USING (id_sesion) JOIN EQUIPO q USING (id_equipo);\n")


# ------------------------------------------------------------------ UTILITIES
def sin_acentos(t):
    return ''.join(c for c in unicodedata.normalize('NFD', t) if unicodedata.category(c) != 'Mn')


def leer_csv(ruta):
    with open(ruta, encoding='utf-8-sig', newline='') as f:
        r = csv.DictReader(f)
        filas = [{k: (v or '').strip() for k, v in fila.items() if k is not None} for fila in r]
        return r.fieldnames or [], filas


def num(v, tipo=float):
    v = (v or '').strip()
    if v == '':
        return None
    try:
        return tipo(float(v)) if tipo is int else tipo(v)
    except ValueError:
        return None


def si_no(v, avisar, ctx):
    t = sin_acentos((v or '').strip().casefold())
    if t == '':
        return None
    if t in ('si', 's', '1', 'true'):
        return 1
    if t in ('no', 'n', '0', 'false'):
        return 0
    avisar(f'Unrecognized yes/no value in {ctx}: "{v}"')
    return None


def partir_lista(v):
    return [x.strip() for x in re.split(r'[,;/]| y ', v or '') if x.strip()]


def unico(filas, col, avisar, ctx):
    valores = {f.get(col, '') for f in filas}
    if len(valores) > 1:
        avisar(f'{ctx}: column "{col}" has multiple values in this file: {sorted(valores)}')
    return next(iter(valores)) if valores else ''


# ------------------------------------------------------------------ LOADING
def cargar_catalogos(con, versiones):
    con.executemany('INSERT INTO FILA VALUES (?,?)', list(enumerate(FILAS_Y)))
    con.executemany('INSERT INTO COLUMNA VALUES (?,?,?)', [(i, x, COLORES[i]) for i, x in enumerate(COLUMNAS_X)])
    con.executemany('INSERT INTO INTERRUPTOR VALUES (?,?,?)', [(f'S{r}{c}', r, c) for r in range(3) for c in range(4)])
    con.executemany('INSERT INTO ANIMAL (nombre, categoria_edad) VALUES (?,?)', ANIMALES.items())
    con.executemany('INSERT INTO AUDIO (nombre, tipo_feedback, duracion_s) VALUES (?,?,?)', [(n, t, d) for n, (t, d) in AUDIOS.items()])
    con.executemany('INSERT INTO ITEM_CUESTIONARIO (codigo, grupo, enunciado, escala_min, escala_max) VALUES (?,?,?,?,?)',
                    [(c, g, e, lo, hi) for c, g, lo, hi, e in ITEMS])
    for v in sorted(versiones):
        con.execute('INSERT INTO VERSION_PROGRAMA VALUES (?,?,?,?,?,?,?,?)', (v, *PARAMS.values()))
        con.executemany('INSERT INTO NIVEL_VERSION VALUES (?,?,?)', [(v, i + 1, x) for i, x in enumerate(INTERVALOS)])


def id_catalogo(con, tabla, col_id, col_nom, nombre, extra=None):
    f = con.execute(f'SELECT {col_id} FROM {tabla} WHERE {col_nom} = ?', (nombre,)).fetchone()
    if f:
        return f[0]
    cur = con.execute(f'INSERT INTO {tabla} ({col_nom}{"," + ",".join(extra) if extra else ""}) VALUES (?{",?" * len(extra or {})})',
                      (nombre, *(extra or {}).values()))
    return cur.lastrowid


def reconstruir_llegadas(trenes, filas_dec, vel):
    """Reconstruct missing arrival times from the last switch and previous feedback."""
    dist = {'v': (ST_Y - FILAS_Y[2]), 'd': math.hypot(COLUMNAS_X[1] - COLUMNAS_X[0], ST_Y - FILAS_Y[2])}
    observados = defaultdict(list)
    for f in filas_dec:
        if f.get('feedback_previo') not in ('', 'ninguno', None) and num(f.get('ms_desde_feedback_previo')) is not None:
            observados[f['ronda']].append((num(f['t_aparicion_ms']) - num(f['ms_desde_feedback_previo']), f.get('audio_previo', '')))
    n = 0
    for t in trenes:
        col = int(t['ultimo_interruptor'][2])
        cands = {'v': t['t_limite_ultimo'] + dist['v'] / vel * 1000, 'd': t['t_limite_ultimo'] + dist['d'] / vel * 1000}
        if t['acierto']:
            elegido = cands['v'] if t['destino'] == col else cands['d']
        else:
            elegido = None
            for tp, audio in observados[t['ronda']]:
                if audio == t['audio'] and any(abs(tp - c) <= 0.35 for c in cands.values()):
                    elegido = tp
                    break
        t['t_llegada_ms'] = round(elegido if elegido is not None else cands['v'], 1)
        n += elegido is not None
    return n


def cargar_sesion(con, ruta_dec, avisos):
    carpeta, nombre = os.path.split(ruta_dec)
    stem = nombre[:-len('_decisiones.csv')]
    avisar = lambda m: avisos.append(f'[{stem}] {m}')
    rutas = {k: os.path.join(carpeta, f'{stem}_{k}.csv') for k in ('clicks', 'sam', 'entrevista')}
    for k in ('clicks', 'sam'):
        if not os.path.exists(rutas[k]):
            raise SystemExit(
                f'Missing file {os.path.basename(rutas[k])}; each participant needs '
                'decisions, clicks, and SAM exports.'
            )
    h_dec, dec = leer_csv(ruta_dec)
    _, clk = leer_csv(rutas['clicks'])
    _, sam = leer_csv(rutas['sam'])
    ent = leer_csv(rutas['entrevista'])[1][0] if os.path.exists(rutas['entrevista']) and leer_csv(rutas['entrevista'])[1] else None
    if ent is None:
        avisar('interview CSV is missing; loading the session without interview data')

    codigo = unico(dec, 'participante', avisar, 'decisiones')
    version = unico(dec, 'version', avisar, 'decisiones')
    if ent and ent.get('participante', '') != codigo:
        avisar(f'interview participant code ("{ent.get("participante")}") does not match the game code ("{codigo}")')
    dispositivo = sin_acentos(unico(dec, 'dispositivo', avisar, 'decisiones').casefold())
    musica = 1 if unico(dec, 'musica_fondo', avisar, 'decisiones').casefold() == 'si' else 0
    if ent and sin_acentos(ent.get('dispositivo_entrada', '').casefold()) != dispositivo:
        avisar(f'input device differs: game "{dispositivo}" vs interview "{ent.get("dispositivo_entrada")}"')
    fecha = (ent or {}).get('fecha') or (re.search(r'\d{4}-\d{2}-\d{2}', stem) or [''])[0]

    id_p = id_catalogo(con, 'PARTICIPANTE', 'id_participante', 'codigo', codigo)
    id_e = id_catalogo(con, 'EQUIPO', 'id_equipo', 'descripcion', (ent or {}).get('dispositivo') or 'no registrado')
    ids = con.execute('INSERT INTO SESION (id_participante,id_equipo,version,fecha,entrevistador,dispositivo_entrada,musica_fondo) '
                      'VALUES (?,?,?,?,?,?,?)', (id_p, id_e, version, fecha, (ent or {}).get('entrevistador', ''), dispositivo, musica)).lastrowid

    if ent:   # interview and child tables
        vals = {c: si_no(ent.get(o), avisar, o) for c, o in ENT_BOOL.items()}
        vals.update({c: ent.get(o, '') for c, o in ENT_TXT.items()})
        vals.update({c: num(ent.get(c), t) for c, t in ENT_NUM.items()})
        cols = list(vals)
        con.execute(f'INSERT INTO ENTREVISTA (id_sesion,{",".join(cols)}) VALUES (?{",?" * len(cols)})', (ids, *vals.values()))
        for tabla, col, flag, detalle in (('SESION_MASCOTA', 'tipo_mascota', 'mascota_actual', 'mascota_cuales'),
                                          ('SESION_SUSTANCIA', 'sustancia', 'sustancias', 'sustancias_cual')):
            if si_no(ent.get(flag), avisar, flag):
                for x in partir_lista(ent.get(detalle)) or ['no_especificada']:
                    con.execute(f'INSERT OR IGNORE INTO {tabla} VALUES (?,?)', (ids, x))
        for x in partir_lista(ent.get('daltonismo_colores')):
            f = con.execute('SELECT id_columna FROM COLUMNA WHERE color_estacion = ?', (sin_acentos(x.casefold()),)).fetchone()
            if f:
                con.execute('INSERT OR IGNORE INTO SESION_DALTONISMO VALUES (?,?)', (ids, f[0]))
            else:
                avisar(f'unrecognized color-vision response; could not save: "{x}"')
        for cod, *_ in ITEMS:
            v = num(ent.get(cod), int)
            if v is not None:
                con.execute('INSERT INTO RESPUESTA_CUESTIONARIO SELECT ?, id_item, ? FROM ITEM_CUESTIONARIO WHERE codigo = ?', (ids, v, cod))

    # Rounds
    cond = {}
    for f in dec + clk + sam:
        cond.setdefault(int(f['ronda']), f['condicion'])
    sam_por = {int(f['ronda']): f for f in sam}
    id_ronda = {}
    for n, c in sorted(cond.items()):
        s = sam_por.get(n)
        if s is None:
            avisar(f'round {n} has no row in sam.csv; saving without SAM ratings')
        id_ronda[n] = con.execute('INSERT INTO RONDA (id_sesion,numero,condicion,agrado_1a9,activacion_1a9,ternura_1a7,interrupciones) '
                                  'VALUES (?,?,?,?,?,?,?)', (ids, n, c, *(num((s or {}).get(k), int) for k in
                                  ('agrado_1a9', 'activacion_1a9', 'ternura_1a7', 'interrupciones')))).lastrowid
    orden = unico(dec, 'orden', avisar, 'decisiones')
    if 1 in cond and orden != ('NE' if cond[1] == 'neutro' else 'EN'):
        avisar(f'order field ({orden}) does not match the condition of round 1 ({cond[1]})')

    # Trains and decisions
    grupos = defaultdict(list)
    for f in dec:
        grupos[(int(f['ronda']), int(f['tren']))].append(f)
    tiene_llegada = 't_llegada_ms' in h_dec
    lista = []
    for (r, n), filas in grupos.items():
        for col in ('es_animal', 'animal', 'color_destino', 'resultado_tren', 'audio_tren'):
            if len({x[col] for x in filas}) > 1:
                avisar(f'round {r}, train {n}: column "{col}" changes across its rows')
        p = filas[0]
        if (p['es_animal'] == '1') != (p['animal'] != ''):
            avisar(f'round {r}, train {n}: es_animal and animal are inconsistent')
        ultimo = max(filas, key=lambda x: num(x['t_limite_ms']))
        lista.append(dict(ronda=str(r), n=n, filas=filas, audio=p['audio_tren'], acierto=p['resultado_tren'] == 'acierto',
                          destino=int(p['color_destino']), ultimo_interruptor=ultimo['interruptor'], t_limite_ultimo=num(ultimo['t_limite_ms']),
                          t_llegada_ms=num(p.get('t_llegada_ms')) if tiene_llegada else None))
    if not tiene_llegada:
        vel = con.execute('SELECT velocidad_px_s FROM VERSION_PROGRAMA WHERE version = ?', (version,)).fetchone()[0]
        ok = reconstruir_llegadas(lista, dec, vel)
        avisar(f'missing t_llegada_ms data (version {version}): reconstructed {ok} of {len(lista)} train arrival times')
    for t in lista:
        p = t['filas'][0]
        id_an = id_catalogo(con, 'ANIMAL', 'id_animal', 'nombre', p['animal'], {'categoria_edad': 'desconocida'}) if p['animal'] else None
        id_au = id_catalogo(con, 'AUDIO', 'id_audio', 'nombre', t['audio'], {'tipo_feedback': p.get('feedback_tren', 'neutro')})
        id_t = con.execute('INSERT INTO TREN (id_ronda,numero_tren,id_columna_destino,id_animal,id_audio,acierto,t_llegada_ms) VALUES (?,?,?,?,?,?,?)',
                           (id_ronda[int(t['ronda'])], t['n'], t['destino'], id_an, id_au, int(t['acierto']), t['t_llegada_ms'])).lastrowid
        for f in t['filas']:
            con.execute('INSERT INTO DECISION (id_tren,id_interruptor,t_aparicion_ms,t_limite_ms,accion_requerida_t0,resultado,trenes_activos) '
                        'VALUES (?,?,?,?,?,?,?)', (id_t, f['interruptor'], num(f['t_aparicion_ms']), num(f['t_limite_ms']),
                                                  int(f['accion_requerida_t0']), f['resultado'], num(f.get('trenes_activos'), int)))
    # Clicks
    cerca = {(x, y): i for i, x, y in con.execute('SELECT i.id_interruptor, c.x_px, f.y_px FROM INTERRUPTOR i JOIN COLUMNA c USING (id_columna) JOIN FILA f USING (id_fila)')}
    for f in clk:
        i = cerca.get((int(float(f['centro_x'])), int(float(f['centro_y']))))
        if i is None:
            raise SystemExit(f'[{stem}] click center ({f["centro_x"]}, {f["centro_y"]}) does not match any switch')
        con.execute('INSERT INTO CLICK (id_ronda,t_ms,click_x,click_y,id_interruptor_cercano,estado_nuevo) VALUES (?,?,?,?,?,?)',
                    (id_ronda[int(f['ronda'])], num(f['t_ms']), num(f['click_x']), num(f['click_y']), i, num(f.get('estado_nuevo'), int)))
    return stem


# ------------------------------------------------------------------ VALIDATION
def norm(v):
    t = '' if v is None else str(v).strip()
    return sin_acentos(t.casefold())


def igual(col, a, b):
    a, b = norm(a), norm(b)
    if col in ('mascota_cuales', 'sustancias_cual', 'daltonismo_colores'):
        return {norm(x) for x in partir_lista(a)} == {norm(x) for x in partir_lista(b)}
    try:
        x, y = float(a), float(b)
        tol = 0.011 if col in ('dist_norm', 'afp_1a7') else 0.5 if (col.endswith('_ms') or col in ('click_x', 'click_y', 'dist_px')) else 1e-9
        return abs(x - y) <= tol
    except ValueError:
        return a == b


CLAVES = {'decisiones': ('ronda', 'tren', 'interruptor'), 'clicks': ('ronda', 't_ms', 'click_x', 'click_y'),
          'sam': ('ronda',), 'entrevista': ()}
VISTA = {'decisiones': 'vista_decisiones', 'clicks': 'vista_clicks', 'sam': 'vista_rondas', 'entrevista': 'vista_entrevista'}


def clave(tipo, f):
    out = []
    for c in CLAVES[tipo]:
        v = norm(f.get(c))
        out.append(f'{float(v):.1f}' if c in ('t_ms', 'click_x', 'click_y') else v)
    return tuple(out)


def verificar(con, archivos):
    print('\n== VALIDATION: does the database reproduce the original CSV exports? ==')

    # Columns not validated against the game CSV because another source is authoritative.
    # The canonical dog-affinity measure is afp_1a7, averaged from interview items.
    IGNORAR = {'afinidad_mascotas'}

    # Values derived from t_llegada_ms are approximate for v1.2.0 because the
    # original CSV omits arrival times. These are reported separately.
    APROXIMADAS_V120 = {
        'ms_desde_feedback_previo',
        'feedback_previo',
        'audio_previo',
        'resultado_previo',
    }

    todo_ok = True
    for tipo in ('decisiones', 'clicks', 'sam', 'entrevista'):
        t_csv = t_vista = faltan = sobran = 0
        difs = defaultdict(list)
        sin_cubrir = set()
        ignoradas = set()
        aproximadas_ignoradas = 0
        for ruta in archivos:
            ruta_t = ruta.replace('_decisiones.csv', f'_{tipo}.csv')
            if not os.path.exists(ruta_t):
                continue
            cab, filas = leer_csv(ruta_t)
            if not filas:
                continue
            codigo = filas[0]['participante']
            version_part = (filas[0].get('version') or '').strip()
            cur = con.execute(f'SELECT * FROM {VISTA[tipo]} WHERE participante = ?', (codigo,))
            nombres = [d[0] for d in cur.description]
            vista = [dict(zip(nombres, r)) for r in cur.fetchall()]
            sin_cubrir |= {c for c in cab if c not in nombres and c not in IGNORAR}
            ignoradas |= {c for c in cab if c in IGNORAR}
            idx = defaultdict(list)
            for v in vista:
                idx[clave(tipo, v)].append(v)
            t_csv += len(filas)
            t_vista += len(vista)
            usados = Counter()
            for f in filas:
                k = clave(tipo, f)
                i = usados[k]
                usados[k] += 1
                if i >= len(idx.get(k, [])):
                    faltan += 1
                    continue
                v = idx[k][i]
                for c in cab:
                    if c in IGNORAR:
                        continue
                    if c in nombres and not igual(c, f[c], v[c]):
                        if version_part == '1.2.0' and c in APROXIMADAS_V120:
                            aproximadas_ignoradas += 1
                            continue
                        difs[c].append((os.path.basename(ruta_t), k, f[c], v[c]))
            sobran += max(0, len(vista) - len(filas))
        ok = not (faltan or sobran or difs or sin_cubrir)
        todo_ok &= ok
        print(f'\n{tipo}.csv: {t_csv} CSV rows, {t_vista} database rows | missing: {faltan} | extra: {sobran} '
              f'| columns with differences: {len(difs)} | uncovered columns: {len(sin_cubrir)} -> {"OK" if ok else "REVIEW"}')
        if ignoradas:
            print(f'   · columns omitted by methodological decision: {sorted(ignoradas)}')
        if aproximadas_ignoradas:
            print(f'   · approximate differences omitted (v1.2.0, reconstructed t_llegada_ms): {aproximadas_ignoradas}')
        for c in sorted(sin_cubrir):
            print(f'   - the database has no way to reconstruct column "{c}"')
        for c, ej in sorted(difs.items()):
            print(f'   - {c}: {len(ej)} differing values. Example: {ej[0][0]} row {ej[0][1]}: CSV="{ej[0][2]}" vs database="{ej[0][3]}"')
    return todo_ok


def chequeos(con):
    print('\n== DATABASE INTEGRITY ==')
    print('SQLite integrity:', con.execute('PRAGMA integrity_check').fetchone()[0])
    fk = con.execute('PRAGMA foreign_key_check').fetchall()
    print('Broken foreign keys:', len(fk))
    reglas = {
        'trains with an animal and neutral audio, or without an animal and non-neutral audio':
            "SELECT COUNT(*) FROM TREN t JOIN AUDIO a USING (id_audio) WHERE (t.id_animal IS NULL) <> (a.tipo_feedback = 'neutro')",
        'animal trains whose audio does not match the outcome (happy on success, sad on failure)':
            "SELECT COUNT(*) FROM TREN t JOIN AUDIO a USING (id_audio) WHERE t.id_animal IS NOT NULL AND "
            "((t.acierto = 1 AND a.tipo_feedback <> 'feliz') OR (t.acierto = 0 AND a.tipo_feedback <> 'triste'))",
        'trains without exactly 3 decisions':
            "SELECT COUNT(*) FROM (SELECT id_tren FROM DECISION GROUP BY id_tren HAVING COUNT(*) <> 3)",
        'sessions without 2 rounds in different conditions':
            "SELECT COUNT(*) FROM (SELECT id_sesion FROM RONDA GROUP BY id_sesion HAVING COUNT(*) <> 2 OR COUNT(DISTINCT condicion) <> 2)",
        'responses outside their scale range':
            "SELECT COUNT(*) FROM RESPUESTA_CUESTIONARIO r JOIN ITEM_CUESTIONARIO i USING (id_item) WHERE r.valor < i.escala_min OR r.valor > i.escala_max",
        'sessions with fewer than 7 dog-affinity items answered':
            """SELECT COUNT(*) FROM (SELECT id_sesion FROM RESPUESTA_CUESTIONARIO rc
                JOIN ITEM_CUESTIONARIO i USING (id_item)
                WHERE i.grupo = 'afinidad_perros'
                GROUP BY id_sesion HAVING COUNT(*) < 7)""",
    }
    ok = not fk
    for txt, sql in reglas.items():
        n = con.execute(sql).fetchone()[0]
        ok &= n == 0
        print(f'{txt}: {n}')
    return ok


def resumen(con):
    print('\n== DATABASE CONTENTS ==')
    for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        print(f'  {t:<24}{con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]:>7} rows')


def main():
    ap = argparse.ArgumentParser(description='Build and validate the normalized SQLite analysis database.')
    ap.add_argument('carpeta', help='folder with *_decisiones.csv, *_clicks.csv, *_sam.csv, and *_entrevista.csv')
    ap.add_argument('--db', default='atencion_multiple.db', help='output database path')
    ap.add_argument('--skip-validation', dest='skip_validation', action='store_true', help='skip comparison against the CSV exports')
    a = ap.parse_args()
    archivos = sorted(glob.glob(os.path.join(a.carpeta, '*_decisiones.csv')))
    if not archivos:
        sys.exit(f'No *_decisiones.csv files found in "{a.carpeta}".')
    if os.path.exists(a.db):
        os.remove(a.db)
    versiones = {leer_csv(r)[1][0].get('version', '') for r in archivos if leer_csv(r)[1]}
    con = sqlite3.connect(a.db)
    try:
        con.execute('SELECT sqrt(4)')
    except sqlite3.OperationalError:       # SQLite build without math functions
        con.create_function('SQRT', 1, math.sqrt)
    con.executescript(SCHEMA)
    cargar_catalogos(con, versiones)
    avisos = []
    for r in archivos:
        print('Loading', os.path.basename(r)[:-len('_decisiones.csv')])
        cargar_sesion(con, r, avisos)
    con.executescript(armar_vistas())
    con.commit()
    resumen(con)
    if avisos:
        print('\n== WARNINGS ==')
        for m in avisos:
            print(' -', m)
    ok = chequeos(con)
    if not a.skip_validation:
        ok &= verificar(con, archivos)
    print('\nFINAL RESULT:', 'ALL CHECKS PASSED' if ok else 'REVIEW REQUIRED (see above)')
    print(f'Database created: {os.path.abspath(a.db)}')
    con.close()
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())