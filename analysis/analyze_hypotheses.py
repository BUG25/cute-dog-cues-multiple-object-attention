#!/usr/bin/env python3
"""Analyze H1/H2 from experiment CSVs without replacing a persistent SQLite database.

Usage:
    python analyze_hypotheses.py [CSV_FOLDER] [--output OUTPUT_FOLDER]

Requires pandas, numpy, scipy, and statsmodels.
"""
import argparse
import math
import sqlite3
import sys
import warnings
from pathlib import Path
import unicodedata

import numpy as np
import pandas as pd
from scipy import stats
from scipy.stats import wilcoxon
from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM
from statsmodels.stats.multitest import multipletests
import statsmodels.formula.api as smf

import build_database as db


ALPHA = 0.05
VENTANA_POST_ERROR_MS = 5000
BOOTSTRAPS = 5000
SEED = 20261204
CONDICIONES = ("neutro", "emocional")
CLAVES_TREN = ["participante", "ronda", "tren"]
CLAVES_RONDA = ["participante", "ronda"]
RIESGOS = [
    "energia_baja",
    "perdida_reciente",
    "experiencia_negativa",
    "alergia_perros",
    "miedo_alto",
    "sustancias",
]


def sin_acentos(value):
    text = "" if pd.isna(value) else str(value)
    return "".join(
        char for char in unicodedata.normalize("NFD", text)
        if unicodedata.category(char) != "Mn"
    ).strip().casefold()


def es_si(value):
    return int(sin_acentos(value) in {"si", "s", "1", "true", "yes"})


def cargar_vistas(carpeta):
    archivos = sorted(carpeta.glob("*_decisiones.csv"))
    if not archivos:
        raise FileNotFoundError(f"No *_decisiones.csv files found in {carpeta}")

    versiones = set()
    for archivo in archivos:
        _, filas = db.leer_csv(str(archivo))
        if filas:
            versiones.add(filas[0].get("version", ""))

    con = sqlite3.connect(":memory:")
    con.create_function("SQRT", 1, math.sqrt)
    con.executescript(db.SCHEMA)
    db.cargar_catalogos(con, versiones)
    avisos = []
    try:
        for archivo in archivos:
            db.cargar_sesion(con, str(archivo), avisos)
        con.executescript(db.armar_vistas())
        vistas = {
            nombre: pd.read_sql_query(f"SELECT * FROM {nombre}", con)
            for nombre in (
                "vista_decisiones",
                "vista_clicks",
                "vista_rondas",
                "vista_entrevista",
            )
        }
    finally:
        con.close()
    return vistas, avisos, archivos


def preparar_contexto(vistas):
    decisiones = vistas["vista_decisiones"].copy()
    clics = vistas["vista_clicks"].copy()
    rondas = vistas["vista_rondas"].copy()
    entrevista = vistas["vista_entrevista"].copy()

    if entrevista["participante"].duplicated().any():
        raise ValueError(
            "More than one interview was found for a participant. "
            "This analysis requires each session to be identified separately."
        )

    entrevista["afp_1a7"] = pd.to_numeric(entrevista["afp_1a7"], errors="coerce")
    entrevista["energia_1a7"] = pd.to_numeric(entrevista["energia_1a7"], errors="coerce")
    entrevista["miedo_perro_1a7"] = pd.to_numeric(
        entrevista["miedo_perro_1a7"], errors="coerce"
    )
    entrevista["energia_baja"] = (entrevista["energia_1a7"] <= 2).astype("Int64")
    entrevista["perdida_reciente"] = entrevista["perdida_mascota_12m"].map(es_si)
    entrevista["experiencia_negativa"] = entrevista["experiencia_negativa"].map(es_si)
    entrevista["alergia_perros"] = entrevista["alergia_perro"].map(es_si)
    entrevista["miedo_alto"] = (entrevista["miedo_perro_1a7"] >= 5).astype("Int64")
    entrevista["sustancias"] = entrevista["sustancias"].map(es_si)

    covariables = [
        "participante",
        "afp_1a7",
        "afp_n_items",
        "energia_1a7",
        "energia_baja",
        "perdida_reciente",
        "experiencia_negativa",
        "alergia_perros",
        "miedo_perro_1a7",
        "miedo_alto",
        "sustancias",
    ]
    covariables = [c for c in covariables if c in entrevista.columns]
    entrevista_reducida = entrevista[covariables]

    columnas_ronda = [
        "participante",
        "ronda",
        "agrado_1a9",
        "activacion_1a9",
        "ternura_1a7",
        "aciertos",
        "trenes_totales",
        "interrupciones",
    ]
    rondas["tasa_acierto"] = rondas["aciertos"] / rondas["trenes_totales"]
    contexto_ronda = rondas[columnas_ronda + ["tasa_acierto"]]

    decisiones = decisiones.merge(
        contexto_ronda, on=CLAVES_RONDA, how="left", validate="many_to_one"
    ).merge(entrevista_reducida, on="participante", how="left", validate="many_to_one")
    clics = clics.merge(
        contexto_ronda, on=CLAVES_RONDA, how="left", validate="many_to_one"
    ).merge(entrevista_reducida, on="participante", how="left", validate="many_to_one")
    rondas = rondas.merge(
        entrevista_reducida, on="participante", how="left", validate="many_to_one"
    )

    numeric = [
        "ronda", "tren", "nivel", "t_aparicion_ms", "t_limite_ms", "rt_ms",
        "margen_ms", "trenes_activos", "ms_desde_feedback_previo",
    ]
    for column in numeric:
        if column in decisiones:
            decisiones[column] = pd.to_numeric(decisiones[column], errors="coerce")
    for column in ("ronda", "t_ms", "nivel", "dist_norm", "dist_px", "sobre_interruptor",
                   "trenes_hacia_interruptor"):
        if column in clics:
            clics[column] = pd.to_numeric(clics[column], errors="coerce")

    decisiones["resultado_tren"] = decisiones["resultado_tren"].astype(str).str.strip()
    decisiones["acierto_evento"] = decisiones["resultado"].isin(
        ["accion_ok", "sin_accion_ok"]
    ).astype(int)

    trenes = (
        decisiones.sort_values("t_aparicion_ms")
        .groupby(CLAVES_TREN, as_index=False, sort=False)
        .agg(
            version=("version", "first"),
            dispositivo=("dispositivo", "first"),
            orden=("orden", "first"),
            musica_fondo=("musica_fondo", "first"),
            condicion=("condicion", "first"),
            animal=("animal", "first"),
            es_animal=("es_animal", "first"),
            nivel=("nivel", "first"),
            resultado_tren=("resultado_tren", "first"),
            t_inicio_evento_ms=("t_aparicion_ms", "min"),
            t_llegada_ms=("t_llegada_ms", "first"),
            t_llegada_aproximado=("t_llegada_aproximado", "max"),
            feedback_previo_aproximado=("feedback_previo_aproximado", "max"),
            trenes_activos=("trenes_activos", "first"),
            interrupciones=("interrupciones", "first"),
            aciertos_ronda=("aciertos", "first"),
            trenes_totales_ronda=("trenes_totales", "first"),
        )
    )
    trenes["acierto"] = (trenes["resultado_tren"] == "acierto").astype(int)
    trenes = trenes.merge(
        entrevista_reducida, on="participante", how="left", validate="many_to_one"
    )

    decisiones["es_accion_correcta"] = decisiones["resultado"].eq("accion_ok").astype(int)
    decisiones["margen_norm"] = np.where(
        decisiones["resultado"].eq("accion_ok"),
        decisiones["margen_ms"] / (decisiones["t_limite_ms"] - decisiones["t_aparicion_ms"]),
        np.nan,
    )
    return decisiones, clics, rondas, trenes, entrevista


