"""Build eval/sample.pdf: a small, made-up handbook with one topic per page.

The content is fictional on purpose, so a correct answer can only come from the
PDF and never from the model's general knowledge.

    python eval/make_sample_pdf.py
"""

from pathlib import Path

from fpdf import FPDF

OUT = Path(__file__).parent / "sample.pdf"

PAGES = [
    (
        "Welcome to Lumen Ridge Field Station",
        "Lumen Ridge Field Station is a fictional research camp used in this handbook. "
        "It sits at an altitude of 2,340 metres in the Kestrel Valley and was founded in 2009 "
        "by the ecologist Dr. Mira Okafor. The station hosts up to 18 researchers at a time. "
        "Its main research areas are alpine pollinators, glacier melt and soil microbes. "
        "The station is open to visiting researchers from May 15 to October 10 each year. "
        "Outside that season the access road is closed because of snow.",
    ),
    (
        "Safety Rules",
        "Every visitor must complete the two-hour safety briefing on their first day. "
        "Nobody may hike above the north ridge alone; always go in pairs and log your route "
        "on the board in the main hall. Quiet hours run from 10 pm to 6 am. "
        "If you see a bear, stay calm, do not run, and back away slowly while speaking in a "
        "low voice. Report every bear sighting to the station manager within one hour. "
        "Open fires are banned everywhere except the stone fire pit next to the kitchen.",
    ),
    (
        "Equipment and Labs",
        "The wet lab has two fume hoods and a minus 80 degree freezer for soil samples. "
        "Researchers book lab benches through the paper calendar on the lab door; "
        "each booking is limited to three days in a row. "
        "The station owns four satellite phones. They are kept in the radio room and must be "
        "signed out with the date and expected return time. "
        "Drones may only be flown on Tuesdays and Fridays, between 9 am and 3 pm, "
        "to avoid disturbing nesting birds.",
    ),
    (
        "Meals and Daily Schedule",
        "Breakfast is served from 6:30 am to 8:00 am, lunch is packed for field days, and "
        "dinner is at 7:00 pm sharp in the main hall. The kitchen is vegetarian on Mondays. "
        "Each researcher helps with dishes once a week according to the rota posted by the sink. "
        "Drinking water comes from a filtered spring; it is tested every Sunday by the station "
        "manager. Internet is available through a satellite link, limited to 2 GB per person per week.",
    ),
    (
        "Data and Publication Policy",
        "All raw data collected at the station must be uploaded to the shared archive within "
        "30 days of collection. Data stays private to the research team for 18 months, after "
        "which it is released under an open licence. Papers that use station data must "
        "acknowledge the Lumen Ridge Field Station in their acknowledgements section. "
        "Photos of rare plants must not include GPS coordinates when shared publicly, "
        "to protect the plants from collectors.",
    ),
]


def build(path: Path = OUT) -> Path:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=20)
    for title, body in PAGES:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 18)
        pdf.multi_cell(0, 10, title)
        pdf.ln(4)
        pdf.set_font("Helvetica", size=12)
        pdf.multi_cell(0, 7, body)
    pdf.output(str(path))
    return path


if __name__ == "__main__":
    print(f"Wrote {build()}")
