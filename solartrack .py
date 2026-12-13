"""
SOLARTRACK — Solar Energy Intelligence Platform
Run:
    pip install "streamlit>=1.50" pandas plotly reportlab openpyxl pyserial requests
    streamlit run solartrack.py

Arduino serial format (one CSV line per reading):
    voltage,current,azimuth,elevation
Example:
    18.4,2.1,135,42

Server mode expects GET /api/data to return JSON:
    {"voltage":18.4,"current":2.1,"azimuth":135,"elevation":42}
"""
import io
import math
import random
import time
from datetime import datetime

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

st.set_page_config(page_title="SOLARTRACK", page_icon="☀️", layout="wide")

# ---------- Styling ----------
st.markdown("""
<style>
.stApp {background:#03050a;color:#f1f5f9}
[data-testid="stSidebar"] {background:#071226}
div[data-testid="stMetric"] {background:#0b162c;border:1px solid #182b4d;
 padding:16px;border-radius:12px}
h1,h2,h3 {color:#fff}
.stButton button {border-radius:8px;font-weight:700}
</style>
""", unsafe_allow_html=True)

st.title("☀️ SOLARTRACK")
st.caption("Solar Energy Intelligence Platform · Real-Time Telemetry & Dual-Axis Tracking")

# ---------- Session state ----------
if "running" not in st.session_state:
    st.session_state.running = False
if "records" not in st.session_state:
    st.session_state.records = []
if "energy_wh" not in st.session_state:
    st.session_state.energy_wh = 0.0
if "last_sample" not in st.session_state:
    st.session_state.last_sample = time.time()
if "serial_conn" not in st.session_state:
    st.session_state.serial_conn = None
if "start_time" not in st.session_state:
    st.session_state.start_time = None
if "sim_t" not in st.session_state:
    st.session_state.sim_t = 0

# ---------- Sidebar controls ----------
st.sidebar.markdown("## ☀️ SOLARTRACK")
st.sidebar.caption("Solar Energy Intelligence Platform")
mode = st.sidebar.selectbox(
    "Data source",
    ["Simulated", "USB Arduino (Serial)", "Python Server (/api/data)"]
)
serial_port = st.sidebar.text_input("Serial port", value="COM3" if st.sidebar.checkbox("Windows?") else "/dev/ttyACM0")
baud = st.sidebar.number_input("Baud rate", min_value=1200, max_value=250000, value=9600, step=1200)
api_url = st.sidebar.text_input("Telemetry API URL", "http://127.0.0.1:5000/api/data")

c1, c2 = st.sidebar.columns(2)
if c1.button("▶ Start", width="stretch"):
    st.session_state.running = True
    st.session_state.last_sample = time.time()
    if mode == "USB Arduino (Serial)":
        try:
            import serial
            if st.session_state.serial_conn:
                st.session_state.serial_conn.close()
            st.session_state.serial_conn = serial.Serial(
                serial_port, int(baud), timeout=0.1
            )
            st.sidebar.success("Serial connected")
        except Exception as exc:
            st.session_state.running = False
            st.sidebar.error(f"Could not open serial port: {exc}")
if c2.button("■ Stop", width="stretch"):
    st.session_state.running = False
    if st.session_state.serial_conn:
        try:
            st.session_state.serial_conn.close()
        except Exception:
            pass
        st.session_state.serial_conn = None

if st.sidebar.button("↺ Clear session", width="stretch"):
    st.session_state.records = []
    st.session_state.energy_wh = 0.0
    st.session_state.sim_t = 0
    st.session_state.start_time = None
    st.session_state.last_sample = time.time()
    st.rerun()

status = "🟢 Monitoring" if st.session_state.running else "🔴 Offline"
st.sidebar.markdown(f"**Status:** {status}")
st.sidebar.markdown("---")
st.sidebar.caption("Dual-Axis Telemetry · LDR Optical Array · ACS712 Current Sensor · Voltage Divider")

