from io import BytesIO

from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from kg_pipeline.preparation.readers import read_slides


def test_grouped_text_tables_picture_only_and_real_slide_order(tmp_path):
    ppt = Presentation()
    slide = ppt.slides.add_slide(ppt.slide_layouts[6])
    image = BytesIO()
    Image.new("RGB", (20, 16), "navy").save(image, "PNG")
    slide.shapes.add_picture(image, 0, 0)
    slide = ppt.slides.add_slide(ppt.slide_layouts[6])
    box = slide.shapes.add_textbox(0, 0, Inches(2), Inches(1))
    box.text = "甲" * 1800
    slide.shapes.add_group_shape([box])
    slide.shapes.add_table(1, 1, 0, 0, Inches(2), Inches(1)).table.cell(0, 0).text = "SELECT <>"
    order = ppt.slides._sldIdLst
    order.insert(0, order[-1])
    path = tmp_path / "deck.pptx"
    ppt.save(path)
    first, second = read_slides(path)
    assert first["page_no"] == 1 and first["groups"] == 1 and not first["images"]
    assert "甲" * 1800 in first["text"] and "SELECT <>" in first["text"]
    assert second["page_no"] == 2 and second["state"] == "image_only"
    assert second["images"][0]["status"] == "decoded"
    assert second["images"][0]["size"] == [20, 16]