def asociar_clics_a_eventos(clics, decisiones, log):
    columnas_xy = ["centro_x", "centro_y"]
    copia = clics.copy().reset_index(drop=True)
    copia["click_id_analisis"] = np.arange(len(copia))
    copia["centro_x"] = pd.to_numeric(copia["centro_x"], errors="coerce")
    copia["centro_y"] = pd.to_numeric(copia["centro_y"], errors="coerce")

    def switch_from_center(row):
        x = int(round(row["centro_x"]))
        y = int(round(row["centro_y"]))
        col = min(range(len(db.COLUMNAS_X)), key=lambda i: abs(db.COLUMNAS_X[i] - x))
        fila = min(range(len(db.FILAS_Y)), key=lambda i: abs(db.FILAS_Y[i] - y))
        return f"S{fila}{col}"

    copia["switch_key"] = copia.apply(switch_from_center, axis=1)
    ventanas = decisiones[
        [
            "participante",
            "ronda",
            "tren",
            "interruptor",
            "t_aparicion_ms",
            "t_limite_ms",
            "nivel",
            "trenes_activos",
            "accion_requerida_t0",
            "resultado",
            "resultado_tren",
        ]
    ].rename(
        columns={
            "interruptor": "switch_key",
            "t_aparicion_ms": "inicio_ventana_ms",
            "t_limite_ms": "fin_ventana_ms",
            "nivel": "nivel_evento",
            "resultado": "resultado_evento",
        }
    )

    candidatos = copia.merge(
        ventanas, on=["participante", "ronda", "switch_key"], how="inner"
    )
    candidatos = candidatos[
        (candidatos["t_ms"] >= candidatos["inicio_ventana_ms"] - 0.06)
        & (candidatos["t_ms"] <= candidatos["fin_ventana_ms"] + 0.06)
    ].copy()
    if candidatos.empty:
        log.append({
            "categoria": "clics",
            "n": len(copia),
            "detalle": "No se pudieron asociar clics a ventanas de decisión.",
        })
        return candidatos

    candidatos["distancia_inicio_ms"] = (
        candidatos["t_ms"] - candidatos["inicio_ventana_ms"]
    ).abs()
    candidatos["n_ventanas_candidatas"] = candidatos.groupby(
        "click_id_analisis"
    )["click_id_analisis"].transform("size")
    multi = int(
        candidatos.loc[candidatos["n_ventanas_candidatas"] > 1, "click_id_analisis"].nunique()
    )
    asignados = (
        candidatos.sort_values(["click_id_analisis", "distancia_inicio_ms"])
        .drop_duplicates("click_id_analisis", keep="first")
        .copy()
    )
    log.append({
        "categoria": "clic_asociacion",
        "n": len(asignados),
        "detalle": (
            f"Clics asignados una sola vez a la ventana compatible más cercana; "
            f"{multi} clics tenían ventanas superpuestas; "
            f"{len(copia) - len(asignados)} clics fuera de ventanas."
        ),
    })
    return asignados