# ---------- Sensor acquisition ----------
def get_sample():
    """Return one sensor reading in a common format."""
    now = datetime.now()

    if mode == "Simulated":
        st.session_state.sim_t += 1
        t = st.session_state.sim_t
        daylight = max(0.0, math.sin((t % 240) / 240 * math.pi))
        voltage = max(0.0, 18.0 + random.uniform(-0.7, 0.7)) * daylight
        current = max(0.0, 3.2 * daylight + random.uniform(-0.18, 0.18))
        azimuth = (t * 1.5) % 360
        elevation = max(0.0, 65 * daylight)
    elif mode == "USB Arduino (Serial)":
        conn = st.session_state.serial_conn
        if conn is None or not conn.is_open:
            raise RuntimeError("Serial port is not connected. Press Start.")
        line = conn.readline().decode("utf-8", errors="ignore").strip()
        if not line:
            return None
        values = [float(x.strip()) for x in line.split(",")]
        if len(values) != 4:
            raise ValueError("Expected CSV: voltage,current,azimuth,elevation")
        voltage, current, azimuth, elevation = values
    else:
        response = requests.get(api_url, timeout=3)
        response.raise_for_status()
        payload = response.json()
        voltage = float(payload["voltage"])
        current = float(payload["current"])
        azimuth = float(payload.get("azimuth", 0))
        elevation = float(payload.get("elevation", 0))

    power = voltage * current
    previous = st.session_state.last_sample
    dt_hours = max(0.0, min(time.time() - previous, 10.0)) / 3600
    st.session_state.energy_wh += power * dt_hours
    st.session_state.last_sample = time.time()

    # Fixed session start, so trimming old records does not shift "Time (s)"
    if st.session_state.start_time is None:
        st.session_state.start_time = now

    return {
        "Timestamp": now,
        "Time (s)": round(
            (now - st.session_state.start_time).total_seconds(), 1
        ),
        "Power (W)": round(power, 3),
        "Voltage (V)": round(voltage, 3),
        "Current (A)": round(current, 3),
        "Energy (Wh)": round(st.session_state.energy_wh, 5),
        "Azimuth (°)": round(azimuth, 2),
        "Elevation (°)": round(elevation, 2),
    }

# ---------- Monitoring refresh ----------
@st.fragment(run_every="1s")
def live_dashboard():
    if st.session_state.running:
        try:
            sample = get_sample()
            if sample:
                st.session_state.records.append(sample)
                st.session_state.records = st.session_state.records[-1000:]
        except Exception as exc:
            st.error(f"Telemetry error: {exc}")

    df = pd.DataFrame(st.session_state.records)
    if df.empty:
        latest = {
            "Power (W)": 0, "Voltage (V)": 0, "Current (A)": 0,
            "Energy (Wh)": 0, "Azimuth (°)": 0, "Elevation (°)": 0
        }
    else:
        latest = df.iloc[-1].to_dict()

    peak_power = df["Power (W)"].max() if not df.empty else 0
    peak_current = df["Current (A)"].max() if not df.empty else 0
    avg_voltage = df["Voltage (V)"].mean() if not df.empty else 0
    avg_current = df["Current (A)"].mean() if not df.empty else 0

    st.markdown("## Overview")
    k = st.columns(5)
    k[0].metric("⚡ Live Power", f'{latest["Power (W)"]:.2f} W',
                f"Peak {peak_power:.2f} W")
    k[1].metric("Panel Voltage", f'{latest["Voltage (V)"]:.2f} V',
                f"Average {avg_voltage:.2f} V")
    k[2].metric("Panel Current", f'{latest["Current (A)"]:.2f} A',
                f"Peak {peak_current:.2f} A · Avg {avg_current:.2f} A")
    k[3].metric("Cumulative Energy", f'{latest["Energy (Wh)"]:.4f} Wh')
    k[4].metric("Tracker Angles",
                f'{latest["Azimuth (°)"]:.1f}° / {latest["Elevation (°)"]:.1f}°',
                "Azimuth / Elevation")

    st.markdown("## Live Monitoring")
    left, right = st.columns([2, 1])
    with left:
        st.subheader("Real-Time Power, Voltage & Current")
        if not df.empty:
            chart = go.Figure()
            for col in ["Power (W)", "Voltage (V)", "Current (A)"]:
                chart.add_trace(go.Scatter(
                    x=df["Timestamp"], y=df[col], name=col, mode="lines"
                ))
            chart.update_layout(
                template="plotly_dark", height=330, margin=dict(l=10,r=10,t=20,b=10),
                paper_bgcolor="#0b162c", plot_bgcolor="#0b162c",
                legend=dict(orientation="h")
            )
            st.plotly_chart(chart, width="stretch")
        else:
            st.info("No readings yet. Press Start to begin monitoring.")
    with right:
        st.subheader("Dual-Axis Panel Orientation")
        az = float(latest["Azimuth (°)"])
        el = float(latest["Elevation (°)"])
        angle = math.radians(az - 90)
        radius = 0.8
        dial = go.Figure(go.Scatterpolar(
            r=[0, radius], theta=[0, az], mode="lines+markers",
            line=dict(width=5), marker=dict(size=[0, 13])
        ))
        dial.update_layout(
            template="plotly_dark", height=260, showlegend=False,
            polar=dict(radialaxis=dict(visible=False, range=[0, 1]),
                       angularaxis=dict(direction="clockwise", rotation=90)),
            paper_bgcolor="#0b162c", margin=dict(l=25,r=25,t=10,b=10)
        )
        st.plotly_chart(dial, width="stretch")
        st.metric("Azimuth", f"{az:.1f}°")
        st.metric("Elevation", f"{el:.1f}°")

    st.markdown("## Energy Analytics")
    st.caption(f"{len(df)} telemetry samples recorded")
    a, b = st.columns(2)
    with a:
        st.subheader("Cumulative Energy Yield (Wh)")
        if not df.empty:
            fig = px.line(df, x="Timestamp", y="Energy (Wh)", template="plotly_dark")
            fig.update_layout(height=270, paper_bgcolor="#0b162c")
            st.plotly_chart(fig, width="stretch")
    with b:
        st.subheader("Power vs Current Distribution")
        if not df.empty:
            fig = px.scatter(df, x="Current (A)", y="Power (W)",
                             template="plotly_dark")
            fig.update_layout(height=270, paper_bgcolor="#0b162c")
            st.plotly_chart(fig, width="stretch")

    st.subheader("Recent Telemetry Stream")
    if df.empty:
        st.info("No readings yet.")
    else:
        st.dataframe(
            df[["Time (s)", "Power (W)", "Voltage (V)", "Current (A)",
                "Energy (Wh)", "Azimuth (°)", "Elevation (°)"]]
            .tail(20).iloc[::-1],
            width="stretch", hide_index=True
        )

