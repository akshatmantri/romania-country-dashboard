"""Streamlit wrapper around the static dashboard.

Renders the same page build.py produces, from the data/ folder committed by the
daily GitHub Action. It never fetches from the sources itself: Streamlit Cloud
redeploys when the Action pushes new data, which is what keeps this page current.

    streamlit run streamlit_app.py
"""

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import build

# Both pages measure ~1,350px at desktop width. Streamlit can't size an HTML
# frame to its content, so on narrow screens (one chart per row) the frame
# scrolls instead. Raise this if the bottom of page 2 is cut off.
PAGE_HEIGHT = 1400

st.set_page_config(page_title="Romania Economic Dashboard", layout="wide")

# Hide Streamlit's own header, toolbar and padding so the page looks like the static site.
st.markdown(
    """<style>
      header[data-testid="stHeader"], div[data-testid="stToolbar"], footer { display: none; }
      .block-container { padding: 0 !important; max-width: 100% !important; }
      div[data-testid="stVerticalBlock"] { gap: 0 !important; }
      div[data-testid="stElementContainer"]:has(style) { display: none; }
    </style>""",
    unsafe_allow_html=True,
)


@st.cache_data
def render(meta_mtime: float) -> str:
    """Rebuild only when data/meta.json changes (i.e. after a data refresh)."""
    return build.build().read_text()


meta = Path(__file__).resolve().parent / "data" / "meta.json"
components.html(render(meta.stat().st_mtime), height=PAGE_HEIGHT, scrolling=True)