def bootstrap_mediana(diferencias, n_boot=BOOTSTRAPS):
    values = np.asarray(diferencias, dtype=float)
    if len(values) < 2:
        return np.nan, np.nan
    rng = np.random.default_rng(SEED)
    samples = rng.choice(values, size=(n_boot, len(values)), replace=True)
    medians = np.median(samples, axis=1)
    return tuple(np.quantile(medians, [0.025, 0.975]))


def rango_biserial(diferencias):
    diferencias = np.asarray(diferencias, dtype=float)
    diferencias = diferencias[diferencias != 0]
    if len(diferencias) == 0:
        return 0.0
    rangos = stats.rankdata(np.abs(diferencias))
    positivos = rangos[diferencias > 0].sum()
    negativos = rangos[diferencias < 0].sum()
    return float((positivos - negativos) / rangos.sum())


def prueba_pareada(resumen, valor, nombre, alternativa="two-sided", tipo="confirmatoria"):
    wide = resumen.pivot_table(
        index="participante", columns="condicion", values=valor, aggfunc="mean"
    )
    if not all(c in wide.columns for c in CONDICIONES):
        pareados = pd.DataFrame(columns=["neutro", "emocional"])
    else:
        pareados = wide[["neutro", "emocional"]].dropna()
    n = len(pareados)
    diferencias = (
        pareados["emocional"] - pareados["neutro"]
        if n else pd.Series(dtype=float)
    )
    fila = {
        "medida": nombre,
        "tipo": tipo,
        "alternativa": alternativa,
        "n_participantes": n,
        "media_neutro": pareados["neutro"].mean() if n else np.nan,
        "media_emocional": pareados["emocional"].mean() if n else np.nan,
        "mediana_diferencia_emocional_menos_neutro": diferencias.median() if n else np.nan,
        "ic95_diferencia_mediana_inf": np.nan,
        "ic95_diferencia_mediana_sup": np.nan,
        "estadistico": np.nan,
        "p": np.nan,
        "efecto_rango_biserial": np.nan,
        "prueba": "insuficientes",
    }
    if n < 3:
        return fila
    if np.allclose(diferencias, 0):
        fila.update(
            prueba="Wilcoxon; sin diferencias",
            estadistico=0.0,
            p=1.0,
            efecto_rango_biserial=0.0,
        )
        return fila
    resultado = wilcoxon(
        pareados["emocional"],
        pareados["neutro"],
        alternative=alternativa,
        zero_method="wilcox",
        method="auto",
    )
    ci_low, ci_high = bootstrap_mediana(diferencias.to_numpy())
    fila.update(
        prueba="Wilcoxon pareado",
        estadistico=float(resultado.statistic),
        p=float(resultado.pvalue),
        efecto_rango_biserial=rango_biserial(diferencias.to_numpy()),
        ic95_diferencia_mediana_inf=ci_low,
        ic95_diferencia_mediana_sup=ci_high,
    )
    return fila


def agregar_holm(filas, indices):
    validos = [i for i in indices if pd.notna(filas[i]["p"])]
    for i in indices:
        filas[i]["p_holm"] = np.nan
    if validos:
        ajustados = multipletests([filas[i]["p"] for i in validos], method="holm")[1]
        for i, p_ajustado in zip(validos, ajustados):
            filas[i]["p_holm"] = float(p_ajustado)
    return filas


def preparar_metricas_h1(decisiones, clics_evento, trenes):
    por_tren = (
        trenes.groupby(["participante", "condicion"], as_index=False)
        .agg(tasa_acierto=("acierto", "mean"), aciertos=("acierto", "sum"), n_trenes=("acierto", "size"))
    )
    por_click = (
        clics_evento.groupby(["participante", "condicion"], as_index=False)
        .agg(
            dist_norm_mediana=("dist_norm", "median"),
            dist_norm_media=("dist_norm", "mean"),
            tasa_dentro_radio=("sobre_interruptor", "mean"),
            n_clics=("sobre_interruptor", "size"),
        )
    )
    rt_validos = decisiones[
        (decisiones["accion_requerida_t0"] == 1)
        & (decisiones["resultado"] == "accion_ok")
        & (decisiones["rt_ms"] > 0)
    ]
    por_rt = (
        rt_validos.groupby(["participante", "condicion"], as_index=False)
        .agg(rt_mediana_ms=("rt_ms", "median"), n_rt=("rt_ms", "size"))
    )
    return por_tren, por_click, por_rt