live_dashboard()

# ---------- Exports ----------
@st.fragment
def export_section():
    df = pd.DataFrame(st.session_state.records)
    st.markdown("---")
    st.markdown("## Reports & Export")
    # Clicking this reruns only this section, picking up the newest readings
    st.button("🔄 Refresh export data")

    if df.empty:
        st.info("Start monitoring to collect readings before exporting reports.")
    else:
        csv_bytes = df.drop(columns=["Timestamp"]).to_csv(index=False).encode("utf-8")
        st.download_button(
            "⬇ Export CSV", data=csv_bytes, file_name="solartrack_telemetry.csv",
            mime="text/csv"
        )

        xlsx_buffer = io.BytesIO()
        with pd.ExcelWriter(xlsx_buffer, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name="Telemetry", index=False)
            summary = pd.DataFrame([{
                "Samples": len(df),
                "Peak Power (W)": df["Power (W)"].max(),
                "Average Voltage (V)": df["Voltage (V)"].mean(),
                "Peak Current (A)": df["Current (A)"].max(),
                "Total Energy (Wh)": df["Energy (Wh)"].iloc[-1],
            }])
            summary.to_excel(writer, sheet_name="Summary", index=False)
        st.download_button(
            "⬇ Download Excel Workbook", data=xlsx_buffer.getvalue(),
            file_name="solartrack_analytics.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

        try:
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
            from reportlab.lib.styles import getSampleStyleSheet
            pdf_buffer = io.BytesIO()
            doc = SimpleDocTemplate(pdf_buffer, pagesize=landscape(A4))
            styles = getSampleStyleSheet()
            story = [
                Paragraph("SOLARTRACK — Solar Energy Executive Report", styles["Title"]),
                Paragraph(f"Generated: {datetime.now():%Y-%m-%d %H:%M:%S}", styles["Normal"]),
                Spacer(1, 12),
            ]
            summary_data = [
                ["Samples", "Peak Power (W)", "Average Voltage (V)",
                 "Peak Current (A)", "Energy (Wh)"],
                [str(len(df)), f'{df["Power (W)"].max():.2f}',
                 f'{df["Voltage (V)"].mean():.2f}', f'{df["Current (A)"].max():.2f}',
                 f'{df["Energy (Wh)"].iloc[-1]:.4f}']
            ]
            summary_table = Table(summary_data)
            summary_table.setStyle(TableStyle([
                ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#10264a")),
                ("TEXTCOLOR", (0,0), (-1,0), colors.white),
                ("GRID", (0,0), (-1,-1), 0.5, colors.grey),
                ("PADDING", (0,0), (-1,-1), 7),
            ]))
            story += [summary_table, Spacer(1, 14),
                      Paragraph("Telemetry Log (latest 100 readings)", styles["Heading2"])]
            columns = ["Time (s)", "Power (W)", "Voltage (V)", "Current (A)",
                       "Energy (Wh)", "Azimuth (°)", "Elevation (°)"]
            rows = [columns]
            for _, row in df.tail(100).iterrows():
                rows.append([str(row[c]) for c in columns])
            table = Table(rows, repeatRows=1)
            table.setStyle(TableStyle([
                ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#10264a")),
                ("TEXTCOLOR", (0,0), (-1,0), colors.white),
                ("FONTSIZE", (0,0), (-1,-1), 7),
                ("GRID", (0,0), (-1,-1), 0.25, colors.grey),
                ("ROWBACKGROUNDS", (0,1), (-1,-1),
                 [colors.white, colors.HexColor("#eaf0f8")]),
            ]))
            story.append(table)
            doc.build(story)
            st.download_button(
                "⬇ Download PDF Report", data=pdf_buffer.getvalue(),
                file_name="solartrack_report.pdf", mime="application/pdf"
            )
        except ImportError:
            st.warning("Install reportlab to enable PDF export: pip install reportlab")

export_section()

st.markdown("---")
st.caption("SOLARTRACK · Solar Energy Intelligence Platform · Demo readings are simulated, not actual solar measurements.")
