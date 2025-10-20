
import streamlit as st
import pandas as pd
import numpy as np
import calendar
from datetime import date, datetime, timedelta
from io import BytesIO

st.set_page_config(page_title="Uurrooster Verpleegkundigen", layout="wide")
st.title("🗓️ Uurrooster Generator — Verpleegkundige equipe (prototype)")

st.markdown(
    "Upload je medewerkerslijst en (optioneel) voorkeuren, kies maand & jaar, en klik **Genereer rooster**.\n"
    "**Rollen per dag (demo):** 1 × Dag, 1 × Wacht, overige: Vrij/Off.\n"
    "Regels: na **Wacht** volgt automatisch **Recup** (volgende kalenderdag)."
)

# === Sidebar: Maand & jaar ===
with st.sidebar:
    st.header("📅 Periode")
    today = date.today()
    jaar = st.number_input("Jaar", value=today.year, min_value=2024, max_value=2035, step=1)
    maand = st.selectbox("Maand", list(range(1,13)), index=today.month-1)
    days_in_month = calendar.monthrange(jaar, maand)[1]
    start_date = date(jaar, maand, 1)
    end_date = date(jaar, maand, days_in_month)

# === Upload medewerkers ===
st.subheader("1) Verpleegkundigenlijst")
st.markdown("CSV met kolommen: **Naam, C55** (Ja/Nee). Voorbeeldbestand hieronder.")
nurses_file = st.file_uploader("Upload verpleegkundigen CSV", type=["csv"], key="nurses")
if nurses_file:
    nurses_df = pd.read_csv(nurses_file).fillna("")
else:
    nurses_df = pd.DataFrame({"Naam": ["Anna", "Bram", "Charlie", "Dina", "Evy", "Filip"], "C55": ["Nee","Nee","Ja","Nee","Nee","Ja"]})
st.dataframe(nurses_df, use_container_width=True)

# === Upload voorkeuren ===
st.subheader("2) Voorkeuren (optioneel)")
st.markdown("CSV met kolommen: **Naam, Datum (YYYY-MM-DD), Type**. Type ∈ {dag, wacht, recup, comp}.")
prefs_file = st.file_uploader("Upload voorkeuren CSV (optioneel)", type=["csv"], key="prefs")
if prefs_file:
    prefs_df = pd.read_csv(prefs_file)
    # Normalize columns
    prefs_df["Datum"] = pd.to_datetime(prefs_df["Datum"]).dt.date
    prefs_df["Type"] = prefs_df["Type"].str.lower().str.strip()
else:
    prefs_df = pd.DataFrame(columns=["Naam","Datum","Type"])

# Quick lookup of preferences
pref_map = {}
for _, r in prefs_df.iterrows():
    pref_map.setdefault((r["Naam"], r["Datum"]), set()).add(r["Type"])

st.write("Aantal voorkeurregels ingelezen:", len(prefs_df))

# === Planning parameters ===
st.subheader("3) Parameters")
force_recup_after_wacht = st.checkbox("Recup automatisch forceren na wacht", value=True)
balance_weight = st.slider("Balans (hoe sterk gelijke verdeling nagestreefd wordt)", 1, 10, 7)

# Helpers
def pick_candidate(candidates, counts_col, prefer_list):
    # Prefer names in prefer_list (intersection), else lowest count
    if prefer_list:
        prefer = [c for c in candidates if c in prefer_list]
    else:
        prefer = []
    pool = prefer if prefer else list(candidates)
    if not pool:
        return None
    # Choose with lowest count
    sub = counts.loc[pool]
    mn = sub[counts_col].min()
    return sub[sub[counts_col] == mn].sample(1, random_state=42).index[0]

# === Generate ===
st.subheader("4) Genereer")
if st.button("Genereer rooster", type="primary"):
    names = nurses_df["Naam"].dropna().astype(str).tolist()
    if not names:
        st.error("Geen namen gevonden in verpleegkundigenlijst.")
        st.stop()

    # Initialize counts
    global_counts = pd.DataFrame(index=names, data={"Dag":0, "Wacht":0})
    global_counts.index.name = "Naam"
    counts = global_counts.copy()

    # Track assignments
    rows = []
    forced_recup = {n: set() for n in names}  # dates with forced recup due to prior wacht

    prev_wacht = None

    all_days = [start_date + timedelta(days=i) for i in range(days_in_month)]

    for d in all_days:
        # Build constraints
        unavailable = set()  # names who cannot be assigned Dag or Wacht
        # Forced recup
        for n in names:
            if d in forced_recup[n]:
                unavailable.add(n)

        # Comp / Recup preference means off
        for n in names:
            if (n, d) in pref_map:
                if "comp" in pref_map[(n,d)] or "recup" in pref_map[(n,d)]:
                    unavailable.add(n)

        # Candidates for wacht
        wacht_candidates = set(names) - unavailable
        # Avoid same nurse doing consecutive wacht (soft rule)
        if prev_wacht and prev_wacht in wacht_candidates:
            # keep but deprioritize via counts (handled automatically)
            pass

        wacht_prefers = [n for n in names if (n, d) in pref_map and "wacht" in pref_map[(n,d)]]
        dag_candidates = set(names) - unavailable

        dag_prefers = [n for n in names if (n, d) in pref_map and "dag" in pref_map[(n,d)]]

        # Pick wacht
        counts = counts.reindex(names).fillna(0)
        w_name = pick_candidate(wacht_candidates, "Wacht", wacht_prefers)
        if w_name is None:
            w_name = None

        # If wacht chosen, optionally force recup next day
        if w_name is not None:
            counts.loc[w_name, "Wacht"] += 1

        # Pick dag (cannot be same as wacht)
        if w_name in dag_candidates:
            dag_candidates.remove(w_name)
        d_name = pick_candidate(dag_candidates, "Dag", dag_prefers)
        if d_name is not None:
            counts.loc[d_name, "Dag"] += 1

        # Mark next-day recup
        if force_recup_after_wacht and w_name is not None:
            next_day = d + timedelta(days=1)
            if next_day <= end_date:
                forced_recup[w_name].add(next_day)
            prev_wacht = w_name
        else:
            prev_wacht = None

        # Everyone else is Off, plus explicit Comp/Recup
        for n in names:
            role = "Off"
            if n == d_name:
                role = "Dag"
            if n == w_name:
                role = "Wacht"
            # Preferences override display if comp/recup
            if (n, d) in pref_map:
                if "comp" in pref_map[(n,d)]:
                    role = "Compensatie"
                if "recup" in pref_map[(n,d)]:
                    role = "Recup"
            rows.append({"Datum": d, "Naam": n, "Rol": role})

    roster = pd.DataFrame(rows)
    st.success("Rooster gegenereerd!")
    st.dataframe(roster, use_container_width=True)

    # Pivot wide view
    st.subheader("Maandoverzicht (per persoon)")
    pivot = roster.pivot(index="Naam", columns="Datum", values="Rol")
    st.dataframe(pivot, use_container_width=True)

    # Download Excel
    buf = BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        roster.to_excel(xw, sheet_name="Rooster", index=False)
        counts.sort_values(["Wacht","Dag"], ascending=False).to_excel(xw, sheet_name="Tellingen")
        pivot.to_excel(xw, sheet_name="Overzicht")
    st.download_button("📥 Download als Excel", data=buf.getvalue(),
                       file_name=f"rooster_{jaar}_{maand:02d}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    st.info("Tip: upload voorkeuren om het algoritme te sturen. Type = dag/wacht/recup/comp.")
else:
    st.caption("Klik op **Genereer rooster** om te starten.")