def ajustar_lmm_precision(clics_evento, log):
    datos = clics_evento.copy()
    datos["log1p_dist_norm"] = np.log1p(pd.to_numeric(datos["dist_norm"], errors="coerce"))
    datos["emocional"] = datos["condicion"].eq("emocional").astype(int)
    datos["nivel_evento"] = pd.to_numeric(datos["nivel_evento"], errors="coerce")
    datos["ronda"] = pd.to_numeric(datos["ronda"], errors="coerce")
    datos["afp_1a7"] = pd.to_numeric(datos["afp_1a7"], errors="coerce")
    datos["energia_1a7"] = pd.to_numeric(datos["energia_1a7"], errors="coerce")
    datos["trenes_activos"] = pd.to_numeric(datos["trenes_activos"], errors="coerce")
    datos["train_key"] = (
        datos["participante"].astype(str) + "_" +
        datos["ronda"].astype(str) + "_" + datos["tren"].astype(str)
    )
    datos["round_key"] = datos["ronda"].astype(str)

    base_terms = ["emocional", "C(nivel_evento)", "C(ronda)", "C(orden)"]
    for column, term in (
        ("afp_1a7", "afp_1a7"),
        ("energia_1a7", "energia_1a7"),
        ("trenes_activos", "trenes_activos"),
    ):
        if datos[column].nunique(dropna=True) > 1:
            base_terms.append(term)
        else:
            log.append({
                "categoria": "covariable_no_estimable",
                "n": int(datos[column].notna().sum()),
                "detalle": f"{column} es constante o falta en los clics asociados.",
            })
    for column, term in (("dispositivo", "C(dispositivo)"), ("musica_fondo", "C(musica_fondo)")):
        if datos[column].nunique(dropna=True) > 1:
            base_terms.append(term)
        else:
            log.append({
                "categoria": "covariable_no_estimable",
                "n": int(datos[column].notna().sum()),
                "detalle": f"{column} no varía en la muestra y no se puede estimar.",
            })

    model_specs = [("LMM principal ajustado", list(base_terms))]
    for riesgo in RIESGOS:
        if riesgo not in datos.columns:
            continue
        por_participante = datos[["participante", riesgo]].drop_duplicates()
        positivos = int((por_participante[riesgo] == 1).sum())
        negativos = int((por_participante[riesgo] == 0).sum())
        if positivos >= 2 and negativos >= 2:
            model_specs.append(
                (f"Sensibilidad + {riesgo}", list(base_terms) + [riesgo])
            )
        else:
            log.append({
                "categoria": "covariable_sensibilidad_omitida",
                "n": positivos,
                "detalle": (
                    f"{riesgo}: solo {positivos} participantes expuestos y "
                    f"{negativos} no expuestos; no se ajusta un modelo separado."
                ),
            })

    filas = []
    for nombre, terms in model_specs:
        formula = "log1p_dist_norm ~ " + " + ".join(terms)
        model_data = datos.dropna(
            subset=["log1p_dist_norm", "participante", "nivel_evento", "ronda", "orden"]
        )
        try:
            with warnings.catch_warnings(record=True) as capturadas:
                warnings.simplefilter("always")
                model = smf.mixedlm(
                    formula,
                    data=model_data,
                    groups="participante",
                    re_formula="1",
                    vc_formula={"tren": "0 + C(train_key)"},
                )
                resultado = model.fit(reml=False, method="lbfgs")
            for aviso in capturadas:
                log.append({
                    "categoria": "aviso_modelo",
                    "n": len(model_data),
                    "detalle": f"{nombre}: {aviso.message}",
                })
            ci = resultado.conf_int()
            for termino in resultado.fe_params.index:
                filas.append({
                    "modelo": nombre,
                    "formula": formula,
                    "termino": termino,
                    "n_clics": len(model_data),
                    "n_participantes": model_data["participante"].nunique(),
                    "estimacion": float(resultado.fe_params[termino]),
                    "error_estandar": float(resultado.bse_fe[termino]),
                    "ic95_inf": float(ci.loc[termino, 0]),
                    "ic95_sup": float(ci.loc[termino, 1]),
                    "p": float(resultado.pvalues[termino]),
                    "convergio": bool(resultado.converged),
                })
            if not resultado.converged:
                log.append({
                    "categoria": "modelo_no_convergente",
                    "n": len(model_data),
                    "detalle": f"{nombre}: revisar con cautela las estimaciones.",
                })
        except (ValueError, RuntimeError, np.linalg.LinAlgError) as error:
            log.append({
                "categoria": "modelo_no_ajustado",
                "n": len(model_data),
                "detalle": f"{nombre}: {type(error).__name__}: {error}",
            })
    return pd.DataFrame(filas)


def construir_h2(decisiones, trenes, clics_evento, ventana_ms, log, solo_exactos=False):
    primeras = (
        decisiones.sort_values("t_aparicion_ms")
        .groupby(CLAVES_TREN, sort=False)
        .head(1)
        .copy()
    )
    previos = primeras[
        (primeras["resultado_previo"] == "error")
        & primeras["feedback_previo"].isin(["triste", "neutro"])
        & primeras["ms_desde_feedback_previo"].between(0, ventana_ms)
    ].copy()
    if solo_exactos:
        previos = previos[previos["feedback_previo_aproximado"] == 0].copy()
    if previos.empty:
        log.append({
            "categoria": "H2_sin_eventos",
            "n": 0,
            "detalle": "No hay primeras decisiones elegibles tras errores.",
        })
        return pd.DataFrame()

    previos["feedback_t_ms"] = (
        previos["t_aparicion_ms"] - previos["ms_desde_feedback_previo"]
    )
    previos["feedback_time_key"] = previos["feedback_t_ms"].round(1)
    feedback_keys = [
        "participante", "ronda", "feedback_previo", "feedback_time_key"
    ]
    previos = (
        previos.sort_values("t_aparicion_ms")
        .drop_duplicates(feedback_keys, keep="first")
        .copy()
    )

    rt_por_tren = (
        decisiones[
            (decisiones["resultado"] == "accion_ok")
            & (decisiones["rt_ms"] > 0)
        ]
        .groupby(CLAVES_TREN)["rt_ms"]
        .median()
        .rename("rt_siguiente_ms")
        .reset_index()
    )
    distancia_por_tren = (
        clics_evento.groupby(CLAVES_TREN)["dist_norm"]
        .median()
        .rename("dist_norm_siguiente")
        .reset_index()
    )
    columnas_tren = CLAVES_TREN + [
        "acierto", "nivel", "condicion", "orden", "trenes_activos",
        "feedback_previo_aproximado", "interrupciones",
    ]
    salida = previos.merge(
        trenes[columnas_tren],
        on=CLAVES_TREN,
        how="left",
        suffixes=("", "_tren"),
        validate="one_to_one",
    )
    salida = salida.merge(rt_por_tren, on=CLAVES_TREN, how="left", validate="one_to_one")
    salida = salida.merge(
        distancia_por_tren, on=CLAVES_TREN, how="left", validate="one_to_one"
    )
    salida = salida.rename(columns={
        "feedback_previo": "feedback_anterior",
        "ms_desde_feedback_previo": "ms_desde_feedback",
        "acierto": "acierto_siguiente",
        "nivel": "nivel_siguiente",
        "condicion": "condicion_siguiente",
        "orden": "orden",
        "trenes_activos": "trenes_activos_siguiente",
    })
    salida["feedback_triste"] = salida["feedback_anterior"].eq("triste").astype(int)
    salida["tasa_siguiente_correcta"] = salida["acierto_siguiente"]
    log.append({
        "categoria": "H2_eventos",
        "n": len(salida),
        "detalle": (
            f"Primer tren con decisión dentro de {ventana_ms:g} ms después de cada "
            f"feedback posterior a un error; "
            f"{int(salida['feedback_previo_aproximado'].eq(1).sum())} eventos con "
            "feedback previo reconstruido."
        ),
    })
    return salida


