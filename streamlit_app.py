"""CricXAI: Streamlit edition.

A Streamlit front end over the same engine, data store and models as the FastAPI service
(app/api). The original single-page console in app/api/static is unchanged; this file is an
alternative UI that runs on Streamlit Community Cloud without a separate API server.

    streamlit run streamlit_app.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)  # data/ and the model registry use paths relative to the repo root

import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from app.api.data import DataStore  # noqa: E402
from app.api.schemas import RecommendationRequest  # noqa: E402
from app.api.service import RecommendationService  # noqa: E402
from app.ml.registry import load_active_models  # noqa: E402
from app.utils.cricket_constants import BALL_LENGTHS, BALL_LINES, BOWLER_TYPES  # noqa: E402

# Same recency window as the original console: players and teams active since the 2023 World Cup final.
SINCE = "2023-11-20"

GREEN, CYAN, AMBER, RED, MUTED = "#00E676", "#06B6D4", "#F59E0B", "#F43F5E", "#8FA39B"
BOWLER_LABEL = {
    "pace_right_arm": "Right-arm pace",
    "pace_left_arm": "Left-arm pace",
    "off_spin": "Off-spin",
    "leg_spin": "Leg-spin",
    "left_arm_spin": "Left-arm spin",
}
PHASE_LABEL = {
    "powerplay": "Powerplay (1–10)",
    "early_middle": "Early middle (11–20)",
    "middle": "Middle (21–30)",
    "late_middle": "Late middle (31–40)",
    "death": "Death (41–50)",
}


def pretty(s: str) -> str:
    return str(s).replace("_", " ").capitalize()


# ---------------------------------------------------------------------------------------------
# Page setup and styling
# ---------------------------------------------------------------------------------------------

st.set_page_config(page_title="CricXAI · Prescriptive Cricket Intelligence", page_icon="🏏", layout="wide")

st.markdown(
    f"""
    <style>
      .block-container {{ padding-top: 2rem; max-width: 1400px; }}
      h1, h2, h3 {{ letter-spacing: -0.01em; }}
      .cx-hero h1 {{ margin-bottom: 0; }}
      .cx-hero p {{ color: {MUTED}; margin-top: .25rem; }}
      .cx-chip {{ display:inline-block; padding:.2rem .65rem; margin:0 .35rem .35rem 0; border-radius:999px;
                  border:1px solid #1F6F5C; background:#0a110f; font-size:.85rem; }}
      .cx-chip b {{ color:{GREEN}; font-weight:600; }}
      .cx-card {{ border:1px solid #1d2b26; background:#0a110f; border-radius:14px; padding:1rem 1.1rem; height:100%; }}
      .cx-card.top {{ border-color:{GREEN}; box-shadow:0 0 0 1px {GREEN}33; }}
      .cx-rank {{ color:{MUTED}; font-size:.8rem; text-transform:uppercase; letter-spacing:.08em; }}
      .cx-ball {{ font-size:1.25rem; font-weight:700; margin:.15rem 0 .6rem; }}
      .cx-num {{ font-size:1.6rem; font-weight:700; color:{GREEN}; line-height:1.1; }}
      .cx-lbl {{ color:{MUTED}; font-size:.78rem; }}
      .cx-reason {{ color:#d6e2dd; font-size:.9rem; margin:.15rem 0; }}
      div[data-testid="stMetricValue"] {{ color:{GREEN}; }}
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------------------------
# Engine (loaded once per server process)
# ---------------------------------------------------------------------------------------------

@st.cache_resource(show_spinner="Loading 1.36 million ODI deliveries and the models (about a minute on first start)…")
def load_engine() -> tuple[DataStore, RecommendationService]:
    store = DataStore()
    return store, RecommendationService(store, load_active_models())


store, service = load_engine()


@st.cache_data(show_spinner=False)
def teams_since(since: str) -> list[str]:
    return store.list_teams(since=since)


@st.cache_data(show_spinner=False)
def players(team: str, role: str, since: str) -> list[dict]:
    return store.list_players(team=team, since=since, limit=200, role=role)


@st.cache_data(show_spinner=False)
def all_batsmen() -> list[dict]:
    return store.list_batsmen(limit=5000)


@st.cache_data(show_spinner=False)
def squad(team: str, since: str) -> list[dict]:
    return store.team_squad(team, since=since)


def pick_index(options: list, wanted, default: int = 0) -> int:
    return options.index(wanted) if wanted in options else default


# ---------------------------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------------------------

def ground_figure(positions: list[dict], title: str) -> go.Figure:
    """Top-down schematic: striker at the bottom (y≈0.9), bowler running in from the top.
    Coordinates come from app/engine/field_presets.py (x grows to the off side for a right-hander)."""
    fig = go.Figure()
    fig.add_shape(type="circle", x0=-0.05, y0=-0.05, x1=1.05, y1=1.05,
                  fillcolor="#0d3b2e", line=dict(color="#1F6F5C", width=2), layer="below")
    fig.add_shape(type="circle", x0=0.2, y0=0.32, x1=0.8, y1=0.98,
                  line=dict(color="#2f8f73", width=1, dash="dot"), layer="below")  # 30-yard circle
    fig.add_shape(type="rect", x0=0.475, y0=0.42, x1=0.525, y1=0.9,
                  fillcolor="#c9b27c", line=dict(width=0), opacity=0.55, layer="below")  # pitch
    fielders = [p for p in positions]
    fig.add_trace(go.Scatter(
        x=[p["x"] for p in fielders], y=[p["y"] for p in fielders], mode="markers+text",
        marker=dict(size=13, color=GREEN, line=dict(color="#050807", width=2)),
        text=[pretty(p["name"]) for p in fielders], textposition="top center",
        textfont=dict(color="#e6f4ee", size=11), hoverinfo="text", name="Fielders",
    ))
    fixed = [("Bowler", 0.5, 0.40), ("Striker", 0.5, 0.9), ("Keeper", 0.5, 0.96)]
    fig.add_trace(go.Scatter(
        x=[f[1] for f in fixed], y=[f[2] for f in fixed], mode="markers+text",
        marker=dict(size=11, color=CYAN, symbol="diamond"), text=[f[0] for f in fixed],
        textposition="middle right", textfont=dict(color=CYAN, size=11), hoverinfo="text", name="Players",
    ))
    fig.update_xaxes(visible=False, range=[-0.08, 1.08])
    fig.update_yaxes(visible=False, range=[1.08, -0.08], scaleanchor="x")  # y grows toward the striker
    fig.update_layout(title=dict(text=title, font=dict(size=14)), showlegend=False, height=470,
                      margin=dict(l=0, r=0, t=40, b=0), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    fig.add_annotation(x=1.02, y=0.5, text="OFF →", showarrow=False, font=dict(color=MUTED, size=10))
    fig.add_annotation(x=-0.02, y=0.5, text="← LEG", showarrow=False, font=dict(color=MUTED, size=10))
    return fig


def grid_figure(cells: list[dict]) -> go.Figure:
    df = pd.DataFrame(cells)
    p = df.pivot(index="length", columns="line", values="dismissal_probability")
    r = df.pivot(index="length", columns="line", values="expected_runs")
    rows = [x for x in BALL_LENGTHS if x in p.index]
    cols = [x for x in BALL_LINES if x in p.columns]
    p, r = p.loc[rows, cols], r.loc[rows, cols]
    fig = go.Figure(go.Heatmap(
        z=(p.values * 100), x=[pretty(c) for c in cols], y=[pretty(x) for x in rows],
        colorscale=[[0, "#0a110f"], [0.5, "#1F6F5C"], [1, GREEN]], colorbar=dict(title="P(wicket) %"),
        text=[[f"{pv * 100:.1f}%<br>{rv:.2f} runs" for pv, rv in zip(pr, rr)] for pr, rr in zip(p.values, r.values)],
        texttemplate="%{text}", hovertemplate="%{y}, %{x}<br>%{text}<extra></extra>",
    ))
    fig.update_layout(height=360, margin=dict(l=0, r=0, t=10, b=0),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


def bar_figure(values: dict, suffix: str = "%", color: str = GREEN) -> go.Figure:
    items = sorted(values.items(), key=lambda kv: kv[1])
    fig = go.Figure(go.Bar(
        x=[v for _, v in items], y=[pretty(k) for k, _ in items], orientation="h",
        marker_color=color, text=[f"{v:g}{suffix}" for _, v in items], textposition="outside",
    ))
    fig.update_layout(height=max(180, 38 * len(items)), margin=dict(l=0, r=30, t=10, b=0),
                      xaxis=dict(visible=False), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    return fig


# ---------------------------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------------------------

st.markdown(
    """
    <div class="cx-hero">
      <h1>🏏 CricXAI</h1>
      <p>Prescriptive ODI strategy: who is likely to get out, how, and what plan to bowl, explained with SHAP.
      Trained on 1.36 million real deliveries from 2,569 men's ODIs.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

tab_console, tab_dossier, tab_duel, tab_teams, tab_match, tab_about = st.tabs(
    ["🎯 Strategy console", "🧾 Batsman dossier", "⚔️ Batsman vs bowler", "🏟️ Team matchup & XI",
     "📈 Match replay", "ℹ️ About the models"]
)

# ---------------------------------------------------------------------------------------------
# 1. Strategy console
# ---------------------------------------------------------------------------------------------

with tab_console:
    left, right = st.columns([1, 2.2], gap="large")
    with left:
        st.subheader("Match situation")
        bats = all_batsmen()
        names = [b["name"] for b in bats]
        batsman = st.selectbox(
            "Batsman", names, index=pick_index(names, "V Kohli"),
            format_func=lambda n: f"{n}", help="Every batsman with ODI data, most balls faced first.",
        )
        bowler_type = st.selectbox("Bowler type", list(BOWLER_TYPES), format_func=BOWLER_LABEL.get)
        innings = st.radio("Innings", [1, 2], horizontal=True, format_func=lambda i: "Batting first" if i == 1 else "Chasing")
        c1, c2 = st.columns(2)
        over = c1.number_input("Over", 0, 49, 35)
        ball = c2.number_input("Ball", 1, 6, 1)
        c3, c4 = st.columns(2)
        score = c3.number_input("Score", 0, 500, 180)
        wickets = c4.number_input("Wickets", 0, 9, 4)
        target = st.number_input("Target", score + 1, 600, max(290, score + 1)) if innings == 2 else None

    with right:
        rec = grid = None
        try:
            req = RecommendationRequest(
                match={"innings": innings, "over": int(over), "ball_in_over": int(ball), "score": int(score),
                       "wickets": int(wickets), "target": int(target) if target else None},
                batsman=batsman, bowler_type=bowler_type,
            )
            rec = service.recommend(req)
            grid = service.grid(req)
        except (LookupError, ValueError) as exc:
            st.error(f"Can't score this situation: {exc}")

    if rec is not None:
        with right:
            sit = rec["situation"]
            st.markdown(
                f'<span class="cx-chip">Phase <b>{PHASE_LABEL.get(sit["phase"], pretty(sit["phase"]))}</b></span>'
                f'<span class="cx-chip">Pressure index <b>{sit["pressure_index"]:.1f}</b> / 10</span>'
                f'<span class="cx-chip">vs <b>{BOWLER_LABEL[bowler_type]}</b></span>'
                f'<span class="cx-chip">Model <b>{rec["model_version"]}</b></span>',
                unsafe_allow_html=True,
            )
            if sit["low_sample"]:
                st.warning("Fewer than 6 recorded dismissals for this batsman: treat the estimates as low confidence.")

            st.subheader("Recommended plan")
            recs = rec["recommendations"]
            cols = st.columns(len(recs))
            for col, r in zip(cols, recs):
                reasons = "".join(f'<div class="cx-reason">• {x}</div>' for x in r["reasons"])
                col.markdown(
                    f"""
                    <div class="cx-card {'top' if r['rank'] == 1 else ''}">
                      <div class="cx-rank">Option {r['rank']} · {r['confidence']} confidence</div>
                      <div class="cx-ball">{r['label']}</div>
                      <div style="display:flex; gap:1.2rem; margin-bottom:.6rem">
                        <div><div class="cx-num">{r['dismissal_probability'] * 100:.1f}%</div><div class="cx-lbl">wicket chance</div></div>
                        <div><div class="cx-num">{r['expected_runs']:.2f}</div><div class="cx-lbl">expected runs</div></div>
                      </div>
                      <div class="cx-lbl">Most likely dismissal: <b style="color:#e6f4ee">{pretty(r['dismissal_type_top'])}</b></div>
                      <div class="cx-lbl" style="margin-bottom:.5rem">Field: <b style="color:#e6f4ee">{r['field_label']}</b></div>
                      {reasons}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            g1, g2 = st.columns([1.2, 1], gap="large")
            with g1:
                top = recs[0]
                st.plotly_chart(ground_figure(top["field_positions"], f"Field: {top['field_label']}"),
                                width="stretch", config={"displayModeBar": False})
            with g2:
                st.markdown("**How he's likely to get out** (option 1)")
                st.plotly_chart(bar_figure({k: round(v * 100, 1) for k, v in top["dismissal_type_distribution"].items()}),
                                width="stretch", config={"displayModeBar": False})

            st.markdown("**Every delivery scored** (length × line)")
            cells = grid["cells"]
            st.plotly_chart(grid_figure(cells), width="stretch", config={"displayModeBar": False})
            spread = max(c["dismissal_probability"] for c in cells) - min(c["dismissal_probability"] for c in cells)
            if spread < 1e-6:
                st.info(
                    "The grid is flat: Cricsheet ball-by-ball data doesn't record ball length or line, so the models "
                    "can't yet tell deliveries apart. The wicket chance, dismissal mode and expected runs above still "
                    "reflect this batsman in this exact match situation."
                )

# ---------------------------------------------------------------------------------------------
# 2. Batsman dossier
# ---------------------------------------------------------------------------------------------

with tab_dossier:
    st.subheader("Batsman dossier")
    st.caption(f"Players active since {SINCE} (the 2023 World Cup final).")
    teams = teams_since(SINCE)
    c1, c2 = st.columns(2)
    team = c1.selectbox("Team", teams, index=pick_index(teams, "India"), key="dos_team")
    roster = players(team, "batter", SINCE)
    if not roster:
        st.info("No batters for this team in the window.")
    else:
        rnames = [p["name"] for p in roster]
        who = c2.selectbox("Batsman", rnames, key="dos_bat")
        prof = store.batsman_profile(who)
        if not prof:
            st.info("No profile data for this batsman.")
        else:
            m1, m2, m3, m4, m5 = st.columns(5)
            m1.metric("Matches", f"{prof['matches']:,}")
            m2.metric("Balls faced", f"{prof['balls_faced']:,}")
            m3.metric("Dismissals", f"{prof['dismissals']:,}")
            m4.metric("Average (normal)", f"{prof['average_normal']:.1f}")
            m5.metric("Average under pressure", f"{prof['average_under_pressure']:.1f}",
                      delta=f"{prof['average_under_pressure'] - prof['average_normal']:.1f}")
            if prof.get("low_sample"):
                st.warning("Small sample: fewer than 6 dismissals on record.")
            a, b = st.columns(2, gap="large")
            with a:
                st.markdown("**How he gets out**")
                st.plotly_chart(bar_figure(prof["dismissal_type_pct"]), width="stretch",
                                config={"displayModeBar": False})
            with b:
                st.markdown("**Recent team context**")
                sq = pd.DataFrame([
                    {"Player": p["name"], "Role": p["role"], "Rating": p["rating"],
                     "Runs": p["batting"]["runs"], "Avg": p["batting"]["avg"], "SR": p["batting"]["sr"]}
                    for p in squad(team, SINCE)
                ]).sort_values("Rating", ascending=False).head(11)
                st.dataframe(sq, hide_index=True, width="stretch")
            drop = prof["average_normal"] - prof["average_under_pressure"]
            st.markdown(
                f"**Read:** {who} averages {prof['average_normal']:.1f} in normal conditions and "
                f"{prof['average_under_pressure']:.1f} when the required rate climbs"
                + (f", a drop of {drop:.1f}. Build dot-ball pressure before attacking." if drop > 5 else
                   ". Pressure doesn't change him much; look for the dismissal mode above instead.")
            )

# ---------------------------------------------------------------------------------------------
# 3. Batsman vs bowler
# ---------------------------------------------------------------------------------------------

with tab_duel:
    st.subheader("Batsman vs bowler: head to head")
    teams = teams_since(SINCE)
    a, b = st.columns(2, gap="large")
    with a:
        bat_team = st.selectbox("Batting team", teams, index=pick_index(teams, "India"), key="duel_bt")
        bat_list = [p["name"] for p in players(bat_team, "batter", SINCE)]
        bat = st.selectbox("Batsman", bat_list, key="duel_bat") if bat_list else None
    with b:
        bowl_team = st.selectbox("Bowling team", teams, index=pick_index(teams, "Australia"), key="duel_wt")
        bowl_list = [p["name"] for p in players(bowl_team, "bowler", SINCE)]
        bowl = st.selectbox("Bowler", bowl_list, key="duel_bowl") if bowl_list else None
    if bat and bowl:
        h = store.head_to_head(bat, bowl, since=None)
        if not h or h.get("balls", 0) == 0:
            st.info(f"{bat} and {bowl} haven't met in an ODI in this dataset.")
        else:
            m = st.columns(6)
            m[0].metric("Balls", h["balls"])
            m[1].metric("Runs", h["runs"])
            m[2].metric("Dismissals", h["dismissals"])
            m[3].metric("Strike rate", f"{h['strike_rate']:.1f}")
            m[4].metric("Dot balls", f"{h['dot_pct']:.0f}%")
            m[5].metric("Boundaries", f"{h['boundary_pct']:.1f}%")
            avg = h["runs"] / h["dismissals"] if h["dismissals"] else None
            st.caption(f"{h['matches']} matches, {h['first_seen']} to {h['last_seen']}."
                       + (f" Average {avg:.1f} runs per dismissal." if avg else " Never dismissed by this bowler."))
            if h.get("dismissal_breakdown"):
                st.markdown("**Dismissals**")
                st.plotly_chart(bar_figure(h["dismissal_breakdown"], suffix="", color=AMBER),
                                width="stretch", config={"displayModeBar": False})
            edge = "bowler" if (avg is not None and avg < 30) or h["dot_pct"] > 50 else "batsman"
            st.markdown(f"**Edge:** the **{edge}**, based on runs per dismissal and dot-ball share.")

# ---------------------------------------------------------------------------------------------
# 4. Team matchup and playing XI
# ---------------------------------------------------------------------------------------------

with tab_teams:
    st.subheader("Team matchup and likely playing XI")
    teams = teams_since(SINCE)
    a, b = st.columns(2)
    ta = a.selectbox("Team A", teams, index=pick_index(teams, "India"), key="tm_a")
    tb = b.selectbox("Team B", teams, index=pick_index(teams, "Australia"), key="tm_b")
    if ta == tb:
        st.info("Pick two different teams.")
    else:
        mu = store.team_matchup(ta, tb, since=SINCE)
        xi = {t: sorted(squad(t, SINCE), key=lambda p: p["rating"], reverse=True)[:11] for t in (ta, tb)}
        strength = {t: (sum(p["rating"] for p in xi[t]) / len(xi[t]) if xi[t] else 0) for t in (ta, tb)}
        m = st.columns(4)
        m[0].metric("Matches since WC 2023", mu["played"])
        m[1].metric(f"{ta} wins", mu["team_a_wins"])
        m[2].metric(f"{tb} wins", mu["team_b_wins"])
        m[3].metric(f"{ta} win rate", f"{mu['team_a_win_pct']:.0f}%" if mu["played"] else "—")
        fig = go.Figure(go.Bar(
            x=[strength[ta], strength[tb]], y=[ta, tb], orientation="h", marker_color=[GREEN, CYAN],
            text=[f"{strength[ta]:.1f}", f"{strength[tb]:.1f}"], textposition="outside",
        ))
        fig.update_layout(title="Average player rating of the likely XI (0–100)", height=180,
                          margin=dict(l=0, r=30, t=40, b=0), xaxis=dict(visible=False, range=[0, 100]),
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        c1, c2 = st.columns(2, gap="large")
        for col, t in ((c1, ta), (c2, tb)):
            col.markdown(f"**{t}: likely XI** (top 11 by rating)")
            col.dataframe(pd.DataFrame([
                {"Player": p["name"], "Role": p["role"], "Rating": p["rating"],
                 "Bat avg": p["batting"]["avg"], "Bat SR": p["batting"]["sr"],
                 "Wkts": p["bowling"]["wickets"], "Econ": p["bowling"]["econ"]}
                for p in xi[t]
            ]), hide_index=True, width="stretch")
        st.caption("Ratings blend real batting and bowling aggregates since the 2023 World Cup final. "
                   "The XI is the 11 highest-rated players, not an official selection.")

# ---------------------------------------------------------------------------------------------
# 5. Match replay
# ---------------------------------------------------------------------------------------------

with tab_match:
    st.subheader("Match replay")
    matches = store.matches.sort_values("date", ascending=False) if "date" in store.matches.columns else store.matches
    teams_list = sorted({t.strip() for s in matches["teams"].astype(str) for t in s.split(" vs ")})
    c1, c2 = st.columns([1, 2])
    tf = c1.selectbox("Team", ["All teams", *teams_list], index=pick_index(["All teams", *teams_list], "India"))
    shown = matches if tf == "All teams" else matches[matches["teams"].astype(str).str.contains(tf, regex=False)]
    opts = shown.head(300)
    label = {str(r.match_id): f"{r.date} · {r.teams} · {r.venue}" for r in opts.itertuples()}
    mid = c2.selectbox("Match", list(label), format_func=label.get)
    if mid:
        row = shown[shown["match_id"].astype(str) == mid].iloc[0]
        st.caption(str(row.get("result", "")))
        tl = pd.DataFrame(store.match_timeline(mid))
        if tl.empty:
            st.info("No ball-by-ball data for this match.")
        else:
            tl["ball_no"] = tl["over"] + tl["ball_in_over"] / 10
            fig = go.Figure()
            for inn, color in ((1, GREEN), (2, CYAN)):
                d = tl[tl["innings"] == inn].copy()
                if d.empty:
                    continue
                d["cum"] = d["total_runs"].cumsum()
                d["x"] = range(1, len(d) + 1)
                d["x"] = d["x"] / 6
                fig.add_trace(go.Scatter(x=d["x"], y=d["cum"], mode="lines", name=f"Innings {inn}",
                                         line=dict(color=color, width=2.5)))
                w = d[d["is_wicket"]]
                fig.add_trace(go.Scatter(
                    x=w["x"], y=w["cum"], mode="markers", name=f"Wickets, innings {inn}",
                    marker=dict(color=RED, size=9, symbol="x"),
                    text=[f"{r.batsman} ({pretty(r.dismissal_type)}) b {r.bowler}" for r in w.itertuples()],
                    hovertemplate="%{text}<br>%{y} runs<extra></extra>",
                ))
            fig.update_layout(title="Run worm (wickets marked ✕)", xaxis_title="Overs", yaxis_title="Runs",
                              height=420, margin=dict(l=0, r=0, t=40, b=0), legend=dict(orientation="h"),
                              paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
            st.plotly_chart(fig, width="stretch")
            per_over = tl.groupby(["innings", "over"], as_index=False)["total_runs"].sum()
            bars = go.Figure()
            for inn, color in ((1, GREEN), (2, CYAN)):
                d = per_over[per_over["innings"] == inn]
                bars.add_trace(go.Bar(x=d["over"] + 1, y=d["total_runs"], name=f"Innings {inn}", marker_color=color))
            bars.update_layout(title="Runs per over", barmode="group", height=300, margin=dict(l=0, r=0, t=40, b=0),
                               legend=dict(orientation="h"), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
            st.plotly_chart(bars, width="stretch")
            wk = tl[tl["is_wicket"]][["innings", "over", "ball_in_over", "batsman", "bowler", "dismissal_type"]]
            if not wk.empty:
                wk = wk.assign(over=wk["over"] + 1).rename(columns={
                    "innings": "Inns", "over": "Over", "ball_in_over": "Ball", "batsman": "Batsman",
                    "bowler": "Bowler", "dismissal_type": "How out"})
                st.markdown("**Fall of wickets**")
                st.dataframe(wk, hide_index=True, width="stretch")

# ---------------------------------------------------------------------------------------------
# 6. About
# ---------------------------------------------------------------------------------------------

with tab_about:
    st.subheader("How CricXAI works")
    st.markdown(
        """
- **Data:** Cricsheet ball-by-ball JSON for 2,569 men's ODIs (1.36 million deliveries), loaded into Parquet tables.
- **Leakage-safe features:** every feature is known before the ball is bowled, and a batsman's historical
  stats exclude the match being predicted.
- **Models** (LightGBM, cross-validated with matches grouped so no match leaks between folds):
  - **M1 – dismissal probability** (ROC-AUC 0.61 on later matches it was not trained on).
  - **M2 – dismissal type** (caught, bowled, LBW, …).
  - **M3 – expected runs** per ball (MAE 0.867).
- **M4 – the plan:** every candidate delivery for the bowler type is scored on wicket chance and expected runs,
  weighted by match phase, and paired with a field preset and plain-English reasons derived from SHAP.

**Known limitation.** Cricsheet doesn't record ball length or line, so the delivery grid is currently flat:
the models separate batsmen and match situations, not individual deliveries. Adding tracking data
(for example from broadcast or Hawk-Eye feeds) is the next step.

**Also available:** the original single-page strategy console and a REST API with OpenAPI docs
(`uvicorn app.api.main:app`). Code: [github.com/Mokshitsharma/CricXAI](https://github.com/Mokshitsharma/CricXAI).
        """
    )