def ajustar_glmm_h2(episodios, log):
    if episodios.empty or episodios["acierto_siguiente"].nunique() < 2:
        log.append({
            "categoria": "GLMM_H2_no_ajustado",
            "n": len(episodios),
            "detalle": "Se requieren eventos y ambos resultados (acierto/error).",
        })
        return pd.DataFrame()
    datos = episodios.copy()
    datos["nivel_siguiente"] = pd.to_numeric(datos["nivel_siguiente"], errors="coerce")
    datos["trenes_activos_siguiente"] = pd.to_numeric(
        datos["trenes_activos_siguiente"], errors="coerce"
    )
    datos["afp_1a7"] = pd.to_numeric(datos["afp_1a7"], errors="coerce")
    datos["energia_1a7"] = pd.to_numeric(datos["energia_1a7"], errors="coerce")
    terms = ["feedback_triste", "C(nivel_siguiente)", "C(orden)"]
    if datos["condicion_siguiente"].nunique(dropna=True) > 1:
        terms.append("C(condicion_siguiente)")
    for column in ("trenes_activos_siguiente", "afp_1a7", "energia_1a7"):
        if datos[column].nunique(dropna=True) > 1:
            terms.append(column)
    formula = "acierto_siguiente ~ " + " + ".join(terms)
    required = [
        "acierto_siguiente", "participante", "feedback_triste",
        "nivel_siguiente", "orden",
    ]
    datos = datos.dropna(subset=required)
    if datos["participante"].nunique() < 3:
        log.append({
            "categoria": "GLMM_H2_no_ajustado",
            "n": len(datos),
            "detalle": "Menos de tres participantes con episodios utilizables.",
        })
        return pd.DataFrame()

    try:
        with warnings.catch_warnings(record=True) as capturadas:
            warnings.simplefilter("always")
            modelo = BinomialBayesMixedGLM.from_formula(
                formula,
                {"participante": "0 + C(participante)"},
                datos,
            )
            resultado = modelo.fit_vb()
        for aviso in capturadas:
            log.append({
                "categoria": "aviso_modelo",
                "n": len(datos),
                "detalle": f"GLMM H2: {aviso.message}",
            })
        filas = []
        for i, termino in enumerate(modelo.exog_names):
            estimacion = float(resultado.fe_mean[i])
            sd = float(resultado.fe_sd[i])
            z = estimacion / sd if sd > 0 else np.nan
            filas.append({
                "modelo": "GLMM logístico bayesiano (VB), H2",
                "formula": formula,
                "termino": termino,
                "n_episodios": len(datos),
                "n_participantes": datos["participante"].nunique(),
                "media_posterior_log_odds": estimacion,
                "odds_ratio": float(np.exp(estimacion)),
                "ic95_cred_inf_log_odds": estimacion - 1.96 * sd,
                "ic95_cred_sup_log_odds": estimacion + 1.96 * sd,
                "prob_posterior_coef_mayor_0": float(stats.norm.cdf(z)),
                "desviacion_posterior": sd,
            })
        return pd.DataFrame(filas)
    except (ValueError, RuntimeError, np.linalg.LinAlgError) as error:
        log.append({
            "categoria": "GLMM_H2_no_ajustado",
            "n": len(datos),
            "detalle": f"{type(error).__name__}: {error}",
        })
        return pd.DataFrame()


def resumir_h2(episodios):
    if episodios.empty:
        return pd.DataFrame()
    por_persona = (
        episodios.groupby(["participante", "feedback_anterior"], as_index=False)
        .agg(
            tasa_siguiente_correcta=("acierto_siguiente", "mean"),
            rt_siguiente_mediana=("rt_siguiente_ms", "median"),
            dist_siguiente_mediana=("dist_norm_siguiente", "median"),
            n_episodios=("acierto_siguiente", "size"),
        )
        .rename(columns={"feedback_anterior": "condicion"})
    )
    por_persona["condicion"] = por_persona["condicion"].replace(
        {"triste": "emocional", "neutro": "neutro"}
    )
    return pd.DataFrame([
        prueba_pareada(
            por_persona, "tasa_siguiente_correcta", "Acierto del tren siguiente",
            "two-sided",
        ),
        prueba_pareada(
            por_persona, "rt_siguiente_mediana", "RT mediano del tren siguiente",
            "two-sided", "exploratoria",
        ),
        prueba_pareada(
            por_persona, "dist_siguiente_mediana", "Distancia normalizada del tren siguiente",
            "two-sided", "exploratoria",
        ),
    ])


def escribir_definiciones(salida):
    definiciones = [
        ("unidad_ronda", "participante × ronda", "Ronda experimental; se conservan ambas condiciones."),
        ("unidad_tren", "participante × ronda × tren", "Un tren; acierto=1 si resultado_tren='acierto'."),
        ("unidad_evento", "participante × ronda × tren × interruptor", "Decisión en un interruptor, enriquecida con ronda y entrevista."),
        ("unidad_click", "click asociado a una ventana de decisión", "Cada clic se asigna una vez a la ventana temporal compatible más cercana."),
        ("aciertos_H1", "proporción por participante-condición", "Trenes acertados / trenes registrados."),
        ("precision_Wilcoxon", "mediana de dist_norm", "Todos los clics asociados; menor distancia normalizada indica mayor precisión."),
        ("precision_LMM", "log1p(dist_norm)", "LMM con interceptos aleatorios de participante y tren; ronda como efecto fijo y covariables estimables."),
        ("click_dentro_radio", "media de sobre_interruptor", "Proporción de clics dentro del radio válido; análisis complementario."),
        ("RT", "mediana de rt_ms", "Solo decisiones accion_ok con accion_requerida_t0=1 y rt_ms>0; exploratorio."),
        ("H2_error_previo", "resultado_previo='error'", "Resultado derivado por la vista del importador."),
        ("H2_feedback", "triste vs neutro", "Feedback previo ligado a un error y dentro de la ventana de 5000 ms."),
        ("H2_tren_siguiente", "primer tren con primera decisión tras el feedback", "Se retiene un tren por evento de feedback; outcome=acierto/error del tren."),
        ("H2_aproximacion", "feedback_previo_aproximado", "Se exporta el indicador y se repite el contraste excluyendo eventos aproximados."),
        ("sensibilidad", "rondas sin interrupciones", "Análisis secundario; el análisis principal conserva todas las rondas."),
        ("outliers", "sin exclusión automática", "No se eliminan valores extremos por umbrales no preespecificados."),
    ]
    pd.DataFrame(definiciones, columns=["variable", "unidad_o_metrica", "definicion"]).to_csv(
        salida / "definiciones_metricas.csv", index=False, encoding="utf-8-sig"
    )


def guardar_reporte(salida, h1, rt, h2, h2_exactos, lmm, episodios, log, alpha):
    principales = h1[h1["tipo"] == "confirmatoria"] if not h1.empty else pd.DataFrame()
    texto = [
        "ANÁLISIS DE ATENCIÓN MÚLTIPLE",
        f"Umbral alfa: {alpha:.3f}.",
        "H1: Wilcoxon pareado; Holm aplicado a aciertos y distancia normalizada.",
    ]
    if len(principales) >= 2 and principales["p_holm"].notna().all():
        apoyadas = []
        for _, fila in principales.iterrows():
            diferencia = fila["mediana_diferencia_emocional_menos_neutro"]
            en_direccion = (
                diferencia > 0 if fila["medida"] == "Aciertos por tren"
                else diferencia < 0
            )
            apoyadas.append(fila["p_holm"] < alpha and en_direccion)
        texto.append(
            "H1: " + (
                "apoyo estadístico para ambos resultados principales."
                if all(apoyadas)
                else "no se observó apoyo simultáneo para ambos resultados principales."
            )
        )
    else:
        texto.append("H1: datos insuficientes para una conclusión pareada completa.")
    texto.append(
        "Precisión: LMM en log1p(dist_norm), con interceptos aleatorios de participante y tren; "
        "ronda se controla como efecto fijo. Los clics sin ventana compatible no entran."
    )
    efecto_lmm = lmm[
        (lmm["modelo"] == "LMM principal ajustado") & (lmm["termino"] == "emocional")
    ] if not lmm.empty else pd.DataFrame()
    if not efecto_lmm.empty:
        efecto = efecto_lmm.iloc[0]
        texto.append(
            f"LMM de precisión: beta emocional={efecto['estimacion']:.3f}, "
            f"IC95% [{efecto['ic95_inf']:.3f}, {efecto['ic95_sup']:.3f}], "
            f"p={efecto['p']:.3f}."
        )
        if any(
            "LMM principal ajustado" in entrada.get("detalle", "")
            and "boundary" in entrada.get("detalle", "").lower()
            for entrada in log
        ):
            texto.append(
                "Advertencia: el LMM reportó varianza en el límite; su resultado no se toma "
                "como evidencia robusta y difiere del Wilcoxon de precisión."
            )
    secundaria = h1[h1["medida"] == "Clic dentro del radio"] if not h1.empty else pd.DataFrame()
    if not secundaria.empty:
        texto.append(
            f"Medida secundaria: clic dentro del radio, p={secundaria.iloc[0]['p']:.3f}; "
            "resultado no incluido en el ajuste Holm de las métricas principales."
        )
    texto.append("RT: análisis exploratorio separado; se informa en resultados_RT_exploratorio.csv.")
    if not h2.empty and h2["medida"].eq("Acierto del tren siguiente").any():
        row = h2[h2["medida"] == "Acierto del tren siguiente"].iloc[0]
        if pd.notna(row["p"]) and row["p"] < alpha:
            direction = (
                "mayor"
                if row["mediana_diferencia_emocional_menos_neutro"] > 0
                else "menor"
            )
            texto.append(
                f"H2: diferencia pareada significativa; la tasa posterior al audio triste "
                f"fue {direction} que tras el beep neutro."
            )
        else:
            texto.append("H2: no se detectó diferencia pareada concluyente.")
    else:
        texto.append("H2: datos insuficientes para el contraste pareado.")
    if not h2_exactos.empty and h2_exactos["medida"].eq("Acierto del tren siguiente").any():
        exacto = h2_exactos[h2_exactos["medida"] == "Acierto del tren siguiente"].iloc[0]
        texto.append(
            f"Sensibilidad H2 sin feedback reconstruido: n={int(exacto['n_participantes'])} "
            f"participantes pareados, p={exacto['p']:.3f}; muestra demasiado pequeña "
            "para una conclusión estable."
        )
    if not h2.empty:
        acc = h2[h2["medida"] == "Acierto del tren siguiente"]
        rt_next = h2[h2["medida"] == "RT mediano del tren siguiente"]
        if not acc.empty and not rt_next.empty:
            acc_diff = acc.iloc[0]["mediana_diferencia_emocional_menos_neutro"]
            rt_diff = rt_next.iloc[0]["mediana_diferencia_emocional_menos_neutro"]
            texto.append(
                f"Patrón H2 descriptivo: diferencia mediana de acierto (triste-neutro) "
                f"{acc_diff:.3f}; diferencia mediana de RT {rt_diff:.1f} ms."
            )
            if acc_diff > 0 and rt_diff > 0:
                texto.append("La dirección conjunta es compatible con mayor cautela, sin demostrarla.")
            elif acc_diff < 0:
                texto.append("La menor tasa de acierto tras audio triste es compatible con coste de desempeño.")
            else:
                texto.append("La dirección observada no permite concluir cautela o distracción.")
    texto.extend([
        "Cautela/distracción: los patrones de acierto y RT son indicios descriptivos, no pruebas directas de esos mecanismos.",
        "Limitación H2: en este diseño, audio triste ocurre con error en tren con perro y beep "
        "con tren sin perro; el efecto del audio no se separa del estímulo.",
        f"Episodios H2 analizados: {len(episodios)}.",
        "H0: no obtener p<alfa no confirma ausencia de efecto. No se especificaron márgenes "
        "de equivalencia, por lo que no se declara H0 confirmada ni se realiza TOST.",
        "Muestra pequeña: interpretar intervalos, tamaños de efecto y modelos mixtos con cautela.",
    ])
    with (salida / "conclusion_H0_y_reporte.txt").open("w", encoding="utf-8") as archivo:
        archivo.write("\n".join(texto) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Analyze H1 and H2 using the experiment CSV exports."
    )
    parser.add_argument(
        "csv_folder",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Folder containing the decisions, clicks, SAM, and interview CSV files.",
    )
    parser.add_argument("--output", type=Path, help="Carpeta de resultados.")
    parser.add_argument("--alpha", type=float, default=ALPHA)
    parser.add_argument(
        "--post-error-window-ms",
        dest="ventana_post_error_ms",
        type=float,
        default=VENTANA_POST_ERROR_MS,
        help="Maximum time after an error feedback to include the next decision.",
    )
    args = parser.parse_args(argv)
    if not 0 < args.alpha < 1:
        parser.error("--alpha debe estar entre 0 y 1.")
    if args.ventana_post_error_ms <= 0:
        parser.error("--post-error-window-ms must be positive.")

    carpeta = args.csv_folder.resolve()
    salida = (args.output or carpeta / "resultados_analisis").resolve()
    salida.mkdir(parents=True, exist_ok=True)
    vistas, avisos_importacion, archivos = cargar_vistas(carpeta)
    decisiones, clics, rondas, trenes, entrevista = preparar_contexto(vistas)

    log = []
    for aviso in avisos_importacion:
        log.append({"categoria": "importacion", "n": "", "detalle": aviso})
    log.extend([
        {"categoria": "datos", "n": len(archivos), "detalle": "CSV de decisiones importados."},
        {"categoria": "datos", "n": len(decisiones), "detalle": "Eventos decisión en vista_decisiones."},
        {"categoria": "datos", "n": len(clics), "detalle": "Clics en vista_clicks."},
        {"categoria": "datos", "n": len(trenes), "detalle": "Trenes únicos."},
        {"categoria": "datos", "n": len(rondas), "detalle": "Rondas."},
        {"categoria": "datos", "n": len(entrevista), "detalle": "Entrevistas disponibles."},
        {"categoria": "outliers", "n": 0, "detalle": "No se eliminaron outliers automáticamente."},
    ])

    clics_evento = asociar_clics_a_eventos(clics, decisiones, log)
    rondas.to_csv(salida / "datos_preparados_ronda.csv", index=False, encoding="utf-8-sig")
    trenes.to_csv(salida / "datos_preparados_tren.csv", index=False, encoding="utf-8-sig")
    decisiones.to_csv(salida / "datos_preparados_evento.csv", index=False, encoding="utf-8-sig")
    clics_evento.to_csv(salida / "datos_preparados_click_evento.csv", index=False, encoding="utf-8-sig")
    escribir_definiciones(salida)

    metricas_tren, metricas_click, metricas_rt = preparar_metricas_h1(
        decisiones, clics_evento, trenes
    )
    metricas_participante = metricas_tren.merge(
        metricas_click, on=["participante", "condicion"], how="outer"
    ).merge(metricas_rt, on=["participante", "condicion"], how="outer")
    metricas_participante.to_csv(
        salida / "metricas_participante_condicion.csv", index=False, encoding="utf-8-sig"
    )

    filas_h1 = [
        prueba_pareada(metricas_tren, "tasa_acierto", "Aciertos por tren", "greater"),
        prueba_pareada(metricas_click, "dist_norm_mediana", "Distancia normalizada al centro", "less"),
        prueba_pareada(
            metricas_click, "tasa_dentro_radio", "Clic dentro del radio", "greater", "secundaria"
        ),
    ]
    agregar_holm(filas_h1, [0, 1])
    tabla_h1 = pd.DataFrame(filas_h1)
    tabla_h1.to_csv(salida / "resultados_H1.csv", index=False, encoding="utf-8-sig")

    tabla_rt = pd.DataFrame([
        prueba_pareada(
            metricas_rt, "rt_mediana_ms", "RT mediano en decisiones correctas",
            "two-sided", "exploratoria",
        )
    ])
    tabla_rt.to_csv(salida / "resultados_RT_exploratorio.csv", index=False, encoding="utf-8-sig")

    tabla_lmm = ajustar_lmm_precision(clics_evento, log)
    tabla_lmm.to_csv(salida / "resultados_LMM_precision.csv", index=False, encoding="utf-8-sig")

    episodios_h2 = construir_h2(
        decisiones, trenes, clics_evento, args.ventana_post_error_ms, log
    )
    episodios_h2.to_csv(
        salida / "datos_preparados_H2_episodios.csv", index=False, encoding="utf-8-sig"
    )
    tabla_h2 = resumir_h2(episodios_h2)
    tabla_h2.to_csv(salida / "resultados_H2_pareado.csv", index=False, encoding="utf-8-sig")
    tabla_glmm = ajustar_glmm_h2(episodios_h2, log)
    tabla_glmm.to_csv(salida / "resultados_GLMM_H2.csv", index=False, encoding="utf-8-sig")

    exactos = construir_h2(
        decisiones, trenes, clics_evento, args.ventana_post_error_ms, log, solo_exactos=True
    )
    tabla_h2_exactos = resumir_h2(exactos)
    tabla_h2_exactos.to_csv(
        salida / "resultados_sensibilidad_H2_tiempos_exactos.csv",
        index=False,
        encoding="utf-8-sig",
    )
    log.append({
        "categoria": "sensibilidad_H2_tiempos_exactos",
        "n": len(exactos),
        "detalle": (
            "Episodios con feedback previo no reconstruido; si n=0, los datos no permiten "
            "una sensibilidad temporal exacta."
        ),
    })
    if not exactos.empty:
        exactos.to_csv(
            salida / "sensibilidad_H2_solo_tiempos_exactos.csv",
            index=False,
            encoding="utf-8-sig",
        )

    sin_interrupciones = rondas[rondas["interrupciones"].fillna(0) == 0][CLAVES_RONDA]
    trenes_sin_inter = trenes.merge(
        sin_interrupciones, on=CLAVES_RONDA, how="inner", validate="many_to_one"
    )
    clics_sin_inter = clics_evento.merge(
        sin_interrupciones, on=CLAVES_RONDA, how="inner", validate="many_to_one"
    )
    sensibilidad = [
        prueba_pareada(
            trenes_sin_inter.groupby(["participante", "condicion"], as_index=False)
            .agg(tasa_acierto=("acierto", "mean")),
            "tasa_acierto",
            "Aciertos sin rondas interrumpidas",
            "greater",
            "sensibilidad",
        ),
        prueba_pareada(
            clics_sin_inter.groupby(["participante", "condicion"], as_index=False)
            .agg(dist_norm_mediana=("dist_norm", "median")),
            "dist_norm_mediana",
            "Distancia sin rondas interrumpidas",
            "less",
            "sensibilidad",
        ),
    ]
    pd.DataFrame(sensibilidad).to_csv(
        salida / "resultados_sensibilidad_sin_interrupciones.csv",
        index=False,
        encoding="utf-8-sig",
    )
    log.append({
        "categoria": "sensibilidad_interrupciones",
        "n": len(rondas) - len(sin_interrupciones),
        "detalle": "Rondas con interrupciones excluidas solo del análisis de sensibilidad.",
    })

    guardar_reporte(
        salida, tabla_h1, tabla_rt, tabla_h2, tabla_h2_exactos, tabla_lmm,
        episodios_h2, log, args.alpha,
    )
    pd.DataFrame(log).to_csv(salida / "log_exclusiones_sensibilidad.csv", index=False, encoding="utf-8-sig")

    print(f"Participantes: {decisiones['participante'].nunique()}")
    print(f"Trenes: {len(trenes)} | decisiones: {len(decisiones)} | clics asociados: {len(clics_evento)}")
    print(f"Episodios H2: {len(episodios_h2)}")
    print(f"\nH1\n{tabla_h1.round(4).to_string(index=False)}")
    print(f"\nRT exploratorio\n{tabla_rt.round(4).to_string(index=False)}")
    print(f"\nH2 pareado\n{tabla_h2.round(4).to_string(index=False)}")
    print(f"\nResultados escritos en: {salida}")
    print("Revisar conclusion_H0_y_reporte.txt y log_exclusiones_sensibilidad.csv.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
